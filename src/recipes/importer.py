import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from wagtail.images.models import Image

from home.models import HomePage

from .models import RecipeIngredient, RecipePage
from .picture_files import has_picture_fields
from .step_import import (
    StepPicturesError,
    steps_keeping_pictures,
    steps_with_pictures,
)

# The API passes request.user (possibly anonymous); the command passes none.
ImportUser = AbstractBaseUser | AnonymousUser | None

PAGE_FIELDS = [
    "title",
    "preparation_time",
    "cooking_time",
    "number_of_people",
]


class RecipeImportError(Exception):
    """Raised when an upload cannot be imported; nothing has been written."""

    def __init__(self, errors: dict) -> None:
        super().__init__(errors)
        self.errors = errors


@dataclass
class ImportResult:
    created: list[dict] = field(default_factory=list)
    updated: list[dict] = field(default_factory=list)


@dataclass
class _ImportRun:
    homepages: dict[str, HomePage]
    user: ImportUser
    images: Mapping[str, Image]
    result: ImportResult


def _summary(page: RecipePage) -> dict:
    return {
        "id": page.pk,
        "slug": page.slug,
        "locale": page.locale.language_code,
        "translation_key": str(page.translation_key),
        "live": page.live,
    }


def _apply_pictures(page: RecipePage, data: dict, images: Mapping[str, Image]) -> None:
    """Replaces the main picture and all step pictures with the translation's."""
    main_picture = data.get("main_picture")
    page.main_picture = images[main_picture["file"]] if main_picture else None
    page.steps = steps_with_pictures(data["steps"], images)


def _keep_pictures(page: RecipePage, data: dict) -> None:
    texts = [step["text"] for step in data["steps"]]
    current = (
        page.get_latest_revision_as_object() if page.has_unpublished_changes else page
    )
    try:
        page.steps = steps_keeping_pictures(current.steps.raw_data, texts)
    except StepPicturesError as error:
        code = page.locale.language_code
        raise RecipeImportError(
            {"translations": {code: [f"'{page.slug}' ({code}): {error}"]}}
        ) from error


def _apply_fields(page: RecipePage, data: dict, images: Mapping[str, Image]) -> None:
    for name in PAGE_FIELDS:
        setattr(page, name, data[name])
    page.slug = data["slug"]
    page.ingredients = [RecipeIngredient(**item) for item in data["ingredients"]]
    if has_picture_fields(data):
        _apply_pictures(page, data, images)
    else:
        _keep_pictures(page, data)


def _save(page: RecipePage, live: bool, user: ImportUser) -> None:
    """
    Saves a revision and publishes or unpublishes it as requested, as far as
    the user's Wagtail page permissions allow. Users who may not publish (e.g.
    Editors) leave a draft revision for a moderator. Without a user (management
    command) no permission checks apply.
    """
    permissions = page.permissions_for_user(user) if user else None
    revision = page.save_revision(user=user)
    if live and (permissions is None or permissions.can_publish()):
        revision.publish(user=user)
        page.refresh_from_db(fields=["live", "has_unpublished_changes"])
    elif (
        not live and page.live and (permissions is None or permissions.can_unpublish())
    ):
        page.unpublish(user=user)


def _import_group(group: dict, run: _ImportRun) -> None:
    homepages, user, result = run.homepages, run.user, run.result
    translations = group["translations"]
    existing = {
        code: RecipePage.objects.child_of(homepages[code])
        .filter(slug=data["slug"])
        .first()
        for code, data in translations.items()
    }

    keys = {page.translation_key for page in existing.values() if page}
    if len(keys) > 1:
        raise RecipeImportError(
            {
                "translations": [
                    "These slugs belong to different existing recipes: "
                    + ", ".join(
                        f"{page.slug} ({code})"
                        for code, page in existing.items()
                        if page
                    )
                ]
            }
        )
    translation_key = keys.pop() if keys else uuid.uuid4()

    for code, data in translations.items():
        page = existing[code]
        if page is None:
            other = RecipePage.objects.filter(
                translation_key=translation_key, locale=homepages[code].locale
            ).first()
            if other:
                raise RecipeImportError(
                    {
                        "translations": {
                            code: [
                                f"This recipe already has a '{code}' translation "
                                f"with slug '{other.slug}'."
                            ]
                        }
                    }
                )
            if (
                user
                and not homepages[code].permissions_for_user(user).can_add_subpage()
            ):
                raise RecipeImportError(
                    {"translations": {code: ["You may not add recipes here."]}}
                )
            # Created unpublished; _save publishes it if the user may do so
            page = RecipePage(
                locale=homepages[code].locale,
                translation_key=translation_key,
                live=False,
            )
            _apply_fields(page, data, run.images)
            homepages[code].add_child(instance=page)
            _save(page, data["live"], user)
            result.created.append(_summary(page))
        else:
            if user and not page.permissions_for_user(user).can_edit():
                raise RecipeImportError(
                    {"translations": {code: [f"You may not edit '{page.slug}'."]}}
                )
            _apply_fields(page, data, run.images)
            _save(page, data["live"], user)
            result.updated.append(_summary(page))


def _load_homepages(groups: list[dict]) -> dict[str, HomePage]:
    """Returns the single depth-2 HomePage per locale used by the groups."""
    language_codes = {code for group in groups for code in group["translations"]}
    homepages: dict[str, HomePage] = {}
    for homepage in (
        HomePage.objects.filter(depth=2, locale__language_code__in=language_codes)
        .select_related("locale")
        .order_by("path")
    ):
        if homepage.locale.language_code in homepages:
            raise RecipeImportError(
                {
                    "non_field_errors": [
                        "More than one homepage exists for locale "
                        f"'{homepage.locale.language_code}'."
                    ]
                }
            )
        homepages[homepage.locale.language_code] = homepage
    missing = sorted(language_codes - set(homepages))
    if missing:
        raise RecipeImportError(
            {
                "non_field_errors": [
                    f"No homepage exists for locale(s): {', '.join(missing)}."
                ]
            }
        )
    return homepages


def import_recipes(
    groups: list[dict],
    user: ImportUser = None,
    images: Mapping[str, Image] | None = None,
) -> ImportResult:
    """
    Creates or updates recipes from validated BulkUploadSerializer data.

    Recipes are matched by (slug, locale). Translations within a group are
    linked through a shared translation_key. The import is all-or-nothing:
    on any error the transaction is rolled back and RecipeImportError carries
    the errors keyed by group index. Translations with picture fields get the
    Images that `images` maps their file names to.
    """
    homepages = _load_homepages(groups)

    result = ImportResult()
    run = _ImportRun(homepages, user, images or {}, result)
    errors = {}
    with transaction.atomic():
        for index, group in enumerate(groups):
            try:
                with transaction.atomic():
                    _import_group(group, run)
            except RecipeImportError as error:
                errors[index] = error.errors
            except DjangoValidationError as error:
                errors[index] = {"translations": error.messages}
            else:
                continue
            # The savepoint was rolled back, but add_child had already bumped
            # numchild on the shared homepage instances; reload it so later
            # groups don't trip over a counter that no longer matches the DB
            for homepage in homepages.values():
                homepage.refresh_from_db(fields=["numchild"])
        if errors:
            transaction.set_rollback(True)
    if errors:
        raise RecipeImportError({"recipes": errors})
    return result

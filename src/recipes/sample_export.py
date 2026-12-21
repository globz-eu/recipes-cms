from collections.abc import Mapping
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import Any

from django.db.models import Q
from wagtail.images.models import Image

from .models import RecipeIngredient, RecipePage
from .picture_files import picture_file_name
from .picture_serializers import step_image_ids
from .sample_links import unlink_internal_links


@dataclass
class SampleExport:
    """Recipe groups in the BulkUploadSerializer format and the images they name by file."""

    groups: list[dict[str, Any]]
    images: dict[str, Image]


def _ticked_translation_keys() -> list[str]:
    """The keys of recipes whose latest revision, or page row when it has no newer revision, is ticked."""
    is_ticked = Q(has_unpublished_changes=False, include_in_sample=True) | Q(
        has_unpublished_changes=True, latest_revision__content__include_in_sample=True
    )
    return list(
        RecipePage.objects.filter(is_ticked)
        .values_list("translation_key", flat=True)
        .distinct()
    )


def _live_pages(translation_keys: list[str]) -> list[RecipePage]:
    return list(
        RecipePage.objects.live()
        .filter(translation_key__in=translation_keys)
        .select_related("locale", "main_picture")
        .prefetch_related("ingredients")
        .order_by("translation_key", "locale__language_code")
    )


def _file_name(image: Image) -> str:
    return picture_file_name(
        image.get_file_hash(), Path(image.file.name).suffix.lower()
    )


def _picture(image: Image, images_by_file: dict[str, Image]) -> dict[str, str]:
    file_name = _file_name(image)
    images_by_file[file_name] = image
    return {"file": file_name, "title": image.title, "alt": image.description}


def _ingredient(ingredient: RecipeIngredient) -> dict[str, str | None]:
    quantity = ingredient.quantity
    return {
        "quantity": None if quantity is None else str(quantity),
        "unit": ingredient.unit,
        "name": ingredient.name,
    }


def _step(
    step: Mapping[str, Any],
    step_images: Mapping[int, Image],
    images_by_file: dict[str, Image],
) -> dict[str, Any]:
    pictures = []
    for raw_picture in step["value"]["pictures"]:
        value = raw_picture["value"]
        image = step_images.get(value.get("image"))
        if image is not None:
            pictures.append(
                {**_picture(image, images_by_file), "caption": value.get("caption", "")}
            )
    return {
        "text": unlink_internal_links(step["value"].get("text", "")),
        "pictures": pictures,
    }


def _translation(
    page: RecipePage,
    step_images: Mapping[int, Image],
    images_by_file: dict[str, Image],
) -> dict[str, Any]:
    return {
        "title": page.title,
        "slug": page.slug,
        "live": True,
        "preparation_time": page.preparation_time,
        "cooking_time": page.cooking_time,
        "number_of_people": page.number_of_people,
        "ingredients": [
            _ingredient(ingredient) for ingredient in page.ingredients.all()
        ],
        "steps": [
            _step(step, step_images, images_by_file) for step in page.steps.raw_data
        ],
        "main_picture": (
            _picture(page.main_picture, images_by_file) if page.main_picture else None
        ),
    }


def build_sample() -> SampleExport:
    """The ticked recipes with all their live translations; empty groups when none qualify."""
    pages = _live_pages(_ticked_translation_keys())
    step_images = Image.objects.in_bulk(step_image_ids(pages))
    images_by_file: dict[str, Image] = {}
    groups = [
        {
            "translations": {
                page.locale.language_code: _translation(
                    page, step_images, images_by_file
                )
                for page in group_pages
            }
        }
        for _, group_pages in groupby(pages, key=lambda page: page.translation_key)
    ]
    return SampleExport(groups=groups, images=images_by_file)

import json
from collections import Counter
from collections.abc import Mapping
from typing import Any

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.utils.text import slugify
from rest_framework import serializers, status
from rest_framework.exceptions import APIException
from wagtail.admin.rich_text.converters.editor_html import EditorHTMLConverter

from .models import (
    MAX_PICTURES_PER_STEP,
    MAX_STEPS,
    STEP_TEXT_FEATURES,
    RecipeIngredient,
    RecipePage,
)
from .picture_files import PICTURE_FILE_PATTERN, picture_field_names
from .picture_serializers import MainPictureField, StepsField

MAX_UPLOAD_SIZE = settings.DATA_UPLOAD_MAX_MEMORY_SIZE
MAX_RECIPES_PER_UPLOAD = 500


class PayloadTooLarge(APIException):
    status_code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_code = "payload_too_large"


def _too_large(field: str) -> PayloadTooLarge:
    return PayloadTooLarge(
        {field: [f"Upload too large; the maximum is {MAX_UPLOAD_SIZE} bytes."]}
    )


class RecipeIngredientSerializer(serializers.ModelSerializer):
    quantity = serializers.DecimalField(
        max_digits=8, decimal_places=2, coerce_to_string=False, read_only=True
    )

    class Meta:
        model = RecipeIngredient
        fields = ["quantity", "unit", "name"]


class RecipeSerializer(serializers.ModelSerializer):
    ingredients = RecipeIngredientSerializer(many=True, read_only=True)
    steps = StepsField(read_only=True)
    locale = serializers.CharField(source="locale.language_code", read_only=True)
    main_picture = MainPictureField(read_only=True)

    class Meta:
        model = RecipePage
        fields = [
            "id",
            "title",
            "slug",
            "locale",
            "translation_key",
            "ingredients",
            "steps",
            "preparation_time",
            "cooking_time",
            "number_of_people",
            "main_picture",
        ]


class RecipeIngredientInputSerializer(serializers.Serializer):
    quantity = serializers.DecimalField(
        max_digits=8, decimal_places=2, required=False, allow_null=True, default=None
    )
    unit = serializers.CharField(
        max_length=50, required=False, allow_blank=True, default=""
    )
    name = serializers.CharField(max_length=255)


def _sanitize_rich_text(value: str, features: list[str]) -> str:
    # Uploads bypass the Wagtail editor, so apply the same allowlist it does;
    # the API renders this text as HTML. The round trip through the editor
    # format keeps page links and embeds intact.
    converter = EditorHTMLConverter(features=features)
    return converter.to_database_format(converter.from_database_format(value))


class PictureInputSerializer(serializers.Serializer):
    """A picture of an import, given as a file name in the images archive."""

    file = serializers.RegexField(PICTURE_FILE_PATTERN)
    title = serializers.CharField(max_length=255)
    alt = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )


class StepPictureInputSerializer(PictureInputSerializer):
    caption = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )


class StepInputSerializer(serializers.Serializer):
    text = serializers.CharField(allow_blank=True)
    # No default on the picture fields: absence means "keep the existing pictures".
    pictures = serializers.ListField(
        child=StepPictureInputSerializer(),
        required=False,
        max_length=MAX_PICTURES_PER_STEP,
    )

    def validate_text(self, value: str) -> str:
        return _sanitize_rich_text(value, STEP_TEXT_FEATURES)


class RecipeTranslationInputSerializer(serializers.Serializer):
    """One language version of a recipe in a bulk upload."""

    title = serializers.CharField(max_length=255)
    slug = serializers.SlugField(
        max_length=255, allow_unicode=True, required=False, allow_blank=True
    )
    ingredients = RecipeIngredientInputSerializer(
        many=True, required=False, default=list
    )
    steps = serializers.ListField(
        child=StepInputSerializer(), required=False, default=list, max_length=MAX_STEPS
    )
    preparation_time = serializers.IntegerField(
        min_value=0, required=False, allow_null=True, default=None
    )
    cooking_time = serializers.IntegerField(
        min_value=0, required=False, allow_null=True, default=None
    )
    number_of_people = serializers.IntegerField(
        min_value=0, max_value=32767, required=False, allow_null=True, default=None
    )
    live = serializers.BooleanField(required=False, default=True)
    main_picture = PictureInputSerializer(required=False, allow_null=True)

    def to_internal_value(self, data: object) -> dict[str, Any]:
        # Checked here because field validation silently drops unknown keys.
        if isinstance(data, Mapping) and "preparation" in data:
            raise serializers.ValidationError(
                {"preparation": ['No longer supported; use "steps": [{"text": ...}].']}
            )
        return super().to_internal_value(data)

    def validate(self, attrs: dict) -> dict:
        if not attrs.get("slug"):
            attrs["slug"] = slugify(attrs["title"], allow_unicode=True)
            if not attrs["slug"]:
                raise serializers.ValidationError(
                    {"slug": ["Could not derive a slug from the title; pass one."]}
                )
        return attrs


class RecipeGroupInputSerializer(serializers.Serializer):
    """All language versions of one recipe, keyed by language code."""

    translations = serializers.DictField(child=RecipeTranslationInputSerializer())

    def validate_translations(self, value: dict) -> dict:
        if not value:
            raise serializers.ValidationError("At least one translation is required.")
        language_codes = {code for code, _ in settings.WAGTAIL_CONTENT_LANGUAGES}
        unknown = sorted(set(value) - language_codes)
        if unknown:
            raise serializers.ValidationError(
                f"Unknown locale(s): {', '.join(unknown)}. "
                f"Supported: {', '.join(sorted(language_codes))}."
            )
        return value


class BulkUploadSerializer(serializers.Serializer):
    recipes = serializers.ListField(
        child=RecipeGroupInputSerializer(),
        allow_empty=False,
        max_length=MAX_RECIPES_PER_UPLOAD,
    )

    def validate_recipes(self, value: list) -> list:
        slugs = Counter(
            (code, translation["slug"])
            for group in value
            for code, translation in group["translations"].items()
        )
        duplicates = sorted(key for key, count in slugs.items() if count > 1)
        if duplicates:
            raise serializers.ValidationError(
                "Duplicate slugs in upload: "
                + ", ".join(f"{slug} ({code})" for code, slug in duplicates)
            )
        return value


def picture_field_errors(groups: list) -> dict[str, list[str]]:
    """The picture fields set in validated recipe groups, keyed by their location."""
    message = (
        "Pictures are not supported here; import them with import_recipes --images."
    )
    return {
        f"recipes[{group_index}].translations.{code}.{name}": [message]
        for group_index, group in enumerate(groups)
        for code, translation in group["translations"].items()
        for name in picture_field_names(translation)
    }


def load_json_upload(file: UploadedFile) -> object:
    """Decodes an uploaded JSON file; raises PayloadTooLarge or ValidationError."""
    if file.size is not None and file.size > MAX_UPLOAD_SIZE:
        raise _too_large("file")
    try:
        return json.loads(file.read().decode("utf-8"))
    except UnicodeDecodeError:
        raise serializers.ValidationError(
            {"file": ["File must be UTF-8 encoded."]}
        ) from None
    except json.JSONDecodeError as error:
        raise serializers.ValidationError(
            {"file": [f"Invalid JSON: {error}"]}
        ) from error


def check_body_size(content_length: str | None) -> None:
    """Raises PayloadTooLarge when the declared body size exceeds the limit."""
    if (
        content_length
        and content_length.isdigit()
        and int(content_length) > MAX_UPLOAD_SIZE
    ):
        raise _too_large("body")

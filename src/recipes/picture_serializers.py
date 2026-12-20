import logging
from collections.abc import Iterable

from botocore.exceptions import BotoCoreError, ClientError
from rest_framework import serializers
from wagtail.blocks import StreamValue
from wagtail.images.models import Image, SourceImageIOError
from wagtail.rich_text import expand_db_html

from .models import RecipePage

THUMBNAIL_FILTER_SPEC = "fill-240x180"
LARGE_FILTER_SPEC = "max-1440x1440"
# A missing original, or S3 refusing or failing the read while a rendition is made.
UNREADABLE_IMAGE_ERRORS = (SourceImageIOError, ClientError, BotoCoreError)

logger = logging.getLogger(__name__)


def _log_left_out_picture(image_pk: int) -> None:
    logger.warning(
        "Left out picture of image %s: it is deleted or its file cannot be read",
        image_pk,
    )


class MainPictureField(serializers.Field):
    """Renders an image as its thumbnail and large rendition URLs plus alt text."""

    def to_representation(self, value: Image) -> dict[str, str] | None:
        try:
            renditions = value.get_renditions(THUMBNAIL_FILTER_SPEC, LARGE_FILTER_SPEC)
        except UNREADABLE_IMAGE_ERRORS:
            _log_left_out_picture(value.pk)
            return None
        return {
            "thumbnail_url": renditions[THUMBNAIL_FILTER_SPEC].url,
            "large_url": renditions[LARGE_FILTER_SPEC].url,
            "alt": value.default_alt_text,
        }


def step_image_ids(recipes: Iterable[RecipePage]) -> set[int]:
    """The ids of all images chosen for step pictures, read without image queries."""
    return {
        picture["value"]["image"]
        for recipe in recipes
        for step in recipe.steps.raw_data
        for picture in step["value"]["pictures"]
        if picture["value"].get("image") is not None
    }


def load_step_images(ids: set[int]) -> dict[int, Image]:
    """The existing images among ids, with their large renditions prefetched."""
    return Image.objects.prefetch_renditions(LARGE_FILTER_SPEC).in_bulk(ids)


class StepsField(serializers.Field):
    """
    Renders steps as their expanded HTML text and pictures, taking the images
    from context["step_images"]; leaves out pictures it cannot show.
    """

    def to_representation(self, value: StreamValue) -> list[dict]:
        images = self.context["step_images"]
        return [
            {
                "text": expand_db_html(step["value"].get("text", "")),
                "pictures": _step_pictures(step["value"]["pictures"], images),
            }
            for step in value.raw_data
        ]


def _step_pictures(raw_pictures: list[dict], images: dict[int, Image]) -> list[dict]:
    entries = (
        _step_picture(raw_picture["value"], images) for raw_picture in raw_pictures
    )
    return [entry for entry in entries if entry is not None]


def _step_picture(picture: dict, images: dict[int, Image]) -> dict | None:
    """The picture's API entry, or None when it has no image that can be shown."""
    image_pk = picture.get("image")
    if image_pk is None:
        return None
    image = images.get(image_pk)
    if image is None:
        _log_left_out_picture(image_pk)
        return None
    try:
        large_url = image.get_rendition(LARGE_FILTER_SPEC).url
    except UNREADABLE_IMAGE_ERRORS:
        _log_left_out_picture(image_pk)
        return None
    return {
        "large_url": large_url,
        "alt": image.default_alt_text,
        "caption": picture.get("caption", ""),
    }

import logging
from collections.abc import Iterable

from botocore.exceptions import BotoCoreError, ClientError
from django.db.models import Manager
from rest_framework import serializers
from wagtail.images.models import Image, SourceImageIOError

from .models import RecipeGalleryPicture

THUMBNAIL_FILTER_SPEC = "fill-240x180"
LARGE_FILTER_SPEC = "max-1440x1440"
# A missing original, or S3 refusing or failing the read while a rendition is made.
UNREADABLE_IMAGE_ERRORS = (SourceImageIOError, ClientError, BotoCoreError)

logger = logging.getLogger(__name__)


def _log_left_out_picture(image_pk: int) -> None:
    logger.warning("Left out picture of image %s: its file cannot be read", image_pk)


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


class GalleryPictureListSerializer(serializers.ListSerializer):
    """Leaves out pictures whose original image file cannot be read."""

    def to_representation(self, data: Manager | Iterable) -> list[dict]:
        pictures = data.all() if isinstance(data, Manager) else data
        child = self.child
        if child is None:
            raise RuntimeError("GalleryPictureListSerializer needs a child serializer")
        entries = []
        for picture in pictures:
            try:
                entries.append(child.to_representation(picture))
            except UNREADABLE_IMAGE_ERRORS:
                _log_left_out_picture(picture.image_id)
        return entries


class GalleryPictureSerializer(serializers.ModelSerializer):
    large_url = serializers.SerializerMethodField()
    alt = serializers.CharField(source="image.default_alt_text", read_only=True)

    class Meta:
        model = RecipeGalleryPicture
        list_serializer_class = GalleryPictureListSerializer
        fields = ["large_url", "alt", "caption"]

    def get_large_url(self, obj: RecipeGalleryPicture) -> str:
        return obj.image.get_rendition(LARGE_FILTER_SPEC).url

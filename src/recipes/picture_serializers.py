from collections.abc import Iterable

from django.db.models import Manager
from rest_framework import serializers
from wagtail.images.models import Image, SourceImageIOError

from .models import RecipeGalleryPicture

THUMBNAIL_FILTER_SPEC = "fill-240x180"
LARGE_FILTER_SPEC = "max-1440x1440"


class MainPictureField(serializers.Field):
    """Renders an image as its thumbnail and large rendition URLs plus alt text."""

    def to_representation(self, value: Image) -> dict[str, str] | None:
        try:
            renditions = value.get_renditions(THUMBNAIL_FILTER_SPEC, LARGE_FILTER_SPEC)
        except SourceImageIOError:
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
        assert self.child is not None
        entries = []
        for picture in pictures:
            try:
                entries.append(self.child.to_representation(picture))
            except SourceImageIOError:
                continue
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

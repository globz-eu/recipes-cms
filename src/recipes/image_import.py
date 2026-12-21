from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from django.core.files import File
from django.db import transaction
from wagtail.images.models import Image
from wagtail.models import Collection

from .image_archive import extract_pictures
from .importer import ImportResult, import_recipes
from .picture_files import picture_entries


def _first_picture_by_file(groups: list[dict]) -> dict[str, Mapping[str, Any]]:
    """Per file name, the first picture entry naming it; it gives a new image's title and alt."""
    pictures: dict[str, Mapping[str, Any]] = {}
    for picture in picture_entries(groups):
        pictures.setdefault(picture["file"], picture)
    return pictures


def _create_image(path: Path, picture: Mapping[str, Any]) -> Image:
    with path.open("rb") as image_file:
        return Image.objects.create(
            title=picture["title"],
            description=picture["alt"],
            file=File(image_file, name=path.name),
            collection=Collection.get_first_root_node(),
            # The archive checks guarantee the name is the content's sha1
            file_hash=path.stem,
            file_size=path.stat().st_size,
        )


def _images_for(
    paths: Mapping[str, Path],
    pictures: Mapping[str, Mapping[str, Any]],
    new_images: list[Image],
) -> dict[str, Image]:
    """Map each file name to the image with its hash, appending created ones to new_images."""
    images: dict[str, Image] = {}
    for name, path in paths.items():
        image = Image.objects.filter(file_hash=path.stem).first()
        if image is None:
            image = _create_image(path, pictures[name])
            new_images.append(image)
        images[name] = image
    return images


def import_recipes_with_images(groups: list[dict], archive_path: Path) -> ImportResult:
    """
    Import the groups with the pictures from archive_path, all-or-nothing: on any
    error no pages, image rows or stored image files are left behind.
    """
    pictures = _first_picture_by_file(groups)
    with TemporaryDirectory() as directory:
        paths = extract_pictures(archive_path, pictures.keys(), Path(directory))
        new_images: list[Image] = []
        try:
            with transaction.atomic():
                images = _images_for(paths, pictures, new_images)
                return import_recipes(groups, images=images)
        except BaseException:
            for image in new_images:
                image.file.delete(save=False)
            raise

import json
import logging
import shutil
from collections.abc import Iterable
from contextlib import ExitStack, suppress
from pathlib import Path
from typing import Any
from zipfile import ZIP_STORED, ZipFile

from wagtail.images.models import Image

from .picture_serializers import UNREADABLE_IMAGE_ERRORS
from .sample_export import SampleExport

logger = logging.getLogger(__name__)


def _without_files(groups: list[dict[str, Any]], files: set[str]) -> list[dict]:
    """Copy of groups with the pictures naming one of files left out."""
    return [
        {
            "translations": {
                locale: {
                    **translation,
                    "main_picture": _kept_main_picture(translation, files),
                    "steps": [
                        {
                            **step,
                            "pictures": [
                                p for p in step["pictures"] if p["file"] not in files
                            ],
                        }
                        for step in translation["steps"]
                    ],
                }
                for locale, translation in group["translations"].items()
            }
        }
        for group in groups
    ]


def _kept_main_picture(
    translation: dict[str, Any], files: set[str]
) -> dict[str, str] | None:
    picture = translation["main_picture"]
    if picture is not None and picture["file"] in files:
        return None
    return picture


def _zip_images(images: dict[str, Image], zip_path: Path) -> set[str]:
    """Write each readable original into zip_path and return the file names left out."""
    unreadable: set[str] = set()
    with ZipFile(zip_path, "w", ZIP_STORED) as archive:
        for name, image in images.items():
            with ExitStack() as stack:
                try:
                    original = stack.enter_context(image.open_file())
                except UNREADABLE_IMAGE_ERRORS:
                    logger.warning(
                        "Left out image %s: its file cannot be read", image.pk
                    )
                    unreadable.add(name)
                    continue
                with archive.open(name, "w") as member:
                    shutil.copyfileobj(original, member)
    return unreadable


def _temporary(path: Path) -> Path:
    return path.with_name(f"{path.name}.partial")


def _remove_all(paths: Iterable[Path]) -> None:
    for path in paths:
        with suppress(FileNotFoundError):
            path.unlink()


def _replace_or_remove(partial: Path, path: Path, moved_before: Path) -> None:
    """Move partial to path; when that fails, remove the already moved file moved_before."""
    try:
        partial.replace(path)
    except BaseException:
        _remove_all([moved_before])
        raise


def write_sample(sample: SampleExport, json_path: Path, zip_path: Path) -> None:
    """Write the recipes JSON and the images archive, leaving no file at either path on failure."""
    json_partial, zip_partial = _temporary(json_path), _temporary(zip_path)
    try:
        unreadable = _zip_images(sample.images, zip_partial)
        groups = _without_files(sample.groups, unreadable)
        with json_partial.open("w", encoding="utf-8") as json_file:
            json.dump({"recipes": groups}, json_file, indent=2, ensure_ascii=False)
        zip_partial.replace(zip_path)
        _replace_or_remove(json_partial, json_path, moved_before=zip_path)
    except BaseException:
        _remove_all([json_partial, zip_partial])
        raise

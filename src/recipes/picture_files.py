import re
from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from wagtail.images.utils import get_allowed_image_extensions

_EXTENSIONS = "|".join(re.escape(ext) for ext in get_allowed_image_extensions())
PICTURE_FILE_PATTERN = re.compile(rf"[0-9a-f]{{40}}\.(?:{_EXTENSIONS})")


def picture_file_name(file_hash: str, extension: str) -> str:
    return f"{file_hash}.{extension.lstrip('.')}"


def picture_field_names(translation: Mapping[str, Any]) -> list[str]:
    """The picture fields a translation sets, e.g. ["main_picture", "steps[1].pictures"]."""
    names = ["main_picture"] if "main_picture" in translation else []
    names.extend(
        f"steps[{index}].pictures"
        for index, step in enumerate(translation.get("steps", []))
        if "pictures" in step
    )
    return names


def has_picture_fields(translation: Mapping[str, Any]) -> bool:
    return bool(picture_field_names(translation))


def _named_pictures(translation: Mapping[str, Any]) -> Iterable[Mapping[str, Any]]:
    if translation.get("main_picture"):
        yield translation["main_picture"]
    for step in translation.get("steps", []):
        yield from step.get("pictures", [])


def picture_entries(
    groups: Iterable[Mapping[str, Any]],
) -> Iterator[Mapping[str, Any]]:
    """Every picture entry of the validated recipe groups, in input order."""
    for group in groups:
        for translation in group["translations"].values():
            yield from _named_pictures(translation)


def picture_file_names(groups: Iterable[Mapping[str, Any]]) -> set[str]:
    """All archive file names the validated recipe groups refer to."""
    return {picture["file"] for picture in picture_entries(groups)}

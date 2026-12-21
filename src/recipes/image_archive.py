import hashlib
from collections import Counter
from collections.abc import Set
from pathlib import Path
from typing import IO
from zipfile import BadZipFile, ZipFile, ZipInfo
from zlib import error as ZlibError

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files import File
from wagtail.images.fields import WagtailImageField

from recipes.picture_files import PICTURE_FILE_PATTERN

_CHUNK_BYTES = 64 * 1024
_UNREADABLE_MEMBER_ERRORS = (
    BadZipFile,
    ZlibError,
    EOFError,
    RuntimeError,
    NotImplementedError,
)


class ImageArchiveError(Exception):
    def __init__(self, file_name: str, reason: str) -> None:
        super().__init__(f"{file_name}: {reason}")
        self.file_name = file_name


def _check_member(member: ZipInfo, names: Set[str], max_bytes: int) -> None:
    name = member.filename
    if "/" in name or ".." in name:
        raise ImageArchiveError(name, "paths are not allowed in the image archive")
    if not PICTURE_FILE_PATTERN.fullmatch(name):
        raise ImageArchiveError(
            name, "name must be <40 hex chars>.<allowed image extension>"
        )
    if name not in names:
        raise ImageArchiveError(name, "file is not named by the recipes JSON")
    if member.file_size > max_bytes:
        raise ImageArchiveError(name, f"file is larger than {max_bytes} bytes")


def _copy_hashed(
    source: IO[bytes], target: IO[bytes], name: str, max_bytes: int
) -> str:
    """Copy in chunks, failing past max_bytes; return the sha1 hex digest Wagtail uses as file_hash."""
    content_hash = hashlib.sha1()
    copied_bytes = 0
    while chunk := source.read(_CHUNK_BYTES):
        copied_bytes += len(chunk)
        if copied_bytes > max_bytes:
            raise ImageArchiveError(name, f"file is larger than {max_bytes} bytes")
        content_hash.update(chunk)
        target.write(chunk)
    return content_hash.hexdigest()


def _extract_member(
    archive: ZipFile, member: ZipInfo, path: Path, max_bytes: int
) -> None:
    name = member.filename
    try:
        with archive.open(member) as source, path.open("wb") as target:
            content_hash = _copy_hashed(source, target, name, max_bytes)
    except _UNREADABLE_MEMBER_ERRORS as err:
        raise ImageArchiveError(name, f"unreadable archive member ({err})") from err
    if content_hash != Path(name).stem:
        raise ImageArchiveError(name, "content hash differs from the file name")


def _validate_image(path: Path) -> None:
    with path.open("rb") as image_file:
        try:
            WagtailImageField().clean(File(image_file, name=path.name))
        except ValidationError as err:
            raise ImageArchiveError(path.name, " ".join(err.messages)) from err


def _open_archive(archive_path: Path) -> ZipFile:
    try:
        return ZipFile(archive_path)
    except (OSError, BadZipFile) as err:
        raise ImageArchiveError(
            archive_path.name, f"cannot open the image archive ({err})"
        ) from err


def extract_pictures(
    archive_path: Path, names: Set[str], directory: Path
) -> dict[str, Path]:
    """Extract exactly the named, verified images into directory; map each name to its path."""
    max_bytes: int = settings.WAGTAILIMAGES_MAX_UPLOAD_SIZE
    with _open_archive(archive_path) as archive:
        members = archive.infolist()
        member_names = [member.filename for member in members]
        for member in members:
            _check_member(member, names, max_bytes)
        for name, count in Counter(member_names).items():
            if count > 1:
                raise ImageArchiveError(name, "file is repeated in the image archive")
        missing_names = names - set(member_names)
        if missing_names:
            raise ImageArchiveError(
                min(missing_names), "file is missing from the image archive"
            )
        paths = {member.filename: directory / member.filename for member in members}
        for member in members:
            _extract_member(archive, member, paths[member.filename], max_bytes)
    for path in paths.values():
        _validate_image(path)
    return paths

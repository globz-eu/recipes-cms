import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from zipfile import ZIP_DEFLATED, ZipFile

from django.test import SimpleTestCase, override_settings
from wagtail.images.tests.utils import get_test_image_file

from recipes.image_archive import ImageArchiveError, extract_pictures

PNG_BYTES = get_test_image_file().file.getvalue()


def hashed_name(content: bytes, extension: str = "png") -> str:
    return f"{hashlib.sha1(content).hexdigest()}.{extension}"


PNG_NAME = hashed_name(PNG_BYTES)


class ExtractPicturesTests(SimpleTestCase):
    def setUp(self):
        temporary_directory = TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.root = Path(temporary_directory.name)
        self.archive_path = self.root / "images.zip"
        self.target = self.root / "extracted"
        self.target.mkdir()

    def write_archive(self, members: dict[str, bytes]) -> None:
        with ZipFile(self.archive_path, "w") as archive:
            for name, content in members.items():
                archive.writestr(name, content)

    def assert_fails_naming(self, file_name: str, names: set[str]) -> None:
        with self.assertRaises(ImageArchiveError) as context:
            extract_pictures(self.archive_path, names, self.target)
        self.assertEqual(context.exception.file_name, file_name)
        self.assertIn(file_name, str(context.exception))

    def test_extracts_named_members_with_their_bytes(self):
        self.write_archive({PNG_NAME: PNG_BYTES})

        paths = extract_pictures(self.archive_path, {PNG_NAME}, self.target)

        self.assertEqual(paths, {PNG_NAME: self.target / PNG_NAME})
        self.assertEqual(paths[PNG_NAME].read_bytes(), PNG_BYTES)

    def test_missing_member_fails(self):
        other_name = "a" * 40 + ".png"
        self.write_archive({PNG_NAME: PNG_BYTES})

        self.assert_fails_naming(other_name, {PNG_NAME, other_name})

    def test_extra_member_fails_before_extracting(self):
        extra_name = "b" * 40 + ".png"
        self.write_archive({PNG_NAME: PNG_BYTES, extra_name: PNG_BYTES})

        self.assert_fails_naming(extra_name, {PNG_NAME})
        self.assertEqual(list(self.target.iterdir()), [])

    def test_repeated_member_fails_before_extracting(self):
        with ZipFile(self.archive_path, "w") as archive, self.assertWarns(UserWarning):
            archive.writestr(PNG_NAME, PNG_BYTES)
            archive.writestr(PNG_NAME, PNG_BYTES)

        self.assert_fails_naming(PNG_NAME, {PNG_NAME})
        self.assertEqual(list(self.target.iterdir()), [])

    def test_name_not_matching_the_pattern_fails(self):
        self.write_archive({"dish.png": PNG_BYTES})

        self.assert_fails_naming("dish.png", {"dish.png"})

    def test_paths_fail(self):
        for name in (f"pictures/{PNG_NAME}", f"../{PNG_NAME}", f"..{PNG_NAME}"):
            with self.subTest(name=name):
                self.write_archive({name: PNG_BYTES})

                self.assert_fails_naming(name, {name})
                self.assertEqual(list(self.target.iterdir()), [])
                self.assertFalse((self.root / PNG_NAME).exists())

    def test_content_hash_differing_from_name_fails(self):
        wrong_name = "c" * 40 + ".png"
        self.write_archive({wrong_name: PNG_BYTES})

        self.assert_fails_naming(wrong_name, {wrong_name})

    @override_settings(WAGTAILIMAGES_MAX_UPLOAD_SIZE=len(PNG_BYTES) - 1)
    def test_member_larger_than_limit_by_header_fails_before_extracting(self):
        self.write_archive({PNG_NAME: PNG_BYTES})

        self.assert_fails_naming(PNG_NAME, {PNG_NAME})
        self.assertEqual(list(self.target.iterdir()), [])

    @override_settings(WAGTAILIMAGES_MAX_UPLOAD_SIZE=len(PNG_BYTES))
    def test_member_larger_than_limit_by_bytes_read_fails(self):
        self.write_archive({PNG_NAME: PNG_BYTES})
        longer_stream = BytesIO(PNG_BYTES + b"\0")

        with (
            mock.patch.object(ZipFile, "open", return_value=longer_stream),
            self.assertRaisesMessage(
                ImageArchiveError, f"{PNG_NAME}: file is larger than"
            ),
        ):
            extract_pictures(self.archive_path, {PNG_NAME}, self.target)

    def test_member_that_is_not_an_image_fails(self):
        content = b"not an image"
        name = hashed_name(content)
        self.write_archive({name: content})

        self.assert_fails_naming(name, {name})

    def test_file_that_is_not_a_zip_archive_fails_naming_it(self):
        self.archive_path.write_bytes(b"not a zip archive")

        self.assert_fails_naming("images.zip", {PNG_NAME})

    def test_missing_archive_fails_naming_it(self):
        self.assert_fails_naming("images.zip", {PNG_NAME})

    def test_corrupt_compressed_member_fails_naming_it(self):
        content = b"compressible " * 1000
        name = hashed_name(content)
        with ZipFile(self.archive_path, "w", ZIP_DEFLATED) as archive:
            archive.writestr(name, content)
        archive_bytes = bytearray(self.archive_path.read_bytes())
        data_start = 30 + len(name)
        archive_bytes[data_start : data_start + 8] = b"\xff" * 8
        self.archive_path.write_bytes(archive_bytes)

        self.assert_fails_naming(name, {name})

import hashlib
import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command
from django.test import TestCase
from wagtail.images.models import Image
from wagtail.images.tests.utils import get_test_image_file
from wagtail.models import Collection

from home.models import HomePage
from recipes.image_archive import ImageArchiveError
from recipes.image_import import import_recipes_with_images
from recipes.importer import RecipeImportError
from recipes.models import RecipePage
from recipes.serializers import BulkUploadSerializer
from recipes.tests.picture_fixtures import (
    create_recipe_with_pictures,
    step_pictures_of,
)


def png_bytes(colour: str) -> bytes:
    return get_test_image_file(colour=colour, size=(8, 8)).file.getvalue()


def hashed_name(content: bytes) -> str:
    return f"{hashlib.sha1(content).hexdigest()}.png"


DISH_BYTES, MIX_BYTES = png_bytes("red"), png_bytes("green")
DISH, MIX = hashed_name(DISH_BYTES), hashed_name(MIX_BYTES)


def picture(file: str, title: str, **extra) -> dict:
    return {"file": file, "title": title, **extra}


def translation(slug: str, **fields) -> dict:
    return {"title": slug.capitalize(), "slug": slug, **fields}


def pancakes() -> dict:
    return translation(
        "pancakes",
        main_picture=picture(DISH, "Dish", alt="Golden pancakes"),
        steps=[
            {"text": "<p>Mix.</p>", "pictures": [picture(MIX, "Mix", caption="Stir")]},
            {"text": "<p>Serve.</p>", "pictures": [picture(DISH, "Dish again")]},
        ],
    )


def validated_groups(groups: list[dict]) -> list:
    serializer = BulkUploadSerializer(data={"recipes": groups})
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data["recipes"]


def media_files() -> set[str]:
    return set(default_storage.listdir("original_images")[1])


class ImportWithImagesTestCase(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.archive_path = Path(directory.name) / "images.zip"
        self.write_archive({DISH: DISH_BYTES, MIX: MIX_BYTES})

    def write_archive(self, members: dict[str, bytes]) -> None:
        with ZipFile(self.archive_path, "w") as archive:
            for name, content in members.items():
                archive.writestr(name, content)

    def import_groups(self, groups: list[dict]):
        return import_recipes_with_images(validated_groups(groups), self.archive_path)


class ImageCreationTests(ImportWithImagesTestCase):
    def test_new_images_are_created_in_root_collection_with_title_and_alt(self):
        self.import_groups([{"translations": {"en": pancakes()}}])

        dish = Image.objects.get(file_hash=Path(DISH).stem)
        self.assertEqual(
            (dish.title, dish.description, dish.collection),
            ("Dish", "Golden pancakes", Collection.get_first_root_node()),
        )
        self.assertEqual(dish.file_size, len(DISH_BYTES))
        self.assertTrue(default_storage.exists(dish.file.name))
        with dish.open_file() as stored:
            self.assertEqual(stored.read(), DISH_BYTES)

    def test_pictures_are_set_on_the_page(self):
        self.import_groups([{"translations": {"en": pancakes()}}])

        page = RecipePage.objects.get(slug="pancakes")
        self.assertEqual(page.main_picture.title, "Dish")
        self.assertEqual(step_pictures_of(page), [[("Mix", "Stir")], [("Dish", "")]])

    def test_one_file_named_by_several_pictures_yields_one_image(self):
        self.import_groups([{"translations": {"en": pancakes()}}])

        self.assertEqual(Image.objects.count(), 2)

    def test_existing_image_with_matching_hash_is_reused_unchanged(self):
        existing = Image.objects.create(
            title="Kept title",
            description="Kept alt",
            file=get_test_image_file(filename="kept.png", colour="red", size=(8, 8)),
        )
        existing.get_file_hash()
        files_before = media_files()

        self.import_groups([{"translations": {"en": pancakes()}}])

        page = RecipePage.objects.get(slug="pancakes")
        self.assertEqual(page.main_picture.pk, existing.pk)
        existing.refresh_from_db()
        self.assertEqual(
            (existing.title, existing.description), ("Kept title", "Kept alt")
        )
        self.assertEqual(Image.objects.count(), 2)
        self.assertEqual(len(media_files() - files_before), 1)

    def test_rerunning_the_import_creates_no_images_and_updates_pages(self):
        groups = [{"translations": {"en": pancakes()}}]
        self.import_groups(groups)
        page_id = RecipePage.objects.get(slug="pancakes").pk
        files_before = media_files()

        result = self.import_groups(groups)

        self.assertEqual(Image.objects.count(), 2)
        self.assertEqual(media_files(), files_before)
        self.assertEqual([summary["id"] for summary in result.updated], [page_id])
        self.assertEqual(result.created, [])

    def test_groups_without_pictures_keep_existing_pictures_by_position(self):
        create_recipe_with_pictures("pancakes")
        self.write_archive({})

        steps = [{"text": "<p>Mix.</p>"}, {"text": "<p>Fry.</p>"}]

        self.import_groups(
            [{"translations": {"en": translation("pancakes", steps=steps)}}]
        )

        page = RecipePage.objects.get(slug="pancakes")
        self.assertEqual(page.main_picture.title, "dish")
        self.assertEqual(
            step_pictures_of(page), [[("step-1", "Mix")], [("step-2", "Fry")]]
        )


class ImportFailureTests(ImportWithImagesTestCase):
    def test_failing_recipe_leaves_no_image_rows_or_files(self):
        for slug, language_code in (("waffles", "en"), ("waffeln", "de")):
            HomePage.objects.get(locale__language_code=language_code).add_child(
                instance=RecipePage(title=slug, slug=slug)
            )
        files_before = media_files()
        clashing_group = {
            "translations": {"en": translation("waffles"), "de": translation("waffeln")}
        }

        with self.assertRaises(RecipeImportError):
            self.import_groups([{"translations": {"en": pancakes()}}, clashing_group])

        self.assertEqual(Image.objects.count(), 0)
        self.assertEqual(media_files(), files_before)
        self.assertFalse(RecipePage.objects.filter(slug="pancakes").exists())

    def test_archive_error_writes_nothing(self):
        self.write_archive({DISH: DISH_BYTES})
        files_before = media_files()

        with self.assertRaises(ImageArchiveError) as context:
            self.import_groups([{"translations": {"en": pancakes()}}])

        self.assertEqual(context.exception.file_name, MIX)
        self.assertEqual(Image.objects.count(), 0)
        self.assertEqual(media_files(), files_before)
        self.assertFalse(RecipePage.objects.filter(slug="pancakes").exists())


class ImportCommandImagesTests(ImportWithImagesTestCase):
    def run_command(self, *options: str) -> None:
        json_path = self.archive_path.with_name("recipes.json")
        json_path.write_text(
            json.dumps({"recipes": [{"translations": {"en": pancakes()}}]}),
            encoding="utf-8",
        )
        call_command("import_recipes", str(json_path), *options, stdout=StringIO())

    def test_images_option_imports_recipes_with_pictures(self):
        self.run_command("--images", str(self.archive_path))

        page = RecipePage.objects.get(slug="pancakes")
        self.assertEqual(page.main_picture.title, "Dish")

    def test_archive_error_fails_naming_the_file(self):
        self.write_archive({DISH: DISH_BYTES})

        with self.assertRaisesMessage(CommandError, MIX):
            self.run_command("--images", str(self.archive_path))

        self.assertFalse(RecipePage.objects.filter(slug="pancakes").exists())

    def test_file_that_is_not_a_zip_archive_fails_cleanly(self):
        self.archive_path.write_bytes(b"not a zip archive")

        with self.assertRaisesMessage(CommandError, "images.zip"):
            self.run_command("--images", str(self.archive_path))

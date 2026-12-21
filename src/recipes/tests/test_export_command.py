import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse
from wagtail.images.models import Image

from recipes.models import RecipePage
from recipes.picture_files import picture_file_names
from recipes.serializers import BulkUploadSerializer
from recipes.tests.picture_fixtures import step_blocks
from recipes.tests.test_sample_export import create_image, create_translation


def create_ticked_pancakes() -> RecipePage:
    main, mix = create_image("dish", "Golden"), create_image("mix", "Mixing")
    return create_translation(
        "pancakes",
        include_in_sample=True,
        main_picture=main,
        steps=step_blocks([("<p>Mix.</p>", [(mix, "Stir")])]),
    )


class ExportCommandTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.json_path = self.directory / "recipes.json"
        self.zip_path = self.directory / "images.zip"

    def export(self) -> None:
        call_command("export_recipes", self.json_path, self.zip_path, stdout=StringIO())

    def exported_groups(self) -> list:
        return json.loads(self.json_path.read_text(encoding="utf-8"))["recipes"]

    def test_archive_holds_one_original_per_named_image(self):
        create_ticked_pancakes()

        self.export()

        names = picture_file_names(self.exported_groups())
        with ZipFile(self.zip_path) as archive:
            self.assertEqual(set(archive.namelist()), names)
            self.assertEqual(len(names), 2)
            for image in Image.objects.all():
                (name,) = (n for n in names if n.startswith(image.get_file_hash()))
                image.file.open("rb")
                self.assertEqual(archive.read(name), image.file.read())

    def test_unreadable_image_is_left_out_with_a_warning(self):
        create_ticked_pancakes()
        broken = Image.objects.get(title="mix")
        default_storage.delete(broken.file.name)

        with self.assertLogs("recipes", "WARNING") as logs:
            self.export()

        self.assertIn(str(broken.pk), logs.output[0])
        (translation,) = self.exported_groups()[0]["translations"].values()
        self.assertEqual(translation["steps"][0]["pictures"], [])
        self.assertIsNotNone(translation["main_picture"])
        with ZipFile(self.zip_path) as archive:
            self.assertEqual(len(archive.namelist()), 1)

    def test_nothing_ticked_fails_without_writing_files(self):
        create_translation("pancakes")

        with self.assertRaisesMessage(CommandError, "No recipe"):
            self.export()

        self.assertEqual(list(self.directory.iterdir()), [])

    def test_failure_partway_leaves_no_files(self):
        create_ticked_pancakes()
        self.json_path.write_text("old")

        with (
            patch("recipes.sample_files.json.dump", side_effect=RuntimeError("boom")),
            self.assertRaises(RuntimeError),
        ):
            self.export()

        self.assertEqual(self.json_path.read_text(), "old")
        self.assertEqual([p.name for p in self.directory.iterdir()], ["recipes.json"])

    def test_failed_json_move_removes_the_already_moved_archive(self):
        create_ticked_pancakes()
        original_replace = Path.replace

        def replace_unless_json(source: Path, target: Path) -> Path:
            if target == self.json_path:
                raise OSError("cannot move json")
            return original_replace(source, target)

        with (
            patch.object(
                Path, "replace", autospec=True, side_effect=replace_unless_json
            ),
            self.assertRaises(OSError),
        ):
            self.export()

        self.assertEqual(list(self.directory.iterdir()), [])

    def test_export_passes_the_bulk_upload_serializer(self):
        create_ticked_pancakes()

        self.export()

        serializer = BulkUploadSerializer(data={"recipes": self.exported_groups()})
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_round_trip_into_an_empty_database_reproduces_the_recipe(self):
        create_ticked_pancakes()
        self.export()
        RecipePage.objects.all().delete()
        Image.objects.all().delete()

        call_command(
            "import_recipes", self.json_path, images=self.zip_path, stdout=StringIO()
        )

        recipe = RecipePage.objects.get(slug="pancakes")
        self.assertEqual(recipe.main_picture.description, "Golden")
        (step,) = recipe.steps.raw_data
        (step_picture,) = step["value"]["pictures"]
        self.assertEqual(step_picture["value"]["caption"], "Stir")
        self.assertEqual(
            Image.objects.get(pk=step_picture["value"]["image"]).description, "Mixing"
        )
        self.assertFalse(recipe.include_in_sample)

    def test_imported_recipes_show_in_the_read_api(self):
        create_ticked_pancakes()
        self.export()
        RecipePage.objects.all().delete()
        Image.objects.all().delete()
        call_command(
            "import_recipes", self.json_path, images=self.zip_path, stdout=StringIO()
        )

        editor = get_user_model().objects.create_user(username="editor")
        editor.groups.add(Group.objects.get(name="Editors"))
        self.client.force_login(editor)
        listed = self.client.get(reverse("recipes-list"), {"locale": "en"}).data

        (recipe,) = listed
        self.assertEqual(recipe["slug"], "pancakes")
        self.assertEqual(recipe["main_picture"]["alt"], "Golden")

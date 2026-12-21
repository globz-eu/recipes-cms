import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from recipes.importer import import_recipes
from recipes.models import MAX_PICTURES_PER_STEP, RecipePage
from recipes.picture_files import (
    PICTURE_FILE_PATTERN,
    has_picture_fields,
    picture_file_name,
    picture_file_names,
)
from recipes.serializers import BulkUploadSerializer
from recipes.tests.picture_fixtures import create_recipe_with_pictures, step_pictures_of

User = get_user_model()

FILE_A = "a" * 40 + ".png"
FILE_B = "b" * 40 + ".jpg"
PICTURE = {"file": FILE_A, "title": "Dish"}


def payload(**translation_fields) -> dict:
    translation = {"title": "Pancakes", "slug": "pancakes", **translation_fields}
    return {"recipes": [{"translations": {"en": translation}}]}


def validated_groups(data: dict) -> list:
    serializer = BulkUploadSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data["recipes"]


class PictureFileNameTests(SimpleTestCase):
    def test_file_name_joins_hash_and_extension(self):
        self.assertEqual(picture_file_name("a" * 40, "png"), FILE_A)
        self.assertEqual(picture_file_name("a" * 40, ".png"), FILE_A)

    def test_pattern_accepts_hash_with_allowed_extension(self):
        for name in [FILE_A, FILE_B, "0123456789abcdef0123456789abcdef01234567.webp"]:
            self.assertIsNotNone(PICTURE_FILE_PATTERN.fullmatch(name), name)

    def test_pattern_rejects_other_names(self):
        for name in [
            "a" * 39 + ".png",
            "a" * 41 + ".png",
            "A" * 40 + ".png",
            "a" * 40 + ".txt",
            "a" * 40,
            "../" + FILE_A,
            "dir/" + FILE_A,
            FILE_A + ".png",
        ]:
            self.assertIsNone(PICTURE_FILE_PATTERN.fullmatch(name), name)


class SerializerPictureInputTests(SimpleTestCase):
    def test_main_picture_and_step_pictures_are_accepted(self):
        data = payload(
            main_picture={**PICTURE, "alt": "A dish"},
            steps=[{"text": "<p>Mix.</p>", "pictures": [{**PICTURE, "caption": "Hi"}]}],
        )

        translation = validated_groups(data)[0]["translations"]["en"]

        self.assertEqual(
            translation["main_picture"],
            {"file": FILE_A, "title": "Dish", "alt": "A dish"},
        )
        self.assertEqual(
            translation["steps"][0]["pictures"],
            [{"file": FILE_A, "title": "Dish", "alt": "", "caption": "Hi"}],
        )

    def test_alt_and_caption_default_to_empty(self):
        data = payload(
            steps=[{"text": "", "pictures": [PICTURE]}], main_picture=PICTURE
        )

        translation = validated_groups(data)[0]["translations"]["en"]

        self.assertEqual(translation["main_picture"]["alt"], "")
        self.assertEqual(translation["steps"][0]["pictures"][0]["caption"], "")

    def test_main_picture_may_be_null(self):
        translation = validated_groups(payload(main_picture=None))[0]["translations"][
            "en"
        ]

        self.assertIsNone(translation["main_picture"])

    def test_absent_picture_fields_stay_absent(self):
        translation = validated_groups(payload(steps=[{"text": "<p>Mix.</p>"}]))[0][
            "translations"
        ]["en"]

        self.assertNotIn("main_picture", translation)
        self.assertNotIn("pictures", translation["steps"][0])
        self.assertFalse(has_picture_fields(translation))

    def test_empty_step_pictures_count_as_picture_fields(self):
        translation = validated_groups(payload(steps=[{"text": "", "pictures": []}]))[
            0
        ]["translations"]["en"]

        self.assertTrue(has_picture_fields(translation))

    def test_bad_file_name_is_rejected(self):
        serializer = BulkUploadSerializer(
            data=payload(main_picture={"file": "../x.png", "title": "Dish"})
        )

        self.assertFalse(serializer.is_valid())

    def test_too_many_step_pictures_are_rejected(self):
        pictures = [PICTURE] * (MAX_PICTURES_PER_STEP + 1)
        serializer = BulkUploadSerializer(
            data=payload(steps=[{"text": "<p>Mix.</p>", "pictures": pictures}])
        )

        self.assertFalse(serializer.is_valid())

    def test_missing_title_is_rejected(self):
        serializer = BulkUploadSerializer(data=payload(main_picture={"file": FILE_A}))

        self.assertFalse(serializer.is_valid())

    def test_file_names_are_collected_from_all_pictures(self):
        data = payload(
            main_picture=PICTURE,
            steps=[{"text": "", "pictures": [{"file": FILE_B, "title": "B"}]}],
        )

        self.assertEqual(picture_file_names(validated_groups(data)), {FILE_A, FILE_B})

    def test_file_names_are_empty_without_pictures(self):
        data = payload(main_picture=None, steps=[{"text": "", "pictures": []}])

        self.assertEqual(picture_file_names(validated_groups(data)), set())


class ApiRejectsPicturesTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(
            User.objects.create_superuser(username="admin", password="testpass123")
        )

    def upload(self, data):
        return self.client.post(reverse("recipes-bulk-upload"), data, format="json")

    def test_main_picture_is_rejected_naming_field_and_command(self):
        response = self.upload(payload(main_picture=PICTURE))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            list(response.data), ["recipes[0].translations.en.main_picture"]
        )
        self.assertIn("import_recipes --images", str(response.data))
        self.assertFalse(RecipePage.objects.filter(slug="pancakes").exists())

    def test_null_main_picture_is_rejected(self):
        response = self.upload(payload(main_picture=None))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_step_pictures_are_rejected_naming_field(self):
        steps = [{"text": ""}, {"text": "", "pictures": []}]

        response = self.upload(payload(steps=steps))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            list(response.data), ["recipes[0].translations.en.steps[1].pictures"]
        )

    def test_upload_without_picture_fields_is_unchanged(self):
        response = self.upload(payload(steps=[{"text": "<p>Mix.</p>"}]))

        self.assertEqual(response.status_code, status.HTTP_200_OK)


class ImportCommandPictureInputTests(APITestCase):
    def run_command(self, data: dict) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recipes.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            call_command("import_recipes", str(path), stdout=StringIO())

    def test_json_naming_picture_files_fails_before_any_write(self):
        with self.assertRaisesMessage(CommandError, "--images"):
            self.run_command(payload(main_picture=PICTURE))

        self.assertFalse(RecipePage.objects.filter(slug="pancakes").exists())

    def test_json_without_picture_files_imports(self):
        self.run_command(payload(main_picture=None))

        self.assertTrue(RecipePage.objects.filter(slug="pancakes").exists())


class PicturesKeptByPositionTests(APITestCase):
    def test_import_without_picture_fields_keeps_pictures(self):
        recipe = create_recipe_with_pictures("pancakes")
        steps = [{"text": "<p>Mix.</p>"}, {"text": "<p>Fry.</p>"}]

        import_recipes(validated_groups(payload(steps=steps)))

        page = RecipePage.objects.get(pk=recipe.pk)
        self.assertEqual(page.main_picture.title, "dish")
        self.assertEqual(
            step_pictures_of(page), [[("step-1", "Mix")], [("step-2", "Fry")]]
        )

import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from wagtail.images.models import Image

from recipes.importer import import_recipes
from recipes.models import RecipePage
from recipes.serializers import BulkUploadSerializer
from recipes.tests.picture_fixtures import (
    create_image,
    create_recipe_with_pictures,
    step_blocks,
    step_pictures_of,
)

User = get_user_model()


def update_with_steps(*texts: str) -> dict:
    steps = [{"text": text} for text in texts]
    translation = {"title": "Pancakes", "slug": "pancakes", "steps": steps}
    return {"recipes": [{"translations": {"en": translation}}]}


UPDATE = update_with_steps("<p>Mix.</p>", "<p>Fry.</p>")


class PicturesSurviveImportTests(APITestCase):
    def setUp(self):
        self.recipe = create_recipe_with_pictures("pancakes")

    def assert_pictures_kept(self):
        page = RecipePage.objects.get(pk=self.recipe.pk)
        self.assertEqual(page.main_picture.title, "dish")
        revision = page.get_latest_revision_as_object()
        self.assertEqual(revision.main_picture.title, "dish")
        self.assertEqual(
            step_pictures_of(page), [[("step-1", "Mix")], [("step-2", "Fry")]]
        )
        self.assertEqual(step_pictures_of(revision), step_pictures_of(page))

    def test_import_service_keeps_pictures(self):
        serializer = BulkUploadSerializer(data=UPDATE)
        serializer.is_valid(raise_exception=True)

        result = import_recipes(serializer.validated_data["recipes"])

        self.assertEqual(len(result.updated), 1)
        self.assert_pictures_kept()

    def test_import_command_keeps_pictures(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recipes.json"
            path.write_text(json.dumps(UPDATE), encoding="utf-8")
            call_command("import_recipes", str(path), stdout=StringIO())

        self.assert_pictures_kept()

    def test_bulk_upload_keeps_pictures(self):
        self.client.force_authenticate(
            User.objects.create_superuser(username="admin", password="testpass123")
        )

        response = self.client.post(
            reverse("recipes-bulk-upload"), UPDATE, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["updated"]), 1)
        self.assert_pictures_kept()


class StepPicturesImportTests(APITestCase):
    def setUp(self):
        self.recipe = create_recipe_with_pictures("pancakes")
        self.client.force_authenticate(
            User.objects.create_superuser(username="admin", password="testpass123")
        )

    def upload(self, payload):
        return self.client.post(reverse("recipes-bulk-upload"), payload, format="json")

    def latest_page(self) -> RecipePage:
        return RecipePage.objects.get(pk=self.recipe.pk)

    def test_step_n_gets_new_text_and_keeps_its_pictures_and_id(self):
        step_ids = [step.id for step in self.recipe.steps]

        response = self.upload(update_with_steps("<p>Whisk.</p>", "<p>Bake.</p>"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        page = self.latest_page()
        self.assertEqual(
            [step.value["text"].source for step in page.steps],
            ["<p>Whisk.</p>", "<p>Bake.</p>"],
        )
        self.assertEqual([step.id for step in page.steps], step_ids)
        self.assertEqual(
            step_pictures_of(page), [[("step-1", "Mix")], [("step-2", "Fry")]]
        )

    def test_pictures_of_dropped_steps_move_to_the_new_last_step(self):
        response = self.upload(update_with_steps("<p>Mix and fry.</p>"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            step_pictures_of(self.latest_page()),
            [[("step-1", "Mix"), ("step-2", "Fry")]],
        )

    def test_pictures_of_an_unpublished_draft_are_kept(self):
        draft = self.latest_page()
        draft.steps = step_blocks(
            [
                (
                    "<p>Mix the batter.</p>",
                    [
                        (Image.objects.get(title="step-1"), "Mix"),
                        (create_image("draft-only"), "Draft"),
                    ],
                ),
                ("<p>Fry.</p>", [(Image.objects.get(title="step-2"), "Fry")]),
            ]
        )
        draft.save_revision()

        response = self.upload(UPDATE)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        revision = self.latest_page().get_latest_revision_as_object()
        self.assertEqual(
            step_pictures_of(revision),
            [[("step-1", "Mix"), ("draft-only", "Draft")], [("step-2", "Fry")]],
        )

    def test_removing_steps_with_pictures_is_rejected(self):
        revision_count = self.recipe.revisions.count()
        no_steps = {"title": "Pancakes", "slug": "pancakes"}
        for translation in [no_steps, {**no_steps, "steps": []}]:
            with self.subTest(translation=translation):
                response = self.upload(
                    {"recipes": [{"translations": {"en": translation}}]}
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                [message] = response.data["recipes"][0]["translations"]["en"]
                self.assertIn("'pancakes' (en)", message)
                self.assertIn("2 step picture", message)
                page = self.latest_page()
                self.assertEqual(len(page.steps), 2)
                self.assertEqual(page.revisions.count(), revision_count)

    def test_shrinking_past_the_picture_limit_is_rejected(self):
        image = create_image("many")
        self.recipe.steps = step_blocks(
            [("<p>A</p>", [(image, "")] * 10), ("<p>B</p>", [(image, "")])]
        )
        self.recipe.save_revision().publish()

        response = self.upload(update_with_steps("<p>A and B</p>"))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        [message] = response.data["recipes"][0]["translations"]["en"]
        self.assertIn("11 pictures", message)
        self.assertEqual(len(self.latest_page().steps), 2)

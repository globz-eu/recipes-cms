from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from recipes.models import MAX_STEPS, RecipePage

User = get_user_model()


def upload_of(translation: dict) -> dict:
    return {"recipes": [{"translations": {"en": {"title": "Pancakes", **translation}}}]}


class StepUploadTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(
            User.objects.create_superuser(username="admin", password="testpass123")
        )

    def upload(self, translation: dict):
        return self.client.post(
            reverse("recipes-bulk-upload"), upload_of(translation), format="json"
        )

    def test_new_recipe_gets_the_steps_without_pictures(self):
        steps = [{"text": "<p>Mix.</p>"}, {"text": "<p>Fry.</p>"}]

        response = self.upload({"steps": steps})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        page = RecipePage.objects.get(slug="pancakes")
        self.assertEqual(
            [step["value"] for step in page.steps.raw_data],
            [
                {"text": "<p>Mix.</p>", "pictures": []},
                {"text": "<p>Fry.</p>", "pictures": []},
            ],
        )

    def test_preparation_is_rejected_with_a_hint_to_use_steps(self):
        for preparation in ["<p>Mix.</p>", ""]:
            with self.subTest(preparation=preparation):
                response = self.upload({"preparation": preparation})

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                errors = response.data["recipes"][0]["translations"]["en"]
                self.assertIn("steps", str(errors["preparation"]))
                self.assertFalse(RecipePage.objects.exists())

    def test_image_embed_is_stripped_from_step_text(self):
        text = '<p>Mix.</p><embed embedtype="image" id="1" format="fullwidth" alt=""/>'

        self.upload({"steps": [{"text": text}]})

        [step] = RecipePage.objects.get(slug="pancakes").steps.raw_data
        self.assertEqual(step["value"]["text"], "<p>Mix.</p>")

    def test_more_than_the_maximum_of_steps_is_rejected(self):
        steps = [{"text": f"<p>{number}</p>"} for number in range(MAX_STEPS + 1)]

        response = self.upload({"steps": steps})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(RecipePage.objects.exists())

    def test_the_maximum_of_steps_is_accepted(self):
        steps = [{"text": f"<p>{number}</p>"} for number in range(MAX_STEPS)]

        response = self.upload({"steps": steps})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(RecipePage.objects.get(slug="pancakes").steps), MAX_STEPS)

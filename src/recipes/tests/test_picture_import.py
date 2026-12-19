import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from recipes.importer import import_recipes
from recipes.models import RecipePage
from recipes.serializers import BulkUploadSerializer
from recipes.tests.picture_fixtures import create_recipe_with_pictures, gallery_of

User = get_user_model()

UPDATE = {
    "recipes": [{"translations": {"en": {"title": "Pancakes", "slug": "pancakes"}}}]
}


class PicturesSurviveImportTests(APITestCase):
    def setUp(self):
        self.recipe = create_recipe_with_pictures("pancakes")

    def assert_pictures_kept(self):
        page = RecipePage.objects.get(pk=self.recipe.pk)
        self.assertEqual(page.main_picture.title, "dish")
        self.assertEqual(gallery_of(page), [("step-1", "Mix"), ("step-2", "Fry")])
        revision = page.get_latest_revision_as_object()
        self.assertEqual(revision.main_picture.title, "dish")
        self.assertEqual(gallery_of(revision), gallery_of(page))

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

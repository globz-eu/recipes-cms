from django.test import TestCase
from django.urls import reverse
from wagtail.images.models import Image
from wagtail.models import Locale
from wagtail.test.utils import WagtailTestUtils
from wagtail.test.utils.form_data import querydict_from_html

from home.models import HomePage
from recipes.models import RecipePage
from recipes.tests.picture_fixtures import (
    create_image,
    create_recipe_with_pictures,
    step_blocks,
    step_pictures_of,
)


class PictureAdminTests(WagtailTestUtils, TestCase):
    def setUp(self):
        self.login()
        self.recipe = RecipePage(title="Pancakes", slug="pancakes")
        HomePage.objects.get(locale__language_code="en").add_child(instance=self.recipe)
        self.edit_url = reverse("wagtailadmin_pages:edit", args=[self.recipe.pk])

    def edit_form(self):
        response = self.client.get(self.edit_url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        return querydict_from_html(html, form_id="page-edit-form").dict()

    def test_edit_view_shows_main_picture(self):
        self.assertIn("main_picture", self.edit_form())

    def test_publish_stores_main_picture(self):
        form = {
            **self.edit_form(),
            "main_picture": create_image("dish").pk,
            "steps-count": "0",
            "action-publish": "action-publish",
        }

        response = self.client.post(self.edit_url, form)

        self.assertEqual(response.status_code, 302)
        page = RecipePage.objects.get(pk=self.recipe.pk)
        self.assertEqual(page.main_picture.title, "dish")


class PictureTranslationTests(TestCase):
    def setUp(self):
        self.recipe = create_recipe_with_pictures()
        self.german = self.recipe.copy_for_translation(
            Locale.objects.get(language_code="de")
        )

    def test_translation_copies_pictures(self):
        self.assertEqual(self.german.main_picture, self.recipe.main_picture)
        self.assertEqual(step_pictures_of(self.german), step_pictures_of(self.recipe))

    def test_changing_translation_steps_leaves_source_unchanged(self):
        self.german.steps = step_blocks(
            [("<p>Rühren.</p>", [(create_image("schritt"), "Rühren")])]
        )
        self.german.save_revision().publish()

        self.recipe.refresh_from_db()
        self.assertEqual(
            step_pictures_of(self.recipe), [[("step-1", "Mix")], [("step-2", "Fry")]]
        )


class PictureDeletionTests(WagtailTestUtils, TestCase):
    def setUp(self):
        self.login()
        self.recipe = create_recipe_with_pictures()

    def assert_recipe_loads(self):
        edit_url = reverse("wagtailadmin_pages:edit", args=[self.recipe.pk])
        self.assertEqual(self.client.get(edit_url).status_code, 200)
        detail_url = reverse("recipes-detail", kwargs={"pk": self.recipe.pk})
        self.assertEqual(self.client.get(detail_url).status_code, 200)

    def test_deleting_main_image_clears_main_picture(self):
        self.recipe.main_picture.delete()

        self.recipe.refresh_from_db()
        self.assertIsNone(self.recipe.main_picture)
        self.assert_recipe_loads()

    def test_deleting_step_image_keeps_the_step(self):
        self.recipe.steps[0].value["pictures"][0]["image"].delete()

        page = RecipePage.objects.get(pk=self.recipe.pk)
        self.assertEqual(len(page.steps), 2)
        self.assertIsNone(page.steps[0].value["pictures"][0]["image"])
        self.assert_recipe_loads()

    def test_publishing_revision_with_deleted_step_image(self):
        revision = self.recipe.save_revision()
        self.recipe.steps[0].value["pictures"][0]["image"].delete()

        revision.publish()

        page = RecipePage.objects.get(pk=self.recipe.pk)
        self.assertIsNone(page.steps[0].value["pictures"][0]["image"])
        self.assertEqual(page.steps[1].value["pictures"][0]["image"].title, "step-2")

    def test_deleting_recipe_keeps_its_step_images(self):
        self.recipe.delete()

        self.assertFalse(RecipePage.objects.filter(pk=self.recipe.pk).exists())
        self.assertTrue(Image.objects.filter(title="step-1").exists())

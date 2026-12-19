from django.test import TestCase
from django.urls import reverse
from wagtail.models import Locale
from wagtail.test.utils import WagtailTestUtils
from wagtail.test.utils.form_data import (
    inline_formset,
    nested_form_data,
    querydict_from_html,
)

from home.models import HomePage
from recipes.models import RecipeGalleryPicture, RecipePage
from recipes.tests.picture_fixtures import (
    create_image,
    create_recipe_with_pictures,
    gallery_of,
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

    def publish(self, form):
        response = self.client.post(
            self.edit_url, {**form, "action-publish": "action-publish"}
        )
        self.assertEqual(response.status_code, 302)
        return RecipePage.objects.get(pk=self.recipe.pk)

    def publish_pictures(self):
        main, first, second = (create_image(t) for t in ("dish", "step-1", "step-2"))
        form = self.edit_form()
        form.update(
            nested_form_data(
                {
                    "main_picture": main.pk,
                    "gallery": inline_formset(
                        [
                            {"image": first.pk, "caption": "Mix"},
                            {"image": second.pk, "caption": "Fry"},
                        ]
                    ),
                }
            )
        )
        return self.publish(form)

    def test_edit_view_shows_main_picture_and_gallery(self):
        form = self.edit_form()

        self.assertIn("main_picture", form)
        self.assertEqual(form["gallery-TOTAL_FORMS"], "0")
        self.assertContains(self.client.get(self.edit_url), "Gallery")

    def test_publish_stores_pictures_in_form_order(self):
        page = self.publish_pictures()

        self.assertEqual(page.main_picture.title, "dish")
        self.assertEqual(gallery_of(page), [("step-1", "Mix"), ("step-2", "Fry")])

    def test_reorder_and_delete_gallery_entries(self):
        self.publish_pictures()
        form = self.edit_form()
        form["gallery-0-ORDER"] = "2"
        form["gallery-1-ORDER"] = "1"

        page = self.publish(form)
        self.assertEqual(gallery_of(page), [("step-2", "Fry"), ("step-1", "Mix")])

        form = self.edit_form()
        form["gallery-0-DELETE"] = "1"
        page = self.publish(form)

        self.assertEqual(gallery_of(page), [("step-1", "Mix")])


class PictureTranslationTests(TestCase):
    def setUp(self):
        self.recipe = create_recipe_with_pictures()
        self.german = self.recipe.copy_for_translation(
            Locale.objects.get(language_code="de")
        )

    def test_translation_copies_pictures(self):
        self.assertEqual(self.german.main_picture, self.recipe.main_picture)
        self.assertEqual(gallery_of(self.german), gallery_of(self.recipe))
        self.assertNotEqual(
            {p.pk for p in self.german.gallery.all()},
            {p.pk for p in self.recipe.gallery.all()},
        )

    def test_changing_translation_gallery_leaves_source_unchanged(self):
        self.german.gallery = [
            RecipeGalleryPicture(image=create_image("schritt"), caption="Rühren")
        ]
        self.german.save_revision().publish()

        self.assertEqual(
            gallery_of(self.recipe), [("step-1", "Mix"), ("step-2", "Fry")]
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

    def test_deleting_gallery_image_removes_its_entry(self):
        RecipeGalleryPicture.objects.get(caption="Mix").image.delete()

        self.assertEqual(gallery_of(self.recipe), [("step-2", "Fry")])
        self.assert_recipe_loads()

    def test_publishing_revision_with_deleted_gallery_image(self):
        revision = self.recipe.save_revision()
        RecipeGalleryPicture.objects.get(caption="Mix").image.delete()

        revision.publish()

        page = RecipePage.objects.get(pk=self.recipe.pk)
        self.assertEqual(gallery_of(page), [("step-2", "Fry")])

"""Editors mark recipes for the sample data export with `include_in_sample`."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from wagtail.test.utils import WagtailTestUtils
from wagtail.test.utils.form_data import (
    nested_form_data,
    querydict_from_html,
    streamfield,
)

from home.models import HomePage
from recipes.models import RecipePage

BEFORE_SAMPLE_FLAG = ("recipes", "0006_remove_preparation_and_gallery")
CHECKBOX_LABEL = "Include in sample data"


def english_homepage():
    return HomePage.objects.get(locale__language_code="en")


class SampleFlagAdminTests(WagtailTestUtils, TestCase):
    def setUp(self):
        self.login()
        self.recipe = RecipePage(title="Pancakes", slug="pancakes")
        english_homepage().add_child(instance=self.recipe)
        self.recipe.save_revision().publish()
        self.edit_url = reverse("wagtailadmin_pages:edit", args=[self.recipe.pk])

    def form_of(self, url, form_id):
        response = self.client.get(url)
        self.assertContains(response, CHECKBOX_LABEL)
        return querydict_from_html(response.content.decode(), form_id=form_id)

    def test_new_page_form_shows_the_checkbox_unticked(self):
        add_url = reverse(
            "wagtailadmin_pages:add",
            args=["recipes", "recipepage", english_homepage().pk],
        )

        form = self.form_of(add_url, "page-edit-form")

        self.assertNotIn("include_in_sample", form)

    def test_existing_page_form_shows_the_checkbox_unticked(self):
        form = self.form_of(self.edit_url, "page-edit-form")

        self.assertNotIn("include_in_sample", form)

    def test_ticking_and_saving_keeps_the_value(self):
        form = {
            **self.form_of(self.edit_url, "page-edit-form").dict(),
            **nested_form_data({"steps": streamfield([])}),
        }

        response = self.client.post(
            self.edit_url,
            {**form, "include_in_sample": "on", "action-publish": "action-publish"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(RecipePage.objects.get(pk=self.recipe.pk).include_in_sample)
        reloaded = self.form_of(self.edit_url, "page-edit-form")
        self.assertIn("include_in_sample", reloaded)


class SampleFlagMigrationTests(TransactionTestCase):
    serialized_rollback = True

    def setUp(self):
        self.recipes = [
            self.create_ticked_recipe(homepage) for homepage in HomePage.objects.all()
        ]
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate_forward)
        self.executor.migrate([BEFORE_SAMPLE_FLAG])

    def create_ticked_recipe(self, homepage):
        recipe = RecipePage(title="Pancakes", slug="pancakes", include_in_sample=True)
        homepage.add_child(instance=recipe)
        recipe.save_revision().publish()
        return recipe

    def migrate_forward(self):
        self.executor.loader.build_graph()
        self.executor.migrate(self.executor.loader.graph.leaf_nodes("recipes"))

    def test_existing_recipes_are_left_unticked(self):
        self.migrate_forward()

        self.assertEqual(len(self.recipes), 4)
        self.assertEqual(
            set(RecipePage.objects.values_list("include_in_sample", flat=True)),
            {False},
        )

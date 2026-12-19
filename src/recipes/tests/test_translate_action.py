from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse
from wagtail.models import Locale

from recipes.models import RecipePage
from recipes.tests.picture_fixtures import (
    create_recipe_with_pictures,
    step_pictures_of,
)

User = get_user_model()


class TranslateActionTests(TestCase):
    def setUp(self):
        self.recipe = create_recipe_with_pictures()
        self.german = Locale.objects.get(language_code="de")
        self.translate_url = reverse(
            "simple_translation:submit_page_translation", args=[self.recipe.pk]
        )

    def login_in_group(self, group_name):
        user = User.objects.create_user(username=group_name.lower())
        user.groups.add(Group.objects.get(name=group_name))
        self.client.force_login(user)

    def assert_edit_page_shows_translate(self):
        edit_url = reverse("wagtailadmin_pages:edit", args=[self.recipe.pk])
        response = self.client.get(edit_url)

        self.assertContains(response, self.translate_url)
        self.assertContains(response, "Translate")

    def test_editor_sees_translate_button(self):
        self.login_in_group("Editors")

        self.assert_edit_page_shows_translate()

    def test_moderator_sees_translate_button(self):
        self.login_in_group("Moderators")

        self.assert_edit_page_shows_translate()

    def test_editor_creates_german_draft_with_pictures(self):
        self.login_in_group("Editors")

        response = self.client.post(self.translate_url, {"locales": [self.german.pk]})

        german = RecipePage.objects.get(locale=self.german)
        self.assertRedirects(
            response, reverse("wagtailadmin_pages:edit", args=[german.pk])
        )
        self.assertFalse(german.live)
        self.assertEqual(german.translation_key, self.recipe.translation_key)
        self.assertEqual(german.main_picture, self.recipe.main_picture)
        self.assertEqual(
            [step.value["text"].source for step in german.steps],
            ["<p>Mix the batter.</p>", "<p>Fry.</p>"],
        )
        self.assertEqual(step_pictures_of(german), step_pictures_of(self.recipe))

    def test_user_without_permission_is_refused(self):
        user = User.objects.create_user(username="reader")
        user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="wagtailadmin", codename="access_admin"
            )
        )
        self.client.force_login(user)

        response = self.client.post(self.translate_url, {"locales": [self.german.pk]})

        # Wagtail admin answers PermissionDenied with a redirect to the dashboard
        self.assertRedirects(response, reverse("wagtailadmin_home"))
        self.assertFalse(RecipePage.objects.filter(locale=self.german).exists())

    def test_editor_without_submit_translation_permission_is_refused(self):
        editors = Group.objects.get(name="Editors")
        editors.permissions.remove(
            Permission.objects.get(
                content_type__app_label="simple_translation",
                codename="submit_translation",
            )
        )
        self.login_in_group("Editors")

        response = self.client.post(self.translate_url, {"locales": [self.german.pk]})

        self.assertRedirects(response, reverse("wagtailadmin_home"))
        self.assertFalse(RecipePage.objects.filter(locale=self.german).exists())

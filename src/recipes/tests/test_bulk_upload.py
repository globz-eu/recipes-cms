import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from wagtail.models import Locale, Page

from home.models import HomePage
from recipes import importer
from recipes.models import RecipeIngredient, RecipePage
from recipes.serializers import MAX_UPLOAD_SIZE, PayloadTooLarge, check_body_size

User = get_user_model()

URL = reverse("recipes-bulk-upload")


def json_body_of_size(size: int) -> bytes:
    """A valid upload body of exactly `size` bytes, padded via the step text."""
    empty = json.dumps(pancakes(en={**EN_PANCAKES, "steps": [{"text": ""}]}))
    padding = "a" * (size - len(empty))
    return json.dumps(
        pancakes(en={**EN_PANCAKES, "steps": [{"text": padding}]})
    ).encode()


def pancakes(**translations):
    return {"recipes": [{"translations": translations}]}


EN_PANCAKES = {
    "title": "Pancakes",
    "slug": "pancakes",
    "steps": [{"text": "<p>Mix and fry.</p>"}],
    "preparation_time": 10,
    "cooking_time": 15,
    "number_of_people": 4,
    "ingredients": [
        {"quantity": 200, "unit": "g", "name": "Flour"},
        {"quantity": 300, "unit": "ml", "name": "Milk"},
        {"name": "Salt"},
    ],
}
DE_PANCAKES = {
    "title": "Pfannkuchen",
    "ingredients": [{"quantity": 200, "unit": "g", "name": "Mehl"}],
}
FR_PANCAKES = {"title": "Crêpes", "ingredients": [{"name": "Farine"}]}


def step_texts_of(page: RecipePage) -> list[str]:
    return [step["value"]["text"] for step in page.steps.raw_data]


def create_user(username: str, *groups: str):
    user = User.objects.create_user(
        username=username, email=f"{username}@test.com", password="testpass123"
    )
    user.groups.add(*Group.objects.filter(name__in=groups))
    return user


class LocaleSetUpTests(APITestCase):
    def test_translated_homepages_exist(self):
        en_home = HomePage.objects.get(locale__language_code="en", depth=2)
        for code in ["de", "fr", "nl"]:
            homepage = HomePage.objects.get(locale__language_code=code)
            self.assertEqual(homepage.translation_key, en_home.translation_key)
            self.assertEqual(homepage.get_parent().depth, 1)

    def test_default_locale_is_en(self):
        self.assertEqual(Locale.get_default().language_code, "en")


class BulkUploadTests(APITestCase):
    def setUp(self):
        # Editors may use the API but only save drafts; Moderators may also
        # publish (Wagtail's default page permissions)
        self.moderator_user = create_user("moderator", "Editors", "Moderators")
        self.editor_user = create_user("editor", "Editors")
        self.regular_user = create_user("regular")
        self.homepages = {
            code: HomePage.objects.filter(locale__language_code=code)
            .order_by("path")
            .first()
            for code in ["en", "de", "fr", "nl"]
        }

    def upload_json(self, payload, user=None):
        self.client.force_authenticate(user=user or self.moderator_user)
        return self.client.post(URL, payload, format="json")

    def upload_file(self, content: bytes):
        self.client.force_authenticate(user=self.moderator_user)
        file = SimpleUploadedFile("recipes.json", content, "application/json")
        return self.client.post(URL, {"file": file}, format="multipart")

    def test_multiple_homepages_in_a_locale_are_rejected(self):
        duplicate = HomePage(title="Dup", slug="dup", locale=Locale.get_default())
        with patch.object(HomePage, "clean"):
            Page.objects.get(depth=1).add_child(instance=duplicate)

        response = self.upload_json(pancakes(en=EN_PANCAKES))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn(
            "More than one homepage exists for locale 'en'.",
            response.data["non_field_errors"],
        )
        self.assertFalse(RecipePage.objects.filter(slug="pancakes").exists())

    def test_unauthenticated(self):
        response = self.client.post(URL, pancakes(en=EN_PANCAKES), format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_regular_user(self):
        self.client.force_authenticate(user=self.regular_user)
        response = self.client.post(URL, pancakes(en=EN_PANCAKES), format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_moderator_can_upload(self):
        self.client.force_authenticate(user=create_user("mod", "Moderators"))
        response = self.client.post(URL, pancakes(en=EN_PANCAKES), format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_upload_json_body(self):
        response = self.upload_json(pancakes(en=EN_PANCAKES))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["created"]), 1)
        self.assertEqual(response.data["updated"], [])
        self.assertTrue(response.data["created"][0]["live"])
        recipe = RecipePage.objects.get(slug="pancakes")
        self.assertTrue(recipe.live)
        self.assertEqual(recipe.locale.language_code, "en")
        self.assertEqual(recipe.get_parent().specific, self.homepages["en"])
        self.assertEqual(recipe.number_of_people, 4)
        self.assertEqual(
            [str(i) for i in recipe.ingredients.all()],
            ["200 g Flour", "300 ml Milk", "Salt"],
        )
        self.assertIsNotNone(recipe.latest_revision)

    def test_step_text_is_sanitized(self):
        dirty = '<p onclick="x()">Mix</p><script>alert(1)</script><a href="javascript:x()">y</a>'
        response = self.upload_json(
            pancakes(en={**EN_PANCAKES, "steps": [{"text": dirty}]})
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        [text] = step_texts_of(RecipePage.objects.get(slug="pancakes"))
        self.assertNotIn("<script", text)
        self.assertNotIn("onclick", text)
        self.assertNotIn("javascript:", text)
        self.assertIn("Mix", text)

    def test_page_link_in_step_text_is_kept(self):
        link = f'<p><a id="{self.homepages["en"].id}" linktype="page">Home</a></p>'
        self.upload_json(pancakes(en={**EN_PANCAKES, "steps": [{"text": link}]}))

        [text] = step_texts_of(RecipePage.objects.get(slug="pancakes"))
        self.assertIn('linktype="page"', text)

    def test_editor_upload_is_draft(self):
        response = self.upload_json(pancakes(en=EN_PANCAKES), user=self.editor_user)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["created"][0]["live"])
        recipe = RecipePage.objects.get(slug="pancakes")
        self.assertFalse(recipe.live)
        self.assertEqual(recipe.get_latest_revision_as_object().number_of_people, 4)

    def test_editor_update_keeps_live_content(self):
        self.upload_json(pancakes(en=EN_PANCAKES))

        response = self.upload_json(
            pancakes(en={**EN_PANCAKES, "number_of_people": 2}),
            user=self.editor_user,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        recipe = RecipePage.objects.get(slug="pancakes")
        self.assertTrue(recipe.live)
        self.assertEqual(recipe.number_of_people, 4)
        self.assertTrue(recipe.has_unpublished_changes)
        self.assertEqual(recipe.get_latest_revision_as_object().number_of_people, 2)

    def test_upload_file(self):
        content = json.dumps(pancakes(en=EN_PANCAKES)).encode()
        response = self.upload_file(content)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(RecipePage.objects.filter(slug="pancakes").exists())

    def test_upload_dutch_recipe(self):
        recipe = {"title": "Pannenkoeken", "steps": [{"text": "<p>Bak.</p>"}]}

        response = self.upload_json({"recipes": [{"translations": {"nl": recipe}}]})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        page = RecipePage.objects.get(slug="pannenkoeken")
        self.assertEqual(page.locale.language_code, "nl")
        nl_home = HomePage.objects.get(locale__language_code="nl")
        self.assertEqual(page.get_parent().pk, nl_home.pk)
        listing = self.client.get(reverse("recipes-list"), {"locale": "nl"})
        self.assertEqual([r["title"] for r in listing.data], ["Pannenkoeken"])

    def test_upload_top_level_list(self):
        response = self.upload_json([{"translations": {"en": EN_PANCAKES}}])

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_translations_are_linked(self):
        response = self.upload_json(
            pancakes(en=EN_PANCAKES, de=DE_PANCAKES, fr=FR_PANCAKES)
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        en = RecipePage.objects.get(slug="pancakes")
        de = RecipePage.objects.get(slug="pfannkuchen")
        fr = RecipePage.objects.get(slug="crêpes")
        self.assertEqual(de.get_parent().specific, self.homepages["de"])
        self.assertEqual(fr.get_parent().specific, self.homepages["fr"])
        self.assertEqual(de.locale.language_code, "de")
        self.assertEqual(
            {p.pk for p in en.get_translations(inclusive=True)},
            {en.pk, de.pk, fr.pk},
        )

    def test_reupload_updates(self):
        self.upload_json(pancakes(en=EN_PANCAKES))
        changed = {
            **EN_PANCAKES,
            "number_of_people": 2,
            "ingredients": [{"quantity": 100, "unit": "g", "name": "Flour"}],
        }
        response = self.upload_json(pancakes(en=changed))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["created"], [])
        self.assertEqual(len(response.data["updated"]), 1)
        recipe = RecipePage.objects.get(slug="pancakes")
        self.assertEqual(RecipePage.objects.filter(slug="pancakes").count(), 1)
        self.assertEqual(recipe.number_of_people, 2)
        self.assertEqual([str(i) for i in recipe.ingredients.all()], ["100 g Flour"])

    def test_add_translation_to_existing_recipe(self):
        recipe = RecipePage(
            title="Pancakes", ingredients=[RecipeIngredient(name="Flour")]
        )
        self.homepages["en"].add_child(instance=recipe)

        response = self.upload_json(pancakes(en=EN_PANCAKES, de=DE_PANCAKES))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        de = RecipePage.objects.get(slug="pfannkuchen")
        self.assertEqual(de.translation_key, recipe.translation_key)

    def test_draft(self):
        response = self.upload_json(pancakes(en={**EN_PANCAKES, "live": False}))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(RecipePage.objects.get(slug="pancakes").live)
        response = self.client.get(reverse("recipes-list"), {"locale": "en"})
        titles = [r["title"] for r in response.data]
        self.assertNotIn("Pancakes", titles)

    def assertNothingWritten(self, response):
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(RecipePage.objects.exists())

    def test_unknown_locale(self):
        response = self.upload_json(pancakes(en=EN_PANCAKES, es=DE_PANCAKES))
        self.assertNothingWritten(response)
        self.assertIn("es", str(response.data))

    def test_invalid_json_file(self):
        response = self.upload_file(b"{not json")

        self.assertNothingWritten(response)
        self.assertTrue(response.data["file"][0].startswith("Invalid JSON: "))

    def test_file_of_exactly_the_limit_is_accepted(self):
        response = self.upload_file(json_body_of_size(MAX_UPLOAD_SIZE))

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_file_over_the_limit_is_rejected(self):
        response = self.upload_file(json_body_of_size(MAX_UPLOAD_SIZE + 1))

        self.assertEqual(response.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        self.assertIn(str(MAX_UPLOAD_SIZE), response.data["file"][0])
        self.assertFalse(RecipePage.objects.exists())

    def post_raw_body(self, body: bytes):
        self.client.force_authenticate(user=self.moderator_user)
        return self.client.post(URL, body, content_type="application/json")

    def test_raw_body_of_exactly_the_limit_is_accepted(self):
        response = self.post_raw_body(json_body_of_size(MAX_UPLOAD_SIZE))

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_raw_body_over_the_limit_is_rejected(self):
        response = self.post_raw_body(json_body_of_size(MAX_UPLOAD_SIZE + 1))

        self.assertEqual(response.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        self.assertIn(str(MAX_UPLOAD_SIZE), response.data["body"][0])
        self.assertFalse(RecipePage.objects.exists())

    def test_raw_body_between_djangos_old_default_and_the_limit_is_accepted(self):
        body = json_body_of_size(3 * 1024 * 1024)

        response = self.post_raw_body(body)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_raw_body_over_the_limit_with_charset_suffix_is_rejected(self):
        self.client.force_authenticate(user=self.moderator_user)

        response = self.client.post(
            URL,
            json_body_of_size(MAX_UPLOAD_SIZE + 1),
            content_type="application/json; charset=utf-8",
        )

        self.assertEqual(response.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        self.assertEqual(
            response.json(),
            {"body": [f"Upload too large; the maximum is {MAX_UPLOAD_SIZE} bytes."]},
        )

    def test_file_that_is_not_utf8(self):
        response = self.upload_file(b"\xff\xfe{}")

        self.assertNothingWritten(response)
        self.assertEqual(response.data["file"], ["File must be UTF-8 encoded."])

    def test_locale_without_homepage_is_rejected(self):
        HomePage.objects.filter(locale__language_code="nl").delete()

        response = self.upload_json(pancakes(en=EN_PANCAKES, nl=DE_PANCAKES))

        self.assertNothingWritten(response)
        self.assertIn(
            "No homepage exists for locale(s): nl.",
            response.data["non_field_errors"],
        )

    def test_missing_title(self):
        response = self.upload_json(
            {
                "recipes": [
                    {"translations": {"en": EN_PANCAKES}},
                    {"translations": {"de": {"slug": "ohne-titel"}}},
                ]
            }
        )
        self.assertNothingWritten(response)
        self.assertIn("title", response.data["recipes"][1]["translations"]["de"])

    def test_duplicate_slug_in_upload(self):
        response = self.upload_json(
            {
                "recipes": [
                    {"translations": {"en": EN_PANCAKES}},
                    {"translations": {"en": {**EN_PANCAKES, "title": "Other"}}},
                ]
            }
        )
        self.assertNothingWritten(response)

    def test_empty_upload(self):
        self.assertNothingWritten(self.upload_json({"recipes": []}))

    def test_slugs_of_different_recipes_in_one_group(self):
        self.upload_json(pancakes(en=EN_PANCAKES))
        self.upload_json(pancakes(de=DE_PANCAKES))
        count = RecipePage.objects.count()

        response = self.upload_json(pancakes(en=EN_PANCAKES, de=DE_PANCAKES))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn(0, response.data["recipes"])
        self.assertEqual(RecipePage.objects.count(), count)

    def test_existing_translation_with_other_slug(self):
        self.upload_json(pancakes(en=EN_PANCAKES, de=DE_PANCAKES))

        response = self.upload_json(
            pancakes(en=EN_PANCAKES, de={**DE_PANCAKES, "slug": "pfannkuchen-neu"})
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(RecipePage.objects.filter(slug="pfannkuchen-neu").exists())

    def test_error_rolls_back_earlier_groups(self):
        self.upload_json(pancakes(en=EN_PANCAKES, de=DE_PANCAKES))

        response = self.upload_json(
            {
                "recipes": [
                    {"translations": {"en": {"title": "Waffles"}}},
                    {
                        "translations": {
                            "en": EN_PANCAKES,
                            "de": {**DE_PANCAKES, "slug": "pfannkuchen-neu"},
                        }
                    },
                ]
            }
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(list(response.data["recipes"]), [1])
        self.assertFalse(RecipePage.objects.filter(slug="waffles").exists())

    def test_failed_group_does_not_break_later_groups_in_same_locale(self):
        # The French homepage has no recipes yet, so a stale in-memory numchild
        # left behind by the rolled-back first group would crash treebeard
        original_save = importer._save
        calls = []

        def fail_first_save(page, live, user):
            calls.append(page.slug)
            if len(calls) == 1:
                raise DjangoValidationError("boom")
            return original_save(page, live, user)

        with patch.object(importer, "_save", side_effect=fail_first_save):
            response = self.upload_json(
                {
                    "recipes": [
                        {"translations": {"fr": {**FR_PANCAKES, "slug": "crepes"}}},
                        {"translations": {"fr": {**FR_PANCAKES, "slug": "galettes"}}},
                    ]
                }
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(list(response.data["recipes"]), [0])
        self.assertFalse(RecipePage.objects.filter(slug__in=calls).exists())


class LocaleFilterTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(
            user=create_user("moderator", "Editors", "Moderators")
        )
        self.client.post(URL, pancakes(en=EN_PANCAKES, de=DE_PANCAKES), format="json")

    def test_list_without_locale_groups_recipes_by_locale(self):
        response = self.client.get(reverse("recipes-list"))

        self.assertEqual(list(response.data), ["locales"])
        locales = response.data["locales"]
        self.assertEqual([r["title"] for r in locales["en"]], ["Pancakes"])
        self.assertEqual([r["title"] for r in locales["de"]], ["Pfannkuchen"])
        self.assertEqual(locales["fr"], [])
        self.assertEqual(locales["nl"], [])

    def test_list_german(self):
        response = self.client.get(reverse("recipes-list"), {"locale": "de"})

        self.assertEqual([r["title"] for r in response.data], ["Pfannkuchen"])
        self.assertEqual(response.data[0]["locale"], "de")

    def test_list_unknown_locale(self):
        response = self.client.get(reverse("recipes-list"), {"locale": "xx"})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_retrieve_any_locale(self):
        de = RecipePage.objects.get(slug="pfannkuchen")
        response = self.client.get(reverse("recipes-detail", kwargs={"pk": de.pk}))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["translation_key"], str(de.translation_key))

    def test_home_list_german(self):
        response = self.client.get(reverse("home-list"), {"locale": "de"})

        self.assertEqual(len(response.data), 1)


class ImportRecipesCommandTests(APITestCase):
    def run_command(self, payload) -> str:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recipes.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            out = StringIO()
            call_command("import_recipes", str(path), stdout=out)
            return out.getvalue()

    def test_import(self):
        output = self.run_command(pancakes(en=EN_PANCAKES, fr=FR_PANCAKES))

        self.assertIn("Created 2 and updated 0", output)
        self.assertEqual(RecipePage.objects.count(), 2)

    def test_invalid(self):
        with self.assertRaises(CommandError):
            self.run_command(pancakes(xx=EN_PANCAKES))
        self.assertFalse(RecipePage.objects.exists())

    def test_missing_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "missing.json"
            with self.assertRaisesMessage(CommandError, f"Cannot read {path}") as ctx:
                call_command("import_recipes", str(path))
        self.assertIsInstance(ctx.exception.__cause__, OSError)

    def test_invalid_json(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recipes.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaisesMessage(
                CommandError, f"Invalid JSON in {path}"
            ) as ctx:
                call_command("import_recipes", str(path))
        self.assertIsInstance(ctx.exception.__cause__, json.JSONDecodeError)

    def test_import_error_is_chained(self):
        HomePage.objects.filter(locale__language_code="nl").delete()

        with self.assertRaises(CommandError) as ctx:
            self.run_command(pancakes(nl=DE_PANCAKES))

        self.assertIsInstance(ctx.exception.__cause__, importer.RecipeImportError)


class CheckBodySizeTests(SimpleTestCase):
    def test_limit_and_smaller_pass(self):
        for length in (str(MAX_UPLOAD_SIZE), "0", "1"):
            with self.subTest(length=length):
                check_body_size(length)

    def test_over_the_limit_raises(self):
        with self.assertRaises(PayloadTooLarge) as caught:
            check_body_size(str(MAX_UPLOAD_SIZE + 1))

        self.assertEqual(caught.exception.status_code, 413)

    def test_missing_empty_or_non_numeric_length_passes(self):
        for length in (None, "", "abc", "-5", "1.5"):
            with self.subTest(length=length):
                check_body_size(length)

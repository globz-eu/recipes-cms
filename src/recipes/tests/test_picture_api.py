from unittest.mock import patch

from botocore.exceptions import ClientError, EndpointConnectionError
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.test.utils import CaptureQueriesContext, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from wagtail.images.models import Image, Rendition, SourceImageIOError
from wagtail.rich_text import RichText

from home.models import HomePage
from recipes.models import RecipePage
from recipes.picture_serializers import LARGE_FILTER_SPEC, THUMBNAIL_FILTER_SPEC
from recipes.tests.picture_fixtures import (
    create_image,
    create_recipe_with_pictures,
    step_blocks,
)

User = get_user_model()

WITHOUT_RENDITION_CACHE = {
    "default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}
}


def step_pictures(recipe: dict) -> list[dict]:
    return [picture for step in recipe["steps"] for picture in step["pictures"]]


def step_captions(recipe: dict) -> list[str]:
    return [picture["caption"] for picture in step_pictures(recipe)]


class PictureApiTestCase(APITestCase):
    def setUp(self):
        self.editor = User.objects.create_user(username="editor", password="pw")
        self.editor.groups.add(Group.objects.get_or_create(name="Editors")[0])
        self.client.force_authenticate(user=self.editor)

    def get_detail(self, recipe: RecipePage) -> dict:
        response = self.client.get(reverse("recipes-detail", kwargs={"pk": recipe.pk}))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data


class PictureFieldsTests(PictureApiTestCase):
    def setUp(self):
        super().setUp()
        self.recipe = create_recipe_with_pictures()

    def test_all_endpoints_return_the_same_pictures(self):
        detail = self.get_detail(self.recipe)
        grouped = self.client.get(reverse("recipes-list")).data["locales"]["en"][0]
        flat = self.client.get(reverse("recipes-list"), {"locale": "en"}).data[0]

        for listed in (grouped, flat):
            self.assertEqual(listed["main_picture"], detail["main_picture"])
            self.assertEqual(listed["steps"], detail["steps"])
        self.assertEqual(
            set(detail["main_picture"]), {"thumbnail_url", "large_url", "alt"}
        )

    def test_steps_list_text_and_pictures_in_editor_order(self):
        mix, fry = (Image.objects.get(title=title) for title in ("step-1", "step-2"))
        self.recipe.steps = step_blocks(
            [
                ("<p>Fry.</p>", [(fry, "Fry"), (mix, "Mix")]),
                ("<p>Serve.</p>", []),
            ]
        )
        self.recipe.save()

        steps = self.get_detail(self.recipe)["steps"]

        self.assertEqual(
            [step["text"] for step in steps], ["<p>Fry.</p>", "<p>Serve.</p>"]
        )
        self.assertEqual(
            [[p["caption"] for p in step["pictures"]] for step in steps],
            [["Fry", "Mix"], []],
        )
        self.assertEqual(set(steps[0]), {"text", "pictures"})
        self.assertEqual(set(steps[0]["pictures"][0]), {"large_url", "alt", "caption"})

    def test_recipe_without_pictures(self):
        bare = RecipePage(title="Bare", slug="bare")
        HomePage.objects.get(locale__language_code="en").add_child(instance=bare)

        detail = self.get_detail(bare)

        self.assertIsNone(detail["main_picture"])
        self.assertEqual(detail["steps"], [])

    def test_responses_have_no_preparation_or_gallery(self):
        detail = self.get_detail(self.recipe)
        flat = self.client.get(reverse("recipes-list"), {"locale": "en"}).data[0]

        for recipe in (detail, flat):
            self.assertNotIn("preparation", recipe)
            self.assertNotIn("gallery", recipe)

    def test_missing_caption_is_an_empty_string(self):
        self.recipe.steps.append(
            (
                "step",
                {"text": RichText(""), "pictures": [{"image": create_image("plain")}]},
            )
        )
        self.recipe.save()

        self.assertEqual(step_captions(self.get_detail(self.recipe))[-1], "")

    def test_main_picture_is_null_after_its_image_is_deleted(self):
        self.recipe.main_picture.delete()

        self.assertIsNone(self.get_detail(self.recipe)["main_picture"])


class PictureUrlTests(PictureApiTestCase):
    def setUp(self):
        super().setUp()
        self.recipe = create_recipe_with_pictures()
        self.detail = self.get_detail(self.recipe)

    def test_urls_are_the_pinned_renditions(self):
        main = self.recipe.main_picture
        self.assertEqual(
            self.detail["main_picture"]["thumbnail_url"],
            main.get_rendition(THUMBNAIL_FILTER_SPEC).url,
        )
        self.assertEqual(
            self.detail["main_picture"]["large_url"],
            main.get_rendition(LARGE_FILTER_SPEC).url,
        )
        images = [Image.objects.get(title=title) for title in ("step-1", "step-2")]
        for entry, image in zip(step_pictures(self.detail), images, strict=True):
            self.assertEqual(
                entry["large_url"], image.get_rendition(LARGE_FILTER_SPEC).url
            )

    def test_urls_point_at_renditions_not_originals(self):
        urls = [
            self.detail["main_picture"]["thumbnail_url"],
            self.detail["main_picture"]["large_url"],
            *(entry["large_url"] for entry in step_pictures(self.detail)),
        ]
        for url in urls:
            self.assertTrue(url.lstrip("/").startswith("images/"), url)
            self.assertNotIn("original_images/", url)

    def test_only_the_pinned_renditions_exist(self):
        for image in Image.objects.all():
            specs = set(
                Rendition.objects.filter(image=image).values_list(
                    "filter_spec", flat=True
                )
            )
            self.assertLessEqual(specs, {THUMBNAIL_FILTER_SPEC, LARGE_FILTER_SPEC})
            self.assertTrue(specs)

    def test_rendition_urls_stay_private_for_users_without_a_role(self):
        key = self.detail["main_picture"]["thumbnail_url"].lstrip("/")
        regular = User.objects.create_user(username="regular", password="pw")
        self.client.force_authenticate(user=None)

        anonymous = self.client.get(f"/media/{key}")
        self.client.force_login(regular)
        without_role = self.client.get(f"/media/{key}")

        self.assertEqual(anonymous.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(without_role.status_code, status.HTTP_403_FORBIDDEN)


class PictureAltTextTests(PictureApiTestCase):
    def test_alt_is_the_description_else_the_title(self):
        recipe = create_recipe_with_pictures()
        described = create_image("described", description="A golden pancake")
        recipe.main_picture = described
        recipe.save()

        detail = self.get_detail(recipe)

        self.assertEqual(detail["main_picture"]["alt"], "A golden pancake")
        self.assertEqual(
            [entry["alt"] for entry in step_pictures(detail)], ["step-1", "step-2"]
        )


class PictureQueryCountTests(PictureApiTestCase):
    def count_queries(self, url: str, params: dict) -> int:
        self.client.get(url, params)  # creates the renditions
        with (
            override_settings(CACHES=WITHOUT_RENDITION_CACHE),
            CaptureQueriesContext(connection) as queries,
        ):
            response = self.client.get(url, params)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return len(queries)

    def test_query_count_does_not_depend_on_the_number_of_recipes(self):
        create_recipe_with_pictures("one")
        urls = [
            (reverse("recipes-list"), {}),
            (reverse("recipes-list"), {"locale": "en"}),
        ]
        before = [self.count_queries(url, params) for url, params in urls]

        create_recipe_with_pictures("two")
        create_recipe_with_pictures("three")
        after = [self.count_queries(url, params) for url, params in urls]

        self.assertEqual(before, after)

    def test_query_count_does_not_depend_on_the_number_of_step_pictures(self):
        recipe = create_recipe_with_pictures("one")
        url, params = reverse("recipes-list"), {"locale": "en"}
        before = self.count_queries(url, params)

        more = [(create_image(f"extra-{index}"), "") for index in range(3)]
        recipe.steps = step_blocks([("<p>Mix.</p>", more), ("<p>Fry.</p>", more)])
        recipe.save()
        after = self.count_queries(url, params)

        self.assertEqual(before, after)


class BrokenImageTests(PictureApiTestCase):
    def setUp(self):
        super().setUp()
        self.recipe = create_recipe_with_pictures()
        self.broken_image = Image.objects.get(title="step-1")

    def test_unreadable_main_picture_becomes_null(self):
        with patch.object(Image, "get_renditions", side_effect=SourceImageIOError()):
            detail = self.get_detail(self.recipe)
            listed = self.client.get(reverse("recipes-list"), {"locale": "en"})

        self.assertIsNone(detail["main_picture"])
        self.assertEqual(listed.status_code, status.HTTP_200_OK)
        self.assertIsNone(listed.data[0]["main_picture"])

    def assert_broken_picture_left_out(self, recipe: dict):
        self.assertEqual(step_captions(recipe), ["Fry"])
        self.assertEqual(len(recipe["steps"]), 2)

    def test_deleted_step_image_is_left_out_and_logged(self):
        broken_pk = self.broken_image.pk
        self.broken_image.delete()

        with self.assertLogs("recipes.picture_serializers", "WARNING") as logs:
            detail = self.get_detail(self.recipe)

        self.assert_broken_picture_left_out(detail)
        self.assertIn(str(broken_pk), logs.output[0])

    def test_steps_leave_out_pictures_with_unreadable_image(self):
        original = Image.get_rendition

        def get_rendition(image, filter_spec):
            if image.pk == self.broken_image.pk:
                raise SourceImageIOError()
            return original(image, filter_spec)

        with patch.object(Image, "get_rendition", get_rendition):
            detail = self.get_detail(self.recipe)
            listed = self.client.get(reverse("recipes-list"), {"locale": "en"})

        self.assert_broken_picture_left_out(detail)
        self.assertEqual(listed.status_code, status.HTTP_200_OK)
        self.assert_broken_picture_left_out(listed.data[0])

    def test_s3_client_error_leaves_out_step_picture(self):
        original = Image.get_rendition

        def get_rendition(image, filter_spec):
            if image.pk == self.broken_image.pk:
                raise ClientError({"Error": {"Code": "403"}}, "GetObject")
            return original(image, filter_spec)

        with (
            patch.object(Image, "get_rendition", get_rendition),
            self.assertLogs("recipes.picture_serializers", "WARNING") as logs,
        ):
            detail = self.get_detail(self.recipe)
            listed = self.client.get(reverse("recipes-list"), {"locale": "en"})

        self.assert_broken_picture_left_out(detail)
        self.assertEqual(listed.status_code, status.HTTP_200_OK)
        self.assert_broken_picture_left_out(listed.data[0])
        self.assertIn(str(self.broken_image.pk), logs.output[0])

    def test_s3_client_error_makes_main_picture_null(self):
        error = ClientError({"Error": {"Code": "503"}}, "GetObject")

        with patch.object(Image, "get_renditions", side_effect=error):
            detail = self.get_detail(self.recipe)
            listed = self.client.get(reverse("recipes-list"), {"locale": "en"})

        self.assertIsNone(detail["main_picture"])
        self.assertEqual(listed.status_code, status.HTTP_200_OK)
        self.assertIsNone(listed.data[0]["main_picture"])

    def test_s3_connection_error_leaves_out_step_picture(self):
        original = Image.get_rendition

        def get_rendition(image, filter_spec):
            if image.pk == self.broken_image.pk:
                raise EndpointConnectionError(endpoint_url="https://s3.example")
            return original(image, filter_spec)

        with patch.object(Image, "get_rendition", get_rendition):
            detail = self.get_detail(self.recipe)

        self.assert_broken_picture_left_out(detail)

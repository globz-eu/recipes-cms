from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from wagtail.images.models import Image, Rendition

from home.models import HomePage
from recipes.models import RecipeGalleryPicture, RecipePage
from recipes.picture_serializers import LARGE_FILTER_SPEC, THUMBNAIL_FILTER_SPEC
from recipes.tests.picture_fixtures import create_image, create_recipe_with_pictures

User = get_user_model()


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
            self.assertEqual(listed["gallery"], detail["gallery"])
        self.assertEqual(
            set(detail["main_picture"]), {"thumbnail_url", "large_url", "alt"}
        )

    def test_gallery_lists_pictures_in_sort_order(self):
        for sort_order, picture in enumerate(reversed(self.recipe.gallery.all())):
            picture.sort_order = sort_order
            picture.save()

        gallery = self.get_detail(self.recipe)["gallery"]

        self.assertEqual([entry["caption"] for entry in gallery], ["Fry", "Mix"])
        self.assertEqual(set(gallery[0]), {"large_url", "alt", "caption"})

    def test_recipe_without_pictures(self):
        bare = RecipePage(title="Bare", slug="bare")
        HomePage.objects.get(locale__language_code="en").add_child(instance=bare)

        detail = self.get_detail(bare)

        self.assertIsNone(detail["main_picture"])
        self.assertEqual(detail["gallery"], [])

    def test_missing_caption_is_an_empty_string(self):
        self.recipe.gallery.add(RecipeGalleryPicture(image=create_image("plain")))
        self.recipe.save()

        self.assertEqual(self.get_detail(self.recipe)["gallery"][-1]["caption"], "")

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
        for entry, picture in zip(
            self.detail["gallery"], self.recipe.gallery.all(), strict=True
        ):
            self.assertEqual(
                entry["large_url"], picture.image.get_rendition(LARGE_FILTER_SPEC).url
            )

    def test_urls_point_at_renditions_not_originals(self):
        urls = [
            self.detail["main_picture"]["thumbnail_url"],
            self.detail["main_picture"]["large_url"],
            *(entry["large_url"] for entry in self.detail["gallery"]),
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
            [entry["alt"] for entry in detail["gallery"]], ["step-1", "step-2"]
        )


class PictureQueryCountTests(PictureApiTestCase):
    def count_queries(self, url: str, params: dict) -> int:
        self.client.get(url, params)  # warms the renditions
        with CaptureQueriesContext(connection) as queries:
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

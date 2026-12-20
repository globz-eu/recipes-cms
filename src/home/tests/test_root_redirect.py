import importlib

from django.test import TestCase, override_settings
from django.urls import clear_url_caches, reverse
from wagtail.test.utils import WagtailTestUtils

from home.models import HomePage
from recipe_cms import urls
from recipes.models import RecipePage


def reload_urls():
    importlib.reload(urls)
    clear_url_caches()


class RootRedirectTests(TestCase):
    def tearDown(self):
        super().tearDown()
        self.addCleanup(clear_url_caches)
        self.addCleanup(importlib.reload, urls)

    def get_root(self, frontend_url=None, path="/"):
        if frontend_url is not None:
            self.enterContext(override_settings(FRONTEND_URL=frontend_url))
        reload_urls()
        return self.client.get(path)

    def test_root_redirects_to_default_frontend_path(self):
        response = self.get_root()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/frontend/")

    def test_root_redirects_to_configured_frontend_url(self):
        response = self.get_root("https://static.example.com/frontend/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "https://static.example.com/frontend/")

    def test_root_ignores_host_and_query_string(self):
        self.enterContext(override_settings(FRONTEND_URL="https://static.example.com/"))
        reload_urls()
        response = self.client.get("/?next=x", headers={"host": "evil.example.org"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "https://static.example.com/")

    def test_logout_to_root_ends_on_frontend(self):
        self.enterContext(override_settings(FRONTEND_URL="https://static.example.com/"))
        reload_urls()
        logout = self.client.get("/admin/logout/", {"next": "/"})
        self.assertEqual(logout.status_code, 302)
        self.assertEqual(logout["Location"], "/")
        root = self.client.get(logout["Location"])
        self.assertEqual(root.status_code, 302)
        self.assertEqual(root["Location"], "https://static.example.com/")


class PageUrlTests(WagtailTestUtils, TestCase):
    def setUp(self):
        self.homepage = HomePage.objects.get(locale__language_code="en")
        self.recipe = RecipePage(title="Pancakes", slug="pancakes")
        self.homepage.add_child(instance=self.recipe)

    def test_recipe_page_path_answers_404(self):
        self.assertEqual(self.client.get("/pancakes/").status_code, 404)

    def test_nested_page_path_answers_404(self):
        response = self.client.get(f"/{self.homepage.slug}/pancakes/")
        self.assertEqual(response.status_code, 404)

    def test_recipe_url_is_kept_for_api_links(self):
        self.assertIsNotNone(self.recipe.url)

    def test_admin_page_edit_view_answers_200(self):
        self.login()
        response = self.client.get(
            reverse("wagtailadmin_pages:edit", args=[self.recipe.pk])
        )
        self.assertEqual(response.status_code, 200)

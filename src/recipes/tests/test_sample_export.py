from decimal import Decimal
from itertools import count
from pathlib import Path

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from wagtail.images.models import Image
from wagtail.images.tests.utils import get_test_image_file

from home.models import HomePage
from recipes.models import RecipeIngredient, RecipePage
from recipes.sample_export import build_sample
from recipes.serializers import BulkUploadSerializer
from recipes.tests.picture_fixtures import step_blocks


def create_translation(slug: str, language_code: str = "en", **fields) -> RecipePage:
    """A live recipe under the locale's HomePage; pass translation_key to join a group."""
    page = RecipePage(title=slug.capitalize(), slug=slug, **fields)
    HomePage.objects.get(locale__language_code=language_code).add_child(instance=page)
    return page


_image_widths = count(10)


def create_image(title: str, description: str = "") -> Image:
    """An image with its own content and a saved file hash, as when uploaded through Wagtail."""
    image = Image.objects.create(
        title=title,
        description=description,
        file=get_test_image_file(
            filename=f"{title}.png", size=(next(_image_widths), 10)
        ),
    )
    image.get_file_hash()
    return image


def tick_draft(page: RecipePage, is_ticked: bool) -> None:
    draft = page.get_latest_revision_as_object()
    draft.include_in_sample = is_ticked
    draft.save_revision()


def translations_of(sample, slug: str) -> dict:
    (group,) = (
        group
        for group in sample.groups
        if any(t["slug"] == slug for t in group["translations"].values())
    )
    return group["translations"]


class TickedSelectionTests(TestCase):
    def exported_slugs(self) -> set[str]:
        return {
            translation["slug"]
            for group in build_sample().groups
            for translation in group["translations"].values()
        }

    def test_page_without_changes_is_ticked_by_its_row(self):
        create_translation("ticked", include_in_sample=True)
        create_translation("unticked")

        self.assertEqual(self.exported_slugs(), {"ticked"})

    def test_tick_saved_as_draft_on_a_live_page_exports_it(self):
        page = create_translation("pancakes")
        tick_draft(page, True)

        self.assertEqual(self.exported_slugs(), {"pancakes"})

    def test_untick_saved_as_draft_on_a_live_page_does_not_export_it(self):
        page = create_translation("pancakes", include_in_sample=True)
        tick_draft(page, False)

        self.assertEqual(self.exported_slugs(), set())

    def test_one_ticked_translation_exports_all_live_translations(self):
        english = create_translation("pancakes", include_in_sample=True)
        create_translation("pfannkuchen", "de", translation_key=english.translation_key)
        create_translation("crepes", "fr", translation_key=english.translation_key)
        create_translation("other")

        sample = build_sample()

        self.assertEqual(len(sample.groups), 1)
        self.assertEqual(set(sample.groups[0]["translations"]), {"en", "de", "fr"})

    def test_unpublished_translations_are_left_out(self):
        english = create_translation("pancakes", include_in_sample=True)
        german = create_translation(
            "pfannkuchen", "de", translation_key=english.translation_key
        )
        german.unpublish()
        draft_only = create_translation(
            "crepes", "fr", translation_key=english.translation_key
        )
        draft_only.live = False
        draft_only.save()

        self.assertEqual(self.exported_slugs(), {"pancakes"})

    def test_group_without_live_translation_is_left_out(self):
        page = create_translation("pancakes", include_in_sample=True)
        page.unpublish()

        self.assertEqual(build_sample().groups, [])


class ExportedContentTests(TestCase):
    def test_live_content_is_exported_not_the_draft(self):
        page = create_translation("pancakes", include_in_sample=True, cooking_time=10)
        draft = page.get_latest_revision_as_object()
        draft.title = "Draft title"
        draft.cooking_time = 99
        draft.save_revision()

        translation = translations_of(build_sample(), "pancakes")["en"]

        self.assertEqual(translation["title"], "Pancakes")
        self.assertEqual(translation["cooking_time"], 10)

    def test_translation_fields_and_ingredients(self):
        page = create_translation(
            "pancakes",
            include_in_sample=True,
            preparation_time=5,
            cooking_time=10,
            number_of_people=4,
        )
        page.ingredients.add(RecipeIngredient(name="Flour", unit="g", quantity="200"))
        page.ingredients.add(RecipeIngredient(name="Salt"))
        page.save_revision().publish()

        translation = translations_of(build_sample(), "pancakes")["en"]

        self.assertEqual(
            translation,
            {
                "title": "Pancakes",
                "slug": "pancakes",
                "live": True,
                "preparation_time": 5,
                "cooking_time": 10,
                "number_of_people": 4,
                "ingredients": [
                    {"quantity": "200.00", "unit": "g", "name": "Flour"},
                    {"quantity": None, "unit": "", "name": "Salt"},
                ],
                "steps": [],
                "main_picture": None,
            },
        )

    def test_quantity_is_a_decimal_string(self):
        page = create_translation("pancakes", include_in_sample=True)
        page.ingredients.add(RecipeIngredient(name="Milk", quantity=Decimal("0.5")))
        page.save_revision().publish()

        ingredient = translations_of(build_sample(), "pancakes")["en"]["ingredients"][0]

        self.assertEqual(ingredient["quantity"], "0.50")

    def test_pictures_carry_file_title_alt_and_caption(self):
        dish = create_image("dish", description="A stack")
        mix = create_image("mix")
        create_translation(
            "pancakes",
            include_in_sample=True,
            main_picture=dish,
            steps=step_blocks(
                [("<p>Mix.</p>", [(mix, "Mixing")]), ("<p>Fry.</p>", [])]
            ),
        )

        sample = build_sample()
        translation = translations_of(sample, "pancakes")["en"]

        self.assertEqual(
            translation["main_picture"],
            {"file": f"{dish.file_hash}.png", "title": "dish", "alt": "A stack"},
        )
        self.assertEqual(
            translation["steps"],
            [
                {
                    "text": "<p>Mix.</p>",
                    "pictures": [
                        {
                            "file": f"{mix.file_hash}.png",
                            "title": "mix",
                            "alt": "",
                            "caption": "Mixing",
                        }
                    ],
                },
                {"text": "<p>Fry.</p>", "pictures": []},
            ],
        )
        self.assertEqual(
            sample.images,
            {f"{dish.file_hash}.png": dish, f"{mix.file_hash}.png": mix},
        )

    def test_step_picture_slot_without_image_is_left_out(self):
        mix = create_image("mix")
        blocks = step_blocks([("<p>Mix.</p>", [(mix, "Mixing")])])
        blocks[0]["value"]["pictures"][0]["value"]["image"] = None
        create_translation("pancakes", include_in_sample=True, steps=blocks)

        step = translations_of(build_sample(), "pancakes")["en"]["steps"][0]

        self.assertEqual(step["pictures"], [])

    def test_one_image_used_twice_is_named_once(self):
        shared = create_image("shared")
        create_translation(
            "pancakes",
            include_in_sample=True,
            main_picture=shared,
            steps=step_blocks([("<p>Mix.</p>", [(shared, "")])]),
        )

        sample = build_sample()

        self.assertEqual(list(sample.images), [f"{shared.file_hash}.png"])

    def test_internal_links_become_their_text(self):
        target = create_translation("target")
        text = (
            f'<p>See <a id="{target.pk}" linktype="page">the target</a> and '
            '<a href="https://example.com">a site</a>.</p>'
        )
        create_translation(
            "pancakes",
            include_in_sample=True,
            steps=[
                {"type": "step", "value": {"text": text, "pictures": []}},
            ],
        )

        step = translations_of(build_sample(), "pancakes")["en"]["steps"][0]

        self.assertEqual(
            step["text"],
            '<p>See the target and <a href="https://example.com">a site</a>.</p>',
        )

    def test_extension_is_the_original_files_lowercased(self):
        image = create_image("dish")
        image.file.name = str(Path(image.file.name).with_suffix(".PNG"))
        image.save()
        create_translation("pancakes", include_in_sample=True, main_picture=image)

        name = translations_of(build_sample(), "pancakes")["en"]["main_picture"]["file"]

        self.assertEqual(name, f"{image.file_hash}.png")

    def test_output_has_no_flag_revisions_or_drafts(self):
        page = create_translation("pancakes", include_in_sample=True)
        page.save_revision()

        sample = build_sample()

        self.assertEqual(set(sample.groups[0]), {"translations"})
        self.assertNotIn("include_in_sample", translations_of(sample, "pancakes")["en"])

    def test_output_passes_the_bulk_upload_serializer(self):
        english = create_translation(
            "pancakes",
            include_in_sample=True,
            main_picture=create_image("dish"),
            steps=step_blocks([("<p>Mix.</p>", [(create_image("mix"), "Mix")])]),
        )
        create_translation("pfannkuchen", "de", translation_key=english.translation_key)

        serializer = BulkUploadSerializer(data={"recipes": build_sample().groups})

        self.assertTrue(serializer.is_valid(), serializer.errors)


class ExportQueryCountTests(TestCase):
    def create_ticked_recipe(self, index: int) -> None:
        english = create_translation(
            f"recipe-{index}",
            include_in_sample=True,
            main_picture=create_image(f"dish-{index}"),
            steps=step_blocks([("<p>Mix.</p>", [(create_image(f"mix-{index}"), "")])]),
        )
        english.ingredients.add(RecipeIngredient(name="Flour"))
        english.save_revision().publish()
        german = create_translation(
            f"rezept-{index}", "de", translation_key=english.translation_key
        )
        german.ingredients.add(RecipeIngredient(name="Mehl"))
        german.save_revision().publish()

    def test_queries_do_not_grow_with_the_number_of_recipes(self):
        self.create_ticked_recipe(0)
        with CaptureQueriesContext(connection) as one_recipe:
            build_sample()

        self.create_ticked_recipe(1)
        self.create_ticked_recipe(2)

        with self.assertNumQueries(len(one_recipe)):
            sample = build_sample()
        self.assertEqual(len(sample.groups), 3)


class UnsavedFileHashTests(TestCase):
    def create_image_without_file_hash(self, title: str) -> Image:
        image = create_image(title)
        Image.objects.filter(pk=image.pk).update(file_hash="")
        image.refresh_from_db()
        return image

    def test_image_without_file_hash_is_named_by_its_hash_and_not_saved(self):
        image = self.create_image_without_file_hash("dish")
        create_translation("pancakes", include_in_sample=True, main_picture=image)

        with CaptureQueriesContext(connection) as queries:
            picture = translations_of(build_sample(), "pancakes")["en"]["main_picture"]

        image.refresh_from_db()
        self.assertEqual(image.file_hash, "")
        self.assertRegex(picture["file"], r"^[0-9a-f]{40}\.png$")
        self.assertFalse(
            [q for q in queries.captured_queries if q["sql"].startswith("UPDATE")]
        )

    def test_unreadable_original_without_file_hash_is_left_out_with_a_warning(self):
        image = self.create_image_without_file_hash("dish")
        image.file.storage.delete(image.file.name)
        create_translation("pancakes", include_in_sample=True, main_picture=image)

        with self.assertLogs("recipes.sample_export", "WARNING") as logs:
            sample = build_sample()

        self.assertIsNone(translations_of(sample, "pancakes")["en"]["main_picture"])
        self.assertEqual(sample.images, {})
        self.assertIn(str(image.pk), logs.output[0])

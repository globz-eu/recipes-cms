from django.test import TestCase

from recipes.importer import import_recipes
from recipes.models import RecipePage
from recipes.serializers import BulkUploadSerializer
from recipes.tests.picture_fixtures import (
    create_image,
    create_recipe_with_pictures,
    step_pictures_of,
)

FILE_DISH = "a" * 40 + ".png"
FILE_MIX = "b" * 40 + ".png"
FILE_FRY = "c" * 40 + ".png"


def picture(file: str, title: str, **extra) -> dict:
    return {"file": file, "title": title, **extra}


def import_translation(images: dict, **translation_fields):
    translation = {"title": "Pancakes", "slug": "pancakes", **translation_fields}
    serializer = BulkUploadSerializer(
        data={"recipes": [{"translations": {"en": translation}}]}
    )
    serializer.is_valid(raise_exception=True)
    return import_recipes(serializer.validated_data["recipes"], images=images)


class PictureReplaceTests(TestCase):
    def setUp(self):
        self.recipe = create_recipe_with_pictures("pancakes")
        self.images = {
            FILE_DISH: create_image("new-dish"),
            FILE_MIX: create_image("new-mix"),
            FILE_FRY: create_image("new-fry"),
        }

    def latest_page(self) -> RecipePage:
        return RecipePage.objects.get(pk=self.recipe.pk)

    def test_pictures_in_json_replace_main_and_step_pictures(self):
        steps = [
            {
                "text": "<p>Mix.</p>",
                "pictures": [picture(FILE_MIX, "m", caption="Stir")],
            },
            {"text": "<p>Fry.</p>", "pictures": [picture(FILE_FRY, "f")]},
        ]

        import_translation(
            self.images, main_picture=picture(FILE_DISH, "d"), steps=steps
        )

        page = self.latest_page()
        self.assertEqual(page.main_picture.title, "new-dish")
        self.assertEqual(
            step_pictures_of(page), [[("new-mix", "Stir")], [("new-fry", "")]]
        )

    def test_missing_main_picture_means_none(self):
        steps = [{"text": "<p>Mix.</p>", "pictures": [picture(FILE_MIX, "m")]}]

        import_translation(self.images, steps=steps)

        self.assertIsNone(self.latest_page().main_picture)

    def test_null_main_picture_means_none(self):
        import_translation(self.images, main_picture=None, steps=[{"text": "<p>x</p>"}])

        self.assertIsNone(self.latest_page().main_picture)

    def test_step_without_pictures_has_none(self):
        steps = [
            {"text": "<p>Mix.</p>"},
            {"text": "<p>Fry.</p>", "pictures": [picture(FILE_FRY, "f")]},
        ]

        import_translation(self.images, main_picture=None, steps=steps)

        self.assertEqual(step_pictures_of(self.latest_page()), [[], [("new-fry", "")]])

    def test_picture_fields_give_steps_new_block_ids(self):
        old_ids = [step.id for step in self.recipe.steps]
        steps = [{"text": "<p>Mix.</p>", "pictures": []}]

        import_translation(self.images, steps=steps)

        self.assertFalse(set(old_ids) & {step.id for step in self.latest_page().steps})

    def test_translation_without_picture_fields_keeps_pictures(self):
        import_translation(
            self.images, steps=[{"text": "<p>Mix.</p>"}, {"text": "<p>Fry.</p>"}]
        )

        page = self.latest_page()
        self.assertEqual(page.main_picture.title, "dish")
        self.assertEqual(
            step_pictures_of(page), [[("step-1", "Mix")], [("step-2", "Fry")]]
        )

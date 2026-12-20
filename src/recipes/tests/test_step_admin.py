from django.test import TestCase
from django.urls import reverse
from django.utils.html import strip_tags
from wagtail.test.utils import WagtailTestUtils
from wagtail.test.utils.form_data import (
    nested_form_data,
    querydict_from_html,
    rich_text,
)

from home.models import HomePage
from recipes.models import MAX_PICTURES_PER_STEP, MAX_STEPS, RecipePage
from recipes.tests.picture_fixtures import create_image


def block_list(values, orders=None):
    """Form data of a steps StreamField or a ListBlock; ListBlock ignores the type."""
    form_orders = orders or range(len(values))
    items = {
        str(index): {
            "type": "step",
            "value": value,
            "order": str(order),
            "deleted": "",
        }
        for index, (value, order) in enumerate(zip(values, form_orders, strict=True))
    }
    return {"count": str(len(values)), **items}


def step(text, pictures=()):
    return {
        "text": rich_text(text),
        "pictures": block_list(
            [{"image": image.pk, "caption": caption} for image, caption in pictures]
        ),
    }


def steps_of(page):
    return [
        (
            strip_tags(block.value["text"].source),
            [
                (picture["image"].title, picture["caption"])
                for picture in block.value["pictures"]
            ],
        )
        for block in page.steps
    ]


class StepAdminTests(WagtailTestUtils, TestCase):
    def setUp(self):
        self.login()
        self.recipe = RecipePage(title="Pancakes", slug="pancakes")
        HomePage.objects.get(locale__language_code="en").add_child(instance=self.recipe)
        self.edit_url = reverse("wagtailadmin_pages:edit", args=[self.recipe.pk])
        self.mix, self.fry = create_image("step-1"), create_image("step-2")

    def edit_form(self):
        response = self.client.get(self.edit_url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        return querydict_from_html(html, form_id="page-edit-form").dict()

    def post_steps(self, steps):
        form = {**self.edit_form(), **nested_form_data({"steps": steps})}
        return self.client.post(
            self.edit_url, {**form, "action-publish": "action-publish"}
        )

    def publish_steps(self, steps):
        response = self.post_steps(steps)
        self.assertEqual(response.status_code, 302)
        return RecipePage.objects.get(pk=self.recipe.pk)

    def assert_rejected(self, steps):
        response = self.post_steps(steps)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(RecipePage.objects.get(pk=self.recipe.pk).steps), [])

    def test_edit_view_shows_steps_without_preparation_or_gallery(self):
        response = self.client.get(self.edit_url)
        form = self.edit_form()

        self.assertContains(response, "Steps")
        self.assertNotIn("preparation", form)
        self.assertNotIn("gallery-TOTAL_FORMS", form)

    def test_new_step_starts_without_picture_slots(self):
        step_block = RecipePage.steps.field.stream_block.child_blocks["step"]

        self.assertEqual(list(step_block.get_default()["pictures"]), [])

    def test_publish_stores_steps_and_pictures_in_form_order(self):
        steps = block_list(
            [
                step("<p>Fry.</p>", [(self.fry, "Golden"), (self.mix, "")]),
                step("<p>Mix.</p>"),
            ],
            orders=[1, 0],
        )
        steps["0"]["value"]["pictures"]["0"]["order"] = "1"
        steps["0"]["value"]["pictures"]["1"]["order"] = "0"

        page = self.publish_steps(steps)

        self.assertEqual(
            steps_of(page),
            [
                ("Mix.", []),
                ("Fry.", [("step-1", ""), ("step-2", "Golden")]),
            ],
        )

    def test_deleted_steps_and_pictures_are_removed(self):
        first = step("<p>Mix.</p>", [(self.mix, "Bowl"), (self.fry, "Pan")])
        first["pictures"]["1"]["deleted"] = "1"
        steps = block_list([first, step("<p>Fry.</p>")])
        steps["1"]["deleted"] = "1"

        page = self.publish_steps(steps)

        self.assertEqual(steps_of(page), [("Mix.", [("step-1", "Bowl")])])

    def test_step_text_drops_image_embeds_and_keeps_links(self):
        text = (
            f'<p><a href="https://example.com">Recipe</a></p>'
            f'<embed embedtype="image" id="{self.mix.pk}" format="fullwidth" alt="">'
        )
        with_image = {
            "text": rich_text(text, features=["link", "image"]),
            "pictures": block_list([]),
        }

        page = self.publish_steps(block_list([with_image]))

        stored_text = page.steps[0].value["text"].source
        self.assertIn('href="https://example.com"', stored_text)
        self.assertNotIn("embed", stored_text)

    def test_publish_accepts_steps_and_pictures_at_the_limits(self):
        pictures = [(self.mix, str(index)) for index in range(MAX_PICTURES_PER_STEP)]
        steps = [step("<p>Stir.</p>") for _ in range(MAX_STEPS - 1)]

        page = self.publish_steps(block_list([*steps, step("<p>Fry.</p>", pictures)]))

        self.assertEqual(len(page.steps), MAX_STEPS)
        self.assertEqual(len(page.steps[-1].value["pictures"]), MAX_PICTURES_PER_STEP)

    def test_too_many_steps_are_rejected(self):
        self.assert_rejected(
            block_list([step("<p>Stir.</p>") for _ in range(MAX_STEPS + 1)])
        )

    def test_too_many_pictures_in_a_step_are_rejected(self):
        pictures = [(self.mix, "") for _ in range(MAX_PICTURES_PER_STEP + 1)]

        self.assert_rejected(block_list([step("<p>Fry.</p>", pictures)]))

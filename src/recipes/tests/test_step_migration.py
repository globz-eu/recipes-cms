"""Migration 0005 moves preparation and gallery into steps on pages, revisions and references."""

import io
import uuid
from contextlib import redirect_stdout

from django.contrib.contenttypes.models import ContentType
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.urls import reverse
from wagtail.models import Page, ReferenceIndex, Revision
from wagtail.test.utils import WagtailTestUtils

from home.models import HomePage
from recipes.models import RecipePage
from recipes.tests.picture_fixtures import create_image

BEFORE_STEPS = ("recipes", "0004_recipepage_steps")
BEFORE_STEPS_FIELD = ("recipes", "0003_recipe_pictures")
# Wagtail's namespace for ReferenceIndex.content_path_hash.
CONTENT_PATH_NAMESPACE = uuid.UUID("bdc70d8b-e7a2-4c2a-bf43-2a3e3fcbbe86")


def image_embed(image):
    return f'<embed alt="" embedtype="image" format="fullwidth" id="{image.pk}"/>'


def steps_of(page):
    return [
        (
            block.value["text"].source,
            [
                (picture["image"].title, picture["caption"])
                for picture in block.value["pictures"]
            ],
        )
        for block in page.steps
    ]


def block_ids_of(page):
    return tuple(
        (
            block.id,
            tuple(picture.id for picture in block.value["pictures"].bound_blocks),
        )
        for block in page.steps
    )


def references_of(page):
    return set(
        ReferenceIndex.get_references_for_object(page).values_list(
            "to_content_type", "to_object_id", "model_path", "content_path"
        )
    )


class StepMigrationTests(WagtailTestUtils, TransactionTestCase):
    serialized_rollback = True

    def setUp(self):
        self.mix, self.fry, self.plate = (
            create_image(title) for title in ("mix", "fry", "plate")
        )
        self.recipes = {
            homepage.locale.language_code: self.create_recipe(homepage)
            for homepage in HomePage.objects.select_related("locale")
        }
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate_forward)
        self.migrate_back()

    def create_recipe(self, homepage):
        recipe = RecipePage(title="Pancakes", slug="pancakes")
        homepage.add_child(instance=recipe)
        recipe.save_revision().publish()
        recipe.save_revision()
        with transaction.atomic():
            ReferenceIndex.create_or_update_for_object(recipe)
        return recipe

    def migrate_back(self, target=BEFORE_STEPS):
        self.executor.loader.build_graph()
        self.executor.migrate([target])
        self.executor.loader.build_graph()
        self.legacy_apps = self.executor.loader.project_state([target]).apps

    def migrate_forward(self):
        self.executor.loader.build_graph()
        self.executor.migrate(self.executor.loader.graph.leaf_nodes("recipes"))

    def legacy_model(self, app_label, model_name):
        return self.legacy_apps.get_model(app_label, model_name)

    def set_legacy_content(self, language_code, preparation, gallery=()):
        """Write preparation and gallery to the page and all its revisions."""
        page_id = self.recipes[language_code].pk
        self.legacy_model("recipes", "RecipePage").objects.filter(pk=page_id).update(
            preparation=preparation
        )
        gallery_model = self.legacy_model("recipes", "RecipeGalleryPicture")
        pictures = [
            gallery_model.objects.create(
                page_id=page_id, image_id=image.pk, caption=caption, sort_order=order
            )
            for order, (image, caption) in enumerate(gallery)
        ]
        revisions = self.legacy_model("wagtailcore", "Revision").objects
        for revision in revisions.filter(object_id=str(page_id)):
            content = {k: v for k, v in revision.content.items() if k != "steps"}
            revision.content = {
                **content,
                "preparation": preparation,
                "gallery": [
                    {
                        "pk": picture.pk,
                        "sort_order": picture.sort_order,
                        "page": page_id,
                        "image": picture.image_id,
                        "caption": picture.caption,
                    }
                    for picture in pictures
                ],
            }
            revision.save()

    def add_legacy_references(self, language_code, linked_page):
        """Rows Wagtail recorded for preparation and gallery, with its model and content paths."""
        recipe = self.recipes[language_code]
        image_type = ContentType.objects.get_for_model(self.plate)
        gallery_picture = self.legacy_model(
            "recipes", "RecipeGalleryPicture"
        ).objects.get(page_id=recipe.pk, image_id=self.plate.pk)
        for model_path, content_path, target_type, target_id in (
            (
                "preparation.",
                "preparation.",
                ContentType.objects.get_for_model(Page),
                linked_page.pk,
            ),
            ("preparation.", "preparation.", image_type, self.mix.pk),
            (
                "gallery.item.image",
                f"gallery.{gallery_picture.pk}.image",
                image_type,
                self.plate.pk,
            ),
        ):
            ReferenceIndex.objects.create(
                content_type=ContentType.objects.get_for_model(RecipePage),
                base_content_type=ContentType.objects.get_for_model(Page),
                object_id=str(recipe.pk),
                to_content_type=target_type,
                to_object_id=str(target_id),
                model_path=model_path,
                content_path=content_path,
                content_path_hash=uuid.uuid5(CONTENT_PATH_NAMESPACE, content_path),
            )

    def recipe(self, language_code):
        return RecipePage.objects.get(pk=self.recipes[language_code].pk)

    def test_pages_and_revisions_of_every_locale_get_steps(self):
        preparation = f"<ol><li>Mix.{image_embed(self.mix)}</li><li>Fry.</li></ol>"
        for language_code in self.recipes:
            self.set_legacy_content(
                language_code, preparation, [(self.fry, "Golden"), (self.plate, "")]
            )

        self.migrate_forward()

        expected = [
            ("<p>Mix.</p>", [("mix", "")]),
            ("<p>Fry.</p>", [("fry", "Golden"), ("plate", "")]),
        ]
        self.assertEqual(set(self.recipes), {"en", "de", "fr", "nl"})
        for language_code, recipe in self.recipes.items():
            self.assertEqual(steps_of(self.recipe(language_code)), expected)
            revisions = Revision.objects.filter(object_id=str(recipe.pk))
            self.assertEqual(revisions.count(), 2)
            for revision in revisions:
                self.assertNotIn("preparation", revision.content)
                self.assertNotIn("gallery", revision.content)
                self.assertEqual(steps_of(revision.as_object()), expected)

    def test_page_and_revisions_with_the_same_content_share_block_ids(self):
        self.set_legacy_content(
            "en", "<ol><li>Mix.</li><li>Fry.</li></ol>", [(self.plate, "")]
        )

        self.migrate_forward()

        recipe = self.recipe("en")
        revisions = Revision.objects.filter(object_id=str(recipe.pk))
        self.assertEqual(
            {block_ids_of(revision.as_object()) for revision in revisions},
            {block_ids_of(recipe)},
        )

    def test_empty_and_gallery_only_recipes(self):
        self.set_legacy_content("en", "", [(self.plate, "Served")])
        self.set_legacy_content("de", "")

        self.migrate_forward()

        self.assertEqual(steps_of(self.recipe("en")), [("", [("plate", "Served")])])
        self.assertEqual(steps_of(self.recipe("de")), [])

    def test_pictures_of_deleted_images_are_dropped(self):
        deleted = create_image("deleted")
        self.set_legacy_content("en", f"<p>Mix.</p>{image_embed(deleted)}")
        deleted.delete()

        self.migrate_forward()

        self.assertEqual(steps_of(self.recipe("en")), [("<p>Mix.</p>", [])])

    def test_pictures_beyond_the_step_limit_move_to_extra_steps(self):
        gallery = [(self.plate, str(number)) for number in range(21)]
        self.set_legacy_content("en", f"<p>Serve.</p>{image_embed(self.mix)}", gallery)

        self.migrate_forward()

        plates = [("plate", str(number)) for number in range(21)]
        self.assertEqual(
            steps_of(self.recipe("en")),
            [
                ("<p>Serve.</p>", [("mix", ""), *plates[:9]]),
                ("", plates[9:19]),
                ("", plates[19:]),
            ],
        )
        self.migrate_back(BEFORE_STEPS_FIELD)
        recipe = self.legacy_model("recipes", "RecipePage").objects.get(
            pk=self.recipes["en"].pk
        )
        self.assertEqual(recipe.preparation, "<ol><li>Serve.</li></ol>")
        self.assertEqual(
            list(recipe.gallery.values_list("image_id", "caption")),
            [(self.mix.pk, ""), *((self.plate.pk, str(n)) for n in range(21))],
        )

    def test_recipes_beyond_the_step_limit_are_kept_and_reported(self):
        items = "".join(f"<li>Step {number}.</li>" for number in range(51))
        self.set_legacy_content("en", f"<ol>{items}</ol>")
        output = io.StringIO()

        with redirect_stdout(output):
            self.migrate_forward()

        self.assertEqual(len(self.recipe("en").steps), 51)
        self.assertEqual(
            output.getvalue(),
            "recipes 0005: pages/revisions with more than 50 steps: "
            f"{self.recipes['en'].pk}\n",
        )

    def test_draft_opens_in_the_editor_with_its_steps(self):
        self.set_legacy_content("en", "<ol><li>Whisk the batter.</li></ol>")
        self.migrate_forward()
        self.login()

        response = self.client.get(
            reverse("wagtailadmin_pages:edit", args=[self.recipes["en"].pk])
        )

        self.assertContains(response, "Whisk the batter.")

    def test_reference_index_matches_what_wagtail_would_record(self):
        home = self.recipes["en"].get_parent()
        self.set_legacy_content(
            "en",
            f'<p><a linktype="page" id="{home.pk}">Home</a></p>{image_embed(self.mix)}',
            [(self.plate, "")],
        )
        self.add_legacy_references("en", home)

        self.migrate_forward()

        recipe = self.recipe("en")
        migrated = references_of(recipe)
        with transaction.atomic():
            ReferenceIndex.create_or_update_for_object(recipe)
        self.assertEqual(references_of(recipe), migrated)
        self.assertEqual(
            sorted(path for _, _, path, _ in migrated if path.startswith("steps.")),
            [
                "steps.step.pictures.item.image",
                "steps.step.pictures.item.image",
                "steps.step.text",
            ],
        )

    def test_usage_page_of_a_step_image_lists_the_recipe(self):
        self.set_legacy_content("en", f"<p>Mix.</p>{image_embed(self.mix)}")
        self.migrate_forward()
        self.login()

        response = self.client.get(
            reverse("wagtailimages:image_usage", args=[self.mix.pk])
        )

        self.assertContains(response, "Pancakes")

    def test_image_usage_and_delete_pages_open_after_legacy_references(self):
        home = self.recipes["en"].get_parent()
        self.set_legacy_content(
            "en",
            f'<p><a linktype="page" id="{home.pk}">Home</a></p>{image_embed(self.mix)}',
            [(self.plate, "")],
        )
        self.add_legacy_references("en", home)
        self.migrate_forward()
        self.login()

        for image in (self.mix, self.plate):
            for view in ("wagtailimages:image_usage", "wagtailimages:delete"):
                with self.subTest(image=image.title, view=view):
                    response = self.client.get(reverse(view, args=[image.pk]))
                    self.assertEqual(response.status_code, 200)

    def test_reverse_rebuilds_preparation_and_gallery(self):
        self.set_legacy_content(
            "en",
            f"<ol><li>Mix <b>well</b>.{image_embed(self.mix)}</li></ol><p>Serve.</p>",
            [(self.plate, "Served")],
        )
        self.migrate_forward()

        self.migrate_back(BEFORE_STEPS_FIELD)

        recipe = self.legacy_model("recipes", "RecipePage").objects.get(
            pk=self.recipes["en"].pk
        )
        expected_preparation = "<ol><li>Mix <b>well</b>.</li><li>Serve.</li></ol>"
        expected_gallery = [(self.mix.pk, ""), (self.plate.pk, "Served")]
        self.assertEqual(recipe.preparation, expected_preparation)
        self.assertEqual(
            list(recipe.gallery.values_list("image_id", "caption")), expected_gallery
        )
        revisions = self.legacy_model("wagtailcore", "Revision").objects
        for revision in revisions.filter(object_id=str(recipe.pk)):
            self.assertNotIn("steps", revision.content)
            self.assertEqual(revision.content["preparation"], expected_preparation)
            self.assertEqual(
                [(p["image"], p["caption"]) for p in revision.content["gallery"]],
                expected_gallery,
            )

    def test_reverse_indexes_preparation_and_gallery_at_wagtails_paths(self):
        home = self.recipes["en"].get_parent()
        self.set_legacy_content(
            "en",
            f'<p><a linktype="page" id="{home.pk}">Home</a></p>{image_embed(self.mix)}',
            [(self.plate, "")],
        )
        self.migrate_forward()

        self.migrate_back(BEFORE_STEPS_FIELD)

        page_id = self.recipes["en"].pk
        gallery_pks = dict(
            self.legacy_model("recipes", "RecipeGalleryPicture")
            .objects.filter(page_id=page_id)
            .values_list("image_id", "pk")
        )
        image_type = ContentType.objects.get_for_model(self.plate).pk
        expected = {
            (
                ContentType.objects.get_for_model(Page).pk,
                str(home.pk),
                "preparation.",
                "preparation.",
            ),
            *(
                (
                    image_type,
                    str(image.pk),
                    "gallery.item.image",
                    f"gallery.{gallery_pks[image.pk]}.image",
                )
                for image in (self.mix, self.plate)
            ),
        }
        self.assertEqual(
            set(
                ReferenceIndex.objects.filter(
                    content_type=ContentType.objects.get_for_model(RecipePage),
                    base_content_type=ContentType.objects.get_for_model(Page),
                    object_id=str(page_id),
                ).values_list(
                    "to_content_type",
                    "to_object_id",
                    "model_path",
                    "content_path",
                    "content_path_hash",
                )
            ),
            {(*row, uuid.uuid5(CONTENT_PATH_NAMESPACE, row[3])) for row in expected},
        )

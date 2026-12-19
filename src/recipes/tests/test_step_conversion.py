from importlib import import_module

from django.test import SimpleTestCase

preparation_to_steps = import_module(
    "recipes.migrations.0005_preparation_to_steps"
).preparation_to_steps


def image_embed(image_id):
    return f'<embed alt="" embedtype="image" format="fullwidth" id="{image_id}"/>'


class PreparationToStepsTests(SimpleTestCase):
    def test_empty_preparation_gives_no_steps(self):
        self.assertEqual(preparation_to_steps(""), [])
        self.assertEqual(preparation_to_steps("\n"), [])

    def test_each_item_of_an_ordered_list_becomes_a_step_in_order(self):
        steps = preparation_to_steps("<ol><li>Mix.</li>\n<li>Fry.</li></ol>")

        self.assertEqual(steps, [("<p>Mix.</p>", []), ("<p>Fry.</p>", [])])

    def test_each_item_of_an_unordered_list_becomes_a_step(self):
        steps = preparation_to_steps("<ul><li>Mix.</li><li>Fry.</li></ul>")

        self.assertEqual(steps, [("<p>Mix.</p>", []), ("<p>Fry.</p>", [])])

    def test_list_item_keeps_its_markup_and_nested_lists(self):
        steps = preparation_to_steps(
            "<ol><li>Mix <b>flour</b> &amp; eggs<ul><li>no lumps</li></ul></li></ol>"
        )

        self.assertEqual(
            steps,
            [("<p>Mix <b>flour</b> &amp; eggs</p><ul><li>no lumps</li></ul>", [])],
        )

    def test_mixed_preparation_makes_a_step_per_item_and_per_run_of_blocks(self):
        steps = preparation_to_steps(
            "<h2>Dough</h2><p>Mix.</p>"
            "<ol><li>Rest.</li><li>Roll.</li></ol>"
            "<p>Bake.</p>\n<p>Serve.</p>"
        )

        self.assertEqual(
            steps,
            [
                ("<h2>Dough</h2><p>Mix.</p>", []),
                ("<p>Rest.</p>", []),
                ("<p>Roll.</p>", []),
                ("<p>Bake.</p><p>Serve.</p>", []),
            ],
        )

    def test_image_embeds_leave_the_text_and_join_their_step(self):
        steps = preparation_to_steps(
            f"<p>Mix.</p>{image_embed(5)}"
            f"<ol><li>Fry.{image_embed(6)}{image_embed(7)}</li></ol>"
            f"<p>Serve.<embed embedtype='image' id='8'/></p>"
        )

        self.assertEqual(
            steps,
            [
                ("<p>Mix.</p>", [5]),
                ("<p>Fry.</p>", [6, 7]),
                ("<p>Serve.</p>", [8]),
            ],
        )

    def test_run_with_only_an_image_embed_becomes_a_step_without_text(self):
        steps = preparation_to_steps(f"{image_embed(5)}<ol><li>Fry.</li></ol>")

        self.assertEqual(steps, [("", [5]), ("<p>Fry.</p>", [])])

    def test_other_embeds_stay_in_the_text(self):
        video = '<embed embedtype="media" url="https://example.com/v"/>'

        steps = preparation_to_steps(f"<p>Watch.</p>{video}")

        self.assertEqual(steps, [(f"<p>Watch.</p>{video}", [])])

    def test_run_with_only_a_media_embed_becomes_a_step(self):
        video = '<embed embedtype="media" url="https://youtu.be/x"/>'

        steps = preparation_to_steps(f"<ol><li>A</li></ol>{video}")

        self.assertEqual(steps, [("<p>A</p>", []), (video, [])])

    def test_run_with_only_a_rule_becomes_a_step(self):
        steps = preparation_to_steps("<p>A</p><hr/><ol><li>B</li></ol><hr/>")

        self.assertEqual(
            steps, [("<p>A</p><hr/>", []), ("<p>B</p>", []), ("<hr/>", [])]
        )

    def test_stray_content_in_a_list_becomes_its_own_step(self):
        steps = preparation_to_steps(
            f"<ol>Prepare <b>first</b>\n<li>Mix.</li>\n{image_embed(5)}</ol>"
        )

        self.assertEqual(
            steps,
            [
                ("<p>Prepare <b>first</b></p>", []),
                ("<p>Mix.</p>", []),
                ("", [5]),
            ],
        )

    def test_no_list_item_is_dropped_beyond_the_step_limit(self):
        items = "".join(f"<li>Step {number}</li>" for number in range(60))

        steps = preparation_to_steps(f"<ol>{items}</ol>")

        self.assertEqual(
            [text for text, _ in steps], [f"<p>Step {n}</p>" for n in range(60)]
        )

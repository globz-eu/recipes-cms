from django.test import SimpleTestCase

from recipes.models import MAX_PICTURES_PER_STEP
from recipes.step_import import StepPicturesError, steps_keeping_pictures


def raw_step(step_id: str, text: str, picture_ids: list[str]) -> dict:
    return {
        "type": "step",
        "id": step_id,
        "value": {
            "text": text,
            "pictures": [
                {
                    "type": "item",
                    "id": picture_id,
                    "value": {"image": 1, "caption": picture_id},
                }
                for picture_id in picture_ids
            ],
        },
    }


def picture_ids_of(step: dict) -> list[str]:
    return [picture["id"] for picture in step["value"]["pictures"]]


class StepsKeepingPicturesTests(SimpleTestCase):
    def test_new_steps_have_text_and_no_pictures(self):
        steps = steps_keeping_pictures([], ["<p>Mix.</p>", "<p>Fry.</p>"])

        self.assertEqual(
            [(step["type"], step["value"]) for step in steps],
            [
                ("step", {"text": "<p>Mix.</p>", "pictures": []}),
                ("step", {"text": "<p>Fry.</p>", "pictures": []}),
            ],
        )
        self.assertNotEqual(steps[0]["id"], steps[1]["id"])

    def test_step_n_gets_new_text_and_keeps_its_id_and_pictures(self):
        current = [raw_step("a", "<p>Old A</p>", ["a1"]), raw_step("b", "", ["b1"])]

        steps = steps_keeping_pictures(current, ["<p>New A</p>", "<p>New B</p>"])

        self.assertEqual([step["id"] for step in steps], ["a", "b"])
        self.assertEqual(
            [step["value"]["text"] for step in steps], ["<p>New A</p>", "<p>New B</p>"]
        )
        self.assertEqual([picture_ids_of(step) for step in steps], [["a1"], ["b1"]])
        self.assertEqual(steps[0]["value"]["pictures"], current[0]["value"]["pictures"])

    def test_longer_list_appends_steps_without_pictures(self):
        steps = steps_keeping_pictures([raw_step("a", "", ["a1"])], ["A", "B"])

        self.assertEqual([picture_ids_of(step) for step in steps], [["a1"], []])
        self.assertNotEqual(steps[1]["id"], "a")

    def test_shorter_list_appends_dropped_pictures_to_the_new_last_step(self):
        current = [
            raw_step("a", "", ["a1"]),
            raw_step("b", "", ["b1", "b2"]),
            raw_step("c", "", ["c1"]),
        ]

        steps = steps_keeping_pictures(current, ["A"])

        self.assertEqual([step["id"] for step in steps], ["a"])
        self.assertEqual(picture_ids_of(steps[0]), ["a1", "b1", "b2", "c1"])

    def test_empty_list_removes_steps_without_pictures(self):
        current = [raw_step("a", "<p>A</p>", []), raw_step("b", "<p>B</p>", [])]

        self.assertEqual(steps_keeping_pictures(current, []), [])

    def test_empty_list_with_step_pictures_is_rejected(self):
        current = [raw_step("a", "", []), raw_step("b", "", ["b1"])]

        with self.assertRaisesMessage(StepPicturesError, "1 step picture"):
            steps_keeping_pictures(current, [])

    def test_empty_list_ignores_picture_slots_without_an_image(self):
        current = [raw_step("a", "", ["a1"])]
        current[0]["value"]["pictures"][0]["value"]["image"] = None

        self.assertEqual(steps_keeping_pictures(current, []), [])

    def test_picture_slots_without_an_image_are_dropped(self):
        current = [
            raw_step("a", "", [f"a{i}" for i in range(MAX_PICTURES_PER_STEP)]),
            raw_step("b", "", ["b1", "b2"]),
        ]
        for picture in current[0]["value"]["pictures"][1:]:
            picture["value"]["image"] = None
        current[1]["value"]["pictures"][0]["value"]["image"] = None

        steps = steps_keeping_pictures(current, ["A"])

        self.assertEqual(picture_ids_of(steps[0]), ["a0", "b2"])

    def test_shrinking_past_the_picture_limit_is_rejected(self):
        current = [
            raw_step("a", "", [f"a{i}" for i in range(MAX_PICTURES_PER_STEP)]),
            raw_step("b", "", ["b1"]),
        ]

        with self.assertRaisesMessage(StepPicturesError, "11 pictures"):
            steps_keeping_pictures(current, ["A"])

    def test_shrinking_to_exactly_the_picture_limit_is_accepted(self):
        current = [
            raw_step("a", "", [f"a{i}" for i in range(MAX_PICTURES_PER_STEP - 1)]),
            raw_step("b", "", ["b1"]),
        ]

        steps = steps_keeping_pictures(current, ["A"])

        self.assertEqual(len(picture_ids_of(steps[0])), MAX_PICTURES_PER_STEP)

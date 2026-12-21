import uuid
from collections.abc import Iterable, Mapping
from typing import Any

from wagtail.images.models import Image

from .models import MAX_PICTURES_PER_STEP


class StepPicturesError(Exception):
    """Raised when imported step texts cannot keep the recipe's step pictures."""


def _step(step_id: str, text: str, pictures: list[dict]) -> dict:
    return {
        "type": "step",
        "id": step_id,
        "value": {"text": text, "pictures": pictures},
    }


def _pictures_of(step: dict) -> list[dict]:
    """The step's pictures with an image; empty admin picture slots are left out."""
    return [
        picture
        for picture in step["value"]["pictures"]
        if picture["value"].get("image") is not None
    ]


def steps_keeping_pictures(current_raw: Iterable[dict], texts: list[str]) -> list[dict]:
    """
    Raw steps data with the given texts in order. Step N keeps the block id and
    pictures of the current step N; pictures of dropped steps move to the last step.
    """
    current = list(current_raw)
    dropped_pictures = [
        picture for step in current[len(texts) :] for picture in _pictures_of(step)
    ]
    if not texts:
        if dropped_pictures:
            raise StepPicturesError(
                f"Removing all steps would lose {len(dropped_pictures)} step "
                "picture(s); pass at least one step."
            )
        return []

    kept = [
        _step(step["id"], text, _pictures_of(step))
        for step, text in zip(current, texts, strict=False)
    ]
    added = [_step(str(uuid.uuid4()), text, []) for text in texts[len(current) :]]
    steps = kept + added
    if dropped_pictures:
        last_pictures = steps[-1]["value"]["pictures"] + dropped_pictures
        if len(last_pictures) > MAX_PICTURES_PER_STEP:
            raise StepPicturesError(
                f"The last step would get {len(last_pictures)} pictures from the "
                f"removed steps; the maximum is {MAX_PICTURES_PER_STEP}."
            )
        steps[-1]["value"]["pictures"] = last_pictures
    return steps


def steps_with_pictures(
    steps: Iterable[Mapping[str, Any]], images: Mapping[str, Image]
) -> list[dict]:
    """
    Raw steps data from validated steps, with new block ids and exactly the
    pictures each step names; a step without "pictures" has none.
    """
    return [
        _step(
            str(uuid.uuid4()),
            step["text"],
            [
                {
                    "type": "item",
                    "id": str(uuid.uuid4()),
                    "value": {
                        "image": images[picture["file"]].pk,
                        "caption": picture["caption"],
                    },
                }
                for picture in step.get("pictures", [])
            ],
        )
        for step in steps
    ]

from uuid import uuid4

from wagtail.images.models import Image
from wagtail.images.tests.utils import get_test_image_file

from home.models import HomePage
from recipes.models import RecipeGalleryPicture, RecipePage


def create_image(title: str, description: str = "") -> Image:
    return Image.objects.create(
        title=title,
        description=description,
        file=get_test_image_file(filename=f"{title}.png"),
    )


def step_blocks(steps: list[tuple[str, list[tuple[Image, str]]]]) -> list[dict]:
    """Raw steps StreamField data from (text, [(image, caption)]) pairs."""
    return [
        {
            "type": "step",
            "id": str(uuid4()),
            "value": {
                "text": text,
                "pictures": [
                    {
                        "type": "item",
                        "id": str(uuid4()),
                        "value": {"image": image.pk, "caption": caption},
                    }
                    for image, caption in pictures
                ],
            },
        }
        for text, pictures in steps
    ]


def create_recipe_with_pictures(slug: str = "pancakes") -> RecipePage:
    """
    A live English recipe with a main picture, two captioned gallery pictures and
    two steps showing the same pictures, one each.
    """
    mix, fry = create_image("step-1"), create_image("step-2")
    recipe = RecipePage(
        title=slug.capitalize(),
        slug=slug,
        main_picture=create_image("dish"),
        gallery=[
            RecipeGalleryPicture(image=mix, caption="Mix"),
            RecipeGalleryPicture(image=fry, caption="Fry"),
        ],
        steps=step_blocks(
            [
                ("<p>Mix the batter.</p>", [(mix, "Mix")]),
                ("<p>Fry.</p>", [(fry, "Fry")]),
            ]
        ),
    )
    HomePage.objects.get(locale__language_code="en").add_child(instance=recipe)
    return recipe


def gallery_of(page: RecipePage) -> list[tuple[str, str]]:
    return [(picture.image.title, picture.caption) for picture in page.gallery.all()]


def step_pictures_of(page: RecipePage) -> list[list[tuple[str, str]]]:
    """Per step, the (image title, caption) of each picture."""
    return [
        [
            (picture["image"].title, picture["caption"])
            for picture in step.value["pictures"]
        ]
        for step in page.steps
    ]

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


def create_recipe_with_pictures(slug: str = "pancakes") -> RecipePage:
    """A live English recipe with a main picture and two captioned gallery pictures."""
    recipe = RecipePage(
        title=slug.capitalize(),
        slug=slug,
        main_picture=create_image("dish"),
        gallery=[
            RecipeGalleryPicture(image=create_image("step-1"), caption="Mix"),
            RecipeGalleryPicture(image=create_image("step-2"), caption="Fry"),
        ],
    )
    HomePage.objects.get(locale__language_code="en").add_child(instance=recipe)
    return recipe


def gallery_of(page: RecipePage) -> list[tuple[str, str]]:
    return [(picture.image.title, picture.caption) for picture in page.gallery.all()]

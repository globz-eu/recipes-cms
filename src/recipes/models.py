from django.db import models
from modelcluster.fields import ParentalKey
from wagtail.admin.panels import FieldPanel, InlinePanel, MultiFieldPanel
from wagtail.blocks import CharBlock, ListBlock, RichTextBlock, StructBlock
from wagtail.fields import RichTextField, StreamField
from wagtail.images.blocks import ImageChooserBlock
from wagtail.models import Orderable, Page

MAX_STEPS = 50
MAX_PICTURES_PER_STEP = 10
# Wagtail's default rich text features without "image": step pictures replace embeds.
STEP_TEXT_FEATURES = [
    "h2",
    "h3",
    "h4",
    "bold",
    "italic",
    "ol",
    "ul",
    "hr",
    "link",
    "document-link",
    "embed",
]


class StepPictureBlock(StructBlock):
    # Optional so a deleted image (value None) never blocks publishing.
    image = ImageChooserBlock(required=False)
    caption = CharBlock(required=False, max_length=255)


class StepBlock(StructBlock):
    # Optional so gallery-only recipes can have a step with pictures only.
    text = RichTextBlock(features=STEP_TEXT_FEATURES, required=False)
    pictures = ListBlock(StepPictureBlock(), max_num=MAX_PICTURES_PER_STEP)


class RecipePage(Page):
    preparation = RichTextField(blank=True)
    steps = StreamField([("step", StepBlock())], blank=True, max_num=MAX_STEPS)
    preparation_time = models.PositiveIntegerField(
        blank=True, null=True, help_text="Preparation time in minutes"
    )
    cooking_time = models.PositiveIntegerField(
        blank=True, null=True, help_text="Cooking time in minutes"
    )
    number_of_people = models.PositiveSmallIntegerField(blank=True, null=True)
    main_picture = models.ForeignKey(
        "wagtailimages.Image",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    content_panels = Page.content_panels + [
        FieldPanel("main_picture"),
        MultiFieldPanel(
            [
                FieldPanel("number_of_people"),
                FieldPanel("preparation_time"),
                FieldPanel("cooking_time"),
            ],
            heading="Overview",
        ),
        InlinePanel("ingredients", label="Ingredients"),
        FieldPanel("preparation"),
        InlinePanel("gallery", label="Gallery"),
    ]

    api_fields = [
        "title",
        "ingredients",
        "preparation",
        "preparation_time",
        "cooking_time",
        "number_of_people",
    ]
    parent_page_types = ["home.HomePage"]
    subpage_types: list[str] = []


class RecipeIngredient(Orderable):
    page = ParentalKey(RecipePage, on_delete=models.CASCADE, related_name="ingredients")
    quantity = models.DecimalField(
        max_digits=8, decimal_places=2, blank=True, null=True
    )
    unit = models.CharField(max_length=50, blank=True, help_text="e.g. g, ml, tbsp")
    name = models.CharField(max_length=255)

    panels = [
        FieldPanel("quantity"),
        FieldPanel("unit"),
        FieldPanel("name"),
    ]
    api_fields = ["quantity", "unit", "name"]

    def __str__(self) -> str:
        quantity = f"{self.quantity.normalize():f}" if self.quantity else ""
        return " ".join(part for part in (quantity, self.unit, self.name) if part)


class RecipeGalleryPicture(Orderable):
    page = ParentalKey(RecipePage, on_delete=models.CASCADE, related_name="gallery")
    image = models.ForeignKey(
        "wagtailimages.Image", on_delete=models.CASCADE, related_name="+"
    )
    caption = models.CharField(max_length=255, blank=True)

    panels = [
        FieldPanel("image"),
        FieldPanel("caption"),
    ]

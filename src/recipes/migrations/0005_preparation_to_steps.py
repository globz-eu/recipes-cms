"""Convert RecipePage preparation and gallery into steps: pages, revisions, references.

`preparation_to_steps` needs only BeautifulSoup, so one-off scripts can reuse the
rule via `importlib.import_module("recipes.migrations.0005_preparation_to_steps")`.
"""

import json
import uuid
from collections import defaultdict

from bs4 import BeautifulSoup, NavigableString, Tag
from django.db import migrations
from django.db.models import Q
from wagtail.rich_text import extract_references_from_rich_text

LIST_TAGS = {"ol", "ul"}
BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ol", "ul", "hr", "blockquote"}
# Wagtail's namespace for ReferenceIndex.content_path_hash (_get_content_path_hash).
CONTENT_PATH_NAMESPACE = uuid.UUID("bdc70d8b-e7a2-4c2a-bf43-2a3e3fcbbe86")
# Same ids on a page and its revisions, so Wagtail's revision diffs compare steps by id.
BLOCK_ID_NAMESPACE = uuid.UUID("5d0f7a62-3c1e-4b8e-9a51-0c6e2f4d7b93")
# Wagtail records rich text references with model_path "preparation." (field name + ".").
OLD_REFERENCES = (
    Q(model_path="preparation")
    | Q(model_path__startswith="preparation.")
    | Q(model_path__startswith="gallery.")
)
STEP_REFERENCES = Q(model_path__startswith="steps.")
# The editor's limits in recipes.models when this migration was written; migrations
# must not import app code, which can change later.
MAX_PICTURES_PER_STEP = 10
MAX_STEPS = 50


def preparation_to_steps(html):
    """Steps as (text, embedded image ids): one per top-level list item and per run of other blocks."""
    steps = []
    run = []
    for node in list(BeautifulSoup(html, "html.parser").contents):
        if isinstance(node, Tag) and node.name in LIST_TAGS:
            steps.extend(_run_step(run))
            run = []
            steps.extend(_list_steps(node))
        else:
            run.append(node)
    steps.extend(_run_step(run))
    return steps


def _run_step(nodes):
    kept, image_ids = _pop_image_embeds(nodes)
    content = [node for node in kept if _has_content(node)]
    if not content and not image_ids:
        return []
    return [("".join(_html(node) for node in content), image_ids)]


def _list_steps(list_tag):
    """One step per item; content between items becomes a step of its own."""
    steps = []
    stray = []
    for node in list(list_tag.contents):
        if isinstance(node, Tag) and node.name == "li":
            steps.extend(_stray_step(stray))
            stray = []
            steps.append(_item_step(list(node.contents)))
        else:
            stray.append(node)
    steps.extend(_stray_step(stray))
    return steps


def _stray_step(nodes):
    return [_item_step(nodes)] if any(_has_content(node) for node in nodes) else []


def _item_step(nodes):
    kept, image_ids = _pop_image_embeds(nodes)
    parts = []
    inline = []
    for node in kept:
        if isinstance(node, Tag) and node.name in BLOCK_TAGS:
            parts.extend([_paragraph(inline), _html(node)])
            inline = []
        else:
            inline.append(node)
    parts.append(_paragraph(inline))
    return "".join(parts), image_ids


def _paragraph(nodes):
    content = "".join(_html(node) for node in nodes).strip()
    return f"<p>{content}</p>" if content else ""


def _pop_image_embeds(nodes):
    kept = []
    image_ids = []
    for node in nodes:
        if _is_image_embed(node):
            image_ids.extend(_embedded_image_id(node))
            continue
        if isinstance(node, Tag):
            for embed in node.find_all(_is_image_embed):
                image_ids.extend(_embedded_image_id(embed))
                embed.decompose()
        kept.append(node)
    return kept, image_ids


def _is_image_embed(node):
    return isinstance(node, Tag) and (
        node.name == "embed" and node.get("embedtype") == "image"
    )


def _embedded_image_id(embed):
    image_id = str(embed.get("id", ""))
    return [int(image_id)] if image_id.isdigit() else []


def _html(node):
    return node.decode() if isinstance(node, Tag) else node.output_ready()


def _is_blank(node):
    return isinstance(node, NavigableString) and not node.strip()


def _has_content(node):
    """False only for whitespace and for non-void tags left without text or child tags."""
    if isinstance(node, Tag):
        return bool(
            node.can_be_empty_element or node.find(True) or node.get_text().strip()
        )
    return bool(node.strip())


def _raw_steps(page_id, steps):
    """StreamField JSON of (text, [(image id, caption)]) steps, with ids by page and position."""
    return [
        {
            "type": "step",
            "value": {
                "text": text,
                "pictures": [
                    {
                        "type": "item",
                        "value": {"image": image_id, "caption": caption},
                        "id": _block_id(page_id, step_index, picture_index),
                    }
                    for picture_index, (image_id, caption) in enumerate(pictures)
                ],
            },
            "id": _block_id(page_id, step_index),
        }
        for step_index, (text, pictures) in enumerate(steps)
    ]


def _block_id(page_id, *position):
    return str(uuid.uuid5(BLOCK_ID_NAMESPACE, ".".join(map(str, [page_id, *position]))))


def _converted_steps(prepared, gallery, existing_image_ids):
    steps = [
        (
            text,
            [
                (image_id, "")
                for image_id in image_ids
                if image_id in existing_image_ids
            ],
        )
        for text, image_ids in prepared
    ]
    gallery_pictures = [
        picture for picture in gallery if picture[0] in existing_image_ids
    ]
    if gallery_pictures:
        last_text, last_pictures = steps[-1] if steps else ("", [])
        steps = [*steps[:-1], (last_text, last_pictures + gallery_pictures)]
    return [split for text, pictures in steps for split in _split_step(text, pictures)]


def _split_step(text, pictures):
    """The step with its first pictures, then empty-text steps holding the rest."""
    chunks = [
        pictures[start : start + MAX_PICTURES_PER_STEP]
        for start in range(0, len(pictures), MAX_PICTURES_PER_STEP)
    ] or [[]]
    return [(text, chunks[0]), *(("", chunk) for chunk in chunks[1:])]


def _recipe_content_type_ids(apps):
    """Ids, not instances: on a multi-migration reverse, the historical ContentType
    class can differ from the one other models' foreign keys point to."""
    content_type_model = apps.get_model("contenttypes", "ContentType")
    recipe = content_type_model.objects.get(app_label="recipes", model="recipepage")
    page = content_type_model.objects.get(app_label="wagtailcore", model="page")
    return recipe.pk, page.pk


def forward(apps, schema_editor):
    recipe_page_model = apps.get_model("recipes", "RecipePage")
    if not recipe_page_model.objects.exists():
        return
    recipe_type_id, page_type_id = _recipe_content_type_ids(apps)
    revision_model = apps.get_model("wagtailcore", "Revision")

    gallery = defaultdict(list)
    for page_id, image_id, caption in (
        apps.get_model("recipes", "RecipeGalleryPicture")
        .objects.order_by("page_id", "sort_order", "pk")
        .values_list("page_id", "image_id", "caption")
    ):
        gallery[page_id].append((image_id, caption))
    pages = [
        (page_id, preparation_to_steps(preparation or ""), gallery[page_id])
        for page_id, preparation in recipe_page_model.objects.values_list(
            "pk", "preparation"
        )
    ]
    revisions = [
        (
            revision,
            preparation_to_steps(revision.content.get("preparation") or ""),
            [
                (picture["image"], picture.get("caption", ""))
                for picture in revision.content.get("gallery", [])
            ],
        )
        for revision in revision_model.objects.filter(content_type_id=recipe_type_id)
    ]
    existing_image_ids = _existing_image_ids(apps, [*pages, *revisions])

    references = apps.get_model("wagtailcore", "ReferenceIndex")
    references.objects.filter(
        OLD_REFERENCES | STEP_REFERENCES, content_type_id=recipe_type_id
    ).delete()
    apps.get_model("recipes", "RecipeGalleryPicture").objects.all().delete()
    over_step_limit = set()
    for page_id, prepared, pictures in pages:
        raw = _raw_steps(
            page_id, _converted_steps(prepared, pictures, existing_image_ids)
        )
        if len(raw) > MAX_STEPS:
            over_step_limit.add(page_id)
        recipe_page_model.objects.filter(pk=page_id).update(steps=raw, preparation="")
        _index_references(
            apps,
            _step_references(raw),
            _page_source(recipe_type_id, page_type_id, page_id),
        )
    for revision, prepared, pictures in revisions:
        raw = _raw_steps(
            revision.object_id,
            _converted_steps(prepared, pictures, existing_image_ids),
        )
        if len(raw) > MAX_STEPS:
            over_step_limit.add(int(revision.object_id))
        content = {
            key: value
            for key, value in revision.content.items()
            if key not in {"preparation", "gallery"}
        }
        revision.content = {**content, "steps": json.dumps(raw)}
        revision.save(update_fields=["content"])
    if over_step_limit:
        print(
            f"recipes 0005: pages/revisions with more than {MAX_STEPS} steps: "
            f"{', '.join(map(str, sorted(over_step_limit)))}"
        )


def _existing_image_ids(apps, conversions):
    image_ids = {
        image_id
        for _, prepared, gallery in conversions
        for image_id in [
            *(image_id for _, ids in prepared for image_id in ids),
            *(image_id for image_id, _ in gallery),
        ]
    }
    image_model = apps.get_model("wagtailimages", "Image")
    return set(image_model.objects.in_bulk(image_ids))


def _page_source(recipe_type_id, page_type_id, page_id):
    return {
        "content_type_id": recipe_type_id,
        "base_content_type_id": page_type_id,
        "object_id": str(page_id),
    }


def _index_references(apps, found, source):
    """Mirror ReferenceIndex.create_or_update_for_object for the found references."""
    references = apps.get_model("wagtailcore", "ReferenceIndex")
    content_type_model = apps.get_model("contenttypes", "ContentType")
    references.objects.bulk_create(
        [
            references(
                **source,
                to_content_type_id=content_type_model.objects.get_by_natural_key(
                    *to_model_key
                ).pk,
                to_object_id=to_object_id,
                model_path=model_path,
                content_path=content_path,
                content_path_hash=uuid.uuid5(CONTENT_PATH_NAMESPACE, content_path),
            )
            for to_model_key, to_object_id, model_path, content_path in set(found)
        ]
    )


def _step_references(raw):
    """(target model key, target id, model path, content path) of each step reference."""
    for step in raw:
        text_path = f"steps.{step['id']}.text"
        for model, object_id, _, _ in extract_references_from_rich_text(
            step["value"]["text"]
        ):
            yield _base_model_key(model), str(object_id), "steps.step.text", text_path
        for picture in step["value"]["pictures"]:
            yield (
                ("wagtailimages", "image"),
                str(picture["value"]["image"]),
                "steps.step.pictures.item.image",
                f"steps.{step['id']}.pictures.{picture['id']}.image",
            )


def _legacy_references(preparation, gallery):
    """Like _step_references, for the preparation field and the gallery's (pk, image id)."""
    for model, object_id, model_path, content_path in extract_references_from_rich_text(
        preparation
    ):
        yield (
            _base_model_key(model),
            str(object_id),
            f"preparation.{model_path}",
            f"preparation.{content_path}",
        )
    for picture_id, image_id in gallery:
        yield (
            ("wagtailimages", "image"),
            str(image_id),
            "gallery.item.image",
            f"gallery.{picture_id}.image",
        )


def _base_model_key(model):
    parents = model._meta.get_parent_list()
    base = parents[-1] if parents else model
    return base._meta.app_label, base._meta.model_name


def reverse(apps, schema_editor):
    recipe_page_model = apps.get_model("recipes", "RecipePage")
    if not recipe_page_model.objects.exists():
        return
    recipe_type_id, page_type_id = _recipe_content_type_ids(apps)
    gallery_model = apps.get_model("recipes", "RecipeGalleryPicture")
    revision_model = apps.get_model("wagtailcore", "Revision")
    pages = [
        (page_id, list(steps.raw_data))
        for page_id, steps in recipe_page_model.objects.values_list("pk", "steps")
    ]
    revisions = [
        (revision, _revision_raw_steps(revision.content))
        for revision in revision_model.objects.filter(content_type_id=recipe_type_id)
    ]
    image_model = apps.get_model("wagtailimages", "Image")
    existing_image_ids = set(
        image_model.objects.in_bulk(
            {
                image_id
                for _, raw in [*pages, *revisions]
                for image_id, _ in _step_pictures(raw)
            }
        )
    )

    apps.get_model("wagtailcore", "ReferenceIndex").objects.filter(
        OLD_REFERENCES | STEP_REFERENCES, content_type_id=recipe_type_id
    ).delete()
    for page_id, raw in pages:
        preparation = _steps_to_preparation(raw)
        recipe_page_model.objects.filter(pk=page_id).update(
            preparation=preparation, steps=[]
        )
        gallery_model.objects.filter(page_id=page_id).delete()
        gallery_model.objects.bulk_create(
            gallery_model(
                page_id=page_id, image_id=image_id, caption=caption, sort_order=order
            )
            for order, (image_id, caption) in enumerate(
                _existing_pictures(raw, existing_image_ids)
            )
        )
        _index_references(
            apps,
            _legacy_references(
                preparation,
                gallery_model.objects.filter(page_id=page_id).values_list(
                    "pk", "image_id"
                ),
            ),
            _page_source(recipe_type_id, page_type_id, page_id),
        )
    for revision, raw in revisions:
        content = {
            key: value for key, value in revision.content.items() if key != "steps"
        }
        revision.content = {
            **content,
            "preparation": _steps_to_preparation(raw),
            "gallery": [
                {
                    "pk": None,
                    "sort_order": order,
                    "page": int(revision.object_id),
                    "image": image_id,
                    "caption": caption,
                }
                for order, (image_id, caption) in enumerate(
                    _existing_pictures(raw, existing_image_ids)
                )
            ],
        }
        revision.save(update_fields=["content"])


def _revision_raw_steps(content):
    steps = content.get("steps") or "[]"
    return json.loads(steps) if isinstance(steps, str) else steps


def _step_pictures(raw):
    return [
        (picture["value"].get("image"), picture["value"].get("caption", ""))
        for step in raw
        for picture in step["value"].get("pictures", [])
    ]


def _existing_pictures(raw, existing_image_ids):
    return [
        picture for picture in _step_pictures(raw) if picture[0] in existing_image_ids
    ]


def _steps_to_preparation(raw):
    items = [
        _unwrap_single_paragraph(text)
        for text in (step["value"].get("text") or "" for step in raw)
        if text.strip()
    ]
    return f"<ol>{''.join(f'<li>{item}</li>' for item in items)}</ol>" if items else ""


def _unwrap_single_paragraph(text):
    nodes = [
        node
        for node in BeautifulSoup(text, "html.parser").contents
        if not _is_blank(node)
    ]
    if len(nodes) == 1 and isinstance(nodes[0], Tag) and nodes[0].name == "p":
        return nodes[0].decode_contents()
    return text


class Migration(migrations.Migration):
    dependencies = [
        ("recipes", "0004_recipepage_steps"),
        ("wagtailcore", "0098_apitoken"),
        ("wagtailimages", "0027_image_description"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

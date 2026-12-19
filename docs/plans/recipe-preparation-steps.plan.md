# Plan: recipe preparation as ordered steps with inline pictures

Spec: [recipe-preparation-steps.spec.md](recipe-preparation-steps.spec.md) (source of truth).
Ticket: [recipes-cms issue #59](https://github.com/globz-eu/recipes-cms/issues/59), follow-up to [recipes-cms issue #52](https://github.com/globz-eu/recipes-cms/issues/52).

## Context and goal

- Today `RecipePage.preparation` (`RichTextField`) plus `RecipeGalleryPicture` rows feed `preparation` and `gallery` in the API.
- Goal: a `steps` StreamField (rich text plus own picture list), shown as numbered steps with pictures.
- Existing pages, revisions and the image reference index migrate automatically and reversibly.
- Four repos ship in order: recipes-frontend, recipes-cms, recipes-infrastructure, recipes-data.

## Verified Wagtail 8.1 / modelcluster behaviour (installed source)

- `StreamField(..., max_num=)` passes min/max to the top `StreamBlock` (`wagtail/fields.py:126`).
- `ListBlock` meta `min_num`/`max_num` enforced in `clean` only (`blocks/list_block.py:233-247`).
- Model save, `save_revision` and `revision.publish` never run block validation: the import must check limits itself.
- `ChooserBlock.to_python`/`bulk_to_python` return `None` for a deleted image, no error (`blocks/field_block.py:907-942`).
- `StreamValue` is lazy; `raw_data` exposes stored ids without image queries (`blocks/stream_block.py:727`).
- Per page, all step images load in one `in_bulk` (StreamBlock→StructBlock→ListBlock `bulk_to_python`); across pages it is N queries.
- Revision content stores a StreamField as a JSON string (`StreamField.value_to_string`, `fields.py:274-291`; `modelcluster/models.py:17-38`).
- Revision `gallery` is a list of `{pk, sort_order, page, image, caption}` dicts; unknown keys are ignored on load.
- `copy_for_translation` copies the StreamField value by reference (`models/copying.py:54`); no extra code needed.
- `StreamField.extract_references` feeds the reference index (`models/reference_index.py:401-414`).
- Reference index signals are disconnected during `migrate` (`signal_handlers.py:122-123`).
- Stale index rows with `model_path` `preparation`/`gallery…` raise `FieldDoesNotExist` in `source_field` (`reference_index.py:770-786`): image usage pages would 500.
- Default rich text features: `h2 h3 h4 bold italic ol ul hr link document-link embed image`.
- `EditorHTMLConverter` without `image` drops image embeds (`converters/editor_html.py:77-86`).

## Acceptance criteria

### recipes-cms: model and admin
1. Recipe edit view shows a "Steps" field; no "Preparation" or "Gallery" panel.
2. A step has rich text and an orderable list of pictures (image, optional caption).
3. Steps and pictures can be added, removed and reordered; publish stores form order.
4. Admin rejects a 51st step and an 11th picture in a step.
5. Step text editor offers today's features except image embeds.
6. Translate action copies steps and pictures; editing the copy leaves the source unchanged.
7. Deleting a step image keeps edit view, publish and detail API working (200).
8. Image usage page for a step image lists the recipe and returns 200.

### recipes-cms: data migration
9. One `<ol>`/`<ul>` preparation becomes one step per `<li>`, in order.
10. Mixed preparation: each `<li>` is a step; each run of non-list blocks is one step.
11. Empty preparation gives no steps.
12. Gallery pictures append, in order with captions, to the last step; else one empty-text step.
13. Each `<embed embedtype="image">` leaves the text; its image joins that step's pictures, empty caption.
14. Every RecipePage revision (all four locales) is converted; drafts open in the editor with steps.
15. After migration, Wagtail's `ReferenceIndex.create_or_update_for_object(page)` changes no rows.
16. Reverse migration: `preparation` is an `<ol>` of step texts; gallery holds all step pictures in order.
17. No text, list item or existing picture is missing after forward migration (pages and revisions), even beyond the 50 × 10 caps.

### recipes-cms: API
18. List and detail recipes carry `steps: [{text, pictures: [{large_url, alt, caption}]}]`, editor order.
19. `steps` is `[]` when empty; responses have no `preparation` or `gallery` keys.
20. `main_picture` is unchanged.
21. Deleted or unreadable step images are left out and logged; the step stays; no 500.
22. List query count does not grow with the number of recipes or step pictures.
23. Step page links are expanded to URLs, as `preparation` links are today.

### recipes-cms: bulk import
24. New recipe with `"steps": [{"text": …}]` gets those steps without pictures.
25. Update: step N gets new text and keeps step N's pictures (block id kept too).
26. Shorter list: pictures of dropped steps append to the new last step.
27. Empty or missing `steps` on a recipe with step pictures: 400 naming the recipe, nothing written.
28. Any `preparation` key: 400, nothing written, message says to use `steps`.
29. Disallowed markup and image embeds in step text are stripped like the admin allowlist.
30. More than 50 steps, or more than 10 pictures on the last step after shrinking: 400.
31. `import_recipes` command and API keep working (Affects); all-or-nothing rollback unchanged.

### recipes-frontend
32. Recipe with `steps`: "Preparation" section with an `<ol>`, each step's HTML then its pictures.
33. Step picture captions show only when set; pictures load lazily.
34. No "Gallery" section when `steps` is present.
35. Recipe with `preparation`/`gallery` and no `steps` renders exactly as today.
36. Empty `steps` shows no "Preparation" section.

### recipes-infrastructure and recipes-data
37. `reader-recipe.spec.ts` uploads `steps`, adds a step picture, sees it loaded from storage.
38. `editor.spec.ts` creates a recipe with a step and step picture through `wagtailPages.ts`.
39. Both runtime stack files pin the new recipes-cms and recipes-frontend releases (after merge).
40. Converted `recipes.json` imports into a fresh stack; per-recipe text matches the old preparation text.
41. Re-importing `recipes.json` after the migration keeps every step picture in place.
42. `scripts/import-recipes.sh` and `e2e-dev-stack.yml` work unchanged (Affects).

### Load
43. API: one image query plus one rendition prefetch for all step pictures of a response.
44. Steps are capped at 50 × 10 in admin and import, bounding row and revision size.
45. Data migration parses each page and revision HTML once.
46. Import reads a recipe's current steps once, from the already loaded page.

## Design

### recipes-cms: model (`src/recipes/models.py`)
- `StepPictureBlock(StructBlock)`: `image=ImageChooserBlock(required=False)`, `caption=CharBlock(required=False, max_length=255)`.
- `required=False` on the image: a deleted image (value `None`) never blocks publishing; API skips it.
- `StepBlock(StructBlock)`: `text=RichTextBlock(features=STEP_TEXT_FEATURES, required=False)`, `pictures=ListBlock(StepPictureBlock(), max_num=MAX_PICTURES_PER_STEP)`.
- `required=False` text: the migration creates empty-text steps for gallery-only recipes.
- `STEP_TEXT_FEATURES`: hard-coded default list minus `image` (registry scan at import time is unsafe).
- `RecipePage.steps = StreamField([("step", StepBlock())], blank=True, max_num=MAX_STEPS)`.
- Constants `MAX_STEPS = 50`, `MAX_PICTURES_PER_STEP = 10` in `models.py`, reused by the serializers.
- Panels: `FieldPanel("steps")` replaces `FieldPanel("preparation")` and `InlinePanel("gallery")`; `api_fields` swaps `preparation` for `steps`.

### recipes-cms: migrations (`src/recipes/migrations/`)
- `0004_recipepage_steps`: `AddField steps` (one-off default `[]`).
- `0005_preparation_to_steps`: `RunPython(forward, reverse)`; depends on `wagtailcore 0098_apitoken`.
- `0006_remove_preparation_and_gallery`: `RemoveField preparation`, `DeleteModel RecipeGalleryPicture`.
- Separate files keep Postgres from mixing row updates and `ALTER TABLE` in one transaction.
- Conversion logic is frozen inside `0005` (migrations never import app code).
- `preparation_to_steps(html) -> list[(text, [image_id])]`: pure, BeautifulSoup `html.parser` (Wagtail dependency).
- Top-level `ol`/`ul`: one step per direct `li`; inline content wrapped in `<p>`, nested lists kept.
- Other top-level nodes accumulate into a run; a run with text or embeds becomes one step.
- Embeds removed from text, ids appended to the containing step's pictures.
- Gallery rows (`sort_order`, `pk`) or revision `gallery` dicts append to the last step or a new empty one.
- Caps are not enforced here: nothing may be lost; the admin flags excess on the next save.
- Image ids that no longer exist are dropped (one `in_bulk` over historical `Image`).
- Raw block JSON written with fresh `uuid4` ids; ListBlock items use `{"type": "item", "value", "id"}`.
- Pages: `RecipePage.objects.filter(pk=…).update(steps=raw)` via historical model.
- Revisions: `Revision` rows with recipepage `content_type`; set `content["steps"] = json.dumps(raw)`, drop `preparation`, `gallery`.
- Reference index forward: delete recipe rows with `model_path` starting `preparation`/`gallery`.
- Then insert step rows from `steps_field.extract_references(value)`, mirroring `create_or_update_for_object`.
- Row fields: recipepage/page content types, `content_path_hash = uuid5(<Wagtail namespace>, path)`.
- Reverse: `<ol>` of step texts (single `<p>` unwrapped); gallery rows and revision dicts from all pictures.
- Reverse deletes `steps…` index rows; old rows return on next save (see Risks).
- Skip everything when there are no RecipePage rows (fresh databases lack content types).

### recipes-cms: API (`serializers.py`, `picture_serializers.py`, `views.py`)
- `picture_serializers.py`: drop `GalleryPictureListSerializer`, `GalleryPictureSerializer`.
- Add `step_image_ids(recipes)` over `steps.raw_data` and `load_step_images(ids)`.
- `load_step_images`: `Image.objects.prefetch_renditions(LARGE_FILTER_SPEC).in_bulk(ids)`.
- Add `StepsField(serializers.Field)`: reads `raw_data`, images from `context["step_images"]`.
- Text via `expand_db_html`; missing image or `UNREADABLE_IMAGE_ERRORS` skips the picture via `_log_left_out_picture`.
- `views.py`: remove the gallery `Prefetch`; override `get_serializer` to add `step_images` to context.
- `get_serializer` collects ids from the instance or the (paginated) recipe list once.
- `serializers.py`: `RecipeSerializer` fields swap `preparation`, `gallery` for `steps`; drop `RichTextField`.
- Trade-off: view-level batching over Wagtail's lazy per-page lookup (N+1 across recipes).

### recipes-cms: import (`serializers.py`, `importer.py`)
- `StepInputSerializer`: `text = CharField(allow_blank=True)`, sanitized with `STEP_TEXT_FEATURES`.
- Shared `_sanitize_rich_text(value, features)` replaces `validate_preparation`'s body.
- `RecipeTranslationInputSerializer.steps = StepInputSerializer(many=True, required=False, default=list, max_length=MAX_STEPS)`.
- A missing `steps` key means `[]`: full overwrite, as for every other field.
- `to_internal_value` rejects a `preparation` key with a `steps` hint (before DRF drops unknown keys).
- New pure module `src/recipes/step_import.py`: `steps_keeping_pictures(current_raw, texts) -> list[dict]`.
- It keeps block and picture ids by position and appends dropped steps' pictures to the last step.
- Raises `StepPicturesError` when pictures would be lost (empty list) or exceed 10 on the last step.
- `importer.py`: drop `preparation` from `PAGE_FIELDS`; `_apply_fields` sets `page.steps`.
- `_import_group` turns `StepPicturesError` into `RecipeImportError` naming slug and locale.
- Split keeps `importer.py` near its size guidance (210 lines today).

### recipes-frontend
- `src/api/recipes.ts`: add `StepPicture {large_url, alt, caption}`, `Step {text, pictures}`.
- `Recipe.steps?: Step[]`; `preparation?: string` and `gallery?` documented as legacy CMS fields.
- New `src/components/StepPictures.tsx`: figures for one step, no HTML injection.
- `RecipeDetail.tsx`: file-local `PreparationSteps` and `LegacyPreparation` (lint allows HTML only in this file).
- `steps !== undefined` picks steps; otherwise today's preparation plus `RecipeGallery`.
- `RecipeGallery.tsx` stays for the fallback only.
- `App.css`: step list and step picture styles next to the gallery styles.

### recipes-infrastructure
- `wagtailPages.ts`: `writeSteps` replaces `writePreparation` (add step, type text, add picture via chooser).
- New exported `addStepPicture(page, target, id, imageTitle)`: edit view, picture on step 1, publish.
- `reader-recipe.spec.ts`: `steps: [{text: "<p>Simmer.</p>"}]`; test adds the picture, checks text and loaded image.
- Pins in `Pulumi.staging-runtime.yaml`, `Pulumi.production-runtime.yaml`: `frontendVersion` first, then `containerImage` (after merge).

### recipes-data
- Convert with a one-off script outside the repo, calling `preparation_to_steps` from migration `0005`.
- Output `"steps": [{"text": …}]`, remove `preparation`; keep key order and indentation.

## Implementation steps (this run: branches and PRs, no releases, pins or deploys)

### 1. recipes-frontend (own branch and PR)
- Add `Step`, `StepPicture`, optional `steps`, legacy-optional `preparation` in `src/api/recipes.ts`; update unit fixtures.
- Add `StepPictures.tsx` with `tests/unit/components/StepPictures.test.tsx`.
- Render steps in `RecipeDetail.tsx` with the legacy fallback; extend `RecipeDetail.test.tsx`.
- Add step styles in `src/App.css`.
- Update e2e `fixtures.ts` (pancakes with steps, one legacy recipe) and `pictures.spec.ts`.
- Update `CLAUDE.md:37` and `.claude/rules/frontend.md` rich text wording to include step text.

### 2. recipes-cms (own branch and PR)
- Add blocks, `steps` field, panels and `0004`; tests for admin form, limits, order.
- Add `0005` with conversion, revisions and reference index; pure and executor tests.
- Serve `steps` in the API with batched images; drop `preparation`/`gallery` from `RecipeSerializer` and `views.py`.
- Accept `steps` in the import, reject `preparation`, add `step_import.py`; import tests.
- Remove `preparation`, `RecipeGalleryPicture` and add `0006`; move fixtures and tests to steps.
- Remove `preparation=` kwargs in `home/tests/test_migrations.py:41`, `test_dutch_migration.py:31,80`.
- Update `README.md` model, API and bulk upload sections.

### 3. recipes-infrastructure, PR B: e2e only (own branch and PR)
- Replace `writePreparation` with `writeSteps`, add `addStepPicture` in `wagtailPages.ts`.
- Move `reader-recipe.spec.ts` to `steps` plus step picture.
- Verify with `npm run lint`, `typecheck`, `test:unit`; e2e against a dev stack only if feasible without releases.

### 4. recipes-data (own branch and PR)
- Convert all 43 translations in `recipes.json` with the migration's rule.
- Verify with the script checks; if feasible, import into a dev stack running the recipes-cms worktree.

## After merge (user's go-ahead)

- recipes-frontend: release with `npm version minor`, push commit and tag.
- recipes-infrastructure PR A: bump `frontendVersion` in both runtime stack files; deploy production via its workflow.
- recipes-cms: `uv run invoke bump --part minor`, push commit and tag.
- recipes-infrastructure: bump `containerImage` in both runtime stack files; run e2e against the releases.
- recipes-data: import `recipes.json` only once the new recipes-cms release is deployed.

## Test strategy

### recipes-cms (`uv run invoke format`, `lint`, `test`; `test --postgres` for the migration)
- `recipes/tests/test_step_conversion.py`: pure `preparation_to_steps` cases for criteria 9-13 via `import_module`.
- `recipes/tests/test_step_migration.py`: `TransactionTestCase`, `serialized_rollback`, pattern of `oidc_auth/tests/test_id_key_backfill.py`.
- It migrates to `0004`, inserts page, gallery and revision rows with historical models, migrates forward.
- Asserts pages, revisions, editor load, reference index (15), usage page (8), then reverse (16).
- `picture_fixtures.py`: `create_recipe_with_pictures` builds step pictures; `gallery_of` becomes `step_pictures_of`.
- Move `test_picture_api.py`, `test_picture_models.py`, `test_picture_import.py`, `test_translate_action.py` to steps.
- `test_bulk_upload.py`: payloads use `steps`; add rejection, sanitizing, limits and merge cases.
- `test_views_and_models.py`: `preparation` assertions become `steps`, incl. expanded page links.
- Tests replaced because the behaviour is removed: gallery admin, gallery API, preparation import and API tests; report each by name.

### recipes-frontend (`npm run format`, `lint`, `build`, `test`, `test:e2e`)
- Unit: steps order, HTML, pictures after text, caption only when set, legacy fallback, empty steps.
- E2E (mock CMS): step pictures load; legacy-shape recipe still shows preparation and gallery.

### recipes-infrastructure (`npm run lint`, `typecheck`, `test:unit`)
- `E2E_TARGET=dev npm run test:e2e` only if a dev stack can run the unreleased CMS and frontend; stop it after.
- Otherwise the e2e run happens after the releases (see "After merge").

### recipes-data
- Script checks: tag-stripped, whitespace-normalised text equal per translation before and after.
- If feasible: import twice into a dev stack on the recipes-cms worktree; creates all, then updates all.

## Risks

- Converted `recipes.json` imported into an older CMS wipes preparations (it ignores `steps`); import only after the CMS release.
- The `e2e-dev-stack.yml` run triggered by the CMS release fails until PR B merges; rerun it then.
- Reference index rows are written by hand in `0005`; criterion 15 guards drift from Wagtail.
- After a rollback, old preparation and gallery usage rows return only on save or `rebuild_references_index`.
- Wagtail comments on `preparation`/`gallery` content paths may detach; check production for such comments before release.
- Editor drafts newer than the live page lose step pictures on re-import, as gallery drafts do today.

## Decisions

- Import without a `steps` key means `[]`: full overwrite, rejected if the recipe has step pictures.
- A shrinking import that pushes the last step over 10 pictures is rejected with an error.
- The migration ignores the 50 × 10 caps: nothing may be lost.
- Files outside Touches are fine: `step_import.py`, `StepPictures.tsx`, two `home/tests` files, recipes-frontend rule docs.
- The frontend pin (PR A) is deployed before the CMS pin.

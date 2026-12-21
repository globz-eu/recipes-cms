# Plan: sample data export with images

## Context and goal

- Ticket: [recipes-cms issue #55](https://github.com/globz-eu/recipes-cms/issues/55); spec: `docs/plans/sample-data-export.spec.md` (source of truth).
- Part of [recipes-infrastructure issue #4](https://github.com/globz-eu/recipes-infrastructure/issues/4); the job is [recipes-infrastructure issue #43](https://github.com/globz-eu/recipes-infrastructure/issues/43) (out of scope).
- Editors tick `include_in_sample` on `RecipePage`; `export_recipes` writes `recipes.json` plus `images.zip`.
- `import_recipes --images` loads both; the bulk-upload API stays JSON-only and rejects picture fields.
- Binding rules: `CLAUDE.md`, `.claude/rules/code-quality.md`, `.claude/rules/backend.md`.

## Acceptance criteria

Admin and migration
1. Recipe edit form shows checkbox "include in sample data", unticked on new and existing pages.
2. Ticking and saving the page keeps the value (form POST, then reload).
3. Migration 0007 on a database with recipes leaves every `RecipePage.include_in_sample = False`.

Serializer and API
4. `BulkUploadSerializer` accepts optional `main_picture` (object or `null`) and per-step `pictures` (list).
5. Picture entries need `file` matching `<40 hex>.<allowed ext>`, `title`; `alt` and step `caption` default `""`.
6. `POST /api/recipes/bulk-upload/` with any picture field returns 400 naming the field and `import_recipes --images`.
7. Bulk upload without picture fields behaves unchanged (existing `test_bulk_upload`, `test_picture_import` pass untouched).
8. recipes-data style JSON via `import_recipes` keeps pictures by position, with or without `--images`.

Import with pictures
9. A translation with any picture field replaces main picture and all step pictures with the JSON's.
10. In such a translation a missing `main_picture` means none; a step without `pictures` has none.
11. JSON naming picture files without `--images` fails before any write.
12. An archive file whose hash matches an existing `Image.file_hash` reuses it; title and alt unchanged.
13. One file named by several pictures yields one Wagtail image.
14. Re-running the same import creates no images; pages are updated in place.
15. New images go to the root collection with exported title and `description` = alt.
16. Archive failures each fail the import naming the file, writing no pages, image rows or files.
17. Those failures: a JSON-named file missing, or an extra member.
18. Also: a bad name, a `/` or `..` path, or a hash differing from the name.
19. Also: size over `WAGTAILIMAGES_MAX_UPLOAD_SIZE` (header or bytes read), or not a valid image.
20. A recipe failing in the import leaves no new image rows and no new storage files.
21. Archive members are streamed one at a time; nothing reads the whole archive into memory.

Export: selection
22. A page counts as ticked when its latest revision has the tick (draft or published).
23. A page without unpublished changes counts as ticked when its row has the tick.
24. Tick saved only as a draft on a live page → recipe exported; untick saved as draft → not exported.
25. One ticked translation exports one group with every live translation sharing its `translation_key`.
26. Never-published or unpublished translations are left out; a group without live translations is left out.

Export: content
27. A live page with a newer draft exports the live content, not the draft's.
28. Each translation has its fields, `live: true`, `main_picture` (maybe `null`), and per step `pictures` (maybe `[]`).
29. Ingredient `quantity` is exported as a decimal string (e.g. `"200.00"`) or `null`.
30. Picture entries are `{"file", "title", "alt"}`, plus `"caption"` on steps; empty picture slots left out.
31. Internal page and document links in step text become their link text; external links stay.
32. `images.zip` holds exactly one file per distinct named image, `<file_hash>.<ext>`, original bytes.
33. An unreadable image original is left out with a warning naming the image id; export succeeds.
34. No ticked recipe, or none with a live translation, fails with a clear message, writing no files.
35. A failure partway leaves no files at the given paths (temp files, moved into place at the end).
36. Output holds no users, sessions, social-auth rows, drafts, revisions, renditions or `include_in_sample`.
37. Export queries do not grow with the number of ticked recipes (same count for 1 and 3).
38. Export output passes `BulkUploadSerializer`; export → import into an empty DB reproduces recipes, pictures, captions, alt.
39. `/api/recipes/` shows the imported recipes and pictures (read API unchanged).
40. `uv run invoke lint` and `uv run invoke test` pass.

## Design

Touched files (beyond the spec's Touches, agreed as plan detail)
- New: `src/recipes/picture_files.py`, `image_archive.py`, `image_import.py`, `sample_export.py`, `sample_links.py`, `sample_files.py`.
- New: `src/recipes/management/commands/export_recipes.py`, `migrations/0007_recipepage_include_in_sample.py`.
- Changed: `models.py`, `serializers.py`, `views.py`, `importer.py`, `step_import.py`, `management/commands/import_recipes.py`.
- Changed: `src/recipe_cms/settings/base.py`, `README.md`, `CLAUDE.md`.

Model and API
- `models.py`: `include_in_sample = BooleanField(default=False, verbose_name="include in sample data")`; `FieldPanel` in `content_panels`.
- `migrations/0007`: `AddField` only.
- `picture_files.py` (pure): `PICTURE_FILE_PATTERN` from `wagtail.images.utils.get_allowed_image_extensions`.
- Also there: `picture_file_name(file_hash, extension)`, `picture_file_names(groups) -> set[str]`, `has_picture_fields(translation) -> bool`.
- `serializers.py`: `PictureInputSerializer`, `StepPictureInputSerializer`; fields have no default, so absence stays visible.
- `serializers.py`: `picture_field_errors(groups) -> dict`, used by `views.py:bulk_upload` to raise `ValidationError`.

Import
- `step_import.py`: `steps_with_pictures(steps, images) -> list[dict]`; new block ids, `{"image": pk, "caption"}` items.
- `importer.py`: `import_recipes(groups, user=None, images: Mapping[str, Image] | None = None)`.
- `importer.py`: `_apply_fields` branches on `has_picture_fields`; extract `_apply_pictures`.
- `importer.py`: bundle `homepages`, `user`, `images`, `result` in a `_ImportRun` dataclass for `_import_group`.
- `image_archive.py`: `extract_pictures(archive_path, names, directory) -> dict[str, Path]`; raises `ImageArchiveError(file)`.
- `image_archive.py`: checks names and `ZipInfo` sizes first, then streams each member with sha1 and byte limit.
- `image_archive.py`: validates each extracted file with `wagtail.images.fields.WagtailImageField().clean`.
- `image_import.py`: `import_recipes_with_images(groups, archive_path) -> ImportResult`.
- `image_import.py`: extracts to a `TemporaryDirectory`, then one `transaction.atomic()` around image create/reuse and `import_recipes`.
- `image_import.py`: reuse by `Image.objects.filter(file_hash=...)`; new images set `file_hash`, `file_size`, root collection.
- `image_import.py`: records new `image.file.name`s and deletes them from storage on any exception, then re-raises.
- `import_recipes` command: `--images` (`Path`); fails if `picture_file_names` is non-empty and no archive.

Export
- `sample_export.py`: `ticked_translation_keys()` in one query.
- That query: `Q(has_unpublished_changes=False, include_in_sample=True) | Q(has_unpublished_changes=True, latest_revision__content__include_in_sample=True)`.
- `sample_export.py`: `build_sample(): SampleExport` with `groups` and `images: dict[str, Image]`.
- Content: `RecipePage.objects.live()` by key; the page row is the live version (`save_revision` leaves it untouched).
- That queryset: `select_related("locale", "main_picture")`, `prefetch_related("ingredients")`, ordered by key and locale.
- Step images via `picture_serializers.step_image_ids` and one `Image.objects.in_bulk`.
- Picture names via `image.get_file_hash()`, extension from `Path(image.file.name).suffix.lower()`.
- `quantity` serialized as `str(Decimal)`; `None` stays `null`.
- `sample_links.py` (pure): `unlink_internal_links(html) -> str` unwraps `<a linktype="page|document">`.
- It uses BeautifulSoup (`bs4`, already a Wagtail dependency) `unwrap()`; external `<a href>` untouched.
- `sample_files.py`: `write_sample(sample, json_path, zip_path)` writes temp files beside the targets.
- It opens each original (`image.open_file()`), catches `picture_serializers.UNREADABLE_IMAGE_ERRORS`, logs, drops from JSON.
- It streams with `shutil.copyfileobj` into `ZipFile.open(name, "w")`; `Path.replace` both at the end.
- `export_recipes` command: args `json_path`, `zip_path`; calls `build_sample`, `write_sample`; empty → `CommandError`.
- `settings/base.py`: `WAGTAILIMAGES_MAX_UPLOAD_SIZE = 10 * 1024 * 1024` made explicit.

Trade-offs
- Tick read from revision JSON in the query: no per-page revision loads, works on SQLite and Postgres.
- Extract-then-validate before any DB write meets "nothing written" without storage rollback for archive errors.
- Image creation stays outside `importer.py`, which only maps file names to `Image`s; the API path is untouched.
- Rejected: base64 images in the JSON (memory); archive support in the API (spec Limits).

## Implementation steps

1. Add field, panel and migration 0007; tests `tests/test_sample_flag.py` (criteria 1–3; migration test like `test_step_migration.py`).
2. Add `picture_files.py`, serializer picture inputs, API rejection, command check without `--images`; tests `tests/test_picture_input.py` (4–8, 11).
3. Add `steps_with_pictures`, `images` mapping and `_ImportRun` in `importer.py`; tests `tests/test_picture_replace.py` (7–10).
4. Add `WAGTAILIMAGES_MAX_UPLOAD_SIZE` and `image_archive.py`; tests `tests/test_image_archive.py` with in-test zip builders (16–19, 21).
5. Add `image_import.py` and `--images`; tests `tests/test_import_images.py` (12–15, 20; storage via `default_storage.exists`).
6. Add `sample_links.py`; tests `tests/test_sample_links.py` (31).
7. Add `sample_export.py`; tests `tests/test_sample_export.py` (22–30, 36–37 with `assertNumQueries`).
8. Add `sample_files.py` and `export_recipes`; tests `tests/test_export_command.py` (32–35, 38–39 round trip).
9. Update README "Bulk recipe upload" (picture fields, both commands) and CLAUDE.md "Bulk import"; run lint and tests (40).

## Risks

- `get_file_hash()` saves the hash on images that lack one, a write in production during export.
- A read error mid-stream after a zip entry is opened cannot drop that entry; plan treats it as export failure.
- Crafting a zip whose header understates size is awkward; the byte-limit check may need a stream-level unit test.
- `WagtailImageField.clean` reads one member (≤ 10 MiB) into memory; within the per-member bound.
- New images' storage names may get Wagtail's random suffix; cleanup must use the saved name, not the member name.
- JSON lookup on `Revision.content` depends on Wagtail storing fields at the top level; test 24 guards it.

## Open questions

- None; the coordinator answered all earlier questions (tick from latest revision, links unwrapped, string quantity, new block ids, extra modules).

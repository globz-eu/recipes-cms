# Sample data export with images

### Intent
- Editors tick "include in sample data" on recipes in production, so staging (for testing) and dev environments can be filled with real recipes and their pictures.
- `export_recipes` writes the ticked recipes as `recipes.json` (the `import_recipes` format) plus a zip of their images; `import_recipes --images` loads both.
- Delivers step 2 of the content sync in recipes-infrastructure `docs/environments.md`; the production job that runs it is recipes-infrastructure issue #43.

### Done when
- An editor opens a recipe in the Wagtail admin → a checkbox "include in sample data" is there, unticked for existing and new recipes; ticking it and saving keeps it.
- `manage.py migrate` on a database with recipes → every existing `RecipePage` has `include_in_sample = False`.
- `export_recipes recipes.json images.zip` with one ticked translation of a recipe → `recipes.json` holds one group with every published translation of that recipe (shared `translation_key`), whether or not the siblings are ticked, in the `BulkUploadSerializer` format.
- Export with no ticked recipe (or none with a published translation) → fails with a clear message and writes no files (an empty `recipes` list is not importable).
- A translation that has never been published or is unpublished → left out of the group; a group with no published translation is left out.
- Export of a live page with unpublished changes → it carries the live revision's content, not the draft's.
- Export → each exported translation carries its published version's fields, `live: true`, and its pictures: `main_picture` and per step `pictures` as `{"file": "<file_hash>.<ext>", "title": ..., "alt": ...}` (step pictures add `"caption"`); a step picture slot without image is left out; every exported translation has `main_picture` (possibly `null`) and every step has `pictures` (possibly `[]`).
- Export → `images.zip` holds exactly one file per distinct image the JSON names, named `<Wagtail file_hash>.<original extension>`, with the original file's bytes; nothing else.
- An image whose original file cannot be read from storage at export → that picture is left out, a warning names the image id, the export still succeeds.
- `import_recipes recipes.json --images images.zip` into an empty environment → recipes, translations, main pictures and step pictures (with captions and alt text) match the exported ones; the API shows them.
- Import of a translation whose JSON has any picture field (`main_picture`, or `pictures` on any step) onto an existing recipe → its main picture and all step pictures are replaced by the JSON's: each step is its text plus its own JSON pictures, without today's keep-by-position logic; a missing `main_picture` or step `pictures` in that translation means none.
- Import of a translation whose JSON has no picture fields (e.g. recipes-data's `recipes.json`), with or without `--images` → existing pictures are kept exactly as today.
- An archive file whose content hash matches an existing Wagtail image's `file_hash` → that image is reused as it is (its title and alt text are not changed), no new image or file is created.
- Same file named by several pictures → one Wagtail image.
- Re-running the same import → no new images, pages updated in place.
- New images are created in the root collection with the exported title and alt text (Wagtail `description`).
- The JSON names picture files but `--images` is missing → the command fails before writing anything.
- The export fails partway (e.g. storage error other than an unreadable image, disk full) → no output files are left at the given paths (written to temporary files, moved into place at the end).
- `POST /api/recipes/bulk-upload/` with picture fields → 400 naming the field, saying pictures need `import_recipes --images`; without picture fields → unchanged behaviour.

### Failed when
- The archive misses a file the JSON names, holds a file the JSON does not name, has a name not matching `<40 hex chars>.<allowed image extension>`, a path with `/` or `..`, a file larger than `WAGTAILIMAGES_MAX_UPLOAD_SIZE` (by header or by bytes read), a file whose content hash differs from its name, or a file that is not a valid image → the import fails with a message naming the file, and nothing is written: no pages, no image rows, no new files in storage.
- Any recipe in the import fails → no new image rows or image files are left behind (storage writes cleaned up, not just the database rolled back).
- The export contains users, sessions, social-auth rows, drafts, revisions or the `include_in_sample` flag of unticked recipes.
- Export of a ticked recipe pulls in unpublished translation content or another recipe's translations.
- Existing imports (recipes-data `recipes.json` via `import_recipes` or the API, recipes-infrastructure `scripts/import-recipes.sh`) behave differently, including picture keeping by position.
- The command or API loads the whole archive into memory at once.

### Limits
- Command only: the bulk-upload API stays JSON-only and gets no archive support or higher limit.
- Exports only content: recipes, ingredients, steps, pictures; never users, sessions, social-auth rows, page revisions or Wagtail image renditions.
- Export takes each page's published (live) version; drafts never leave production.
- One way: production → staging/dev; running the export job and storing its output is recipes-infrastructure issue #43, not this change.
- `include_in_sample` is not part of the JSON format; imported pages get the default `False`.
- Image metadata carried: title, alt text (`description`), file; no focal point, tags or collection structure.
- Zip format, stdlib `zipfile`; no new dependency.
- Public repo: no production identifiers in code, docs or tests.
- recipes-cms rules: `.claude/rules/code-quality.md`, `.claude/rules/backend.md`; `uv run invoke lint` and tests pass.

### Touches
- [recipes-cms: src/recipes/models.py](../../src/recipes/models.py) – `include_in_sample` BooleanField (default False) and its admin panel "include in sample data"
- [recipes-cms: src/recipes/migrations/](../../src/recipes/migrations/) – migration 0007 adding the field
- [recipes-cms: src/recipes/serializers.py](../../src/recipes/serializers.py) – optional `main_picture` and step `pictures` input fields; the API rejects them
- [recipes-cms: src/recipes/importer.py](../../src/recipes/importer.py) – set or replace pictures from given images when the JSON has picture fields; keep today's behaviour otherwise
- [recipes-cms: src/recipes/step_import.py](../../src/recipes/step_import.py) – steps built from JSON pictures instead of kept ones when given
- [recipes-cms: src/recipes/views.py](../../src/recipes/views.py) – reject picture fields in bulk upload
- [recipes-cms: src/recipes/management/commands/import_recipes.py](../../src/recipes/management/commands/import_recipes.py) – `--images <zip>` option, archive validation, image create/reuse
- [recipes-cms: src/recipes/management/commands/export_recipes.py](../../src/recipes/management/commands/export_recipes.py) – new command
- [recipes-cms: README.md](../../README.md) – export/import commands and the picture fields of the format
- [recipes-cms: CLAUDE.md](../../CLAUDE.md) – bulk import notes: pictures replaced when given

### Affects
- [recipes-cms: src/recipes/picture_serializers.py](../../src/recipes/picture_serializers.py) – reads `main_picture` and step picture raw data for the API → keeps working unchanged
- [recipes-infrastructure: scripts/import-recipes.sh](https://github.com/globz-eu/recipes-infrastructure/blob/main/scripts/import-recipes.sh) – posts recipes-data `recipes.json` to the bulk-upload API → keeps working unchanged (no picture fields)
- [recipes-data: recipes.json](../../../recipes-data/recipes.json) – the seed in the import format → keeps working unchanged
- [recipes-frontend: recipe API client](https://github.com/globz-eu/recipes-frontend) – reads `/api/recipes/` → keeps working unchanged (read API unchanged)
- [recipes-infrastructure issue #43](https://github.com/globz-eu/recipes-infrastructure/issues/43) – will run `export_recipes` in production and `import_recipes --images` in staging/dev → uses the command interface defined here (later change)

### Load
- Export – reads every ticked recipe's translations (queries per recipe bounded by prefetching translations and images) and streams each distinct image original from S3 into the zip on local disk – one file in memory chunk at a time; size grows with ticked recipes, bounded by editors' choice
- Import archive – reads only members the JSON names, each checked against `WAGTAILIMAGES_MAX_UPLOAD_SIZE` (10 MiB) before and while reading; member count bounded by `MAX_RECIPES_PER_UPLOAD` (500) × pictures per recipe
- Import images – one hash lookup per distinct file (`file_hash`), one image row and one storage write per new image; re-imports write nothing new
- Import transaction – still one outer transaction; new storage files tracked and deleted on failure

# Recipe preparation as ordered steps with inline pictures

### Intent
- Readers see a recipe's preparation as numbered steps, each with the picture(s) that illustrate it right under its text, instead of one text block plus a separate gallery (recipes-cms issue #59, follow-up to issue #52)
- Editors write and reorder steps, and attach pictures to a step, in the Wagtail admin; bulk import writes steps too
- Existing recipes move to steps automatically, so no text or picture is lost

### Done when
- An editor opens a recipe in the admin → a "Steps" list where each step has rich text and its own orderable list of pictures (image plus optional caption); steps and pictures can be added, removed and reordered
- `GET /api/recipes/` and `/api/recipes/<id>/` → each recipe has `steps: [{"text": "<html>", "pictures": [{"large_url", "alt", "caption"}]}]` in editor order (`[]` when none) and no `preparation` or `gallery` keys; `main_picture` is unchanged
- A step picture whose image was deleted, or whose file cannot be read → left out of that step's `pictures` (logged, as the gallery does today); the step itself still appears
- The migration runs on a recipe whose preparation is one `<ol>` or `<ul>` → one step per list item, in order
- The migration runs on a recipe whose preparation mixes lists and other blocks → each list item becomes a step, and each run of consecutive non-list blocks (paragraphs, headings) becomes one step, in document order
- The migration runs on a recipe with an empty preparation → no steps
- The migration runs on a recipe with gallery pictures → they move, in order and with their captions, to the end of the last step's pictures; with no steps, they go to one new step with empty text; pictures beyond 10 in a step move, in order, to extra steps with empty text of at most 10 pictures each
- The migration yields a recipe with more than 50 steps → all steps are kept and the page ids are printed, so editors can shorten the recipe before saving
- The migration runs on a preparation with embedded images (`<embed embedtype="image">`) → each embed is removed from the text and its image is appended to the pictures of the step it was in, with an empty caption
- The migration runs → every revision of every RecipePage is converted too, so drafts and the admin editor show the steps (also in all four locales)
- The migration is reversed → each recipe gets a `preparation` that is an `<ol>` of its step texts and a gallery of all step pictures in order
- Bulk import (API and `import_recipes`) gets `"steps": [{"text": "<html>"}, ...]` for a new recipe → the recipe has those steps without pictures
- Bulk import updates an existing recipe → step N gets the new text and keeps the pictures existing step N had; if the new list is shorter, the pictures of dropped steps are appended to the new last step
- Bulk import sends a `preparation` key → that recipe is rejected (400, nothing written) with an error saying to use `steps`
- Step text in an import containing markup the editor does not allow, or an image embed → stripped the same way the admin's rich text allowlist does
- recipes-frontend gets a recipe with `steps` → a "Preparation" section with a numbered list, each step's HTML followed by its pictures (with caption when set); the "Gallery" section is gone
- recipes-frontend gets a recipe from a CMS that still sends `preparation`/`gallery` and no `steps` → it renders them as before (so the frontend can be released first)
- `recipes-data/recipes.json` is converted to `steps` with the migration's rule → importing it into a fresh stack succeeds and shows the same text as before
- recipes-infrastructure e2e (`reader-recipe.spec.ts`, admin helpers in `wagtailPages.ts`) create recipes with steps and a step picture → they pass against the new CMS and frontend releases, with the step picture loaded from storage

### Failed when
- Any preparation text, list item or picture (gallery or embedded) of an existing recipe or revision is missing after the migration
- A re-import of `recipes.json` drops or reshuffles pictures on steps whose position did not change
- A re-import with fewer steps loses pictures instead of moving them to the last step
- An import with an empty `steps` list for a recipe whose steps have pictures silently drops them (it must be rejected with an error naming the recipe)
- The Translate action, revisions, publishing or deleting a recipe or an image breaks or errors because of the steps field
- The recipe list or detail API errors (500) on a deleted or unreadable step image
- An image's usage in the Wagtail admin no longer shows the recipes whose steps use it
- The frontend shows a blank or broken page during the window where the CMS and frontend releases differ
- Step text from an import renders markup the admin editor would not allow (XSS through the API)

### Limits
- Steps live in a Wagtail StreamField on `RecipePage` (`steps`: a list of step blocks with rich text and a list of image plus caption blocks), because Wagtail 8.1 has no nested InlinePanel; chosen over fixed picture slots and over a custom nested panel
- My call: at most 50 steps per recipe and 10 pictures per step, enforced in the admin and the import
- My call: step text allows the same rich text features as `preparation` today except image embeds; pictures belong in the step's picture list
- `preparation` and `gallery` (`RecipeGalleryPicture`) are removed from the model, the API and the import in the same migration chain as the conversion; no import format accepts `preparation` any more
- `main_picture` and its API field stay unchanged
- Revisions are converted in place by the data migration; no other migration is edited (repo rule)
- Imports go through `save_revision` then `publish`/`unpublish`, all-or-nothing, as today (repo rule)
- Release order: recipes-frontend first (tolerates both shapes), then recipes-cms, then the recipes-infrastructure e2e change and its version pins; recipes-data is converted once the CMS release exists
- Out of scope: per-step timers, ingredient links per step, step headings or sections, moving pictures between steps automatically by any rule other than position

### Touches
- [recipes-cms: src/recipes/models.py](../../src/recipes/models.py) – replace `preparation` and `RecipeGalleryPicture` with a `steps` StreamField and its blocks; admin panels
- [recipes-cms: src/recipes/migrations/](../../src/recipes/migrations/) – new schema and data migrations: add `steps`, convert pages and revisions (reversible), drop `preparation` and the gallery
- [recipes-cms: src/recipes/serializers.py](../../src/recipes/serializers.py) – API `steps` field in place of `preparation`/`gallery`; import `steps` input with rich text allowlist, limits and `preparation` rejection
- [recipes-cms: src/recipes/picture_serializers.py](../../src/recipes/picture_serializers.py) – step picture rendering (leave out deleted or unreadable images); gallery serializers removed
- [recipes-cms: src/recipes/views.py](../../src/recipes/views.py) – drop the gallery prefetch; batch the image and rendition lookup for step pictures
- [recipes-cms: src/recipes/importer.py](../../src/recipes/importer.py) – write steps, keep pictures by position, move pictures of dropped steps to the last step, reject emptying steps that have pictures
- [recipes-cms: src/recipes/tests/](../../src/recipes/tests/) – picture fixtures and the gallery, import, API and translate tests move to steps
- [recipes-cms: README.md](../../README.md) – model, API and bulk upload format docs
- [recipes-frontend: src/api/recipes.ts](https://github.com/globz-eu/recipes-frontend/blob/main/src/api/recipes.ts) – `Step` and `StepPicture` types; `preparation` and `gallery` become optional legacy fields
- [recipes-frontend: src/components/RecipeDetail.tsx](https://github.com/globz-eu/recipes-frontend/blob/main/src/components/RecipeDetail.tsx) – render steps with their pictures; fall back to `preparation` plus gallery when `steps` is absent
- [recipes-frontend: src/components/RecipeGallery.tsx](https://github.com/globz-eu/recipes-frontend/blob/main/src/components/RecipeGallery.tsx) – kept only for the fallback, or replaced by a step pictures component
- [recipes-frontend: src/App.css](https://github.com/globz-eu/recipes-frontend/blob/main/src/App.css) – step and step picture styles
- [recipes-frontend: tests/](https://github.com/globz-eu/recipes-frontend/tree/main/tests) – unit fixtures, `RecipeDetail`/`RecipeGallery` tests, e2e `fixtures.ts` and `pictures.spec.ts`
- [recipes-infrastructure: tests/e2e/reader-recipe.spec.ts](https://github.com/globz-eu/recipes-infrastructure/blob/main/tests/e2e/reader-recipe.spec.ts) – bulk upload `steps`, attach the image to a step in place of a preparation embed
- [recipes-infrastructure: tests/e2e/support/wagtailPages.ts](https://github.com/globz-eu/recipes-infrastructure/blob/main/tests/e2e/support/wagtailPages.ts) – fill the steps editor instead of the Preparation rich text
- [recipes-data: recipes.json](https://github.com/globz-eu/recipes-data/blob/main/recipes.json) – convert all 43 translations from `preparation` to `steps`

### Affects
- [recipes-cms: src/recipes/management/commands/import_recipes.py](../../src/recipes/management/commands/import_recipes.py) – calls the import service → keeps working unchanged
- [recipes-cms: src/home/migrations/0006_grant_submit_translation.py](../../src/home/migrations/0006_grant_submit_translation.py) and the simple_translation Translate action – copy page fields including StreamFields → keeps working unchanged
- [recipes-cms: src/image_auth/views.py](../../src/image_auth/views.py) – serves the renditions the step pictures link to → keeps working unchanged
- [recipes-infrastructure: scripts/import-recipes.sh](https://github.com/globz-eu/recipes-infrastructure/blob/main/scripts/import-recipes.sh) – posts `recipes.json` as-is → keeps working unchanged once recipes-data is converted
- [recipes-infrastructure: Pulumi.staging-runtime.yaml, Pulumi.production-runtime.yaml](https://github.com/globz-eu/recipes-infrastructure/blob/main/Pulumi.staging-runtime.yaml) – pin `containerImage` and `frontendVersion` → must change too (bump to the new releases, in the release order above)
- [recipes-infrastructure: .github/workflows/e2e-dev-stack.yml](https://github.com/globz-eu/recipes-infrastructure/blob/main/.github/workflows/e2e-dev-stack.yml) – runs the e2e suite against the newest releases → keeps working unchanged once the e2e change lands after the CMS release

### Load
- Recipe API list/detail – images per response: one prefetch for the main picture plus one for the gallery → one batched image and rendition query for all step pictures of the page of recipes; renditions are created once per image and filter, then reused – bound: at most 50 steps × 10 pictures per recipe (migrated recipes over 50 steps excepted until edited), and the existing list size
- Page row and revision size – `preparation` HTML plus gallery rows → steps JSON in the page row and each revision, about the same text plus image ids – bound: the same 50 × 10 cap, except migrated recipes over 50 steps
- Data migration – one pass over every RecipePage and every one of its revisions, parsing HTML once each – bound: runs once; today 43 translations plus their revisions
- Bulk import – per updated recipe, reads its current steps once to carry pictures over – bound: `MAX_RECIPES_PER_UPLOAD` (500) and the 5 MiB upload limit, as today

# Recipe pictures

### Intent
- Editors attach pictures to recipes in the Wagtail admin: one main picture of the finished dish and an ordered gallery (e.g. steps of making the dish), from [recipes-cms issue #52](https://github.com/globz-eu/recipes-cms/issues/52)
- Readers of recipes-frontend see the main picture as a thumbnail while browsing the recipe list, large on the recipe page, and the gallery below the preparation
- Inline step pictures are a follow-up: [recipes-cms issue #59](https://github.com/globz-eu/recipes-cms/issues/59)

### Done when
- Editor opens a recipe in the Wagtail admin → can choose an optional main picture and add, reorder and remove gallery pictures, each with an optional caption
- Recipe with a main picture → `/api/recipes/` (with and without `?locale=`) and `/api/recipes/<id>/` return it as a thumbnail URL, a large URL and its alt text
- Recipe with gallery pictures → the API returns them in editor order, each with a large URL, alt text and caption
- Recipe without pictures → the API returns `null` for the main picture and an empty gallery
- The image URLs point at resized renditions, never at the original upload, and load through the authenticated `/media/` path
- Recipe list in the frontend → each recipe with a main picture shows its thumbnail; recipes without one show no broken image
- Recipe page in the frontend → main picture at the top, gallery pictures with their captions after the preparation; no gallery section when the gallery is empty
- Every `<img>` has the image's alt text (Wagtail image title unless a better field exists)
- Wagtail "Translate" on a recipe → the new translation starts with the same main picture and gallery, which editors can then change per language

### Failed when
- Signed-out user or user without a mapped role requests a picture URL → gets the image (must stay 401/403 as today)
- Re-importing a recipe through `import_recipes` or the bulk upload API → its main picture or gallery is removed or changed
- Deleting an image in the Wagtail image library → recipe pages or the API break (expected instead: the main picture becomes empty and the gallery entry disappears)
- An image whose original file is missing or unreadable in S3 → the recipe list or detail API fails (expected instead: that picture is left out)
- The recipe list API runs one or more extra queries per recipe for its pictures
- Existing recipes without pictures look different or broken in the frontend
- Bulk upload payloads that worked before are rejected

### Limits
- Each translation has its own main picture and gallery (Wagtail default); no syncing across languages
- Bulk import stays text-only: no picture fields in the JSON payload or `import_recipes`
- No inline step pictures in the preparation text (follow-up [recipes-cms issue #59](https://github.com/globz-eu/recipes-cms/issues/59))
- Pictures stay as private as the recipes: no change to `image_auth.serve_media`, its permission or the nginx `/media/` proxy
- No change to recipes-infrastructure; storage stays the existing Garage S3 bucket
- Existing API fields keep their names and shapes; only new fields are added
- Follow the rules in recipes-cms `.claude/rules/` and recipes-frontend `.claude/rules/`; `uv run invoke lint` and the frontend lint/type check must pass

### Touches
- [recipes-cms: src/recipes/models.py](../../src/recipes/models.py) – `RecipePage` gets an optional main image field and an orderable gallery child model (image + caption); admin panels for both
- [recipes-cms: src/recipes/migrations/](../../src/recipes/migrations/) – new migration for the fields and gallery model
- [recipes-cms: src/recipes/serializers.py](../../src/recipes/serializers.py) – `RecipeSerializer` adds the main picture (thumbnail URL, large URL, alt) and gallery (large URL, alt, caption)
- [recipes-cms: src/recipes/picture_serializers.py](../../src/recipes/picture_serializers.py) – new: rendition specs and the picture serializers (keeps `serializers.py` under 200 lines)
- [recipes-cms: src/recipes/views.py](../../src/recipes/views.py) – `RecipeViewSet` queryset prefetches images, gallery and renditions
- [recipes-cms: src/recipe_cms/settings/base.py](../../src/recipe_cms/settings/base.py) – enables `wagtail.contrib.simple_translation` for the admin Translate action (decided during planning)
- [recipes-cms: src/home/migrations/0006_grant_submit_translation.py](../../src/home/migrations/0006_grant_submit_translation.py) – new: grants `submit_translation` to Editors and Moderators
- [recipes-cms: README.md](../../README.md) – document the new API fields if the API is documented there
- [recipes-frontend: src/api/recipes.ts](https://github.com/globz-eu/recipes-frontend/blob/main/src/api/recipes.ts) – `Recipe` type gets the picture fields
- [recipes-frontend: src/components/RecipeList.tsx](https://github.com/globz-eu/recipes-frontend/blob/main/src/components/RecipeList.tsx) – thumbnail per recipe
- [recipes-frontend: src/components/RecipeDetail.tsx](https://github.com/globz-eu/recipes-frontend/blob/main/src/components/RecipeDetail.tsx) – main picture and gallery section
- [recipes-frontend: src/App.css](https://github.com/globz-eu/recipes-frontend/blob/main/src/App.css) – thumbnail, main picture and gallery styles
- [recipes-frontend: src/components/RecipeGallery.tsx](https://github.com/globz-eu/recipes-frontend/blob/main/src/components/RecipeGallery.tsx) – new: gallery section
- [recipes-frontend: tests/e2e/fixtures.ts](https://github.com/globz-eu/recipes-frontend/blob/main/tests/e2e/fixtures.ts) – recipe fixtures get the new fields

### Affects
- [recipes-cms: src/recipes/importer.py](../../src/recipes/importer.py) – sets text fields and replaces `ingredients` on existing pages → keeps working unchanged (must leave pictures alone)
- [recipes-cms: src/recipes/management/commands/import_recipes.py](../../src/recipes/management/commands/import_recipes.py) – uses the importer → keeps working unchanged
- [recipes-cms: src/image_auth/views.py](../../src/image_auth/views.py) – serves renditions and originals that exist in the DB to editors → keeps working unchanged
- [recipes-cms: src/home/tests/test_migrations.py](../../src/home/tests/test_migrations.py), [test_dutch_migration.py](../../src/home/tests/test_dutch_migration.py) – build `RecipePage`s in migration tests → keeps working unchanged (new fields optional)
- [recipes-frontend: src/components/RecipeMeta.tsx](https://github.com/globz-eu/recipes-frontend/blob/main/src/components/RecipeMeta.tsx) – reads time and people fields of `Recipe` → keeps working unchanged
- [recipes-frontend: vite.config.ts](https://github.com/globz-eu/recipes-frontend/blob/main/vite.config.ts) – already proxies `/media` in dev → keeps working unchanged
- [recipes-infrastructure: dev/config/nginx/nginx.conf.template](https://github.com/globz-eu/recipes-infrastructure/blob/main/dev/config/nginx/nginx.conf.template) – proxies `/media/` to `serve_media` → keeps working unchanged
- [recipes-infrastructure: src/app/productionEnv.ts](https://github.com/globz-eu/recipes-infrastructure/blob/main/src/app/productionEnv.ts) – sets `S3_CUSTOM_DOMAIN` to `<appHost>/media`, so rendition URLs go through the authenticated view → keeps working unchanged
- [recipes-infrastructure: tests/e2e/reader-recipe.spec.ts](https://github.com/globz-eu/recipes-infrastructure/blob/main/tests/e2e/reader-recipe.spec.ts) – reads a recipe page end to end → keeps working unchanged (recipes without pictures)

### Load
- Recipe list API queries – today constant (pages + ingredients) → plus images, gallery and renditions per request – prefetching keeps it a constant number of queries, independent of recipe count
- Rendition generation – first request for a new image or size downloads the original from S3 and resizes it (CPU, memory per image) → later requests read the stored rendition – Wagtail stores each rendition once; two fixed sizes per image
- API response size – grows by a few URLs and strings per picture – bounded by the editor-chosen gallery size; no image bytes in the API
- Frontend page load – recipe list loads one thumbnail per recipe with a main picture; recipe page loads the main picture and gallery – thumbnails are small renditions; images use `loading="lazy"`
- S3 storage – grows with uploaded images and their renditions – bounded by what editors upload; Wagtail's upload size limit applies

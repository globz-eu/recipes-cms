# Recipe pictures – implementation plan

Spec: [recipe-pictures.spec.md](recipe-pictures.spec.md) (source of truth).

## Context and goal

- Ticket: [recipes-cms issue #52](https://github.com/globz-eu/recipes-cms/issues/52) "Add Pictures of Recipes".
- One optional main picture per recipe: list thumbnail, plus a large picture at the top of the recipe page.
- An ordered gallery (image + optional caption), shown after the preparation.
- Each translation has its own pictures; bulk import stays text-only.
- User decision: enable `wagtail.contrib.simple_translation`, so editors get the admin "Translate" action.
- Inline step pictures are out of scope: [recipes-cms issue #59](https://github.com/globz-eu/recipes-cms/issues/59).
- Two repos, one branch and PR each: recipes-cms first, then recipes-frontend.

## API contract (both repos)

- `RecipeSerializer` adds two fields; all existing fields stay unchanged.
- `main_picture`: `{"thumbnail_url": str, "large_url": str, "alt": str}` or `null`.
- `gallery`: `[{"large_url": str, "alt": str, "caption": str}]`, in editor order, `[]` when empty.
- `caption` is `""` when not set (like `unit`).
- `alt` is `image.default_alt_text` (Wagtail: `description`, else `title`).
- Same shape in `/api/recipes/`, `/api/recipes/?locale=<code>` and `/api/recipes/<id>/`.
- Thumbnail filter spec: `THUMBNAIL_FILTER_SPEC = "fill-240x180"` (120×90 CSS px at 2x).
- Large filter spec: `LARGE_FILTER_SPEC = "max-1440x1440"` (720 px content width at 2x).
- URLs are `rendition.url`, used by the frontend as-is (not passed through `apiUrl`).
- recipes-frontend treats a missing `main_picture` or `gallery` key like `null` / `[]` (older recipes-cms).

## Wagtail facts checked (Wagtail 8.1, django-storages 1.14.6)

- `copy_for_translation` → `page.copy()` → `_copy` (`wagtail/models/copying.py:96`): copies the FK and all `ParentalKey` children.
- Images are not `TranslatableMixin`, so the copy points at the same `Image` rows.
- simple_translation's `SubmitPageTranslationView` runs `CopyPageForTranslationAction`, so the same copy applies.
- The translated page is created as a draft (`keep_live=False`).
- The view needs `simple_translation.submit_translation` and `can_edit` on the source page.
- It skips page permission checks on the target tree.
- `simple_translation/migrations/0001_initial` creates the `SimpleTranslation` dummy table and the permission.
- The permission row only appears at `post_migrate`; no group gets it by default (superusers pass `has_perm`).
- Its `register_permissions` hook lists it in the admin group editor.
- No `WAGTAILSIMPLETRANSLATION_SYNC_PAGE_TREE` needed: the default `False` creates no aliases.
- S3: `S3Boto3Storage.url` with `AWS_S3_CUSTOM_DOMAIN` gives `<S3_URL_PROTOCOL>//<S3_CUSTOM_DOMAIN>/images/<name>.<spec>.<ext>`.
- That is `https://<appHost>/media/images/...` in production, and `http://localhost:8080/media/images/...` in the dev stack.
- Tests: `InMemoryStorage` with empty `MEDIA_URL` gives `/images/<name>.<spec>.<ext>`.
- So tests assert against `image.get_rendition(spec).url` and the `images/` key, not a hard-coded host.
- `Image.objects.prefetch_renditions(*specs)` (`wagtail/images/models.py:81`) fills `prefetched_renditions`; `get_renditions` then skips DB and cache lookups.
- A missing rendition is created on first request (one write per image and spec), then found in the prefetch.
- Revisions with a deleted gallery image: modelcluster drops the child on `as_object()`; a deleted main image becomes `None`.
- Test images: `wagtail.images.tests.utils.get_test_image_file()` works with `InMemoryStorage`.

## Acceptance criteria

recipes-cms, pictures in the admin and models:

1. Admin edit view of a `RecipePage` shows a main picture chooser and a "Gallery" inline panel.
2. Publishing the admin form with a main picture and two captioned gallery pictures stores them in form order.
3. Re-posting the form with the gallery reordered and one entry deleted stores the new order without it.
4. `copy_for_translation(de)` gives the German page the same main picture, gallery images and captions.
5. Changing the German gallery afterwards leaves the English one unchanged.
6. Deleting the main image: the page loads, the API returns `main_picture: null`.
7. Deleting a gallery image: its entry disappears, the others keep order, the API returns 200.
8. Publishing an older revision that references a deleted gallery image succeeds and skips that entry.
9. `import_recipes` (service), the `import_recipes` command and `POST /api/recipes/bulk-upload/` keep main picture and gallery of an updated page.

recipes-cms, Translate action:

10. An Editors user sees a "Translate" button on an English recipe's edit page.
11. A Moderators user sees the same button.
12. POST to `simple_translation:submit_page_translation` with `locales=[de]` as an Editors user creates a German draft.
13. That draft has the same `translation_key`, main picture, gallery images and captions as the source.
14. A user without the permission (no mapped group, not superuser) is refused by that view: Wagtail redirects to the admin dashboard with an error (403 only for XHR), and no translation is created.
15. After `migrate`, the Editors and Moderators groups hold `simple_translation.submit_translation`.
16. The data migration reverses cleanly (permission removed from both groups).

recipes-cms, API:

17. Grouped list, `?locale=en` list and detail return `main_picture` with `thumbnail_url`, `large_url`, `alt`.
18. `gallery` lists `large_url`, `alt`, `caption` in `sort_order`.
19. Recipe without pictures: `main_picture` is `null`, `gallery` is `[]`.
20. URLs equal `image.get_rendition(<spec>).url`, their keys start with `images/`, and none contains `original_images/`.
21. After an API call, each image has renditions only for the two pinned specs.
22. `/media/<rendition key from the API>` stays 403 for anonymous users and users without a mapped role.
23. `alt` is the image description when set, else its title.
24. The grouped and `?locale=` list APIs run the same number of queries for 1 and for 3 recipes with pictures (renditions warmed).
25. Existing tests pass unchanged: `test_bulk_upload.py`, `test_views_and_models.py`, `image_auth`, `home` migration tests.
26. `uv run invoke lint` and `uv run invoke test` pass.

recipes-frontend:

27. List: a recipe with `main_picture` shows `<img>` with `thumbnail_url`, its `alt` and `loading="lazy"`.
28. List: a recipe without `main_picture` renders no `<img>`.
29. Detail: the main picture (`large_url`, `alt`, lazy) shows directly below the `<h2>` title.
30. Detail: a "Gallery" section after the preparation shows one `<figure>` per picture, in API order, with lazy images.
31. Detail: a `<figcaption>` appears only for non-empty captions.
32. Detail: no "Gallery" heading when `gallery` is empty; no main `<img>` when `main_picture` is `null`.
33. Every `<img>` has the API's `alt`.
34. A recipe without the `main_picture` and `gallery` keys (older recipes-cms) renders the list and detail without errors, images or gallery.
35. Existing unit tests, `browse.spec.ts` and `locale.spec.ts` pass unchanged (gallery uses figures, not list items).
36. `RecipeMeta` and `vite.config.ts` are unchanged and their tests still pass.
37. e2e: the Pancakes thumbnail, main picture and gallery images load (`naturalWidth > 0`) through a mocked `/media/` route.
38. `npm run lint`, `npm run build`, `npm test`, `npm run test:e2e` pass.

Unchanged parts:

39. No diff in `image_auth/views.py`, `importer.py`, `import_recipes.py` or the bulk-upload input serializers.
40. No diff in recipes-infrastructure; its `reader-recipe.spec.ts` keeps passing on the next staging run.
41. No change to `WAGTAILIMAGES_MAX_UPLOAD_SIZE` or other upload limits.

## Design – recipes-cms

- `src/recipes/models.py`: `RecipePage.main_picture = ForeignKey("wagtailimages.Image", null=True, blank=True, on_delete=SET_NULL, related_name="+")`.
- New `RecipeGalleryPicture(Orderable)`: `page = ParentalKey(RecipePage, CASCADE, related_name="gallery")`.
- Its fields: `image = ForeignKey("wagtailimages.Image", CASCADE, related_name="+")`, `caption = CharField(max_length=255, blank=True)`.
- `panels = [FieldPanel("image"), FieldPanel("caption")]`.
- `content_panels`: `FieldPanel("main_picture")` after the title.
- Append `InlinePanel("gallery", label="Gallery")` after `FieldPanel("preparation")`.
- `api_fields` stays unchanged (no Wagtail API v2 installed).
- Model names match the API names (`main_picture`, `gallery`), so serializers need no `source`.
- New migration `src/recipes/migrations/0003_recipe_pictures.py` via `makemigrations recipes --name recipe_pictures`.
- `src/recipe_cms/settings/base.py`: add `"wagtail.contrib.simple_translation"` to `INSTALLED_APPS` next to `wagtail.locales`.
- New data migration `src/home/migrations/0006_grant_submit_translation.py`; `home` already owns the locale and homepage seeds.
- It depends on `("home", "0005_…")`, `("simple_translation", "0001_initial")`, `("wagtailcore", "0002_initial_data")` and `("auth", …)`.
- Forwards: `get_or_create` the `simple_translation.simpletranslation` ContentType and the `submit_translation` Permission (both missing before `post_migrate`).
- Then add the permission to `Group`s named `Editors` and `Moderators` (hard-coded, as migrations are frozen).
- Groups that are missing are skipped.
- Backwards: remove the permission from both groups.
- Target trees need no extra grant: Wagtail's initial data gives Editors and Moderators page permissions on the root, which covers every locale tree.
- New `src/recipes/picture_serializers.py`: `THUMBNAIL_FILTER_SPEC`, `LARGE_FILTER_SPEC`.
- In the same module, `MainPictureField(serializers.Field)`: `to_representation(image)` calls `image.get_renditions(THUMBNAIL…, LARGE…)`.
- DRF already turns a `None` FK into `null` before calling the field.
- `GalleryPictureSerializer(ModelSerializer)` on `RecipeGalleryPicture`: `large_url` (method field), `alt` (`source="image.default_alt_text"`), `caption`.
- `src/recipes/serializers.py`: `RecipeSerializer` adds `main_picture = MainPictureField(read_only=True)`.
- It also adds `gallery = GalleryPictureSerializer(many=True, read_only=True)`, and both names to `Meta.fields`.
- `src/recipes/views.py`: `RecipeViewSet.queryset` adds two `Prefetch`es.
- `Prefetch("main_picture", queryset=get_image_model().objects.prefetch_renditions(THUMBNAIL…, LARGE…))`.
- `Prefetch("gallery", queryset=RecipeGalleryPicture.objects.prefetch_related(Prefetch("image", queryset=…prefetch_renditions(LARGE…))))`.
- Expected: 7 queries for the pages, independent of recipe count; the grouped list adds 1 for `Locale`.
- `README.md:51`: Editors and Moderators can translate a page with the admin "Translate" action (a draft copy, pictures included).
- `README.md:102`: document `main_picture` and `gallery`.
- `README.md:143`: updates keep the pictures; the payload has no picture fields.
- Importer: no code change; `save_revision` serialises the DB children, so pictures survive.

## Design – recipes-frontend

- `src/api/recipes.ts`: `interface MainPicture { thumbnail_url; large_url; alt }`.
- Also `interface GalleryPicture { large_url; alt; caption }`.
- `Recipe` gets `main_picture?: MainPicture | null` and `gallery?: GalleryPicture[]`.
- The fields are optional because releases of recipes-cms before this change omit them.
- A comment on the two fields says why they are optional.
- `src/components/RecipeList.tsx`: inside the `<a>`, before `<h3>`, `<img className="recipe-thumbnail" … loading="lazy">` when `recipe.main_picture` is set (covers `null` and missing).
- New `src/components/RecipeGallery.tsx` (`{ pictures: GalleryPicture[] }`): returns `null` for an empty list.
- Otherwise it renders `<section className="recipe-gallery"><h3>Gallery</h3>` and `<figure>`s (index keys, as ingredients).
- `src/components/RecipeDetail.tsx`: `<img className="recipe-main-picture">` after `<h2>` when `main_picture` is set.
- `<RecipeGallery pictures={recipe.gallery ?? []} />` goes after the preparation section.
- `src/App.css`: `.recipe-list a:has(.recipe-thumbnail)` becomes flex, so rows without pictures keep today's layout.
- Also `.recipe-thumbnail` (120×90, `object-fit: cover`), `.recipe-main-picture` and `.recipe-gallery` (`max-width: 100%`).
- `makeRecipe` (`tests/unit/support/fixtures.ts`) and `recipeDefaults` (`tests/e2e/fixtures.ts`) stay without the new keys.
- So every existing test also covers the older-backend shape (AC 34); picture tests pass the fields as overrides.
- e2e `pancakes` gets a main picture and two gallery pictures (one without caption), with relative `/media/images/…png` URLs.
- e2e `pfannkuchen` gets explicit `main_picture: null, gallery: []` (current-backend empty shape); `ratatouille` stays without the keys.
- `tests/e2e/mock-cms.ts`: route `url.pathname.startsWith("/media/")` to a 1×1 PNG; otherwise the unmocked-request guard fails.

## Trade-offs

- A separate `picture_serializers.py` keeps `serializers.py` (181 lines) under 200; views import its specs (views → serializers).
- Prefetching in the queryset, not a custom manager: one place, same as `ingredients`.
- `SET_NULL` / `CASCADE` (Wagtail's default pattern) over `PROTECT`: deleting images stays possible, the API never sees dangling rows.
- All images use `loading="lazy"` as the spec's Load section asks, including the main picture.
- No width/height in the API: the spec pins the fields; CSS fixes the thumbnail box.
- Gallery without `id`s: the frontend uses index keys; the same image may appear twice.
- Optional frontend fields bend "mirror the API shape" slightly, to keep the frontend working with an older recipes-cms.
- The permission is granted by migration, not by `ensure_users`: existing groups and SSO-mapped users get it too.

## Implementation steps

recipes-cms (one branch and PR, refs [recipes-cms issue #52](https://github.com/globz-eu/recipes-cms/issues/52)):

1. Models, tests first: `src/recipes/tests/test_picture_models.py` (AC 1–8) and `test_picture_import.py` (AC 9); both fail first.
2. Models: add `main_picture`, `RecipeGalleryPicture` and panels in `models.py`, then generate `0003_recipe_pictures.py`.
3. Translate action, tests first: `src/recipes/tests/test_translate_action.py` (AC 10–14) and `src/home/tests/test_submit_translation_migration.py` (AC 15–16); both fail first.
4. Translate action: enable the app in `settings/base.py` and add `home/migrations/0006_grant_submit_translation.py`.
5. API, tests first: `src/recipes/tests/test_picture_api.py` (AC 17–24); it fails first.
6. API: add `picture_serializers.py`, extend `RecipeSerializer` (`serializers.py`) and prefetch in `views.py`.
7. Docs: update `README.md:51`, `README.md:102` and `README.md:143`.
8. Run `uv run invoke format`, `lint`, `test`; confirm AC 25–26 and 39.

recipes-frontend (one branch and PR, after the recipes-cms PR):

9. Types: add the optional fields and interfaces in `src/api/recipes.ts` (`npm run build` checks them).
10. List: add tests to `tests/unit/components/RecipeList.test.tsx` (AC 27–28, 34), then the thumbnail and its CSS.
11. Detail: add tests to `RecipeDetail.test.tsx` (AC 29, 32–34) and `tests/unit/components/RecipeGallery.test.tsx` (AC 30–32).
12. Then add `RecipeGallery.tsx`, wire it and the main picture into `RecipeDetail.tsx`, and add CSS.
13. e2e: picture fixtures, the `/media/` mock and `tests/e2e/pictures.spec.ts` (AC 37).
14. The e2e spec also opens `ratatouille` (no keys) and `pfannkuchen` (empty shape): neither shows an image or gallery.
15. Run `npm run format`, `lint`, `build`, `test`, `test:e2e`; confirm AC 35–36.

## Risks

- First list request after uploads creates all missing renditions synchronously (S3 download and resize per image).
- An original missing in S3 raises `SourceImageIOError` and fails the whole list with 500; not handled here.
- Images need the session cookie; this works because frontend and CMS share a site (same constraint as CSRF in recipes-frontend CLAUDE.md).
- Without `S3_CUSTOM_DOMAIN` the URLs point at the private bucket; dev compose and `productionEnv.ts` set it.
- Release order: recipes-frontend now tolerates an older recipes-cms; releasing recipes-cms first still shows pictures sooner.
- The importer overwrites drafts from the live page (existing behaviour), including picture changes only in a draft.
- Translate also copies to locales whose homepage is missing? No: `CopyPageForTranslationAction` raises without a translated parent; all four locales have one (`home/migrations/0004`, `0005`).
- `submit_translation` also covers translatable snippets; none exist today.

## Open questions

- New files not named under Touches: `src/recipes/picture_serializers.py` and recipes-frontend `src/components/RecipeGallery.tsx`.
- Also not named: recipes-frontend `tests/e2e/mock-cms.ts`, `tests/e2e/pictures.spec.ts`, `tests/unit/components/RecipeGallery.test.tsx`.
- Also not named (user decision): `settings/base.py`, `home/migrations/0006_grant_submit_translation.py` and its tests.

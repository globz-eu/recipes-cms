# Plan: tests for one homepage per locale

## Context and goal
- Spec: `docs/plans/unique-homepage-per-locale-tests.spec.md`; recipes-cms GitHub issue #12.
- Pin that no path creates a second `HomePage` per locale; the importer relies on it.
- Tests only; no production, migration or settings changes.
- Guard under test: `HomePage.clean()` (`src/home/models.py:23`), run by `Page.save()` via full_clean.

## Acceptance criteria
- 1. `create_alias` of a homepage at the root (`skip_permission_checks=True`, no user) raises `ValidationError`.
- 2. `copy_for_translation(locale, copy_parents=True)` of a RecipePage into a locale with a differently keyed homepage raises `ValidationError`.
- 3. `homepage.copy(to=root)` raises `ValidationError`.
- 4. After 1-3, each locale still has exactly one `HomePage`.
- 5. `settings.WAGTAIL_CONTENT_LANGUAGES` codes equal `{en, de, fr, nl}`.
- 6. Fresh DB: each of `en`, `de`, `fr`, `nl` has exactly one `HomePage`.
- 7. Each new test fails when its guard is removed (mutation check); no existing test is edited.
- 8. `uv run invoke lint` and `uv run invoke test` pass; only `src/home/tests/test_views_and_models.py` changes.

## Design
- Add tests to `HomePagePerLocaleTests` (`src/home/tests/test_views_and_models.py:198`); Django runner, no pytest.
- Add a helper `assert_one_homepage_per_locale` inside the class, next to its users (`.claude/rules/code-quality.md`).
- Helper compares `HomePage.objects.values_list("locale__language_code")` counts with the four codes.
- Tests: `test_alias_of_homepage_at_root_is_invalid`, `test_copy_of_homepage_to_root_is_invalid`.
- Tests: `test_translating_recipe_with_another_homepage_is_invalid`, `test_content_languages_are_the_four_with_homepages`, `test_each_locale_has_exactly_one_homepage`.
- Translation test setup: delete the nl homepage, add a new nl `HomePage` (new `translation_key`), create an en RecipePage via `homepage.add_child`, then call `copy_for_translation(nl, copy_parents=True)`.
- Wrap each raise in `assertRaises`, then assert the helper (tests run in a TestCase transaction).
- Trade-off: one helper over repeating the count assertion; no new module (the spec fixes the class).

## Implementation steps
- 1. Start in the workflow's worktree on its feature branch; do not create a branch.
- 2. Add the helper and the fresh-database test (criterion 6); commit.
- 3. Add the alias and copy tests (criteria 1, 3, 4); commit.
- 4. Add the translation test with its setup (criteria 2, 4); commit.
- 5. Add the content-languages test (criterion 5); commit.
- 6. Run `uv run invoke format`, then `uv run invoke lint | cat` and `uv run invoke test | cat`.

## Verification (mutation check)
- Temporarily make `HomePage.clean()` skip the duplicate check (e.g. `if False and ...`); run the home tests.
- Expect the alias, copy and translation tests to fail; revert with `git checkout src/home/models.py`.
- Temporarily remove one code from `LANGUAGES` in `settings/base.py`; expect the languages test to fail; revert.
- Temporarily make `create_dutch_homepage` in `src/home/migrations/0005_dutch_locale_and_homepage.py` return early; expect the fresh-database test to fail; revert.
- Confirm `git status` shows only the test file changed.

## Risks and open questions
- `create_alias` with a user fails earlier with `CreatePageAliasPermissionError`; use `skip_permission_checks=True`.
- Translation setup depends on Wagtail 8.1 internals; adjust if `copy_for_translation` raises another error type.
- Open questions: none.

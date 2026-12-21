# Tests for one homepage per locale

### Intent
- Pin down with tests that no path creates a second HomePage in a locale, so the importer's one-homepage-per-locale assumption stays guarded
- Close recipes-cms issue #12 as verified; no production code changes

### Done when
- Creating an alias of a homepage at the root (`create_alias`, permission checks skipped) → `ValidationError`, still one homepage per locale
- Translating a recipe with `copy_for_translation(copy_parents=True)` into a locale whose homepage has another `translation_key` → `ValidationError`, still one homepage per locale
- Copying a homepage in code (`copy`, which skips permission checks) to the root → `ValidationError`, still one homepage per locale
- Configured content languages → exactly `en`, `de`, `fr`, `nl`, so the admin can add no locale without a homepage
- Fresh test database → each of `en`, `de`, `fr`, `nl` has exactly one HomePage
- Each new test → fails when `HomePage.clean()`'s duplicate check (or, for the languages test, the configured languages) is temporarily removed

### Failed when
- Any production file changes (models, migrations, settings, importer)
- An existing test is edited, weakened or removed
- A new test passes even with the guard it covers removed
- `uv run invoke lint` or `uv run invoke test` fails

### Limits
- Deleting a homepage stays allowed (a locale may be left with none; the importer then reports it); not guarded, not tested here
- Concurrent creates stay unguarded (no database constraint), as the `HomePage` model comment says
- The new tests cover behaviour that already exists, so they cannot fail first against the current code; the mutation check in "Done when" replaces the fail-first rule
- Tests go into the existing `HomePagePerLocaleTests` in `home/tests/test_views_and_models.py`, following `.claude/rules/`

### Touches
- [recipes-cms: src/home/tests/test_views_and_models.py](../../src/home/tests/test_views_and_models.py) – new tests in `HomePagePerLocaleTests`

### Affects
- none

### Load
- none

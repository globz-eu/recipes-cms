# Plan: redirect the site root to the frontend

## Context and goal
- Spec: `docs/plans/redirect-root-to-frontend.spec.md`; ticket: [recipes-cms issue #62](https://github.com/globz-eu/recipes-cms/issues/62).
- `/` and page URLs serve Wagtail pages with no template, so they answer 500.
- Goal: `/` redirects (302) to `FRONTEND_URL`; page URLs answer 404.
- recipes-cms only; the recipes-infrastructure change is a follow-up issue.

## Acceptance criteria
- 1. `GET /` with `FRONTEND_URL` unset gives 302 to `/frontend/`.
- 2. `GET /` with `FRONTEND_URL=https://static.example.com/frontend/` gives 302 there.
- 3. The redirect is never 301 and never reads `Host` or the query string (`/?next=x` still goes to `FRONTEND_URL`).
- 4. `GET /<recipe-slug>/` and `GET /<homepage-slug>/<recipe-slug>/` give 404.
- 5. Logout with default `LOGOUT_REDIRECT_URL=/` ends on the frontend (302 to `/`, then 302 to `FRONTEND_URL`).
- 6. `/admin/`, `/api/`, `/media/…`, `/documents/…`, `/health`, `/login/…`, `/complete/…` answer as before; existing tests pass unchanged.
- 7. `recipe.url` is not `None` (stays `/<slug>/`), so API rich-text links keep `href` to the page path, never `href="None"`.
- 8. Wagtail admin page edit view still answers 200.
- 9. README "Deployment" table lists `FRONTEND_URL`.
- 10. `uv run invoke format`, `lint`, `test` pass.

## Design
- `settings/base.py`: `FRONTEND_URL = os.getenv("FRONTEND_URL") or "/frontend/"`, next to `LOGOUT_REDIRECT_URL` (`base.py:399`).
- `urls.py`: add `path("", RedirectView.as_view(url=settings.FRONTEND_URL, permanent=False))` before the catch-all.
- RedirectView with a fixed url ignores request data, so criterion 3 holds.
- Replace `include(wagtail_urls)` (`urls.py:6`, `:58`) with one last route named `wagtail_serve`, same pattern as `wagtail/urls.py` serve_pattern, view always raising `Http404`.
- Reason: `Page.get_url_parts` reverses `wagtail_serve`; without it `page.url` is `None` and `PageLinkHandler` (`wagtail/rich_text/pages.py`) renders `href="None"` in API step text, which the spec forbids changing.
- The 404 view is one small function in `home/views.py`; no template is rendered.
- No migration, model, API or admin change.
- Trade-off: `settings.FRONTEND_URL` is read at import in `urls.py`; tests reload `urls` as in `home/tests/test_optional_urls.py`.

## Implementation steps
- 1. Branch `feature/redirect-root-to-frontend` off up-to-date `main`.
- 2. Add `src/home/tests/test_root_redirect.py`: criteria 1-5 (reload `urls` under `override_settings(FRONTEND_URL=...)`); they must fail first.
- 3. Add tests: page URLs give 404 (fails first with 500); `recipe.url` is not `None`; admin page edit view answers 200 as superuser (these last two guard existing behaviour).
- 4. Rely on existing `test_rich_text_links_are_expanded` for the API link; add `assertNotEqual(self.recipe.url, None)` guard only in the new module, not a changed original test.
- 5. Add `FRONTEND_URL` to `settings/base.py`; add a settings test in `home/tests/test_settings_env.py` (unset and blank give default, value wins).
- 6. Edit `urls.py`: add the root redirect, replace the Wagtail include with the 404 `wagtail_serve` catch-all; make steps 2-3 pass.
- 7. Run the SQLite suite; confirm migration, oidc_auth and API tests are unchanged and green.
- 8. README: add a `FRONTEND_URL` row to the Deployment table (where `/` redirects, default `/frontend/`); no production hostnames.
- 9. Run `uv run invoke format` and `lint`; re-read the diff; small commits, imperative messages, no prefix.

## Risks and open questions
- Risk: admin "View live" links lead to 404; accepted by the spec.
- Risk: the catch-all must stay last so it never shadows other routes.
- Risk: until the recipes-infrastructure follow-up sets `FRONTEND_URL`, `/` on the app host redirects to `/frontend/` (404).
- No open questions left from the spec.

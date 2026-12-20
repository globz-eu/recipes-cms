# Redirect the site root to the frontend

### Intent
- Readers and signed-out users who open the CMS root (`/`) land on the frontend of the same environment instead of an HTTP 500 (recipes-cms issue #62)
- The CMS is headless: it stops serving Wagtail pages to the public, so no URL renders a missing template

### Done when
- `GET /` → redirect (302) to `FRONTEND_URL`
- `FRONTEND_URL` unset → `GET /` redirects to `/frontend/` (the dev stack's same-host frontend)
- `FRONTEND_URL=https://static.example.com/frontend/` → `GET /` redirects there
- `GET /<recipe-slug>/` or `GET /<homepage-slug>/<recipe-slug>/` → 404, not 500
- logout with the production default `LOGOUT_REDIRECT_URL=/` → ends on the frontend
- `/admin/`, `/api/`, `/media/…`, `/documents/…`, `/health`, social login URLs (`/login/…`, `/complete/…`) → answer as before
- README "Deployment" table lists `FRONTEND_URL`

### Failed when
- any URL still answers 500 because a page template is missing
- `/` redirects to a URL other than `FRONTEND_URL`, or the redirect is permanent (301) and browsers cache a stale frontend address
- an API, admin, auth or media route changes status or response
- `FRONTEND_URL` is read from the request (`Host`, query string), so a caller can steer the redirect

### Limits
- recipes-cms only; the recipes-infrastructure part (pass `FRONTEND_URL` from `deploymentUrls().frontendUrl` in `src/app/productionEnv.ts`, and check `/` in `tests/integration/app.test.ts`) is a follow-up issue in recipes-infrastructure, since it needs a recipes-cms release with this change pinned first
- no frontend change: it has no per-recipe routes, so page URLs are not mapped to frontend pages
- Wagtail admin, page models, API and data stay unchanged; no migration
- the admin "View live" and page preview links stay broken (they were 500, now 404 for "View live"); preview is out of scope
- setting read in `settings/base.py` (backend rules); no hard-coded environment hosts; public repo: no production hostnames in code, docs or comments

### Touches
- [recipes-cms: src/recipe_cms/urls.py](../../src/recipe_cms/urls.py) – drop the Wagtail page-serving catch-all (`include(wagtail_urls)`), add an exact `/` redirect to `FRONTEND_URL`
- [recipes-cms: src/recipe_cms/settings/base.py](../../src/recipe_cms/settings/base.py) – new `FRONTEND_URL` setting from the environment, default `/frontend/`
- [recipes-cms: README.md](../../README.md) – document `FRONTEND_URL` in the "Deployment" environment table
- [recipes-cms: src/home/tests/](../../src/home/tests/) – tests for the root redirect and the 404 for page URLs

### Affects
- [recipes-cms: src/recipe_cms/settings/base.py `LOGOUT_REDIRECT_URL`](../../src/recipe_cms/settings/base.py) – default `/` sends users to the root → keeps working unchanged (now redirects on to the frontend)
- [recipes-cms: src/home/tests/test_migrations.py, test_dutch_migration.py](../../src/home/tests/) – assert `Page.url_path`, a model field, not a served URL → keep working unchanged
- [recipes-cms: src/oidc_auth/redirects.py](../../src/oidc_auth/redirects.py) – `next` handling for login/logout → keeps working unchanged
- [recipes-infrastructure: tests/integration/app.test.ts](https://github.com/globz-eu/recipes-infrastructure/blob/main/tests/integration/app.test.ts) – "runs with DEBUG disabled" expects 404 on an unknown path → keeps working unchanged
- [recipes-infrastructure: src/app/productionEnv.ts](https://github.com/globz-eu/recipes-infrastructure/blob/main/src/app/productionEnv.ts) – sets the container env; without `FRONTEND_URL`, `/` redirects to `/frontend/` on the app host (404) → must change too, in the follow-up issue
- [recipes-infrastructure: dev/config/nginx/nginx.conf.template](https://github.com/globz-eu/recipes-infrastructure/blob/main/dev/config/nginx/nginx.conf.template) – serves `/frontend/` on the stack host, so the default works locally → keeps working unchanged

### Load
- none

# Recipes CMS

A Django/Wagtail-based content management system for recipes with pluggable authentication (local accounts, Auth0, Zitadel) and REST API support.

## Features

### Authentication (`oidc_auth`)

Sign-in methods are pluggable. `AUTH_PROVIDERS` is a comma-separated subset of `local`
(username/password), `auth0` and `zitadel` (case-insensitive, duplicates dropped, default
`local,auth0`). An empty or unknown entry, or an enabled provider with missing variables,
stops the app at startup with an `ImproperlyConfigured` error naming every missing variable;
disabled providers need none.

- **Providers**: Auth0 and Zitadel via OpenID Connect (social-auth), plus local Django accounts. The Wagtail login page and the DRF login page show a button per enabled provider. `GET /api/auth/providers/` returns the enabled methods (`id`, `label`, `login_url`) so the frontend can render its own buttons; `login_url` is a POST target for the social providers (see "Authentication Flow") and the `/admin/login/` page (GET) for `local`.
- **One email, one provider**: a social login is refused, never merged, when the provider does not report `email_verified: true`, or when the email already belongs to a local user, to a user linked to another provider, or to another user of the same provider (compared case-insensitively). A user who is already logged in cannot link a second provider either. A unique database index on the lower-cased email (blank emails excepted, migration `oidc_auth.0001`) enforces this even for simultaneous first logins; the login that loses the race is refused as `email_in_use`.
- **Role sync**: on every login the user's provider roles are mapped to Wagtail groups (`ROLE_GROUP_MAP`: `editor` → Editors, `moderator` → Moderators); the `admin` role grants superuser and staff. Users without a role have no access. Roles are read from the ID token (falling back to the userinfo response): a list under `AUTH0_ROLES_CLAIM` for Auth0, the keys of the `urn:zitadel:iam:org:project:roles` object for Zitadel, counting only roles granted in the organisation `ZITADEL_ROLE_ORG_ID`.
- **Logout**: the custom logout view logs out of Django and then of the user's own provider (Auth0 `/v2/logout`, Zitadel `/oidc/v1/end_session`); local users get a plain Django logout.
- **Local accounts**: when `local` is disabled, password login is off. Permissions keep working through a permissions-only backend. Local accounts have no 2FA, so disable `local` wherever 2FA is required and let the identity provider enforce it.
- **Emails**: `WAGTAIL_EMAIL_MANAGEMENT_ENABLED = False`, so users cannot change their own email in the Wagtail account page; administrators (or the identity provider) manage emails. The Wagtail user forms and the `ensure_users` / `ensure_admin` commands refuse an email that already belongs to another user (social or local, case-insensitively), and the Wagtail user edit form offers no password fields for a social user.
- **Comprehensive Test Suite**: Organized tests for configuration, pipeline, middleware, forms, views and login pages

#### Configuration

Set `AUTH_PROVIDERS` and the variables of each enabled provider:

```bash
AUTH_PROVIDERS=local,auth0,zitadel

# auth0
SOCIAL_AUTH_AUTH0_OPENIDCONNECT_DOMAIN=your-domain.auth0.com
SOCIAL_AUTH_AUTH0_OPENIDCONNECT_KEY=your-client-id
SOCIAL_AUTH_AUTH0_OPENIDCONNECT_SECRET=your-client-secret
AUTH0_ROLES_CLAIM=https://recipes.example/roles

# zitadel (bare instance host, no scheme)
SOCIAL_AUTH_ZITADEL_DOMAIN=your-instance.zitadel.cloud
SOCIAL_AUTH_ZITADEL_KEY=your-client-id
SOCIAL_AUTH_ZITADEL_SECRET=your-client-secret
ZITADEL_ROLE_ORG_ID=your-org-id
```

Deployments with `zitadel` enabled must set `ZITADEL_ROLE_ORG_ID` before upgrading, or the app refuses to start; recipes-infrastructure already sets it.

### Home (`home`)

- **HomePage Model**: Wagtail page model with title and description fields
- **REST API**: Read-only API endpoint for HomePage content
  - Endpoint: `/api/home/`
  - Serializes title and description fields
- **Translations**: One HomePage per content language (`en`, `de`, `fr`, `nl`), linked by Wagtail's `translation_key`
- **Translate action**: Editors and Moderators can translate a page with the admin "Translate" action; it creates a draft copy in the target language, pictures included (the migration `home/0006` grants `simple_translation.submit_translation` to both groups)

### Recipes (`recipes`)

- **RecipePage Model**: Wagtail page with times, servings, an orderable ingredient list, an optional main picture and ordered preparation steps (max. 50), each with rich text (no image embeds) and an orderable list of pictures (max. 10; image plus optional caption); each translation has its own pictures
- **Multilingual Content**: Wagtail i18n (`WAGTAIL_I18N_ENABLED`) with English (default), German, French and Dutch; each language version lives under its locale's HomePage
- **Bulk Upload**: Create or update recipes and their translations from a JSON file, via the API or the `import_recipes` management command

## Tech Stack

- **Django 6.1**: Web framework
- **Wagtail 8.1**: CMS framework
- **Django REST Framework**: API development
- **Social Auth App Django**: OAuth/OpenID Connect integration
- **django-storages + wagtail-storages**: S3-compatible media storage via Garage
- **Python 3.14+**: Programming language

## Project Structure

```
src/
├── oidc_auth/           # Pluggable authentication app (local, Auth0, Zitadel)
│   ├── tests/          # Organized test suite
│   ├── config.py       # AUTH_PROVIDERS parsing and startup checks
│   ├── backends.py     # Zitadel and permissions-only backends
│   ├── providers.py    # Provider registry: role readers, logout URLs
│   ├── pipeline.py     # Email ownership check and role sync
│   ├── middleware.py   # Turns refused logins into a redirect with a message
│   ├── ownership.py    # Email owner lookup (pipeline, forms, commands)
│   ├── redirects.py    # Safe redirect target validation
│   ├── forms.py        # Email checks for Wagtail user forms
│   └── views.py        # Per-provider logout, /api/auth/providers/
├── home/               # Home page app
│   ├── models.py       # HomePage model
│   ├── views.py        # API viewsets
│   ├── locales.py      # ?locale= query parameter handling
│   └── serializers.py  # REST serializers
├── recipes/            # Recipe pages app
│   ├── models.py       # RecipePage and RecipeIngredient models
│   ├── views.py        # API viewset incl. bulk upload
│   ├── serializers.py  # Read and bulk upload serializers
│   ├── importer.py     # Bulk import service (API + import_recipes command)
│   └── step_import.py  # Merges imported step texts with existing step pictures
└── recipe_cms/         # Project settings
    ├── settings/       # Environment-specific settings
    └── urls.py         # URL configuration

```

## API Endpoints

- `/api/home/` - HomePage content (GET); filter with `?locale=de` (default: `en`)
- `/api/recipes/` - Published recipes (GET); without `?locale=` returns all recipes grouped by locale as `{"locales": {"en": [...], "de": [...]}}`, with `?locale=de` returns a flat list for that locale. Detail (`/api/recipes/<id>/`) works for any locale. Each recipe includes `locale` and `translation_key`, `main_picture` (`{"thumbnail_url", "large_url", "alt"}` or `null`) and `steps` (`[{"text", "pictures": [{"large_url", "alt", "caption"}]}]` in editor order, `[]` when empty; page links in `text` are expanded to URLs, and deleted or unreadable pictures are left out and logged). The URLs are renditions (`fill-240x180` and `max-1440x1440`) served through `/media/`, which needs a session; `alt` is the image description, else its title
- `/api/recipes/bulk-upload/` - Bulk create/update recipes (POST, see below)
- `/api/auth/providers/` - Enabled sign-in methods (GET, no authentication): `{"providers": [{"id", "label", "login_url"}]}`
- `/api/csrf/` - Returns a CSRF token (`{"csrfToken": ...}`) for cross-origin clients; send it back as `X-CSRFToken` on unsafe requests
- `/admin/` - Wagtail admin interface (requires authentication)
- `/admin/logout/` - Custom logout endpoint (also logs out of the user's sign-in provider)

### Bulk recipe upload

`POST /api/recipes/bulk-upload/` accepts either a JSON file in the multipart field `file` or the same JSON as the request body. Both are limited to 5 MiB (5242880 bytes); larger ones get `413` with the message under `file` (multipart) or `body` (JSON body). A body of exactly 5 MiB is accepted. It requires a session of an Editors/Moderators (mapped roles), staff or superuser user and the `X-CSRFToken` header.

```bash
curl -b cookies.txt -H "X-CSRFToken: $TOKEN" -F file=@recipes.json \
  http://localhost:8080/api/recipes/bulk-upload/
```

Each entry groups the language versions of one recipe (max. 500 entries; a top-level list without `recipes` is accepted too):

```json
{
  "recipes": [
    {
      "translations": {
        "en": {
          "title": "Pancakes",
          "slug": "pancakes",
          "steps": [{"text": "<p>Mix the batter.</p>"}, {"text": "<p>Fry.</p>"}],
          "preparation_time": 10,
          "cooking_time": 15,
          "number_of_people": 4,
          "ingredients": [{"quantity": 200, "unit": "g", "name": "Flour"}],
          "live": true
        },
        "de": {"title": "Pfannkuchen", "ingredients": [{"quantity": 200, "unit": "g", "name": "Mehl"}]}
      }
    }
  ]
}
```

- Locale keys must be one of `en`, `de`, `fr`, `nl`. Only `title` is required; `slug` defaults to the slugified title and `live` to `true`.
- Recipes are matched by slug and locale: existing ones are updated (all fields, the ingredient list and the step texts are replaced), new ones are created. Without picture fields, updates keep the main picture, and step N keeps step N's pictures; pictures of dropped steps move to the new last step. An update is rejected when it would remove all steps of a recipe with step pictures (a missing `steps` key counts as `[]`) or leave more than 10 pictures on the last step.
- `steps` takes at most 50 entries; step text is sanitized to the admin's rich text features, so image embeds are stripped. A `preparation` key is rejected with a hint to use `steps`. Translations in one entry share a `translation_key`, so they appear as translations of each other in the Wagtail admin.
- Wagtail page permissions apply: users who may not publish (the default Editors group) get draft revisions for a moderator to publish; `live` in the response shows the result.
- The upload is all-or-nothing: on any error nothing is written and the response is `400` with errors keyed by entry index and locale.
- Size limits by layer: the application enforces 5 MiB (above) and Django's request body limit (`DATA_UPLOAD_MAX_MEMORY_SIZE`) is raised to match; nginx allows 50 MB (`client_max_body_size`), so it never rejects first; gunicorn sets no body limit; Scaleway Serverless Containers document no request body limit ([limitations](https://www.scaleway.com/en/docs/serverless-containers/reference-content/containers-limitations/)).
- The response lists `created` and `updated` pages with `id`, `slug`, `locale`, `translation_key` and `live`.

The same file can be imported from the command line (no permission checks; pages are published as requested; `DEV_STACK` is defined in "Running Management Commands"):

```bash
$DEV_STACK compose exec wagtail python manage.py import_recipes recipes.json
```

Picture fields (`main_picture`, `null` or an object, and per step `pictures`, a list) are accepted only by the command `import_recipes --images`; the API answers `400` naming the field. A picture is `{"file": "<sha1 hex>.<ext>", "title": "...", "alt": "..."}` (`alt` defaults to `""`; step pictures also take `"caption"`, default `""`), where `file` is the name of a member of the zip archive. A translation with any picture field replaces its main picture and all step pictures with the JSON's (a missing `main_picture` means none, a step without `pictures` has none). Images are matched by the sha1 of their content: an existing image with the same hash is reused unchanged, new ones go to the root collection with the title and `alt` as description. The import fails, writing nothing, when the archive cannot be opened, lacks a named file, holds an extra member, a member with a bad name or path, whose content does not match its name, over `WAGTAILIMAGES_MAX_UPLOAD_SIZE` (10 MiB) or that is not a valid image.

```bash
$DEV_STACK compose exec wagtail python manage.py import_recipes recipes.json --images images.zip
```

#### Sample data export

Editors tick "include in sample data" on a recipe (draft or published); the flag is never exported. The command writes every ticked recipe with all its live translations, and the pictures they name, for testing in staging or populating a dev environment (there is no API for it):

```bash
$DEV_STACK compose exec wagtail python manage.py export_recipes recipes.json images.zip
```

Both files are written at the end, so a failure leaves nothing at the given paths; with no ticked recipe that has a live translation the command fails with a message. Exported content is the live version, internal page and document links in step text become their link text, `quantity` is a decimal string, and an image whose original cannot be read is left out with a warning. The pair imports with `import_recipes recipes.json --images images.zip`.

## Development

### Prerequisites

- [Docker](https://docs.docker.com/get-docker/) with Docker Compose
- [uv](https://docs.astral.sh/uv/) (Python 3.14+)
- A clone of [recipes-infrastructure](https://github.com/globz-eu/recipes-infrastructure) next to this repository (siblings under one parent folder). It owns the local dev stack (Postgres, Garage S3, nginx, Wagtail and the recipes-frontend release); this repository only adds a backend override, [compose.dev.yml](compose.dev.yml), that builds this checkout instead of pulling the released image and syncs `src/` into the container. If the clone lives elsewhere, set `RECIPES_INFRA_DIR` to its path. In `.env` it only helps once `.env` exists, so use the shell for the first setup. The `invoke` tasks resolve the clone themselves (sibling of the main worktree, or `RECIPES_INFRA_DIR` from the shell or `.env`); raw `dev-stack.sh` commands below spell out the same rule, because `../recipes-infrastructure` does not resolve from a worktree under `recipes-cms-worktrees/<name>`. This requires recipes-infrastructure PR #22 (adds `scripts/dev-stack.sh` and `dev/compose.yml`), which is still open: until it is merged, `dev-stack.sh` exists only on its branch `feature/dev-environment`, so check that branch out, or `invoke dev`, `down` and `test --postgres` fail. No release tag exists yet; once PR #22 is merged use `main`, and replace it with the tag once one exists.

```
recipes/
├── recipes-infrastructure/   # dev/compose.yml, scripts/dev-stack.sh
├── recipes-cms/              # this repository
└── recipes-frontend/         # only for `npm run dev`
```

Everything about the stack itself (config files, environment variables, versions, ports, nginx) is documented in the recipes-infrastructure README, section "Local dev environment"; it is not repeated here.

### Environment Variables

In the main checkout, create `.env` in the project root from the recipes-infrastructure `dev/.env.example`:

```bash
cp ../recipes-infrastructure/dev/.env.example .env && chmod 600 .env
```

(`dev-stack.sh env` is only for extra worktrees, see "Parallel stacks" below; in the main checkout it refuses without `--source` and rejects port 8080 as the main stack's.) Then fill in the secrets, the Auth0/Zitadel values and the `DJANGO_*` local users; `dev/.env.example` in recipes-infrastructure lists and explains every variable. `FRONTEND_VERSION` stays unset (the newest release is looked up) unless you pin it; `CMS_VERSION` is not looked up by `invoke dev`, which builds wagtail from source. `S3_CUSTOM_DOMAIN` and `WAGTAILADMIN_BASE_URL` are derived from `NGINX_HOST_PORT`; set them only to override. Production-only variables are in "Deployment".

### Starting the Stack

```bash
uv run invoke dev
```

This runs `scripts/dev-stack.sh up --watch --skip-lookup CMS_VERSION -f compose.dev.yml` from this directory (use watch mode: only it syncs `src/` into the container). The services are `nginx` (the only published web port, `NGINX_HOST_PORT`, default 8080), `database` (PostgreSQL, `POSTGRES_HOST_PORT`, default 5432), `wagtail` (internal) and `s3` (Garage, internal). The admin interface is at http://localhost:8080/admin/ (or your `NGINX_HOST_PORT`). Reach the app through nginx.

`up` is strict about versions: if the lookup of the newest `FRONTEND_VERSION` release fails it exits and names the variable to pin. The `wagtail` service in `compose.dev.yml` runs `migrate`, `ensure_users`, `collectstatic` and the development server; changes to `src/` are synced into the container without a restart.

#### Parallel stacks (git worktrees)

A stack is identified by the directory it is started from: its `.env` holds the compose project name, ports and cookie names. In an extra worktree:

```bash
"${RECIPES_INFRA_DIR:-<main checkout>/../recipes-infrastructure}"/scripts/dev-stack.sh env --port 8081   # [--db-port N] [--dev-server-port N] [--name NAME] [--source FILE] [--force]
uv run invoke dev
```

`env` copies the main worktree's `.env` (the default `--source`) and sets a unique project name, ports and cookie names, and the trusted frontend dev server origins (`DEV_FRONTEND_ORIGINS`, paired ports 8081 -> 5174). The port rules, the limits for social login and the frontend dev server (`RECIPES_CMS_PORT=8081 npm run dev` in recipes-frontend) are in the recipes-infrastructure README, "Parallel stacks (git worktrees)".

- Each stack has its own database and its own empty Garage, so uploads and browsing media need the Garage provisioning below.
- **Whoever starts a stack stops it:** see "Stopping the Stack".

### Running Management Commands

Run these through the stack's compose wrapper, from this directory:

```bash
DEV_STACK="${RECIPES_INFRA_DIR:-<main checkout>/../recipes-infrastructure}"/scripts/dev-stack.sh

# Open a shell inside the wagtail container
$DEV_STACK compose exec wagtail /bin/bash

# Or run a command directly
$DEV_STACK compose exec wagtail python manage.py migrate
$DEV_STACK compose exec wagtail python manage.py createsuperuser
$DEV_STACK compose exec wagtail python manage.py collectstatic
```

#### Create or update an admin user

`ensure_admin` creates a superuser, or updates an existing user with that username to be an
active superuser with the given password (and email, if given). It is idempotent, so it can
run on every deploy. It aborts with a `CommandError` if the username belongs to a user who
signs in through a social provider (such a user is never given a password). The password
is read only from `DJANGO_ADMIN_PASSWORD`, so it never shows up in the process list or
shell history:

```bash
$DEV_STACK compose exec -e DJANGO_ADMIN_PASSWORD='…' wagtail \
  python manage.py ensure_admin --username admin --email admin@example.com
```

`--username` and `--email` default to `DJANGO_ADMIN_USERNAME` and `DJANGO_ADMIN_EMAIL`. The
password must pass Django's password validators.

#### Local users and the frontend

The `wagtail` service runs `migrate` and then `ensure_users` on every start. It creates or updates a
superuser, an Editors user and a Moderators user from `DJANGO_{ADMIN,EDITOR,MODERATOR}_{USERNAME,PASSWORD,EMAIL}`
in `.env` (see recipes-infrastructure `dev/.env.example`). A role whose username and password are unset is skipped.

The stack serves the latest [recipes-frontend](https://github.com/globz-eu/recipes-frontend)
release at http://localhost:8080/frontend/; `FRONTEND_VERSION` pins a release (see the recipes-infrastructure README).

To work on the frontend against this backend, run `npm run dev` in `../recipes-frontend`
(http://localhost:5173/frontend/). The dev server proxies to nginx, and its login prompt offers a
username/password form for the users above. That form posts to `/api/dev-login/`, which only exists
when `DEV_PASSWORD_LOGIN` is true (set in `recipe_cms.settings.dev` only; it is off in production)
and is not part of the published frontend build. The dev settings trust the dev server origins in
`DEV_FRONTEND_ORIGINS` (comma-separated, default `http://localhost:5173`) for CSRF and accept them
as `next` targets of login/logout redirects (`ALLOWED_REDIRECT_HOSTS`).

### Running Tests

The default test run needs no Docker: it runs on the host against SQLite.

```bash
uv run invoke test                      # all tests
uv run invoke test --label=oidc_auth    # one app, module or test
uv run invoke test --postgres           # in the dev stack's wagtail container, against Postgres
```

`--postgres` builds the image from this checkout and runs the tests in a one-off `wagtail` container of the dev stack (it needs `.env` and the recipes-infrastructure clone, and uses the stack's database). Use it for changes that depend on Postgres behaviour. Changes touching email uniqueness (the `LOWER(email)` index, `oidc_auth` migration 0001, `enforce_email_ownership`, user forms) or other Postgres-specific behaviour must be verified with `uv run invoke test --postgres`, because CI runs only lint and the SQLite tests (on every push) and the index test is skipped on SQLite.

### Invoke Tasks

Common development tasks are automated with [Invoke](https://www.pyinvoke.org/). Run `uv run invoke -l` to list all available tasks.

| Task | Description |
|------|-------------|
| `invoke dev` | Start the dev stack (recipes-infrastructure base + `compose.dev.yml`) with file watching (`--build` rebuilds the image first) |
| `invoke down` | Stop and remove this directory's stack (`--volumes` also removes volumes) |
| `invoke test` | Run the tests on the host with SQLite (`--label`, `--verbosity`); `--postgres` runs them in the stack's container against Postgres |
| `invoke format` | Format and auto-fix source code using `ruff` |
| `invoke lint` | Check code without changing it: `ruff check`, `ruff format --check` and `mypy` (runs on the host) |
| `invoke bump` | Bump the project version, update the lockfile, and create an annotated git tag (`--part major\|minor\|patch`, default: `patch`) |

`dev`, `down` and `test --postgres` call `scripts/dev-stack.sh` of recipes-infrastructure (found as a sibling, or via `RECIPES_INFRA_DIR`). Any other compose command for the stack goes through `$DEV_STACK compose -f compose.dev.yml ARGS` (`DEV_STACK` as in "Running Management Commands").

```bash
# Start dev server (rebuild images first)
uv run invoke dev --build

# Format code
uv run invoke format

# Bump the minor version
uv run invoke bump --part minor
```

### Stopping the Stack

Stop the `invoke dev` (watch) process first, then:

```bash
# Stop containers
uv run invoke down            # dev-stack.sh down

# Stop and remove volumes (resets database and static files)
uv run invoke down --volumes  # dev-stack.sh down -v
```

Run `uv run invoke down --volumes` before deleting a throwaway worktree, or its volumes stay behind. `uv run invoke test --postgres` leaves the stack's database container running, so run `uv run invoke down` afterwards.

### Object Storage (Garage)

Media files (images, documents) are stored in [Garage](https://garagehq.deuxfleurs.fr/), a self-hosted S3-compatible object store.

#### How it works

- The `wagtail` container uploads files directly to Garage on port 3900 (S3 API) using `django-storages` with the `S3Boto3Storage` backend.
- Browsers fetch media via nginx at `/media/`, which proxies to Django's `serve_media` view (`image_auth`). It checks that the user is authenticated and allowed (a mapped group such as Editors or Moderators, staff or superuser) before streaming the object from S3.
- `wagtail-storages` manages per-object ACLs so documents in private Wagtail collections are not publicly accessible.

#### S3_CUSTOM_DOMAIN

`S3_CUSTOM_DOMAIN` controls the base URL that Django generates for uploaded files. Set it to the public hostname and path prefix that nginx uses to serve media:

```bash
# Local dev: derived from NGINX_HOST_PORT (nginx on :8080, proxying /media/ to Django);
# set only to override
S3_CUSTOM_DOMAIN=localhost:8080/media
S3_URL_PROTOCOL=http:

# Production
S3_CUSTOM_DOMAIN=your-domain.com/media
S3_URL_PROTOCOL=https:
```

#### Provisioning Garage for a new environment

Each stack starts with an empty Garage. Start the stack (`uv run invoke dev`, in another terminal), then provision it through `dev-stack.sh compose` (`DEV_STACK` as in "Running Management Commands"). The recipes-infrastructure README, "Local dev environment", has the same steps. Import the `S3_ACCESS_KEY` / `S3_SECRET_KEY` values from `.env` (the access key must be a Garage key id, i.e. start with `GK`), so `.env` stays valid; there is nothing to copy back:

```bash
$DEV_STACK compose exec -T s3 /garage layout assign -z dc1 -c 1G "$($DEV_STACK compose exec -T s3 /garage node id -q | head -c 16)"
$DEV_STACK compose exec -T s3 /garage layout apply --version 1
$DEV_STACK compose exec -T s3 /garage bucket create recipes-cms
$DEV_STACK compose exec -T s3 /garage key import --yes -n recipes-cms-key <S3_ACCESS_KEY> <S3_SECRET_KEY>
$DEV_STACK compose exec -T s3 /garage bucket allow --read --write --owner recipes-cms --key recipes-cms-key
```

If a key made with `key create` is in the way (its ID differs from `S3_ACCESS_KEY`), delete it first; this also drops its bucket grant. Restart `uv run invoke dev` afterwards if `.env` changed while the stack was running, so wagtail picks up the new keys.

```bash
$DEV_STACK compose exec -T s3 /garage key list
$DEV_STACK compose exec -T s3 /garage key delete --yes <old key id>
```

#### Fix document ACLs

If documents were uploaded before `wagtail-storages` was active, run:

```bash
$DEV_STACK compose exec wagtail python manage.py fix_document_acls
```

## Deployment

Staging runs on Scaleway and is managed by the Pulumi project in
[recipes-infrastructure](../recipes-infrastructure) (stack `staging`). The compose services map to:

| compose    | Scaleway                                                                |
|------------|-------------------------------------------------------------------------|
| `wagtail`  | Serverless Container (`staging.<domain>`) + Serverless Jobs for `migrate`, `collectstatic` and `ensure_admin` |
| `database` | Serverless SQL Database                                                 |
| `s3`       | Object Storage: private media bucket + public static bucket             |
| `nginx`    | Edge Services CDN (`static.staging.<domain>`) serving `/static/` and `/frontend/` |

Because Edge Services can't use a container as origin, the frontend is served from the static
host and calls the API cross-origin with credentials. The production settings read these
extra variables:

| Variable | Purpose |
|----------|---------|
| `ALLOWED_HOSTS` | Comma-separated hosts, e.g. `staging.example.com` |
| `CSRF_TRUSTED_ORIGINS` | Origins allowed to POST, e.g. `https://staging.example.com,https://static.staging.example.com` |
| `CORS_ALLOWED_ORIGINS` | Origins allowed to call the API with credentials (the frontend origin) |
| `ALLOWED_REDIRECT_HOSTS` | Comma-separated extra hosts local/social login and logout may redirect back to via `next` (the frontend host) |
| `STATIC_BUCKET_NAME`, `STATIC_CUSTOM_DOMAIN` | Collect static files to S3 and serve them from the CDN domain |
| `SECRET_KEY_FALLBACKS` | Comma-separated previous `SECRET_KEY` values, so sessions and signed values survive a key rotation (optional) |
| `S3_REGION_NAME` | Object storage region (`fr-par` on Scaleway, `garage` locally) |
| `POSTGRES_SSLMODE` | libpq `sslmode` (`require` for Serverless SQL) |
| `WAGTAILADMIN_BASE_URL` | Public base URL of the admin |
| `FRONTEND_URL` | Where `/` redirects (302), e.g. the CDN `/frontend/` URL (default `/frontend/`); page URLs answer 404 |
| `AUTH_PROVIDERS` | Enabled sign-in methods, subset of `local`, `auth0`, `zitadel` (default `local,auth0`) |
| `SOCIAL_AUTH_AUTH0_OPENIDCONNECT_DOMAIN`, `_KEY`, `_SECRET` | Auth0 application; required when `auth0` is enabled |
| `AUTH0_ROLES_CLAIM` | Namespaced ID-token claim holding the user's Auth0 roles; required when `auth0` is enabled |
| `SOCIAL_AUTH_ZITADEL_DOMAIN`, `SOCIAL_AUTH_ZITADEL_KEY`, `SOCIAL_AUTH_ZITADEL_SECRET` | Zitadel instance host (no scheme), client ID and secret; required when `zitadel` is enabled |
| `ZITADEL_ROLE_ORG_ID` | Id of the Zitadel organisation that owns the project; required when `zitadel` is enabled, and only roles granted in that organisation are trusted (see Zitadel setup) |
| `ENABLE_BROWSABLE_API` | `true`/`false`, any case (default `true`). `false` serves JSON only, drops the `/api-auth/` URLs and sends login to `/admin/login/` |
| `ENABLE_DJANGO_ADMIN` | `true`/`false`, any case (default `true`). `false` does not mount `/django-admin/` |

Any other value for these two fails at startup with `ImproperlyConfigured`; an empty value means the default.

The frontend lives in [recipes-frontend](https://github.com/globz-eu/recipes-frontend); compose downloads
its latest release and serves it at `/frontend/`. Its build is environment-independent: deployments use a
release and write a `config.json` pointing it at the API host.
Releases are built by CI on `v*.*.*` tags (`invoke bump`); see the infrastructure repo's README for deploying.
CI pushes the image to `rg.fr-par.scw.cloud/recipes-images/recipes-cms`; the namespace must exist before the first tag push and is created by [`scripts/create-image-namespace.sh`](https://github.com/globz-eu/recipes-infrastructure/blob/main/scripts/create-image-namespace.sh) in recipes-infrastructure.
After pushing the image, CI dispatches the dev-stack e2e tests in recipes-infrastructure; this needs the
repository secret `E2E_DISPATCH_TOKEN` (fine-grained PAT, contents write on recipes-infrastructure).

## Authentication Flow

1. User navigates to `/admin/` and picks an enabled sign-in method (or the frontend starts the login with a POST to a `login_url` from `/api/auth/providers/`, sending `csrfmiddlewaretoken` (from `/api/csrf/`) and `next` as form fields; a GET returns 405; the `local` entry's `login_url` is the `/admin/login/` page, opened with a GET)
2. Social login: the user authenticates at Auth0 or Zitadel and returns to `/complete/<backend>/`. The social auth pipeline then:
   - For Zitadel, refuses the login unless the user belongs to the organisation `ZITADEL_ROLE_ORG_ID` (`org_mismatch`)
   - Refuses the login unless the provider reports a verified email that belongs to no other account (see below)
   - Creates a new Django user if needed
   - Reads the roles from the ID token (Auth0: the claim named by `AUTH0_ROLES_CLAIM`; Zitadel: `urn:zitadel:iam:org:project:roles`)
   - Adds or removes the user's Editors / Moderators groups to match the roles
   - Sets superuser and staff status according to the `admin` role
3. User is redirected to the Wagtail admin interface (or back to the `next` URL)
4. On logout, social users are redirected to their provider's logout endpoint; local users are logged out of Django only

### Refused logins

A social login is refused when the provider sends no email (`email_missing`), when the
email is unverified (`email_unverified`), when it is already owned by another account or
sign-in method (`email_in_use`), or when a user who is already signed in starts a social
login (`already_signed_in`; they must sign out first). The same code is used when the
provider identity is already linked to a different user. A Zitadel login is refused with
`org_mismatch` when the user's organisation (the `urn:zitadel:iam:user:resourceowner:id`
claim) is missing or is not `ZITADEL_ROLE_ORG_ID`. Any other failed provider login
(cancelled or forbidden, for example the user denies consent, a lost login state or a
token error) gives the generic `login_failed`. For an existing association the email the
provider reports at each login is checked; the stored email is never refreshed from the
provider (social-auth protects `email`). A refused login redirects to the `next` URL
given at login start (only allowed hosts: the request host and
`ALLOWED_REDIRECT_HOSTS`) with `auth_error=<code>` appended, so the frontend
can show a message; without a safe `next` URL the user lands on the Wagtail login page
with an error message.

A failed Auth0 login (any of the above) also ends the Auth0 session: the redirect goes
through Auth0's `/v2/logout`, so the next attempt shows Auth0's login page instead of
being refused again straight away. Auth0 only returns to registered paths, so the
`returnTo` is the safe `next` URL with `auth_error=<code>` when its path is `/frontend/`,
and otherwise the CMS's `/admin/` with the message shown there. Zitadel refusals redirect
as described above, without a provider logout. An unverified Auth0 user is asked to verify
their email; an administrator can resend the verification email from the Auth0 dashboard.

Rollout note: existing users sign in through a provider that must send `email_verified: true`.
Auth0 and Zitadel do when the `email` scope is requested (Zitadel additionally needs
"User Info inside ID Token", see below); a provider that does not send it locks everybody out.

Before deploying, check for duplicate emails. Earlier versions did not prevent two accounts
(local or Auth0) from sharing an email. Migration `oidc_auth.0001` adds a unique index on the
lower-cased email and fails while duplicates exist, so `migrate` (and with it the deployment)
stops until they are cleaned up; run it only after the cleanup. Afterwards `ensure_users` aborts
with a `CommandError` (so the compose start `migrate && ensure_users && runserver` fails) and the
`ensure_admin` job fails when a configured email belongs to another user. Both commands also
abort when the configured username belongs to a social user. Find duplicates
(case-insensitive) with:

```bash
$DEV_STACK compose exec wagtail python manage.py shell -c "from django.contrib.auth import get_user_model; from django.db.models import Count; from django.db.models.functions import Lower; print(list(get_user_model().objects.annotate(e=Lower('email')).exclude(e='').values('e').annotate(n=Count('id')).filter(n__gt=1)))"
```

It must print `[]`. Otherwise change the email of, or delete, all but one account per address in
the Wagtail admin of the running (old) version, or in the Django shell. The local
`DJANGO_*_EMAIL` values must differ from each other and from every other user's email, or the
dev stack won't start.

The social-auth 7 upgrade runs `social_django` migrations including `0020_backfill_id_keys`
(`SOCIAL_AUTH_OLD_ID_KEYS` covers Zitadel), whose reverse is a no-op. To roll back to
social-auth 5.x, first run `migrate social_django 0017` with the new image (0017 is the last
migration of social-auth-app-django 5.9.0), then deploy the old image.

The frontend gets relative `login_url`s from `/api/auth/providers/`; because it is cross-origin
in production it prefixes them with the API origin (it already does, via `apiUrl()`). It starts the login with a form POST to that URL carrying `csrfmiddlewaretoken` (from `/api/csrf/`) and `next`.

### Auth0 roles

Create the roles `admin`, `editor` and `moderator` in Auth0 (the recipes-infrastructure
Pulumi program does this) and assign them to users: User Management → Users → the user →
Roles → Assign Roles. A post-login Action must add the roles to the ID token under the
namespace configured as `AUTH0_ROLES_CLAIM`:

```js
exports.onExecutePostLogin = async (event, api) => {
  api.idToken.setCustomClaim("https://recipes.example/roles", event.authorization?.roles ?? []);
};
```

Roles are synced at login, so changes apply at the user's next login. Users without a mapped role
can log in but have no access (the API answers 403 with `code: "no_access"`). Deploy the
Action and assign roles before deploying this version. If `auth0` is enabled and
`AUTH0_ROLES_CLAIM` is unset, the app refuses to start; if it is set but roles are not
assigned yet, users lose access at their next login. Practical rule: deploy the infrastructure
(Action, roles, env var) and assign roles before bumping the CMS image.

Because superuser and staff follow the `admin` role on every social login, anyone given
superuser/staff by hand in Wagtail who logs in via Auth0 or Zitadel loses it at the next login
unless they hold the `admin` role.

### Zitadel setup

1. Create a project with the roles `admin`, `editor` and `moderator`, and grant them to users
   (Project → Authorizations).
2. In the project settings enable "Assert Roles on Authentication" so the roles are included
   in the tokens.
3. Create a Web application in the project (authentication method Code, with a client secret).
   In its settings enable "User roles inside ID Token" and "User Info inside ID Token" (the latter
   puts `email` and `email_verified` into the ID token). The `urn:zitadel:iam:org:project:roles`
   scope, `urn:zitadel:iam:org:id:<ZITADEL_ROLE_ORG_ID>` and `urn:zitadel:iam:user:resourceowner`
   are requested automatically.
4. Redirect URI: `https://<host>/complete/zitadel/` (e.g. `http://localhost:8080/complete/zitadel/`
   locally). The recipes-infrastructure dev stack registers `http://localhost:8080` plus its
   `localExtraPorts` (8081-8089) and the dev server ports (5173, `localExtraDevServerPorts`
   5174-5182) for Zitadel the same way as for Auth0, once `enableZitadel` is uncommented in its
   `Pulumi.dev.yaml` (Zitadel is currently not enabled on the dev stack). Post-logout redirect URIs: the URLs users are sent back to after logout, i.e. the
   admin URL and the frontend URL. Zitadel only accepts registered post-logout URIs (exact match),
   so every `next` URL used for logout (admin and frontend) must be registered; otherwise Zitadel
   shows an error page after the local logout.
5. Set `SOCIAL_AUTH_ZITADEL_DOMAIN` (bare instance host), `SOCIAL_AUTH_ZITADEL_KEY` (client ID)
   and `SOCIAL_AUTH_ZITADEL_SECRET`, and add `zitadel` to `AUTH_PROVIDERS`.
6. Set `ZITADEL_ROLE_ORG_ID` to the id of the organisation that owns the project; it is required
   when `zitadel` is enabled (a blank value stops the app at startup). The roles claim maps each
   role to the organisations it was granted in, and only roles granted in that organisation are
   accepted, so admins of other organisations the project is granted to cannot assign `admin` to
   their own users.

   The org scope also makes Zitadel apply that organisation's login policy and branding at the
   sign-in page instead of the instance defaults: configure no self-registration, `forceMfa`
   and the branding on the stack's organisation. Only users of that organisation can sign in;
   the backend additionally refuses (`org_mismatch`) any login whose resource owner claim is
   missing or names another organisation. A user of the organisation without role grants can
   sign in but has no access.

`ROLE_GROUP_MAP` (`editor` → Editors, `moderator` → Moderators) is shared by all providers, so
Zitadel and Auth0 roles with the same name map to the same groups.

### Local accounts

`local` enables username/password login for Django accounts (Wagtail admin, `ensure_users`,
`ensure_admin`). They have no 2FA; where 2FA is required, remove `local` from `AUTH_PROVIDERS`
and manage access through the identity provider.

The Docker image build runs `collectstatic` with `AUTH_PROVIDERS=local`, since no provider variables
exist at build time.

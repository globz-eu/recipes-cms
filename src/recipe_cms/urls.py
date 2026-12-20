from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.generic import RedirectView
from rest_framework import urls as rest_framework_urls
from rest_framework.routers import DefaultRouter
from wagtail.admin import urls as wagtailadmin_urls
from wagtail.documents import urls as wagtaildocs_urls

from home.views import (
    CsrfTokenView,
    DevLoginView,
    HomeViewSet,
    raise_page_not_found,
)
from image_auth.views import serve_media
from oidc_auth.views import AuthProvidersView, CustomLogoutView, LocalLoginView
from recipes.views import RecipeViewSet

router = DefaultRouter()
router.register("home", HomeViewSet, basename="home")
router.register("recipes", RecipeViewSet, basename="recipes")
urlpatterns = [
    # Override Wagtail admin login and logout before including wagtailadmin_urls
    path("admin/login/", LocalLoginView.as_view(), name="wagtailadmin_login"),
    path(
        "admin/logout/",
        CustomLogoutView.as_view(redirect_url="/admin/"),
        name="wagtailadmin_logout",
    ),
    path("admin/", include(wagtailadmin_urls)),
    path("api/csrf/", CsrfTokenView.as_view(), name="api-csrf"),
    path("api/dev-login/", DevLoginView.as_view(), name="api-dev-login"),
    path(
        "api/auth/providers/",
        AuthProvidersView.as_view(),
        name="api-auth-providers",
    ),
    path("api/", include(router.urls)),
    path("media/<path:image_path>", serve_media, name="serve-media"),
    path("documents/", include(wagtaildocs_urls)),
    path("", include("social_django.urls", namespace="social")),
]

if settings.ENABLE_DJANGO_ADMIN:
    urlpatterns.append(path("django-admin/", admin.site.urls))

if settings.ENABLE_BROWSABLE_API:
    urlpatterns += [
        # Override DRF logout to use Auth0-aware logout before including rest_framework urls
        path(
            "api-auth/logout/",
            CustomLogoutView.as_view(redirect_url="/api/"),
            name="rest_framework_logout",
        ),
        path("api-auth/", include(rest_framework_urls, namespace="rest_framework")),
    ]

urlpatterns = urlpatterns + [
    path("", RedirectView.as_view(url=settings.FRONTEND_URL, permanent=False)),
    # Page.get_url_parts reverses "wagtail_serve"; without it page.url is None
    # and API rich-text links render href="None". Keep this the last pattern.
    re_path(r"^((?:[\w\-]+/)*)$", raise_page_not_found, name="wagtail_serve"),
]

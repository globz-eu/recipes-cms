from typing import Any

from django.db.models import Prefetch, QuerySet
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import action
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer, ValidationError
from rest_framework.viewsets import ReadOnlyModelViewSet
from wagtail.images import get_image_model
from wagtail.models import Locale

from home.locales import get_requested_locale
from home.permissions import IsEditorOrAdmin

from .importer import RecipeImportError, import_recipes
from .models import RecipePage
from .picture_serializers import (
    LARGE_FILTER_SPEC,
    THUMBNAIL_FILTER_SPEC,
    load_step_images,
    step_image_ids,
)
from .serializers import (
    BulkUploadSerializer,
    RecipeSerializer,
    check_body_size,
    load_json_upload,
    picture_field_errors,
)

_images = get_image_model().objects


class RecipeViewSet(ReadOnlyModelViewSet):
    serializer_class = RecipeSerializer
    queryset = (
        RecipePage.objects.live()
        .order_by("title")
        .select_related("locale")
        .prefetch_related(
            "ingredients",
            Prefetch(
                "main_picture",
                queryset=_images.prefetch_renditions(
                    THUMBNAIL_FILTER_SPEC, LARGE_FILTER_SPEC
                ),
            ),
        )
    )
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsEditorOrAdmin]

    def get_queryset(self) -> QuerySet[RecipePage]:
        queryset = super().get_queryset()
        if self.action == "list" and "locale" in self.request.query_params:
            queryset = queryset.filter(locale=get_requested_locale(self.request))
        return queryset

    def get_serializer(self, *args: Any, **kwargs: Any) -> BaseSerializer:
        """Passes the step images of all serialized recipes, loaded in one query."""
        instance = args[0] if args else kwargs.get("instance")
        if instance is None:
            recipes = []
        elif kwargs.get("many"):
            recipes = instance
        else:
            recipes = [instance]
        context = {
            **self.get_serializer_context(),
            "step_images": load_step_images(step_image_ids(recipes)),
        }
        return super().get_serializer(*args, context=context, **kwargs)

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """
        Returns the recipes of the locale given by ?locale= as a list. Without
        the parameter, returns all recipes as {"locales": {<code>: [...]}}.
        """
        if "locale" in request.query_params:
            return super().list(request, *args, **kwargs)

        recipes = self.get_serializer(
            self.filter_queryset(self.get_queryset()), many=True
        )
        by_locale: dict[str, list[Any]] = {
            code: [] for code in Locale.objects.values_list("language_code", flat=True)
        }
        for recipe in recipes.data:
            by_locale[recipe["locale"]].append(recipe)
        return Response({"locales": by_locale})

    @action(
        detail=False,
        methods=["post"],
        url_path="bulk-upload",
        parser_classes=[MultiPartParser, JSONParser],
    )
    def bulk_upload(self, request: Request) -> Response:
        """
        Creates or updates recipes from a JSON file (multipart field "file")
        or a JSON request body.
        """
        if (request.content_type or "").startswith("application/json"):
            check_body_size(request.META.get("CONTENT_LENGTH"))
        upload = request.FILES.get("file")
        payload = load_json_upload(upload) if upload else request.data
        if isinstance(payload, list):
            payload = {"recipes": payload}

        serializer = BulkUploadSerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        groups = serializer.validated_data["recipes"]
        if errors := picture_field_errors(groups):
            raise ValidationError(errors)
        try:
            result = import_recipes(groups, user=request.user)
        except RecipeImportError as error:
            return Response(error.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response({"created": result.created, "updated": result.updated})

import json
from argparse import ArgumentParser
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from recipes.importer import RecipeImportError, import_recipes
from recipes.picture_files import picture_file_names
from recipes.serializers import BulkUploadSerializer


class Command(BaseCommand):
    help = (
        "Create or update recipes from a JSON file, in the same format as the "
        "/api/recipes/bulk-upload/ endpoint. Recipes are matched by slug and "
        "locale; the import is all-or-nothing."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("path", type=Path, help="Path to the JSON file.")

    def handle(self, *args: Any, **options: Any) -> None:
        path = options["path"]
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise CommandError(f"Cannot read {path}: {error}") from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise CommandError(f"Invalid JSON in {path}: {error}") from error
        if isinstance(payload, list):
            payload = {"recipes": payload}

        serializer = BulkUploadSerializer(data=payload)
        if not serializer.is_valid():
            raise CommandError(json.dumps(serializer.errors, indent=2))
        groups = serializer.validated_data["recipes"]
        if picture_file_names(groups):
            raise CommandError(
                "The JSON names picture files; import them with --images <archive>."
            )
        try:
            result = import_recipes(groups)
        except RecipeImportError as error:
            raise CommandError(
                json.dumps(error.errors, indent=2, default=str)
            ) from error

        self.stdout.write(
            self.style.SUCCESS(
                f"Created {len(result.created)} and updated "
                f"{len(result.updated)} recipe page(s)."
            )
        )

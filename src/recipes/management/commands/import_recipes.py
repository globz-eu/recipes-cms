import json
from argparse import ArgumentParser
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from recipes.image_archive import ImageArchiveError
from recipes.image_import import import_recipes_with_images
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
        parser.add_argument(
            "--images",
            type=Path,
            help="Zip archive with the picture files the JSON names.",
        )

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
        archive_path = options["images"]
        if archive_path is None and picture_file_names(groups):
            raise CommandError(
                "The JSON names picture files; import them with --images <archive>."
            )
        try:
            result = (
                import_recipes(groups)
                if archive_path is None
                else import_recipes_with_images(groups, archive_path)
            )
        except ImageArchiveError as error:
            raise CommandError(str(error)) from error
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

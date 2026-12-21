from argparse import ArgumentParser
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from recipes.sample_export import build_sample
from recipes.sample_files import write_sample


class Command(BaseCommand):
    help = (
        "Write the recipes ticked as 'include in sample data' (all live translations) "
        "to a JSON file and their pictures to a zip archive, for import_recipes --images."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("json_path", type=Path, help="Where to write recipes.json.")
        parser.add_argument("zip_path", type=Path, help="Where to write images.zip.")

    def handle(self, *args: Any, **options: Any) -> None:
        sample = build_sample()
        if not sample.groups:
            raise CommandError(
                "No recipe with a live translation is ticked as 'include in sample data'."
            )
        write_sample(sample, options["json_path"], options["zip_path"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Exported {len(sample.groups)} recipe(s) and "
                f"{len(sample.images)} image(s)."
            )
        )

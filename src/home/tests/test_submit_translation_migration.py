from importlib import import_module

from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase

MIGRATION = "0006_grant_submit_translation"
migration = import_module(f"home.migrations.{MIGRATION}")

GROUP_NAMES = ["Editors", "Moderators"]


def groups_with_submit_translation():
    return sorted(
        Group.objects.filter(
            permissions__content_type__app_label="simple_translation",
            permissions__codename="submit_translation",
        ).values_list("name", flat=True)
    )


class SubmitTranslationMigrationTests(TestCase):
    """Runs the data migration functions with the historical models, like `migrate`."""

    def setUp(self):
        state = MigrationExecutor(connection).loader.project_state(("home", MIGRATION))
        self.apps = state.apps

    def test_migrate_grants_permission_to_editors_and_moderators(self):
        self.assertEqual(groups_with_submit_translation(), GROUP_NAMES)

    def test_reverse_removes_permission_from_both_groups(self):
        moderators = Group.objects.get(name="Moderators")
        other_permissions = set(
            moderators.permissions.exclude(codename="submit_translation")
        )

        migration.revoke_submit_translation(self.apps, None)

        self.assertEqual(groups_with_submit_translation(), [])
        self.assertEqual(set(moderators.permissions.all()), other_permissions)

    def test_forwards_creates_missing_permission(self):
        migration.revoke_submit_translation(self.apps, None)
        Permission.objects.filter(codename="submit_translation").delete()

        migration.grant_submit_translation(self.apps, None)

        self.assertEqual(groups_with_submit_translation(), GROUP_NAMES)

    def test_forwards_skips_missing_groups(self):
        migration.revoke_submit_translation(self.apps, None)
        Group.objects.filter(name="Moderators").delete()

        migration.grant_submit_translation(self.apps, None)

        self.assertEqual(groups_with_submit_translation(), ["Editors"])

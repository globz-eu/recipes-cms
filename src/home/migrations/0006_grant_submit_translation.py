from django.db import migrations

# Migrations are frozen, so the group names are not read from ROLE_GROUP_MAP
GROUP_NAMES = ["Editors", "Moderators"]


def _submit_translation_permission(apps):
    ContentType = apps.get_model("contenttypes.ContentType")
    Permission = apps.get_model("auth.Permission")

    # Django only creates content types and permissions at post_migrate
    content_type, _ = ContentType.objects.get_or_create(
        app_label="simple_translation", model="simpletranslation"
    )
    permission, _ = Permission.objects.get_or_create(
        content_type=content_type,
        codename="submit_translation",
        defaults={"name": "Can submit translations"},
    )
    return permission


def grant_submit_translation(apps, schema_editor):
    Group = apps.get_model("auth.Group")

    permission = _submit_translation_permission(apps)
    for group in Group.objects.filter(name__in=GROUP_NAMES):
        group.permissions.add(permission)


def revoke_submit_translation(apps, schema_editor):
    Group = apps.get_model("auth.Group")
    Permission = apps.get_model("auth.Permission")

    permissions = Permission.objects.filter(
        content_type__app_label="simple_translation", codename="submit_translation"
    )
    for group in Group.objects.filter(name__in=GROUP_NAMES):
        group.permissions.remove(*permissions)


class Migration(migrations.Migration):
    dependencies = [
        ("home", "0005_dutch_locale_and_homepage"),
        ("simple_translation", "0001_initial"),
        # Creates the Editors and Moderators groups
        ("wagtailcore", "0002_initial_data"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(grant_submit_translation, revoke_submit_translation),
    ]

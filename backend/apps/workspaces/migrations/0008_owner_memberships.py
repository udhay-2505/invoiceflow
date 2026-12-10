"""Data migration (Phase 15): every existing user becomes the owner of their workspace.

Before Phase 15 each user had exactly one workspace (UserProfile.workspace), the one they
registered, so that user is its owner. Idempotent; reversing removes only the rows it
would have created (owner rows that match a profile).
"""

from django.db import migrations


def create_owner_memberships(apps, schema_editor):
    UserProfile = apps.get_model("auth_ext", "UserProfile")
    WorkspaceMembership = apps.get_model("workspaces", "WorkspaceMembership")
    for profile in UserProfile.objects.all().iterator():
        WorkspaceMembership.objects.get_or_create(
            workspace_id=profile.workspace_id,
            user_id=profile.user_id,
            defaults={"role": "owner"},
        )


def remove_owner_memberships(apps, schema_editor):
    UserProfile = apps.get_model("auth_ext", "UserProfile")
    WorkspaceMembership = apps.get_model("workspaces", "WorkspaceMembership")
    for profile in UserProfile.objects.all().iterator():
        WorkspaceMembership.objects.filter(
            workspace_id=profile.workspace_id, user_id=profile.user_id, role="owner"
        ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("auth_ext", "0002_drop_legacy_auth_user_tables"),
        ("workspaces", "0007_memberships_and_invitations"),
    ]

    operations = [migrations.RunPython(create_owner_memberships, remove_owner_memberships)]

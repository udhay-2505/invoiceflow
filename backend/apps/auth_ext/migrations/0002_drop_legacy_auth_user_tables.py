"""Drop Django's default auth_user tables, left over from before the custom user model.

AUTH_USER_MODEL is auth_ext.User, so no model uses auth_user, auth_user_groups or
auth_user_user_permissions; they only exist in databases migrated before the switch, and
were checked to be empty. auth_group / auth_permission stay: the custom user uses them.
IF EXISTS makes this a no-op on fresh databases (which never had these tables). Not
reversible: nothing would recreate them.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("auth_ext", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "DROP TABLE IF EXISTS auth_user_user_permissions",
                "DROP TABLE IF EXISTS auth_user_groups",
                "DROP TABLE IF EXISTS auth_user",
            ],
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]

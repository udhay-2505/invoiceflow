"""Phase 11: workspace settings + branding.

- base_currency is renamed to default_currency (same meaning, no data change)
- the single `address` text moves into address_line1 (structured address fields)
- new identity/branding/default fields
- WorkspaceTaxRate, with the 5 default GST rates seeded for every existing workspace
"""

import uuid

import django.db.models.deletion
from django.db import migrations, models

DEFAULT_RATES = [
    ("GST 0% (Exempt)", 0, False),
    ("GST 5%", 500, False),
    ("GST 12%", 1200, False),
    ("GST 18%", 1800, True),
    ("GST 28%", 2800, False),
]


def copy_address(apps, schema_editor):
    Workspace = apps.get_model("workspaces", "Workspace")
    for ws in Workspace.objects.exclude(address=""):
        text = ", ".join(part.strip() for part in ws.address.splitlines() if part.strip())
        ws.address_line1 = text[:255]
        ws.save(update_fields=["address_line1"])


def restore_address(apps, schema_editor):
    Workspace = apps.get_model("workspaces", "Workspace")
    for ws in Workspace.objects.exclude(address_line1=""):
        ws.address = ws.address_line1
        ws.save(update_fields=["address"])


def seed_tax_rates(apps, schema_editor):
    Workspace = apps.get_model("workspaces", "Workspace")
    WorkspaceTaxRate = apps.get_model("workspaces", "WorkspaceTaxRate")
    for ws in Workspace.objects.all():
        if WorkspaceTaxRate.objects.filter(workspace=ws).exists():
            continue
        WorkspaceTaxRate.objects.bulk_create(
            WorkspaceTaxRate(workspace=ws, name=name, rate_bps=bps, is_default=default)
            for name, bps, default in DEFAULT_RATES
        )
        ws.default_tax_rate_bps = 1800
        ws.save(update_fields=["default_tax_rate_bps"])


class Migration(migrations.Migration):
    dependencies = [("workspaces", "0005_estimate_numbering")]

    operations = [
        migrations.RenameField("workspace", "base_currency", "default_currency"),
        migrations.AddField(
            "workspace", "pan", models.CharField(blank=True, default="", max_length=10)
        ),
        migrations.AddField(
            "workspace", "logo", models.CharField(blank=True, default="", max_length=500)
        ),
        migrations.AddField(
            "workspace",
            "address_line1",
            models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            "workspace",
            "address_line2",
            models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            "workspace", "city", models.CharField(blank=True, default="", max_length=100)
        ),
        migrations.AddField(
            "workspace", "state", models.CharField(blank=True, default="", max_length=100)
        ),
        migrations.AddField(
            "workspace", "pincode", models.CharField(blank=True, default="", max_length=10)
        ),
        migrations.AddField(
            "workspace", "country", models.CharField(blank=True, default="IN", max_length=100)
        ),
        migrations.AddField(
            "workspace", "website", models.CharField(blank=True, default="", max_length=255)
        ),
        migrations.AddField(
            "workspace", "phone", models.CharField(blank=True, default="", max_length=20)
        ),
        migrations.AddField(
            "workspace", "email", models.CharField(blank=True, default="", max_length=255)
        ),
        migrations.AddField(
            "workspace", "default_payment_terms_days", models.IntegerField(blank=True, null=True)
        ),
        migrations.AddField(
            "workspace", "default_tax_rate_bps", models.IntegerField(default=1800)
        ),
        migrations.RunPython(copy_address, restore_address),
        migrations.RemoveField("workspace", "address"),
        migrations.CreateModel(
            name="WorkspaceTaxRate",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("name", models.CharField(max_length=50)),
                ("rate_bps", models.IntegerField()),
                ("is_default", models.BooleanField(default=False)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="tax_rates",
                        to="workspaces.workspace",
                    ),
                ),
            ],
            options={"db_table": "workspace_tax_rates", "ordering": ["rate_bps", "name"]},
        ),
        migrations.AddConstraint(
            model_name="workspacetaxrate",
            constraint=models.CheckConstraint(
                condition=models.Q(("rate_bps__gte", 0), ("rate_bps__lte", 10000)),
                name="workspace_tax_rates_rate_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="workspacetaxrate",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_default", True)),
                fields=("workspace",),
                name="workspace_tax_rates_one_default",
            ),
        ),
        migrations.RunPython(seed_tax_rates, migrations.RunPython.noop),
    ]

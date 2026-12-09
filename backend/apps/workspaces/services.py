"""Workspace business logic."""

from django.db import transaction

from apps.parties.services import seed_default_custom_fields
from apps.workspaces.models import Workspace, WorkspaceTaxRate

# (name, basis points, is_default). The same list seeds existing workspaces in migration 0006.
DEFAULT_TAX_RATES = [
    ("GST 0% (Exempt)", 0, False),
    ("GST 5%", 500, False),
    ("GST 12%", 1200, False),
    ("GST 18%", 1800, True),
    ("GST 28%", 2800, False),
]


def seed_default_tax_rates(workspace: Workspace) -> None:
    """The 5 standard GST rates, 18% as the default (idempotent)."""
    if workspace.tax_rates.exists():
        return
    WorkspaceTaxRate.objects.bulk_create(
        WorkspaceTaxRate(workspace=workspace, name=name, rate_bps=bps, is_default=default)
        for name, bps, default in DEFAULT_TAX_RATES
    )
    if workspace.default_tax_rate_bps != 1800:
        workspace.default_tax_rate_bps = 1800
        workspace.save(update_fields=["default_tax_rate_bps", "updated_at"])


@transaction.atomic
def create_workspace(name: str, **fields) -> Workspace:
    """Create a workspace and seed its default custom fields and tax rates."""
    workspace = Workspace.objects.create(name=name, **fields)
    seed_default_custom_fields(workspace)
    seed_default_tax_rates(workspace)
    return workspace


@transaction.atomic
def set_default_tax_rate(workspace: Workspace, rate: WorkspaceTaxRate) -> None:
    """Make `rate` the one default and mirror it on the workspace."""
    WorkspaceTaxRate.objects.filter(workspace=workspace, is_default=True).exclude(
        pk=rate.pk
    ).update(is_default=False)
    if not rate.is_default:
        rate.is_default = True
        rate.save(update_fields=["is_default", "updated_at"])
    if workspace.default_tax_rate_bps != rate.rate_bps:
        workspace.default_tax_rate_bps = rate.rate_bps
        workspace.save(update_fields=["default_tax_rate_bps", "updated_at"])

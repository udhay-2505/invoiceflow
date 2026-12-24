"""Workspace: the business that owns all data; and its immutable audit log."""

import uuid

from django.conf import settings
from django.db import models

# Printed on shipping invoices (Settings > Company profile); a new workspace starts with this.
DEFAULT_TERMS_AND_CONDITIONS = (
    "1. Payment terms: 30 days from bill date.\n"
    "2. Please make the payment specified to the bank account mentioned in the bill."
)


class Workspace(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    legal_name = models.CharField(max_length=255, blank=True)
    gstin = models.CharField(max_length=15, blank=True)
    pan = models.CharField(max_length=10, blank=True, default="")
    # Branding (Phase 11): storage key of the logo (via StorageBackend; not a FileField).
    logo = models.CharField(max_length=500, blank=True, default="")
    # Company identity / address (Phase 11; replaces the earlier single `address` text).
    address_line1 = models.CharField(max_length=255, blank=True, default="")
    address_line2 = models.CharField(max_length=255, blank=True, default="")
    city = models.CharField(max_length=100, blank=True, default="")
    state = models.CharField(max_length=100, blank=True, default="")
    pincode = models.CharField(max_length=10, blank=True, default="")
    country = models.CharField(max_length=100, blank=True, default="IN")
    website = models.CharField(max_length=255, blank=True, default="")
    phone = models.CharField(max_length=20, blank=True, default="")
    email = models.CharField(max_length=255, blank=True, default="")
    # Invoice defaults. (Renamed from base_currency in Phase 11.)
    # Letterhead (invoice/estimate PDFs). Contact fields override the business details above
    # on the PDF when set; blank ones fall back to them. Color is the PDF accent (#rrggbb).
    letterhead_tagline = models.CharField(max_length=200, blank=True)
    letterhead_address = models.TextField(blank=True)
    letterhead_phone = models.CharField(max_length=50, blank=True)
    letterhead_email = models.EmailField(blank=True)
    letterhead_website = models.URLField(blank=True)
    letterhead_color = models.CharField(max_length=7, default="#1a56db")
    letterhead_footer = models.CharField(max_length=300, blank=True)
    # Bank details (Settings > Company profile): prefilled into new shipping invoices, which
    # keep their own copy. Terms are printed on shipping invoice PDFs (blank: none).
    bank_account_name = models.CharField(max_length=200, blank=True)
    bank_account_number = models.CharField(max_length=50, blank=True)
    bank_account_type = models.CharField(max_length=50, blank=True)
    bank_ifsc = models.CharField(max_length=20, blank=True)
    bank_address = models.TextField(blank=True)
    terms_and_conditions = models.TextField(blank=True, default=DEFAULT_TERMS_AND_CONDITIONS)

    default_currency = models.CharField(max_length=3, default="INR")
    default_payment_terms_days = models.IntegerField(null=True, blank=True)  # null = none
    default_tax_rate_bps = models.IntegerField(default=1800)  # mirrors the default tax rate
    timezone = models.CharField(max_length=100, default="Asia/Kolkata")
    reminder_window_days = models.IntegerField(default=7)
    # Invoice numbering (Phase 9): incoming invoices use invoice_prefix + next_invoice_number,
    # outgoing bills use bill_prefix + next_bill_number. Advanced under a row lock.
    invoice_prefix = models.CharField(max_length=10, default="INV-")
    bill_prefix = models.CharField(max_length=10, default="BILL-")
    next_invoice_number = models.PositiveIntegerField(default=1)
    next_bill_number = models.PositiveIntegerField(default=1)
    # Estimate numbering (Phase 10): est_prefix + next_estimate_number ("EST-0001").
    est_prefix = models.CharField(max_length=10, default="EST-")
    next_estimate_number = models.PositiveIntegerField(default=1)
    # Cash flow forecast (Phase 17B): the bank balance at the end of the as-of date. May be
    # negative (overdraft). The forecast is unavailable until updated_at is set.
    opening_cash_balance_paise = models.BigIntegerField(default=0)
    opening_cash_balance_updated_at = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workspaces"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(reminder_window_days__gt=0),
                name="workspace_reminder_window_days_gt_0",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def address_lines(self) -> list[str]:
        """The postal address as display lines (empty parts left out)."""
        city_line = ", ".join(part for part in (self.city, self.state) if part)
        if self.pincode:
            city_line = f"{city_line} {self.pincode}".strip()
        lines = [
            line for line in (self.address_line1, self.address_line2, city_line) if line.strip()
        ]
        if not lines:
            return []  # the country alone (it defaults to IN) isn't an address
        country = "India" if self.country.strip().upper() in ("IN", "INDIA") else self.country
        return [*lines, country] if country.strip() else lines

    @property
    def full_address(self) -> str:
        return "\n".join(self.address_lines)


class WorkspaceTaxRate(models.Model):
    """A tax rate offered on line items (Phase 11). Exactly one active default per workspace,
    kept in sync with Workspace.default_tax_rate_bps."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="tax_rates")
    name = models.CharField(max_length=50)  # e.g. "GST 18%", "IGST 12%", "Zero Rated"
    rate_bps = models.IntegerField()  # basis points: 1800 = 18%
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)  # False = soft-deleted
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workspace_tax_rates"
        ordering = ["rate_bps", "name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(rate_bps__gte=0) & models.Q(rate_bps__lte=10000),
                name="workspace_tax_rates_rate_range",
            ),
            models.UniqueConstraint(
                fields=["workspace"],
                condition=models.Q(is_default=True),
                name="workspace_tax_rates_one_default",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class RecurringCashItem(models.Model):
    """A known non-invoice cash flow (rent, salaries, subscriptions) for the 90-day forecast
    (Phase 17B; services/cashflow.py). Config data, not a financial record: hard-deleted."""

    class Direction(models.TextChoices):
        IN = "in", "Money in"
        OUT = "out", "Money out"

    class Frequency(models.TextChoices):
        WEEKLY = "weekly", "Weekly"
        MONTHLY = "monthly", "Monthly"
        QUARTERLY = "quarterly", "Quarterly"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="recurring_items"
    )
    label = models.CharField(max_length=255)  # e.g. "Office Rent"
    amount_paise = models.BigIntegerField()  # always positive; direction gives the sign
    direction = models.CharField(max_length=10, choices=Direction.choices)
    frequency = models.CharField(max_length=20, choices=Frequency.choices)
    # monthly / quarterly: the day it falls on (the API allows 1–28; a larger day stored any
    # other way falls on the month's last day). weekly: the first occurrence's day, or None
    # to start tomorrow.
    day_of_month = models.IntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "recurring_cash_items"
        ordering = ["label"]
        indexes = [models.Index(fields=["workspace", "is_active"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_paise__gt=0), name="recurring_cash_items_amount_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(direction__in=["in", "out"]),
                name="recurring_cash_items_direction_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(frequency__in=["weekly", "monthly", "quarterly"]),
                name="recurring_cash_items_frequency_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(day_of_month__isnull=True)
                | (models.Q(day_of_month__gte=1) & models.Q(day_of_month__lte=31)),
                name="recurring_cash_items_day_range",
            ),
        ]

    def __str__(self) -> str:
        return self.label


class BusinessHealthSnapshot(models.Model):
    """One business health score (Phase 17C; services/health_score.py), saved weekly by
    `python manage.py compute_health_score`. One row per workspace per day (upserted)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="health_snapshots"
    )
    snapshot_date = models.DateField()
    overall_score = models.IntegerField()  # 0-100
    receivables_score = models.IntegerField()
    revenue_stability_score = models.IntegerField()
    client_diversification_score = models.IntegerField()
    payment_behaviour_score = models.IntegerField()
    growth_trajectory_score = models.IntegerField()
    # {dimension: {score, reason, data_points}}
    score_data = models.JSONField()

    class Meta:
        db_table = "business_health_snapshots"
        unique_together = [("workspace", "snapshot_date")]
        ordering = ["-snapshot_date"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(overall_score__gte=0) & models.Q(overall_score__lte=100),
                name="business_health_snapshots_overall_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.workspace_id} {self.snapshot_date}: {self.overall_score}"


class BusinessAlert(models.Model):
    """A generated business alert (Phase 17D; services/alert_engine.py).

    `dedupe_key` identifies one occurrence (e.g. "invoice_overdue_7:<invoice id>" or
    "revenue_drop:2026-12"). It's unique per workspace, so reruns — even concurrent ones —
    never duplicate an alert, and a dismissed occurrence isn't raised again; the next
    occurrence (next period, a new shortfall date…) gets a new key. Alerts whose condition
    has cleared (invoice paid, estimate converted…) are dismissed by the engine with
    dismissed_by left empty."""

    class Severity(models.TextChoices):
        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        CRITICAL = "critical", "Critical"

    class EntityType(models.TextChoices):
        INVOICE = "invoice", "Invoice"
        PARTY = "party", "Party"
        ESTIMATE = "estimate", "Estimate"
        WORKSPACE = "workspace", "Workspace"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="alerts")
    alert_type = models.CharField(max_length=50)
    severity = models.CharField(max_length=10, choices=Severity.choices)
    title = models.CharField(max_length=255)
    body = models.TextField()
    entity_type = models.CharField(max_length=50, choices=EntityType.choices, blank=True)
    entity_id = models.UUIDField(null=True, blank=True)
    dedupe_key = models.CharField(max_length=150)
    is_dismissed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    dismissed_at = models.DateTimeField(null=True, blank=True)
    dismissed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        db_table = "business_alerts"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["workspace", "is_dismissed", "created_at"]),
            models.Index(fields=["workspace", "alert_type"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "dedupe_key"], name="business_alerts_unique_occurrence"
            ),
            models.CheckConstraint(
                condition=models.Q(severity__in=["info", "warning", "critical"]),
                name="business_alerts_severity_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.severity}: {self.title}"


class FinancialGoal(models.Model):
    """A financial target with live progress (Phase 17D; services/goals.py).

    target_value_paise holds paise for revenue / overdue goals, basis points for
    collection_rate (95% = 9500) and count × 100 for new_clients — i.e. the entered
    value × 100 in every case."""

    class GoalType(models.TextChoices):
        MONTHLY_REVENUE = "monthly_revenue", "Monthly Revenue Target"
        QUARTERLY_REVENUE = "quarterly_revenue", "Quarterly Revenue Target"
        ANNUAL_REVENUE = "annual_revenue", "Annual Revenue Target"
        COLLECTION_RATE = "collection_rate", "Collection Rate (% paid on time)"
        NEW_CLIENTS = "new_clients", "New Clients This Month"
        OVERDUE_REDUCTION = "overdue_reduction", "Reduce Overdue Below Amount"

    class Period(models.TextChoices):
        MONTHLY = "monthly", "Monthly"
        QUARTERLY = "quarterly", "Quarterly"
        ANNUAL = "annual", "Annual"
        ONE_TIME = "one_time", "One Time"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="goals")
    goal_type = models.CharField(max_length=50, choices=GoalType.choices)
    label = models.CharField(max_length=255)
    target_value_paise = models.BigIntegerField()
    period = models.CharField(max_length=20, choices=Period.choices)
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "financial_goals"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["workspace", "is_active"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(target_value_paise__gt=0),
                name="financial_goals_target_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(end_date__gt=models.F("start_date")),
                name="financial_goals_dates_ordered",
            ),
        ]

    def __str__(self) -> str:
        return self.label


class AIConversation(models.Model):
    """A user's chat with the AI Business Consultant (Phase 17E; services/ai_consultant.py).
    One per user per workspace. `messages` is a rolling window of the last 10 exchanges:
    [{"role": "user" | "assistant", "content": str, "timestamp": ISO 8601}]."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="ai_conversations"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_conversations"
    )
    messages = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ai_conversations"
        unique_together = [("workspace", "user")]

    def __str__(self) -> str:
        return f"{self.user_id} in {self.workspace_id}: {len(self.messages)} messages"


class AuditLog(models.Model):
    """Immutable record of a key action. Rows are never updated or deleted by the app:
    save() refuses to change an existing row and delete() refuses outright. (Deleting a
    whole workspace still cascades, as the schema requires.) Never store passwords,
    tokens, session keys, API keys or raw AI responses in `changes`
    (apps/workspaces/audit.py filters them)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="audit_logs")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )  # NULL for system actions
    # invoice, payment, party, document, workspace, custom_field_definition
    entity_type = models.CharField(max_length=50)
    entity_id = models.UUIDField()
    # created, updated, confirmed, deleted, archived, unarchived, payment_added,
    # payment_updated, payment_deleted, overpayment_confirmed
    action = models.CharField(max_length=50)
    changes = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "audit_logs"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["workspace", "entity_type", "entity_id"]),
            models.Index(fields=["workspace", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.entity_type}:{self.entity_id} {self.action}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Audit log entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Audit log entries can't be deleted.")


class WorkspaceRole(models.TextChoices):
    """Phase 15 roles. owner: everything incl. team management; admin: everything except
    team management / owner changes; member: read-only."""

    OWNER = "owner", "Owner"
    ADMIN = "admin", "Admin"
    MEMBER = "member", "Member"


class WorkspaceMembership(models.Model):
    """A user's role in a workspace. A user can belong to several workspaces."""

    ROLES = WorkspaceRole.choices

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships"
    )
    role = models.CharField(max_length=20, choices=ROLES, default=WorkspaceRole.MEMBER)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sent_invitations",
    )
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "workspace_memberships"
        unique_together = [("workspace", "user")]
        ordering = ["joined_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(role__in=["owner", "admin", "member"]),
                name="membership_role_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} in {self.workspace_id} ({self.role})"


class WorkspaceInvitation(models.Model):
    """An emailed invitation to join a workspace. The token is a TimestampSigner token
    (7 days), regenerated on resend; only the current one is accepted."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        EXPIRED = "expired", "Expired"

    STATUS = Status.choices

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField()
    role = models.CharField(
        max_length=20, choices=WorkspaceRole.choices, default=WorkspaceRole.MEMBER
    )
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="workspace_invitations"
    )
    token = models.CharField(max_length=200, unique=True)
    status = models.CharField(max_length=20, choices=STATUS, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "workspace_invitations"
        unique_together = [("workspace", "email")]
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(role__in=["admin", "member"]), name="invitation_role_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.email} -> {self.workspace_id} ({self.status})"

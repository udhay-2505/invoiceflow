"""Phase 17D: services/alert_engine.py, the alerts API, the generate_alerts command and the
dashboard's alerts."""

from datetime import UTC, date, datetime, timedelta
from io import StringIO
from unittest import mock

import pytest
from django.core.cache import cache
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.estimates.models import Estimate
from apps.invoices.models import Invoice
from apps.parties.models import Party
from apps.payments.models import Payment
from apps.workspaces.models import BusinessAlert, WorkspaceMembership
from services import alert_engine

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 11)


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY) as patched:
        yield patched


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def ws(user):
    return user.profile.workspace


@pytest.fixture
def party(ws):
    def _make(name="Acme", type_="customer"):
        return Party.objects.create(workspace=ws, type=type_, display_name=name)

    return _make


@pytest.fixture
def invoice(ws, user, party):
    counter = iter(range(1, 10_000))
    default = {}

    def _make(total=10_000, *, due_in=None, on=None, to=None, direction="incoming", **fields):
        if to is None:
            to = default.setdefault("party", party())
        return Invoice.objects.create(
            workspace=ws,
            party=to,
            direction=direction,
            invoice_number=f"INV-{next(counter):03d}",
            invoice_date=on or TODAY - timedelta(days=60),
            due_date=None if due_in is None else TODAY + timedelta(days=due_in),
            total_paise=total,
            review_status=fields.pop("review_status", "confirmed"),
            created_by=user,
            **fields,
        )

    return _make


@pytest.fixture
def spread(invoice, party):
    """Revenue from three other customers, so no one is "concentrated" (> 60%)."""
    for name in ("Filler A", "Filler B", "Filler C"):
        invoice(50_000, to=party(name))


def pay(inv, amount, on=TODAY):
    return Payment.objects.create(
        workspace=inv.workspace, invoice=inv, amount_paise=amount, payment_date=on, method="upi"
    )


def alerts(ws, alert_type=None, dismissed=False):
    qs = BusinessAlert.objects.filter(workspace=ws, is_dismissed=dismissed)
    if alert_type:
        qs = qs.filter(alert_type=alert_type)
    return list(qs)


def run(ws):
    return alert_engine.generate_alerts(ws.id)


# --- invoice alerts ------------------------------------------------------------------------


class TestOverdue:
    def test_8_days_overdue_raises_warning(self, ws, invoice, spread):
        inv = invoice(25_000, due_in=-8)

        result = run(ws)

        [alert] = alerts(ws, "invoice_overdue_7")
        assert alert.severity == "warning"
        assert alert.entity_type == "invoice"
        assert alert.entity_id == inv.id
        assert alert.title == f"Acme — Invoice {inv.invoice_number} is 8 days overdue"
        assert alert.body == "₹250.00 was due on 03 Dec 2026. Consider sending a reminder."
        assert result["created"] == 1
        assert result["types_generated"] == ["invoice_overdue_7"]

    def test_second_run_does_not_duplicate(self, ws, invoice):
        invoice(due_in=-8)
        run(ws)
        second = run(ws)

        assert len(alerts(ws, "invoice_overdue_7")) == 1
        assert second["created"] == 0
        assert second["skipped"] == 1

    @pytest.mark.parametrize("days", [6, 14])
    def test_outside_7_to_13_days_is_not_raised(self, ws, invoice, days):
        invoice(due_in=-days)
        run(ws)
        assert alerts(ws, "invoice_overdue_7") == []

    def test_45_days_overdue_is_critical(self, ws, invoice):
        inv = invoice(40_000, due_in=-45)
        pay(inv, 10_000)

        run(ws)

        [alert] = alerts(ws, "invoice_overdue_30")
        assert alert.severity == "critical"
        assert alert.title == "Acme — Invoice INV-001 is 45 days overdue"
        assert alert.body == "₹300.00 has been outstanding for 45 days. Immediate follow-up needed."

    def test_paid_invoice_alert_resolves_itself(self, ws, invoice):
        inv = invoice(due_in=-10)
        run(ws)
        pay(inv, inv.total_paise)

        result = run(ws)

        [resolved] = alerts(ws, "invoice_overdue_7", dismissed=True)
        assert resolved.dismissed_by is None
        assert result["resolved"] == 1

    def test_warning_resolves_when_critical_takes_over(self, ws, invoice, frozen_today):
        invoice(due_in=-10)
        run(ws)
        frozen_today.return_value = TODAY + timedelta(days=25)  # now 35 days overdue

        run(ws)

        assert alerts(ws, "invoice_overdue_7") == []
        assert len(alerts(ws, "invoice_overdue_30")) == 1

    def test_dismissed_occurrence_is_not_raised_again(self, ws, invoice):
        invoice(due_in=-8)
        run(ws)
        BusinessAlert.objects.update(is_dismissed=True)

        assert run(ws)["created"] == 0
        assert alerts(ws) == []

    def test_excludes_pending_archived_and_received(self, ws, invoice, party):
        invoice(due_in=-8, review_status="pending_review")
        invoice(due_in=-8, is_archived=True)
        invoice(due_in=-8, direction="outgoing", to=party("Vendor", "supplier"))
        run(ws)
        assert alerts(ws) == []


class TestLargeInvoiceDueSoon:
    def test_large_invoice_due_in_2_days(self, ws, invoice):
        invoice(60_000_00, due_in=2)

        run(ws)

        [alert] = alerts(ws, "large_invoice_due_soon")
        assert alert.severity == "info"
        assert alert.title == "₹60,000.00 due from Acme in 2 days"

    @pytest.mark.parametrize(("total", "due_in"), [(50_000_00, 2), (60_000_00, 4)])
    def test_small_or_later_is_not_raised(self, ws, invoice, total, due_in):
        invoice(total, due_in=due_in)
        run(ws)
        assert alerts(ws, "large_invoice_due_soon") == []


# --- workspace-level alerts ----------------------------------------------------------------


class TestRevenueDrop:
    def test_25_percent_drop(self, ws, invoice):
        invoice(100_000, on=date(2026, 11, 3))
        invoice(75_000, on=date(2026, 12, 3))

        run(ws)

        [alert] = alerts(ws, "revenue_drop")
        assert alert.severity == "warning"
        assert alert.title == "Revenue is down 25% this month"
        assert alert.entity_type == "workspace"

    def test_second_run_same_month_not_duplicated(self, ws, invoice):
        invoice(100_000, on=date(2026, 11, 3))
        invoice(75_000, on=date(2026, 12, 3))
        run(ws)
        run(ws)
        assert len(BusinessAlert.objects.filter(alert_type="revenue_drop")) == 1

    def test_20_percent_or_less_is_fine(self, ws, invoice):
        invoice(100_000, on=date(2026, 11, 3))
        invoice(80_000, on=date(2026, 12, 3))
        run(ws)
        assert alerts(ws, "revenue_drop") == []


class TestConcentration:
    def test_party_at_65_percent(self, ws, invoice, party):
        big = party("Big")
        invoice(65_000, on=TODAY - timedelta(days=20), to=big)
        invoice(35_000, on=TODAY - timedelta(days=20), to=party("Small"))

        run(ws)

        [alert] = alerts(ws, "concentration_risk")
        assert alert.title == "Big is 65% of your annual revenue"
        assert alert.entity_id == big.id

    def test_dismissed_is_regenerated_next_period(self, ws, invoice, party, frozen_today):
        invoice(90_000, on=TODAY - timedelta(days=20), to=party("Big"))
        invoice(10_000, on=TODAY - timedelta(days=20), to=party("Small"))
        run(ws)
        BusinessAlert.objects.filter(alert_type="concentration_risk").update(is_dismissed=True)

        run(ws)  # same month: stays dismissed
        assert alerts(ws, "concentration_risk") == []

        frozen_today.return_value = date(2027, 1, 5)
        run(ws)
        assert len(alerts(ws, "concentration_risk")) == 1

    def test_open_alert_blocks_a_new_one(self, ws, invoice, party, frozen_today):
        invoice(90_000, on=TODAY - timedelta(days=20), to=party("Big"))
        run(ws)
        frozen_today.return_value = date(2027, 1, 5)
        run(ws)
        assert len(BusinessAlert.objects.filter(alert_type="concentration_risk")) == 1

    def test_60_percent_is_not_raised(self, ws, invoice, party):
        invoice(60_000, on=TODAY - timedelta(days=20), to=party("Big"))
        invoice(40_000, on=TODAY - timedelta(days=20), to=party("Small"))
        run(ws)
        assert alerts(ws, "concentration_risk") == []


class TestCashFlowWarning:
    def test_only_when_opening_balance_is_set(self, ws, invoice, party):
        invoice(500_000, due_in=10, direction="outgoing", to=party("Vendor", "supplier"))

        run(ws)
        assert alerts(ws, "cash_flow_warning") == []

        ws.opening_cash_balance_paise = 100_000
        ws.opening_cash_balance_updated_at = TODAY
        ws.save()
        run(ws)

        [alert] = alerts(ws, "cash_flow_warning")
        assert alert.severity == "critical"
        assert alert.title == "Projected cash shortfall on 21 Dec 2026"
        assert "negative cash balance of ₹4,000.00 on 21 Dec 2026" in alert.body

    def test_no_shortfall_no_alert(self, ws):
        ws.opening_cash_balance_paise = 100_000
        ws.opening_cash_balance_updated_at = TODAY
        ws.save()
        run(ws)
        assert alerts(ws, "cash_flow_warning") == []


class TestGstQuarterClosing:
    def test_fires_within_7_days_of_quarter_end(self, ws, frozen_today):
        frozen_today.return_value = date(2026, 12, 25)  # Oct–Dec quarter ends in 6 days

        run(ws)

        [alert] = alerts(ws, "gst_quarter_closing")
        assert alert.title == "GST quarter closes in 6 days"
        assert alert.body.startswith(
            "Quarter ends 31 Dec 2026. Your estimated GST liability is ₹0.00."
        )

    def test_quiet_earlier_in_the_quarter(self, ws, frozen_today):
        frozen_today.return_value = date(2026, 12, 23)  # 8 days left
        run(ws)
        assert alerts(ws, "gst_quarter_closing") == []

    def test_once_per_quarter(self, ws, frozen_today):
        frozen_today.return_value = date(2026, 12, 25)
        run(ws)
        frozen_today.return_value = date(2026, 12, 28)
        run(ws)
        assert len(BusinessAlert.objects.filter(alert_type="gst_quarter_closing")) == 1


class TestClientsAndEstimates:
    def test_client_not_invoiced_top_5_by_revenue(self, ws, invoice, party):
        for i in range(7):
            invoice(10_000 * (i + 1), on=TODAY - timedelta(days=90), to=party(f"P{i}"))
        invoice(5_000, on=TODAY - timedelta(days=10), to=party("Recent"))

        run(ws)

        names = sorted(a.title.split(" hasn't")[0] for a in alerts(ws, "client_not_invoiced"))
        assert names == ["P2", "P3", "P4", "P5", "P6"]

    def test_estimate_accepted_8_days_ago(self, ws, party):
        estimate = Estimate.objects.create(
            workspace=ws,
            party=party("Client"),
            estimate_number="EST-1",
            estimate_date=TODAY - timedelta(days=10),
            sent_at=datetime(2026, 12, 1, 10, tzinfo=UTC),
            accepted_at=datetime(2026, 12, 3, 10, tzinfo=UTC),
            total_paise=1_000,
        )

        run(ws)

        [alert] = alerts(ws, "estimate_not_converted")
        assert alert.title == "Accepted estimate not yet invoiced — Client"
        assert alert.body == (
            "Estimate EST-1 was accepted on 03 Dec 2026. Convert it to an invoice to get paid."
        )
        assert alert.entity_id == estimate.id


class TestCounts:
    def test_created_and_skipped(self, ws, invoice, spread):
        invoice(due_in=-8)
        invoice(due_in=-40)

        first = run(ws)
        second = run(ws)

        assert (first["created"], first["skipped"]) == (2, 0)
        assert sorted(first["types_generated"]) == ["invoice_overdue_30", "invoice_overdue_7"]
        assert (second["created"], second["skipped"]) == (0, 2)
        assert second["types_generated"] == []

    def test_command_runs_every_workspace(self, ws, invoice, spread, other_user):
        invoice(due_in=-8)
        out = StringIO()
        call_command("generate_alerts", stdout=out)
        assert "Generated 1 new alerts across 2 workspaces" in out.getvalue()

    def test_command_continues_after_one_failure(self, ws, invoice, other_user):
        real = alert_engine.generate_alerts

        def flaky(workspace):
            if workspace.pk == ws.pk:
                raise RuntimeError("boom")
            return real(workspace)

        with (
            mock.patch("services.alert_engine.generate_alerts", side_effect=flaky),
            pytest.raises(Exception, match="Failed for 1 workspace"),
        ):
            call_command("generate_alerts", stdout=StringIO())


# --- API -----------------------------------------------------------------------------------


@pytest.fixture
def member_client(make_user, user):
    workspace = user.profile.workspace
    member = make_user(email="member@example.com", workspace_name="Member's own")
    WorkspaceMembership.objects.create(workspace=workspace, user=member, role="member")
    client = APIClient()
    client.force_login(member)
    assert (
        client.post(
            "/api/workspaces/switch/", {"workspace_id": str(workspace.id)}, format="json"
        ).status_code
        == 200
    )
    return client


def make_alert(ws, severity="info", **fields):
    n = BusinessAlert.objects.count()
    return BusinessAlert.objects.create(
        workspace=ws,
        alert_type=fields.pop("alert_type", "test"),
        severity=severity,
        title=fields.pop("title", f"Alert {n}"),
        body="Body",
        dedupe_key=f"test:{n}",
        **fields,
    )


class TestAlertApi:
    def test_list_undismissed_ordered_by_severity_then_newest(self, auth_client, ws):
        info = make_alert(ws, "info")
        old_critical = make_alert(ws, "critical")
        warning = make_alert(ws, "warning")
        new_critical = make_alert(ws, "critical")
        make_alert(ws, "critical", is_dismissed=True)
        BusinessAlert.objects.filter(pk=old_critical.pk).update(
            created_at=datetime(2026, 1, 1, tzinfo=UTC)
        )

        data = auth_client.get("/api/alerts/").json()["data"]

        assert [a["id"] for a in data] == [
            str(x.id) for x in (new_critical, old_critical, warning, info)
        ]
        assert {"title", "body", "severity", "entity_type", "entity_id", "created_at"} <= set(
            data[0]
        )

    def test_filters(self, auth_client, ws):
        make_alert(ws, "info", entity_type="party")
        crit = make_alert(ws, "critical", entity_type="invoice")

        by_severity = auth_client.get("/api/alerts/?severity=critical").json()["data"]
        by_entity = auth_client.get("/api/alerts/?entity_type=invoice").json()["data"]

        assert [a["id"] for a in by_severity] == [str(crit.id)]
        assert [a["id"] for a in by_entity] == [str(crit.id)]
        assert auth_client.get("/api/alerts/?severity=bad").status_code == 422

    def test_dismiss_then_400(self, auth_client, ws, user):
        alert = make_alert(ws)
        url = f"/api/alerts/{alert.id}/dismiss/"

        first = auth_client.post(url)
        second = auth_client.post(url)

        assert first.status_code == 200
        alert.refresh_from_db()
        assert alert.is_dismissed and alert.dismissed_by == user and alert.dismissed_at
        assert second.status_code == 400
        assert second.json()["error"]["code"] == "already_dismissed"

    def test_dismiss_other_workspace_is_404(self, other_client, ws):
        alert = make_alert(ws)
        assert other_client.post(f"/api/alerts/{alert.id}/dismiss/").status_code == 404
        alert.refresh_from_db()
        assert not alert.is_dismissed

    def test_dismiss_all_by_severity_or_type(self, auth_client, ws):
        make_alert(ws, "warning")
        make_alert(ws, "warning")
        make_alert(ws, "info", alert_type="other")

        res = auth_client.post("/api/alerts/dismiss-all/", {"severity": "warning"}, format="json")
        assert res.json()["data"] == {"dismissed": 2}
        res = auth_client.post("/api/alerts/dismiss-all/", {"alert_type": "other"}, format="json")
        assert res.json()["data"] == {"dismissed": 1}
        assert alerts(ws) == []

    @pytest.mark.parametrize("body", [{}, {"severity": "info", "alert_type": "x"}])
    def test_dismiss_all_needs_exactly_one_filter(self, auth_client, body):
        assert auth_client.post("/api/alerts/dismiss-all/", body, format="json").status_code == 422

    def test_generate_on_demand(self, auth_client, ws, invoice, spread):
        invoice(due_in=-8)
        res = auth_client.post("/api/alerts/generate/")
        assert res.status_code == 200
        assert res.json()["data"]["created"] == 1

    def test_member_can_read_and_dismiss_but_not_generate(self, member_client, ws):
        alert = make_alert(ws)
        assert member_client.get("/api/alerts/").status_code == 200
        assert member_client.post(f"/api/alerts/{alert.id}/dismiss/").status_code == 200
        assert member_client.post("/api/alerts/generate/").status_code == 403

    def test_workspace_isolation(self, other_client, ws):
        make_alert(ws)
        assert other_client.get("/api/alerts/").json()["data"] == []


class TestDashboard:
    def test_top_3_alerts_critical_first_and_generated_once_a_day(
        self, auth_client, ws, invoice, spread
    ):
        invoice(due_in=-8)  # generated on load
        for severity in ("info", "info", "critical"):
            make_alert(ws, severity)

        data = auth_client.get("/api/dashboard/").json()["data"]

        assert "top_alerts" not in data
        assert [a["severity"] for a in data["alerts"]] == ["critical", "warning", "info"]
        assert data["goals"] == []
        assert BusinessAlert.objects.filter(alert_type="invoice_overdue_7").count() == 1

        with mock.patch("services.alert_engine.generate_alerts") as generate:
            auth_client.get("/api/dashboard/")
        generate.assert_not_called()

"""Phase 17C: services/health_score.py, services/client_intelligence.py, their APIs and the
compute_health_score command."""

from datetime import date, timedelta
from io import StringIO
from unittest import mock

import pytest
from django.core.management import call_command

from apps.invoices.models import Invoice
from apps.parties.models import Party
from apps.payments.models import Payment
from apps.workspaces.models import BusinessHealthSnapshot, Workspace
from services import client_intelligence, health_score

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 11)
# The six complete months before TODAY's month, oldest first.
MONTHS = [date(2026, m, 15) for m in range(6, 12)]


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield


@pytest.fixture
def ws(user):
    return user.profile.workspace


@pytest.fixture
def party(ws):
    def _make(name, type_="customer"):
        return Party.objects.create(workspace=ws, type=type_, display_name=name)

    return _make


@pytest.fixture
def invoice(ws, user):
    counter = iter(range(1, 10_000))

    def _make(party, total, on, *, due=None, paid_on=None, direction="incoming", **fields):
        inv = Invoice.objects.create(
            workspace=ws,
            party=party,
            direction=direction,
            invoice_number=f"N-{next(counter):04d}",
            invoice_date=on,
            due_date=due,
            total_paise=total,
            review_status=fields.pop("review_status", "confirmed"),
            created_by=user,
            **fields,
        )
        if paid_on:
            pay(inv, total, paid_on)
        return inv

    return _make


def pay(invoice, amount, on):
    return Payment.objects.create(
        workspace=invoice.workspace,
        invoice=invoice,
        amount_paise=amount,
        payment_date=on,
        method="upi",
    )


def monthly(invoice, customer, amounts):
    """One sent invoice per month in MONTHS (paid on its due date)."""
    for on, amount in zip(MONTHS[-len(amounts) :], amounts, strict=True):
        invoice(customer, amount, on, due=on + timedelta(days=10), paid_on=on + timedelta(days=10))


# --- health score: dimensions ----------------------------------------------------------------


class TestReceivables:
    def test_all_paid_on_time_scores_near_100(self, ws, party, invoice):
        acme = party("Acme")
        for days_ago in (10, 30, 60):
            due = TODAY - timedelta(days=days_ago)
            invoice(
                acme, 100_000, due - timedelta(days=15), due=due, paid_on=due - timedelta(days=2)
            )

        result = health_score.compute_health_score(ws.id)

        assert result["receivables_score"] >= 95
        points = result["score_data"]["receivables"]["data_points"]
        assert points["on_time_percent"] == 100.0
        assert points["overdue_30_count"] == 0

    def test_all_overdue_scores_near_0(self, ws, party, invoice):
        acme = party("Acme")
        for days_ago in (35, 50, 70):
            due = TODAY - timedelta(days=days_ago)
            invoice(acme, 100_000, due - timedelta(days=15), due=due)

        result = health_score.compute_health_score(ws.id)

        assert result["receivables_score"] <= 5
        points = result["score_data"]["receivables"]["data_points"]
        assert points["on_time_percent"] == 0.0
        assert points["overdue_30_count"] == 3
        assert points["penalty"] == 15

    def test_late_payment_is_not_on_time_and_bands_apply(self, ws, party, invoice):
        acme = party("Acme")
        due = TODAY - timedelta(days=20)
        invoice(acme, 80_000, due - timedelta(days=10), due=due, paid_on=due)  # on time
        invoice(acme, 20_000, due - timedelta(days=10), due=due, paid_on=due + timedelta(days=1))

        result = health_score.compute_health_score(ws.id)

        points = result["score_data"]["receivables"]["data_points"]
        assert points["on_time_percent"] == 80.0
        assert 70 <= result["receivables_score"] <= 89

    def test_penalty_capped_at_20(self, ws, party, invoice):
        acme = party("Acme")
        for i in range(6):
            due = TODAY - timedelta(days=100 + i)  # outside the 90-day window: penalty only
            invoice(acme, 10_000, due - timedelta(days=10), due=due)
        due = TODAY - timedelta(days=5)
        invoice(acme, 100_000, due - timedelta(days=10), due=due, paid_on=due)

        points = health_score.compute_health_score(ws.id)["score_data"]["receivables"]
        assert points["data_points"]["penalty"] == 20
        assert points["score"] == 80

    def test_nothing_due_is_neutral(self, ws):
        assert health_score.compute_health_score(ws.id)["receivables_score"] == 50


class TestTimelinessBands:
    @pytest.mark.parametrize(
        ("percent", "low", "high"),
        [(100, 100, 100), (90, 90, 90), (80, 70, 89), (60, 40, 69), (25, 0, 39), (0, 0, 0)],
    )
    def test_bands(self, percent, low, high):
        assert low <= health_score.timeliness_score(percent) <= high


class TestDiversification:
    def test_single_client_scores_10(self, ws, party, invoice):
        monthly(invoice, party("Only Co"), [100_000] * 6)

        result = health_score.compute_health_score(ws.id)

        assert result["client_diversification_score"] == 10

    @pytest.mark.parametrize(
        ("share", "score"),
        [(10, 100), (25, 80), (35, 65), (45, 50), (55, 35), (65, 20), (90, 5)],
    )
    def test_bands(self, share, score):
        assert health_score.diversification_score(share) == score

    def test_top_client_share(self, ws, party, invoice):
        on = TODAY - timedelta(days=30)
        invoice(party("Big"), 600_000, on)
        invoice(party("Small"), 400_000, on)

        result = health_score.compute_health_score(ws.id)

        points = result["score_data"]["client_diversification"]["data_points"]
        assert points["top_share_percent"] == 60.0
        assert result["client_diversification_score"] == 20  # 60-70% band
        assert any("concentrated" in i and "Big" in i for i in result["insights"])


class TestRevenueStabilityAndGrowth:
    def test_flat_revenue_is_stable_and_flat(self, ws, party, invoice):
        monthly(invoice, party("Acme"), [200_000] * 6)

        result = health_score.compute_health_score(ws.id)

        assert result["revenue_stability_score"] == 100
        assert 40 <= result["growth_trajectory_score"] <= 55

    def test_growing_15_percent_a_month(self, ws, party, invoice):
        monthly(invoice, party("Acme"), [round(100_000 * 1.15**k) for k in range(6)])

        result = health_score.compute_health_score(ws.id)

        assert 90 <= result["growth_trajectory_score"] <= 100
        assert abs(result["growth_trajectory_score"] - 95) <= 5

    def test_declining_revenue(self, ws, party, invoice):
        monthly(invoice, party("Acme"), [600_000, 500_000, 400_000, 300_000, 200_000, 100_000])

        result = health_score.compute_health_score(ws.id)

        assert result["growth_trajectory_score"] < 40
        assert any("declining" in i for i in result["insights"])

    def test_fewer_than_3_months_is_neutral(self, ws, party, invoice):
        monthly(invoice, party("Acme"), [100_000, 300_000])

        result = health_score.compute_health_score(ws.id)

        assert result["revenue_stability_score"] == 50
        assert result["growth_trajectory_score"] == 50

    def test_current_partial_month_is_ignored(self, ws, party, invoice):
        monthly(invoice, party("Acme"), [200_000] * 6)
        invoice(party("Other"), 5_000_000, TODAY)  # this month: not a complete month

        assert health_score.compute_health_score(ws.id)["revenue_stability_score"] == 100


class TestPaymentBehaviour:
    def test_measures_how_we_pay_suppliers(self, ws, party, invoice):
        vendor = party("Vendor", "supplier")
        due = TODAY - timedelta(days=20)
        invoice(
            vendor, 50_000, due - timedelta(days=10), due=due, paid_on=due, direction="outgoing"
        )
        invoice(vendor, 50_000, due - timedelta(days=10), due=due, direction="outgoing")

        result = health_score.compute_health_score(ws.id)

        points = result["score_data"]["payment_behaviour"]["data_points"]
        assert points["on_time_percent"] == 50.0
        assert result["payment_behaviour_score"] == 40
        assert result["receivables_score"] == 50  # no sent invoices due


class TestOverall:
    def test_overall_is_weighted_average(self, ws, party, invoice):
        monthly(invoice, party("Acme"), [100_000, 150_000, 90_000, 200_000, 120_000, 170_000])
        invoice(party("Beta"), 80_000, TODAY - timedelta(days=50), due=TODAY - timedelta(days=40))

        r = health_score.compute_health_score(ws.id)

        expected = round(
            r["receivables_score"] * 0.30
            + r["revenue_stability_score"] * 0.20
            + r["client_diversification_score"] * 0.20
            + r["payment_behaviour_score"] * 0.15
            + r["growth_trajectory_score"] * 0.15
        )
        assert r["overall_score"] == expected
        assert r["grade"] == health_score.grade(expected)
        assert 3 <= len(r["insights"]) <= 5
        assert set(r["score_data"]) == set(health_score.WEIGHTS)
        for dim in r["score_data"].values():
            assert {"score", "reason", "data_points"} <= set(dim)

    @pytest.mark.parametrize(
        ("score", "grade"),
        [(100, "A"), (80, "A"), (79, "B"), (60, "B"), (59, "C"), (40, "C"), (39, "D"), (0, "D")],
    )
    def test_grades(self, score, grade):
        assert health_score.grade(score) == grade

    def test_excludes_pending_archived_and_other_workspaces(self, ws, party, invoice, other_user):
        acme = party("Acme")
        due = TODAY - timedelta(days=40)
        invoice(acme, 100_000, due - timedelta(days=5), due=due, review_status="pending_review")
        invoice(acme, 100_000, due - timedelta(days=5), due=due, is_archived=True)
        other_ws = other_user.profile.workspace
        Invoice.objects.create(
            workspace=other_ws,
            party=Party.objects.create(workspace=other_ws, type="customer", display_name="X"),
            direction="incoming",
            invoice_number="X-1",
            invoice_date=due - timedelta(days=5),
            due_date=due,
            total_paise=100_000,
            review_status="confirmed",
            created_by=other_user,
        )

        result = health_score.compute_health_score(ws.id)

        assert result["score_data"]["receivables"]["data_points"]["invoice_count"] == 0
        assert result["score_data"]["receivables"]["data_points"]["overdue_30_count"] == 0


class TestSnapshots:
    def test_save_upserts_per_day(self, ws, party, invoice):
        monthly(invoice, party("Acme"), [100_000] * 6)

        first = health_score.save_health_snapshot(ws.id)
        second = health_score.save_health_snapshot(ws.id)

        assert first.pk == second.pk
        assert BusinessHealthSnapshot.objects.filter(workspace=ws).count() == 1
        assert second.snapshot_date == TODAY
        assert second.overall_score == health_score.compute_health_score(ws.id)["overall_score"]
        assert "receivables" in second.score_data

    def test_command_runs_for_every_workspace(self, ws, other_user):
        out = StringIO()
        call_command("compute_health_score", stdout=out)

        assert "Computed health score for 2 workspaces" in out.getvalue()
        assert BusinessHealthSnapshot.objects.count() == 2

    def test_command_continues_after_one_failure(self, ws, other_user):
        real = health_score.save_health_snapshot
        failing = ws.pk

        def flaky(workspace):
            if workspace.pk == failing:
                raise RuntimeError("boom")
            return real(workspace)

        out = StringIO()
        with (
            mock.patch(
                "apps.workspaces.management.commands.compute_health_score.save_health_snapshot",
                side_effect=flaky,
            ),
            pytest.raises(Exception, match="Failed for 1 workspace"),
        ):
            call_command("compute_health_score", stdout=out)

        assert "Computed health score for 1 workspaces" in out.getvalue()
        assert list(BusinessHealthSnapshot.objects.values_list("workspace", flat=True)) == [
            other_user.profile.workspace.pk
        ]


# --- client intelligence ---------------------------------------------------------------------


@pytest.fixture
def spread(party, invoice):
    """Three other customers so nobody is "concentrated" (> 40% of revenue)."""
    for name in ("Filler A", "Filler B", "Filler C"):
        on = TODAY - timedelta(days=20)
        invoice(
            party(name), 300_000, on, due=on + timedelta(days=5), paid_on=on + timedelta(days=5)
        )


class TestPartyProfile:
    def test_paid_on_time_has_no_flags(self, ws, party, invoice, spread):
        acme = party("Acme")
        for days_ago, total in ((100, 100_000), (60, 50_000)):
            on = TODAY - timedelta(days=days_ago)
            invoice(acme, total, on, due=on + timedelta(days=30), paid_on=on + timedelta(days=10))

        profile = client_intelligence.party_financial_profile(ws.id, acme.id)

        c = profile["as_customer"]
        assert c["risk_flags"] == []
        assert c["avg_days_to_pay"] == 10.0
        assert c["lifetime_revenue_paise"] == 150_000
        assert c["invoice_count"] == 2
        assert c["avg_invoice_value_paise"] == 75_000
        assert c["overdue_incident_count"] == 0
        assert c["last_invoice_date"] == (TODAY - timedelta(days=60)).isoformat()
        assert c["last_payment_date"] == (TODAY - timedelta(days=50)).isoformat()
        assert c["outstanding_paise"] == 0
        assert len(c["monthly_invoiced"]) == 6

    def test_churned_after_200_days(self, ws, party, invoice, spread):
        old = party("Old Co")
        on = TODAY - timedelta(days=200)
        invoice(old, 10_000, on, due=on + timedelta(days=10), paid_on=on + timedelta(days=5))

        flags = client_intelligence.party_financial_profile(ws.id, old.id)["as_customer"][
            "risk_flags"
        ]

        assert "churned" in flags

    def test_concentrated_at_60_percent(self, ws, party, invoice):
        big, small = party("Big"), party("Small")
        on = TODAY - timedelta(days=30)
        invoice(big, 600_000, on, due=on + timedelta(days=5), paid_on=on + timedelta(days=5))
        invoice(small, 400_000, on, due=on + timedelta(days=5), paid_on=on + timedelta(days=5))

        def flags(p):
            return client_intelligence.party_financial_profile(ws.id, p.id)["as_customer"][
                "risk_flags"
            ]

        assert flags(big) == ["concentrated"]
        assert flags(small) == []  # exactly 40% is not more than 40%

    def test_slow_payer(self, ws, party, invoice, spread):
        slow = party("Slow")
        on = TODAY - timedelta(days=120)
        invoice(slow, 10_000, on, due=on + timedelta(days=30), paid_on=on + timedelta(days=50))
        invoice(slow, 10_000, on, due=on + timedelta(days=30), paid_on=on + timedelta(days=60))

        c = client_intelligence.party_financial_profile(ws.id, slow.id)["as_customer"]

        assert c["avg_days_to_pay"] == 55.0
        assert c["overdue_incident_count"] == 2
        assert "slow_payer" in c["risk_flags"]

    def test_high_risk_overdue_and_never_paid(self, ws, party, invoice, spread):
        risky = party("Risky")
        on = TODAY - timedelta(days=60)
        invoice(risky, 40_000, on, due=on + timedelta(days=15))  # 45 days overdue

        c = client_intelligence.party_financial_profile(ws.id, risky.id)["as_customer"]

        assert c["overdue_paise"] == 40_000
        assert c["outstanding_paise"] == 40_000
        assert {"high_risk_overdue", "never_paid"} <= set(c["risk_flags"])

    def test_recently_overdue_is_not_high_risk(self, ws, party, invoice, spread):
        p = party("Recent")
        on = TODAY - timedelta(days=20)
        inv = invoice(p, 40_000, on, due=on + timedelta(days=10))
        pay(inv, 10_000, on)

        c = client_intelligence.party_financial_profile(ws.id, p.id)["as_customer"]

        assert c["overdue_paise"] == 30_000
        assert c["risk_flags"] == []

    def test_vendor_section_from_received_invoices(self, ws, party, invoice):
        both = party("Both Ways", "both")
        on = TODAY - timedelta(days=40)
        invoice(
            both,
            30_000,
            on,
            due=on + timedelta(days=20),
            paid_on=on + timedelta(days=14),
            direction="outgoing",
        )
        invoice(
            both, 70_000, on + timedelta(days=10), due=on + timedelta(days=30), direction="outgoing"
        )
        invoice(both, 5_000, on, due=on + timedelta(days=10), paid_on=on + timedelta(days=3))

        profile = client_intelligence.party_financial_profile(ws.id, both.id)

        v = profile["as_vendor"]
        assert v == {
            "lifetime_spend_paise": 100_000,
            "invoice_count": 2,
            "avg_invoice_value_paise": 50_000,
            "avg_days_we_pay": 14.0,
            "last_invoice_date": (on + timedelta(days=10)).isoformat(),
            "outstanding_paise": 70_000,
        }
        assert profile["as_customer"]["lifetime_revenue_paise"] == 5_000
        assert profile["as_customer"]["avg_days_to_pay"] == 3.0

    def test_party_with_no_invoices(self, ws, party):
        p = party("Nobody")
        profile = client_intelligence.party_financial_profile(ws.id, p.id)
        assert profile["as_customer"]["invoice_count"] == 0
        assert profile["as_customer"]["avg_days_to_pay"] is None
        assert profile["as_customer"]["risk_flags"] == []
        assert profile["as_vendor"]["avg_days_we_pay"] is None


class TestRankings:
    def test_churned_excludes_recent_parties(self, ws, party, invoice):
        gone, back = party("Gone"), party("Back")
        old = TODAY - timedelta(days=250)
        invoice(gone, 100_000, old, due=old, paid_on=old)
        invoice(back, 100_000, old, due=old, paid_on=old)
        invoice(back, 10_000, TODAY - timedelta(days=100), due=TODAY, paid_on=TODAY)

        churned = client_intelligence.client_rankings(ws.id)["churned"]

        assert [c["party_name"] for c in churned] == ["Gone"]
        assert churned[0]["last_invoice_date"] == old.isoformat()
        assert churned[0]["lifetime_revenue_paise"] == 100_000

    def test_at_risk_sorted_by_overdue_desc(self, ws, party, invoice, spread):
        on = TODAY - timedelta(days=80)
        for name, total in (("Mid", 50_000), ("Top", 90_000), ("Low", 20_000)):
            invoice(party(name), total, on, due=on + timedelta(days=10))

        at_risk = client_intelligence.client_rankings(ws.id)["at_risk"]

        assert [r["party_name"] for r in at_risk] == ["Top", "Mid", "Low"]
        assert [r["overdue_paise"] for r in at_risk] == [90_000, 50_000, 20_000]

    def test_by_revenue_reliable_and_new(self, ws, party, invoice):
        fast, slow, fresh = party("Fast"), party("Slow"), party("Fresh")
        on = TODAY - timedelta(days=90)
        invoice(fast, 100_000, on, due=on + timedelta(days=30), paid_on=on + timedelta(days=5))
        invoice(slow, 300_000, on, due=on + timedelta(days=30), paid_on=on + timedelta(days=40))
        invoice(fresh, 20_000, TODAY.replace(day=3))
        invoice(fresh, 30_000, TODAY.replace(day=5))

        r = client_intelligence.client_rankings(ws.id)

        assert [x["party_name"] for x in r["by_revenue"]] == ["Slow", "Fast", "Fresh"]
        assert [x["party_name"] for x in r["most_reliable"]] == ["Fast", "Slow"]
        assert r["most_reliable"][0]["fast_payer"] is True
        assert r["most_reliable"][1]["fast_payer"] is False
        assert r["new_this_month"] == [
            {
                "party_id": str(fresh.id),
                "party_name": "Fresh",
                "first_invoice_date": TODAY.replace(day=3).isoformat(),
                "total_paise": 50_000,
            }
        ]

    def test_by_revenue_top_10(self, ws, party, invoice):
        for i in range(12):
            invoice(party(f"P{i:02d}"), 1_000 * (i + 1), TODAY - timedelta(days=10))
        assert len(client_intelligence.client_rankings(ws.id)["by_revenue"]) == 10

    def test_vendor_only_parties_are_not_ranked(self, ws, party, invoice):
        invoice(
            party("Supplier", "supplier"), 50_000, TODAY - timedelta(days=10), direction="outgoing"
        )
        assert client_intelligence.client_rankings(ws.id)["by_revenue"] == []


# --- API -------------------------------------------------------------------------------------


class TestApi:
    def test_health_score_endpoint(self, auth_client, ws):
        BusinessHealthSnapshot.objects.create(
            workspace=ws,
            snapshot_date=TODAY - timedelta(days=7),
            overall_score=72,
            receivables_score=70,
            revenue_stability_score=70,
            client_diversification_score=70,
            payment_behaviour_score=70,
            growth_trajectory_score=70,
            score_data={},
        )

        res = auth_client.get("/api/reports/health-score/")

        assert res.status_code == 200
        data = res.json()["data"]
        assert 0 <= data["current"]["overall_score"] <= 100
        assert data["current"]["grade"] in "ABCD"
        assert data["history"] == [
            {"date": (TODAY - timedelta(days=7)).isoformat(), "overall_score": 72, "grade": "B"}
        ]

    def test_history_is_last_12_oldest_first(self, auth_client, ws):
        for week in range(14):
            BusinessHealthSnapshot.objects.create(
                workspace=ws,
                snapshot_date=TODAY - timedelta(days=7 * week),
                overall_score=week,
                receivables_score=0,
                revenue_stability_score=0,
                client_diversification_score=0,
                payment_behaviour_score=0,
                growth_trajectory_score=0,
                score_data={},
            )

        history = auth_client.get("/api/reports/health-score/").json()["data"]["history"]

        assert len(history) == 12
        assert [h["overall_score"] for h in history] == list(range(11, -1, -1))

    def test_client_rankings_endpoint(self, auth_client, party, invoice):
        invoice(party("Acme"), 10_000, TODAY - timedelta(days=3))
        res = auth_client.get("/api/reports/client-rankings/")
        assert res.status_code == 200
        assert set(res.json()["data"]) >= {
            "by_revenue",
            "most_reliable",
            "at_risk",
            "churned",
            "new_this_month",
        }

    def test_financial_profile_endpoint(self, auth_client, party, invoice):
        acme = party("Acme")
        invoice(acme, 10_000, TODAY - timedelta(days=3))
        res = auth_client.get(f"/api/parties/{acme.id}/financial-profile/")
        assert res.status_code == 200
        assert res.json()["data"]["as_customer"]["lifetime_revenue_paise"] == 10_000

    def test_financial_profile_other_workspace_is_403(self, other_client, party):
        acme = party("Acme")
        assert other_client.get(f"/api/parties/{acme.id}/financial-profile/").status_code == 403

    def test_requires_login(self, api_client):
        assert api_client.get("/api/reports/health-score/").status_code in (401, 403)
        assert api_client.get("/api/reports/client-rankings/").status_code in (401, 403)

    def test_workspace_isolation(self, other_client, party, invoice):
        invoice(party("Acme"), 10_000, TODAY - timedelta(days=3))
        data = other_client.get("/api/reports/client-rankings/").json()["data"]
        assert data["by_revenue"] == []
        assert Workspace.objects.count() == 2

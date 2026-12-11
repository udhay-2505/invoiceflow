"""Business health score (Phase 17C): five 0-100 dimensions, weighted into one 0-100 score.

All inputs come from services/analytics.py (no ORM queries here, except saving snapshots).

- Receivables (30%): % of the value of sent invoices due in the last 90 days that was paid
  on or before its due date, minus 5 per sent invoice now 30+ days overdue (max −20).
- Revenue stability (20%): 100 − coefficient of variation × 100, over complete months.
- Client diversification (20%): the top customer's share of the last 12 months' revenue.
- Payment behaviour (15%): as receivables, for received invoices (how well we pay), no penalty.
- Growth trajectory (15%): least-squares slope of monthly revenue, as % of the mean.

Revenue months are the last 6 *complete* calendar months (the current, partial month would
always look like a drop), counted from the first month with revenue. With fewer than 3 such
months stability and growth are a neutral 50. A dimension with no data at all (nothing due,
no revenue) is also a neutral 50.
"""

from __future__ import annotations

import statistics
from datetime import date, timedelta

from django.db import transaction

from apps.invoices.services import workspace_today
from apps.workspaces.models import BusinessHealthSnapshot
from services.analytics import (
    RECEIVED,
    SENT,
    customer_count,
    monthly_revenue_trend,
    on_time_collection,
    resolve_workspace,
    revenue_by_party,
)

WEIGHTS = {
    "receivables": 0.30,
    "revenue_stability": 0.20,
    "client_diversification": 0.20,
    "payment_behaviour": 0.15,
    "growth_trajectory": 0.15,
}
NEUTRAL = 50
TIMELINESS_DAYS = 90
REVENUE_MONTHS = 6
MIN_MONTHS = 3
OVERDUE_PENALTY = 5
MAX_OVERDUE_PENALTY = 20
# (top client's share of revenue below this %, score)
DIVERSIFICATION_BANDS = ((20, 100), (30, 80), (40, 65), (50, 50), (60, 35), (70, 20))
DIVERSIFICATION_FLOOR = 5
SINGLE_CLIENT_SCORE = 10


def clamp(value: float, low: float = 0, high: float = 100) -> float:
    return max(low, min(high, value))


def _scale(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
    """Linear map of x in [x0, x1] onto [y0, y1]."""
    return y0 + (clamp(x, x0, x1) - x0) * (y1 - y0) / (x1 - x0)


def grade(score: int) -> str:
    if score >= 80:
        return "A"
    if score >= 60:
        return "B"
    if score >= 40:
        return "C"
    return "D"


def timeliness_score(on_time_percent: float) -> float:
    """90-100% on time → 90-100; 75-89 → 70-89; 50-74 → 40-69; below 50 → 0-39."""
    p = on_time_percent
    if p >= 90:
        return _scale(p, 90, 100, 90, 100)
    if p >= 75:
        return _scale(p, 75, 90, 70, 89)
    if p >= 50:
        return _scale(p, 50, 75, 40, 69)
    return _scale(p, 0, 50, 0, 39)


def growth_score(growth_percent: float) -> float:
    """Average monthly growth (regression slope ÷ mean, %) → score.
    > 10% → 90-100 (100 at 20%); 5-10% → 70-89; 2-5% → 55-69; ±2% (flat) → 40-55;
    declining below −2% → 39 down to 0 at −20%."""
    g = growth_percent
    if g > 10:
        return _scale(g, 10, 20, 90, 100)
    if g > 5:
        return _scale(g, 5, 10, 70, 89)
    if g > 2:
        return _scale(g, 2, 5, 55, 69)
    if g >= -2:
        return _scale(g, -2, 2, 40, 55)
    return _scale(g, -20, -2, 0, 39)


def diversification_score(top_share_percent: float) -> int:
    for limit, score in DIVERSIFICATION_BANDS:
        if top_share_percent < limit:
            return score
    return DIVERSIFICATION_FLOOR


def _slope(values: list[int]) -> float:
    n = len(values)
    mean_x = (n - 1) / 2
    mean_y = sum(values) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in enumerate(values))
    den = sum((x - mean_x) ** 2 for x in range(n))
    return num / den


def _revenue_months(workspace, as_of: date) -> list[dict]:
    """Last REVENUE_MONTHS complete months, from the first one with revenue."""
    months = monthly_revenue_trend(workspace, REVENUE_MONTHS + 1, as_of=as_of)[:-1]
    while months and not months[0]["revenue_paise"]:
        months.pop(0)
    return [{"month": m["month_label"], "revenue_paise": m["revenue_paise"]} for m in months]


def _timeliness(workspace, direction: str, as_of: date, *, penalise: bool) -> dict:
    data = on_time_collection(workspace, direction, as_of - timedelta(days=TIMELINESS_DAYS), as_of)
    who = "customers" if direction == SENT else "you"
    if not data["invoice_count"]:
        score = NEUTRAL
        kind = "sent" if direction == SENT else "received"
        reason = f"No {kind} invoices fell due in the last 90 days."
        penalty = 0
    else:
        base = timeliness_score(data["on_time_percent"])
        penalty = (
            min(MAX_OVERDUE_PENALTY, OVERDUE_PENALTY * data["overdue_30_count"]) if penalise else 0
        )
        score = clamp(base - penalty)
        reason = (
            f"{data['on_time_percent']:g}% of invoice value due in the last 90 days "
            f"was paid on time by {who}."
        )
        if penalty:
            reason += f" −{penalty} for {data['overdue_30_count']} invoice(s) 30+ days overdue."
    return {"score": round(score), "reason": reason, "data_points": {**data, "penalty": penalty}}


def _stability(months: list[dict]) -> dict:
    values = [m["revenue_paise"] for m in months]
    if len(values) < MIN_MONTHS:
        return {
            "score": NEUTRAL,
            "reason": f"Needs {MIN_MONTHS} complete months of revenue (have {len(values)}).",
            "data_points": {"months": months, "coefficient_of_variation": None},
        }
    mean = statistics.fmean(values)
    cov = statistics.pstdev(values) / mean if mean else 0.0
    score = round(clamp(100 - cov * 100))
    return {
        "score": score,
        "reason": f"Monthly revenue varies by {cov * 100:.0f}% around its average.",
        "data_points": {"months": months, "coefficient_of_variation": round(cov, 4)},
    }


def _growth(months: list[dict]) -> dict:
    values = [m["revenue_paise"] for m in months]
    if len(values) < MIN_MONTHS:
        return {
            "score": NEUTRAL,
            "reason": f"Needs {MIN_MONTHS} complete months of revenue (have {len(values)}).",
            "data_points": {"months": months, "monthly_growth_percent": None},
        }
    mean = statistics.fmean(values)
    growth = _slope(values) / mean * 100 if mean else 0.0
    direction = "growing" if growth > 2 else "declining" if growth < -2 else "flat"
    return {
        "score": round(growth_score(growth)),
        "reason": f"Revenue is {direction}: about {growth:+.1f}% a month.",
        "data_points": {"months": months, "monthly_growth_percent": round(growth, 2)},
    }


def _diversification(workspace, as_of: date) -> dict:
    parties = revenue_by_party(workspace, as_of - timedelta(days=365), as_of)
    total = sum(p["revenue_paise"] for p in parties)
    ever = customer_count(workspace)
    points = {"customer_count_ever": ever, "total_revenue_paise": total, "top_clients": parties[:5]}
    if ever == 1:
        name = parties[0]["party_name"] if parties else "One customer"
        return {
            "score": SINGLE_CLIENT_SCORE,
            "reason": f"{name} is your only customer.",
            "data_points": {**points, "top_share_percent": 100.0 if total else None},
        }
    if not total:
        return {
            "score": NEUTRAL,
            "reason": "No revenue in the last 12 months.",
            "data_points": {**points, "top_share_percent": None},
        }
    top = parties[0]
    share = round(top["revenue_paise"] * 100 / total, 1)
    return {
        "score": diversification_score(share),
        "reason": (
            f"Your largest customer, {top['party_name']}, is {share:g}% of revenue "
            "(last 12 months)."
        ),
        "data_points": {**points, "top_share_percent": share, "top_client": top["party_name"]},
    }


def _insights(dims: dict) -> list[dict]:
    """3-5 plain-English observations, worst first. level: good / warning / critical."""
    found = []
    rec = dims["receivables"]
    if rec["data_points"]["invoice_count"]:
        pct = rec["data_points"]["on_time_percent"]
        overdue = rec["data_points"]["overdue_30_count"]
        if overdue:
            found.append(
                (
                    "critical",
                    f"{overdue} invoice{'s are' if overdue > 1 else ' is'} "
                    "more than 30 days overdue. "
                    "Chase them first.",
                )
            )
        if pct >= 90:
            found.append(("good", f"Your receivables are strong: {pct:g}% collected on time."))
        elif pct >= 50:
            found.append(("warning", f"Only {pct:g}% of invoice value was collected on time."))
        else:
            found.append(
                (
                    "critical",
                    f"Most payments arrive late: only {pct:g}% collected on time, "
                    "so money is overdue.",
                )
            )

    div = dims["client_diversification"]["data_points"]
    share = div.get("top_share_percent")
    if share is not None and share >= 40:
        top = div.get("top_client") or (
            div["top_clients"][0]["party_name"] if div["top_clients"] else "One client"
        )
        found.append(
            (
                "critical",
                f"Revenue is concentrated: {top} is {share:g}% of your income. "
                "Consider diversifying.",
            )
        )
    elif share is not None and div["customer_count_ever"] > 1:
        found.append(
            ("good", f"Revenue is well spread: no customer is more than {share:g}% of income.")
        )

    growth = dims["growth_trajectory"]["data_points"]["monthly_growth_percent"]
    if growth is not None:
        if growth < -2:
            found.append(
                (
                    "critical",
                    f"Revenue is declining, about {growth:.1f}% a month over recent months.",
                )
            )
        elif growth > 2:
            found.append(("good", f"Revenue is growing about {growth:.1f}% a month."))
        else:
            found.append(("warning", "Revenue has been flat over recent months."))

    cov = dims["revenue_stability"]["data_points"]["coefficient_of_variation"]
    if cov is not None and cov > 0.5:
        found.append(("warning", "Monthly revenue is uneven, which makes cash harder to plan."))
    elif cov is not None and cov <= 0.2:
        found.append(("good", "Monthly revenue is steady."))

    pay = dims["payment_behaviour"]["data_points"]
    if pay["invoice_count"]:
        if pay["on_time_percent"] >= 90:
            found.append(
                ("good", f"You pay suppliers on time ({pay['on_time_percent']:g}% of bill value).")
            )
        else:
            found.append(
                ("warning", f"You paid only {pay['on_time_percent']:g}% of supplier bills on time.")
            )

    if len(found) < 3:
        found.append(("warning", "Add more invoices and record payments to sharpen this score."))
    order = {"critical": 0, "warning": 1, "good": 2}
    found.sort(key=lambda item: order[item[0]])
    return [{"level": level, "text": text} for level, text in found[:5]]


def compute_health_score(workspace_id, as_of: date | None = None) -> dict:
    workspace = resolve_workspace(workspace_id)
    as_of = as_of or workspace_today(workspace)
    months = _revenue_months(workspace, as_of)
    dims = {
        "receivables": _timeliness(workspace, SENT, as_of, penalise=True),
        "revenue_stability": _stability(months),
        "client_diversification": _diversification(workspace, as_of),
        "payment_behaviour": _timeliness(workspace, RECEIVED, as_of, penalise=False),
        "growth_trajectory": _growth(months),
    }
    overall = round(sum(dims[name]["score"] * weight for name, weight in WEIGHTS.items()))
    insights = _insights(dims)
    return {
        "as_of": as_of.isoformat(),
        "overall_score": overall,
        "grade": grade(overall),
        "receivables_score": dims["receivables"]["score"],
        "revenue_stability_score": dims["revenue_stability"]["score"],
        "client_diversification_score": dims["client_diversification"]["score"],
        "payment_behaviour_score": dims["payment_behaviour"]["score"],
        "growth_trajectory_score": dims["growth_trajectory"]["score"],
        "weights": WEIGHTS,
        "insights": [i["text"] for i in insights],
        "insight_details": insights,
        "score_data": dims,
    }


def save_health_snapshot(workspace_id) -> BusinessHealthSnapshot:
    """Compute today's score and upsert it on (workspace, date)."""
    workspace = resolve_workspace(workspace_id)
    result = compute_health_score(workspace)
    with transaction.atomic():
        snapshot, _ = BusinessHealthSnapshot.objects.update_or_create(
            workspace=workspace,
            snapshot_date=date.fromisoformat(result["as_of"]),
            defaults={
                "overall_score": result["overall_score"],
                "receivables_score": result["receivables_score"],
                "revenue_stability_score": result["revenue_stability_score"],
                "client_diversification_score": result["client_diversification_score"],
                "payment_behaviour_score": result["payment_behaviour_score"],
                "growth_trajectory_score": result["growth_trajectory_score"],
                "score_data": {**result["score_data"], "insights": result["insight_details"]},
            },
        )
    return snapshot


def health_history(workspace_id, limit: int = 12) -> list[dict]:
    """The latest `limit` snapshots, oldest first."""
    workspace = resolve_workspace(workspace_id)
    rows = BusinessHealthSnapshot.objects.filter(workspace=workspace).order_by("-snapshot_date")[
        :limit
    ]
    return [
        {
            "date": r.snapshot_date.isoformat(),
            "overall_score": r.overall_score,
            "grade": grade(r.overall_score),
        }
        for r in reversed(list(rows))
    ]

"""Financial brief for the AI Business Consultant (Phase 17E).

`build_financial_context` turns the workspace's numbers into a compact plain-text brief
(kept well under ~1,500 tokens) that services/ai_consultant.py puts in the model's system
prompt. It's built only from the existing engines (analytics, client intelligence, cash
flow, health score, alerts, goals): no ORM queries of its own. Amounts are whole rupees
in Indian grouping (₹1,50,000). Missing data is stated as missing, never shown as ₹0.

It's rebuilt on every chat message (no caching), so answers follow the latest data.
"""

from __future__ import annotations

from datetime import date, timedelta

from apps.invoices.services import workspace_today
from services import alert_engine, analytics, cashflow, client_intelligence, goals, health_score
from services.analytics import SENT
from utils.money import format_inr

OVERDUE_BUCKETS_30_PLUS = ("31_60", "61_90", "90_plus")
FOLLOW_UP_OVERDUE_PAISE = 50_000_00  # ₹50,000
REVENUE_DROP_QUESTION_PERCENT = 15
WEAK_HEALTH_SCORE = 50
CHURN_DAYS = 60
MAX_LISTED = 3

GENERAL_QUESTION = "How is my business doing overall?"
DEFAULT_QUESTIONS = (
    "What should I focus on this week?",
    "Who are my best clients?",
    "What does my cash flow look like?",
    "How can I get paid faster?",
)

DIMENSION_LABELS = {
    "receivables": "Receivables (collecting on time)",
    "revenue_stability": "Revenue stability",
    "client_diversification": "Client diversification",
    "payment_behaviour": "Paying suppliers on time",
    "growth_trajectory": "Revenue growth",
}


def inr(paise: int) -> str:
    """Whole rupees, Indian grouping: 15000050 → "₹1,50,001"."""
    rupees = round(paise / 100)
    return format_inr(rupees * 100)[:-3]


def _day(d: date | str) -> str:
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return d.strftime("%d %b %Y")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# --- sections --------------------------------------------------------------------------------


def _revenue(ws, today: date, kpis: dict, has_sales: bool) -> list[str]:
    lines = ["REVENUE"]
    if not has_sales:
        return [*lines, "- No sales invoices recorded yet, so there is no revenue history."]
    month = today.strftime("%B")
    this, last = kpis["revenue_this_month_paise"], kpis["revenue_last_month_paise"]
    change = kpis["revenue_change_percent"]
    if change is None:
        versus = "no sales invoices last month to compare with"
    else:
        arrow = "↑" if change >= 0 else "↓"
        versus = f"{arrow} {abs(change):.0f}% vs last month {inr(last)}"
    lines.append(f"- This month ({month}, so far): {inr(this)} ({versus})")
    mtd = analytics.month_to_date_revenue(ws, today)
    if mtd["change_percent"] is not None:
        lines.append(
            f"- Same days comparison: {inr(mtd['this_month_paise'])} this month to date vs "
            f"{inr(mtd['last_month_paise'])} last month to the same day"
        )
    fy_start, _ = analytics.current_fiscal_year(today)
    fy_total = analytics.revenue_summary(ws, fy_start, today)["total_paise"]
    lines.append(
        f"- This fiscal year (Apr {fy_start.year}–{today.strftime('%b %Y')}): {inr(fy_total)}"
    )
    trend = analytics.monthly_revenue_trend(ws, 12, as_of=today)
    while trend and not trend[0]["revenue_paise"]:
        trend.pop(0)  # months before the first sale say nothing
    if trend:
        compact = " → ".join(f"{m['month_label'][:3]} {inr(m['revenue_paise'])}" for m in trend)
        lines.append(f"- Monthly trend (invoiced): {compact}")
    return lines


def _receivables(ws, today: date, kpis: dict, has_sales: bool) -> list[str]:
    lines = ["RECEIVABLES"]
    if not has_sales:
        return [*lines, "- No sales invoices yet, so nothing is owed to the business."]
    count = kpis["outstanding_receivables_count"]
    if not count:
        lines.append("- Nothing outstanding: every sales invoice is paid.")
    else:
        lines.append(
            f"- Outstanding: {inr(kpis['outstanding_receivables_paise'])} across "
            f"{_plural(count, 'invoice')}"
        )
    buckets = {b["key"]: b for b in analytics.receivables_aging(ws, today)}
    old = [buckets[k] for k in OVERDUE_BUCKETS_30_PLUS]
    old_total = sum(b["total_paise"] for b in old)
    old_count = sum(b["count"] for b in old)
    if old_count:
        lines.append(f"- Overdue 30+ days: {inr(old_total)} — {_plural(old_count, 'invoice')}")
        invoices = [
            inv
            for key in OVERDUE_BUCKETS_30_PLUS
            for inv in analytics.aging_invoices(ws, SENT, today, key, limit=MAX_LISTED)
        ]
        invoices.sort(key=lambda i: -i["outstanding_paise"])
        for inv in invoices[:MAX_LISTED]:
            lines.append(
                f"  - {inv['party_name'] or 'Unknown party'}: {inr(inv['outstanding_paise'])} "
                f"(invoice {inv['invoice_number'] or 'without number'}, "
                f"{inv['days_overdue']} days overdue)"
            )
    elif kpis["overdue_count"]:
        lines.append("- Nothing is more than 30 days overdue.")
    if kpis["overdue_count"]:
        lines.append(
            f"- All overdue: {inr(kpis['overdue_paise'])} — "
            f"{_plural(kpis['overdue_count'], 'invoice')}, "
            f"on average {kpis['overdue_avg_days']:.0f} days late"
        )
    collected = analytics.cash_flow_actual(ws, today.replace(day=1), today)["cash_in_paise"]
    lines.append(f"- Collected this month: {inr(collected)}")
    return lines


def _payables(ws, today: date, kpis: dict) -> list[str]:
    lines = ["PAYABLES"]
    aging = analytics.payables_aging(ws, today)
    total = sum(b["total_paise"] for b in aging)
    count = sum(b["count"] for b in aging)
    if not count:
        return [*lines, "- No unpaid supplier bills recorded."]
    overdue = sum(b["total_paise"] for b in aging if b["key"] not in ("current", "no_due_date"))
    lines.append(f"- Outstanding to vendors: {inr(total)} across {_plural(count, 'bill')}")
    if overdue:
        lines.append(f"- Of which past due: {inr(overdue)}")
    lines.append(f"- Due this week: {inr(kpis['payables_due_this_week_paise'])}")
    return lines


def _cash(ws, today: date) -> list[str]:
    lines = ["CASH POSITION"]
    try:
        forecast = cashflow.forecast_90_days(ws)
    except cashflow.OpeningBalanceRequired:
        return [
            *lines,
            "- Opening cash balance not set, so there is no cash position or forecast "
            "(it can be set in Settings → Cash Flow).",
        ]
    days = forecast["forecast_days"]
    s = forecast["summary"]
    lines.append(
        f"- Current estimated balance: {inr(forecast['current_balance_paise'])} "
        f"(opening balance {inr(forecast['opening_balance_paise'])} on "
        f"{_day(forecast['opening_balance_date'])}, plus payments since)"
    )
    if len(days) >= 30:
        lines.append(
            f"- Projected balance in 30 days ({_day(days[29]['date'])}): "
            f"{inr(days[29]['balance_paise'])}"
        )
    lines.append(
        f"- Lowest in the next 90 days: {inr(s['minimum_balance_paise'])} on "
        f"{_day(s['minimum_balance_date'])}"
        + ("" if s["cash_positive_throughout"] else " — the balance goes NEGATIVE")
    )
    lines.append(
        f"- Next 90 days: {inr(s['total_projected_inflows_paise'])} expected in, "
        f"{inr(s['total_projected_outflows_paise'])} out (invoices on their due dates plus "
        "recurring items)"
    )
    return lines


def _clients(ws, today: date) -> list[str]:
    lines = ["CLIENTS"]
    year = analytics.revenue_by_party(ws, today - timedelta(days=365), today)
    if not year:
        return [*lines, "- No customers invoiced in the last 12 months."]
    total = sum(p["revenue_paise"] for p in year)
    top = year[0]
    share = top["revenue_paise"] * 100 / total if total else 0
    lines.append(f"- Active clients (invoiced in the last 12 months): {len(year)}")
    lines.append(
        f"- Top client: {top['party_name']} — {inr(top['revenue_paise'])} "
        f"({share:.0f}% of the last 12 months' revenue)"
    )
    if len(year) > 1:
        others = ", ".join(
            f"{p['party_name']} {inr(p['revenue_paise'])}" for p in year[1:MAX_LISTED]
        )
        lines.append(f"- Next largest: {others}")
    rankings = client_intelligence.client_rankings(ws)
    overdue = [c for c in rankings["at_risk"] if c["overdue_paise"] > 0]
    if overdue:
        names = ", ".join(
            f"{c['party_name']} ({inr(c['overdue_paise'])} overdue)" for c in overdue[:MAX_LISTED]
        )
        lines.append(
            f"- At risk: {_plural(len(overdue), 'client')} with overdue balances — {names}"
        )
    else:
        lines.append("- At risk: no clients have overdue balances.")
    if rankings["most_reliable"]:
        fast = rankings["most_reliable"][0]
        lines.append(
            f"- Fastest payer: {fast['party_name']} "
            f"(pays in {fast['avg_days_to_pay']:.0f} days on average)"
        )
    cutoff = today - timedelta(days=CHURN_DAYS)
    quiet = [
        c
        for c in client_intelligence.customer_summaries(ws)
        if c["last_invoice_date"] and c["last_invoice_date"] < cutoff
    ]
    lines.append(f"- Not invoiced in {CHURN_DAYS}+ days: {_plural(len(quiet), 'client')}")
    return lines


def _health(ws, has_data: bool) -> list[str]:
    lines = ["BUSINESS HEALTH"]
    if not has_data:
        return [*lines, "- Not enough data to score yet (no invoices)."]
    score = health_score.compute_health_score(ws)
    trend = ""
    history = [h for h in health_score.health_history(ws) if h["date"] < score["as_of"]]
    if history:
        diff = score["overall_score"] - history[-1]["overall_score"]
        trend = (
            f" — {'↑' if diff > 0 else '↓' if diff < 0 else 'unchanged'}"
            f"{f' {abs(diff)}' if diff else ''} since {_day(history[-1]['date'])} "
            f"({history[-1]['overall_score']})"
        )
    lines.append(f"- Score: {score['overall_score']}/100 (Grade {score['grade']}){trend}")
    dims = score["score_data"]
    weakest = min(dims, key=lambda d: dims[d]["score"])
    lines.append(
        f"- Weakest area: {DIMENSION_LABELS[weakest]} ({dims[weakest]['score']}/100): "
        f"{dims[weakest]['reason']}"
    )
    strongest = max(dims, key=lambda d: dims[d]["score"])
    if dims[strongest]["score"] > dims[weakest]["score"]:
        lines.append(
            f"- Strongest area: {DIMENSION_LABELS[strongest]} ({dims[strongest]['score']}/100)"
        )
    return lines


def _alerts(ws) -> list[str]:
    alerts = list(alert_engine.active_alerts(ws))
    lines = [f"ACTIVE ALERTS ({len(alerts)} total)"]
    if not alerts:
        return [*lines, "- None."]
    for severity in ("critical", "warning", "info"):
        titles = [a.title for a in alerts if a.severity == severity]
        if titles:
            more = f" (+{len(titles) - MAX_LISTED} more)" if len(titles) > MAX_LISTED else ""
            lines.append(f"- {severity.title()}: {'; '.join(titles[:MAX_LISTED])}{more}")
    return lines


def _goal_value(unit: str, value: int) -> str:
    if unit == "basis_points":
        return f"{value / 100:g}%"
    if unit == "count":
        return str(value // 100)
    return inr(value)


def _goals(ws) -> list[str]:
    lines = ["GOALS"]
    progress = goals.compute_all_goals(ws)
    if not progress:
        return [*lines, "- No goals set."]
    for g in progress[:MAX_LISTED]:
        lines.append(
            f"- {g['label']}: {g['progress_percent']:g}% "
            f"({_goal_value(g['unit'], g['current_value_paise'])} of "
            f"{_goal_value(g['unit'], g['target_value_paise'])}), "
            f"{g['status'].replace('_', ' ')}, {_plural(g['days_remaining'], 'day')} remaining"
        )
    return lines


def _gst(ws, today: date, has_invoices: bool) -> list[str]:
    lines = ["GST"]
    start, end = analytics.gst_quarter(today)
    label = f"{start.strftime('%b')}–{end.strftime('%b %Y')}"
    if not has_invoices:
        return [*lines, f"- Current quarter ({label}): no invoices recorded."]
    gst = analytics.gst_summary(ws, start, today)
    lines.append(
        f"- Current quarter ({label}, to date): Output {inr(gst['output_tax_paise'])} | "
        f"Input {inr(gst['input_tax_paise'])}"
    )
    net = gst["net_liability_paise"]
    lines.append(
        f"- Est. net liability: {inr(net)}"
        if net >= 0
        else f"- Est. net position: input credit of {inr(-net)} exceeds output"
    )
    lines.append(f"- Quarter ends {_day(end)} ({_plural((end - today).days, 'day')} left)")
    return lines


# --- public ----------------------------------------------------------------------------------


def has_invoices(workspace_id) -> bool:
    """Any confirmed invoice at all (sales or bills)?"""
    ws = analytics.resolve_workspace(workspace_id)
    return analytics.report_invoices(ws).exists()


def build_financial_context(workspace_id) -> str:
    ws = analytics.resolve_workspace(workspace_id)
    today = workspace_today(ws)
    fy_start, fy_end = analytics.current_fiscal_year(today)
    any_invoices = has_invoices(ws)
    has_sales = analytics.customer_count(ws) > 0
    kpis = analytics.dashboard_kpis(ws)

    sections = [
        [
            f"BUSINESS FINANCIAL BRIEF — {ws.name}",
            f"Generated: {_day(today)} | Fiscal Year: Apr {fy_start.year} – Mar {fy_end.year} | "
            "INR invoices only; amounts in rupees",
        ],
    ]
    if not any_invoices:
        sections.append(
            [
                "DATA AVAILABILITY",
                "- No invoices have been recorded yet (no sales invoices and no supplier bills), "
                "so there is no revenue, receivables, payables, client or GST data.",
            ]
        )
    sections += [
        _revenue(ws, today, kpis, has_sales),
        _receivables(ws, today, kpis, has_sales),
        _payables(ws, today, kpis),
        _cash(ws, today),
        _clients(ws, today),
        _health(ws, any_invoices),
        _alerts(ws),
        _goals(ws),
        _gst(ws, today, any_invoices),
    ]
    return "\n\n".join("\n".join(lines) for lines in sections)


def get_suggested_questions(workspace_id) -> list[str]:
    """Exactly 5 questions: the ones that fit the business's current state (most pressing
    first), then the general one, padded with defaults."""
    ws = analytics.resolve_workspace(workspace_id)
    today = workspace_today(ws)
    kpis = analytics.dashboard_kpis(ws)
    alert_types = {a.alert_type for a in alert_engine.active_alerts(ws)}
    mtd = analytics.month_to_date_revenue(ws, today)

    picks = []
    if kpis["overdue_paise"] > FOLLOW_UP_OVERDUE_PAISE:
        picks.append("Which invoices should I follow up on today?")
    if "cash_flow_warning" in alert_types:
        picks.append("When will I run short on cash?")
    if mtd["change_percent"] is not None and mtd["change_percent"] < -REVENUE_DROP_QUESTION_PERCENT:
        picks.append("Why is my revenue down this month?")
    if "concentration_risk" in alert_types:
        picks.append("Is it risky to rely on one client?")
    if "estimate_not_converted" in alert_types:
        picks.append("Which estimates haven't been invoiced?")
    if (
        has_invoices(ws)
        and health_score.compute_health_score(ws)["overall_score"] < WEAK_HEALTH_SCORE
    ):
        picks.append("What's dragging my business health score down?")
    if goals.compute_all_goals(ws):
        picks.append("Am I on track to hit my revenue goal?")

    questions = [*picks[:4], GENERAL_QUESTION]
    for q in DEFAULT_QUESTIONS:
        if len(questions) >= 5:
            break
        if q not in questions:
            questions.append(q)
    return questions[:5]

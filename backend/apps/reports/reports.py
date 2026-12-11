"""The financial reports (Phase 17A): query params -> JSON payload -> export document.

Each Report turns validated query params into the JSON the API returns (computed by
services/analytics.py) and that same payload into a ReportDocument for the CSV and PDF
exports, so all three always agree.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from rest_framework.exceptions import NotFound, ValidationError

from apps.invoices.filters import parse_date_param, parse_uuid_param
from apps.invoices.services import workspace_today
from apps.parties.models import Party
from apps.workspaces.mixins import get_in_workspace_or_403
from apps.workspaces.models import Workspace
from services import analytics
from services.report_pdf import Money, ReportDocument, ReportTable

MAX_TREND_MONTHS = 24
GST_NOTE = "This is an estimate. Consult your CA for GSTR filing."
SCOPE_NOTE = "Confirmed, non-archived INR invoices only."
AGING_90_INDEX = analytics.AGING_KEYS.index("90_plus")


def nice(d: date | str) -> str:
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d.day} {d:%b %Y}"


def period_label(date_from: str, date_to: str) -> str:
    return f"{nice(date_from)} – {nice(date_to)}"


def date_range(params, default: tuple[date, date]) -> tuple[date, date]:
    """date_from / date_to (YYYY-MM-DD); either one missing falls back to `default`."""
    date_from = parse_date_param(params, "date_from") or default[0]
    date_to = parse_date_param(params, "date_to") or default[1]
    if date_from > date_to:
        raise ValidationError({"date_to": ["Must be on or after date_from."]})
    return date_from, date_to


def last_six_months(today: date) -> tuple[date, date]:
    year, month = analytics.shift_month(today.year, today.month, -5)
    return date(year, month, 1), today


# --- payloads ------------------------------------------------------------------------


def pl_data(ws: Workspace, params) -> dict:
    date_from, date_to = date_range(params, analytics.current_fiscal_year(workspace_today(ws)))
    revenue = analytics.revenue_summary(ws, date_from, date_to)
    costs = analytics.cost_summary(ws, date_from, date_to)
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "revenue": revenue,
        "costs": costs,
        "net_profit_paise": revenue["total_paise"] - costs["total_paise"],
    }


def _aging_data(ws: Workspace, params, direction: str) -> dict:
    as_of = parse_date_param(params, "as_of") or workspace_today(ws)
    aging = analytics.receivables_aging if direction == analytics.SENT else analytics.payables_aging
    buckets = aging(ws, as_of)
    total = sum(b["total_paise"] for b in buckets)
    for bucket in buckets:
        bucket["percent_of_total"] = analytics.percent(bucket["total_paise"], total)
    return {
        "as_of": as_of.isoformat(),
        "buckets": buckets,
        "total_outstanding_paise": total,
        "total_count": sum(b["count"] for b in buckets),
        # The most urgent: everything 90+ days past due, oldest first.
        "oldest_invoices": analytics.aging_invoices(ws, direction, as_of, "90_plus"),
    }


def receivables_data(ws: Workspace, params) -> dict:
    return _aging_data(ws, params, analytics.SENT)


def payables_data(ws: Workspace, params) -> dict:
    return _aging_data(ws, params, analytics.RECEIVED)


def gst_data(ws: Workspace, params) -> dict:
    date_from, date_to = date_range(params, analytics.gst_quarter(workspace_today(ws)))
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        **analytics.gst_summary(ws, date_from, date_to),
        "note": GST_NOTE,
    }


def cash_flow_data(ws: Workspace, params) -> dict:
    date_from, date_to = date_range(params, last_six_months(workspace_today(ws)))
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        **analytics.cash_flow_actual(ws, date_from, date_to),
    }


def party_statement_data(ws: Workspace, params) -> dict:
    party_id = parse_uuid_param(params, "party_id")
    if party_id is None:
        raise ValidationError({"party_id": ["This field is required."]})
    try:  # another workspace's party is 403, an unknown one 404
        get_in_workspace_or_403(Party.objects.all(), party_id, ws)
    except Party.DoesNotExist:
        raise NotFound("Party not found.") from None
    date_from, date_to = date_range(params, analytics.current_fiscal_year(workspace_today(ws)))
    return analytics.party_statement(ws, party_id, date_from, date_to)


def estimate_data(ws: Workspace, params) -> dict:
    date_from, date_to = date_range(params, analytics.current_fiscal_year(workspace_today(ws)))
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        **analytics.estimate_conversion(ws, date_from, date_to),
        "estimates": analytics.estimates_sent_list(ws, date_from, date_to),
    }


def trend_data(ws: Workspace, params) -> list:
    raw = params.get("months", "").strip() or "12"
    try:
        months = int(raw)
    except ValueError:
        raise ValidationError({"months": ["Must be a whole number."]}) from None
    if not 1 <= months <= MAX_TREND_MONTHS:
        raise ValidationError({"months": [f"Must be between 1 and {MAX_TREND_MONTHS}."]})
    return analytics.monthly_revenue_trend(ws, months)


# --- export documents ------------------------------------------------------------------


def pl_document(data: dict) -> ReportDocument:
    rev, cost = data["revenue"], data["costs"]
    net = data["net_profit_paise"]
    return ReportDocument(
        title="Profit & Loss",
        period_label=period_label(data["date_from"], data["date_to"]),
        summary=[
            ("Revenue", Money(rev["total_paise"])),
            ("Costs", Money(cost["total_paise"])),
            ("Net profit" if net >= 0 else "Net loss", Money(net)),
        ],
        tables=[
            ReportTable(
                heading="Profit & Loss",
                columns=["Line", "Invoices", "Amount", "Paid", "Outstanding"],
                rows=[
                    [
                        "Revenue (sales invoices)",
                        rev["invoice_count"],
                        Money(rev["total_paise"]),
                        Money(rev["collected_paise"]),
                        Money(rev["outstanding_paise"]),
                    ],
                    [
                        "Costs (supplier bills)",
                        cost["invoice_count"],
                        Money(cost["total_paise"]),
                        Money(cost["collected_paise"]),
                        Money(cost["outstanding_paise"]),
                    ],
                    ["Net profit", "", Money(net), None, None],
                ],
                bold_rows={2},
            )
        ],
        notes=[SCOPE_NOTE + " Invoices are counted in the period of their invoice date."],
    )


def _aging_document(title: str, data: dict) -> ReportDocument:
    buckets = data["buckets"]
    rows = [
        [b["label"], b["count"], Money(b["total_paise"]), f"{b['percent_of_total']:.1f}%"]
        for b in buckets
    ]
    rows.append(["Total", data["total_count"], Money(data["total_outstanding_paise"]), "100.0%"])
    oldest = [
        [
            inv["invoice_number"] or "(no number)",
            inv["party_name"],
            nice(inv["due_date"]) if inv["due_date"] else "-",
            inv["days_overdue"],
            Money(inv["outstanding_paise"]),
        ]
        for inv in data["oldest_invoices"]
    ]
    return ReportDocument(
        title=title,
        period_label=f"As of {nice(data['as_of'])}",
        summary=[
            ("Total outstanding", Money(data["total_outstanding_paise"])),
            ("Invoices", data["total_count"]),
            ("90+ days", Money(buckets[AGING_90_INDEX]["total_paise"])),
        ],
        tables=[
            ReportTable(
                heading="Aging buckets",
                columns=["Bucket", "Invoices", "Amount", "% of total"],
                rows=rows,
                bold_rows={len(rows) - 1},
            ),
            ReportTable(
                heading="90+ days past due",
                columns=["Invoice", "Party", "Due date", "Days overdue", "Outstanding"],
                rows=oldest,
            ),
        ],
        notes=[SCOPE_NOTE],
    )


def gst_rate_label(row: dict) -> str:
    if row["rate_percent"] is None:
        return "Rate not itemised"
    return f"{row['rate_percent']:g}%"


def gst_document(data: dict) -> ReportDocument:
    def side(heading, rows, total):
        body = [[gst_rate_label(r), Money(r["taxable_paise"]), Money(r["tax_paise"])] for r in rows]
        taxable = sum(r["taxable_paise"] for r in rows)
        body.append(["Total", Money(taxable), Money(total)])
        return ReportTable(
            heading=heading,
            columns=["GST rate", "Taxable value", "GST"],
            rows=body,
            bold_rows={len(body) - 1},
        )

    return ReportDocument(
        title="GST Summary",
        period_label=period_label(data["date_from"], data["date_to"]),
        summary=[
            ("Output GST (collected)", Money(data["output_tax_paise"])),
            ("Input GST (paid)", Money(data["input_tax_paise"])),
            ("Net liability", Money(data["net_liability_paise"])),
        ],
        tables=[
            side("Output GST (sales)", data["output_gst"], data["output_tax_paise"]),
            side("Input GST (purchases)", data["input_gst"], data["input_tax_paise"]),
        ],
        notes=[
            GST_NOTE,
            "Uploaded invoices have no line items, so their GST is shown as 'Rate not itemised'.",
        ],
    )


def cash_flow_document(data: dict) -> ReportDocument:
    rows = [
        [
            m["month_label"],
            Money(m["cash_in_paise"]),
            Money(m["cash_out_paise"]),
            Money(m["net_paise"]),
        ]
        for m in data["by_month"]
    ]
    rows.append(
        [
            "Total",
            Money(data["cash_in_paise"]),
            Money(data["cash_out_paise"]),
            Money(data["net_paise"]),
        ]
    )
    return ReportDocument(
        title="Cash Flow",
        period_label=period_label(data["date_from"], data["date_to"]),
        summary=[
            ("Cash in", Money(data["cash_in_paise"])),
            ("Cash out", Money(data["cash_out_paise"])),
            ("Net", Money(data["net_paise"])),
        ],
        tables=[
            ReportTable(
                heading="By month",
                columns=["Month", "Cash in", "Cash out", "Net"],
                rows=rows,
                bold_rows={len(rows) - 1},
            )
        ],
        notes=["Actual payments recorded against confirmed INR invoices, by payment date."],
    )


ENTRY_TYPES = {
    "invoice": "Invoice",
    "bill": "Bill",
    "payment_received": "Payment received",
    "payment_made": "Payment made",
}


def party_statement_document(data: dict) -> ReportDocument:
    rows = [
        [
            nice(data["date_from"]),
            "Opening balance",
            "",
            None,
            None,
            Money(data["opening_balance_paise"]),
        ]
    ]
    for e in data["entries"]:
        rows.append(
            [
                nice(e["date"]),
                ENTRY_TYPES.get(e["type"], e["type"]),
                e["reference"],
                Money(e["debit_paise"]) if e["debit_paise"] else None,
                Money(e["credit_paise"]) if e["credit_paise"] else None,
                Money(e["balance_paise"]),
            ]
        )
    rows.append(
        [
            nice(data["date_to"]),
            "Closing balance",
            "",
            Money(data["total_debit_paise"]),
            Money(data["total_credit_paise"]),
            Money(data["closing_balance_paise"]),
        ]
    )
    party = data["party"]
    return ReportDocument(
        title=f"Statement: {party['name']}",
        period_label=period_label(data["date_from"], data["date_to"]),
        summary=[
            ("Opening balance", Money(data["opening_balance_paise"])),
            ("Closing balance", Money(data["closing_balance_paise"])),
            ("Entries", len(data["entries"])),
        ],
        tables=[
            ReportTable(
                heading="Ledger",
                columns=["Date", "Type", "Reference", "Debit", "Credit", "Balance"],
                rows=rows,
                bold_rows={0, len(rows) - 1},
            )
        ],
        notes=[
            "A positive balance is owed to you; a negative balance is owed by you. " + SCOPE_NOTE
        ],
    )


def estimate_document(data: dict) -> ReportDocument:
    avg = data["avg_days_to_accept"]
    return ReportDocument(
        title="Estimate Conversion",
        period_label=period_label(data["date_from"], data["date_to"]),
        summary=[
            ("Sent", data["total_sent"]),
            ("Accepted", data["accepted"]),
            ("Converted to invoice", data["converted_to_invoice"]),
            ("Conversion rate", f"{data['conversion_rate_percent']:.1f}%"),
            ("Avg days to accept", "-" if avg is None else f"{avg:.1f}"),
            ("Accepted value", Money(data["total_value_paise"])),
        ],
        tables=[
            ReportTable(
                heading="Funnel",
                columns=["Stage", "Estimates"],
                rows=[
                    ["Sent", data["total_sent"]],
                    ["Accepted", data["accepted"]],
                    ["Converted to invoice", data["converted_to_invoice"]],
                    ["Rejected", data["rejected"]],
                    ["Pending", data["pending"]],
                    ["Expired", data["expired"]],
                ],
            ),
            ReportTable(
                heading="Estimates sent",
                columns=["Estimate", "Party", "Sent", "Status", "Total"],
                rows=[
                    [
                        e["estimate_number"],
                        e["party_name"],
                        nice(e["sent_date"]),
                        e["status"].title(),
                        Money(e["total_paise"])
                        if e["currency"] == "INR"
                        else f"{e['currency']} {e['total_paise'] / 100:,.2f}",
                    ]
                    for e in data["estimates"]
                ],
            ),
        ],
    )


def trend_document(data: list) -> ReportDocument:
    rows = [
        [
            m["month_label"],
            Money(m["revenue_paise"]),
            Money(m["collected_paise"]),
            Money(m["cost_paise"]),
        ]
        for m in data
    ]
    first, last = (data[0]["month_label"], data[-1]["month_label"]) if data else ("", "")
    return ReportDocument(
        title="Revenue Trend",
        period_label=f"{first} – {last}",
        summary=[
            ("Revenue", Money(sum(m["revenue_paise"] for m in data))),
            ("Collected", Money(sum(m["collected_paise"] for m in data))),
            ("Costs", Money(sum(m["cost_paise"] for m in data))),
        ],
        tables=[
            ReportTable(
                heading="By month",
                columns=["Month", "Revenue", "Collected", "Costs"],
                rows=rows,
            )
        ],
        notes=[SCOPE_NOTE],
    )


# --- registry --------------------------------------------------------------------------


@dataclass(frozen=True)
class Report:
    slug: str
    data: Callable[[Workspace, object], dict | list]
    document: Callable[[dict | list], ReportDocument]

    def filename(self, data, ext: str) -> str:
        if isinstance(data, dict) and "date_from" in data:
            suffix = f"{data['date_from']}_{data['date_to']}"
        elif isinstance(data, dict) and "as_of" in data:
            suffix = data["as_of"]
        else:
            suffix = date.today().isoformat()
        return f"{self.slug}_{suffix}.{ext}"


REPORTS: dict[str, Report] = {
    r.slug: r
    for r in [
        Report("pl", pl_data, pl_document),
        Report(
            "receivables-aging", receivables_data, lambda d: _aging_document("Receivables Aging", d)
        ),
        Report("payables-aging", payables_data, lambda d: _aging_document("Payables Aging", d)),
        Report("gst-summary", gst_data, gst_document),
        Report("cash-flow", cash_flow_data, cash_flow_document),
        Report("party-statement", party_statement_data, party_statement_document),
        Report("estimate-conversion", estimate_data, estimate_document),
        Report("revenue-trend", trend_data, trend_document),
    ]
}

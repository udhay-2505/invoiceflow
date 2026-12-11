/** Phase 17A financial reports. Money here is integer paise (numbers), unlike the rest of
 *  the API, which sends decimal strings. */

import type { EstimateStatus } from './api'

export interface InvoiceSummary {
  total_paise: number
  collected_paise: number
  outstanding_paise: number
  invoice_count: number
  paid_count: number
  overdue_count: number
}

export interface PLReport {
  date_from: string
  date_to: string
  revenue: InvoiceSummary
  costs: InvoiceSummary & { paid_paise: number }
  net_profit_paise: number
}

export type AgingKey = 'current' | '1_30' | '31_60' | '61_90' | '90_plus' | 'no_due_date'

export interface AgingBucket {
  key: AgingKey
  label: string
  days_min: number | null
  days_max: number | null
  count: number
  total_paise: number
  invoice_ids: string[]
  percent_of_total: number
}

export interface AgingInvoice {
  id: string
  invoice_number: string
  party_id: string | null
  party_name: string
  invoice_date: string | null
  due_date: string | null
  days_overdue: number | null
  total_paise: number
  outstanding_paise: number
}

export interface AgingReport {
  as_of: string
  buckets: AgingBucket[]
  total_outstanding_paise: number
  total_count: number
  oldest_invoices: AgingInvoice[]
}

export interface GstRow {
  rate_bps: number | null
  rate_percent: number | null
  taxable_paise: number
  tax_paise: number
}

export interface GstReport {
  date_from: string
  date_to: string
  output_gst: GstRow[]
  input_gst: GstRow[]
  output_tax_paise: number
  input_tax_paise: number
  net_liability_paise: number
  note: string
}

export interface CashFlowMonth {
  year: number
  month: number
  month_label: string
  cash_in_paise: number
  cash_out_paise: number
  net_paise: number
}

export interface CashFlowReport {
  date_from: string
  date_to: string
  cash_in_paise: number
  cash_out_paise: number
  net_paise: number
  by_month: CashFlowMonth[]
}

export type LedgerEntryType = 'invoice' | 'bill' | 'payment_received' | 'payment_made'

export interface LedgerEntry {
  date: string
  type: LedgerEntryType
  reference: string
  invoice_id: string
  debit_paise: number
  credit_paise: number
  balance_paise: number
}

export interface PartyStatement {
  party: { id: string; name: string; email: string }
  date_from: string
  date_to: string
  opening_balance_paise: number
  entries: LedgerEntry[]
  total_debit_paise: number
  total_credit_paise: number
  closing_balance_paise: number
}

export interface EstimateRow {
  id: string
  estimate_number: string
  party_name: string
  sent_date: string
  currency: string
  total_paise: number
  status: EstimateStatus
}

export interface EstimateConversionReport {
  date_from: string
  date_to: string
  total_sent: number
  accepted: number
  rejected: number
  pending: number
  expired: number
  converted_to_invoice: number
  conversion_rate_percent: number
  avg_days_to_accept: number | null
  total_value_paise: number
  estimates: EstimateRow[]
}

export interface TrendMonth {
  year: number
  month: number
  month_label: string
  revenue_paise: number
  collected_paise: number
  cost_paise: number
}

export type AlertSeverity = 'critical' | 'warning' | 'info'

export interface DashboardAlert {
  type: string
  severity: AlertSeverity
  message: string
  entity_type: 'invoice' | 'estimate' | null
  entity_id: string | null
}

export interface DashboardKpis {
  as_of: string
  revenue_this_month_paise: number
  revenue_last_month_paise: number
  revenue_change_percent: number | null
  outstanding_receivables_paise: number
  outstanding_receivables_count: number
  overdue_paise: number
  overdue_count: number
  overdue_avg_days: number
  collected_this_week_paise: number
  payables_due_this_week_paise: number
  estimate_conversion_rate_30d: number
  estimates_sent_30d: number
  top_alerts: DashboardAlert[]
}

export type ReportSlug =
  | 'pl'
  | 'receivables-aging'
  | 'payables-aging'
  | 'gst-summary'
  | 'cash-flow'
  | 'party-statement'
  | 'estimate-conversion'
  | 'revenue-trend'

export interface DateRange {
  date_from: string
  date_to: string
}

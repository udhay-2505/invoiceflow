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

export type AlertEntityType = 'invoice' | 'party' | 'estimate' | 'workspace' | ''

/** A generated business alert (Phase 17D). */
export interface BusinessAlert {
  id: string
  alert_type: string
  severity: AlertSeverity
  title: string
  body: string
  entity_type: AlertEntityType
  entity_id: string | null
  is_dismissed: boolean
  created_at: string
  dismissed_at: string | null
  dismissed_by: number | string | null
}

export type GoalType =
  | 'monthly_revenue'
  | 'quarterly_revenue'
  | 'annual_revenue'
  | 'collection_rate'
  | 'new_clients'
  | 'overdue_reduction'
export type GoalPeriod = 'monthly' | 'quarterly' | 'annual' | 'one_time'
export type GoalUnit = 'paise' | 'basis_points' | 'count'
export type GoalStatus = 'achieved' | 'on_track' | 'behind' | 'missed' | 'not_started' | 'no_data'

/** Goal progress (services/goals.py). Values are in `unit`: paise, basis points or count × 100. */
export interface GoalProgress {
  goal_id: string
  goal_type: GoalType
  label: string
  period: GoalPeriod
  start_date: string
  end_date: string
  unit: GoalUnit
  target_value_paise: number
  current_value_paise: number
  progress_percent: number
  is_achieved: boolean
  days_remaining: number
  on_track: boolean
  projected_value_paise: number
  has_data: boolean
  status: GoalStatus
}

/** GET /api/goals/: the goal record plus its progress. */
export interface FinancialGoal extends GoalProgress {
  id: string
  /** As entered: rupees, percent or a whole number, as a decimal string. */
  target_value: string
  is_active: boolean
  created_at: string
}

export interface GoalInput {
  goal_type: GoalType
  label: string
  target_value: string
  period: GoalPeriod
  start_date: string
  end_date: string
}

export type DashboardPeriod = 'weekly' | 'monthly' | 'yearly' | 'fiscal_year'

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
  /** The selected period (GET /api/dashboard/?period=…) and the figures that follow it. */
  period: DashboardPeriod
  period_from: string
  period_to: string
  /** e.g. "Dec 2026", "Week of 7 Dec", "2026", "FY 2026–27" */
  period_label: string
  /** e.g. "vs Nov 2026", "vs prev week", "vs 2025", "vs FY 2025–26" */
  comparison_label: string
  period_revenue_paise: number
  previous_period_revenue_paise: number
  period_revenue_change_percent: number | null
  period_collected_paise: number
  period_payables_due_paise: number
  period_estimate_conversion_rate: number
  period_estimates_sent: number
  /** Top 3 undismissed alerts, critical first. */
  alerts: BusinessAlert[]
  goals: GoalProgress[]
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

// --- Cash flow forecast (Phase 17B) ---

export interface ForecastInvoiceItem {
  type: 'invoice'
  invoice_id: string
  reference: string
  party_name: string
  amount_paise: number
  due_date: string
  delayed: boolean
}

export interface ForecastRecurringItem {
  type: 'recurring'
  recurring_item_id: string
  label: string
  amount_paise: number
}

export type ForecastItem = ForecastInvoiceItem | ForecastRecurringItem

export interface ForecastDay {
  date: string
  inflows_paise: number
  outflows_paise: number
  net_paise: number
  balance_paise: number
  inflow_items: ForecastItem[]
  outflow_items: ForecastItem[]
}

export interface CashForecast {
  as_of: string
  opening_balance_paise: number
  opening_balance_date: string
  received_since_opening_paise: number
  paid_since_opening_paise: number
  current_balance_paise: number
  forecast_days: ForecastDay[]
  summary: {
    total_projected_inflows_paise: number
    total_projected_outflows_paise: number
    minimum_balance_paise: number
    minimum_balance_date: string
    cash_positive_throughout: boolean
  }
  scenario: { delay_days: number; invoice_ids: string[] } | null
}

export interface OpeningBalance {
  balance_paise: number
  balance: string
  updated_at: string | null
}

export type CashDirection = 'in' | 'out'
export type CashFrequency = 'weekly' | 'monthly' | 'quarterly'

export interface RecurringCashItem {
  id: string
  label: string
  amount: string
  amount_paise: number
  direction: CashDirection
  frequency: CashFrequency
  day_of_month: number | null
  is_active: boolean
  created_at: string
}

export interface RecurringCashItemInput {
  label: string
  amount: string
  direction: CashDirection
  frequency: CashFrequency
  day_of_month: number | null
  is_active?: boolean
}

// --- Phase 17C: business health & client intelligence -------------------------------------

export type HealthGrade = 'A' | 'B' | 'C' | 'D'
export type HealthDimension =
  | 'receivables'
  | 'revenue_stability'
  | 'client_diversification'
  | 'payment_behaviour'
  | 'growth_trajectory'
export type InsightLevel = 'good' | 'warning' | 'critical'

export interface HealthDimensionData {
  score: number
  reason: string
  data_points: Record<string, unknown>
}

export interface HealthScore {
  as_of: string
  overall_score: number
  grade: HealthGrade
  receivables_score: number
  revenue_stability_score: number
  client_diversification_score: number
  payment_behaviour_score: number
  growth_trajectory_score: number
  weights: Record<HealthDimension, number>
  insights: string[]
  insight_details: { level: InsightLevel; text: string }[]
  score_data: Record<HealthDimension, HealthDimensionData>
}

export interface HealthHistoryPoint {
  date: string
  overall_score: number
  grade: HealthGrade
}

export interface HealthScoreResponse {
  current: HealthScore
  history: HealthHistoryPoint[]
}

export type RiskFlag = 'slow_payer' | 'churned' | 'high_risk_overdue' | 'concentrated' | 'never_paid'

interface RankedParty {
  party_id: string
  party_name: string
}

export interface ClientRankings {
  as_of: string
  by_revenue: (RankedParty & {
    party_type: string
    lifetime_revenue_paise: number
    invoice_count: number
    avg_days_to_pay: number | null
  })[]
  most_reliable: (RankedParty & { avg_days_to_pay: number; paid_invoice_count: number; fast_payer: boolean })[]
  at_risk: (RankedParty & { risk_flags: RiskFlag[]; overdue_paise: number; outstanding_paise: number })[]
  churned: (RankedParty & { last_invoice_date: string; lifetime_revenue_paise: number })[]
  new_this_month: (RankedParty & { first_invoice_date: string; total_paise: number })[]
}

export interface PartyFinancialProfile {
  party: { id: string; name: string; type: string }
  as_of: string
  as_customer: {
    lifetime_revenue_paise: number
    invoice_count: number
    avg_invoice_value_paise: number
    avg_days_to_pay: number | null
    paid_invoice_count: number
    overdue_incident_count: number
    first_invoice_date: string | null
    last_invoice_date: string | null
    last_payment_date: string | null
    outstanding_paise: number
    overdue_paise: number
    estimate_count: number
    estimate_conversion_rate: number | null
    risk_flags: RiskFlag[]
    monthly_invoiced: { month_label: string; total_paise: number }[]
  }
  as_vendor: {
    lifetime_spend_paise: number
    invoice_count: number
    avg_invoice_value_paise: number
    avg_days_we_pay: number | null
    last_invoice_date: string | null
    outstanding_paise: number
  }
}

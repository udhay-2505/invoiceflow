import type { HealthDimension, HealthGrade, InsightLevel, RiskFlag } from '../../types/reports'

export const DIMENSIONS: { key: HealthDimension; label: string; scoreKey: `${HealthDimension}_score` }[] = [
  { key: 'receivables', label: 'Receivables', scoreKey: 'receivables_score' },
  { key: 'revenue_stability', label: 'Revenue Stability', scoreKey: 'revenue_stability_score' },
  { key: 'client_diversification', label: 'Diversification', scoreKey: 'client_diversification_score' },
  { key: 'payment_behaviour', label: 'Payment Behaviour', scoreKey: 'payment_behaviour_score' },
  { key: 'growth_trajectory', label: 'Growth', scoreKey: 'growth_trajectory_score' },
]

/** Grade bands, best first: 80-100 A (green), 60-79 B (blue), 40-59 C (amber), < 40 D (red). */
export const GRADE_BANDS: { grade: HealthGrade; min: number; max: number; label: string }[] = [
  { grade: 'A', min: 80, max: 100, label: 'Healthy' },
  { grade: 'B', min: 60, max: 80, label: 'Good' },
  { grade: 'C', min: 40, max: 60, label: 'Needs attention' },
  { grade: 'D', min: 0, max: 40, label: 'At risk' },
]

export function gradeOf(score: number): HealthGrade {
  return score >= 80 ? 'A' : score >= 60 ? 'B' : score >= 40 ? 'C' : 'D'
}

/** CSS colour for a 0-100 score (by grade band). */
export function scoreColor(score: number): string {
  return `var(--health-${gradeOf(score).toLowerCase()})`
}

export const RISK_FLAG_LABELS: Record<RiskFlag, string> = {
  slow_payer: 'Slow payer',
  churned: 'Churned',
  high_risk_overdue: 'Overdue 30+ days',
  concentrated: 'Concentrated',
  never_paid: 'Never paid',
}

const CRITICAL_WORDS = ['concentrated', 'overdue', 'declining']

/** The API sends a level; fall back to keywords for older snapshots. */
export function insightLevel(text: string, level?: InsightLevel): InsightLevel {
  if (level) return level
  const lower = text.toLowerCase()
  if (CRITICAL_WORDS.some((w) => lower.includes(w))) return 'critical'
  if (/only|uneven|flat|late|consider/.test(lower)) return 'warning'
  return 'good'
}

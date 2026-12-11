import type { CashFrequency } from '../../types/reports'

export const FREQUENCY_LABELS: Record<CashFrequency, string> = {
  weekly: 'Weekly',
  monthly: 'Monthly',
  quarterly: 'Quarterly (Jan/Apr/Jul/Oct)',
}

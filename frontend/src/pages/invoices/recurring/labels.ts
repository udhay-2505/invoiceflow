import type { BadgeTone } from '../../../components/ui/Badge'
import type { RecurringFrequency, RecurringStatus } from '../../../types/api'

export const FREQUENCY_LABELS: Record<RecurringFrequency, string> = {
  weekly: 'Weekly',
  monthly: 'Monthly',
  quarterly: 'Quarterly',
  yearly: 'Yearly',
}

export const FREQUENCIES = Object.keys(FREQUENCY_LABELS) as RecurringFrequency[]

export const RECURRING_STATUS_LABELS: Record<RecurringStatus, string> = {
  active: 'Active',
  paused: 'Paused',
  ended: 'Ended',
}

export const RECURRING_STATUS_TONES: Record<RecurringStatus, BadgeTone> = {
  active: 'success',
  paused: 'warning',
  ended: 'neutral',
}

import type { EstimateStatus } from '../../types/api'

export const ESTIMATE_STATUS_LABELS: Record<EstimateStatus, string> = {
  draft: 'Draft',
  sent: 'Sent',
  accepted: 'Accepted',
  rejected: 'Rejected',
  expired: 'Expired',
  converted: 'Converted',
}

export const ESTIMATE_STATUSES = Object.keys(ESTIMATE_STATUS_LABELS) as EstimateStatus[]

/** Which actions each status offers (the server enforces the same rules). */
export const CAN = {
  edit: (s: EstimateStatus) => s === 'draft' || s === 'sent' || s === 'expired',
  send: (s: EstimateStatus) => s === 'draft',
  resend: (s: EstimateStatus) => s === 'sent',
  accept: (s: EstimateStatus) => s === 'sent',
  reject: (s: EstimateStatus) => s === 'sent',
  convert: (s: EstimateStatus) => s === 'draft' || s === 'sent' || s === 'accepted',
  delete: (s: EstimateStatus) => s === 'draft' || s === 'sent' || s === 'rejected' || s === 'expired',
}

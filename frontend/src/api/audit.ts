import type { AuditLogPage } from '../types/api'
import { api } from './client'

export const AUDIT_PAGE_SIZE = 50 // the API's default page size

export interface AuditLogParams {
  entity_type?: string
  action?: string
  from_date?: string
  to_date?: string
  page?: number
}

/** One page (50 entries) of the workspace's audit trail, newest first. */
export async function listAuditLog(params: AuditLogParams): Promise<AuditLogPage> {
  // This endpoint uses DRF's {count, next, previous, results} shape, not {data, meta}.
  const { data } = await api.get<AuditLogPage>('/audit-log/', { params })
  return data
}

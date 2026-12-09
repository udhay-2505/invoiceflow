import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { listAuditLog, type AuditLogParams } from '../api/audit'

export function useAuditLog(params: AuditLogParams) {
  return useQuery({
    queryKey: ['audit-log', params],
    queryFn: () => listAuditLog(params),
    staleTime: 0, // always fetch the latest trail when the page opens
    placeholderData: keepPreviousData, // keep the current page visible while the next loads
  })
}

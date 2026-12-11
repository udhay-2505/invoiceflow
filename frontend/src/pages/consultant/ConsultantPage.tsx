import { Navigate } from 'react-router-dom'
import { ConsultantChat } from '../../components/consultant/ConsultantChat'
import { useMe } from '../../hooks/useAuth'

/** /consultant: the full-page AI Business Consultant (Phase 17E). */
export default function ConsultantPage() {
  const { data: me, isPending } = useMe()
  if (isPending) return <p className="muted">Loading…</p>
  if (!me?.features?.ai_consultant) return <Navigate to="/dashboard" replace />
  return (
    <div className="consultant-page">
      <ConsultantChat variant="page" />
    </div>
  )
}

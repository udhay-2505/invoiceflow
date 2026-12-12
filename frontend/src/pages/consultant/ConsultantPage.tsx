import { Navigate } from 'react-router-dom'
import { ConsultantChat } from '../../components/consultant/ConsultantChat'
import { useMe } from '../../hooks/useAuth'
import { PageSkeleton } from '../../components/ui/Skeleton'
import { Topbar } from '../../components/layout/Topbar'

/** /consultant: the full-page AI Business Consultant (Phase 17E). */
export default function ConsultantPage() {
  const { data: me, isPending } = useMe()
  if (isPending) return <PageSkeleton variant="lines" />
  if (!me?.features?.ai_consultant) return <Navigate to="/dashboard" replace />
  return (
    <>
      <Topbar title="Consultant" subtitle="Ask questions about your revenue, cash flow and clients" />
      <div className="consultant-page">
      <ConsultantChat variant="page" />
      </div>
    </>
  )
}

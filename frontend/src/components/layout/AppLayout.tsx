import { Outlet, useNavigate } from 'react-router-dom'
import { useLogout, useMe } from '../../hooks/useAuth'
import { useTaxRates, useWorkspaceSettings } from '../../hooks/useSettings'
import { ConsultantLauncher } from '../consultant/ConsultantLauncher'
import { MobileNav } from './MobileNav'
import { Sidebar } from './Sidebar'
import { useInvoiceAttentionCount } from './useInvoiceAttention'
import { VerifyEmailBanner } from './VerifyEmailBanner'

/** Shell for every logged-in page: fixed sidebar (bottom tab bar on mobile) + routed page. */
export function AppLayout() {
  const navigate = useNavigate()
  const { data: user } = useMe()
  // Also prefetched for forms (default tax rate); the sidebar uses its logo.
  const settings = useWorkspaceSettings()
  useTaxRates()
  const logoutMutation = useLogout()
  const attentionCount = useInvoiceAttentionCount()
  const consultantEnabled = !!user?.features?.ai_consultant

  const onLogout = async () => {
    try {
      await logoutMutation.mutateAsync()
    } finally {
      navigate('/login', { replace: true })
    }
  }

  return (
    <div className="app-shell">
      <Sidebar
        user={user}
        logoUrl={settings.data?.logo_url ?? null}
        logoLoading={settings.isPending}
        attentionCount={attentionCount}
        consultantEnabled={consultantEnabled}
        onLogout={onLogout}
      />
      <div className="app-content">
        {user?.role === 'member' && (
          // UI hint only: the server refuses every change from a member (403).
          <p className="view-only-banner" role="status">
            You have view-only access to {user.workspace.name}. Ask an owner if you need to make changes.
          </p>
        )}
        {user && !user.email_verified && <VerifyEmailBanner email={user.email} />}
        <main className="app-main">
          <Outlet />
        </main>
      </div>
      <MobileNav attentionCount={attentionCount} consultantEnabled={consultantEnabled} onLogout={onLogout} />
      <ConsultantLauncher />
    </div>
  )
}

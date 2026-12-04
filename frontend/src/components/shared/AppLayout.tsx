import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useLogout, useMe } from '../../hooks/useAuth'

/** Shell for every logged-in page: top navigation plus the routed page. */
export function AppLayout() {
  const navigate = useNavigate()
  const { data: user } = useMe()
  const logoutMutation = useLogout()

  const onLogout = async () => {
    try {
      await logoutMutation.mutateAsync()
    } finally {
      navigate('/login', { replace: true })
    }
  }

  return (
    <div className="app">
      <header className="app-header">
        <span className="brand">{user?.workspace.name ?? 'InvoiceFlow'}</span>
        <nav className="app-nav">
          <NavLink to="/dashboard">Dashboard</NavLink>
          <NavLink to="/invoices">Invoices</NavLink>
          <NavLink to="/parties">Parties</NavLink>
          <NavLink to="/settings/custom-fields">Settings</NavLink>
        </nav>
        <button type="button" className="btn-secondary" onClick={onLogout}>
          Log out
        </button>
      </header>
      <main className="app-main">
        <Outlet />
      </main>
    </div>
  )
}

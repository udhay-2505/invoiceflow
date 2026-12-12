import axios from 'axios'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { useMe } from '../../hooks/useAuth'

/** Renders child routes only for a logged-in user; a 401 from /auth/me/ sends them to /login. */
export function ProtectedRoute() {
  const location = useLocation()
  const { data: user, isPending, isError, error } = useMe()

  if (isPending) return <div className="page-status" role="status" aria-label="Loading" />

  if (isError) {
    if (axios.isAxiosError(error) && error.response?.status === 401) {
      return <Navigate to="/login" replace state={{ from: location.pathname }} />
    }
    return <p className="page-status form-error">{errorMessage(error)}</p>
  }

  return user ? <Outlet /> : <Navigate to="/login" replace />
}

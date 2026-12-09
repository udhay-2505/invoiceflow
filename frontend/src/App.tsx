import { useEffect } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { fetchCsrf } from './api/auth'
import { errorMessage } from './api/client'
import { AppLayout } from './components/shared/AppLayout'
import { ProtectedRoute } from './components/shared/ProtectedRoute'
import { useHealth } from './hooks/useHealth'
import ForgotPasswordPage from './pages/auth/ForgotPasswordPage'
import LoginPage from './pages/auth/LoginPage'
import RegisterPage from './pages/auth/RegisterPage'
import ResetPasswordPage from './pages/auth/ResetPasswordPage'
import DashboardPage from './pages/dashboard/DashboardPage'
import InvoiceDetailPage from './pages/invoices/InvoiceDetailPage'
import InvoiceListPage from './pages/invoices/InvoiceListPage'
import InvoiceReviewPage from './pages/invoices/InvoiceReviewPage'
import PartyDetailPage from './pages/parties/PartyDetailPage'
import PartyFormPage from './pages/parties/PartyFormPage'
import PartyListPage from './pages/parties/PartyListPage'
import AuditLogPage from './pages/settings/AuditLogPage'
import CustomFieldsPage from './pages/settings/CustomFieldsPage'

/** Health check on load (Phase 0); only visible when the API can't be reached. */
function ApiStatusBanner() {
  const { isError, error } = useHealth()
  if (!isError) return null
  return (
    <p className="api-banner" role="alert">
      API unreachable: {errorMessage(error)}
    </p>
  )
}

export default function App() {
  useEffect(() => {
    // Seed the CSRF cookie before any state-changing request.
    fetchCsrf().catch(() => {})
  }, [])

  return (
    <>
      <ApiStatusBanner />
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route element={<ProtectedRoute />}>
          <Route element={<AppLayout />}>
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/invoices" element={<InvoiceListPage />} />
            <Route path="/invoices/:id" element={<InvoiceDetailPage />} />
            <Route path="/invoices/:id/review" element={<InvoiceReviewPage />} />
            <Route path="/parties" element={<PartyListPage />} />
            <Route path="/parties/new" element={<PartyFormPage key="new" />} />
            <Route path="/parties/:id" element={<PartyDetailPage />} />
            <Route path="/parties/:id/edit" element={<PartyFormPage key="edit" />} />
            <Route path="/settings/custom-fields" element={<CustomFieldsPage />} />
            <Route path="/audit-log" element={<AuditLogPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Routes>
    </>
  )
}

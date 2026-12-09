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
import NewInvoicePage from './pages/invoices/NewInvoicePage'
import EstimateDetailPage from './pages/estimates/EstimateDetailPage'
import EstimateFormPage from './pages/estimates/EstimateFormPage'
import EstimateListPage from './pages/estimates/EstimateListPage'
import EstimatePortalPage from './pages/estimates/EstimatePortalPage'
import ItemsPage from './pages/items/ItemsPage'
import PartyDetailPage from './pages/parties/PartyDetailPage'
import PartyFormPage from './pages/parties/PartyFormPage'
import PartyListPage from './pages/parties/PartyListPage'
import AuditLogPage from './pages/settings/AuditLogPage'
import CompanyProfilePage from './pages/settings/CompanyProfilePage'
import CustomFieldsPage from './pages/settings/CustomFieldsPage'
import InvoiceDefaultsPage from './pages/settings/InvoiceDefaultsPage'
import RemindersPage from './pages/settings/RemindersPage'
import TaxRatesPage from './pages/settings/TaxRatesPage'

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
        {/* Public: no login, no app shell. */}
        <Route path="/estimate-portal/:token" element={<EstimatePortalPage />} />
        <Route element={<ProtectedRoute />}>
          <Route element={<AppLayout />}>
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/invoices" element={<InvoiceListPage />} />
            <Route path="/invoices/new" element={<NewInvoicePage />} />
            <Route path="/invoices/:id" element={<InvoiceDetailPage />} />
            <Route path="/invoices/:id/review" element={<InvoiceReviewPage />} />
            <Route path="/estimates" element={<EstimateListPage />} />
            <Route path="/estimates/new" element={<EstimateFormPage key="new" />} />
            <Route path="/estimates/:id" element={<EstimateDetailPage />} />
            <Route path="/estimates/:id/edit" element={<EstimateFormPage key="edit" />} />
            <Route path="/parties" element={<PartyListPage />} />
            <Route path="/parties/new" element={<PartyFormPage key="new" />} />
            <Route path="/parties/:id" element={<PartyDetailPage />} />
            <Route path="/parties/:id/edit" element={<PartyFormPage key="edit" />} />
            <Route path="/items" element={<ItemsPage />} />
            <Route path="/settings" element={<CompanyProfilePage />} />
            <Route path="/settings/invoice-defaults" element={<InvoiceDefaultsPage />} />
            <Route path="/settings/tax-rates" element={<TaxRatesPage />} />
            <Route path="/settings/reminders" element={<RemindersPage />} />
            <Route path="/settings/custom-fields" element={<CustomFieldsPage />} />
            <Route path="/audit-log" element={<AuditLogPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Routes>
    </>
  )
}

import { lazy, Suspense, useEffect } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { fetchCsrf } from './api/auth'
import { errorMessage } from './api/client'
import { AppLayout } from './components/layout/AppLayout'
import { ProtectedRoute } from './components/shared/ProtectedRoute'
import { SettingsLayout } from './pages/settings/SettingsLayout'
import { useHealth } from './hooks/useHealth'
import LoginPage from './pages/auth/LoginPage'
import RegisterPage from './pages/auth/RegisterPage'
import DashboardPage from './pages/dashboard/DashboardPage'
import InvoiceDetailPage from './pages/invoices/InvoiceDetailPage'
import InvoiceListPage from './pages/invoices/InvoiceListPage'
import InvoiceReviewPage from './pages/invoices/InvoiceReviewPage'
import NewInvoicePage from './pages/invoices/NewInvoicePage'
import PartyDetailPage from './pages/parties/PartyDetailPage'
import PartyFormPage from './pages/parties/PartyFormPage'
import PartyListPage from './pages/parties/PartyListPage'

// Less-used pages load on demand (keeps the main bundle small).
const ForgotPasswordPage = lazy(() => import('./pages/auth/ForgotPasswordPage'))
const ResetPasswordPage = lazy(() => import('./pages/auth/ResetPasswordPage'))
const VerifyEmailPage = lazy(() => import('./pages/auth/VerifyEmailPage'))
const EstimateDetailPage = lazy(() => import('./pages/estimates/EstimateDetailPage'))
const EstimateFormPage = lazy(() => import('./pages/estimates/EstimateFormPage'))
const EstimateListPage = lazy(() => import('./pages/estimates/EstimateListPage'))
const EstimatePortalPage = lazy(() => import('./pages/estimates/EstimatePortalPage'))
const InvoicePortalPage = lazy(() => import('./pages/invoices/InvoicePortalPage'))
const RecurringListPage = lazy(() => import('./pages/invoices/recurring/RecurringListPage'))
const RecurringFormPage = lazy(() => import('./pages/invoices/recurring/RecurringFormPage'))
const ClientPortalPage = lazy(() => import('./pages/portal/ClientPortalPage'))
const UnsubscribePage = lazy(() => import('./pages/portal/UnsubscribePage'))
const ItemsPage = lazy(() => import('./pages/items/ItemsPage'))
const AuditLogPage = lazy(() => import('./pages/settings/AuditLogPage'))
const CompanyProfilePage = lazy(() => import('./pages/settings/CompanyProfilePage'))
const CustomFieldsPage = lazy(() => import('./pages/settings/CustomFieldsPage'))
const InvoiceDefaultsPage = lazy(() => import('./pages/settings/InvoiceDefaultsPage'))
const InvoiceSettingsPage = lazy(() => import('./pages/settings/InvoiceSettingsPage'))
const OnlinePaymentsPage = lazy(() => import('./pages/settings/OnlinePaymentsPage'))
const TeamPage = lazy(() => import('./pages/settings/TeamPage'))
const ExpenseListPage = lazy(() => import('./pages/expenses/ExpenseListPage'))
const ExpenseDetailPage = lazy(() => import('./pages/expenses/ExpenseDetailPage'))
const AcceptInvitePage = lazy(() => import('./pages/auth/AcceptInvitePage'))
const RemindersPage = lazy(() => import('./pages/settings/RemindersPage'))
const TaxRatesPage = lazy(() => import('./pages/settings/TaxRatesPage'))
const ReportsPage = lazy(() => import('./pages/reports/ReportsPage'))
const ConsultantPage = lazy(() => import('./pages/consultant/ConsultantPage'))
const CashFlowSettingsPage = lazy(() => import('./pages/settings/CashFlowSettingsPage'))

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
      <Suspense fallback={<p className="muted page-loading">Loading…</p>}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/verify-email" element={<VerifyEmailPage />} />
        {/* Public: no login, no app shell. */}
        <Route path="/estimate-portal/:token" element={<EstimatePortalPage />} />
        <Route path="/invoice-portal/:token" element={<InvoicePortalPage />} />
        <Route path="/client-portal/:token" element={<ClientPortalPage />} />
        <Route path="/unsubscribe/:token" element={<UnsubscribePage />} />
        {/* Phase 15: works logged in or out. */}
        <Route path="/accept-invite/:token" element={<AcceptInvitePage />} />
        <Route element={<ProtectedRoute />}>
          <Route element={<AppLayout />}>
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/invoices" element={<InvoiceListPage />} />
            <Route path="/invoices/new" element={<NewInvoicePage />} />
            <Route path="/invoices/recurring" element={<RecurringListPage />} />
            <Route path="/invoices/recurring/new" element={<RecurringFormPage key="new" />} />
            <Route path="/invoices/recurring/:id/edit" element={<RecurringFormPage key="edit" />} />
            <Route path="/invoices/:id" element={<InvoiceDetailPage />} />
            <Route path="/invoices/:id/review" element={<InvoiceReviewPage />} />
            <Route path="/estimates" element={<EstimateListPage />} />
            <Route path="/estimates/new" element={<EstimateFormPage key="new" />} />
            <Route path="/estimates/:id" element={<EstimateDetailPage />} />
            <Route path="/estimates/:id/edit" element={<EstimateFormPage key="edit" />} />
            <Route path="/expenses" element={<ExpenseListPage />} />
            <Route path="/expenses/:id" element={<ExpenseDetailPage />} />
            <Route path="/parties" element={<PartyListPage />} />
            <Route path="/parties/new" element={<PartyFormPage key="new" />} />
            <Route path="/parties/:id" element={<PartyDetailPage />} />
            <Route path="/parties/:id/edit" element={<PartyFormPage key="edit" />} />
            <Route path="/items" element={<ItemsPage />} />
            <Route path="/reports" element={<ReportsPage />} />
            <Route path="/consultant" element={<ConsultantPage />} />
            <Route element={<SettingsLayout />}>
              <Route path="/settings" element={<CompanyProfilePage />} />
              <Route path="/settings/invoice-settings" element={<InvoiceSettingsPage />} />
              {/* Renamed from Letterhead: keep old links and bookmarks working. */}
              <Route path="/settings/letterhead" element={<Navigate to="/settings/invoice-settings" replace />} />
              <Route path="/settings/invoice-defaults" element={<InvoiceDefaultsPage />} />
              <Route path="/settings/tax-rates" element={<TaxRatesPage />} />
              <Route path="/settings/reminders" element={<RemindersPage />} />
              <Route path="/settings/cash-flow" element={<CashFlowSettingsPage />} />
              <Route path="/settings/custom-fields" element={<CustomFieldsPage />} />
              <Route path="/settings/online-payments" element={<OnlinePaymentsPage />} />
              <Route path="/settings/team" element={<TeamPage />} />
              <Route path="/audit-log" element={<AuditLogPage />} />
            </Route>
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Routes>
      </Suspense>
    </>
  )
}

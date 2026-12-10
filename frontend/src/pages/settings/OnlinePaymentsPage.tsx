import { errorMessage } from '../../api/client'
import { useWorkspaceSettings } from '../../hooks/useSettings'
import { SettingsTabs } from './SettingsTabs'

/**
 * Settings → Online Payments (Phase 14). Read-only: Razorpay is switched on in the
 * server's .env. Only the PUBLIC key id is shown (masked); secrets never reach the browser.
 */
export default function OnlinePaymentsPage() {
  const { data: settings, isPending, isError, error } = useWorkspaceSettings()
  return (
    <>
      <SettingsTabs />
      <div className="page-header">
        <div>
          <h1>Online Payments</h1>
          <p className="muted">Let clients pay invoices online with Razorpay from the invoice link you send them.</p>
        </div>
      </div>
      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : (
        <section className="form-card settings-form" aria-labelledby="razorpay-heading">
          <h2 id="razorpay-heading">Razorpay</h2>
          <p>
            Status:{' '}
            {settings.razorpay_enabled ? (
              <span className="badge status-paid">Enabled</span>
            ) : (
              <span className="badge badge-archived">Disabled</span>
            )}
          </p>
          {settings.razorpay_enabled ? (
            <>
              <label className="field">
                <span>Key ID</span>
                <input type="text" value={settings.razorpay_key_id_masked ?? ''} readOnly aria-readonly="true" />
                <small className="muted">
                  The public key used by the payment window. Keys are managed in the server settings.
                </small>
              </label>
              <p className="muted small">
                Clients see a <strong>Pay Now</strong> button on unpaid receivable invoices in INR. Payments are
                recorded automatically when Razorpay confirms them.
              </p>
            </>
          ) : (
            <p>Contact your administrator to enable Razorpay in server settings.</p>
          )}
        </section>
      )}
    </>
  )
}

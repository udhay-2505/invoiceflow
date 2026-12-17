import { useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import { useEffect, useRef, useState } from 'react'
import { errorMessage } from '../../api/client'
import {
  createInvoiceRazorpayOrder,
  createPortalRazorpayOrder,
  verifyInvoicePayment,
  verifyPortalPayment,
} from '../../api/invoices'
import { INVOICES_KEY } from '../../hooks/useInvoices'
import { paymentsKey } from '../../hooks/usePayments'
import type {
  CheckoutVerification,
  Invoice,
  RazorpayOrderDetails,
  RazorpayPaymentResponse,
} from '../../types/api'

const CHECKOUT_SRC = 'https://checkout.razorpay.com/v1/checkout.js'
const NOT_ENABLED = 'Online payments are not enabled. Please contact us to pay via bank transfer or UPI.'
const NOT_ENABLED_STAFF =
  'Online payments are off. Set RAZORPAY_ENABLED=true and the Razorpay keys on the server (see Settings → Online Payments).'

interface RazorpayCheckout {
  open: () => void
}

interface RazorpayOptions {
  key: string
  /** Integer paise: Razorpay Checkout takes the amount in the currency's smallest unit. */
  amount: number
  currency: string
  order_id: string
  name: string
  description: string
  handler: (response: RazorpayPaymentResponse) => void
  prefill?: { email?: string }
  theme?: { color?: string }
  modal?: { ondismiss?: () => void }
}

declare global {
  interface Window {
    Razorpay?: new (options: RazorpayOptions) => RazorpayCheckout
  }
}

let checkoutScript: Promise<void> | null = null

/** Load Razorpay Checkout once, on first use (not on every page visit). */
function loadCheckout(): Promise<void> {
  if (window.Razorpay) return Promise.resolve()
  checkoutScript ??= new Promise<void>((resolve, reject) => {
    const script = document.createElement('script')
    script.src = CHECKOUT_SRC
    script.async = true
    script.onload = () => resolve()
    script.onerror = () => {
      checkoutScript = null
      script.remove()
      reject(new Error("Couldn't load the payment window. Check your connection and try again."))
    }
    document.body.appendChild(script)
  })
  return checkoutScript
}

type Message = { text: string; tone: 'success' | 'info' | 'error' }

/**
 * Opens Razorpay Checkout for an invoice's balance. The server creates the order (amount in
 * integer paise, passed to Checkout unchanged), and on success checks the signature,
 * confirms the payment with Razorpay and records it. If Razorpay hasn't confirmed the
 * capture yet, its webhook records it shortly: `onVerified(false)` lets the caller refresh.
 */
function RazorpayCheckoutButton({
  label,
  enabled,
  disabledMessage,
  createOrder,
  verify,
  onVerified,
  payeeName,
  description,
  successText,
}: {
  label: string
  enabled: boolean
  disabledMessage: string
  createOrder: () => Promise<RazorpayOrderDetails>
  verify: (response: RazorpayPaymentResponse) => Promise<CheckoutVerification>
  onVerified: (recorded: boolean) => void
  payeeName: string
  description: string
  successText: (recorded: boolean) => string
}) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<Message | null>(null)

  const handlePaymentSuccess = async (response: RazorpayPaymentResponse) => {
    try {
      const result = await verify(response)
      setMessage({ text: successText(result.recorded), tone: 'success' })
      onVerified(result.recorded)
    } catch (error) {
      setMessage({ text: errorMessage(error), tone: 'error' })
    } finally {
      setBusy(false)
    }
  }

  const handleClick = async () => {
    if (busy) return
    if (!enabled) {
      // Shown even when online payment is off: explain instead of starting a payment.
      setMessage({ text: disabledMessage, tone: 'info' })
      return
    }
    setBusy(true)
    setMessage(null)
    try {
      const order = await createOrder()
      await loadCheckout()
      if (!window.Razorpay) throw new Error("Couldn't load the payment window.")
      const checkout = new window.Razorpay({
        key: order.key_id,
        amount: order.amount_paise,
        currency: order.currency,
        order_id: order.razorpay_order_id,
        name: payeeName,
        description,
        handler: (response) => void handlePaymentSuccess(response),
        prefill: order.prefill_email ? { email: order.prefill_email } : undefined,
        theme: { color: '#1e3a5f' },
        modal: { ondismiss: () => setBusy(false) }, // closed without paying: nothing to do
      })
      checkout.open()
    } catch (error) {
      const text = !axios.isAxiosError(error) && error instanceof Error ? error.message : errorMessage(error)
      setMessage({ text, tone: 'error' })
      setBusy(false)
    }
  }

  return (
    <>
      <button type="button" className="btn-primary" disabled={busy} onClick={() => void handleClick()}>
        {busy ? (
          <>
            <span className="spinner" aria-hidden="true" />
            Opening payment…
          </>
        ) : (
          label
        )}
      </button>
      {message && (
        <p
          className={message.tone === 'error' ? 'form-error' : `portal-banner portal-banner-${message.tone}`}
          role={message.tone === 'error' ? 'alert' : 'status'}
        >
          {message.text}
        </p>
      )}
    </>
  )
}

/** Refetch now, and a few more times in case the webhook records the payment a bit later. */
function useRefreshSoon(refresh: () => void) {
  const timers = useRef<number[]>([])
  useEffect(() => () => timers.current.forEach((t) => window.clearTimeout(t)), [])
  return (recorded: boolean) => {
    refresh()
    if (recorded) return
    for (const delay of [3000, 8000, 20000]) timers.current.push(window.setTimeout(refresh, delay))
  }
}

/** Client portal "Pay now" (shown while something is due). */
export function PayNowButton({
  token,
  workspaceName,
  invoiceNumber,
  razorpayEnabled,
}: {
  token: string
  workspaceName: string
  invoiceNumber: string | null
  /** From the portal API; when false the button only explains how else to pay. */
  razorpayEnabled: boolean
}) {
  const queryClient = useQueryClient()
  const refreshSoon = useRefreshSoon(
    () => void queryClient.invalidateQueries({ queryKey: ['invoice-portal', token] }),
  )
  return (
    <RazorpayCheckoutButton
      label="Pay now"
      enabled={razorpayEnabled}
      disabledMessage={NOT_ENABLED}
      createOrder={() => createPortalRazorpayOrder(token)}
      verify={(response) => verifyPortalPayment(token, response)}
      onVerified={refreshSoon}
      payeeName={workspaceName}
      description={invoiceNumber ? `Invoice ${invoiceNumber}` : 'Invoice'}
      successText={() => 'Payment successful! Thank you.'}
    />
  )
}

/** In-app "Collect payment": take the client's payment through Razorpay Checkout here
 *  (e.g. on a call). Owner/admin only on the server. */
export function CollectPaymentButton({
  invoice,
  workspaceName,
  razorpayEnabled,
}: {
  invoice: Invoice
  workspaceName: string
  razorpayEnabled: boolean
}) {
  const queryClient = useQueryClient()
  const refreshSoon = useRefreshSoon(() => {
    void queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'detail', invoice.id] })
    void queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'list'] })
    void queryClient.invalidateQueries({ queryKey: paymentsKey(invoice.id) })
    void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
  })
  return (
    <RazorpayCheckoutButton
      label="Collect payment"
      enabled={razorpayEnabled}
      disabledMessage={NOT_ENABLED_STAFF}
      createOrder={() => createInvoiceRazorpayOrder(invoice.id)}
      verify={(response) => verifyInvoicePayment(invoice.id, response)}
      onVerified={refreshSoon}
      payeeName={workspaceName}
      description={invoice.invoice_number ? `Invoice ${invoice.invoice_number}` : 'Invoice'}
      successText={(recorded) =>
        recorded
          ? 'Payment received and recorded.'
          : 'Payment received. It will appear in the payments list in a moment.'
      }
    />
  )
}

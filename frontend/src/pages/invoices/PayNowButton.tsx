import { useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import { useEffect, useRef, useState } from 'react'
import { errorMessage } from '../../api/client'
import { createPortalRazorpayOrder, verifyPortalPayment } from '../../api/invoices'
import type { RazorpayPaymentResponse } from '../../types/api'

const CHECKOUT_SRC = 'https://checkout.razorpay.com/v1/checkout.js'

interface RazorpayCheckout {
  open: () => void
}

interface RazorpayOptions {
  key: string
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

/** Load Razorpay Checkout once, on first use (not on every portal visit). */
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

/**
 * Portal "Pay Now": creates a Razorpay order for the balance, opens Razorpay Checkout,
 * and on success has the server check the signature. The payment itself is recorded by
 * Razorpay's webhook, so the page refreshes a few times to pick it up.
 */
export function PayNowButton({
  token,
  workspaceName,
  invoiceNumber,
}: {
  token: string
  workspaceName: string
  invoiceNumber: string | null
}) {
  const queryClient = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<{ text: string; tone: 'success' | 'error' } | null>(null)
  const timers = useRef<number[]>([])

  useEffect(() => () => timers.current.forEach((t) => window.clearTimeout(t)), [])

  const refreshSoon = () => {
    const refresh = () => queryClient.invalidateQueries({ queryKey: ['invoice-portal', token] })
    void refresh()
    for (const delay of [3000, 8000, 20000]) timers.current.push(window.setTimeout(refresh, delay))
  }

  const handlePaymentSuccess = async (response: RazorpayPaymentResponse) => {
    try {
      await verifyPortalPayment(token, response)
      setMessage({ text: 'Payment successful! Thank you.', tone: 'success' })
      refreshSoon()
    } catch (error) {
      setMessage({ text: errorMessage(error), tone: 'error' })
    } finally {
      setBusy(false)
    }
  }

  const handlePayNow = async () => {
    if (busy) return
    setBusy(true)
    setMessage(null)
    try {
      const order = await createPortalRazorpayOrder(token)
      await loadCheckout()
      if (!window.Razorpay) throw new Error("Couldn't load the payment window.")
      const checkout = new window.Razorpay({
        key: order.key_id,
        amount: order.amount_paise,
        currency: order.currency,
        order_id: order.razorpay_order_id,
        name: workspaceName,
        description: invoiceNumber ? `Invoice ${invoiceNumber}` : 'Invoice',
        handler: (response) => void handlePaymentSuccess(response),
        prefill: order.prefill_email ? { email: order.prefill_email } : undefined,
        theme: { color: '#6366f1' },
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
      <button type="button" className="btn-primary" disabled={busy} onClick={() => void handlePayNow()}>
        {busy ? (
          <>
            <span className="spinner" aria-hidden="true" />
            Opening payment…
          </>
        ) : (
          'Pay Now'
        )}
      </button>
      {message && (
        <p
          className={message.tone === 'success' ? 'portal-banner portal-banner-success' : 'form-error'}
          role={message.tone === 'success' ? 'status' : 'alert'}
        >
          {message.text}
        </p>
      )}
    </>
  )
}

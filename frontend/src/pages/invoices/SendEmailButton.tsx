import axios from 'axios'
import { useCallback, useRef, useState } from 'react'
import { errorMessage } from '../../api/client'
import { Toast } from '../../components/shared/Toast'
import type { SendResult } from '../../types/api'

const NOT_CONFIGURED = 'Email not configured. Download the PDF and send it manually.'

function MailIcon() {
  return (
    <svg className="btn-icon" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
      <rect x="3" y="5" width="18" height="14" rx="2" fill="none" stroke="currentColor" strokeWidth="2" />
      <path d="m3 7 9 6 9-6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
    </svg>
  )
}

/**
 * "Send Invoice" / "Send estimate": the backend emails it to the party with the PDF
 * attached. If no email server is configured (503), the PDF is downloaded instead so the
 * user can send it themselves. Disabled while sending; a ref also blocks a second
 * request from a fast double-click before the disabled state renders.
 */
export function SendEmailButton({
  noun,
  partyEmail,
  alreadySent,
  send,
  downloadPdf,
  disabled = false,
}: {
  noun: 'Invoice' | 'Estimate'
  partyEmail: string
  /** Shows "Resend …" (it has been emailed before). */
  alreadySent: boolean
  send: () => Promise<SendResult>
  downloadPdf: () => Promise<void>
  disabled?: boolean
}) {
  const [sending, setSending] = useState(false)
  const [sentNow, setSentNow] = useState(false)
  const [toast, setToast] = useState<{ text: string; tone: 'success' | 'info' | 'error' } | null>(null)
  const dismiss = useCallback(() => setToast(null), [])
  const inFlight = useRef(false)

  const handleSend = async () => {
    if (inFlight.current) return
    inFlight.current = true
    setSending(true)
    setToast(null)
    try {
      const result = await send()
      setSentNow(true)
      setToast({ text: `${noun} sent to ${result.sent_to}`, tone: 'success' })
    } catch (error) {
      if (axios.isAxiosError(error) && error.response?.status === 503) {
        setToast({ text: NOT_CONFIGURED, tone: 'info' })
        try {
          await downloadPdf()
        } catch (downloadError) {
          setToast({ text: errorMessage(downloadError), tone: 'error' })
        }
      } else {
        setToast({ text: errorMessage(error), tone: 'error' })
      }
    } finally {
      inFlight.current = false
      setSending(false)
    }
  }

  const label = alreadySent || sentNow ? `Resend ${noun}` : `Send ${noun}`

  return (
    <>
      <span title={partyEmail ? undefined : 'Add an email to this party first'}>
        <button
          type="button"
          className="btn-primary btn-with-icon"
          disabled={!partyEmail || sending || disabled}
          aria-busy={sending}
          onClick={() => void handleSend()}
        >
          {sending ? (
            <>
              <span className="spinner" aria-hidden="true" />
              Sending…
            </>
          ) : (
            <>
              <MailIcon />
              {label}
            </>
          )}
        </button>
      </span>
      {toast && <Toast message={toast.text} tone={toast.tone} onDismiss={dismiss} />}
    </>
  )
}

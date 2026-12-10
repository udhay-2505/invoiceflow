import axios from 'axios'
import { useCallback, useState } from 'react'
import { downloadApiFile, getMailtoDraft } from '../../api/exports'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { Toast } from '../../components/shared/Toast'
import { useWorkspaceSettings } from '../../hooks/useSettings'
import type { SendResult } from '../../types/api'

const MANUAL_TOAST = 'PDF downloaded. Attach it to the email that just opened.'
const MANUAL_TIP =
  'Downloads the PDF and opens your email app with a pre-filled draft. Attach the PDF before sending.'

/** Open a mailto: URL in the user's mail app without leaving the page. */
function openMailto(url: string) {
  const link = document.createElement('a')
  link.href = url
  link.rel = 'noopener'
  document.body.appendChild(link)
  link.click()
  link.remove()
}

/**
 * "Send Email" + "Download & Email" for an invoice or estimate.
 *
 * Send Email: with an email server configured, the app sends it (PDF attached) after a
 * confirmation; without one (or if the server says 503 email_not_configured) it falls
 * back to the manual flow. Download & Email always uses the manual flow: download the
 * PDF, then open the user's mail app with a pre-filled draft.
 */
export function EmailButtons({
  kind,
  id,
  number,
  partyEmail,
  send,
  sending,
  onSent,
}: {
  kind: 'invoices' | 'estimates'
  id: string
  number: string
  partyEmail: string
  send: () => Promise<SendResult>
  sending: boolean
  onSent?: (result: SendResult) => void
}) {
  const configured = useWorkspaceSettings().data?.email_configured ?? false
  const [confirming, setConfirming] = useState(false)
  const [working, setWorking] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [toast, setToast] = useState<{ text: string; tone: 'success' | 'info' } | null>(null)
  const dismiss = useCallback(() => setToast(null), [])
  const noun = kind === 'invoices' ? 'Invoice' : 'Estimate'
  const busy = working || sending

  /** Download the PDF, then (after a moment) open the pre-filled draft. */
  const manualFlow = async (knownMailto?: string) => {
    setProblem(null)
    setWorking(true)
    try {
      const draft = await getMailtoDraft(kind, id)
      await downloadApiFile(draft.pdf_url, `${number || kind.slice(0, -1)}.pdf`)
      setTimeout(() => openMailto(knownMailto ?? draft.mailto_url), 1000)
      setToast({ text: MANUAL_TOAST, tone: 'info' })
    } catch (error) {
      setProblem(errorMessage(error))
    } finally {
      setWorking(false)
    }
  }

  const realSend = async () => {
    setProblem(null)
    try {
      const result = await send()
      setConfirming(false)
      setToast({ text: `${noun} emailed to ${result.sent_to}`, tone: 'success' })
      onSent?.(result)
    } catch (error) {
      const body = axios.isAxiosError(error) ? (error.response?.data as { mailto_url?: string } | undefined) : undefined
      if (axios.isAxiosError(error) && error.response?.status === 503) {
        // No email server after all: fall back to the manual flow.
        setConfirming(false)
        await manualFlow(body?.mailto_url)
        return
      }
      setProblem(errorMessage(error))
    }
  }

  const noEmailTip = partyEmail ? undefined : 'Add an email to this party first'

  return (
    <>
      <span title={noEmailTip}>
        <button
          type="button"
          className="btn-primary"
          disabled={!partyEmail || busy}
          onClick={() => {
            setProblem(null)
            if (configured) setConfirming(true)
            else void manualFlow()
          }}
        >
          {working ? 'Preparing…' : 'Send Email'}
        </button>
      </span>
      <span title={noEmailTip ?? MANUAL_TIP}>
        <button
          type="button"
          className="btn-secondary"
          disabled={!partyEmail || busy}
          onClick={() => void manualFlow()}
        >
          Download &amp; Email
        </button>
      </span>
      {problem && !confirming && (
        <span className="field-error inline-problem" role="alert">
          {problem}
        </span>
      )}
      {confirming && (
        <Modal title={`Send ${noun.toLowerCase()}?`} onClose={() => setConfirming(false)} closeDisabled={busy}>
          <p>
            Email {noun.toLowerCase()} {number} to <strong>{partyEmail}</strong>, with the PDF attached?
          </p>
          {problem && (
            <p className="form-error" role="alert">
              {problem}
            </p>
          )}
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={() => setConfirming(false)} disabled={busy}>
              Cancel
            </button>
            <button type="button" className="btn-primary" disabled={busy} onClick={() => void realSend()}>
              {sending ? 'Sending…' : 'Send'}
            </button>
          </div>
        </Modal>
      )}
      {toast && <Toast message={toast.text} tone={toast.tone} onDismiss={dismiss} />}
    </>
  )
}

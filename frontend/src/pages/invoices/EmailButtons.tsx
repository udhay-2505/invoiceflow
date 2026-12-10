import { useQuery } from '@tanstack/react-query'
import axios from 'axios'
import { useCallback, useState } from 'react'
import { fetchApiFile, getMailtoDraft, saveFile } from '../../api/exports'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { Toast } from '../../components/shared/Toast'
import { useWorkspaceSettings } from '../../hooks/useSettings'
import type { MailtoDraft, SendResult } from '../../types/api'

const MANUAL_TOAST = 'PDF downloaded. Attach it to the email that just opened.'
const MANUAL_TIP =
  'Downloads the PDF and opens your email app with a pre-filled draft. Attach the PDF before sending.'

/**
 * The mailto: draft, fetched when the page loads so the click handler can use it
 * synchronously (browsers only let a page open the mail app from inside the click itself).
 * null when the party has no email address. Keyed under the record's detail key, so
 * editing the invoice/estimate refreshes it.
 */
function useMailtoDraft(kind: 'invoices' | 'estimates', id: string, enabled: boolean) {
  return useQuery({
    queryKey: [kind, 'detail', id, 'mailto'],
    enabled,
    retry: false,
    queryFn: async (): Promise<MailtoDraft | null> => {
      try {
        return await getMailtoDraft(kind, id)
      } catch (error) {
        if (axios.isAxiosError(error) && error.response?.status === 422) return null // no party email
        throw error
      }
    },
  })
}

/** The PDF itself, fetched into memory as soon as the draft is known, so the click can
 * save it without waiting on the network. */
function usePdfFile(kind: 'invoices' | 'estimates', id: string, draft: MailtoDraft | null) {
  return useQuery({
    queryKey: [kind, 'detail', id, 'pdf-file'],
    enabled: Boolean(draft),
    retry: false,
    refetchOnWindowFocus: false,
    queryFn: () => fetchApiFile(draft!.pdf_url, `${kind.slice(0, -1)}.pdf`),
  })
}

/**
 * "Send Email" + "Download & Email" for an invoice or estimate.
 *
 * Download & Email (and Send Email when no email server is configured) is fully
 * synchronous: it saves the PDF and opens the pre-filled mailto: draft inside the click,
 * using the draft and PDF fetched on page load (no await, fetch or timer in the click:
 * browsers only open the mail app from the click itself, and a mailto: navigation would
 * cancel a PDF download that was still loading). With an email server, Send Email asks
 * for confirmation and the app sends it with the PDF attached; if the server turns out
 * not to be configured (503), the dialog offers Download & Email instead.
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
  const draft = useMailtoDraft(kind, id, Boolean(partyEmail))
  const mailtoData = draft.data ?? null
  const pdf = usePdfFile(kind, id, mailtoData)
  const ready = Boolean(mailtoData && pdf.data)
  const [confirming, setConfirming] = useState(false)
  const [notConfigured, setNotConfigured] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [toast, setToast] = useState<{ text: string; tone: 'success' | 'info' } | null>(null)
  const dismiss = useCallback(() => setToast(null), [])
  const noun = kind === 'invoices' ? 'Invoice' : 'Estimate'

  /** Synchronous: no await, fetch or timer between the click and opening the mail app. */
  const handleDownloadAndEmail = () => {
    if (!mailtoData || !pdf.data) return
    saveFile(pdf.data)
    window.location.href = mailtoData.mailto_url
    setConfirming(false)
    setNotConfigured(false)
    setToast({ text: MANUAL_TOAST, tone: 'info' })
  }

  const handleSendEmail = () => {
    setProblem(null)
    if (configured) {
      setNotConfigured(false)
      setConfirming(true)
    } else {
      handleDownloadAndEmail()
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
      if (axios.isAxiosError(error) && error.response?.status === 503) {
        // No email server after all. The click is spent, so the mail app can't be opened
        // from here: offer Download & Email (a new click) in the dialog.
        setNotConfigured(true)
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
          disabled={!partyEmail || sending || (!configured && !ready)}
          onClick={handleSendEmail}
        >
          Send Email
        </button>
      </span>
      {mailtoData && (
        <span title={MANUAL_TIP}>
          <button type="button" className="btn-secondary" disabled={!ready} onClick={handleDownloadAndEmail}>
            Download &amp; Email
          </button>
        </span>
      )}
      {(draft.isError || pdf.isError) && (
        <span className="field-error inline-problem" role="alert">
          {errorMessage(draft.error ?? pdf.error)}
        </span>
      )}
      {problem && !confirming && (
        <span className="field-error inline-problem" role="alert">
          {problem}
        </span>
      )}
      {confirming && (
        <Modal title={`Send ${noun.toLowerCase()}?`} onClose={() => setConfirming(false)} closeDisabled={sending}>
          {notConfigured ? (
            <>
              <p>
                No email server is configured, so InvoiceFlow can&apos;t send it for you. Use{' '}
                <strong>Download &amp; Email</strong> to send it from your own email app.
              </p>
              <div className="form-actions">
                <button type="button" className="btn-secondary" onClick={() => setConfirming(false)}>
                  Cancel
                </button>
                <button type="button" className="btn-primary" disabled={!ready} onClick={handleDownloadAndEmail}>
                  Download &amp; Email
                </button>
              </div>
            </>
          ) : (
            <>
              <p>
                Email {noun.toLowerCase()} {number} to <strong>{partyEmail}</strong>, with the PDF attached?
              </p>
              {problem && (
                <p className="form-error" role="alert">
                  {problem}
                </p>
              )}
              <div className="form-actions">
                <button type="button" className="btn-secondary" onClick={() => setConfirming(false)} disabled={sending}>
                  Cancel
                </button>
                <button type="button" className="btn-primary" disabled={sending} onClick={() => void realSend()}>
                  {sending ? 'Sending…' : 'Send'}
                </button>
              </div>
            </>
          )}
        </Modal>
      )}
      {toast && <Toast message={toast.text} tone={toast.tone} onDismiss={dismiss} />}
    </>
  )
}

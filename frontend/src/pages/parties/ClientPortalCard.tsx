import { useCallback, useState } from 'react'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { Toast } from '../../components/shared/Toast'
import { useParty, usePortalLink } from '../../hooks/useParties'

function fullUrl(path: string): string {
  return `${window.location.origin}${path}`
}

/**
 * A party's client portal link: one URL where the client sees every invoice you issued
 * them. Generate / copy / regenerate (the old link stops working) / revoke.
 */
export function ClientPortalCard({ partyId, compact = false }: { partyId: string; compact?: boolean }) {
  const { data: party } = useParty(partyId)
  const { generate, revoke } = usePortalLink(partyId)
  const [confirm, setConfirm] = useState<'regenerate' | 'revoke' | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const dismiss = useCallback(() => setToast(null), [])
  const busy = generate.isPending || revoke.isPending
  const link = party?.portal_url ? fullUrl(party.portal_url) : null

  const copy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url)
      setToast('Portal link copied to the clipboard.')
    } catch {
      setProblem(`Couldn't copy automatically. The link is: ${url}`)
    }
  }

  const run = async (work: () => Promise<unknown>, success: string) => {
    setProblem(null)
    try {
      await work()
      setToast(success)
    } catch (error) {
      setProblem(errorMessage(error))
    }
  }

  return (
    <section className={compact ? 'card card-wide' : 'card'} aria-labelledby={`portal-${partyId}`}>
      <h2 id={`portal-${partyId}`}>Client portal</h2>
      <p className="muted small">
        One private link where {party?.display_name ?? 'this party'} can see every invoice you've issued them, what's
        paid and what's outstanding. Valid for 90 days.
      </p>
      {link ? (
        <>
          <div className="portal-link-row">
            <input readOnly value={link} aria-label="Client portal link" onFocus={(e) => e.target.select()} />
            <button type="button" className="btn-secondary btn-small" onClick={() => copy(link)}>
              Copy Portal Link
            </button>
          </div>
          {party?.portal_token_created_at && (
            <p className="muted small">
              Created {new Date(party.portal_token_created_at).toLocaleDateString('en-IN', { dateStyle: 'medium' })}
            </p>
          )}
          <div className="action-links">
            <button type="button" className="btn-link" disabled={busy} onClick={() => setConfirm('regenerate')}>
              Regenerate Link
            </button>
            <button type="button" className="btn-link danger" disabled={busy} onClick={() => setConfirm('revoke')}>
              Revoke
            </button>
          </div>
        </>
      ) : (
        <button
          type="button"
          className="btn-secondary"
          disabled={busy || !party}
          onClick={() =>
            run(async () => {
              const result = await generate.mutateAsync()
              await copy(fullUrl(result.portal_url)).catch(() => undefined)
            }, 'Portal link created and copied.')
          }
        >
          {generate.isPending ? 'Generating…' : 'Generate Portal Link'}
        </button>
      )}
      {problem && (
        <p className="form-error" role="alert">
          {problem}
        </p>
      )}

      {confirm && (
        <Modal
          title={confirm === 'regenerate' ? 'Regenerate portal link?' : 'Revoke portal link?'}
          onClose={() => setConfirm(null)}
          closeDisabled={busy}
        >
          <p>
            {confirm === 'regenerate'
              ? 'A new link is created and the current one stops working immediately.'
              : 'The current link stops working immediately. You can generate a new one later.'}
          </p>
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={() => setConfirm(null)} disabled={busy}>
              Cancel
            </button>
            <button
              type="button"
              className={confirm === 'revoke' ? 'btn-delete' : 'btn-primary'}
              disabled={busy}
              onClick={() => {
                const action = confirm
                setConfirm(null)
                void run(
                  () => (action === 'revoke' ? revoke.mutateAsync() : generate.mutateAsync()),
                  action === 'revoke' ? 'Portal link revoked.' : 'New portal link created.',
                )
              }}
            >
              {confirm === 'regenerate' ? 'Regenerate' : 'Revoke'}
            </button>
          </div>
        </Modal>
      )}
      {toast && <Toast message={toast} tone="success" onDismiss={dismiss} />}
    </section>
  )
}

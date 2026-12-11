/** Floating AI Consultant button + slide-in panel on every signed-in page (Phase 17E).
 * Cmd/Ctrl+K toggles it; Esc closes it. The red badge counts suggestions specific to the
 * business's current state (cash shortfall, overdue invoices…) not seen yet. */
import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { useConsultantEnabled, useSuggestions } from '../../hooks/useConsultant'
import { ConsultantChat } from './ConsultantChat'
import { markSeen, notableQuestions, seenSignature } from './consultantBadge'

export function ConsultantLauncher() {
  const enabled = useConsultantEnabled()
  const onPage = useLocation().pathname.startsWith('/consultant')
  const [open, setOpen] = useState(false)
  const suggestions = useSuggestions(enabled)
  const notable = notableQuestions(suggestions.data)
  const signature = notable.join('|')
  const [seen, setSeen] = useState(seenSignature)
  const unread = notable.length > 0 && signature !== seen ? notable.length : 0

  const show = (next: boolean) => {
    setOpen(next)
    if (next && signature) {
      markSeen(signature)
      setSeen(signature)
    }
  }

  useEffect(() => {
    if (!enabled) return
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setOpen((o) => !o)
      } else if (e.key === 'Escape') {
        setOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [enabled])

  if (!enabled || onPage) return null
  return (
    <>
      {!open && (
        <button
          type="button"
          className="consultant-fab"
          onClick={() => show(true)}
          aria-label={`Open AI Business Consultant${unread ? ` (${unread} new suggestion${unread === 1 ? '' : 's'})` : ''}`}
          title="AI Business Consultant (Ctrl+K)"
        >
          <svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" focusable="false">
            <path
              d="M4.5 6.5h10a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H9.5l-4 3.5v-3.5h-1a2 2 0 0 1-2-2v-6a2 2 0 0 1 2-2z"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinejoin="round"
              strokeLinecap="round"
            />
            <path d="M19.5 1.5l.9 2.1 2.1.9-2.1.9-.9 2.1-.9-2.1-2.1-.9 2.1-.9z" fill="currentColor" />
          </svg>
          {unread > 0 && (
            <span className="consultant-fab-badge" aria-hidden="true">
              {unread}
            </span>
          )}
        </button>
      )}
      {open && (
        <div className="consultant-overlay" onClick={() => setOpen(false)}>
          <aside className="consultant-drawer" role="dialog" aria-modal="false" onClick={(e) => e.stopPropagation()}>
            <ConsultantChat variant="panel" onClose={() => setOpen(false)} />
          </aside>
        </div>
      )}
    </>
  )
}

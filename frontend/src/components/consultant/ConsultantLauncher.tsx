/** Floating AI Consultant button + slide-in panel on every signed-in page (Phase 17E).
 * Cmd/Ctrl+K toggles it; Esc closes it. The red badge counts suggestions specific to the
 * business's current state (cash shortfall, overdue invoices…) not seen yet. */
import { Sparkles } from 'lucide-react'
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
          <Sparkles size={18} strokeWidth={1.75} aria-hidden="true" />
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

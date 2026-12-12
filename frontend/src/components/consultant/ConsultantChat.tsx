/** The AI Business Consultant chat (Phase 17E): shared by the slide-in panel and /consultant. */
import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { errorMessage } from '../../api/client'
import { useMe } from '../../hooks/useAuth'
import {
  rateLimitMinutes,
  useClearConversation,
  useConversation,
  useSendMessage,
} from '../../hooks/useConsultant'
import type { ConsultantMessage } from '../../types/consultant'
import { formatDate, isoDate } from '../../utils/dates'
import { PageSkeleton } from '../ui/Skeleton'
import { Sparkles, X } from 'lucide-react'

const MAX_LENGTH = 2000
const COUNTER_FROM = 1800
const CHIPS_UNTIL_QUESTIONS = 3
const TIME = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' })

/** Minimal, safe formatting for replies: **bold**, "- " / "* " / "1. " list lines and
 * paragraphs. Everything is rendered as React text (never HTML). */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**') && part.length > 4 ? <strong key={i}>{part.slice(2, -2)}</strong> : part,
  )
}

function Formatted({ text }: { text: string }) {
  const blocks: ReactNode[] = []
  let list: { ordered: boolean; items: string[] } | null = null
  const flush = () => {
    if (!list) return
    const items = list.items.map((item, i) => <li key={i}>{inline(item)}</li>)
    blocks.push(list.ordered ? <ol key={blocks.length}>{items}</ol> : <ul key={blocks.length}>{items}</ul>)
    list = null
  }
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    const bullet = /^[-*•]\s+(.*)$/.exec(line)
    const numbered = /^\d+[.)]\s+(.*)$/.exec(line)
    if (bullet || numbered) {
      const ordered = !!numbered
      if (!list || list.ordered !== ordered) {
        flush()
        list = { ordered, items: [] }
      }
      list.items.push((bullet ?? numbered)![1])
    } else {
      flush()
      if (line) blocks.push(<p key={blocks.length}>{inline(line.replace(/^#+\s*/, ''))}</p>)
    }
  }
  flush()
  return <>{blocks}</>
}

function Message({ message }: { message: ConsultantMessage }) {
  const when = TIME.format(new Date(message.timestamp))
  if (message.role === 'user') {
    return (
      <li className="chat-row chat-row-user">
        <div className="chat-bubble chat-bubble-user" title={when}>
          {message.content}
        </div>
      </li>
    )
  }
  return (
    <li className="chat-row chat-row-assistant">
      <span className="chat-avatar" aria-hidden="true">
        <Sparkles size={14} />
      </span>
      <div>
        <div className="chat-bubble chat-bubble-assistant" title={when}>
          <span className="sr-only">Consultant: </span>
          <Formatted text={message.content} />
        </div>
        <div className="chat-source">Based on your financial data</div>
      </div>
    </li>
  )
}

export function ConsultantChat({ variant, onClose }: { variant: 'panel' | 'page'; onClose?: () => void }) {
  const titleId = useId()
  const workspaceName = useMe().data?.workspace.name ?? 'Your business'
  const conversation = useConversation()
  const send = useSendMessage()
  const clear = useClearConversation()
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState<string | null>(null)
  const [failed, setFailed] = useState<{ message: string; rateMinutes: number | null; text: string } | null>(null)
  const [today] = useState(() => isoDate(new Date()))
  const listRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  const messages = conversation.data?.messages ?? []
  const asked = messages.filter((m) => m.role === 'user').length
  const showChips = asked < CHIPS_UNTIL_QUESTIONS
  const busy = send.isPending

  const ask = (text: string) => {
    const message = text.trim()
    if (!message || busy || message.length > MAX_LENGTH) return
    setFailed(null)
    setPending(message)
    setDraft('')
    send.mutate(message, {
      onSuccess: (result) => {
        if (result.error) setFailed({ message, rateMinutes: null, text: 'Something went wrong. Please try again.' })
      },
      onError: (error) => {
        const minutes = rateLimitMinutes(error)
        setFailed({
          message,
          rateMinutes: minutes,
          text:
            minutes !== null
              ? `You've asked 20 questions this hour. Try again in ${minutes} minute${minutes === 1 ? '' : 's'}.`
              : errorMessage(error) || 'Something went wrong. Please try again.',
        })
      },
      onSettled: () => setPending(null),
    })
  }

  // Keep the latest message in view.
  useLayoutEffect(() => {
    const el = listRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages.length, pending, failed])

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  // Grow with the text; CSS max-height caps it at 3 rows (then it scrolls).
  useLayoutEffect(() => {
    const el = inputRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`
  }, [draft])

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      ask(draft)
    }
  }

  const onClear = () => {
    if (window.confirm('Clear this conversation? The consultant will forget it.')) {
      setFailed(null)
      clear.mutate()
    }
  }

  const empty = messages.length === 0 && !pending
  const chips = conversation.data?.suggested_questions ?? []

  return (
    <section className={`consultant consultant-${variant}`} aria-labelledby={titleId}>
      <header className="consultant-header">
        <div>
          <h2 id={titleId}>AI Business Consultant</h2>
          <p className="muted small">Based on data as of {formatDate(today)}</p>
        </div>
        <div className="consultant-header-actions">
          <button
            type="button"
            className="icon-button"
            onClick={onClear}
            disabled={messages.length === 0 || clear.isPending}
            aria-label="Clear conversation"
            title="Clear conversation"
          >
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
              <path
                d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
          {onClose && (
            <button type="button" className="icon-button" onClick={onClose} aria-label="Close consultant" title="Close (Esc)">
              <X size={16} aria-hidden="true" />
            </button>
          )}
        </div>
      </header>

      <div className="consultant-body" ref={listRef}>
        {conversation.isPending ? (
          <PageSkeleton variant="lines" />
        ) : conversation.isError ? (
          <p className="form-error">{errorMessage(conversation.error)}</p>
        ) : (
          <>
            {empty && (
              <div className="consultant-empty">
                <span className="consultant-empty-icon" aria-hidden="true">
                  <Sparkles size={18} />
                </span>
                <h3>
                  {workspaceName}
                  <span>Your AI Financial Advisor</span>
                </h3>
                <p className="muted">
                  Ask me anything about your business finances — revenue trends, cash flow, overdue invoices, client
                  insights, or what to focus on next.
                </p>
              </div>
            )}
            {conversation.data && !conversation.data.has_data && (
              <p className="consultant-notice" role="status">
                Add some invoices first so I can give you meaningful insights about your business.
              </p>
            )}
            {messages.length > 0 && (
              <ol className="chat-list" aria-label="Conversation" aria-live="polite">
                {messages.map((m, i) => (
                  <Message key={`${m.timestamp}-${i}`} message={m} />
                ))}
                {pending && (
                  <li className="chat-row chat-row-user">
                    <div className="chat-bubble chat-bubble-user">{pending}</div>
                  </li>
                )}
              </ol>
            )}
            {messages.length === 0 && pending && (
              <ol className="chat-list" aria-label="Conversation">
                <li className="chat-row chat-row-user">
                  <div className="chat-bubble chat-bubble-user">{pending}</div>
                </li>
              </ol>
            )}
            {busy && (
              <div className="chat-row chat-row-assistant" role="status" aria-label="Thinking">
                <span className="chat-avatar" aria-hidden="true">
                  <Sparkles size={14} />
                </span>
                <div className="chat-bubble chat-bubble-assistant chat-typing" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </div>
              </div>
            )}
            {failed && (
              <div className="consultant-error" role="alert">
                <span>{failed.text}</span>
                {failed.rateMinutes === null && (
                  <button type="button" className="btn-secondary btn-small" onClick={() => ask(failed.message)}>
                    Retry
                  </button>
                )}
              </div>
            )}
            {showChips && chips.length > 0 && !busy && (
              <div className="consultant-chips" role="group" aria-label="Suggested questions">
                {chips.map((q) => (
                  <button key={q} type="button" className="chip" onClick={() => ask(q)}>
                    {q}
                  </button>
                ))}
              </div>
            )}
          </>
        )}
      </div>

      <form
        className="consultant-input"
        onSubmit={(e) => {
          e.preventDefault()
          ask(draft)
        }}
      >
        <label className="sr-only" htmlFor={`${titleId}-input`}>
          Ask the consultant
        </label>
        <textarea
          id={`${titleId}-input`}
          ref={inputRef}
          rows={1}
          value={draft}
          maxLength={MAX_LENGTH}
          placeholder="Ask about revenue, cash flow, clients…"
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
        />
        <button type="submit" className="btn-primary" disabled={!draft.trim() || busy} aria-label="Send">
          Send
        </button>
        {draft.length >= COUNTER_FROM && (
          <span className={`consultant-counter${draft.length >= MAX_LENGTH ? ' over' : ''}`} aria-live="polite">
            {draft.length} / {MAX_LENGTH}
          </span>
        )}
      </form>
    </section>
  )
}

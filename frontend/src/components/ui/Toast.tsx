import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { ToastContext, useToast, type ToastApi, type ToastItem, type ToastTone } from './toastContext'

/** Success, info and warning leave after 4 s; errors stay until closed. */
const AUTO_DISMISS_MS = 4000
const ICONS = { success: CheckCircle2, error: XCircle, info: Info, warning: AlertTriangle }

function ToastCard({ item, dismiss }: { item: ToastItem; dismiss: (id: number) => void }) {
  const Icon = ICONS[item.tone]
  const onClose = () => dismiss(item.id)
  useEffect(() => {
    if (item.tone === 'error') return
    const handle = setTimeout(() => dismiss(item.id), AUTO_DISMISS_MS)
    return () => clearTimeout(handle)
  }, [item.id, item.tone, dismiss])
  return (
    <div className={`ui-toast ui-toast-${item.tone}`} role={item.tone === 'error' ? 'alert' : 'status'}>
      <Icon className="ui-toast-icon" size={16} aria-hidden="true" />
      <div className="ui-toast-text">
        <p className="ui-toast-title">{item.title}</p>
        {item.description && <p className="ui-toast-description">{item.description}</p>}
      </div>
      <button type="button" className="ui-btn-icon" aria-label="Dismiss" onClick={onClose}>
        <X size={14} aria-hidden="true" />
      </button>
    </div>
  )
}

/** Top-right toast stack (newest on top, at most 3 visible). Wrap the app once. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([])
  const nextId = useRef(1)
  const itemsRef = useRef(items)
  useLayoutEffect(() => {
    itemsRef.current = items
  }, [items])

  const dismiss = useCallback((id: number, notify = true) => {
    const item = itemsRef.current.find((t) => t.id === id)
    setItems((current) => current.filter((t) => t.id !== id))
    if (notify) item?.onClose?.()
  }, [])

  const show = useCallback((toast: Omit<ToastItem, 'id'>) => {
    const id = nextId.current++
    setItems((current) => [...current, { ...toast, id }])
    return id
  }, [])

  const api = useMemo<ToastApi>(
    () => ({
      show,
      dismiss,
      success: (title, description) => show({ tone: 'success', title, description }),
      error: (title, description) => show({ tone: 'error', title, description }),
      info: (title, description) => show({ tone: 'info', title, description }),
      warning: (title, description) => show({ tone: 'warning', title, description }),
    }),
    [show, dismiss],
  )

  return (
    <ToastContext.Provider value={api}>
      {children}
      {createPortal(
        <div className="ui-toast-stack" aria-live="polite">
          {items.map((item) => (
            <ToastCard key={item.id} item={item} dismiss={dismiss} />
          ))}
        </div>,
        document.body,
      )}
    </ToastContext.Provider>
  )
}

/**
 * Declarative toast: shows `message` while rendered and calls `onDismiss` when it times out
 * or is closed. (Same props as the pre-Phase 18 Toast, so existing pages keep working.)
 */
export function Toast({
  message,
  tone = 'error',
  onDismiss,
}: {
  message: string
  tone?: ToastTone
  onDismiss: () => void
  /** Ignored: success/info leave after 4 s, errors stay until closed. */
  durationMs?: number
}) {
  const { show, dismiss } = useToast()
  const onDismissRef = useRef(onDismiss)
  useLayoutEffect(() => {
    onDismissRef.current = onDismiss
  }, [onDismiss])
  useEffect(() => {
    const id = show({ tone, title: message, onClose: () => onDismissRef.current() })
    return () => dismiss(id, false)
  }, [message, tone, show, dismiss])
  return null
}

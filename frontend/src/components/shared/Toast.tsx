import { useEffect } from 'react'

/** A small transient message, bottom-right. Render while `message` is set. */
export function Toast({
  message,
  tone = 'error',
  onDismiss,
  durationMs = 5000,
}: {
  message: string
  tone?: 'error' | 'info' | 'success'
  onDismiss: () => void
  durationMs?: number
}) {
  useEffect(() => {
    const handle = setTimeout(onDismiss, durationMs)
    return () => clearTimeout(handle)
  }, [message, onDismiss, durationMs])

  return (
    <div className={`toast toast-${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
      <span>{message}</span>
      <button type="button" className="toast-close" aria-label="Dismiss" onClick={onDismiss}>
        ✕
      </button>
    </div>
  )
}

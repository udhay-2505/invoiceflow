import { X } from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'

/**
 * Accessible modal on the native <dialog>: focus is trapped, Escape closes it and the
 * page behind is inert. Render it only while open; unmounting closes it. The backdrop
 * fades in and the card slides up (both off under prefers-reduced-motion).
 */
export function Modal({
  title,
  onClose,
  children,
  closeDisabled = false,
  wide = false,
  className = '',
}: {
  title: string
  onClose: () => void
  children: ReactNode
  /** e.g. while a request is in flight */
  closeDisabled?: boolean
  /** 720px instead of 560px, for forms with tables. */
  wide?: boolean
  /** Extra class on the <dialog>, e.g. for a wider layout. */
  className?: string
}) {
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = ref.current
    if (dialog && !dialog.open) dialog.showModal()
    return () => dialog?.close()
  }, [])

  return (
    <dialog
      ref={ref}
      className={`modal ui-modal${wide ? ' ui-modal-wide' : ''}${className ? ` ${className}` : ''}`}
      aria-labelledby="modal-title"
      onCancel={(e) => {
        e.preventDefault() // Escape: close through React state instead
        if (!closeDisabled) onClose()
      }}
    >
      <header className="ui-modal-header">
        <h2 id="modal-title">{title}</h2>
        <button type="button" className="ui-btn-icon" aria-label="Close" onClick={onClose} disabled={closeDisabled}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      <div className="ui-modal-body">{children}</div>
    </dialog>
  )
}

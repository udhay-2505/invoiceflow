import { useEffect, useRef, type ReactNode } from 'react'

/**
 * Accessible modal on the native <dialog>: focus is trapped, Escape closes it and the
 * page behind is inert. Render it only while open; unmounting closes it.
 */
export function Modal({
  title,
  onClose,
  children,
  closeDisabled = false,
}: {
  title: string
  onClose: () => void
  children: ReactNode
  /** e.g. while a request is in flight */
  closeDisabled?: boolean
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
      className="modal"
      aria-labelledby="modal-title"
      onCancel={(e) => {
        e.preventDefault() // Escape: close through React state instead
        if (!closeDisabled) onClose()
      }}
    >
      <header className="modal-header">
        <h2 id="modal-title">{title}</h2>
        <button
          type="button"
          className="btn-link"
          aria-label="Close"
          onClick={onClose}
          disabled={closeDisabled}
        >
          ✕
        </button>
      </header>
      <div className="modal-body">{children}</div>
    </dialog>
  )
}

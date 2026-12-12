import { MoreHorizontal } from 'lucide-react'
import { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import type { Invoice } from '../../types/api'
import { hasPayments } from './format'

export type RowAction = 'view' | 'archive' | 'restore' | 'delete'

const MENU_WIDTH = 176
const GAP = 4
const EDGE = 8

/**
 * The "⋯" button for one invoice row, plus its menu when `open`.
 *
 * Open/close state lives in the list (one openMenuId), so at most one menu exists at a
 * time. The menu renders in a portal with position: fixed, placed from the button's
 * getBoundingClientRect(), so the table's overflow container can never clip it. The list
 * closes it on outside mousedown, Escape, scroll and resize.
 */
export function RowActionsMenu({
  invoice,
  open,
  onToggle,
  onAction,
}: {
  invoice: Invoice
  open: boolean
  onToggle: () => void
  onAction: (action: RowAction) => void
}) {
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const [position, setPosition] = useState<{ top: number; left: number } | null>(null)

  // Measure before paint: below the button, right-aligned; flip above if no room below.
  useLayoutEffect(() => {
    if (!open || !triggerRef.current || !menuRef.current) {
      setPosition(null)
      return
    }
    const rect = triggerRef.current.getBoundingClientRect()
    const height = menuRef.current.offsetHeight
    let top = rect.bottom + GAP
    if (top + height > window.innerHeight - EDGE && rect.top - GAP - height >= EDGE) {
      top = rect.top - GAP - height
    }
    const left = Math.min(
      Math.max(EDGE, rect.right - MENU_WIDTH),
      window.innerWidth - MENU_WIDTH - EDGE,
    )
    setPosition({ top, left })
    menuRef.current.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus()
  }, [open])

  const label = invoice.invoice_number ? `invoice ${invoice.invoice_number}` : 'this invoice'
  const canDelete = invoice.review_status === 'confirmed' && !hasPayments(invoice)
  const confirmed = invoice.review_status === 'confirmed'

  const onMenuKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(
      menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [],
    )
    const index = items.indexOf(document.activeElement as HTMLButtonElement)
    const move = (next: number) => {
      event.preventDefault()
      items[(next + items.length) % items.length]?.focus()
    }
    if (event.key === 'ArrowDown') move(index + 1)
    else if (event.key === 'ArrowUp') move(index - 1)
    else if (event.key === 'Home') move(0)
    else if (event.key === 'End') move(items.length - 1)
  }

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className={`row-menu-trigger${open ? ' is-open' : ''}`}
        aria-label={`Actions for ${label}`}
        aria-haspopup="menu"
        aria-expanded={open}
        data-row-menu-trigger={invoice.id}
        onClick={(event) => {
          event.stopPropagation() // don't open the invoice
          onToggle()
        }}
      >
        <MoreHorizontal size={16} aria-hidden="true" />
      </button>

      {open &&
        createPortal(
          <div
            ref={menuRef}
            className="row-menu-popover"
            role="menu"
            aria-label={`Actions for ${label}`}
            data-row-menu=""
            style={{
              top: position?.top ?? 0,
              left: position?.left ?? 0,
              width: MENU_WIDTH,
              visibility: position ? 'visible' : 'hidden', // hidden until measured
            }}
            onKeyDown={onMenuKeyDown}
            // Portal events still bubble through the React tree: keep clicks off the row.
            onClick={(event) => event.stopPropagation()}
          >
            <button type="button" role="menuitem" className="menu-item" onClick={() => onAction('view')}>
              View invoice
            </button>
            {confirmed &&
              (invoice.is_archived ? (
                <button type="button" role="menuitem" className="menu-item" onClick={() => onAction('restore')}>
                  Restore
                </button>
              ) : (
                <button type="button" role="menuitem" className="menu-item" onClick={() => onAction('archive')}>
                  Archive
                </button>
              ))}
            {canDelete && (
              <button type="button" role="menuitem" className="menu-item danger" onClick={() => onAction('delete')}>
                Delete
              </button>
            )}
          </div>,
          document.body,
        )}
    </>
  )
}

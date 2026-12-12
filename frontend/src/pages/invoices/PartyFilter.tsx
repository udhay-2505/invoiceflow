import { useEffect, useId, useRef, useState } from 'react'
import { useParties, useParty } from '../../hooks/useParties'
import { X } from 'lucide-react'

/**
 * Searchable party filter for the invoice list. Type to search the workspace's parties,
 * pick one; the selection shows as a removable chip. The value is a party id ('' = all),
 * so it lives in the URL like every other filter.
 */
export function PartyFilter({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const [term, setTerm] = useState('')
  const [debounced, setDebounced] = useState('')
  const [open, setOpen] = useState(false)
  const listId = useId()
  const wrapRef = useRef<HTMLDivElement>(null)
  const selected = useParty(value || undefined).data

  useEffect(() => {
    const handle = setTimeout(() => setDebounced(term.trim()), 250)
    return () => clearTimeout(handle)
  }, [term])

  // Close the suggestions when focus or a click goes elsewhere.
  useEffect(() => {
    if (!open) return
    const onDown = (event: MouseEvent) => {
      if (!wrapRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [open])

  const { data, isFetching } = useParties({ search: debounced || undefined, page_size: 8 })
  const results = open ? (data?.data ?? []) : []

  if (value) {
    return (
      <span className="filter-chip" title="Filtered by party">
        Party: <strong>{selected?.display_name ?? '…'}</strong>
        <button type="button" aria-label="Clear party filter" onClick={() => onChange('')}>
          <X size={12} aria-hidden="true" />
        </button>
      </span>
    )
  }

  return (
    <div className="party-filter" ref={wrapRef}>
      <input
        type="search"
        placeholder="Party…"
        aria-label="Filter by party"
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        value={term}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setTerm(e.target.value)
          setOpen(true)
        }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setOpen(false)
          if (e.key === 'ArrowDown') {
            e.preventDefault()
            wrapRef.current?.querySelector<HTMLButtonElement>('[role="option"]')?.focus()
          }
        }}
      />
      {open && (
        <div className="party-filter-list" role="listbox" id={listId} aria-label="Parties">
          {results.length === 0 ? (
            <div className="muted small party-filter-empty">
              {isFetching ? 'Searching…' : 'No matching parties'}
            </div>
          ) : (
            results.map((p) => (
              <button
                key={p.id}
                type="button"
                role="option"
                aria-selected={false}
                className="menu-item"
                onClick={() => {
                  onChange(p.id)
                  setTerm('')
                  setOpen(false)
                }}
                onKeyDown={(e) => {
                  const el = e.currentTarget
                  if (e.key === 'ArrowDown') {
                    e.preventDefault()
                    ;(el.nextElementSibling as HTMLElement | null)?.focus()
                  } else if (e.key === 'ArrowUp') {
                    e.preventDefault()
                    ;((el.previousElementSibling as HTMLElement | null) ??
                      wrapRef.current?.querySelector('input'))?.focus()
                  } else if (e.key === 'Escape') {
                    setOpen(false)
                    wrapRef.current?.querySelector('input')?.focus()
                  }
                }}
              >
                {p.display_name}
                {p.is_archived && <span className="muted small"> (archived)</span>}
              </button>
            ))
          )}
        </div>
      )}
    </div>
  )
}

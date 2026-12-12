import { useEffect, useState } from 'react'
import { useForm } from 'react-hook-form'
import type { ItemInput } from '../../api/items'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { useItems, useSaveItem, useSetItemActive } from '../../hooks/useItems'
import type { Item } from '../../types/api'
import { applyFieldErrors } from '../../utils/formErrors'
import { bpsToPercent, GST_RATES_BPS } from '../../utils/lineItems'
import { maxLength, validateAmount } from '../../utils/validators'
import { formatAmount } from '../invoices/format'
import { Package, Search } from 'lucide-react'
import { EmptyState } from '../../components/ui/EmptyState'
import { SkeletonTable } from '../../components/ui/Skeleton'

const PAGE_SIZE = 50
const UNITS = ['pcs', 'kg', 'hr', 'day', 'month', 'l', 'm', 'sqft']

interface FormValues {
  name: string
  description: string
  unit_price: string
  hsn_code: string
  gst_rate_bps: string
  unit: string
}

const FIELDS = ['name', 'description', 'unit_price', 'hsn_code', 'gst_rate_bps', 'unit'] as const

function ItemFormModal({ item, onClose }: { item: Item | null; onClose: () => void }) {
  const save = useSaveItem(item?.id)
  const [formError, setFormError] = useState<string | null>(null)
  const gstOptions =
    item && !GST_RATES_BPS.includes(item.gst_rate_bps)
      ? [...GST_RATES_BPS, item.gst_rate_bps].sort((a, b) => a - b)
      : GST_RATES_BPS
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    defaultValues: {
      name: item?.name ?? '',
      description: item?.description ?? '',
      unit_price: item?.unit_price ?? '',
      hsn_code: item?.hsn_code ?? '',
      gst_rate_bps: String(item?.gst_rate_bps ?? 1800),
      unit: item?.unit ?? 'pcs',
    },
  })

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    const input: ItemInput = {
      name: values.name.trim(),
      description: values.description.trim(),
      unit_price: values.unit_price.replace(/,/g, '').trim(),
      hsn_code: values.hsn_code.trim(),
      gst_rate_bps: Number(values.gst_rate_bps),
      unit: values.unit.trim(),
    }
    try {
      await save.mutateAsync(input)
      onClose()
    } catch (error) {
      if (!applyFieldErrors(error, setError, FIELDS)) setFormError(errorMessage(error))
    }
  })

  return (
    <Modal title={item ? 'Edit item' : 'Add item'} onClose={onClose} closeDisabled={isSubmitting}>
      <form className="item-form" onSubmit={onSubmit} noValidate>
        {formError && (
          <p className="form-error" role="alert">
            {formError}
          </p>
        )}
        <label className="field">
          <span>Name *</span>
          <input
            autoFocus
            aria-invalid={!!errors.name}
            {...register('name', {
              validate: (v) => (v.trim() ? maxLength(255)(v) : 'Enter a name.'),
            })}
          />
          {errors.name && <small className="field-error">{errors.name.message}</small>}
        </label>
        <label className="field">
          <span>Description</span>
          <textarea rows={2} {...register('description', { validate: maxLength(5000) })} />
          {errors.description && <small className="field-error">{errors.description.message}</small>}
        </label>
        <div className="form-row">
          <label className="field">
            <span>Unit price *</span>
            <input
              inputMode="decimal"
              placeholder="0.00"
              aria-invalid={!!errors.unit_price}
              {...register('unit_price', {
                validate: (v) => (v.trim() ? validateAmount(v) : 'Enter the unit price.'),
              })}
            />
            {errors.unit_price && <small className="field-error">{errors.unit_price.message}</small>}
          </label>
          <label className="field">
            <span>Unit</span>
            <input
              list="item-units"
              aria-invalid={!!errors.unit}
              {...register('unit', {
                validate: (v) =>
                  !v.trim() ? 'Enter a unit, e.g. pcs.' : v.trim().length <= 20 || 'Max 20 characters.',
              })}
            />
            <datalist id="item-units">
              {UNITS.map((u) => (
                <option key={u} value={u} />
              ))}
            </datalist>
            {errors.unit && <small className="field-error">{errors.unit.message}</small>}
          </label>
        </div>
        <div className="form-row">
          <label className="field">
            <span>GST rate</span>
            <select {...register('gst_rate_bps')}>
              {gstOptions.map((bps) => (
                <option key={bps} value={bps}>
                  {bpsToPercent(bps)}%
                </option>
              ))}
            </select>
            {errors.gst_rate_bps && (
              <small className="field-error">{errors.gst_rate_bps.message}</small>
            )}
          </label>
          <label className="field">
            <span>HSN / SAC code</span>
            <input
              inputMode="numeric"
              aria-invalid={!!errors.hsn_code}
              {...register('hsn_code', {
                validate: (v) => !v.trim() || /^\d{4,8}$/.test(v.trim()) || 'Use 4–8 digits.',
              })}
            />
            {errors.hsn_code && <small className="field-error">{errors.hsn_code.message}</small>}
          </label>
        </div>
        <div className="form-actions">
          <button type="button" className="btn-secondary" onClick={onClose} disabled={isSubmitting}>
            Cancel
          </button>
          <button type="submit" className="btn-primary" disabled={isSubmitting}>
            {isSubmitting ? 'Saving…' : item ? 'Save changes' : 'Add item'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

/** /items — the workspace's catalog of products and services. */
export default function ItemsPage() {
  const [search, setSearch] = useState('')
  const [term, setTerm] = useState('')
  const [showInactive, setShowInactive] = useState(false)
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState<Item | 'new' | null>(null)
  const setActive = useSetItemActive()

  useEffect(() => {
    const handle = setTimeout(() => {
      setTerm(search.trim())
      setPage(1)
    }, 250)
    return () => clearTimeout(handle)
  }, [search])

  const { data, isPending, isError, error, isFetching } = useItems({
    search: term || undefined,
    include_inactive: showInactive || undefined,
    page,
    page_size: PAGE_SIZE,
  })
  const items = data?.data ?? []
  const total = data?.meta.total ?? 0
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Items</h1>
          <p className="muted">Products and services you can add to invoices.</p>
        </div>
        <button type="button" className="btn-primary" onClick={() => setEditing('new')}>
          Add item
        </button>
      </div>

      <div className="toolbar">
        <input
          type="search"
          className="search-input"
          placeholder="Search by name or HSN…"
          aria-label="Search items"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <label className="field checkbox-field">
          <input
            type="checkbox"
            checked={showInactive}
            onChange={(e) => {
              setShowInactive(e.target.checked)
              setPage(1)
            }}
          />
          Show inactive
        </label>
      </div>

      {setActive.error && <p className="form-error">{errorMessage(setActive.error)}</p>}

      {isPending ? (
        <SkeletonTable rows={6} columns={5} label="Loading items" />
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : items.length === 0 ? (
        <div className="ui-card">
          {term ? (
            <EmptyState icon={Search} title="No items match your search" body="Try a different name or HSN / SAC code." />
          ) : (
            <EmptyState
              icon={Package}
              title="No items yet"
              body="Add the products and services you sell or buy."
              action={
                <button type="button" className="btn-primary" onClick={() => setEditing('new')}>
                  Add item
                </button>
              }
            />
          )}
        </div>
      ) : (
        <div className="table-wrap">
          <table className="table items-table">
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">HSN / SAC</th>
                <th scope="col" className="num">Unit price</th>
                <th scope="col" className="num">GST</th>
                <th scope="col">Unit</th>
                <th scope="col">Status</th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id} className={item.is_active ? undefined : 'row-inactive'}>
                  <td>
                    <strong>{item.name}</strong>
                    {item.description && <div className="muted small">{item.description}</div>}
                  </td>
                  <td>{item.hsn_code || <span className="muted">—</span>}</td>
                  <td className="num">{formatAmount(item.unit_price)}</td>
                  <td className="num">{bpsToPercent(item.gst_rate_bps)}%</td>
                  <td>{item.unit}</td>
                  <td>
                    <span className={`badge ${item.is_active ? 'status-paid' : 'badge-archived'}`}>
                      {item.is_active ? 'Active' : 'Inactive'}
                    </span>
                  </td>
                  <td className="row-actions">
                    <button type="button" className="btn-link" onClick={() => setEditing(item)}>
                      Edit
                    </button>
                    <button
                      type="button"
                      className={`btn-link${item.is_active ? ' danger' : ''}`}
                      disabled={setActive.isPending}
                      onClick={() => setActive.mutate({ id: item.id, active: !item.is_active })}
                    >
                      {item.is_active ? 'Deactivate' : 'Activate'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {total > PAGE_SIZE && (
        <div className="pagination" aria-busy={isFetching}>
          <span className="muted small">
            Page {page} of {pages}
          </span>
          <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous
          </button>
          <button type="button" className="btn-secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>
            Next
          </button>
        </div>
      )}

      {editing && (
        <ItemFormModal item={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />
      )}
    </>
  )
}

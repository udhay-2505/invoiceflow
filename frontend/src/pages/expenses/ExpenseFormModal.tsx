import { useState } from 'react'
import { errorMessage } from '../../api/client'
import type { ApiErrorBody, ExpenseDetail, ExpenseInput } from '../../types/api'
import { Modal } from '../../components/shared/Modal'
import { useCreateExpense, useUpdateExpense } from '../../hooks/useExpenses'
import { useMe } from '../../hooks/useAuth'
import { PartyPicker } from '../invoices/InvoiceForm'
import { todayInTimezone } from '../invoices/format'
import { AMOUNT_RE, CATEGORIES, CATEGORY_LABELS, METHODS, METHOD_LABELS } from './constants'
import axios from 'axios'

type Errors = Partial<Record<keyof ExpenseInput | 'form', string>>

function initialValues(expense: ExpenseDetail | null, today: string): ExpenseInput {
  return {
    title: expense?.title ?? '',
    category: expense?.category ?? 'other',
    amount: expense?.amount ?? '',
    tax: expense?.tax ?? '0',
    date: expense?.date ?? today,
    payment_method: expense?.payment_method ?? 'upi',
    vendor_name: expense?.vendor_name ?? '',
    vendor_gstin: expense?.vendor_gstin ?? '',
    reference_number: expense?.reference_number ?? '',
    notes: expense?.notes ?? '',
    is_billable: expense?.is_billable ?? false,
    party_id: expense?.party?.id ?? null,
  }
}

/** Add / edit an expense. Amounts are entered in ₹ (decimal); the server stores paise. */
export function ExpenseFormModal({
  expense,
  onClose,
  onSaved,
}: {
  expense: ExpenseDetail | null
  onClose: () => void
  onSaved: (expense: ExpenseDetail) => void
}) {
  const today = todayInTimezone(useMe().data?.workspace.timezone)
  const [values, setValues] = useState<ExpenseInput>(() => initialValues(expense, today))
  const [errors, setErrors] = useState<Errors>({})
  const create = useCreateExpense()
  const update = useUpdateExpense()
  const saving = create.isPending || update.isPending
  const set = <K extends keyof ExpenseInput>(key: K, value: ExpenseInput[K]) =>
    setValues((v) => ({ ...v, [key]: value }))

  const validate = (): Errors => {
    const e: Errors = {}
    if (!values.title.trim()) e.title = 'Enter a title.'
    const amount = values.amount.replace(/,/g, '').trim()
    if (!AMOUNT_RE.test(amount) || Number(amount) <= 0) e.amount = 'Enter an amount greater than 0, e.g. 1250.50.'
    const tax = values.tax.replace(/,/g, '').trim() || '0'
    if (!AMOUNT_RE.test(tax)) e.tax = 'Enter a tax amount, e.g. 225.09 (or 0).'
    if (!values.date) e.date = 'Choose the date.'
    if (values.is_billable && !values.party_id) e.party_id = 'Choose the client to bill.'
    return e
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    const found = validate()
    setErrors(found)
    if (Object.keys(found).length) return
    const input: ExpenseInput = {
      ...values,
      title: values.title.trim(),
      amount: values.amount.replace(/,/g, '').trim(),
      tax: values.tax.replace(/,/g, '').trim() || '0',
      party_id: values.is_billable ? values.party_id : null,
    }
    try {
      const saved = expense ? await update.mutateAsync({ id: expense.id, input }) : await create.mutateAsync(input)
      onSaved(saved)
    } catch (error) {
      const fields = axios.isAxiosError<ApiErrorBody>(error) ? error.response?.data?.error?.fields : undefined
      const next: Errors = {}
      if (fields) {
        for (const [key, messages] of Object.entries(fields)) {
          next[key as keyof ExpenseInput] = Array.isArray(messages) ? messages.join(' ') : String(messages)
        }
      }
      if (!Object.keys(next).length) next.form = errorMessage(error)
      setErrors(next)
    }
  }

  const field = (key: keyof ExpenseInput) => ({
    'aria-invalid': !!errors[key],
    'aria-describedby': errors[key] ? `expense-${key}-error` : undefined,
  })
  const error = (key: keyof ExpenseInput) =>
    errors[key] && (
      <small id={`expense-${key}-error`} className="field-error">
        {errors[key]}
      </small>
    )

  return (
    <Modal title={expense ? 'Edit expense' : 'Add expense'} onClose={onClose} closeDisabled={saving}>
      <form className="expense-form" onSubmit={submit} noValidate>
        {errors.form && (
          <p className="form-error" role="alert">
            {errors.form}
          </p>
        )}
        <label className="field span-2">
          <span>Title *</span>
          <input
            value={values.title}
            onChange={(e) => set('title', e.target.value)}
            maxLength={255}
            {...field('title')}
          />
          {error('title')}
        </label>
        <label className="field">
          <span>Category *</span>
          <select value={values.category} onChange={(e) => set('category', e.target.value as ExpenseInput['category'])}>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {CATEGORY_LABELS[c]}
              </option>
            ))}
          </select>
          {error('category')}
        </label>
        <label className="field">
          <span>Date *</span>
          <input type="date" value={values.date} onChange={(e) => set('date', e.target.value)} {...field('date')} />
          {error('date')}
        </label>
        <label className="field">
          <span>Amount (₹) *</span>
          <input
            inputMode="decimal"
            placeholder="0.00"
            value={values.amount}
            onChange={(e) => set('amount', e.target.value)}
            {...field('amount')}
          />
          {error('amount')}
        </label>
        <label className="field">
          <span>Tax (₹)</span>
          <input
            inputMode="decimal"
            value={values.tax}
            onChange={(e) => set('tax', e.target.value)}
            {...field('tax')}
          />
          {error('tax')}
        </label>
        <label className="field">
          <span>Payment method *</span>
          <select
            value={values.payment_method}
            onChange={(e) => set('payment_method', e.target.value as ExpenseInput['payment_method'])}
          >
            {METHODS.map((m) => (
              <option key={m} value={m}>
                {METHOD_LABELS[m]}
              </option>
            ))}
          </select>
          {error('payment_method')}
        </label>
        <label className="field">
          <span>Vendor name</span>
          <input value={values.vendor_name} onChange={(e) => set('vendor_name', e.target.value)} maxLength={255} />
        </label>
        <label className="field">
          <span>Vendor GSTIN</span>
          <input
            value={values.vendor_gstin}
            onChange={(e) => set('vendor_gstin', e.target.value.toUpperCase())}
            maxLength={15}
            placeholder="27AAPFU0939F1ZV"
            {...field('vendor_gstin')}
          />
          {error('vendor_gstin')}
        </label>
        <label className="field">
          <span>Reference number</span>
          <input
            value={values.reference_number}
            onChange={(e) => set('reference_number', e.target.value)}
            maxLength={100}
            placeholder="Vendor's bill no."
          />
        </label>
        <label className="field span-2">
          <span>Notes</span>
          <textarea rows={2} value={values.notes} onChange={(e) => set('notes', e.target.value)} />
        </label>
        <label className="checkbox-field span-2">
          <input type="checkbox" checked={values.is_billable} onChange={(e) => set('is_billable', e.target.checked)} />
          <span>Billable to a client</span>
        </label>
        {values.is_billable && (
          <div className="field span-2">
            <span>Client *</span>
            <PartyPicker
              value={values.party_id}
              onChange={(id) => set('party_id', id)}
              onBlur={() => {}}
              initial={
                expense?.party
                  ? {
                      id: expense.party.id,
                      display_name: expense.party.name,
                      email: '',
                    }
                  : null
              }
              invalid={!!errors.party_id}
            />
            {error('party_id')}
          </div>
        )}
        <div className="form-actions span-2">
          <button type="button" className="btn-secondary" onClick={onClose} disabled={saving}>
            Cancel
          </button>
          <button type="submit" className="btn-primary" disabled={saving}>
            {saving ? 'Saving…' : expense ? 'Save changes' : 'Add expense'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

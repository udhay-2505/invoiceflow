import { forwardRef, useId, type InputHTMLAttributes, type ReactNode } from 'react'

interface InputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'prefix'> {
  label?: ReactNode
  /** 11px muted text under the input. */
  hint?: ReactNode
  /** Error message; also marks the input invalid. */
  error?: string
  /** Text inside the input on the left, e.g. "₹". */
  prefix?: string
  /** Money input: ₹ prefix and right-aligned figures. */
  money?: boolean
  wrapperClassName?: string
}

/** 36px text input with label, hint and error. Works with react-hook-form's register(). */
export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, hint, error, prefix, money = false, wrapperClassName = '', className = '', id, ...rest },
  ref,
) {
  const autoId = useId()
  const inputId = id ?? autoId
  const shownPrefix = prefix ?? (money ? '₹' : undefined)
  const describedBy = [error ? `${inputId}-error` : null, hint ? `${inputId}-hint` : null].filter(Boolean).join(' ')
  const classes = ['ui-input', shownPrefix ? 'has-prefix' : '', money ? 'money' : '', className].filter(Boolean).join(' ')
  return (
    <div className={`ui-field ${wrapperClassName}`.trim()}>
      {label && (
        <label className="ui-label" htmlFor={inputId}>
          {label}
        </label>
      )}
      <div className="ui-input-wrap">
        {shownPrefix && (
          <span className="ui-input-prefix" aria-hidden="true">
            {shownPrefix}
          </span>
        )}
        <input
          ref={ref}
          id={inputId}
          className={classes}
          inputMode={money ? 'decimal' : rest.inputMode}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy || undefined}
          {...rest}
        />
      </div>
      {error && (
        <span className="ui-field-error" id={`${inputId}-error`} role="alert">
          {error}
        </span>
      )}
      {hint && !error && (
        <span className="ui-field-hint" id={`${inputId}-hint`}>
          {hint}
        </span>
      )}
    </div>
  )
})

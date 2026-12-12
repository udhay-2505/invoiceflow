import { forwardRef, useId, type ReactNode, type SelectHTMLAttributes } from 'react'

interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label?: ReactNode
  hint?: ReactNode
  error?: string
  wrapperClassName?: string
}

/** 36px custom-styled select (no browser chrome), same border and focus ring as Input. */
export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  { label, hint, error, wrapperClassName = '', className = '', id, children, ...rest },
  ref,
) {
  const autoId = useId()
  const selectId = id ?? autoId
  return (
    <div className={`ui-field ${wrapperClassName}`.trim()}>
      {label && (
        <label className="ui-label" htmlFor={selectId}>
          {label}
        </label>
      )}
      <select
        ref={ref}
        id={selectId}
        className={`ui-select ${className}`.trim()}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${selectId}-error` : hint ? `${selectId}-hint` : undefined}
        {...rest}
      >
        {children}
      </select>
      {error && (
        <span className="ui-field-error" id={`${selectId}-error`} role="alert">
          {error}
        </span>
      )}
      {hint && !error && (
        <span className="ui-field-hint" id={`${selectId}-hint`}>
          {hint}
        </span>
      )}
    </div>
  )
})

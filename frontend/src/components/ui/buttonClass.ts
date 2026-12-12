export type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'ghost'
export type ButtonSize = 'md' | 'sm'

/** Class names for a button look, for elements that aren't <Button> (e.g. <a>, <label>). */
export function buttonClass(variant: ButtonVariant = 'secondary', size: ButtonSize = 'md', extra = ''): string {
  return ['ui-btn', `ui-btn-${variant}`, size === 'sm' ? 'ui-btn-sm' : '', extra].filter(Boolean).join(' ')
}

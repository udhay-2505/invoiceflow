/** Shared Recharts settings for the Phase 18 look: navy / light-blue series, quiet grid,
 * 11px muted axis labels, and an 800ms ease-out entrance that plays once per mount. */
import { useCallback, useState } from 'react'

export const CHART_COLORS = {
  primary: 'var(--chart-primary)',
  secondary: 'var(--chart-secondary)',
  danger: 'var(--chart-danger)',
  success: 'var(--chart-success)',
  grid: 'var(--chart-grid)',
  axis: 'var(--chart-axis)',
} as const

export const AXIS_TICK = { fill: 'var(--chart-axis)', fontSize: 11 } as const

const COMPACT = new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 })

/** Axis ticks from paise: ₹0, ₹500, ₹12K, ₹1.2L, ₹3Cr; negatives keep their sign. */
export function axisINR(paise: number): string {
  const rupees = Math.abs(paise / 100)
  const text = rupees < 1000 ? `₹${Math.round(rupees)}` : `₹${COMPACT.format(rupees)}`
  return paise < 0 ? `-${text}` : text
}

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

/**
 * Entrance animation on first mount only: later data changes (period navigation, refetch)
 * redraw without animating. Spread the result onto each <Bar>/<Line>/<Area>.
 */
export function useMountAnimation() {
  const [active, setActive] = useState(() => !prefersReducedMotion())
  const onAnimationEnd = useCallback(() => setActive(false), [])
  return {
    isAnimationActive: active,
    animationDuration: 800,
    animationEasing: 'ease-out' as const,
    onAnimationEnd,
  }
}

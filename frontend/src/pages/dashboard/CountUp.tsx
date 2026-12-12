import { useEffect, useState } from 'react'

const DURATION_MS = 1000

function prefersReducedMotion(): boolean {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
}

/**
 * A number that counts up from 0 to `value` over 1s (ease-out cubic, requestAnimationFrame)
 * when `animate` is set on mount; otherwise it shows `value` directly. Zero never animates.
 * `format` renders every intermediate value (e.g. Indian ₹ grouping).
 */
export function CountUp({
  value,
  format,
  animate,
  onDone,
}: {
  value: number
  format: (n: number) => string
  animate: boolean
  onDone?: () => void
}) {
  const shouldAnimate = animate && value !== 0 && !prefersReducedMotion()
  const [shown, setShown] = useState(shouldAnimate ? 0 : value)

  useEffect(() => {
    if (!shouldAnimate) return
    let frame = 0
    const start = performance.now()
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / DURATION_MS)
      const eased = 1 - Math.pow(1 - t, 3)
      setShown(value * eased)
      if (t < 1) frame = requestAnimationFrame(tick)
      else onDone?.()
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
    // Mount only: a later value (period change) shows directly, without counting again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return <>{format(shouldAnimate ? shown : value)}</>
}

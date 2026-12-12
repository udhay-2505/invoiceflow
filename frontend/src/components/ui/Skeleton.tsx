/** Shimmering placeholders shaped like the content they stand in for. Removed as soon as
 * data arrives (no fade). The shimmer is off under prefers-reduced-motion. */

const WIDTHS = ['72%', '48%', '60%', '36%', '54%', '66%', '42%']

export function Skeleton({ width = '100%', height = 12, className = '' }: { width?: number | string; height?: number | string; className?: string }) {
  return <span className={`ui-skeleton ${className}`.trim()} style={{ width, height }} aria-hidden="true" />
}

/** A KPI tile placeholder: label line + value line, same size as the real tile. */
export function SkeletonKpi() {
  return (
    <div className="ui-card ui-card-pad ui-skeleton-kpi" aria-hidden="true">
      <Skeleton width="55%" height={11} />
      <Skeleton width="70%" height={28} />
      <Skeleton width="40%" height={11} />
    </div>
  )
}

/** Table body placeholder rows, 44px tall like real rows. Render inside <tbody>. */
export function SkeletonRows({ rows = 6, columns }: { rows?: number; columns: number }) {
  return (
    <>
      {Array.from({ length: rows }, (_, r) => (
        <tr key={r} className="ui-skeleton-row" aria-hidden="true">
          {Array.from({ length: columns }, (_, c) => (
            <td key={c}>
              <Skeleton width={WIDTHS[(r + c) % WIDTHS.length]} />
            </td>
          ))}
        </tr>
      ))}
    </>
  )
}

/** A whole table placeholder (header + rows) for pages that render nothing until loaded. */
export function SkeletonTable({ rows = 6, columns = 5, label = 'Loading' }: { rows?: number; columns?: number; label?: string }) {
  return (
    <div className="table-wrap" role="status" aria-label={label}>
      <table className="ui-table">
        <thead>
          <tr>
            {Array.from({ length: columns }, (_, c) => (
              <th key={c}>
                <Skeleton width={c === 0 ? 72 : 56} height={10} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          <SkeletonRows rows={rows} columns={columns} />
        </tbody>
      </table>
    </div>
  )
}

/** Generic card placeholder: a title line and a few text lines. */
export function SkeletonCard({ lines = 4, height }: { lines?: number; height?: number }) {
  return (
    <div className="ui-card ui-card-pad ui-skeleton-card" aria-hidden="true" style={height ? { minHeight: height } : undefined}>
      <Skeleton width="35%" height={14} />
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} width={WIDTHS[i % WIDTHS.length]} />
      ))}
    </div>
  )
}

/**
 * Whole-page placeholders shaped like the page: `detail` (two columns of cards), `form`
 * (a card of label + input pairs), `table`, `cards` (KPI row + card), or `lines` (a few
 * text lines inside an existing card).
 */
export function PageSkeleton({ variant, label = 'Loading' }: { variant: 'detail' | 'form' | 'table' | 'cards' | 'lines'; label?: string }) {
  if (variant === 'table') return <SkeletonTable label={label} />
  if (variant === 'lines')
    return (
      <div className="ui-skeleton-lines" role="status" aria-label={label}>
        <Skeleton width="60%" />
        <Skeleton width="85%" />
        <Skeleton width="40%" />
      </div>
    )
  if (variant === 'form')
    return (
      <div className="ui-card ui-card-pad ui-skeleton-form" role="status" aria-label={label}>
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className="ui-skeleton-field">
            <Skeleton width={90} height={11} />
            <Skeleton height={36} />
          </div>
        ))}
      </div>
    )
  if (variant === 'cards')
    return (
      <div className="ui-skeleton-stack" role="status" aria-label={label}>
        <div className="ui-skeleton-kpis">
          <SkeletonKpi />
          <SkeletonKpi />
          <SkeletonKpi />
        </div>
        <SkeletonCard lines={5} />
      </div>
    )
  return (
    <div className="ui-skeleton-detail" role="status" aria-label={label}>
      <div className="ui-skeleton-stack">
        <SkeletonCard lines={5} />
        <SkeletonCard lines={4} />
      </div>
      <div className="ui-skeleton-stack">
        <SkeletonCard lines={3} />
        <SkeletonCard lines={4} />
      </div>
    </div>
  )
}

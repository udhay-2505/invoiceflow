import type { RiskFlag } from '../../types/reports'
import { RISK_FLAG_LABELS } from './intelligenceLabels'

export function RiskFlagBadges({ flags }: { flags: RiskFlag[] }) {
  if (!flags.length) return null
  return (
    <span className="risk-flags">
      {flags.map((f) => (
        <span key={f} className={`risk-flag risk-flag-${f}`}>
          {RISK_FLAG_LABELS[f]}
        </span>
      ))}
    </span>
  )
}

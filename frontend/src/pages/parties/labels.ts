import type { Party, PartyType } from '../../types/api'

export const PARTY_TYPE_LABELS: Record<PartyType, string> = {
  customer: 'Customer',
  supplier: 'Supplier',
  both: 'Customer & supplier',
  other: 'Other',
}

/** What to show for a party's type: its custom label when the type is 'other'. */
export function partyTypeLabel(party: Pick<Party, 'type' | 'custom_type'>): string {
  return party.type === 'other' && party.custom_type ? party.custom_type : PARTY_TYPE_LABELS[party.type]
}

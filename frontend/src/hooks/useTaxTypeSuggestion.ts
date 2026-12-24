import { useState } from 'react'
import type { LineRow } from '../pages/invoices/lineRows'
import { getTaxTypeFromGstins, type TaxTypeSuggestion } from '../utils/gst'
import { useParty } from './useParties'
import { useWorkspaceSettings } from './useSettings'

/** The tax type for lines billed to `partyId`, from both GSTINs. null while there is no
 *  party or either GSTIN is still loading. */
export function useTaxTypeSuggestion(partyId: string | null | undefined): TaxTypeSuggestion | null {
  const settings = useWorkspaceSettings()
  const party = useParty(partyId || undefined)
  if (!partyId || !settings.data || !party.data || party.data.id !== partyId) return null
  return getTaxTypeFromGstins(settings.data.gstin, party.data.gstin)
}

/**
 * Keeps the rows' tax type in step with the party: when the party changes (and its
 * suggestion has loaded), every line is set to the suggested type. The user can still
 * override a line afterwards; nothing changes again until the party does.
 *
 * `initialPartyId`: the party the rows were loaded for (editing an existing record), so
 * opening it doesn't overwrite the saved choices. Uses React's "adjust state while
 * rendering" pattern rather than an effect, so there's no flash of the old types.
 */
export function useAutoTaxType(
  partyId: string | null | undefined,
  rows: LineRow[],
  setRows: (rows: LineRow[]) => void,
  initialPartyId: string | null = null,
): TaxTypeSuggestion | null {
  const suggestion = useTaxTypeSuggestion(partyId)
  const [syncedParty, setSyncedParty] = useState<string | null>(initialPartyId)
  if (suggestion && partyId && partyId !== syncedParty) {
    setSyncedParty(partyId)
    if (rows.some((row) => row.tax_type !== suggestion.taxType)) {
      setRows(rows.map((row) => ({ ...row, tax_type: suggestion.taxType })))
    }
  }
  return suggestion
}

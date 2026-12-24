/**
 * Place of supply from GSTINs. Mirrors backend/apps/invoices/gst.py: a GSTIN's first two
 * digits are its state code; same state on both sides -> CGST + SGST, otherwise IGST.
 * A missing or invalid GSTIN falls back to IGST (not "detected").
 */
import type { GstTaxType } from './lineItems'
import { validateGstin } from './validators'

// 01-38: states and union territories; 97: Other Territory; 99: Centre Jurisdiction.
const STATE_CODES = new Set([
  ...Array.from({ length: 38 }, (_, i) => String(i + 1).padStart(2, '0')),
  '97',
  '99',
])

/** The state code of a valid GSTIN, or null if it's missing or invalid. */
export function gstinStateCode(gstin: string | null | undefined): string | null {
  if (!gstin || !gstin.trim()) return null
  if (validateGstin(gstin) !== true) return null
  const code = gstin.trim().slice(0, 2)
  return STATE_CODES.has(code) ? code : null
}

export interface TaxTypeSuggestion {
  taxType: GstTaxType
  /** True when both GSTINs are valid; false = the IGST fallback. */
  detected: boolean
  /** Why it fell back to IGST (only when not detected; unknown for server suggestions). */
  reason?: 'no_workspace_gstin' | 'invalid_workspace_gstin' | 'no_party_gstin' | 'invalid_party_gstin'
}

const isBlank = (value: string | null | undefined) => !value || !value.trim()

export function getTaxTypeFromGstins(
  workspaceGstin: string | null | undefined,
  partyGstin: string | null | undefined,
): TaxTypeSuggestion {
  const ours = gstinStateCode(workspaceGstin)
  const theirs = gstinStateCode(partyGstin)
  if (ours === null) {
    const reason = isBlank(workspaceGstin) ? 'no_workspace_gstin' : 'invalid_workspace_gstin'
    return { taxType: 'igst', detected: false, reason }
  }
  if (theirs === null) {
    const reason = isBlank(partyGstin) ? 'no_party_gstin' : 'invalid_party_gstin'
    return { taxType: 'igst', detected: false, reason }
  }
  return { taxType: ours === theirs ? 'cgst_sgst' : 'igst', detected: true }
}

/** The note under the line items. */
export function suggestionNote(suggestion: TaxTypeSuggestion): string {
  if (suggestion.detected) {
    return suggestion.taxType === 'cgst_sgst'
      ? 'CGST+SGST (intra-state): you and the client are in the same state.'
      : 'IGST (inter-state): you and the client are in different states.'
  }
  switch (suggestion.reason) {
    case 'no_workspace_gstin':
      return 'IGST by default: add your GSTIN in Settings → Company profile to detect the tax type.'
    case 'invalid_workspace_gstin':
      return "IGST by default: your GSTIN in Settings isn't valid, so the tax type can't be detected."
    case 'no_party_gstin':
      return "IGST by default: the client has no GSTIN, so the tax type can't be detected."
    case 'invalid_party_gstin':
      return "IGST by default: the client's GSTIN isn't valid, so the tax type can't be detected."
    default:
      return "IGST by default: a GSTIN is missing or invalid, so the tax type can't be detected."
  }
}

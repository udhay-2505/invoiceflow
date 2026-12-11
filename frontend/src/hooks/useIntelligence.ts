import { useQuery } from '@tanstack/react-query'
import { getClientRankings, getHealthScore, getPartyFinancialProfile } from '../api/intelligence'

// Under 'reports' so anything that invalidates reports refreshes these too.
const KEY = ['reports', 'intelligence']

export function useHealthScore() {
  return useQuery({ queryKey: [...KEY, 'health'], queryFn: getHealthScore })
}

export function useClientRankings() {
  return useQuery({ queryKey: [...KEY, 'rankings'], queryFn: getClientRankings })
}

export function usePartyFinancialProfile(partyId: string) {
  return useQuery({ queryKey: [...KEY, 'party', partyId], queryFn: () => getPartyFinancialProfile(partyId) })
}

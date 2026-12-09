import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createTaxRate,
  deleteLogo,
  deleteTaxRate,
  getSettings,
  listTaxRates,
  updateSettings,
  updateTaxRate,
  uploadLogo,
  type SettingsInput,
  type TaxRateInput,
} from '../api/settings'
import { ME_KEY } from './useAuth'

export const SETTINGS_KEY = ['workspace-settings'] as const
export const TAX_RATES_KEY = ['tax-rates'] as const

export function useWorkspaceSettings() {
  return useQuery({ queryKey: SETTINGS_KEY, queryFn: getSettings, staleTime: 60_000 })
}

/** Refresh everything that shows workspace settings (header name, defaults, rates). */
function useSettingsRefresh() {
  const queryClient = useQueryClient()
  return () => {
    queryClient.invalidateQueries({ queryKey: SETTINGS_KEY })
    queryClient.invalidateQueries({ queryKey: ME_KEY })
    queryClient.invalidateQueries({ queryKey: TAX_RATES_KEY })
    queryClient.invalidateQueries({ queryKey: ['invoices', 'next-number'] })
    queryClient.invalidateQueries({ queryKey: ['estimates', 'next-number'] })
  }
}

export function useUpdateSettings() {
  const refresh = useSettingsRefresh()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: SettingsInput) => updateSettings(input),
    onSuccess: (settings) => {
      queryClient.setQueryData(SETTINGS_KEY, settings)
      refresh()
    },
  })
}

export function useUploadLogo() {
  const refresh = useSettingsRefresh()
  return useMutation({ mutationFn: (file: File) => uploadLogo(file), onSuccess: refresh })
}

export function useDeleteLogo() {
  const refresh = useSettingsRefresh()
  return useMutation({ mutationFn: deleteLogo, onSuccess: refresh })
}

/** Active rates (for pickers), or every rate (settings table). */
export function useTaxRates(includeInactive = false) {
  return useQuery({
    queryKey: [...TAX_RATES_KEY, includeInactive],
    queryFn: () => listTaxRates(includeInactive),
    staleTime: 60_000,
  })
}

export function useSaveTaxRate(id?: string) {
  const refresh = useSettingsRefresh()
  return useMutation({
    mutationFn: (input: Partial<TaxRateInput>) =>
      id ? updateTaxRate(id, input) : createTaxRate(input as TaxRateInput),
    onSuccess: refresh,
  })
}

export function useDeleteTaxRate() {
  const refresh = useSettingsRefresh()
  return useMutation({ mutationFn: (id: string) => deleteTaxRate(id), onSuccess: refresh })
}

/** Update any rate by id (make default, re-activate, …). */
export function useUpdateTaxRate() {
  const refresh = useSettingsRefresh()
  return useMutation({
    mutationFn: ({ id, input }: { id: string; input: Partial<TaxRateInput> }) => updateTaxRate(id, input),
    onSuccess: refresh,
  })
}

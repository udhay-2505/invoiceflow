import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createItem,
  deleteItem,
  listItems,
  updateItem,
  type ItemInput,
  type ItemListParams,
} from '../api/items'

export const ITEMS_KEY = ['items'] as const

export function useItems(params: ItemListParams) {
  return useQuery({
    queryKey: [...ITEMS_KEY, 'list', params],
    queryFn: () => listItems(params),
    placeholderData: keepPreviousData,
  })
}

/** Create (no id) or update (id) an item. */
export function useSaveItem(id?: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: Partial<ItemInput>) =>
      id ? updateItem(id, input) : createItem(input as ItemInput),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ITEMS_KEY }),
  })
}

export function useSetItemActive() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      active ? updateItem(id, { is_active: true }).then(() => undefined) : deleteItem(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ITEMS_KEY }),
  })
}

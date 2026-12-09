import type { ApiPage, ApiSuccess, Item } from '../types/api'
import { api } from './client'

export interface ItemListParams {
  search?: string
  include_inactive?: boolean
  page?: number
  page_size?: number
}

export interface ItemInput {
  name: string
  description: string
  /** Decimal string in rupees, e.g. "1500.00". */
  unit_price: string
  hsn_code: string
  gst_rate_bps: number
  unit: string
  is_active?: boolean
}

export async function listItems(params: ItemListParams): Promise<ApiPage<Item>> {
  const { data } = await api.get<ApiPage<Item>>('/items/', { params })
  return data
}

export async function createItem(input: ItemInput): Promise<Item> {
  const { data } = await api.post<ApiSuccess<Item>>('/items/', input)
  return data.data
}

export async function updateItem(id: string, input: Partial<ItemInput>): Promise<Item> {
  const { data } = await api.put<ApiSuccess<Item>>(`/items/${id}/`, input)
  return data.data
}

/** Soft delete: the item leaves the catalog; existing invoice lines are unaffected. */
export async function deleteItem(id: string): Promise<void> {
  await api.delete(`/items/${id}/`)
}

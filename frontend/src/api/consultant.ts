import type { ApiSuccess } from '../types/api'
import type { ConsultantConversation, ConsultantReply } from '../types/consultant'
import { api } from './client'

export async function getConversation(): Promise<ConsultantConversation> {
  const { data } = await api.get<ApiSuccess<ConsultantConversation>>('/ai-consultant/conversation/')
  return data.data
}

export async function clearConversation(): Promise<void> {
  await api.delete('/ai-consultant/conversation/')
}

export async function sendMessage(message: string): Promise<ConsultantReply> {
  const { data } = await api.post<ApiSuccess<ConsultantReply>>('/ai-consultant/chat/', { message })
  return data.data
}

export async function getSuggestions(): Promise<string[]> {
  const { data } = await api.get<ApiSuccess<{ suggestions: string[] }>>('/ai-consultant/suggestions/')
  return data.data.suggestions
}

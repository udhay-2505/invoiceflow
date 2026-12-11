import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import { clearConversation, getConversation, getSuggestions, sendMessage } from '../api/consultant'
import type { ConsultantConversation } from '../types/consultant'
import { useMe } from './useAuth'

export const CONSULTANT_KEY = ['consultant'] as const
const CONVERSATION_KEY = [...CONSULTANT_KEY, 'conversation']

/** The server's flag (GET /api/auth/me/ → features.ai_consultant). */
export function useConsultantEnabled(): boolean {
  return useMe().data?.features?.ai_consultant ?? false
}

export function useConversation(enabled = true) {
  return useQuery({ queryKey: CONVERSATION_KEY, queryFn: getConversation, enabled, staleTime: 60_000 })
}

export function useSuggestions(enabled = true) {
  return useQuery({
    queryKey: [...CONSULTANT_KEY, 'suggestions'],
    queryFn: getSuggestions,
    enabled,
    staleTime: 5 * 60_000,
  })
}

/** Ask a question. On success the exchange is appended to the cached conversation (the
 * server stored it); a failed reply (error: true) changes nothing. */
export function useSendMessage() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: sendMessage,
    onSuccess: (result, message) => {
      if (result.error) return
      qc.setQueryData<ConsultantConversation>(CONVERSATION_KEY, (old) => {
        if (!old) return old
        const now = new Date().toISOString()
        const messages = [
          ...old.messages,
          { role: 'user' as const, content: message, timestamp: now },
          { role: 'assistant' as const, content: result.reply, timestamp: now },
        ].slice(-20)
        return { ...old, messages, message_count: result.message_count }
      })
    },
  })
}

export function useClearConversation() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: clearConversation,
    onSuccess: () => {
      qc.setQueryData<ConsultantConversation>(CONVERSATION_KEY, (old) =>
        old ? { ...old, messages: [], message_count: 0 } : old,
      )
      return qc.invalidateQueries({ queryKey: CONSULTANT_KEY })
    },
  })
}

/** Minutes until a 429 lifts (Retry-After header), or null if it isn't a rate limit. */
export function rateLimitMinutes(error: unknown): number | null {
  if (!axios.isAxiosError(error) || error.response?.status !== 429) return null
  const seconds = Number(error.response.headers?.['retry-after'])
  return Number.isFinite(seconds) && seconds > 0 ? Math.max(1, Math.ceil(seconds / 60)) : 60
}

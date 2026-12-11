/** Phase 17E: AI Business Consultant. */

export interface ConsultantMessage {
  role: 'user' | 'assistant'
  content: string
  timestamp: string
}

export interface ConsultantConversation {
  message_count: number
  messages: ConsultantMessage[]
  suggested_questions: string[]
  /** False until the workspace has any confirmed invoice. */
  has_data: boolean
}

export interface ConsultantReply {
  reply: string
  context_summary: string
  message_count: number
  error?: boolean
}

/** Suggestions that every business gets; the launcher's badge counts only the others. */
export const GENERIC_QUESTIONS = new Set([
  'How is my business doing overall?',
  'What should I focus on this week?',
  'Who are my best clients?',
  'What does my cash flow look like?',
  'How can I get paid faster?',
])

const SEEN_KEY = 'consultant-seen-suggestions'

export function notableQuestions(suggestions: string[] | undefined): string[] {
  return (suggestions ?? []).filter((q) => !GENERIC_QUESTIONS.has(q))
}

export function seenSignature(): string | null {
  try {
    return localStorage.getItem(SEEN_KEY)
  } catch {
    return null
  }
}

export function markSeen(signature: string): void {
  try {
    localStorage.setItem(SEEN_KEY, signature)
  } catch {
    // storage unavailable (private mode): the badge just shows again next time
  }
}

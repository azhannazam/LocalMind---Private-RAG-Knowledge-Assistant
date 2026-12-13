/** The answer stream: parsing Server-Sent Events and folding them into what the page shows. */
import type { Citation } from '../types/chat'

export interface StreamEvent {
  event: string
  data: Record<string, unknown>
}

/** Splits complete events off the buffer; `rest` is the unfinished tail. Comments (pings) are skipped. */
export function parseEvents(buffer: string): { events: StreamEvent[]; rest: string } {
  const blocks = buffer.split('\n\n')
  const rest = blocks.pop() ?? ''
  const events: StreamEvent[] = []
  for (const block of blocks) {
    let event = ''
    let data = ''
    for (const line of block.split('\n')) {
      if (line.startsWith('event: ')) event = line.slice(7)
      else if (line.startsWith('data: ')) data += line.slice(6)
    }
    if (event && data) events.push({ event, data: JSON.parse(data) })
  }
  return { events, rest }
}

export type Phase = 'searching' | 'queued' | 'reading' | 'writing' | 'verifying' | 'done'

export interface LiveAnswer {
  conversationId: number
  question: string
  /** The answer being replaced, when regenerating. */
  replaces: number | null
  userMessageId: number | null
  messageId: number | null
  phase: Phase
  sources: Citation[]
  text: string
  error: string | null
  startedAt: number
}

export function startAnswer(
  conversationId: number,
  question: string,
  replaces: number | null = null,
): LiveAnswer {
  return {
    conversationId,
    question,
    replaces,
    userMessageId: null,
    messageId: null,
    phase: 'searching',
    sources: [],
    text: '',
    error: null,
    startedAt: Date.now(),
  }
}

interface SourceEvent {
  n: number
  chunk_id: number
  document_id: number
  document_title: string
  location_label: string
  snippet: string
}

export function applyEvent(live: LiveAnswer, { event, data }: StreamEvent): LiveAnswer {
  switch (event) {
    case 'message.created':
      return {
        ...live,
        userMessageId: data.user_message_id as number,
        messageId: data.assistant_message_id as number,
      }
    case 'queued':
      return { ...live, phase: 'queued' }
    case 'retrieval.completed':
      return {
        ...live,
        phase: 'reading',
        sources: (data.sources as SourceEvent[]).map(({ n, ...source }) => ({
          ...source,
          marker: n,
          available: true,
          support_score: null,
        })),
      }
    case 'token':
      return { ...live, phase: 'writing', text: live.text + (data.text as string) }
    case 'verifying':
      return { ...live, phase: 'verifying' }
    case 'message.completed':
      return { ...live, phase: 'done' }
    case 'error':
      return { ...live, phase: 'done', error: (data.error as { message: string }).message }
    default:
      return live
  }
}

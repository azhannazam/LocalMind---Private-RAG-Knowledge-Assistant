import { useQueryClient } from '@tanstack/react-query'
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { api, ApiError, errorMessage, request } from '../api/client'
import { useToast } from '../components/Toast'
import { applyEvent, parseEvents, startAnswer, type LiveAnswer } from '../lib/chatStream'

interface ChatStream {
  live: LiveAnswer | null
  /** A question the server never accepted; it goes back into the question box. */
  unsent: { conversationId: number; question: string } | null
  clearUnsent: () => void
  ask: (conversationId: number, question: string) => Promise<void>
  regenerate: (conversationId: number, messageId: number, question: string) => Promise<void>
  stop: () => void
}

const ChatStreamContext = createContext<ChatStream | null>(null)

export function useChatStream(): ChatStream {
  const value = useContext(ChatStreamContext)
  if (!value) throw new Error('useChatStream needs a ChatStreamProvider')
  return value
}

/** Lives above the pages, so an answer keeps arriving while the user looks at a document. */
export function ChatStreamProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const toast = useToast()
  const [live, setLive] = useState<LiveAnswer | null>(null)
  const [unsent, setUnsent] = useState<ChatStream['unsent']>(null)
  const controller = useRef<AbortController | null>(null)
  const messageId = useRef<number | null>(null)

  useEffect(() => () => controller.current?.abort(), [])

  const run = useCallback(
    async (path: string, body: unknown, initial: LiveAnswer) => {
      if (controller.current) return
      const abort = new AbortController()
      controller.current = abort
      messageId.current = null
      let state = initial
      setUnsent(null)
      const show = (next: LiveAnswer) => {
        state = next
        messageId.current = next.messageId
        setLive(next)
      }
      show(initial)
      try {
        const response = await request(path, {
          method: 'POST',
          signal: abort.signal,
          body: body === undefined ? undefined : JSON.stringify(body),
        })
        const reader = response.body!.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        for (;;) {
          const { done, value } = await reader.read()
          if (done) break
          const { events, rest } = parseEvents(buffer + decoder.decode(value, { stream: true }))
          buffer = rest
          const accepted = state.messageId !== null
          if (events.length) show(events.reduce(applyEvent, state))
          // The conversation now has a title and belongs at the top of the list.
          if (!accepted && state.messageId !== null)
            void client.invalidateQueries({ queryKey: ['conversations'] })
        }
        // A failed regeneration brings the old answer back, so say why.
        if (state.error && state.replaces !== null) toast(state.error, 'error')
        if (state.phase !== 'done')
          toast('The connection was lost before the answer was complete.', 'error')
      } catch (error) {
        if (abort.signal.aborted) return
        if (state.messageId === null && state.replaces === null)
          setUnsent({ conversationId: initial.conversationId, question: initial.question })
        if (error instanceof ApiError && error.status === 401)
          void client.invalidateQueries({ queryKey: ['me'] }) // shows the sign-in page
        toast(
          error instanceof ApiError
            ? errorMessage(error)
            : 'The connection was lost before the answer was complete.',
          'error',
        )
      } finally {
        controller.current = null
        // Show the stored messages before removing the live one, so nothing flickers.
        await Promise.all([
          client.invalidateQueries({ queryKey: ['conversation', initial.conversationId] }),
          client.invalidateQueries({ queryKey: ['conversations'] }),
        ]).catch(() => undefined)
        setLive((current) => (controller.current ? current : null))
      }
    },
    [client, toast],
  )

  const value = useMemo<ChatStream>(
    () => ({
      live,
      unsent,
      clearUnsent: () => setUnsent(null),
      ask: (conversationId, question) =>
        run(
          `/conversations/${conversationId}/messages`,
          { content: question },
          startAnswer(conversationId, question),
        ),
      regenerate: (conversationId, id, question) =>
        run(`/messages/${id}/regenerate`, undefined, startAnswer(conversationId, question, id)),
      stop: () => {
        // The server answers with the stored partial text and ends the stream itself.
        if (messageId.current === null) return
        api(`/messages/${messageId.current}/cancel`, { method: 'POST' }).catch((error: unknown) =>
          toast(errorMessage(error), 'error'),
        )
      },
    }),
    [live, unsent, run, toast],
  )
  return <ChatStreamContext.Provider value={value}>{children}</ChatStreamContext.Provider>
}

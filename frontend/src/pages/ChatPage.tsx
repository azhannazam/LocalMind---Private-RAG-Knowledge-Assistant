import { useQueryClient } from '@tanstack/react-query'
import { FileQuestion, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ApiError, errorMessage } from '../api/client'
import { Composer } from '../components/chat/Composer'
import { AnswerView, LiveAnswerView, QuestionView } from '../components/chat/MessageView'
import { ScopePicker } from '../components/chat/ScopePicker'
import { SourcePanel } from '../components/chat/SourcePanel'
import { useToast } from '../components/Toast'
import { EmptyState, ErrorBanner, Spinner } from '../components/ui'
import { useChatStream } from '../hooks/useChatStream'
import {
  createConversation,
  useConversation,
  useConversationActions,
  useReadyDocuments,
} from '../hooks/useConversations'
import type { Citation, Message } from '../types/chat'

export function ChatPage() {
  const param = useParams().conversationId
  const id = param === undefined ? null : Number(param)
  // A new key resets the open source and the scroll position with the conversation.
  return <Chat key={id ?? 'new'} id={id} />
}

type Chosen = { id: number; title: string }[] | null

function Chat({ id }: { id: number | null }) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const toast = useToast()
  const { live, unsent, clearUnsent, ask, regenerate, stop } = useChatStream()
  const [refused, setRefused] = useState('')
  const { data, error, isLoading, refetch } = useConversation(id)
  const { setScope } = useConversationActions(id ?? 0)
  const [draftScope, setDraftScope] = useState<Chosen>(null)
  const [creating, setCreating] = useState(false)
  const [opened, setOpened] = useState<{ messageId: number | null; citation: Citation } | null>(
    null,
  )

  const here = live?.conversationId === id ? live : null
  const scope: Chosen = id === null ? draftScope : (data?.scope?.documents ?? null)

  const send = async (question: string) => {
    if (id !== null) return ask(id, question)
    setCreating(true)
    setRefused('')
    try {
      const created = await createConversation(draftScope && draftScope.map((d) => d.id))
      client.setQueryData(['conversation', created.id], created)
      void ask(created.id, question)
      await navigate(`/chat/${created.id}`, { replace: true })
    } catch (failure) {
      toast(errorMessage(failure), 'error')
      setRefused(question)
      setCreating(false)
      if (failure instanceof ApiError && failure.status === 401)
        void client.invalidateQueries({ queryKey: ['me'] })
    }
  }
  const changeScope = (documents: Chosen) => {
    if (id === null) return setDraftScope(documents)
    setScope.mutate(documents && documents.map((d) => d.id), {
      onError: (failure) => toast(errorMessage(failure), 'error'),
    })
  }

  if (error instanceof ApiError && (error.status === 404 || error.status === 400))
    return (
      <EmptyState icon={FileQuestion} title="Conversation not found">
        <Link to="/chat" className="font-semibold text-pine underline">
          Start a new one
        </Link>
      </EmptyState>
    )

  const returned = (id !== null && unsent?.conversationId === id && unsent.question) || refused
  const messages = (data?.messages ?? []).filter(
    (message) => !here || (message.id !== here.replaces && message.id !== here.messageId),
  )
  // The stored citation as it is now: access may have ended while the panel was open.
  const source =
    opened &&
    (data?.messages
      .find((message) => message.id === opened.messageId)
      ?.citations.find((c) => c.marker === opened.citation.marker) ??
      opened.citation)
  return (
    <div className="flex h-full">
      <div className="flex min-w-0 flex-1 flex-col">
        <h1 className="sr-only">{data?.title ?? 'New conversation'}</h1>
        {isLoading ? (
          <Spinner label="Opening conversation" />
        ) : error ? (
          <div className="p-4">
            <ErrorBanner message={errorMessage(error)} onRetry={() => void refetch()} />
          </div>
        ) : messages.length || here ? (
          <Thread
            messages={messages}
            live={here}
            scoped={scope !== null}
            conversationId={id!}
            onOpen={(messageId, citation) => setOpened({ messageId, citation })}
            onRegenerate={
              live ? undefined : (message, question) => void regenerate(id!, message.id, question)
            }
          />
        ) : (
          <Welcome onAsk={(question) => void send(question)} />
        )}
        <div className="mx-auto mt-auto w-full max-w-3xl px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2 sm:px-6">
          {live && !here && (
            <p className="mb-2 text-sm text-muted">
              An answer is being written in{' '}
              <Link to={`/chat/${live.conversationId}`} className="font-medium text-pine underline">
                another conversation
              </Link>
              .
            </p>
          )}
          <Composer
            returned={returned}
            onEdit={() => {
              if (!returned) return
              setRefused('')
              clearUnsent()
            }}
            busy={live !== null || creating}
            onSend={(question) => void send(question)}
            onStop={stop}
          >
            <ScopePicker
              selected={scope}
              onChange={changeScope}
              disabled={live !== null || creating || setScope.isPending}
            />
          </Composer>
        </div>
      </div>
      {source && (
        <SourcePanel
          key={`${opened?.messageId}-${source.marker}`}
          citation={source}
          onClose={() => setOpened(null)}
        />
      )}
    </div>
  )
}

function Thread({
  messages,
  live,
  scoped,
  conversationId,
  onOpen,
  onRegenerate,
}: {
  messages: Message[]
  live: ReturnType<typeof useChatStream>['live']
  scoped: boolean
  conversationId: number
  onOpen: (messageId: number | null, citation: Citation) => void
  onRegenerate?: (message: Message, question: string) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  // Keep the newest text in view unless the reader scrolled up.
  useEffect(() => {
    const element = box.current
    if (element && follow.current) element.scrollTop = element.scrollHeight
  }, [messages.length, live?.text, live?.phase, live?.sources])

  const last = messages.length - 1
  const asked = live && !messages.some((message) => message.id === live.userMessageId)
  return (
    <div
      ref={box}
      onScroll={({ currentTarget: e }) => {
        follow.current = e.scrollHeight - e.scrollTop - e.clientHeight < 80
      }}
      className="relative min-h-0 flex-1 overflow-y-auto"
    >
      <div className="mx-auto w-full max-w-3xl space-y-6 px-4 py-6 sm:px-6">
        {messages.map((message, index) =>
          message.role === 'user' ? (
            <QuestionView key={message.id} text={message.content} />
          ) : message.status === 'STREAMING' ? (
            <p key={message.id} role="status" className="text-sm text-muted">
              This answer is being written in another window.
            </p>
          ) : (
            <AnswerView
              key={message.id}
              message={message}
              conversationId={conversationId}
              scoped={scoped}
              onOpen={(citation) => onOpen(message.id, citation)}
              onRegenerate={
                index === last && onRegenerate
                  ? () => onRegenerate(message, messages[index - 1]?.content ?? '')
                  : undefined
              }
            />
          ),
        )}
        {asked && !live.replaces && <QuestionView text={live.question} />}
        {live && (
          <LiveAnswerView live={live} onOpen={(citation) => onOpen(live.messageId, citation)} />
        )}
      </div>
    </div>
  )
}

function Welcome({ onAsk }: { onAsk: (question: string) => void }) {
  const { data } = useReadyDocuments('', 3)
  if (!data) return null
  if (!data.total)
    return (
      <EmptyState icon={Upload} title="Upload a document to get started">
        <p>
          LocalMind answers from your own files, with a link to the passage behind every statement.
          Nothing leaves this computer.
        </p>
        <Link
          to="/documents"
          className="inline-flex min-h-10 items-center rounded-lg bg-pine px-4 font-medium text-on-pine hover:bg-pine-strong"
        >
          Go to documents
        </Link>
      </EmptyState>
    )
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-end overflow-y-auto px-4 pb-4 pt-10 sm:justify-center sm:px-6">
      <h2 className="text-2xl font-semibold tracking-tight">What do you want to know?</h2>
      <p className="mt-1 text-muted">
        Answers come only from the documents you can read, with their sources.
      </p>
      <ul className="mt-5 divide-y divide-line border-y border-line">
        {data.items.map(({ id, title }) => {
          const question = `What are the main points of ${title}?`
          return (
            <li key={id}>
              <button
                type="button"
                onClick={() => onAsk(question)}
                className="min-h-12 w-full px-1 py-2.5 text-left hover:bg-sunken"
              >
                {question}
              </button>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

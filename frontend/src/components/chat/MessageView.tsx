import {
  CircleSlash,
  Copy,
  ListTree,
  RotateCcw,
  SearchX,
  ThumbsDown,
  ThumbsUp,
  type LucideIcon,
} from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { errorMessage } from '../../api/client'
import { useFeedback } from '../../hooks/useConversations'
import type { LiveAnswer, Phase } from '../../lib/chatStream'
import { formatCount } from '../../lib/format'
import type { Citation, Message } from '../../types/chat'
import { useToast } from '../Toast'
import { Button, ErrorBanner, IconButton } from '../ui'
import { AnswerText } from './AnswerText'
import { GroundingBadge } from './GroundingBadge'
import { RetrievalDetails } from './RetrievalDetails'
import { SourceList } from './SourceList'

type Open = (citation: Citation) => void

export function QuestionView({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-pine-soft px-4 py-2.5">
        <span className="sr-only">You asked: </span>
        {text}
      </div>
    </div>
  )
}

const failures: Record<string, string> = {
  LLM_UNAVAILABLE:
    'The local AI model is not reachable. Check that Ollama is running, then try again.',
  MODEL_NOT_FOUND:
    'The AI model is not installed. An administrator can see which one on the server.',
  EMBEDDER_UNAVAILABLE:
    'Search is unavailable because the embedding model is not reachable. Check that Ollama is running.',
  INTERRUPTED: 'LocalMind was restarted while this answer was being written.',
}

export function AnswerView({
  message,
  conversationId,
  scoped,
  onOpen,
  onRegenerate,
}: {
  message: Message
  conversationId: number
  scoped: boolean
  onOpen: Open
  onRegenerate?: () => void
}) {
  const [details, setDetails] = useState(false)
  const toast = useToast()
  const { status, content, citations } = message
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(content.replace(/ ?\[\d+\]/g, ''))
      toast('Answer copied')
    } catch {
      toast('Your browser only allows copying over HTTPS or on the laptop itself.', 'error')
    }
  }
  return (
    <article aria-label="Answer">
      {status === 'ABSTAINED' ? (
        <Abstention message={message} scoped={scoped} />
      ) : status === 'FAILED' ? (
        <ErrorBanner
          message={
            failures[message.error_code ?? ''] ?? 'Something went wrong while answering. Try again.'
          }
        />
      ) : (
        <AnswerText text={content} citations={citations} onOpen={onOpen} />
      )}
      {status === 'CANCELLED' && (
        <p className="mt-2 flex items-center gap-1.5 text-sm text-muted">
          <CircleSlash aria-hidden className="size-4" />{' '}
          {content
            ? 'Stopped. This text was not checked against the sources.'
            : 'Stopped before an answer was written.'}
        </p>
      )}
      {status === 'COMPLETE' && (
        <>
          <GroundingBadge grounding={message.grounding} />
          <SourceList title="Sources" sources={citations} onOpen={onOpen} />
        </>
      )}
      <div className="-ml-2.5 mt-1 flex flex-wrap items-center">
        {status === 'COMPLETE' && (
          <IconButton label="Copy answer" icon={Copy} onClick={() => void copy()} />
        )}
        {(status === 'COMPLETE' || status === 'ABSTAINED') && (
          <Rating message={message} conversationId={conversationId} />
        )}
        {onRegenerate && (
          <IconButton label="Regenerate answer" icon={RotateCcw} onClick={onRegenerate} />
        )}
        <IconButton
          label="Retrieval details"
          icon={ListTree}
          aria-expanded={details}
          onClick={() => setDetails(!details)}
        />
      </div>
      {details && <RetrievalDetails message={message} />}
    </article>
  )
}

function Abstention({ message, scoped }: { message: Message; scoped: boolean }) {
  const empty = message.abstain_reason === 'NO_DOCUMENTS'
  return (
    <div className="rounded-xl border border-line bg-surface px-4 py-3">
      <p className="flex gap-2.5 font-medium">
        <SearchX aria-hidden className="mt-0.5 size-5 shrink-0 text-muted" />
        {message.content}
      </p>
      <ul className="mt-2 list-disc space-y-1 pl-12 text-sm text-muted">
        {!empty && <li>Rephrase the question with words the document would use.</li>}
        {scoped && <li>Search all documents instead of the selected ones.</li>}
        <li>
          <Link to="/documents" className="font-medium text-pine underline">
            Upload a document
          </Link>{' '}
          that covers this.
        </li>
      </ul>
    </div>
  )
}

function Rating({ message, conversationId }: { message: Message; conversationId: number }) {
  const [commenting, setCommenting] = useState(false)
  const feedback = useFeedback(conversationId, message.id)
  const toast = useToast()
  const rating = message.feedback?.rating
  const rate = (value: number) => {
    const next = rating === value ? null : value
    setCommenting(next === -1)
    feedback.mutate({ rating: next }, { onError: (error) => toast(errorMessage(error), 'error') })
  }
  const buttons: [string, number, LucideIcon][] = [
    ['Good answer', 1, ThumbsUp],
    ['Bad answer', -1, ThumbsDown],
  ]
  return (
    <>
      {buttons.map(([label, value, icon]) => (
        <IconButton
          key={value}
          label={label}
          icon={icon}
          aria-pressed={rating === value}
          className={rating === value ? 'bg-pine-soft text-pine-strong' : ''}
          onClick={() => rate(value)}
        />
      ))}
      {commenting && (
        <form
          className="order-last my-2 flex w-full flex-wrap gap-2 pl-2.5"
          onSubmit={(event) => {
            event.preventDefault()
            const comment = String(new FormData(event.currentTarget).get('comment'))
            feedback.mutate(
              { rating: -1, comment },
              {
                onSuccess: () => {
                  setCommenting(false)
                  toast('Comment saved')
                },
                onError: (error) => toast(errorMessage(error), 'error'),
              },
            )
          }}
        >
          <input
            name="comment"
            aria-label="What was wrong?"
            placeholder="What was wrong? (optional)"
            maxLength={1000}
            defaultValue={message.feedback?.comment ?? ''}
            className="field min-w-48 flex-1"
          />
          <Button type="submit">Save</Button>
          <Button variant="ghost" onClick={() => setCommenting(false)}>
            Skip
          </Button>
        </form>
      )}
    </>
  )
}

const phases: Record<Phase, (live: LiveAnswer) => ReactNode> = {
  searching: () => 'Searching your documents',
  queued: () => 'Waiting for another answer to finish',
  reading: (live) => `Reading ${formatCount(live.sources.length, 'source')}`,
  writing: () => 'Writing',
  verifying: () => 'Checking the answer against its sources',
  done: () => 'Finishing',
}

export function LiveAnswerView({ live, onOpen }: { live: LiveAnswer; onOpen: Open }) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const timer = window.setInterval(
      () => setSeconds(Math.floor((Date.now() - live.startedAt) / 1000)),
      1000,
    )
    return () => window.clearInterval(timer)
  }, [live.startedAt])
  return (
    <article aria-label="Answer in progress" aria-busy={live.phase !== 'done'}>
      {live.text && <AnswerText text={live.text} citations={live.sources} onOpen={onOpen} />}
      {live.error ? (
        <ErrorBanner message={live.error} />
      ) : (
        <p className="mt-2 flex items-center gap-2 text-sm text-muted">
          <span aria-hidden className="size-2 animate-pulse rounded-full bg-pine" />
          <span role="status">{phases[live.phase](live)}</span>
          {seconds >= 5 && <span className="tabular-nums">{seconds} s</span>}
        </p>
      )}
      {seconds >= 15 && live.phase === 'reading' && (
        <p className="mt-1 text-sm text-muted">
          Without a graphics card this can take a few minutes. You can open the sources meanwhile.
        </p>
      )}
      <SourceList title="Sources found" sources={live.sources} onOpen={onOpen} />
    </article>
  )
}

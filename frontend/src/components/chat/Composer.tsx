import { ArrowUp, Square } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { useMediaQuery } from '../../hooks/useMediaQuery'

const MAX = 2000

export function Composer({
  busy,
  returned = '',
  onEdit,
  onSend,
  onStop,
  children,
}: {
  busy: boolean
  /** A question that could not be sent. It is put in front of anything typed since. */
  returned?: string
  /** The user changed the text, so `returned` is no longer needed. */
  onEdit?: () => void
  onSend: (question: string) => void
  onStop: () => void
  children?: ReactNode
}) {
  const [text, setText] = useState(returned)
  const [taken, setTaken] = useState(returned)
  if (returned !== taken) {
    setTaken(returned)
    if (returned) setText(text.trim() ? `${returned}\n\n${text}` : returned)
  }
  const input = useRef<HTMLTextAreaElement>(null)
  // On a touch keyboard, Enter makes a new line; the button sends.
  const touch = useMediaQuery('(pointer: coarse)')

  // Ready to type after opening a conversation, without raising a touch keyboard.
  useEffect(() => {
    if (!touch && (document.activeElement ?? document.body) === document.body)
      input.current?.focus({ preventScroll: true })
  }, [touch])
  useLayoutEffect(() => {
    const element = input.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = `${Math.min(element.scrollHeight, 180)}px`
  }, [text])

  const send = () => {
    const question = text.trim()
    if (!question || busy || text.length > MAX) return
    onSend(question)
    setText('')
  }
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        send()
      }}
      className="rounded-2xl border border-line bg-surface p-2 shadow-sm focus-within:border-pine"
    >
      <textarea
        ref={input}
        rows={1}
        value={text}
        maxLength={MAX}
        aria-label="Question"
        placeholder="Ask about your documents"
        onChange={(event) => {
          setText(event.target.value)
          onEdit?.()
        }}
        onKeyDown={(event) => {
          if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || touch)
            return
          event.preventDefault()
          send()
        }}
        className="block w-full resize-none bg-transparent px-2 py-1.5 text-base outline-none placeholder:text-muted"
      />
      <div className="flex items-center justify-between gap-2">
        {children}
        <span className="ml-auto flex items-center gap-2">
          {text.length > MAX - 200 && (
            <span
              className={`text-sm tabular-nums ${text.length > MAX ? 'font-medium text-danger' : 'text-muted'}`}
            >
              {text.length} / {MAX}
            </span>
          )}
          {busy ? (
            <button
              type="button"
              aria-label="Stop answering"
              title="Stop answering"
              onClick={onStop}
              className="grid size-10 place-items-center rounded-full bg-ink text-paper"
            >
              <Square aria-hidden className="size-4 fill-current" />
            </button>
          ) : (
            <button
              type="submit"
              aria-label="Send question"
              title="Send question"
              disabled={!text.trim() || text.length > MAX}
              className="grid size-10 place-items-center rounded-full bg-pine text-on-pine disabled:opacity-40"
            >
              <ArrowUp aria-hidden className="size-5" />
            </button>
          )}
        </span>
      </div>
    </form>
  )
}

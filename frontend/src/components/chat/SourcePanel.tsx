import { ExternalLink, FileText, X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { Link } from 'react-router'
import { ApiError, errorMessage } from '../../api/client'
import { useChunk } from '../../hooks/useConversations'
import { useIsDesktop } from '../../hooks/useMediaQuery'
import type { Chunk } from '../../types'
import type { Citation } from '../../types/chat'
import { ErrorBanner, IconButton, Spinner } from '../ui'

/** Back to the citation. When the answer was finished meanwhile, its stored copy has a new button. */
function returnFocus(opener: Element | null) {
  if (!(opener instanceof HTMLElement)) return
  const label = opener.getAttribute('aria-label')
  const copies = [...document.querySelectorAll<HTMLElement>('main button')].filter(
    (button) => label !== null && button.getAttribute('aria-label') === label,
  )
  const target = opener.isConnected ? opener : copies.at(-1)
  target?.focus()
}

/** Beside the conversation on a laptop, a bottom sheet on a phone. */
export function SourcePanel({ citation, onClose }: { citation: Citation; onClose: () => void }) {
  const desktop = useIsDesktop()
  return desktop ? (
    <Panel citation={citation} onClose={onClose} />
  ) : (
    <Sheet citation={citation} onClose={onClose} />
  )
}

function Panel({ citation, onClose }: { citation: Citation; onClose: () => void }) {
  const ref = useRef<HTMLElement>(null)
  useEffect(() => {
    const opener = document.activeElement
    ref.current?.focus()
    return () => {
      returnFocus(opener)
    }
  }, [])
  return (
    // Escape closes the panel from anywhere inside it.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <aside
      ref={ref}
      tabIndex={-1}
      aria-label="Source"
      onKeyDown={(event) => event.key === 'Escape' && onClose()}
      className="flex w-[26rem] shrink-0 flex-col border-l border-line bg-surface outline-none"
    >
      <Content citation={citation} onClose={onClose} />
    </aside>
  )
}

function Sheet({ citation, onClose }: { citation: Citation; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const opener = document.activeElement
    const dialog = ref.current
    if (dialog && !dialog.open) dialog.showModal()
    return () => {
      dialog?.close()
      returnFocus(opener)
    }
  }, [])
  return (
    // A tap on the backdrop lands on the dialog element itself.
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions
    <dialog
      ref={ref}
      aria-label="Source"
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      onClick={(event) => event.target === ref.current && onClose()}
      className="mx-0 mb-0 mt-auto h-[78dvh] max-h-none w-full max-w-none rounded-t-2xl bg-surface"
    >
      <div className="flex h-full flex-col">
        <Content citation={citation} onClose={onClose} />
      </div>
    </dialog>
  )
}

function Content({ citation, onClose }: { citation: Citation; onClose: () => void }) {
  const { data, error, isLoading, refetch } = useChunk(
    citation.available ? citation.chunk_id : null,
  )
  const cited = useRef<HTMLDivElement>(null)
  useEffect(() => {
    // A long passage may not fit, so aim for the quoted sentence inside it.
    const target = cited.current?.querySelector('mark') ?? cited.current
    if (data) target?.scrollIntoView({ block: 'center' })
  }, [data])

  const gone = !citation.available || (error instanceof ApiError && error.status === 404)
  const title = data?.document_title ?? citation.document_title
  const page = data?.chunk.page_start
  return (
    <>
      <header className="flex items-start gap-2 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1">
          <h2 className="break-words font-semibold">{title}</h2>
          {!gone && <p className="text-sm text-muted">{citation.location_label}</p>}
        </div>
        <IconButton label="Close source" icon={X} className="-mr-2" onClick={onClose} />
      </header>
      <div className="relative min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {gone ? (
          <p className="rounded-lg bg-sunken px-4 py-3 text-sm">
            Source no longer available to you. The document was deleted, or its owner stopped
            sharing it.
          </p>
        ) : citation.chunk_id === null ? (
          <>
            <p className="mb-3 rounded-lg bg-sunken px-4 py-3 text-sm">
              The document was processed again since this answer. This is the passage as it was
              then.
            </p>
            <p className="document-text bg-mark text-on-mark">{citation.snippet}</p>
          </>
        ) : isLoading ? (
          <Spinner label="Opening source" />
        ) : error ? (
          <ErrorBanner message={errorMessage(error)} onRetry={() => void refetch()} />
        ) : (
          data && (
            <>
              {data.previous && <Passage chunk={data.previous} />}
              <div ref={cited} className="my-4 rounded-sm bg-mark px-3 py-2 text-on-mark">
                <h3 className="sr-only">Cited passage</h3>
                <Passage chunk={data.chunk} quote={citation.snippet} />
              </div>
              {data.next && <Passage chunk={data.next} />}
            </>
          )
        )}
      </div>
      {!gone && citation.document_id !== null && (
        <footer className="flex flex-wrap gap-2 border-t border-line p-3">
          <a
            href={`/api/v1/documents/${citation.document_id}/file${page ? `#page=${page}` : ''}`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-pine px-3.5 text-sm font-medium text-on-pine hover:bg-pine-strong"
          >
            <ExternalLink aria-hidden className="size-4" />
            {page ? `Open original at page ${page}` : 'Open original'}
          </a>
          <Link
            to={`/documents/${citation.document_id}`}
            className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-line px-3.5 text-sm font-medium hover:bg-sunken"
          >
            <FileText aria-hidden className="size-4" /> View document
          </Link>
        </footer>
      )}
    </>
  )
}

/** A chunk without the context line that was added for indexing. */
function Passage({ chunk, quote }: { chunk: Chunk; quote?: string | null }) {
  const text = chunk.text.slice(chunk.text.indexOf('\n') + 1)
  const [before, match, after] = splitAt(text, quote)
  return (
    <p className="document-text">
      {before}
      {match && (
        <mark className="bg-transparent text-inherit underline decoration-mark-strong decoration-[3px] underline-offset-4">
          {match}
        </mark>
      )}
      {after}
    </p>
  )
}

/** Finds the quoted sentences in the passage, whatever the line breaks. */
export function splitAt(text: string, quote?: string | null): [string, string, string] {
  const words = (quote ?? '').replace(/ …$/, '').split(/\s+/).filter(Boolean)
  if (!words.length) return [text, '', '']
  const pattern = words.map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s+')
  const found = new RegExp(pattern).exec(text)
  if (!found) return [text, '', '']
  const end = found.index + found[0].length
  return [text.slice(0, found.index), found[0], text.slice(end)]
}

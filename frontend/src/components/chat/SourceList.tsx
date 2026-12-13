import type { Citation } from '../../types/chat'
import { describe } from './CitationChip'

/** What an answer is based on: document and place, one line each. */
export function SourceList({
  title,
  sources,
  onOpen,
}: {
  title: string
  sources: Citation[]
  onOpen: (citation: Citation) => void
}) {
  if (!sources.length) return null
  return (
    <section aria-label={title} className="mt-3">
      <h3 className="text-sm font-semibold text-muted">{title}</h3>
      <ul className="mt-1">
        {sources.map((source) => (
          <li key={source.marker}>
            <button
              type="button"
              aria-label={`Open ${describe(source)}`}
              onClick={() => onOpen(source)}
              className="flex min-h-10 w-full items-baseline gap-2.5 rounded-lg px-2 py-2 text-left text-sm hover:bg-sunken"
            >
              <span
                className={`grid h-5 min-w-5 shrink-0 place-items-center rounded px-1 text-xs font-bold tabular-nums ${source.available ? 'bg-mark-strong text-[#2b2200]' : 'bg-sunken text-muted'}`}
              >
                {source.marker}
              </span>
              <span className="min-w-0">
                <span className="font-medium">{source.document_title}</span>{' '}
                <span className="text-muted">
                  {source.available ? source.location_label : 'Source no longer available to you'}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

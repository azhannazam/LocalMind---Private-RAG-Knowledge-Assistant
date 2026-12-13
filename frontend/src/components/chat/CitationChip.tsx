import { useState } from 'react'
import type { Citation } from '../../types/chat'

const PREVIEW_HEIGHT = 200

export function describe(citation: Citation): string {
  return citation.available
    ? `Source ${citation.marker}: ${citation.document_title}, ${citation.location_label}`
    : `Source ${citation.marker}: no longer available to you`
}

/** The numbered marker in an answer. Hover previews the passage, a click opens it in context. */
export function CitationChip({
  citation,
  onOpen,
}: {
  citation: Citation
  onOpen: (citation: Citation) => void
}) {
  const { available, marker } = citation
  const [below, setBelow] = useState(false)
  return (
    <span
      className="group/cite relative inline-block"
      onPointerEnter={({ currentTarget }) =>
        setBelow(currentTarget.getBoundingClientRect().top < PREVIEW_HEIGHT)
      }
    >
      <button
        type="button"
        aria-label={describe(citation)}
        onClick={() => onOpen(citation)}
        className={`relative mx-0.5 inline-grid h-5 min-w-5 place-items-center rounded px-1 align-[0.1em] text-xs font-bold tabular-nums leading-none before:absolute before:-inset-1.5 ${available ? 'bg-mark-strong text-[#2b2200] hover:brightness-95' : 'bg-sunken text-muted line-through'}`}
      >
        {marker}
      </button>
      <span
        aria-hidden
        className={`pointer-events-none absolute ${below ? 'top-full mt-2' : 'bottom-full mb-2'} left-1/2 z-20 hidden w-72 -translate-x-1/2 rounded-lg border border-line bg-surface p-3 text-left text-sm font-normal shadow-lg [@media(hover:hover)]:group-hover/cite:block`}
      >
        {available ? (
          <>
            <span className="block font-semibold">{citation.document_title}</span>
            <span className="block text-muted">{citation.location_label}</span>
            <span className="mt-1.5 line-clamp-4 font-serif">{citation.snippet}</span>
          </>
        ) : (
          'Source no longer available to you'
        )}
      </span>
    </span>
  )
}

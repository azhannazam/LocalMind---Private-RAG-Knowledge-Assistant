import { ChevronLeft, ChevronRight, Layers } from 'lucide-react'
import { useEffect, useState } from 'react'
import { errorMessage } from '../api/client'
import { useChunks } from '../hooks/useDocuments'
import { formatCount } from '../lib/format'
import { Button, EmptyState, ErrorBanner, Spinner } from './ui'

const kinds: Record<string, string> = {
  TEXT: 'Text',
  TABLE: 'Table',
  SHEET_ROWS: 'Rows',
  SHEET_SUMMARY: 'Sheet overview',
}

/** The passages exactly as they are indexed and shown to the model. */
export function ChunkBrowser({ documentId }: { documentId: number }) {
  const [page, setPage] = useState(1)
  const { data, error, isPending, refetch } = useChunks(documentId, page)
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : page
  // A replaced file may have fewer passages than the one being read.
  useEffect(() => setPage((current) => Math.min(current, pages)), [pages])
  if (isPending) return <Spinner label="Loading passages" />
  if (error) return <ErrorBanner message={errorMessage(error)} onRetry={() => void refetch()} />
  if (!data.total)
    return (
      <EmptyState icon={Layers} title="No passages yet">
        <p>Passages appear here once the document has been processed.</p>
      </EmptyState>
    )
  return (
    <div className="space-y-3">
      <ol className="card divide-y divide-line">
        {data.items.map((chunk) => (
          <li key={chunk.id} className="px-4 py-3">
            <p className="mb-1.5 flex flex-wrap justify-between gap-x-4 text-sm">
              <span className="font-medium">{chunk.location_label}</span>
              <span className="text-muted">
                {kinds[chunk.content_type]}, {formatCount(chunk.token_count, 'token')}
              </span>
            </p>
            <p className="whitespace-pre-wrap break-words font-serif text-[0.9375rem] leading-relaxed">
              {chunk.text}
            </p>
          </li>
        ))}
      </ol>
      {pages > 1 && (
        <nav aria-label="Passage pages" className="flex items-center justify-end gap-2 text-sm">
          <Button icon={ChevronLeft} disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous
          </Button>
          <span className="tabular-nums text-muted">
            {page} / {pages}
          </span>
          <Button icon={ChevronRight} disabled={page >= pages} onClick={() => setPage(page + 1)}>
            Next
          </Button>
        </nav>
      )}
    </div>
  )
}

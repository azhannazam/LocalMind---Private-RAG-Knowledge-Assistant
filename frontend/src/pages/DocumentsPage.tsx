import { ChevronLeft, ChevronRight, FileText, Search } from 'lucide-react'
import { useDeferredValue, useState } from 'react'
import { Link } from 'react-router'
import { errorMessage } from '../api/client'
import { IngestionProgress, TypeIcon, VisibilityBadge } from '../components/documents'
import { Button, EmptyState, ErrorBanner, Spinner } from '../components/ui'
import { UploadDropzone } from '../components/UploadDropzone'
import { emptyFilters, useDocuments, type DocumentFilters } from '../hooks/useDocuments'
import { formatBytes, formatCount, formatDate } from '../lib/format'
import type { LibraryDocument } from '../types'

const selects: {
  key: 'file_type' | 'status' | 'owner' | 'sort'
  label: string
  options: [string, string][]
}[] = [
  {
    key: 'file_type',
    label: 'Type',
    options: [
      ['', 'All types'],
      ...['PDF', 'DOCX', 'XLSX', 'TXT', 'MD', 'CSV'].map((t): [string, string] => [t, t]),
    ],
  },
  {
    key: 'status',
    label: 'Status',
    options: [
      ['', 'Any status'],
      ['READY', 'Ready'],
      ['QUEUED', 'Waiting'],
      ['FAILED', 'Failed'],
    ],
  },
  {
    key: 'owner',
    label: 'Owner',
    options: [
      ['', 'Any owner'],
      ['me', 'Mine'],
      ['others', 'From others'],
    ],
  },
  {
    key: 'sort',
    label: 'Sort',
    options: [
      ['-created_at', 'Newest first'],
      ['created_at', 'Oldest first'],
      ['title', 'Title A–Z'],
      ['-file_size_bytes', 'Largest first'],
    ],
  },
]

export function DocumentsPage() {
  const [filters, setFilters] = useState<DocumentFilters>(emptyFilters)
  const deferred = useDeferredValue(filters)
  const { data, error, isPending, refetch } = useDocuments(deferred)
  const filtered = Boolean(filters.q || filters.file_type || filters.status || filters.owner)
  const set = (change: Partial<DocumentFilters>) =>
    setFilters((current) => ({ ...current, page: 1, ...change }))
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1

  return (
    <div className="mx-auto w-full max-w-5xl space-y-5 px-4 py-6 sm:px-6">
      <h1 className="text-2xl font-semibold tracking-tight">Documents</h1>
      <UploadDropzone />

      <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        <div className="relative sm:min-w-56 sm:flex-1">
          <Search aria-hidden className="absolute left-3 top-3 size-4 text-muted" />
          <input
            type="search"
            aria-label="Search by title"
            placeholder="Search by title"
            value={filters.q}
            maxLength={200}
            onChange={(event) => set({ q: event.target.value })}
            className="field min-h-10 pl-9"
          />
        </div>
        <div className="grid grid-cols-2 gap-2 sm:flex">
          {selects.map(({ key, label, options }) => (
            <select
              key={key}
              aria-label={label}
              value={filters[key]}
              onChange={(event) => set({ [key]: event.target.value })}
              className="field min-h-10 sm:w-auto"
            >
              {options.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          ))}
        </div>
      </div>

      {error && <ErrorBanner message={errorMessage(error)} onRetry={() => void refetch()} />}
      {isPending && <Spinner label="Loading documents" />}
      {data && !data.items.length && (
        <EmptyState
          icon={FileText}
          title={filtered ? 'No documents match these filters' : 'Your library is empty'}
        >
          {filtered ? (
            <Button onClick={() => setFilters(emptyFilters)}>Clear filters</Button>
          ) : (
            <p>Add a policy, a report or a spreadsheet above. It is processed on this computer.</p>
          )}
        </EmptyState>
      )}
      {data && data.items.length > 0 && (
        <>
          <ul className="card divide-y divide-line">
            {data.items.map((document) => (
              <DocumentRow key={document.id} document={document} />
            ))}
          </ul>
          <nav aria-label="Pages" className="flex items-center justify-between text-sm text-muted">
            <span>{formatCount(data.total, 'document')}</span>
            {pages > 1 && (
              <span className="flex items-center gap-2">
                <Button
                  icon={ChevronLeft}
                  disabled={filters.page <= 1}
                  onClick={() => set({ page: filters.page - 1 })}
                >
                  Previous
                </Button>
                <span className="tabular-nums">
                  {filters.page} / {pages}
                </span>
                <Button
                  icon={ChevronRight}
                  disabled={filters.page >= pages}
                  onClick={() => set({ page: filters.page + 1 })}
                >
                  Next
                </Button>
              </span>
            )}
          </nav>
        </>
      )}
    </div>
  )
}

function DocumentRow({ document }: { document: LibraryDocument }) {
  const facts = [
    document.is_owner ? null : document.owner.display_name,
    formatBytes(document.file_size_bytes),
    document.page_count ? formatCount(document.page_count, 'page') : null,
    document.sheet_count ? formatCount(document.sheet_count, 'sheet') : null,
    formatDate(document.created_at),
  ].filter(Boolean)
  return (
    <li className="flex items-start gap-3 px-3 py-3 sm:items-center sm:px-4">
      <TypeIcon type={document.file_type} />
      <div className="min-w-0 flex-1">
        <Link
          to={`/documents/${document.id}`}
          className="break-words font-medium underline-offset-2 hover:underline"
        >
          {document.title}
        </Link>
        <p className="mt-0.5 text-sm text-muted">{facts.join(', ')}</p>
        <div className="mt-2 flex items-center gap-4 sm:hidden">
          <VisibilityBadge visibility={document.visibility} />
          <IngestionProgress document={document} />
        </div>
      </div>
      <div className="hidden w-24 sm:block">
        <VisibilityBadge visibility={document.visibility} />
      </div>
      <div className="hidden w-28 sm:block">
        <IngestionProgress document={document} />
      </div>
    </li>
  )
}

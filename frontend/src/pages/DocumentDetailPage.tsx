import { ArrowLeft, Download, FileQuestion, Pencil, RefreshCw, Replace, Trash2 } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ApiError, errorMessage } from '../api/client'
import { ChunkBrowser } from '../components/ChunkBrowser'
import { IngestionProgress, VisibilityBadge } from '../components/documents'
import { SharingCard } from '../components/Sharing'
import { useToast } from '../components/Toast'
import { Button, Dialog, EmptyState, ErrorBanner, Spinner, TextField } from '../components/ui'
import { useCurrentUser } from '../hooks/useAuth'
import { useDocument, useDocumentActions } from '../hooks/useDocuments'
import { formatBytes, formatDateTime, formatDuration } from '../lib/format'
import type { LibraryDocument } from '../types'

export function DocumentDetailPage() {
  const id = Number(useParams().id)
  const { data: document, error, isPending, refetch } = useDocument(id)

  if (isPending) return <Spinner label="Loading document" />
  if (error instanceof ApiError && error.status === 404)
    return (
      <EmptyState icon={FileQuestion} title="Document not available">
        <p>It does not exist, was deleted, or is not shared with you.</p>
        <Link to="/documents" className="font-semibold text-pine underline">
          Back to documents
        </Link>
      </EmptyState>
    )
  if (error)
    return (
      <div className="p-6">
        <ErrorBanner message={errorMessage(error)} onRetry={() => void refetch()} />
      </div>
    )
  return <Detail document={document} />
}

const isBusy = (document: LibraryDocument) => !['READY', 'FAILED'].includes(document.status)

function Detail({ document }: { document: LibraryDocument }) {
  const facts: [string, string | null][] = [
    ['File', document.original_filename],
    ['Size', formatBytes(document.file_size_bytes)],
    ['Owner', document.is_owner ? 'You' : document.owner.display_name],
    ['Uploaded', formatDateTime(document.created_at)],
    ['Pages', document.page_count?.toLocaleString() ?? null],
    ['Sheets', document.sheet_count?.toLocaleString() ?? null],
    ['Passages', document.chunk_count.toLocaleString()],
    ['Tokens', document.token_count.toLocaleString()],
    ['Text recognition', document.used_ocr ? 'Used for scanned pages' : null],
    ['Embedding model', document.embedding_model],
    [
      'Processing time',
      document.timings?.total_ms === undefined ? null : formatDuration(document.timings.total_ms),
    ],
  ]
  return (
    <div className="mx-auto w-full max-w-4xl space-y-6 px-4 py-6 sm:px-6">
      <div>
        <Link
          to="/documents"
          className="inline-flex min-h-10 items-center gap-1.5 text-sm font-medium text-muted hover:text-ink"
        >
          <ArrowLeft aria-hidden className="size-4" /> Documents
        </Link>
        <h1 className="break-words text-2xl font-semibold tracking-tight">{document.title}</h1>
        <div className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-2">
          <VisibilityBadge visibility={document.visibility} />
          <IngestionProgress document={document} />
        </div>
      </div>

      <Actions document={document} />
      {document.status === 'FAILED' && (
        <ErrorBanner message={document.error_message ?? 'This document could not be processed.'} />
      )}
      {document.status !== 'FAILED' && document.error_message && (
        <p role="status" className="rounded-lg bg-warn-soft px-4 py-3 text-sm text-warn">
          {document.error_message}
        </p>
      )}

      {document.is_owner && <SharingCard document={document} />}

      <section aria-labelledby="facts-heading">
        <h2 id="facts-heading" className="mb-2 font-semibold">
          Details
        </h2>
        <dl className="card grid gap-x-8 px-4 py-1 sm:grid-cols-2">
          {facts
            .filter(([, value]) => value !== null)
            .map(([label, value]) => (
              <div key={label} className="flex justify-between gap-4 py-2 text-sm">
                <dt className="text-muted">{label}</dt>
                <dd className="min-w-0 break-words text-right font-medium">{value}</dd>
              </div>
            ))}
        </dl>
      </section>

      <section aria-labelledby="chunks-heading">
        <h2 id="chunks-heading" className="font-semibold">
          Passages
        </h2>
        <p className="mb-2 text-sm text-muted">
          What LocalMind can search and quote, exactly as indexed.
        </p>
        <ChunkBrowser documentId={document.id} />
      </section>
    </div>
  )
}

function Actions({ document }: { document: LibraryDocument }) {
  const [dialog, setDialog] = useState<'rename' | 'delete' | null>(null)
  const file = useRef<HTMLInputElement>(null)
  const navigate = useNavigate()
  const toast = useToast()
  const { rename, remove, replace, reingest } = useDocumentActions(document.id)
  // Administrators may tidy up documents, but not rename, share or replace them (FR-AC-2).
  const mayTidyUp = useCurrentUser().data?.role === 'admin' || document.is_owner
  const close = () => setDialog(null)
  const onError = (error: Error) => toast(errorMessage(error), 'error')

  return (
    <div className="flex flex-wrap gap-2">
      <a
        href={`/api/v1/documents/${document.id}/file`}
        target="_blank"
        rel="noreferrer"
        className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-line bg-surface px-3.5 text-sm font-medium hover:bg-sunken"
      >
        <Download aria-hidden className="size-4" />
        {document.file_type === 'PDF' ? 'Open original' : 'Download'}
      </a>
      {document.is_owner && (
        <>
          <Button icon={Pencil} onClick={() => setDialog('rename')}>
            Rename
          </Button>
          <Button icon={Replace} busy={replace.isPending} onClick={() => file.current?.click()}>
            Replace file
          </Button>
          <input
            ref={file}
            type="file"
            accept=".pdf,.docx,.xlsx,.txt,.md,.csv"
            aria-label="Replacement file"
            className="sr-only"
            tabIndex={-1}
            onChange={(event) => {
              const chosen = event.target.files?.[0]
              event.target.value = ''
              if (chosen)
                replace.mutate(chosen, {
                  onSuccess: () => toast('File replaced. Processing has started.'),
                  onError,
                })
            }}
          />
        </>
      )}
      {mayTidyUp && (
        <>
          <Button
            icon={RefreshCw}
            disabled={isBusy(document)}
            busy={reingest.isPending}
            onClick={() => reingest.mutate(undefined, { onError })}
          >
            {document.status === 'FAILED' ? 'Try again' : 'Process again'}
          </Button>
          <Button icon={Trash2} className="text-danger" onClick={() => setDialog('delete')}>
            Delete
          </Button>
        </>
      )}

      {dialog === 'rename' && (
        <Dialog title="Rename document" onClose={close}>
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault()
              const title = String(new FormData(event.currentTarget).get('title'))
              rename.mutate(title, { onSuccess: close })
            }}
          >
            {rename.isError && <ErrorBanner message={errorMessage(rename.error)} />}
            <TextField
              label="Title"
              name="title"
              defaultValue={document.title}
              maxLength={200}
              required
              pattern=".*\S.*"
              title="Enter a title"
            />
            <div className="flex justify-end gap-2">
              <Button onClick={close}>Cancel</Button>
              <Button type="submit" variant="primary" busy={rename.isPending}>
                Rename
              </Button>
            </div>
          </form>
        </Dialog>
      )}
      {dialog === 'delete' && (
        <Dialog title="Delete this document?" onClose={close}>
          {!document.is_owner && (
            <p className="mb-3 text-sm font-medium">
              This document belongs to {document.owner.display_name}. The deletion is recorded in
              the audit log.
            </p>
          )}
          <p className="text-sm">
            The file and everything indexed from it are removed for good. Earlier answers keep their
            text, but their sources are marked as no longer available.
          </p>
          {remove.isError && (
            <div className="mt-3">
              <ErrorBanner message={errorMessage(remove.error)} />
            </div>
          )}
          <div className="mt-5 flex justify-end gap-2">
            <Button onClick={close}>Cancel</Button>
            <Button
              variant="danger"
              busy={remove.isPending}
              onClick={() =>
                remove.mutate(undefined, {
                  onSuccess: () => {
                    toast('Document deleted')
                    void navigate('/documents', { replace: true })
                  },
                })
              }
            >
              Delete document
            </Button>
          </div>
        </Dialog>
      )}
    </div>
  )
}

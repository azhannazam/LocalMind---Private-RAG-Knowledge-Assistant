import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { useIndexActions, useIndexStatus } from '../../hooks/useAdmin'
import { formatCount, formatDateTime } from '../../lib/format'
import type { IndexStatus } from '../../types/admin'
import { useToast } from '../Toast'
import { Button, Dialog, ErrorBanner, Spinner } from '../ui'

const states: Record<IndexStatus['state'], { title: string; text: string }> = {
  OK: {
    title: 'The index is complete',
    text: 'Every passage has its vector, and none is left over.',
  },
  INCONSISTENT: {
    title: 'The index has gaps',
    text: 'Some passages cannot be found by meaning. Repair adds what is missing.',
  },
  REINDEX_REQUIRED: {
    title: 'The index has to be rebuilt',
    text: 'It was made with another embedding model than the one in the settings.',
  },
  REINDEXING: {
    title: 'The index is being rebuilt',
    text: 'Search keeps using the old index until the new one is complete.',
  },
}

const reasons: Record<string, string> = {
  EMBEDDER_UNAVAILABLE: 'the embedding model did not answer',
  MODEL_NOT_FOUND: 'the embedding model is not installed',
  INTERRUPTED: 'it was interrupted repeatedly',
}

type Question = { kind: 'embed' } | { kind: 'rechunk' } | { kind: 'delete'; id: number }

export function IndexPanel() {
  const query = useIndexStatus()
  const actions = useIndexActions()
  const toast = useToast()
  const [question, setQuestion] = useState<Question | null>(null)
  if (query.isPending) return <Spinner label="Checking the index" />
  if (query.error)
    return <ErrorBanner message={errorMessage(query.error)} onRetry={() => void query.refetch()} />
  const status = query.data
  const working = status.state === 'REINDEXING'
  const reading =
    status.state === 'OK'
      ? Object.entries(status.documents_by_status)
          .filter(([name]) => !['READY', 'FAILED', 'DELETING'].includes(name))
          .reduce((sum, [, count]) => sum + count, 0)
      : 0
  const failed = !working && status.job?.status === 'FAILED'
  const notify = {
    onError: (error: unknown) => toast(errorMessage(error), 'error'),
  }
  const facts: [string, string][] = [
    ['Passages', status.chunks.toLocaleString()],
    ['Vectors', status.vectors.toLocaleString()],
    ['Vectors missing', status.missing_vectors.toLocaleString()],
    ['Vectors left over', status.orphan_vectors.toLocaleString()],
    ['Embedding model', status.embedding_model],
    ['Vector size', status.dimension?.toLocaleString() ?? 'unknown'],
    ['Last checked', formatDateTime(status.checked_at)],
  ]

  return (
    <section aria-labelledby="index-title" className="space-y-5">
      <div className="card space-y-4 p-4 sm:p-5">
        <div aria-live="polite">
          <h2 id="index-title" className="text-lg font-semibold">
            {reading ? 'Files are being read' : states[status.state].title}
          </h2>
          <p className="text-sm text-muted">
            {reading
              ? `${formatCount(reading, 'document')} cannot be searched until its turn is over.`
              : working && !status.consistent
                ? 'Search is incomplete until the rebuild is done.'
                : states[status.state].text}
          </p>
          {status.state === 'REINDEX_REQUIRED' &&
            status.configured_embedding_model !== status.embedding_model && (
              <p className="mt-1 text-sm">
                In use: {status.embedding_model}. In the settings:{' '}
                {status.configured_embedding_model}.
              </p>
            )}
          {status.repairs_waiting > 0 && (
            <p className="mt-1 text-sm">
              {formatCount(status.repairs_waiting, 'document')} waiting for repair.
            </p>
          )}
        </div>
        {working && status.job && (
          <progress
            aria-label="Rebuilding the index"
            value={status.job.progress}
            max={1}
            className="h-2 w-full accent-(--pine)"
          />
        )}
        {failed && (
          <ErrorBanner
            message={`The last rebuild failed because ${reasons[status.job?.error_code ?? ''] ?? 'of an unexpected error'}. ${status.consistent ? 'The previous index is still in use.' : 'Search is incomplete until a rebuild succeeds.'}`}
          />
        )}
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
          {facts.map(([label, value]) => (
            <div key={label} className="min-w-0">
              <dt className="text-sm text-muted">{label}</dt>
              <dd className="break-words font-medium">{value}</dd>
            </div>
          ))}
        </dl>
        <div className="flex flex-wrap gap-2">
          <Button
            busy={actions.reconcile.isPending}
            onClick={() =>
              actions.reconcile.mutate(undefined, {
                ...notify,
                onSuccess: ({ orphan_vectors: left, documents }) =>
                  toast(
                    left || documents
                      ? `Removed ${formatCount(left, 'vector')}, repairing ${formatCount(documents, 'document')}`
                      : 'Nothing to repair',
                  ),
              })
            }
          >
            Check and repair
          </Button>
          <Button disabled={working} onClick={() => setQuestion({ kind: 'embed' })}>
            Rebuild index
          </Button>
          <Button disabled={working} onClick={() => setQuestion({ kind: 'rechunk' })}>
            Read all files again
          </Button>
        </div>
      </div>

      {status.attention.length > 0 && (
        <div className="space-y-3">
          <h3 className="font-semibold">Documents that need attention</h3>
          <p className="text-sm text-muted">
            Titles are not shown, because administrators cannot read other people’s documents.
          </p>
          <ul className="card divide-y divide-line">
            {status.attention.map((document) => (
              <li key={document.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <div className="min-w-0 flex-1 basis-52 text-sm">
                  <p className="font-medium">
                    Document {document.id} · {document.file_type} · {document.owner}
                  </p>
                  <p className="text-muted">
                    {document.missing_vectors
                      ? `${formatCount(document.missing_vectors, 'vector')} missing`
                      : [document.status, document.error_code].filter(Boolean).join(' · ')}
                  </p>
                </div>
                {document.status === 'FAILED' && (
                  <Button
                    aria-label={`Process document ${document.id} again`}
                    onClick={() => actions.reingest.mutate(document.id, notify)}
                  >
                    Process again
                  </Button>
                )}
                {document.status !== 'DELETING' && (
                  <Button
                    aria-label={`Delete document ${document.id}`}
                    onClick={() => setQuestion({ kind: 'delete', id: document.id })}
                  >
                    Delete
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {question && (
        <ConfirmDialog
          question={question}
          onClose={() => setQuestion(null)}
          onConfirm={() => {
            if (question.kind === 'delete') actions.remove.mutate(question.id, notify)
            else actions.reindex.mutate(question.kind === 'rechunk', notify)
            setQuestion(null)
          }}
        />
      )}
    </section>
  )
}

function ConfirmDialog({
  question,
  onClose,
  onConfirm,
}: {
  question: Question
  onClose: () => void
  onConfirm: () => void
}) {
  const { title, text, action } = {
    embed: {
      title: 'Rebuild the index?',
      text: 'All passages are embedded again with the model from the settings. This can take a long time on a computer without a graphics card. Search keeps working.',
      action: 'Rebuild index',
    },
    rechunk: {
      title: 'Read all files again?',
      text: 'Every file is split into passages with the current settings. A document cannot be searched until its turn is over, and citations in earlier answers can no longer open the exact passage.',
      action: 'Read all files again',
    },
    delete: {
      title: question.kind === 'delete' ? `Delete document ${question.id}?` : '',
      text: 'The file, its passages and the quotes in earlier answers are removed for everyone. This cannot be undone.',
      action: 'Delete document',
    },
  }[question.kind]
  return (
    <Dialog title={title} onClose={onClose}>
      <p className="text-sm">{text}</p>
      <div className="mt-6 flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button variant={question.kind === 'delete' ? 'danger' : 'primary'} onClick={onConfirm}>
          {action}
        </Button>
      </div>
    </Dialog>
  )
}

import { ShieldAlert, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { useAuditCheck, useAuditLog } from '../../hooks/useAdmin'
import { formatCount, formatDateTime } from '../../lib/format'
import type { AuditEntry } from '../../types/admin'
import { Button, ErrorBanner, Spinner } from '../ui'

const actions: Record<string, string> = {
  LOGIN: 'Signed in',
  LOGIN_FAILED: 'Sign-in failed',
  LOGOUT: 'Signed out',
  ADMIN_CREATED: 'First administrator created',
  USER_CREATED: 'User added',
  USER_UPDATED: 'User changed',
  DOCUMENT_UPLOADED: 'Document uploaded',
  DOCUMENT_REPLACED: 'Document replaced',
  DOCUMENT_RENAMED: 'Document renamed',
  DOCUMENT_REINGESTED: 'Document processed again',
  DOCUMENT_SHARING_CHANGED: 'Sharing changed',
  DOCUMENT_DOWNLOADED: 'Original opened',
  DOCUMENT_DELETED: 'Document deleted',
  QUERY_ASKED: 'Question asked',
  SETTINGS_UPDATED: 'Settings changed',
  INDEX_RECONCILED: 'Index repaired',
  INDEX_REBUILD_STARTED: 'Index rebuild started',
  EVALUATION_STARTED: 'Evaluation started',
}

const describe = (value: unknown): string =>
  Array.isArray(value) ? value.join(', ') || 'none' : String(value)

function Detail({ entry }: { entry: AuditEntry }) {
  const about = entry.entity_id ? `${entry.entity_type.replace('_', ' ')} ${entry.entity_id}` : ''
  const detail = Object.entries(entry.detail ?? {}).map(
    ([key, value]) => `${key.replaceAll('_', ' ')}: ${describe(value)}`,
  )
  return <>{[about, ...detail].filter(Boolean).join(' · ')}</>
}

export function AuditPanel() {
  const [page, setPage] = useState(1)
  const [action, setAction] = useState('')
  const log = useAuditLog(page, action)
  const check = useAuditCheck()
  const pages = log.data ? Math.max(1, Math.ceil(log.data.total / log.data.page_size)) : 1
  return (
    <section aria-labelledby="audit-title" className="space-y-4">
      <div>
        <h2 id="audit-title" className="text-lg font-semibold">
          Audit log
        </h2>
        <p className="text-sm text-muted">
          Who did what and when. Questions, answers and document text are never recorded here.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="Action"
          value={action}
          onChange={(event) => {
            setAction(event.target.value)
            setPage(1)
          }}
          className="field min-h-10 w-auto"
        >
          <option value="">All actions</option>
          {Object.entries(actions).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
        <Button busy={check.isPending} onClick={() => check.mutate()}>
          Check for changes
        </Button>
        <p role="status" className="flex items-center gap-2 text-sm">
          {check.data &&
            (check.data.intact ? (
              <>
                <ShieldCheck aria-hidden className="size-4 text-pine" />
                {formatCount(check.data.entries, 'entry', 'entries')}, none changed and none missing
                in between
              </>
            ) : (
              <>
                <ShieldAlert aria-hidden className="size-4 text-danger" />
                The log was altered outside LocalMind
              </>
            ))}
        </p>
      </div>
      {(log.error ?? check.error) && (
        <ErrorBanner message={errorMessage(log.error ?? check.error)} />
      )}
      {log.isPending && <Spinner label="Loading the audit log" />}
      {log.data && (
        <>
          <ol className="card divide-y divide-line">
            {log.data.items.map((entry) => (
              <li
                key={entry.id}
                className="grid gap-x-4 px-4 py-2.5 text-sm sm:grid-cols-[11rem_9rem_1fr]"
              >
                <time dateTime={entry.occurred_at} className="text-muted">
                  {formatDateTime(entry.occurred_at)}
                </time>
                <span className="truncate">{entry.actor ?? 'System'}</span>
                <span className="min-w-0">
                  <span className="font-medium">{actions[entry.action] ?? entry.action}</span>{' '}
                  <span className="break-words text-muted">
                    <Detail entry={entry} />
                  </span>
                </span>
              </li>
            ))}
            {log.data.items.length === 0 && (
              <li className="px-4 py-8 text-center text-sm text-muted">No entries.</li>
            )}
          </ol>
          <div className="flex items-center justify-between text-sm">
            <Button disabled={page <= 1} onClick={() => setPage(page - 1)}>
              Newer
            </Button>
            <span className="text-muted">
              Page {page} of {pages}
            </span>
            <Button disabled={page >= pages} onClick={() => setPage(page + 1)}>
              Older
            </Button>
          </div>
        </>
      )}
    </section>
  )
}

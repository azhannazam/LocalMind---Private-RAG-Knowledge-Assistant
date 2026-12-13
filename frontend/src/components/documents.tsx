import { FileSpreadsheet, FileText, Globe, Lock, Users, type LucideIcon } from 'lucide-react'
import type { DocumentStatus, FileType, LibraryDocument, Visibility } from '../types'

const typeIcon: Partial<Record<FileType, LucideIcon>> = {
  XLSX: FileSpreadsheet,
  CSV: FileSpreadsheet,
}

export function TypeIcon({ type }: { type: FileType }) {
  const Icon = typeIcon[type] ?? FileText
  return (
    <span className="flex w-10 shrink-0 flex-col items-center text-muted">
      <Icon aria-hidden className="size-5" strokeWidth={1.6} />
      <span className="mt-0.5 text-[0.6875rem] font-semibold">{type}</span>
    </span>
  )
}

const visibilities: Record<Visibility, { label: string; icon: LucideIcon }> = {
  PRIVATE: { label: 'Private', icon: Lock },
  SHARED: { label: 'Shared', icon: Users },
  ALL: { label: 'Everyone', icon: Globe },
}

export function VisibilityBadge({ visibility }: { visibility: Visibility }) {
  const { label, icon: Icon } = visibilities[visibility]
  return (
    <span className="inline-flex items-center gap-1.5 text-sm text-muted">
      <Icon aria-hidden className="size-3.5" />
      {label}
    </span>
  )
}

const statusLabels: Record<DocumentStatus, string> = {
  UPLOADED: 'Uploaded',
  QUEUED: 'Waiting',
  PARSING: 'Reading',
  CHUNKING: 'Splitting',
  EMBEDDING: 'Indexing',
  READY: 'Ready',
  FAILED: 'Failed',
  DELETING: 'Deleting',
}

export function IngestionProgress({
  document,
}: {
  document: Pick<LibraryDocument, 'status' | 'progress' | 'title'>
}) {
  const { status, progress, title } = document
  const label = statusLabels[status]
  if (status === 'READY') return <span className="text-sm font-medium text-pine">{label}</span>
  if (status === 'FAILED') return <span className="text-sm font-semibold text-danger">{label}</span>
  const percent = Math.round(progress * 100)
  return (
    <span className="block w-28 text-sm">
      <span className="flex justify-between text-muted">
        {label}
        {status === 'EMBEDDING' && <span className="tabular-nums">{percent}%</span>}
      </span>
      <span
        role="progressbar"
        aria-label={`Processing ${title}`}
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
        className="mt-1 block h-1 overflow-hidden rounded-full bg-sunken"
      >
        <span
          className="block h-full bg-pine transition-[width]"
          style={{ width: `${Math.max(percent, 3)}%` }}
        />
      </span>
    </span>
  )
}

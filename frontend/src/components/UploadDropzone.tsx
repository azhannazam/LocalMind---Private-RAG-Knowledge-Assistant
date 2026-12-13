import { Upload } from 'lucide-react'
import { useId, useRef, useState } from 'react'
import { Link } from 'react-router'
import { errorMessage } from '../api/client'
import { useUpload } from '../hooks/useDocuments'
import { useHealth } from '../hooks/useHealth'
import { formatCount } from '../lib/format'
import type { RejectedUpload, Visibility } from '../types'
import { useToast } from './Toast'
import { Button, ErrorBanner } from './ui'

const ACCEPT = '.pdf,.docx,.xlsx,.txt,.md,.csv'

export function UploadDropzone() {
  const input = useRef<HTMLInputElement>(null)
  const selectId = useId()
  const [dragging, setDragging] = useState(false)
  const [visibility, setVisibility] = useState<Visibility>('PRIVATE')
  const [rejected, setRejected] = useState<RejectedUpload[]>([])
  const upload = useUpload()
  const toast = useToast()
  const maxMb = useHealth().data?.max_upload_mb
  const maxBytes = (maxMb ?? Infinity) * 1024 * 1024

  function send(list: FileList | null) {
    const chosen = Array.from(list ?? [])
    if (!chosen.length || upload.isPending) return
    const files = chosen.filter((file) => file.size <= maxBytes)
    const tooLarge = chosen
      .filter((file) => file.size > maxBytes)
      .map((file) => ({
        filename: file.name,
        code: 'FILE_TOO_LARGE',
        message: `The file is larger than ${maxMb} MB.`,
        document_id: null,
      }))
    setRejected(tooLarge)
    if (!files.length) return
    upload.mutate(
      { files, visibility },
      {
        onSuccess: (result) => {
          setRejected([...tooLarge, ...result.rejected])
          if (result.accepted.length)
            toast(`${formatCount(result.accepted.length, 'document')} uploaded`)
        },
      },
    )
  }

  return (
    <section aria-label="Upload documents" className="space-y-3">
      <div
        data-testid="dropzone"
        onDragOver={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault()
          setDragging(false)
          send(event.dataTransfer.files)
        }}
        className={`flex flex-col gap-4 rounded-xl border-2 border-dashed p-4 transition-colors sm:flex-row sm:items-center sm:p-5 ${dragging ? 'border-pine bg-pine-soft' : 'border-line bg-surface'}`}
      >
        <div className="min-w-0 flex-1">
          <p className="font-medium">
            <span className="hidden sm:inline">Drop files here, or choose them</span>
            <span className="sm:hidden">Add documents</span>
          </p>
          <p className="mt-0.5 text-sm text-muted">
            PDF, Word (.docx), Excel (.xlsx), text, Markdown or CSV
            {maxMb && `, up to ${maxMb} MB each`}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label htmlFor={selectId} className="sr-only">
            Who can see new uploads
          </label>
          <select
            id={selectId}
            value={visibility}
            onChange={(event) => setVisibility(event.target.value as Visibility)}
            className="field min-h-10 w-auto flex-1"
          >
            <option value="PRIVATE">Only me</option>
            <option value="ALL">Everyone</option>
          </select>
          <Button
            variant="primary"
            icon={Upload}
            busy={upload.isPending}
            onClick={() => input.current?.click()}
          >
            {upload.isPending ? 'Uploading' : 'Choose files'}
          </Button>
          <input
            ref={input}
            type="file"
            multiple
            accept={ACCEPT}
            aria-label="Files to upload"
            className="sr-only"
            tabIndex={-1}
            onChange={(event) => {
              send(event.target.files)
              event.target.value = ''
            }}
          />
        </div>
      </div>
      {upload.isError && <ErrorBanner message={errorMessage(upload.error)} />}
      {rejected.length > 0 && (
        <div role="alert" className="rounded-lg bg-danger-soft px-4 py-3 text-sm text-danger">
          <p className="font-semibold">{formatCount(rejected.length, 'file')} not uploaded</p>
          <ul className="mt-1 space-y-0.5">
            {rejected.map((file, index) => (
              <li key={index} className="break-words">
                {file.filename}: {file.message}{' '}
                {file.document_id && (
                  <Link to={`/documents/${file.document_id}`} className="font-semibold underline">
                    Open the existing document
                  </Link>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}

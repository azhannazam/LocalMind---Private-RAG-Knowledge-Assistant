import { ListFilter } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { useReadyDocuments } from '../../hooks/useConversations'
import { formatCount } from '../../lib/format'
import { Button, Dialog, ErrorBanner, Spinner } from '../ui'

/** Which documents a conversation searches: everything readable, or a chosen few (FR-QA-9). */
export function ScopePicker({
  selected,
  onChange,
  disabled,
}: {
  selected: { id: number; title: string }[] | null
  onChange: (documents: { id: number; title: string }[] | null) => void
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const label =
    selected === null
      ? 'All documents'
      : selected.length === 1
        ? selected[0]!.title
        : formatCount(selected.length, 'document')
  return (
    <>
      <button
        type="button"
        disabled={disabled}
        aria-label={`Searching in: ${label}`}
        onClick={() => setOpen(true)}
        className="inline-flex min-h-10 min-w-0 items-center gap-2 rounded-lg px-2 text-sm text-muted hover:bg-sunken hover:text-ink disabled:opacity-50"
      >
        <ListFilter aria-hidden className="size-4 shrink-0" />
        <span className="truncate">{label}</span>
      </button>
      {open && (
        <Picker
          initial={selected}
          onClose={() => setOpen(false)}
          onApply={(documents) => {
            onChange(documents)
            setOpen(false)
          }}
        />
      )}
    </>
  )
}

function Picker({
  initial,
  onClose,
  onApply,
}: {
  initial: { id: number; title: string }[] | null
  onClose: () => void
  onApply: (documents: { id: number; title: string }[] | null) => void
}) {
  const [limited, setLimited] = useState(initial !== null)
  const [chosen, setChosen] = useState(() => new Map((initial ?? []).map((d) => [d.id, d.title])))
  const [search, setSearch] = useState('')
  const { data, error, isPending, refetch } = useReadyDocuments(search)
  const toggle = (id: number, title: string) => {
    const next = new Map(chosen)
    if (!next.delete(id)) next.set(id, title)
    setChosen(next)
  }
  return (
    <Dialog title="Where should LocalMind search?" onClose={onClose}>
      <fieldset className="space-y-1">
        <legend className="sr-only">Documents to search</legend>
        {[
          { value: false, label: 'All documents I can read' },
          { value: true, label: 'Only selected documents' },
        ].map((option) => (
          <label key={option.label} className="flex min-h-10 items-center gap-3 text-sm">
            <input
              type="radio"
              name="scope"
              className="size-4 accent-pine"
              checked={limited === option.value}
              onChange={() => setLimited(option.value)}
            />
            {option.label}
          </label>
        ))}
      </fieldset>
      {limited && (
        <div className="mt-2 space-y-2">
          <input
            type="search"
            aria-label="Find a document"
            placeholder="Find a document"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            className="field"
          />
          <div className="h-60 overflow-y-auto rounded-lg border border-line">
            {isPending ? (
              <Spinner label="Loading documents" />
            ) : error ? (
              <ErrorBanner message={errorMessage(error)} onRetry={() => void refetch()} />
            ) : (
              <ul>
                {data.items.map(({ id, title }) => (
                  <li key={id}>
                    <label className="flex min-h-10 items-center gap-3 px-3 py-1.5 text-sm hover:bg-sunken">
                      <input
                        type="checkbox"
                        className="size-4 shrink-0 accent-pine"
                        checked={chosen.has(id)}
                        onChange={() => toggle(id, title)}
                      />
                      <span className="min-w-0 break-words">{title}</span>
                    </label>
                  </li>
                ))}
                {!data.items.length && (
                  <li className="p-4 text-center text-sm text-muted">No matching documents</li>
                )}
                {data.total > data.items.length && (
                  <li className="p-3 text-sm text-muted">
                    Showing {data.items.length} of {data.total}. Search to find the others.
                  </li>
                )}
              </ul>
            )}
          </div>
        </div>
      )}
      <div className="mt-5 flex items-center justify-end gap-2">
        {limited && (
          <span className="mr-auto text-sm text-muted" role="status">
            {chosen.size} selected
          </span>
        )}
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant="primary"
          disabled={limited && !chosen.size}
          onClick={() =>
            onApply(limited ? [...chosen].map(([id, title]) => ({ id, title })) : null)
          }
        >
          Apply
        </Button>
      </div>
    </Dialog>
  )
}

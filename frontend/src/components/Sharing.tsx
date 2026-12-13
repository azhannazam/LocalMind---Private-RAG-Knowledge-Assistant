import { Globe, Lock, Users, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from '../api/client'
import { useDirectory, useDocumentActions } from '../hooks/useDocuments'
import type { LibraryDocument, Visibility } from '../types'
import { useToast } from './Toast'
import { Button, Dialog, ErrorBanner, Spinner } from './ui'

const options: { value: Visibility; icon: LucideIcon; label: string; hint: string }[] = [
  { value: 'PRIVATE', icon: Lock, label: 'Only me', hint: 'Nobody else, not even administrators.' },
  {
    value: 'SHARED',
    icon: Users,
    label: 'Selected people',
    hint: 'You and the people you choose.',
  },
  { value: 'ALL', icon: Globe, label: 'Everyone', hint: 'Every account on this LocalMind.' },
]

/** Who can read a document. Shown to its owner only. */
export function SharingCard({ document }: { document: LibraryDocument }) {
  const [open, setOpen] = useState(false)
  const current = options.find((option) => option.value === document.visibility)!
  const people = document.shared_with ?? []
  const detail =
    document.visibility !== 'SHARED'
      ? current.hint
      : people.length
        ? people.map((person) => person.display_name).join(', ')
        : 'Nobody is selected, so only you can read it.'
  return (
    <section aria-labelledby="sharing-heading">
      <h2 id="sharing-heading" className="mb-2 font-semibold">
        Sharing
      </h2>
      <div className="card flex flex-wrap items-center gap-x-4 gap-y-3 px-4 py-3">
        <current.icon aria-hidden className="size-5 shrink-0 text-muted" />
        <div className="min-w-0 flex-1 basis-48 text-sm">
          <p className="font-medium">{current.label}</p>
          <p className="break-words text-muted">{detail}</p>
        </div>
        <Button onClick={() => setOpen(true)}>Change sharing</Button>
      </div>
      {open && <ShareDialog document={document} onClose={() => setOpen(false)} />}
    </section>
  )
}

const signature = ({ visibility, shared_with }: LibraryDocument) =>
  `${visibility}:${(shared_with ?? []).map((person) => person.id).join()}`

function ShareDialog({ document, onClose }: { document: LibraryDocument; onClose: () => void }) {
  const [visibility, setVisibility] = useState(document.visibility)
  const [chosen, setChosen] = useState(
    () => new Set((document.shared_with ?? []).map((person) => person.id)),
  )
  const [search, setSearch] = useState('')
  const directory = useDirectory()
  const { share } = useDocumentActions(document.id)
  const toast = useToast()

  // Another window may change the sharing meanwhile. Saving the old choice would undo that silently.
  const stored = signature(document)
  const [seen, setSeen] = useState(stored)
  const [changed, setChanged] = useState(false)
  if (stored !== seen && !share.isPending && !share.isSuccess) {
    setSeen(stored)
    setChanged(true)
    setVisibility(document.visibility)
    setChosen(new Set((document.shared_with ?? []).map((person) => person.id)))
  }

  const people = (directory.data ?? []).filter((person) => person.id !== document.owner.id)
  const wanted = search.trim().toLowerCase()
  const shown = people.filter((person) =>
    `${person.display_name} ${person.username}`.toLowerCase().includes(wanted),
  )
  // A deactivated account is not in the directory and cannot be granted access again.
  const selected = people.filter((person) => chosen.has(person.id)).map((person) => person.id)
  const inactive = (document.shared_with ?? []).filter(
    (person) => directory.data && !people.some((other) => other.id === person.id),
  )
  const toggle = (id: number) => {
    const next = new Set(chosen)
    if (!next.delete(id)) next.add(id)
    setChosen(next)
  }
  const incomplete = visibility === 'SHARED' && (!directory.data || !selected.length)

  return (
    <Dialog title="Who can read this document?" onClose={onClose}>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          if (incomplete) return
          share.mutate(
            { visibility, user_ids: visibility === 'SHARED' ? selected : [] },
            {
              onSuccess: () => {
                toast('Sharing changed')
                onClose()
              },
              // Perhaps someone was deactivated meanwhile.
              onError: () => void directory.refetch(),
            },
          )
        }}
      >
        {changed && (
          <p role="status" className="mb-3 rounded-lg bg-warn-soft px-4 py-3 text-sm text-warn">
            The sharing was changed in another window. This is the current state; make your choice
            again.
          </p>
        )}
        {share.isError && (
          <div className="mb-3">
            <ErrorBanner message={errorMessage(share.error)} />
          </div>
        )}
        <fieldset>
          <legend className="sr-only">Who can read this document?</legend>
          {options.map(({ value, icon: Icon, label, hint }) => (
            <label key={value} className="flex min-h-12 cursor-pointer items-center gap-3 py-1.5">
              <input
                type="radio"
                name="visibility"
                value={value}
                checked={visibility === value}
                onChange={() => setVisibility(value)}
                className="size-4 shrink-0 accent-pine"
              />
              <Icon aria-hidden className="size-4 shrink-0 text-muted" />
              <span className="text-sm">
                <span className="block font-medium">{label}</span>
                <span className="block text-muted">{hint}</span>
              </span>
            </label>
          ))}
        </fieldset>

        {visibility === 'SHARED' && (
          <div className="mt-2 space-y-2">
            {people.length > 6 && (
              <input
                type="search"
                aria-label="Find a person"
                placeholder="Find a person"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                onKeyDown={(event) => event.key === 'Enter' && event.preventDefault()}
                className="field"
              />
            )}
            <div className="max-h-[min(13rem,28dvh)] overflow-y-auto rounded-lg border border-line">
              {directory.isPending ? (
                <Spinner label="Loading people" />
              ) : directory.error ? (
                <ErrorBanner
                  message={errorMessage(directory.error)}
                  onRetry={() => void directory.refetch()}
                />
              ) : (
                <ul aria-label="People">
                  {shown.map((person) => (
                    <li key={person.id}>
                      <label className="flex min-h-11 cursor-pointer items-center gap-3 px-3 py-1.5 text-sm hover:bg-sunken">
                        <input
                          type="checkbox"
                          className="size-4 shrink-0 accent-pine"
                          checked={chosen.has(person.id)}
                          onChange={() => toggle(person.id)}
                        />
                        <span className="min-w-0 break-words">
                          {person.display_name}{' '}
                          <span className="text-muted">{person.username}</span>
                        </span>
                      </label>
                    </li>
                  ))}
                  {!shown.length && (
                    <li className="p-4 text-center text-sm text-muted">
                      {people.length
                        ? 'Nobody matches this search'
                        : 'There are no other accounts yet. An administrator can add them.'}
                    </li>
                  )}
                </ul>
              )}
            </div>
            {inactive.length > 0 && (
              <p className="text-sm text-muted">
                {inactive.map((person) => person.display_name).join(', ')}: account deactivated.
                Saving removes the access.
              </p>
            )}
          </div>
        )}

        <div className="sticky -bottom-6 -mx-6 -mb-6 mt-3 flex flex-wrap items-center justify-end gap-2 bg-surface px-6 pb-6 pt-3">
          {visibility === 'SHARED' && (
            <span role="status" className="mr-auto text-sm text-muted">
              {selected.length ? `${selected.length} selected` : 'Choose at least one person'}
            </span>
          )}
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" busy={share.isPending} disabled={incomplete}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

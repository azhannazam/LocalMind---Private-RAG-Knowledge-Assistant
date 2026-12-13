import { Pencil, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { NavLink, useMatch, useNavigate } from 'react-router'
import { errorMessage } from '../../api/client'
import { useConversationActions, useConversations } from '../../hooks/useConversations'
import type { Conversation } from '../../types/chat'
import { useToast } from '../Toast'
import { Button, Dialog, ErrorBanner, IconButton, TextField } from '../ui'

export function ConversationList({ onNavigate }: { onNavigate: () => void }) {
  const { data, error, refetch, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useConversations()
  const activeId = Number(useMatch('/chat/:id')?.params.id ?? 0)
  if (error) return <ErrorBanner message={errorMessage(error)} onRetry={() => void refetch()} />
  const items = data?.pages.flatMap((page) => page.items) ?? []
  return (
    <nav aria-label="Conversations" className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
      {data && !items.length && (
        <p className="px-3 py-2 text-sm text-muted">Your conversations appear here.</p>
      )}
      <ul className="space-y-0.5">
        {items.map((item) => (
          <li key={item.id}>
            <Item item={item} active={item.id === activeId} onNavigate={onNavigate} />
          </li>
        ))}
      </ul>
      {hasNextPage && (
        <Button
          variant="ghost"
          className="mt-1 w-full"
          busy={isFetchingNextPage}
          onClick={() => void fetchNextPage()}
        >
          Show older conversations
        </Button>
      )}
    </nav>
  )
}

function Item({
  item,
  active,
  onNavigate,
}: {
  item: Conversation
  active: boolean
  onNavigate: () => void
}) {
  const [dialog, setDialog] = useState<'rename' | 'delete' | null>(null)
  const { rename, remove } = useConversationActions(item.id)
  const navigate = useNavigate()
  const toast = useToast()
  const close = () => setDialog(null)
  return (
    <div
      className={`flex items-center rounded-lg ${active ? 'bg-pine-soft text-pine-strong' : 'hover:bg-sunken'}`}
    >
      <NavLink
        to={`/chat/${item.id}`}
        onClick={onNavigate}
        title={item.title}
        className="min-w-0 flex-1 truncate px-3 py-2.5 text-sm"
      >
        {item.title}
      </NavLink>
      {active && (
        <>
          <IconButton
            label="Rename conversation"
            icon={Pencil}
            className="size-9"
            onClick={() => setDialog('rename')}
          />
          <IconButton
            label="Delete conversation"
            icon={Trash2}
            className="size-9"
            onClick={() => setDialog('delete')}
          />
        </>
      )}
      {dialog === 'rename' && (
        <Dialog title="Rename conversation" onClose={close}>
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault()
              rename.mutate(String(new FormData(event.currentTarget).get('title')), {
                onSuccess: close,
              })
            }}
          >
            {rename.isError && <ErrorBanner message={errorMessage(rename.error)} />}
            <TextField
              label="Title"
              name="title"
              defaultValue={item.title}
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
        <Dialog title="Delete this conversation?" onClose={close}>
          <p className="text-sm">
            “{item.title}” and its answers are removed for good. Your documents stay.
          </p>
          {remove.isError && <ErrorBanner message={errorMessage(remove.error)} />}
          <div className="mt-5 flex justify-end gap-2">
            <Button onClick={close}>Cancel</Button>
            <Button
              variant="danger"
              busy={remove.isPending}
              onClick={() =>
                remove.mutate(undefined, {
                  onSuccess: () => {
                    toast('Conversation deleted')
                    void navigate('/chat', { replace: true })
                  },
                })
              }
            >
              Delete conversation
            </Button>
          </div>
        </Dialog>
      )}
    </div>
  )
}

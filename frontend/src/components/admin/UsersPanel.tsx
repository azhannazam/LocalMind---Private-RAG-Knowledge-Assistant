import { UserPlus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { errorMessage } from '../../api/client'
import { useUserActions, useUsers } from '../../hooks/useAdmin'
import { formatDateTime } from '../../lib/format'
import type { AdminUser } from '../../types/admin'
import { useToast } from '../Toast'
import { Button, Dialog, ErrorBanner, Spinner, TextField } from '../ui'

const PASSWORD_HINT = 'At least 10 characters. Tell it to the person yourself; it is not sent.'

export function UsersPanel({ ownId }: { ownId: number }) {
  const users = useUsers()
  const [editing, setEditing] = useState<AdminUser | 'new' | null>(null)
  if (users.isPending) return <Spinner label="Loading users" />
  if (users.error)
    return <ErrorBanner message={errorMessage(users.error)} onRetry={() => void users.refetch()} />
  return (
    <section aria-labelledby="users-title" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="users-title" className="text-lg font-semibold">
          Users
        </h2>
        <Button icon={UserPlus} onClick={() => setEditing('new')}>
          Add user
        </Button>
      </div>
      <ul className="card divide-y divide-line">
        {users.data.map((user) => (
          <li key={user.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
            <div className="min-w-0 flex-1 basis-52">
              <p className="truncate font-medium">
                {user.display_name}
                {user.id === ownId && <span className="font-normal text-muted"> (you)</span>}
              </p>
              <p className="truncate text-sm text-muted">
                {user.username} · {user.role === 'admin' ? 'Administrator' : 'Member'}
                {!user.is_active && ' · Deactivated'}
              </p>
            </div>
            <p className="text-sm text-muted">
              {user.last_login_at
                ? `Last sign-in ${formatDateTime(user.last_login_at)}`
                : 'Never signed in'}
            </p>
            <Button aria-label={`Edit ${user.display_name}`} onClick={() => setEditing(user)}>
              Edit
            </Button>
          </li>
        ))}
      </ul>
      {editing && (
        <UserDialog
          user={editing === 'new' ? null : editing}
          own={editing !== 'new' && editing.id === ownId}
          onClose={() => setEditing(null)}
        />
      )}
    </section>
  )
}

function UserDialog({
  user,
  own,
  onClose,
}: {
  user: AdminUser | null
  own: boolean
  onClose: () => void
}) {
  const { create, update } = useUserActions()
  const toast = useToast()
  const action = user ? update : create

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const text = (name: string) => String(data.get(name) ?? '')
    const role = text('role') as AdminUser['role']
    const done = (message: string) => ({
      onSuccess: () => {
        toast(message)
        onClose()
      },
    })
    if (!user) {
      const body = {
        username: text('username'),
        display_name: text('display_name'),
        password: text('password'),
        role,
      }
      create.mutate(body, done('User added'))
      return
    }
    const password = text('password')
    update.mutate(
      {
        id: user.id,
        display_name: text('display_name'),
        ...(password && { password }),
        // Nobody can lock themselves out by accident.
        ...(!own && { role, is_active: data.get('is_active') === 'on' }),
      },
      done('Changes saved'),
    )
  }

  return (
    <Dialog title={user ? `Edit ${user.display_name}` : 'Add user'} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        {!user && (
          <TextField
            label="Username"
            name="username"
            required
            minLength={3}
            maxLength={50}
            pattern="[A-Za-z0-9._\-]+"
            autoComplete="off"
            hint="Letters, digits, dots, dashes and underscores."
          />
        )}
        <TextField
          label="Name"
          name="display_name"
          required
          maxLength={100}
          defaultValue={user?.display_name}
          autoComplete="off"
        />
        <TextField
          label={user ? 'New password' : 'Password'}
          name="password"
          type="password"
          required={!user}
          minLength={10}
          maxLength={200}
          autoComplete="new-password"
          hint={user ? `Leave empty to keep the current one. ${PASSWORD_HINT}` : PASSWORD_HINT}
        />
        {!own && (
          <label className="block space-y-1.5 text-sm font-medium">
            <span>Role</span>
            <select name="role" defaultValue={user?.role ?? 'member'} className="field min-h-10">
              <option value="member">Member</option>
              <option value="admin">Administrator</option>
            </select>
            <span className="block font-normal text-muted">
              Administrators manage users and settings. They cannot read private documents.
            </span>
          </label>
        )}
        {user && !own && (
          <label className="flex min-h-10 items-center gap-3 text-sm font-medium">
            <input
              type="checkbox"
              name="is_active"
              defaultChecked={user.is_active}
              className="size-4 accent-(--pine)"
            />
            Can sign in
          </label>
        )}
        {action.error && <ErrorBanner message={errorMessage(action.error)} />}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" busy={action.isPending}>
            {user ? 'Save' : 'Add user'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

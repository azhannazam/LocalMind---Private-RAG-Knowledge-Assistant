import { FileText, FlaskConical, LogOut, Menu, Settings2, SquarePen, X } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, NavLink, useLocation } from 'react-router'
import { useIndexStatus } from '../hooks/useAdmin'
import { useCurrentUser, useSignOut } from '../hooks/useAuth'
import { problem, useHealth } from '../hooks/useHealth'
import type { User } from '../types'
import { ConversationList } from './chat/ConversationList'
import { Logo } from './Logo'
import { IconButton } from './ui'

const links = [{ to: '/documents', label: 'Documents', icon: FileText }]
const adminLinks = [
  ...links,
  { to: '/evaluation', label: 'Evaluation', icon: FlaskConical },
  { to: '/admin', label: 'Admin', icon: Settings2 },
]

export function AppShell({ user, children }: { user: User; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const { pathname } = useLocation()
  const signOut = useSignOut()

  const opener = useRef<HTMLButtonElement>(null)
  const closer = useRef<HTMLButtonElement>(null)

  useEffect(() => setOpen(false), [pathname])
  useEffect(() => {
    if (!open) return
    const menuButton = opener.current
    closer.current?.focus()
    // Escape in a dialog opened from the menu closes only the dialog.
    const onKey = (event: KeyboardEvent) =>
      event.key === 'Escape' && !document.querySelector('dialog[open]') && setOpen(false)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      menuButton?.focus()
    }
  }, [open])

  return (
    <div className="flex h-dvh flex-col lg:flex-row">
      <a
        href="#main"
        className="sr-only z-50 rounded bg-pine px-3 py-2 text-on-pine focus:not-sr-only focus:absolute focus:left-2 focus:top-2"
      >
        Skip to content
      </a>
      <header
        inert={open}
        className="flex items-center gap-1 border-b border-line bg-surface px-2 py-1.5 lg:hidden"
      >
        <IconButton ref={opener} label="Open menu" icon={Menu} onClick={() => setOpen(true)} />
        <Logo />
        <Link
          to="/chat"
          aria-label="New chat"
          className="ml-auto grid size-10 place-items-center rounded-lg text-muted hover:bg-sunken"
        >
          <SquarePen aria-hidden className="size-4.5" />
        </Link>
      </header>

      {open && (
        <button
          type="button"
          aria-label="Close menu"
          onClick={() => setOpen(false)}
          className="fixed inset-0 z-30 bg-black/45 lg:hidden"
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-72 flex-col border-r border-line bg-surface transition-[transform,visibility] lg:visible lg:static lg:translate-x-0 ${open ? 'visible translate-x-0' : 'invisible -translate-x-full'}`}
      >
        <div className="flex items-center justify-between px-4 py-3">
          <Logo />
          <IconButton
            ref={closer}
            label="Close menu"
            icon={X}
            className="lg:hidden"
            onClick={() => setOpen(false)}
          />
        </div>
        <div className="px-2 pb-2">
          <Link
            to="/chat"
            onClick={() => setOpen(false)}
            className="flex min-h-10 items-center gap-3 rounded-lg border border-line px-3 text-sm font-medium hover:bg-sunken"
          >
            <SquarePen aria-hidden className="size-4" />
            New chat
          </Link>
        </div>
        <ConversationList onNavigate={() => setOpen(false)} />
        <nav aria-label="Main" className=" space-y-0.5 border-t border-line p-2">
          {(user.role === 'admin' ? adminLinks : links).map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              onClick={() => setOpen(false)}
              className={({ isActive }) =>
                `flex min-h-10 items-center gap-3 rounded-lg px-3 text-sm font-medium ${isActive ? 'bg-pine-soft text-pine-strong' : 'hover:bg-sunken'}`
              }
            >
              <Icon aria-hidden className="size-4" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="flex items-center justify-between border-t border-line px-4 py-2">
          <div className="min-w-0 text-sm">
            <p className="truncate font-medium">{user.display_name}</p>
            <p className="text-muted">{user.role === 'admin' ? 'Administrator' : 'Member'}</p>
          </div>
          <IconButton label="Sign out" icon={LogOut} onClick={() => signOut.mutate()} />
        </div>
      </aside>
      <main
        id="main"
        inert={open}
        tabIndex={-1}
        className="relative min-h-0 flex-1 overflow-y-auto outline-none"
      >
        <ModelNotice />
        {user.role === 'admin' && <IndexNotice />}
        {children}
      </main>
    </div>
  )
}

/** Without the server nothing works; without the models only reading is possible (TSD NFR-8). */
function ModelNotice() {
  const found = problem(useHealth().data)
  const disconnected = useCurrentUser().isError
  return (
    <div role="status">
      {disconnected && (
        <p className="bg-warn-soft px-4 py-2.5 text-center text-sm text-warn">
          LocalMind is not responding. This page stays open and reconnects by itself.
        </p>
      )}
      {found && !disconnected && (
        <p className="bg-warn-soft px-4 py-2.5 text-center text-sm text-warn">
          {found === 'ollama' ? (
            <>
              The local AI is not running, so questions cannot be answered right now. Start Ollama
              on the computer that runs LocalMind. Documents and earlier answers stay available.
            </>
          ) : (
            <>
              The model {found.name} is not installed. Run{' '}
              <code className="font-semibold">{found.hint}</code> on the computer that runs
              LocalMind.
            </>
          )}
        </p>
      )}
    </div>
  )
}

/** Search may be paused or use an old model until an administrator acts (TSD 11.1, E9). */
function IndexNotice() {
  const { data } = useIndexStatus()
  const { pathname } = useLocation()
  if (data?.state !== 'REINDEX_REQUIRED' || pathname === '/admin/index') return null
  return (
    <p className="bg-warn-soft px-4 py-2.5 text-center text-sm text-warn">
      The search index does not fit the embedding model.{' '}
      <Link to="/admin/index" className="font-semibold underline">
        Rebuild the index
      </Link>
    </p>
  )
}

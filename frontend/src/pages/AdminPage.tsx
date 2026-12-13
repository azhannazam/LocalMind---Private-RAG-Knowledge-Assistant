import { Navigate, NavLink, useParams } from 'react-router'
import { AuditPanel } from '../components/admin/AuditPanel'
import { IndexPanel } from '../components/admin/IndexPanel'
import { SettingsPanel } from '../components/admin/SettingsPanel'
import { UsersPanel } from '../components/admin/UsersPanel'

const sections = [
  ['users', 'Users'],
  ['settings', 'Settings'],
  ['index', 'Index'],
  ['audit', 'Audit log'],
] as const

export function AdminPage({ ownId }: { ownId: number }) {
  const { section = 'users' } = useParams()
  if (!sections.some(([path]) => path === section)) return <Navigate to="/admin/users" replace />
  return (
    <div className="mx-auto w-full max-w-5xl space-y-5 px-4 py-6 sm:px-6">
      <h1 className="text-2xl font-semibold tracking-tight">Admin</h1>
      <nav
        aria-label="Admin"
        className="flex gap-1 overflow-x-auto shadow-[inset_0_-1px_0_var(--line)]"
      >
        {sections.map(([path, label]) => (
          <NavLink
            key={path}
            to={`/admin/${path}`}
            aria-current={section === path ? 'page' : undefined}
            className={`shrink-0 border-b-2 px-3 py-2.5 text-sm font-medium ${section === path ? 'border-pine text-pine-strong' : 'border-transparent text-muted hover:text-ink'}`}
          >
            {label}
          </NavLink>
        ))}
      </nav>
      {section === 'users' && <UsersPanel ownId={ownId} />}
      {section === 'settings' && <SettingsPanel />}
      {section === 'index' && <IndexPanel />}
      {section === 'audit' && <AuditPanel />}
    </div>
  )
}

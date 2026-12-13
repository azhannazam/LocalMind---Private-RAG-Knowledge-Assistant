import { Navigate, Route, Routes, useLocation } from 'react-router'
import { ApiError, errorMessage } from './api/client'
import { AppShell } from './components/AppShell'
import { ErrorBanner, Spinner } from './components/ui'
import { useCurrentUser, useSetupStatus } from './hooks/useAuth'
import { LoginPage, SetupPage } from './pages/AuthPages'
import { ChatStreamProvider } from './hooks/useChatStream'
import { useDocumentEvents } from './hooks/useDocumentEvents'
import { AdminPage } from './pages/AdminPage'
import { ChatPage } from './pages/ChatPage'
import { DocumentDetailPage } from './pages/DocumentDetailPage'
import { DocumentsPage } from './pages/DocumentsPage'
import { EvaluationPage } from './pages/EvaluationPage'
import { EvaluationRunPage } from './pages/EvaluationRunPage'
import type { User } from './types'

const HOME = '/chat'

export function App() {
  const me = useCurrentUser()
  const signedOut = me.error instanceof ApiError && me.error.status === 401
  const setup = useSetupStatus(signedOut)
  const { pathname } = useLocation()

  if (me.isPending || (signedOut && setup.isPending)) return <Spinner label="Opening LocalMind" />
  // Once signed in, a restart of the server must not throw away the open page and what was typed.
  const failure = signedOut ? setup.error : me.data ? null : me.error
  if (failure)
    return (
      <div className="mx-auto max-w-md p-6">
        <ErrorBanner
          message={errorMessage(failure)}
          onRetry={() => void (signedOut ? setup : me).refetch()}
        />
      </div>
    )

  if (signedOut) {
    const target = setup.data?.setup_required ? '/setup' : '/login'
    if (pathname !== target) return <Navigate to={target} replace />
    return target === '/setup' ? <SetupPage /> : <LoginPage />
  }
  return <SignedInApp user={me.data!} />
}

function SignedInApp({ user }: { user: User }) {
  useDocumentEvents()
  return (
    <ChatStreamProvider>
      <AppShell user={user}>
        <Routes>
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/chat/:conversationId" element={<ChatPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/documents/:id" element={<DocumentDetailPage />} />
          {user.role === 'admin' && (
            <>
              <Route path="/evaluation" element={<EvaluationPage />} />
              <Route path="/evaluation/:id" element={<EvaluationRunPage />} />
              <Route path="/admin" element={<AdminPage ownId={user.id} />} />
              <Route path="/admin/:section" element={<AdminPage ownId={user.id} />} />
            </>
          )}
          <Route path="*" element={<Navigate to={HOME} replace />} />
        </Routes>
      </AppShell>
    </ChatStreamProvider>
  )
}

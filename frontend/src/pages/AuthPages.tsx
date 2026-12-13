import { useState, type FormEvent, type ReactNode } from 'react'
import { errorMessage } from '../api/client'
import { Logo } from '../components/Logo'
import { Button, ErrorBanner, TextField } from '../components/ui'
import { useSignIn } from '../hooks/useAuth'
import { sessionEnded } from '../lib/queryClient'

function AuthLayout({
  title,
  intro,
  children,
}: {
  title: string
  intro: string
  children: ReactNode
}) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-sm flex-col justify-center px-5 py-10">
      <Logo className="mb-8 text-2xl" />
      <h1 className="text-xl font-semibold">{title}</h1>
      <p className="mb-6 mt-1 text-sm text-muted">{intro}</p>
      {children}
    </main>
  )
}

function fields(event: FormEvent<HTMLFormElement>): Record<string, string> {
  event.preventDefault()
  return Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>
}

export function LoginPage() {
  const signIn = useSignIn('/auth/login')
  return (
    <AuthLayout title="Sign in" intro="Your documents and questions stay on this computer.">
      <form className="space-y-4" onSubmit={(event) => signIn.mutate(fields(event))}>
        {signIn.isError ? (
          <ErrorBanner message={errorMessage(signIn.error)} />
        ) : (
          sessionEnded() && (
            <p role="status" className="rounded-lg bg-warn-soft px-4 py-3 text-sm text-warn">
              Your session ended. Sign in to continue. An upload that was running has to be
              repeated.
            </p>
          )
        )}
        <TextField
          label="Username"
          name="username"
          autoComplete="username"
          autoCapitalize="none"
          required
        />
        <TextField
          label="Password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
        />
        <Button type="submit" variant="primary" busy={signIn.isPending} className="w-full">
          Sign in
        </Button>
      </form>
    </AuthLayout>
  )
}

export function SetupPage() {
  const setup = useSignIn('/setup/admin')
  const [mismatch, setMismatch] = useState(false)
  return (
    <AuthLayout
      title="Create the administrator"
      intro="This account manages users and settings. It cannot read other people's private documents."
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          const { confirm, ...body } = fields(event)
          setMismatch(confirm !== body.password)
          if (confirm === body.password) setup.mutate(body)
        }}
      >
        {mismatch && <ErrorBanner message="The two passwords do not match." />}
        {setup.isError && <ErrorBanner message={errorMessage(setup.error)} />}
        <TextField
          label="Your name"
          name="display_name"
          autoComplete="name"
          maxLength={100}
          required
        />
        <TextField
          label="Username"
          name="username"
          autoComplete="username"
          autoCapitalize="none"
          pattern="[A-Za-z0-9._\-]{3,50}"
          title="3 to 50 letters, digits, dots, dashes or underscores"
          required
        />
        <TextField
          label="Password"
          name="password"
          type="password"
          autoComplete="new-password"
          minLength={10}
          hint="At least 10 characters."
          required
        />
        <TextField
          label="Repeat password"
          name="confirm"
          type="password"
          autoComplete="new-password"
          required
        />
        <Button type="submit" variant="primary" busy={setup.isPending} className="w-full">
          Create account
        </Button>
      </form>
    </AuthLayout>
  )
}

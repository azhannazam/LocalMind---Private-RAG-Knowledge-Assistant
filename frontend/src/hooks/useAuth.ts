import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../api/client'
import { clearSessionEnded } from '../lib/queryClient'
import type { User } from '../types'

export function useCurrentUser() {
  return useQuery({
    queryKey: ['me'],
    staleTime: 60_000,
    retry: (count, error) => !(error instanceof ApiError && error.status === 401) && count < 2,
    queryFn: ({ signal }) => api<User>('/auth/me', { signal }),
    // While the server does not answer, keep asking, so the page comes back by itself.
    refetchInterval: ({ state: { error } }) =>
      error && !(error instanceof ApiError && error.status === 401) ? 5_000 : false,
  })
}

export function useSetupStatus(enabled: boolean) {
  return useQuery({
    queryKey: ['setup'],
    enabled,
    queryFn: ({ signal }) => api<{ setup_required: boolean }>('/setup/status', { signal }),
  })
}

export function useSignIn(path: '/auth/login' | '/setup/admin') {
  const client = useQueryClient()
  return useMutation({
    meta: { signIn: true },
    mutationFn: (body: Record<string, string>) => api<User>(path, { method: 'POST', body }),
    onError: (error) => {
      // Someone else completed the setup: move on to the login page.
      if (path === '/setup/admin' && error instanceof ApiError && error.status === 403)
        void client.invalidateQueries({ queryKey: ['setup'] })
    },
    onSuccess: (user) => {
      clearSessionEnded()
      // Nothing cached for a previous account may survive into this one.
      client.removeQueries({ predicate: (query) => query.queryKey[0] !== 'me' })
      client.setQueryData(['me'], user)
    },
  })
}

export function useSignOut() {
  return useMutation({
    mutationFn: () => api('/auth/logout', { method: 'POST' }),
    onSettled: () => window.location.assign('/login'),
  })
}

import { MutationCache, QueryCache, QueryClient } from '@tanstack/react-query'
import { ApiError } from '../api/client'

const EXPIRED = 'lm-session-ended'

export function sessionEnded(): boolean {
  return sessionStorage.getItem(EXPIRED) !== null
}

export function clearSessionEnded() {
  sessionStorage.removeItem(EXPIRED)
}

/** A 401 outside the session check and the sign-in forms means the session ended: check it again. */
export function createQueryClient(retries = 2): QueryClient {
  const onUnauthorised = (error: unknown) => {
    if (!(error instanceof ApiError && error.status === 401)) return
    sessionStorage.setItem(EXPIRED, '1')
    void client.resetQueries({ queryKey: ['me'] })
  }
  const client: QueryClient = new QueryClient({
    queryCache: new QueryCache({
      onError: (error, query) => query.queryKey[0] !== 'me' && onUnauthorised(error),
    }),
    mutationCache: new MutationCache({
      onError: (error, _variables, _result, mutation) =>
        mutation.options.meta?.signIn !== true && onUnauthorised(error),
    }),
    defaultOptions: {
      queries: {
        staleTime: 5_000,
        retry: (count, error) =>
          !(error instanceof ApiError && error.status > 0 && error.status < 500) && count < retries,
      },
    },
  })
  return client
}

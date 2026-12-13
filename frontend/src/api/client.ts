/** Thin fetch wrapper: same-origin cookies, CSRF header and typed errors. */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: unknown[] = [],
  ) {
    super(message)
  }
}

/** "The request is not valid." helps nobody: name the fields the server complained about. */
function withFields(error: { message: string; details?: unknown[] }): string {
  const fields = (error.details ?? [])
    .filter(
      (d): d is { field: string; message: string } => typeof d === 'object' && !!d && 'field' in d,
    )
    .map((d) => `${(d.field.split('.').pop() ?? '').replaceAll('_', ' ')}: ${d.message}`)
  return [error.message, ...fields].join(' ')
}

export async function toApiError(response: Response): Promise<ApiError> {
  try {
    const { error } = await response.json()
    return new ApiError(response.status, error.code, withFields(error), error.details)
  } catch {
    return new ApiError(
      response.status,
      'UNAVAILABLE',
      'The LocalMind server is not responding. Check that it is running on the laptop.',
    )
  }
}

export async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  headers.set('X-Requested-With', 'localmind')
  if (typeof init.body === 'string') headers.set('Content-Type', 'application/json')
  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, { ...init, headers, credentials: 'same-origin' })
  } catch (cause) {
    if (init.signal?.aborted) throw cause
    throw new ApiError(0, 'NETWORK', 'Cannot reach LocalMind. Check the connection and try again.')
  }
  if (!response.ok) throw await toApiError(response)
  return response
}

export async function api<T>(
  path: string,
  { method = 'GET', body, signal }: { method?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  const response = await request(path, {
    method,
    signal,
    body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
  })
  return response.status === 204 ? (undefined as T) : response.json()
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong.'
}

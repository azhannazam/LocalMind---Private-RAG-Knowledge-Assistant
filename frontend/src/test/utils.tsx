import { QueryClientProvider } from '@tanstack/react-query'
import { act, render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'
import { ToastProvider } from '../components/Toast'
import { createQueryClient } from '../lib/queryClient'
import type { LibraryDocument } from '../types'

export function renderApp(ui: ReactNode, route = '/') {
  const client = createQueryClient(0)
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        <ToastProvider>{ui}</ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { ...view, client }
}

type Reply = { status?: number; body?: unknown }
type Handler = (init: RequestInit, url: string) => Reply | Promise<Reply>

export const healthy = {
  ollama: 'ok',
  llm_model: { name: 'qwen2.5:7b', present: true },
  embedding_model: { name: 'nomic-embed-text', present: true },
  max_upload_mb: 50,
}

const defaults: Record<string, Handler> = {
  'GET /health': () => ({ body: healthy }),
  'GET /conversations': () => ({ body: { items: [], total: 0, page: 1, page_size: 30 } }),
}

/** Routes `METHOD /path` (query string ignored) to handlers; anything else is a 404. */
export function mockApi(routes: Record<string, Handler>) {
  const mock = vi.fn(async (input: string, init: RequestInit = {}) => {
    const path = input.replace('/api/v1', '').split('?')[0]
    const handler = { ...defaults, ...routes }[`${init.method ?? 'GET'} ${path}`]
    const { status = 200, body } = (await handler?.(init, input)) ?? {
      status: 404,
      body: { error: { code: 'NOT_FOUND', message: 'Not found.', details: [] } },
    }
    return new Response(status === 204 ? null : JSON.stringify(body), { status })
  })
  vi.stubGlobal('fetch', mock)
  return mock
}

export function makeDocument(overrides: Partial<LibraryDocument> = {}): LibraryDocument {
  return {
    id: 1,
    title: 'Finance Policy',
    original_filename: 'finance.pdf',
    file_type: 'PDF',
    file_size_bytes: 2048,
    visibility: 'PRIVATE',
    status: 'READY',
    progress: 1,
    page_count: 104,
    sheet_count: null,
    chunk_count: 187,
    token_count: 70000,
    used_ocr: false,
    embedding_model: 'nomic-embed-text',
    chunking_version: 'v1',
    error_code: null,
    error_message: null,
    timings: null,
    created_at: '2026-04-01T08:00:00.000Z',
    updated_at: '2026-04-01T08:00:00.000Z',
    ready_at: '2026-04-01T08:03:00.000Z',
    owner: { id: 1, display_name: 'Alice' },
    is_owner: true,
    shared_with: [],
    ...overrides,
  }
}

/** Stands in for the browser's EventSource, which jsdom does not have. */
export class FakeEventSource extends EventTarget {
  static last: FakeEventSource
  static readonly CLOSED = 2
  readyState = 1
  closed = false
  constructor(readonly url: string) {
    super()
    FakeEventSource.last = this
  }
  close() {
    this.closed = true
  }
  send(type: string, data: unknown) {
    act(() => void this.dispatchEvent(new MessageEvent(type, { data: JSON.stringify(data) })))
  }
}

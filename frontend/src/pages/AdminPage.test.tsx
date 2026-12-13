import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { App } from '../App'
import { FakeEventSource, mockApi, renderApp } from '../test/utils'
import type { IndexStatus } from '../types/admin'

const admin = { id: 1, username: 'alice', display_name: 'Alice', role: 'admin' }
const people = [
  { ...admin, is_active: true, created_at: '2026-04-01T08:00:00.000Z', last_login_at: null },
  {
    id: 2,
    username: 'bob',
    display_name: 'Bob',
    role: 'member',
    is_active: true,
    created_at: '2026-04-01T08:00:00.000Z',
    last_login_at: '2026-04-02T08:00:00.000Z',
  },
]
const index: IndexStatus = {
  state: 'OK',
  embedding_model: 'nomic-embed-text',
  configured_embedding_model: 'nomic-embed-text',
  dimension: 768,
  chunking_version: 'v1',
  chunks: 187,
  vectors: 187,
  orphan_vectors: 0,
  missing_vectors: 0,
  consistent: true,
  checked_at: '2026-04-02T08:00:00.000Z',
  repairs_waiting: 0,
  last_repair: null,
  job: null,
  documents_by_status: { READY: 3 },
  attention: [],
}
const settings = {
  llm_model: 'qwen2.5:7b',
  embedding_model: 'nomic-embed-text',
  answer_prompt: 'answer_v5',
  context_top_k: 6,
  min_vector_similarity: 0.58,
  rerank_enabled: false,
}
const base = {
  'GET /auth/me': () => ({ body: admin }),
  'GET /admin/index/status': () => ({ body: index }),
}
const bodyOf = (mock: ReturnType<typeof mockApi>, method: string) =>
  JSON.parse(String(mock.mock.calls.findLast(([, init]) => init?.method === method)![1]!.body))

beforeEach(() => vi.stubGlobal('EventSource', FakeEventSource))

it('hides administration from members', async () => {
  mockApi({ 'GET /auth/me': () => ({ body: { ...admin, role: 'member' } }) })
  renderApp(<App />, '/admin/users')
  expect(await screen.findByRole('link', { name: 'Documents' })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Admin' })).not.toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'Users' })).not.toBeInTheDocument()
})

it('changes a user and keeps the password unless a new one is typed', async () => {
  const mock = mockApi({
    ...base,
    'GET /users': () => ({ body: people }),
    'PATCH /users/2': () => ({ body: people[1] }),
  })
  renderApp(<App />, '/admin')
  await userEvent.click(await screen.findByRole('button', { name: 'Edit Bob' }))
  await userEvent.click(screen.getByRole('checkbox', { name: 'Can sign in' }))
  await userEvent.click(screen.getByRole('button', { name: 'Save' }))
  expect(await screen.findByText('Changes saved')).toBeInTheDocument()
  expect(bodyOf(mock, 'PATCH')).toEqual({ display_name: 'Bob', role: 'member', is_active: false })
})

it('does not let administrators lock themselves out', async () => {
  mockApi({ ...base, 'GET /users': () => ({ body: people }) })
  renderApp(<App />, '/admin')
  await userEvent.click(await screen.findByRole('button', { name: 'Edit Alice' }))
  expect(screen.queryByRole('checkbox', { name: 'Can sign in' })).not.toBeInTheDocument()
  expect(screen.queryByLabelText(/Role/)).not.toBeInTheDocument()
})

it('sends only changed settings, with their type', async () => {
  const reply = { settings, defaults: settings, installed_models: ['qwen2.5:7b'] }
  const mock = mockApi({
    ...base,
    'GET /settings': () => ({ body: reply }),
    'PUT /settings': (init) => ({
      body: { ...reply, settings: { ...settings, ...JSON.parse(String(init.body)) } },
    }),
  })
  renderApp(<App />, '/admin/settings')
  const save = await screen.findByRole('button', { name: 'Save settings' })
  expect(save).toBeDisabled()
  expect(screen.getByText(/Not installed/)).toBeInTheDocument() // the embedding model is missing
  const passages = screen.getByLabelText('Passages per answer')
  await userEvent.clear(passages)
  expect(save).toBeDisabled()
  await userEvent.type(passages, '4')
  await userEvent.click(screen.getByRole('checkbox', { name: 'Re-rank candidates' }))
  expect(screen.getByText('2 unsaved changes')).toBeInTheDocument()
  await userEvent.click(save)
  expect(await screen.findByText('Settings saved')).toBeInTheDocument()
  expect(bodyOf(mock, 'PUT')).toEqual({ context_top_k: 4, rerank_enabled: true })
  expect(screen.getByText('No unsaved changes')).toBeInTheDocument()
  expect(screen.getByText(/Default: 6/)).toBeInTheDocument()
})

it('points administrators to a rebuild and asks before it starts one', async () => {
  const stale = { ...index, state: 'REINDEX_REQUIRED', configured_embedding_model: 'other' }
  const mock = mockApi({
    ...base,
    'GET /admin/index/status': () => ({ body: stale }),
    'GET /documents': () => ({ body: { items: [], total: 0, page: 1, page_size: 25 } }),
    'POST /admin/index/reindex': () => ({ status: 202, body: stale }),
  })
  renderApp(<App />, '/documents')
  await userEvent.click(await screen.findByRole('link', { name: 'Rebuild the index' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Rebuild index' }))
  expect(mock.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
  const dialog = screen.getByRole('dialog', { name: 'Rebuild the index?' })
  await userEvent.click(within(dialog).getByRole('button', { name: 'Rebuild index' }))
  await waitFor(() => expect(bodyOf(mock, 'POST')).toEqual({ rechunk: false }))
})

it('lists documents in trouble by number, never by title', async () => {
  const broken = {
    id: 7,
    owner: 'Bob',
    file_type: 'PDF',
    status: 'FAILED',
    error_code: 'CORRUPT_FILE',
    missing_vectors: 0,
  }
  const mock = mockApi({
    ...base,
    'GET /admin/index/status': () => ({ body: { ...index, attention: [broken] } }),
    'DELETE /documents/7': () => ({ status: 204 }),
  })
  renderApp(<App />, '/admin/index')
  expect(await screen.findByText('Document 7 · PDF · Bob')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Delete document 7' }))
  const dialog = screen.getByRole('dialog', { name: 'Delete document 7?' })
  await userEvent.click(within(dialog).getByRole('button', { name: 'Delete document' }))
  await waitFor(() =>
    expect(mock.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(true),
  )
})

it('shows the audit log in words and reports a broken chain', async () => {
  const entry = {
    id: 9,
    occurred_at: '2026-04-02T08:00:00.000Z',
    actor: 'Bob',
    action: 'DOCUMENT_SHARING_CHANGED',
    entity_type: 'document',
    entity_id: 3,
    detail: { from: 'PRIVATE', to: 'SHARED', user_ids: [1, 4] },
  }
  mockApi({
    ...base,
    'GET /audit': () => ({ body: { items: [entry], total: 1, page: 1, page_size: 25 } }),
    'GET /audit/check': () => ({ body: { entries: 1, intact: false } }),
  })
  renderApp(<App />, '/admin/audit')
  const row = (await screen.findByText(/document 3/)).closest('li')!
  expect(row).toHaveTextContent(
    'Sharing changed document 3 · from: PRIVATE · to: SHARED · user ids: 1, 4',
  )
  await userEvent.click(screen.getByRole('button', { name: 'Check for changes' }))
  expect(await screen.findByText('The log was altered outside LocalMind')).toBeInTheDocument()
})

import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { App } from '../App'
import { FakeEventSource, makeDocument, mockApi, renderApp } from '../test/utils'

const user = { id: 1, username: 'alice', display_name: 'Alice', role: 'user' }
const chunk = (id: number) => ({
  id,
  document_id: 1,
  chunk_index: id,
  content_type: 'TEXT',
  text: `Passage number ${id}`,
  token_count: 12,
  location_label: `p. ${id}`,
})
const chunks = (page: number) => ({
  body: { items: [chunk(page)], total: 2, page, page_size: 1 },
})
const pageOf = (url: string) => Number(new URL(url, 'http://x').searchParams.get('page') ?? 1)

afterEach(() => vi.unstubAllGlobals())

it('shows details and pages through the passages', async () => {
  mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents/1': () => ({ body: makeDocument() }),
    'GET /documents/1/chunks': (_, url) => chunks(pageOf(url)),
  })
  renderApp(<App />, '/documents/1')
  expect(await screen.findByRole('heading', { name: 'Finance Policy' })).toBeInTheDocument()
  expect(await screen.findByText('Passage number 1')).toBeInTheDocument()
  expect(screen.getByText('p. 1')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Next' }))
  expect(await screen.findByText('Passage number 2')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
})

it('offers no owner actions to a reader', async () => {
  mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents/1': () => ({
      body: makeDocument({ is_owner: false, owner: { id: 2, display_name: 'Bob' } }),
    }),
    'GET /documents/1/chunks': () => chunks(1),
  })
  renderApp(<App />, '/documents/1')
  expect(await screen.findByText('Bob')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Open original' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Replace file' })).not.toBeInTheDocument()
})

it('does not reveal whether an unreadable document exists', async () => {
  mockApi({ 'GET /auth/me': () => ({ body: user }) })
  renderApp(<App />, '/documents/99')
  expect(await screen.findByText('Document not available')).toBeInTheDocument()
})

it('deletes only after confirmation', async () => {
  const fetch = mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents/1': () => ({ body: makeDocument() }),
    'GET /documents/1/chunks': () => chunks(1),
    'GET /documents': () => ({ body: { items: [], total: 0, page: 1, page_size: 25 } }),
    'DELETE /documents/1': () => ({ status: 202, body: {} }),
  })
  const deleted = () => fetch.mock.calls.some(([, init]) => init?.method === 'DELETE')
  renderApp(<App />, '/documents/1')
  await userEvent.click(await screen.findByRole('button', { name: 'Delete' }))
  expect(deleted()).toBe(false)
  await userEvent.click(screen.getByRole('button', { name: 'Delete document' }))
  expect(await screen.findByText('Your library is empty')).toBeInTheDocument()
  expect(deleted()).toBe(true)
})

it('follows processing live and loads the passages when it finishes', async () => {
  vi.stubGlobal('EventSource', FakeEventSource)
  let ready = false
  mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents/1': () => ({ body: makeDocument({ status: 'EMBEDDING', progress: 0.2 }) }),
    'GET /documents/1/chunks': () =>
      ready ? chunks(1) : { body: { items: [], total: 0, page: 1, page_size: 1 } },
  })
  const view = renderApp(<App />, '/documents/1')
  expect(await screen.findByText('No passages yet')).toBeInTheDocument()
  const source = FakeEventSource.last
  source.send('document.updated', makeDocument({ status: 'EMBEDDING', progress: 0.6 }))
  await waitFor(() =>
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '60'),
  )
  ready = true
  source.send('document.updated', makeDocument())
  expect(await screen.findByText('Passage number 1')).toBeInTheDocument()
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  view.unmount()
  expect(source.closed).toBe(true)
})

it('notices that the document was deleted elsewhere', async () => {
  vi.stubGlobal('EventSource', FakeEventSource)
  let exists = true
  mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents/1': () =>
      exists
        ? { body: makeDocument() }
        : {
            status: 404,
            body: { error: { code: 'NOT_FOUND', message: 'Not found.', details: [] } },
          },
    'GET /documents/1/chunks': () => chunks(1),
  })
  renderApp(<App />, '/documents/1')
  await screen.findByText('Passage number 1')
  exists = false
  FakeEventSource.last.send('document.removed', { id: 1 })
  expect(await screen.findByText('Document not available')).toBeInTheDocument()
})

it('goes back to an existing page when the file becomes shorter', async () => {
  vi.stubGlobal('EventSource', FakeEventSource)
  let total = 2
  mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents/1': () => ({ body: makeDocument() }),
    'GET /documents/1/chunks': (_, url) => {
      const page = pageOf(url)
      return { body: { items: page <= total ? [chunk(page)] : [], total, page, page_size: 1 } }
    },
  })
  renderApp(<App />, '/documents/1')
  await userEvent.click(await screen.findByRole('button', { name: 'Next' }))
  await screen.findByText('Passage number 2')
  total = 1
  FakeEventSource.last.send('document.updated', makeDocument())
  expect(await screen.findByText('Passage number 1')).toBeInTheDocument()
})

it('returns the focus to the button that opened a dialog', async () => {
  mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents/1': () => ({ body: makeDocument() }),
    'GET /documents/1/chunks': () => chunks(1),
  })
  renderApp(<App />, '/documents/1')
  const rename = await screen.findByRole('button', { name: 'Rename' })
  await userEvent.click(rename)
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  await waitFor(() => expect(rename).toHaveFocus())
})

const people = [
  { id: 1, username: 'alice', display_name: 'Alice' },
  { id: 2, username: 'bob', display_name: 'Bob' },
  { id: 3, username: 'carol', display_name: 'Carol' },
]

it('lets the owner share with selected people', async () => {
  let document = makeDocument()
  const fetch = mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents/1': () => ({ body: document }),
    'GET /documents/1/chunks': () => chunks(1),
    'GET /users/directory': () => ({ body: people }),
    'PUT /documents/1/sharing': () => {
      document = makeDocument({
        visibility: 'SHARED',
        shared_with: [{ id: 2, display_name: 'Bob' }],
      })
      return { body: { document_id: 1, visibility: 'SHARED', shared_with: document.shared_with } }
    },
  })
  renderApp(<App />, '/documents/1')
  await userEvent.click(await screen.findByRole('button', { name: 'Change sharing' }))
  const dialog = within(screen.getByRole('dialog', { name: 'Who can read this document?' }))
  expect(dialog.getByRole('radio', { name: /Only me/ })).toBeChecked()
  await userEvent.click(dialog.getByRole('radio', { name: /Selected people/ }))
  expect(dialog.getByRole('button', { name: 'Save' })).toBeDisabled()
  await userEvent.click(await dialog.findByRole('checkbox', { name: /Bob/ }))
  expect(dialog.queryByRole('checkbox', { name: /Alice/ })).not.toBeInTheDocument()
  await userEvent.click(dialog.getByRole('button', { name: 'Save' }))
  const card = within(await screen.findByRole('region', { name: 'Sharing' }))
  expect(await card.findByText('Bob')).toBeInTheDocument()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  const sent = fetch.mock.calls.find(([, init]) => init?.method === 'PUT')
  expect(sent?.[1]?.body).toBe('{"visibility":"SHARED","user_ids":[2]}')
})

it('shows why sharing failed and keeps the choice', async () => {
  const error = { code: 'VALIDATION_ERROR', message: 'Share with active users.' }
  mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents/1': () => ({
      body: makeDocument({
        visibility: 'SHARED',
        shared_with: [
          { id: 2, display_name: 'Bob' },
          { id: 9, display_name: 'Dana' },
        ],
      }),
    }),
    'GET /documents/1/chunks': () => chunks(1),
    'GET /users/directory': () => ({ body: people }),
    'PUT /documents/1/sharing': () => ({ status: 400, body: { error } }),
  })
  renderApp(<App />, '/documents/1')
  await userEvent.click(await screen.findByRole('button', { name: 'Change sharing' }))
  expect(await screen.findByText(/Dana: account deactivated/)).toBeInTheDocument()
  expect(screen.getByText('1 selected')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Save' }))
  expect(await screen.findByText('Share with active users.')).toBeInTheDocument()
  expect(screen.getByRole('checkbox', { name: /Bob/ })).toBeChecked()
})

it('offers an administrator housekeeping only', async () => {
  mockApi({
    'GET /auth/me': () => ({ body: { ...user, id: 5, role: 'admin' } }),
    'GET /documents/1': () => ({
      body: makeDocument({ is_owner: false, visibility: 'ALL', shared_with: null }),
    }),
    'GET /documents/1/chunks': () => chunks(1),
  })
  renderApp(<App />, '/documents/1')
  await userEvent.click(await screen.findByRole('button', { name: 'Delete' }))
  expect(screen.getByText(/belongs to Alice/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Rename' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Change sharing' })).not.toBeInTheDocument()
})

it('says when the sharing was changed elsewhere while the dialog is open', async () => {
  vi.stubGlobal('EventSource', FakeEventSource)
  let document = makeDocument({
    visibility: 'SHARED',
    shared_with: [{ id: 2, display_name: 'Bob' }],
  })
  mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents/1': () => ({ body: document }),
    'GET /documents/1/chunks': () => chunks(1),
    'GET /users/directory': () => ({ body: people }),
  })
  renderApp(<App />, '/documents/1')
  await userEvent.click(await screen.findByRole('button', { name: 'Change sharing' }))
  expect(await screen.findByRole('checkbox', { name: /Bob/ })).toBeChecked()
  document = makeDocument({ visibility: 'PRIVATE', shared_with: [] })
  FakeEventSource.last.send('document.updated', { ...document, shared_with: null })
  expect(await screen.findByText(/changed in another window/)).toBeInTheDocument()
  expect(screen.getByRole('radio', { name: /Only me/ })).toBeChecked()
  await userEvent.click(screen.getByRole('radio', { name: /Selected people/ }))
  expect(await screen.findByRole('checkbox', { name: /Bob/ })).not.toBeChecked()
})

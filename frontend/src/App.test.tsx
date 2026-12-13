import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { App } from './App'
import { healthy, makeDocument, mockApi, renderApp } from './test/utils'

const unauthorised = {
  status: 401,
  body: { error: { code: 'NOT_AUTHENTICATED', message: 'Sign in to continue.', details: [] } },
}
const user = { id: 1, username: 'alice', display_name: 'Alice', role: 'admin' }
const library = (...items: unknown[]) => ({
  body: { items, total: items.length, page: 1, page_size: 25 },
})

it('sends a first-time visitor to setup and checks the repeated password', async () => {
  const fetch = mockApi({
    'GET /auth/me': () => unauthorised,
    'GET /setup/status': () => ({ body: { setup_required: true } }),
    'POST /setup/admin': () => ({ status: 201, body: user }),
    'GET /documents': () => library(),
    'GET /conversations': () => library(),
  })
  renderApp(<App />)
  await userEvent.type(await screen.findByLabelText('Your name'), 'Alice')
  await userEvent.type(screen.getByLabelText('Username'), 'alice')
  await userEvent.type(screen.getByLabelText('Password'), 'a long password')
  await userEvent.type(screen.getByLabelText('Repeat password'), 'different')
  await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
  expect(screen.getByRole('alert')).toHaveTextContent('do not match')
  expect(fetch.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)

  await userEvent.clear(screen.getByLabelText('Repeat password'))
  await userEvent.type(screen.getByLabelText('Repeat password'), 'a long password')
  await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
  expect(await screen.findByText('Upload a document to get started')).toBeInTheDocument()
  const [, init] = fetch.mock.calls.find(([, i]) => i?.method === 'POST')!
  expect(JSON.parse(String(init!.body))).not.toHaveProperty('confirm')
  expect(new Headers(init!.headers).get('X-Requested-With')).toBe('localmind')
})

it('shows the server message when sign-in fails', async () => {
  mockApi({
    'GET /auth/me': () => unauthorised,
    'GET /setup/status': () => ({ body: { setup_required: false } }),
    'POST /auth/login': () => ({
      status: 429,
      body: { error: { code: 'RATE_LIMITED', message: 'Too many failed attempts.', details: [] } },
    }),
  })
  renderApp(<App />)
  await userEvent.type(await screen.findByLabelText('Username'), 'alice')
  await userEvent.type(screen.getByLabelText('Password'), 'x')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Too many failed attempts.')
})

it('lists documents with visibility and status', async () => {
  mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents': () =>
      library(
        makeDocument(),
        makeDocument({
          id: 2,
          title: 'Limits',
          status: 'EMBEDDING',
          progress: 0.4,
          visibility: 'ALL',
        }),
      ),
  })
  renderApp(<App />, '/documents')
  expect(await screen.findByText('Finance Policy')).toBeInTheDocument()
  expect(screen.getAllByText('Private')[0]).toBeInTheDocument()
  expect(screen.getAllByRole('progressbar', { name: 'Processing Limits' })[0]).toHaveAttribute(
    'aria-valuenow',
    '40',
  )
})

it('uploads several files and reports each rejected one', async () => {
  const fetch = mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents': () => library(),
    'POST /documents': () => ({
      status: 202,
      body: {
        accepted: [{ document_id: 5, title: 'a', status: 'QUEUED' }],
        rejected: [
          {
            filename: 'b.pdf',
            code: 'DUPLICATE_UPLOAD',
            message: 'Already uploaded.',
            document_id: 3,
          },
        ],
      },
    }),
  })
  renderApp(<App />, '/documents')
  const input = await screen.findByLabelText('Files to upload')
  await userEvent.upload(input, [new File(['a'], 'a.pdf'), new File(['b'], 'b.pdf')])
  expect(await screen.findByRole('alert')).toHaveTextContent('b.pdf: Already uploaded.')
  expect(screen.getByRole('link', { name: 'Open the existing document' })).toHaveAttribute(
    'href',
    '/documents/3',
  )
  const call = fetch.mock.calls.find(([, init]) => init?.method === 'POST')!
  const form = call[1]!.body as FormData
  expect(form.getAll('files')).toHaveLength(2)
  expect(form.get('visibility')).toBe('PRIVATE')
})

it('offers a retry when the server is unreachable', async () => {
  let up = false
  mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents': () =>
      up
        ? library(makeDocument())
        : {
            status: 500,
            body: { error: { code: 'INTERNAL_ERROR', message: 'Broken.', details: [] } },
          },
  })
  renderApp(<App />, '/documents')
  expect(await screen.findByRole('alert')).toHaveTextContent('Broken.')
  up = true
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  await waitFor(() => expect(screen.getByText('Finance Policy')).toBeInTheDocument())
})

it('keeps the page and what was typed while the server restarts', async () => {
  let up = true
  const down = {
    status: 502,
    body: { error: { code: 'UNAVAILABLE', message: 'Not responding.', details: [] } },
  }
  mockApi({
    'GET /auth/me': () => (up ? { body: user } : down),
    'GET /documents': () => library(makeDocument()),
  })
  vi.useFakeTimers({ shouldAdvanceTime: true })
  const { client } = renderApp(<App />)
  const question = await screen.findByRole('textbox', { name: 'Question' })
  fireEvent.change(question, { target: { value: 'Half a question' } })

  up = false
  await act(() => client.invalidateQueries({ queryKey: ['me'] }))
  expect(await screen.findByText(/LocalMind is not responding/)).toBeInTheDocument()
  expect(screen.getByRole('textbox', { name: 'Question' })).toHaveValue('Half a question')

  up = true
  await act(() => vi.advanceTimersByTimeAsync(6_000))
  await waitFor(() => expect(screen.queryByText(/not responding/)).not.toBeInTheDocument())
  expect(screen.getByRole('textbox', { name: 'Question' })).toHaveValue('Half a question')
})

it('explains a wrong password and keeps the username', async () => {
  mockApi({
    'GET /auth/me': () => unauthorised,
    'GET /setup/status': () => ({ body: { setup_required: false } }),
    'POST /auth/login': () => ({
      status: 401,
      body: {
        error: {
          code: 'NOT_AUTHENTICATED',
          message: 'Incorrect username or password.',
          details: [],
        },
      },
    }),
  })
  renderApp(<App />)
  await userEvent.type(await screen.findByLabelText('Username'), 'alice')
  await userEvent.type(screen.getByLabelText('Password'), 'wrong')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect username or password.')
  expect(screen.getByLabelText('Username')).toHaveValue('alice')
})

it('says so when the session ends', async () => {
  let signedIn = true
  mockApi({
    'GET /auth/me': () => (signedIn ? { body: user } : unauthorised),
    'GET /setup/status': () => ({ body: { setup_required: false } }),
    'GET /documents': () => {
      signedIn = false
      return unauthorised
    },
  })
  renderApp(<App />, '/documents')
  expect(await screen.findByText(/Your session ended/)).toBeInTheDocument()
})

it('names the invalid field', async () => {
  mockApi({
    'GET /auth/me': () => unauthorised,
    'GET /setup/status': () => ({ body: { setup_required: false } }),
    'POST /auth/login': () => ({
      status: 400,
      body: {
        error: {
          code: 'VALIDATION_ERROR',
          message: 'The request is not valid.',
          details: [{ field: 'username', message: 'too long' }],
        },
      },
    }),
  })
  renderApp(<App />)
  await userEvent.type(await screen.findByLabelText('Username'), 'alice')
  await userEvent.type(screen.getByLabelText('Password'), 'x')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('username: too long')
})

it('says when the local AI is not running and takes it back once it is', async () => {
  let health: object = { ...healthy, ollama: 'unavailable' }
  mockApi({
    'GET /auth/me': () => ({ body: { ...user, role: 'member' } }),
    'GET /documents': () => library(makeDocument()),
    'GET /health': () => ({ body: health }),
  })
  vi.useFakeTimers({ shouldAdvanceTime: true })
  renderApp(<App />, '/documents')
  expect(await screen.findByText(/The local AI is not running/)).toBeInTheDocument()
  expect(await screen.findByRole('link', { name: 'Finance Policy' })).toBeInTheDocument()

  health = {
    ...healthy,
    llm_model: { name: 'llama3.2:3b', present: false, hint: 'ollama pull llama3.2:3b' },
  }
  await act(() => vi.advanceTimersByTimeAsync(6_000))
  expect(await screen.findByText('ollama pull llama3.2:3b')).toBeInTheDocument()

  health = healthy
  await act(() => vi.advanceTimersByTimeAsync(6_000))
  await waitFor(() => expect(screen.queryByText(/ollama pull/)).not.toBeInTheDocument())
  expect(screen.queryByText(/not running/)).not.toBeInTheDocument()
  vi.useRealTimers()
})

it('uses the upload limit that the administrator has set', async () => {
  const fetch = mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /documents': () => library(),
    'GET /health': () => ({ body: { ...healthy, max_upload_mb: 1 } }),
  })
  renderApp(<App />, '/documents')
  expect(await screen.findByText(/up to 1 MB each/)).toBeInTheDocument()
  const large = new File([new Uint8Array(1024 * 1024 + 1)], 'large.txt')
  await userEvent.upload(screen.getByLabelText('Files to upload'), large)
  expect(await screen.findByText(/larger than 1 MB/)).toBeInTheDocument()
  expect(fetch.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
})

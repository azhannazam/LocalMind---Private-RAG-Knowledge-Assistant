import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { App } from '../App'
import { splitAt } from '../components/chat/SourcePanel'
import { FakeEventSource, makeDocument, mockApi, renderApp } from '../test/utils'
import type { Citation, Message } from '../types/chat'

const user = { id: 1, username: 'alice', display_name: 'Alice', role: 'member' }
const listOf = (...items: unknown[]) => ({
  body: { items, total: items.length, page: 1, page_size: 25 },
})

function citation(overrides: Partial<Citation> = {}): Citation {
  return {
    marker: 1,
    available: true,
    document_title: 'Finance Policy',
    document_id: 12,
    chunk_id: 40,
    location_label: 'p. 14 · § 3.2 Approval',
    snippet: 'All payments need two approvals.',
    support_score: 0.8,
    ...overrides,
  }
}

function message(overrides: Partial<Message> = {}): Message {
  return {
    id: 2,
    role: 'assistant',
    content: 'Payments need two approvals [1].',
    status: 'COMPLETE',
    abstain_reason: null,
    error_code: null,
    standalone_question: 'How many approvals?',
    model_name: 'qwen2.5:7b',
    citations: [citation()],
    grounding: { score: 1, sentences: 1, uncited: 0, weak: 0 },
    timings: { retrieval_ms: 400, first_token_ms: 900, total_ms: 2000 },
    feedback: null,
    created_at: '2026-04-01T08:00:00.000Z',
    ...overrides,
  }
}

const question = message({
  id: 1,
  role: 'user',
  content: 'How many approvals?',
  citations: [],
  grounding: null,
})
const conversation = (messages: Message[], scope: unknown = null) => ({
  id: 7,
  title: 'How many approvals?',
  created_at: '2026-04-01T08:00:00.000Z',
  updated_at: '2026-04-01T08:00:00.000Z',
  scope,
  messages,
})
const chunk = (id: number, text: string) => ({
  id,
  chunk_index: id,
  content_type: 'TEXT',
  text: `Finance Policy > 3.2\n${text}`,
  token_count: 9,
  page_start: 14,
  location_label: 'p. 14',
})

function base(messages: Message[], more: Parameters<typeof mockApi>[0] = {}) {
  return mockApi({
    'GET /auth/me': () => ({ body: user }),
    'GET /conversations': () => listOf(conversation([])),
    'GET /conversations/7': () => ({ body: conversation(messages) }),
    'GET /documents': () => listOf(makeDocument()),
    'GET /chunks/40': () => ({
      body: {
        document_id: 12,
        document_title: 'Finance Policy',
        file_type: 'PDF',
        chunk: chunk(40, 'All payments\nneed two approvals. Cash is not accepted.'),
        previous: chunk(39, 'Earlier text.'),
        next: chunk(41, 'Later text.'),
      },
    }),
    ...more,
  })
}

let desktop = true
beforeEach(() => {
  desktop = true
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('min-width') ? desktop : false,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }))
})

it('renders citation chips and opens the passage in context', async () => {
  base([question, message()])
  renderApp(<App />, '/chat/7')
  const chip = await screen.findByRole('button', { name: /^Source 1: Finance Policy, p. 14/ })
  expect(screen.getByText('Grounded')).toBeInTheDocument()
  await userEvent.click(chip)
  const panel = await screen.findByRole('complementary', { name: 'Source' })
  expect(await within(panel).findByText('Earlier text.')).toBeInTheDocument()
  expect(panel.querySelector('mark')).toHaveTextContent('All payments need two approvals.')
  expect(within(panel).queryByText(/Finance Policy > 3.2/)).not.toBeInTheDocument()
  expect(within(panel).getByRole('link', { name: 'Open original at page 14' })).toHaveAttribute(
    'href',
    '/api/v1/documents/12/file#page=14',
  )
  await userEvent.keyboard('{Escape}')
  expect(screen.queryByRole('complementary', { name: 'Source' })).not.toBeInTheDocument()
  expect(chip).toHaveFocus()
})

it('uses a modal sheet for sources on a phone', async () => {
  desktop = false
  base([question, message()])
  renderApp(<App />, '/chat/7')
  await userEvent.click(await screen.findByRole('button', { name: /^Source 1:/ }))
  expect(await screen.findByRole('dialog', { name: 'Source' })).toBeInTheDocument()
})

it('hides a source that is no longer available', async () => {
  const fetch = base([
    question,
    message({
      citations: [
        citation({
          available: false,
          snippet: null,
          location_label: null,
          chunk_id: null,
          document_id: null,
        }),
      ],
    }),
  ])
  renderApp(<App />, '/chat/7')
  await userEvent.click(
    await screen.findByRole('button', { name: 'Source 1: no longer available to you' }),
  )
  const panel = screen.getByRole('complementary', { name: 'Source' })
  expect(panel).toHaveTextContent('Source no longer available to you')
  expect(within(panel).queryByRole('link')).not.toBeInTheDocument()
  expect(fetch.mock.calls.some(([url]) => url.includes('/chunks/'))).toBe(false)
})

it('renders hostile model output harmlessly', async () => {
  const content =
    '<img src=x onerror=alert(1)><script>alert(1)</script> ![pixel](http://evil.test/p.png) ' +
    '[click](javascript:alert(1)) [site](https://evil.test) done [1] [9]'
  base([question, message({ content })])
  renderApp(<App />, '/chat/7')
  const answer = await screen.findByRole('article', { name: 'Answer' })
  expect(answer).toHaveTextContent('done')
  expect(answer.querySelector('img, script, a')).toBeNull()
  expect(within(answer).queryByRole('button', { name: /Source 9/ })).not.toBeInTheDocument()
})

it('names what is wrong with a weak answer', async () => {
  base([question, message({ grounding: { score: 0.5, sentences: 4, uncited: 1, weak: 1 } })])
  renderApp(<App />, '/chat/7')
  expect(await screen.findByText('Uncited statements')).toBeInTheDocument()
  expect(screen.getByText('Check sources')).toBeInTheDocument()
  expect(screen.queryByText('Grounded')).not.toBeInTheDocument()
})

it('shows an abstention as information with next steps', async () => {
  base([
    question,
    message({
      status: 'ABSTAINED',
      abstain_reason: 'NO_RELEVANT_CONTEXT',
      content: "I couldn't find information about that.",
      citations: [],
      grounding: null,
    }),
  ])
  renderApp(<App />, '/chat/7')
  expect(await screen.findByText(/couldn't find information/)).toBeInTheDocument()
  expect(screen.getByText(/Rephrase the question/)).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('rates an answer and loads the retrieval details on demand', async () => {
  const fetch = base([question, message()], {
    'PUT /messages/2/feedback': () => ({ body: { rating: 1, comment: null } }),
    'GET /messages/2/retrieval': () => ({
      body: {
        standalone_question: 'How many approvals?',
        retrieval_ms: 400,
        model_name: 'qwen2.5:7b',
        prompt_version: 'answer_v3',
        config: {},
        results: [
          {
            final_rank: 1,
            available: false,
            used_in_context: true,
            source_number: 1,
            vector_similarity: 0.7,
            keyword_rank: 1,
            rrf_score: 0.03,
            rerank_score: null,
          },
        ],
      },
    }),
  })
  renderApp(<App />, '/chat/7')
  const good = await screen.findByRole('button', { name: 'Good answer' })
  await userEvent.click(good)
  await waitFor(() => expect(good).toHaveAttribute('aria-pressed', 'true'))
  expect(fetch.mock.calls.some(([url]) => url.includes('/retrieval'))).toBe(false)
  await userEvent.click(screen.getByRole('button', { name: 'Retrieval details' }))
  expect(await screen.findByText('Unavailable')).toBeInTheDocument()
})

/** A response whose events the test releases one by one. */
function controlledStream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>
  const stream = new ReadableStream<Uint8Array>({ start: (c) => void (controller = c) })
  const encode = new TextEncoder()
  return {
    stream,
    send: (event: string, data: unknown) =>
      act(async () => {
        controller.enqueue(encode.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`))
        await new Promise((resolve) => setTimeout(resolve, 5))
      }),
    close: () => act(async () => controller.close()),
  }
}

it('streams an answer in a new conversation: sources first, then text, then the stored answer', async () => {
  const live = controlledStream()
  const stored: Message[] = []
  const api = base([], {
    'POST /conversations': () => ({ status: 201, body: conversation([]) }),
    'GET /conversations/7': () => ({ body: conversation([...stored]) }),
    'POST /messages/2/cancel': () => ({ body: { status: 'CANCELLED' } }),
  })
  const plain = api.getMockImplementation()!
  api.mockImplementation(async (url: string, init?: RequestInit) =>
    init?.method === 'POST' && url.endsWith('/conversations/7/messages')
      ? new Response(live.stream)
      : plain(url, init),
  )
  renderApp(<App />, '/chat')
  expect(await screen.findByText('What do you want to know?')).toBeInTheDocument()
  await userEvent.type(screen.getByLabelText('Question'), 'How many approvals?{Enter}')
  expect(await screen.findByText('Searching your documents')).toBeInTheDocument()

  await live.send('message.created', { user_message_id: 1, assistant_message_id: 2 })
  await live.send('retrieval.completed', {
    sources: [
      {
        n: 1,
        chunk_id: 40,
        document_id: 12,
        document_title: 'Finance Policy',
        location_label: 'p. 14',
        snippet: 'x',
      },
    ],
  })
  expect(screen.getByText('Reading 1 source')).toBeInTheDocument()
  expect(screen.getByRole('region', { name: 'Sources found' })).toHaveTextContent('p. 14')
  await live.send('token', { text: 'Two approvals ' })
  await live.send('token', { text: '[1].' })
  expect(screen.getByRole('button', { name: /^Source 1:/ })).toBeInTheDocument()

  await userEvent.click(screen.getByRole('button', { name: 'Stop answering' }))
  expect(api.mock.calls.some(([url]) => url.endsWith('/messages/2/cancel'))).toBe(true)

  stored.push(question, message({ content: 'Two approvals are needed [1].' }))
  await live.send('message.completed', {})
  await live.close()
  expect(await screen.findByText(/Two approvals are needed/)).toBeInTheDocument()
  expect(await screen.findByRole('button', { name: 'Send question' })).toBeInTheDocument()
  expect(screen.getAllByText('How many approvals?', { selector: 'div' })).toHaveLength(1)
})

it('limits the search to chosen documents', async () => {
  const fetch = base([question, message()], {
    'PATCH /conversations/7': () => ({
      body: conversation([question, message()], {
        document_ids: [1],
        documents: [{ id: 1, title: 'Finance Policy' }],
      }),
    }),
  })
  renderApp(<App />, '/chat/7')
  await screen.findByText('Grounded')
  await userEvent.click(screen.getByRole('button', { name: /Searching in: All documents/ }))
  await userEvent.click(screen.getByLabelText('Only selected documents'))
  expect(screen.getByRole('button', { name: 'Apply' })).toBeDisabled()
  await userEvent.click(await screen.findByRole('checkbox', { name: 'Finance Policy' }))
  await userEvent.click(screen.getByRole('button', { name: 'Apply' }))
  expect(
    await screen.findByRole('button', { name: /Searching in: Finance Policy/ }),
  ).toBeInTheDocument()
  const patch = fetch.mock.calls.find(([, init]) => init?.method === 'PATCH')!
  expect(JSON.parse(String(patch[1]!.body))).toEqual({ scope: { document_ids: [1] } })
})

it('finds a quote across line breaks', () => {
  expect(splitAt('A b\nc (d). E', 'b c (d). …')).toEqual(['A ', 'b\nc (d).', ' E'])
  expect(splitAt('A b', 'zzz')).toEqual(['A b', '', ''])
  expect(splitAt('A b', null)).toEqual(['A b', '', ''])
})

it('tells a stopped answer without text from a partial one', async () => {
  base([question, message({ status: 'CANCELLED', content: '', citations: [], grounding: null })])
  renderApp(<App />, '/chat/7')
  expect(await screen.findByText(/Stopped before an answer was written/)).toBeVisible()
  expect(screen.queryByText(/not checked against/)).not.toBeInTheDocument()
})

it('makes every marker clickable, except in code', async () => {
  const content = 'Two [1][2], three [1] [2].\n\n[2] starts a line. `[1]` is code.'
  base([question, message({ content, citations: [citation(), citation({ marker: 2 })] })])
  renderApp(<App />, '/chat/7')
  const answer = await screen.findByRole('article', { name: 'Answer' })
  const paragraphs = within(answer).getAllByText(
    (_, element) => element?.tagName === 'P' && element.textContent !== '',
  )
  expect(within(paragraphs[0]!).getAllByRole('button')).toHaveLength(4)
  expect(within(paragraphs[1]!).getAllByRole('button')).toHaveLength(1)
  expect(answer.querySelector('code')).toHaveTextContent(/^\[1\]$/)
})

it('puts a question back that the server did not accept', async () => {
  const error = { code: 'GENERATION_IN_PROGRESS', message: 'Wait for the current answer.' }
  base([question, message()], {
    'POST /conversations/7/messages': () => ({ status: 409, body: { error } }),
  })
  renderApp(<App />, '/chat/7')
  await screen.findByText('Grounded')
  await userEvent.type(screen.getByLabelText('Question'), 'And above 5,000?{Enter}')
  expect(await screen.findByText('Wait for the current answer.')).toBeInTheDocument()
  await waitFor(() => expect(screen.getByLabelText('Question')).toHaveValue('And above 5,000?'))
})

it('keeps a returned question together with a newer draft, and forgets it once edited', async () => {
  let refuse: () => void = () => undefined
  const waiting = new Promise<void>((resolve) => (refuse = resolve))
  const error = { code: 'GENERATION_IN_PROGRESS', message: 'Wait for the current answer.' }
  base([question, message()], {
    'POST /conversations/7/messages': async () => {
      await waiting
      return { status: 409, body: { error } }
    },
    'POST /messages/2/regenerate': () => ({ status: 409, body: { error } }),
  })
  renderApp(<App />, '/chat/7')
  await screen.findByText('Grounded')
  const box = () => screen.getByLabelText('Question')
  await userEvent.type(box(), 'And above 5,000?{Enter}')
  await userEvent.type(box(), 'Newer draft')
  act(refuse)
  await waitFor(() => expect(box()).toHaveValue('And above 5,000?\n\nNewer draft'))
  // The edited text survives a regeneration …
  await userEvent.type(box(), ' edited')
  await userEvent.click(await screen.findByRole('button', { name: 'Regenerate answer' }))
  expect(box()).toHaveValue('And above 5,000?\n\nNewer draft edited')
  // … and a cleared one does not come back.
  await userEvent.clear(box())
  await userEvent.click(screen.getByRole('link', { name: 'Documents' }))
  await waitFor(() => expect(screen.queryByLabelText('Question')).not.toBeInTheDocument())
  await userEvent.click(screen.getByRole('link', { name: /How many approvals/ }))
  await screen.findByText('Grounded')
  expect(box()).toHaveValue('')
})

it('shows markers although the model wrote a line like a link definition', async () => {
  base([question, message({ content: 'Two approvals [1].\n\n[1]: Handbook' })])
  renderApp(<App />, '/chat/7')
  const answer = await screen.findByRole('article', { name: 'Answer' })
  expect(within(answer).getAllByRole('button', { name: /^Source 1:/ }).length).toBeGreaterThan(1)
  expect(answer).toHaveTextContent(': Handbook')
})

it('hides an open source as soon as access ends, also after a lost connection', async () => {
  vi.stubGlobal('EventSource', FakeEventSource)
  // Processed again since the answer, so the panel shows the stored passage.
  let current = citation({ chunk_id: null })
  base([], {
    'GET /conversations/7': () => ({
      body: conversation([question, message({ citations: [current] })]),
    }),
  })
  renderApp(<App />, '/chat/7')
  await userEvent.click(await screen.findByRole('button', { name: /^Source 1: Finance/ }))
  const panel = await screen.findByRole('complementary', { name: 'Source' })
  expect(within(panel).getByText('All payments need two approvals.')).toBeInTheDocument()
  const source = FakeEventSource.last
  source.send('connected', {})
  current = citation({
    available: false,
    document_id: null,
    chunk_id: null,
    snippet: null,
    location_label: null,
  })
  source.send('connected', {}) // the access ended while the connection was down
  expect(await within(panel).findByText(/no longer available to you/)).toBeInTheDocument()
  expect(within(panel).queryByText('All payments need two approvals.')).not.toBeInTheDocument()
})

it('reconnects when the event stream goes silent', async () => {
  vi.stubGlobal('EventSource', FakeEventSource)
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    base([question, message()])
    renderApp(<App />, '/chat/7')
    await screen.findByText('Grounded')
    const first = FakeEventSource.last
    await act(() => vi.advanceTimersByTimeAsync(15_000))
    first.send('ping', {})
    await act(() => vi.advanceTimersByTimeAsync(15_000))
    expect(FakeEventSource.last).toBe(first)
    await act(() => vi.advanceTimersByTimeAsync(15_000))
    expect(FakeEventSource.last).not.toBe(first)
    expect(first.closed).toBe(true)
  } finally {
    vi.useRealTimers()
  }
})

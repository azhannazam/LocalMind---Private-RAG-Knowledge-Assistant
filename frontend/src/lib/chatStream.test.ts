import { expect, it } from 'vitest'
import { applyEvent, parseEvents, startAnswer } from './chatStream'

it('parses events split anywhere and skips pings', () => {
  const raw =
    'event: token\ndata: {"text":"Two "}\n\n: ping\n\nevent: token\ndata: {"text":"ä\\n\\nb"}\n\n'
  for (let cut = 0; cut <= raw.length; cut++) {
    const first = parseEvents(raw.slice(0, cut))
    const second = parseEvents(first.rest + raw.slice(cut))
    expect([...first.events, ...second.events].map((e) => e.data.text)).toEqual(['Two ', 'ä\n\nb'])
    expect(second.rest).toBe('')
  }
})

it('folds a stream into one answer', () => {
  const source = {
    n: 1,
    chunk_id: 9,
    document_id: 4,
    document_title: 'Policy',
    location_label: 'p. 2',
    snippet: 'Two approvals.',
  }
  const steps: [string, Record<string, unknown>, string][] = [
    ['message.created', { user_message_id: 1, assistant_message_id: 2 }, 'searching'],
    ['queued', {}, 'queued'],
    ['retrieval.completed', { sources: [source] }, 'reading'],
    ['token', { text: 'Two' }, 'writing'],
    ['token', { text: ' approvals [1].' }, 'writing'],
    ['something.new', {}, 'writing'],
    ['verifying', {}, 'verifying'],
    ['message.completed', {}, 'done'],
  ]
  let live = startAnswer(7, 'How many?')
  for (const [event, data, phase] of steps) {
    live = applyEvent(live, { event, data })
    expect(live.phase).toBe(phase)
  }
  expect(live).toMatchObject({ messageId: 2, text: 'Two approvals [1].', error: null })
  expect(live.sources[0]).toMatchObject({ marker: 1, chunk_id: 9, available: true })
})

it('keeps the sources when the model fails', () => {
  const live = applyEvent(
    { ...startAnswer(1, 'Q'), sources: [{ marker: 1 } as never] },
    { event: 'error', data: { error: { code: 'LLM_UNAVAILABLE', message: 'Not reachable.' } } },
  )
  expect(live.error).toBe('Not reachable.')
  expect(live.sources).toHaveLength(1)
})

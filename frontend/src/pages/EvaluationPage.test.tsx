import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { App } from '../App'
import { FakeEventSource, mockApi, renderApp } from '../test/utils'
import type { EvalItem, EvalRun, Metrics } from '../types/admin'

const latency = { median: 90_000, p90: 120_000, count: 84 }
const metrics: Metrics = {
  questions: 84,
  hit_rate: 0.9,
  context_recall: 0.85,
  mrr: 0.8123,
  correctness: 0.75,
  faithfulness: 0.6,
  hallucination_rate: 0.25,
  citation_precision: 0.7,
  citation_recall: 0.88,
  abstention_accuracy: 1,
  false_abstention_rate: null,
  leakage: 0,
  latency_ms: { retrieval_ms: latency, first_token_ms: latency, total_ms: latency },
  by_category: {},
}
const run = (id: number, changes: Partial<EvalRun> = {}): EvalRun => ({
  id,
  name: `Run ${id}`,
  mode: 'full',
  status: 'SUCCEEDED',
  partial: false,
  dataset: 'northwind-harbour',
  dataset_version: '1.0',
  llm_model: 'qwen2.5:7b',
  embedding_model: 'nomic-embed-text',
  judge_model: 'qwen2.5:7b',
  prompt_version: 'answer_v5',
  judge_prompt: 'judge_v2',
  chunking_version: 'v1',
  git_commit: null,
  code_version: 'abc',
  hardware: 'laptop',
  settings: { context_top_k: 6 },
  overrides: {},
  question_count: 84,
  done: 84,
  metrics,
  error: null,
  started_at: '2026-04-01T08:00:00.000Z',
  finished_at: '2026-04-01T12:00:00.000Z',
  ...changes,
})
const unlabelled = {
  labels: 0,
  accuracy: null,
  accuracy_whole_run: null,
  kappa: null,
  labelled_by: [],
  run: null,
  judge_model: null,
  judge_supported_person_not: 0,
  person_supported_judge_not: 0,
}
const list = (runs: EvalRun[], judge_validation: object = unlabelled) => ({
  'GET /auth/me': () => ({
    body: { id: 1, username: 'alice', display_name: 'Alice', role: 'admin' },
  }),
  'GET /evaluation/runs': () => ({ body: { runs, judge_validation } }),
})
const claim = (supported: boolean, text: string) => ({
  text,
  cited: [1],
  supported,
  pairs: [
    {
      marker: 1,
      judgement: {
        supported,
        evidence: supported ? 'within 30 days' : null,
        method: supported ? 'MODEL' : 'NUMBER',
      },
    },
  ],
  context: null,
  runtime_verdict: 'SUPPORTED',
})
const item = (key: string, changes: Partial<EvalItem>): EvalItem => ({
  question_key: key,
  category: 'ANSWERABLE',
  question: `Question ${key}?`,
  answer: 'Within 30 days [1].',
  abstained: false,
  retrieved: { ranking: [], sources: [] },
  gold: {
    asking_user: 'eval_carol',
    sources: [{ document: 'Policy', section: '4 Claims' }],
    key_facts: [['30 days']],
    forbidden_facts: [],
  },
  scores: {
    hit: true,
    gold_rank: 1,
    facts: [true],
    gold_cited: true,
    outdated: [],
    leaks: [],
    abstain_reason: null,
    timings: { total_ms: 1000 },
    claims: [claim(true, 'Within 30 days')],
  },
  ...changes,
})

beforeEach(() => vi.stubGlobal('EventSource', FakeEventSource))

it('shows no numbers before a run was made', async () => {
  mockApi(list([]))
  renderApp(<App />, '/evaluation')
  expect(await screen.findByText('No results yet')).toBeInTheDocument()
  expect(document.body).not.toHaveTextContent('%')
})

it('shows measured values, leaves out what was not measured and says how good the judge is', async () => {
  const checked = {
    ...unlabelled,
    labels: 40,
    accuracy: 0.85,
    accuracy_whole_run: 0.93,
    kappa: 0.61,
    labelled_by: ['Alice'],
    run: 'First full run',
    judge_model: 'judge:7b',
  }
  mockApi(list([run(1)], checked))
  renderApp(<App />, '/evaluation')
  const value = async (label: string) =>
    (await screen.findAllByText(label, { selector: 'dt' }))[0]!.parentElement!
  expect(await value('Hit rate')).toHaveTextContent('90.0%')
  expect(await value('Mean reciprocal rank')).toHaveTextContent('0.81')
  expect(await value('Access leaks')).toHaveTextContent('0')
  expect(await value('Time to answer')).toHaveTextContent('1 min 30 s')
  expect(screen.queryByText('False abstentions')).not.toBeInTheDocument()
  expect(
    screen.getByText(
      /“First full run” with the judge judge:7b: in 40 judgements, .* second opinion 85\.0% .* about 93\.0%/,
    ),
  ).toBeInTheDocument()
})

it('compares finished complete runs only', async () => {
  const other = run(2, { metrics: { ...metrics, hit_rate: 0.7 }, mode: 'retrieval' })
  mockApi(
    list([run(4, { partial: true }), run(3, { status: 'FAILED', metrics: null }), other, run(1)]),
  )
  renderApp(<App />, '/evaluation')
  const table = await screen.findByRole('table', { name: 'Hit rate per run' })
  expect(
    within(table)
      .getAllByRole('rowheader')
      .map((cell) => cell.textContent),
  ).toEqual(['Run 1', 'Run 2'])
  expect(within(table).getByText('70.0%')).toBeInTheDocument()
  await userEvent.selectOptions(screen.getByLabelText('Measure'), 'Hallucination rate')
  expect(screen.getByText(/Lower is better\./, { selector: 'figcaption' })).toBeInTheDocument()
})

it('starts a run with the chosen configuration', async () => {
  const mock = mockApi({
    ...list([]),
    'POST /evaluation/runs': () => ({ status: 202, body: run(1, { status: 'RUNNING' }) }),
  })
  renderApp(<App />, '/evaluation')
  await userEvent.click(await screen.findByRole('button', { name: 'Start a run' }))
  await userEvent.type(screen.getByLabelText('Name'), 'Vector')
  await userEvent.selectOptions(screen.getByLabelText(/Configuration/), 'Without keyword search')
  await userEvent.click(screen.getByRole('button', { name: 'Start run' }))
  await waitFor(() =>
    expect(mock.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(true),
  )
  const [, init] = mock.mock.calls.find(([, i]) => i?.method === 'POST')!
  expect(JSON.parse(String(init!.body))).toEqual({
    name: 'Vector',
    mode: 'retrieval',
    overrides: { retrieval_keyword_k: 0 },
  })
})

it('filters questions by what went wrong and explains the judgement', async () => {
  const good = item('a', {})
  const bad = item('b', {})
  bad.scores = { ...bad.scores, claims: [claim(false, 'Within 45 days')] }
  const answered = item('c', { category: 'UNANSWERABLE' })
  answered.gold = { ...answered.gold!, key_facts: [], sources: [] }
  mockApi({
    ...list([run(1)]),
    'GET /evaluation/runs/1': () => ({ body: { ...run(1), items: [good, bad, answered] } }),
  })
  renderApp(<App />, '/evaluation/1')
  expect(await screen.findByText('3 of 3 questions')).toBeInTheDocument()
  await userEvent.selectOptions(screen.getByLabelText('Problem'), 'Any problem')
  expect(screen.getByText('2 of 3 questions')).toBeInTheDocument()
  expect(screen.queryByText('Question a?')).not.toBeInTheDocument()
  await userEvent.selectOptions(screen.getByLabelText('Problem'), 'Unsupported claim')
  await userEvent.click(screen.getByText('Question b?'))
  expect(await screen.findByText('Within 45 days')).toBeInTheDocument()
  expect(screen.getByText(/Contains a number that the passage does not/)).toBeInTheDocument()
})

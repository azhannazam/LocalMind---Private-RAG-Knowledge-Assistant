import { FlaskConical, Play } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { errorMessage } from '../api/client'
import { JudgeNote, MetricTiles, RunChart, RunSummary } from '../components/evaluation'
import { useToast } from '../components/Toast'
import { Button, Dialog, EmptyState, ErrorBanner, Spinner, TextField } from '../components/ui'
import { useEvalRuns, useStartEvaluation } from '../hooks/useAdmin'
import { formatDateTime } from '../lib/format'
import { isResult } from '../lib/metrics'
import type { EvalRun, Settings } from '../types/admin'

export function EvaluationPage() {
  const query = useEvalRuns()
  const [starting, setStarting] = useState(false)
  const runs = query.data?.runs ?? []
  const results = runs.filter(isResult)
  const newest = results.find((run) => run.mode === 'full') ?? results[0]
  // Other questions or another embedding model would make the bars say something else.
  const comparable = results.filter(
    (run) =>
      run.dataset_version === newest?.dataset_version &&
      run.embedding_model === newest.embedding_model,
  )
  const running = runs.some((run) => run.status === 'RUNNING')

  return (
    <div className="mx-auto w-full max-w-5xl space-y-8 px-4 py-6 sm:px-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-2xl space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">Evaluation</h1>
          <p className="text-sm text-muted">
            Labelled questions about an invented company are put to the same search and models that
            answer in the chat. Results on your own documents can differ.
          </p>
        </div>
        <Button icon={Play} disabled={running || !query.data} onClick={() => setStarting(true)}>
          {running ? 'Run in progress' : 'Start a run'}
        </Button>
      </div>

      {query.isPending && <Spinner label="Loading results" />}
      {query.error && (
        <ErrorBanner message={errorMessage(query.error)} onRetry={() => void query.refetch()} />
      )}
      {query.data && runs.length === 0 && (
        <EmptyState icon={FlaskConical} title="No results yet">
          <p>Start a run to measure search and answers on this computer.</p>
        </EmptyState>
      )}

      {newest && (
        <section aria-labelledby="latest-title" className="space-y-3">
          <div className="flex flex-wrap items-baseline justify-between gap-x-4">
            <h2 id="latest-title" className="text-lg font-semibold">
              <Link to={`/evaluation/${newest.id}`} className="hover:underline">
                Latest result: {newest.name}
              </Link>
            </h2>
            <p className="text-sm text-muted">
              {newest.llm_model} · {newest.embedding_model} · {formatDateTime(newest.started_at)}
            </p>
          </div>
          <MetricTiles metrics={newest.metrics} />
          {newest.mode === 'full' && query.data && (
            <JudgeNote validation={query.data.judge_validation} />
          )}
        </section>
      )}

      {comparable.length > 1 && <RunChart runs={comparable} />}

      {runs.length > 0 && (
        <section aria-labelledby="runs-title" className="space-y-3">
          <h2 id="runs-title" className="text-lg font-semibold">
            All runs
          </h2>
          <ul className="card divide-y divide-line">
            {runs.map((run) => (
              <li key={run.id}>
                <RunRow run={run} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {starting && <StartDialog onClose={() => setStarting(false)} />}
    </div>
  )
}

function RunRow({ run }: { run: EvalRun }) {
  return (
    <Link
      to={`/evaluation/${run.id}`}
      className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 hover:bg-sunken"
    >
      <span className="min-w-0 flex-1 basis-60">
        <span className="block truncate font-medium">{run.name}</span>
        <span className="block text-sm text-muted">
          {run.mode === 'full' ? `Answers by ${run.llm_model}` : 'Search only'} ·{' '}
          {formatDateTime(run.started_at)}
          {run.partial && ' · Trial with some of the questions'}
        </span>
      </span>
      <RunSummary run={run} />
    </Link>
  )
}

const variants: { key: string; label: string; overrides: Settings }[] = [
  { key: 'current', label: 'Current settings', overrides: {} },
  { key: 'vector', label: 'Without keyword search', overrides: { retrieval_keyword_k: 0 } },
  {
    key: 'small',
    label: 'Small passages (250 tokens)',
    overrides: { chunk_target_tokens: 250, chunk_max_tokens: 320, chunk_overlap_tokens: 40 },
  },
  {
    key: 'large',
    label: 'Large passages (600 tokens)',
    overrides: { chunk_target_tokens: 600, chunk_max_tokens: 768, chunk_overlap_tokens: 90 },
  },
  { key: 'rerank', label: 'With re-ranker', overrides: { rerank_enabled: true } },
]

function StartDialog({ onClose }: { onClose: () => void }) {
  const start = useStartEvaluation()
  const toast = useToast()
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const variant = variants.find(({ key }) => key === data.get('variant'))!
    start.mutate(
      {
        name: String(data.get('name')),
        mode: String(data.get('mode')),
        overrides: variant.overrides,
      },
      {
        onSuccess: () => {
          toast('Run started')
          onClose()
        },
      },
    )
  }
  return (
    <Dialog title="Start a run" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <TextField label="Name" name="name" required maxLength={200} autoComplete="off" />
        <fieldset className="space-y-2">
          <legend className="mb-1.5 text-sm font-medium">What to measure</legend>
          {[
            ['retrieval', 'Search only', 'Takes a few minutes.'],
            [
              'full',
              'Search, answers and citations',
              'Takes several hours without a graphics card. Chat answers wait a little longer meanwhile.',
            ],
          ].map(([value, label, hint]) => (
            <label key={value} htmlFor={`mode-${value}`} className="flex items-start gap-3 text-sm">
              <input
                id={`mode-${value}`}
                type="radio"
                name="mode"
                value={value}
                defaultChecked={value === 'retrieval'}
                className="mt-0.5 size-4 shrink-0 accent-(--pine)"
              />
              <span className="font-medium">
                {label}
                <span className="block font-normal text-muted">{hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <label className="block space-y-1.5 text-sm font-medium">
          <span>Configuration</span>
          <select name="variant" className="field min-h-10">
            {variants.map(({ key, label }) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
          <span className="block font-normal text-muted">
            Changes apply to this run only, not to the chat.
          </span>
        </label>
        {start.error && <ErrorBanner message={errorMessage(start.error)} />}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" busy={start.isPending}>
            Start run
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

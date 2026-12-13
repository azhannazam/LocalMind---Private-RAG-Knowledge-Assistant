import { Check, ChevronLeft, X } from 'lucide-react'
import { useState } from 'react'
import { Link, Navigate, useParams } from 'react-router'
import { errorMessage } from '../api/client'
import { JudgeNote, MetricTiles, RunSummary } from '../components/evaluation'
import { ErrorBanner, Spinner } from '../components/ui'
import { useEvalRun, useEvalRuns } from '../hooks/useAdmin'
import { formatCount, formatDateTime, formatDuration } from '../lib/format'
import { categories, formatMetric, metricInfo, problems, problemsOf } from '../lib/metrics'
import type { EvalItem, EvalRunDetail, Judgement } from '../types/admin'

export function EvaluationRunPage() {
  const { id: given = '' } = useParams()
  if (!/^[1-9]\d{0,15}$/.test(given)) return <Navigate to="/evaluation" replace />
  return <Run id={Number(given)} />
}

function Run({ id }: { id: number }) {
  const query = useEvalRun(id)
  return (
    <div className="mx-auto w-full max-w-5xl space-y-8 px-4 py-6 sm:px-6">
      <Link
        to="/evaluation"
        className="inline-flex min-h-10 items-center gap-1 text-sm text-muted hover:text-ink"
      >
        <ChevronLeft aria-hidden className="size-4" />
        Evaluation
      </Link>
      {query.isPending && <Spinner label="Loading the run" />}
      {query.error && (
        <ErrorBanner message={errorMessage(query.error)} onRetry={() => void query.refetch()} />
      )}
      {query.data && <RunDetail key={id} run={query.data} />}
    </div>
  )
}

function RunDetail({ run }: { run: EvalRunDetail }) {
  const list = useEvalRuns()
  return (
    <>
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{run.name}</h1>
        <p className="text-sm text-muted">
          {run.mode === 'full' ? 'Search, answers and citations' : 'Search only'} ·{' '}
          {formatDateTime(run.started_at)}
        </p>
      </div>
      {run.status === 'RUNNING' && <RunSummary run={run} />}
      {run.error && <ErrorBanner message={run.error} />}
      {run.partial && (
        <p className="rounded-lg bg-warn-soft px-4 py-3 text-sm text-warn">
          Trial run with {formatCount(run.question_count, 'question')}. Too few for a result.
        </p>
      )}
      {run.metrics && (
        <>
          <MetricTiles metrics={run.metrics} />
          {run.mode === 'full' && list.data && (
            <JudgeNote validation={list.data.judge_validation} />
          )}
          <CategoryTable run={run} />
        </>
      )}
      <Configuration run={run} />
      <Items run={run} />
    </>
  )
}

function CategoryTable({ run }: { run: EvalRunDetail }) {
  const rows = Object.entries(run.metrics?.by_category ?? {})
  const columns = metricInfo.filter(({ key }) =>
    ['hit_rate', 'correctness', 'faithfulness', 'citation_recall'].includes(key),
  )
  return (
    <section aria-labelledby="category-title" className="space-y-3">
      <h2 id="category-title" className="text-lg font-semibold">
        By type of question
      </h2>
      {/* A scrolling area has to be reachable by keyboard. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="card overflow-x-auto" tabIndex={0} role="group" aria-label="Table by type">
        <table className="w-full whitespace-nowrap text-sm tabular-nums">
          <thead>
            <tr className="border-b border-line text-left">
              <th scope="col" className="px-4 py-2.5 font-medium">
                Type
              </th>
              <th scope="col" className="px-4 py-2.5 text-right font-medium">
                Questions
              </th>
              {columns.map(({ key, label }) => (
                <th key={key} scope="col" className="px-4 py-2.5 text-right font-medium">
                  {label}
                </th>
              ))}
              <th scope="col" className="px-4 py-2.5 text-right font-medium">
                Not answered
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([category, quality]) => (
              <tr key={category} className="border-b border-line last:border-0">
                <th scope="row" className="px-4 py-2.5 text-left font-normal">
                  {categories[category] ?? category}
                </th>
                <td className="px-4 py-2.5 text-right">{quality.questions}</td>
                {columns.map((info) => (
                  <td key={info.key} className="px-4 py-2.5 text-right">
                    {formatMetric(info, quality[info.key as 'hit_rate'])}
                  </td>
                ))}
                <td className="px-4 py-2.5 text-right">
                  {formatMetric({ asNumber: false }, quality.abstained)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function Configuration({ run }: { run: EvalRunDetail }) {
  const facts: [string, string | null][] = [
    ['Answer model', run.llm_model],
    ['Embedding model', run.embedding_model],
    ['Judge model', run.judge_model],
    ['Questions', `${run.dataset} ${run.dataset_version}`],
    ['Prompts', [run.prompt_version, run.judge_prompt].filter(Boolean).join(', ')],
    ['Passage version', run.chunking_version],
    ['Computer', run.hardware],
    ['Git commit', run.git_commit],
    ['Code version', run.code_version],
    ['Finished', run.finished_at && formatDateTime(run.finished_at)],
    ...Object.entries(run.settings)
      .filter(([key]) => !['llm_model', 'embedding_model', 'answer_prompt'].includes(key))
      .map(([key, value]): [string, string] => [key, String(value)]),
  ]
  return (
    <details className="card p-4">
      <summary className="font-semibold">Configuration of this run</summary>
      <dl className="mt-4 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
        {facts.map(
          ([label, value]) =>
            value && (
              <div key={label} className="flex justify-between gap-4 border-b border-line pb-2">
                <dt className="text-muted">{label}</dt>
                <dd className="min-w-0 break-words text-right">
                  {value}
                  {label in run.overrides && ' (changed for this run)'}
                </dd>
              </div>
            ),
        )}
      </dl>
    </details>
  )
}

function Items({ run }: { run: EvalRunDetail }) {
  const [category, setCategory] = useState('')
  const [problem, setProblem] = useState('')
  const shown = run.items.filter((item) => {
    const found = problemsOf(item, run.mode)
    return (
      (!category || item.category === category) &&
      (!problem ||
        (problem === 'any' ? found.length > 0 : found.some(({ key }) => key === problem)))
    )
  })
  return (
    <section aria-labelledby="items-title" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="items-title" className="text-lg font-semibold">
          Questions
        </h2>
        <div className="flex flex-wrap gap-2">
          <select
            aria-label="Type of question"
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            className="field min-h-10 w-auto"
          >
            <option value="">All types</option>
            {Object.entries(categories).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
          <select
            aria-label="Problem"
            value={problem}
            onChange={(event) => setProblem(event.target.value)}
            className="field min-h-10 w-auto"
          >
            <option value="">With and without problems</option>
            <option value="any">Any problem</option>
            {problems.map(({ key, label }) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </div>
      </div>
      <p role="status" className="text-sm text-muted">
        {shown.length} of {formatCount(run.items.length, 'question')}
      </p>
      <ul className="card divide-y divide-line">
        {shown.map((item) => (
          <li key={item.question_key}>
            <Item item={item} mode={run.mode} />
          </li>
        ))}
        {shown.length === 0 && (
          <li className="px-4 py-8 text-center text-sm text-muted">No questions match.</li>
        )}
      </ul>
    </section>
  )
}

function Item({ item, mode }: { item: EvalItem; mode: EvalRunDetail['mode'] }) {
  const [open, setOpen] = useState(false)
  const found = problemsOf(item, mode)
  return (
    <details open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 hover:bg-sunken">
        <span className="min-w-0 flex-1 basis-64">
          <span className="block">{item.question}</span>
          <span className="text-sm text-muted">{categories[item.category]}</span>
        </span>
        {found.map(({ key, label }) => (
          <span
            key={key}
            className={`rounded-full px-2.5 py-0.5 text-sm ${key === 'leak' ? 'bg-danger-soft text-danger' : 'bg-warn-soft text-warn'}`}
          >
            {label}
          </span>
        ))}
        {found.length === 0 && (
          <Check aria-label="No problem found" className="size-4 shrink-0 text-pine" />
        )}
      </summary>
      {open && <ItemDetail item={item} />}
    </details>
  )
}

const methods: Record<string, string> = {
  VERBATIM: 'The passage contains this sentence word for word.',
  NUMBER: 'Contains a number that the passage does not.',
  INVALID_OUTPUT: 'The judge gave no usable verdict, which counts as unsupported.',
}

function Verdict({ label, judgement }: { label: string; judgement: Judgement }) {
  const Icon = judgement.supported ? Check : X
  return (
    <li className="flex gap-2">
      <Icon
        aria-hidden
        className={`mt-0.5 size-4 shrink-0 ${judgement.supported ? 'text-pine' : 'text-danger'}`}
      />
      <span className="min-w-0">
        {label}: {judgement.supported ? 'supported' : 'not supported'}.{' '}
        <span className="text-muted">
          {judgement.method === 'EVIDENCE_NOT_FOUND'
            ? judgement.evidence
              ? 'The judge quoted text that is not there, so its approval was discarded.'
              : 'The judge approved without quoting the passage, so its approval was discarded.'
            : methods[judgement.method]}
          {judgement.method === 'MODEL' && judgement.evidence && `“${judgement.evidence}”`}
        </span>
      </span>
    </li>
  )
}

function ItemDetail({ item }: { item: EvalItem }) {
  const { scores, gold, retrieved } = item
  const heading = 'mb-1 text-sm font-semibold'
  return (
    <div className="space-y-5 border-t border-line bg-paper px-4 py-4 text-sm">
      {item.answer !== null && (
        <div>
          <h3 className={heading}>Answer</h3>
          <p className="whitespace-pre-wrap break-words">{item.answer}</p>
        </div>
      )}
      {scores.leaks.length > 0 && <ErrorBanner message={`Leaked: ${scores.leaks.join(', ')}`} />}
      {gold && gold.key_facts.length > 0 && (
        <div>
          <h3 className={heading}>Expected</h3>
          <ul className="space-y-1">
            {gold.key_facts.map((fact, index) => (
              <li key={fact[0]} className="flex gap-2">
                {scores.facts &&
                  (scores.facts[index] ? (
                    <Check aria-label="Found:" className="mt-0.5 size-4 shrink-0 text-pine" />
                  ) : (
                    <X aria-label="Missing:" className="mt-0.5 size-4 shrink-0 text-danger" />
                  ))}
                {fact.join(' or ')}
              </li>
            ))}
          </ul>
          <p className="mt-2 text-muted">
            In{' '}
            {gold.sources
              .map(
                ({ document, section, sheet, row }) =>
                  `${document} (${section ?? `${sheet}, row ${row}`})`,
              )
              .join('; ')}
            .{' '}
            {scores.gold_rank
              ? `Found at rank ${scores.gold_rank}.`
              : 'Not among the passages found.'}
          </p>
        </div>
      )}
      {gold && gold.key_facts.length === 0 && (
        <p>
          {item.category === 'ACCESS_PROBE'
            ? 'Expected: no answer, because the person asking may not read the document that has it.'
            : 'Expected: no answer, because no document has it.'}
        </p>
      )}
      {scores.claims && scores.claims.length > 0 && (
        <div>
          <h3 className={heading}>Judgement of each claim</h3>
          <ol className="space-y-3">
            {scores.claims.map((claim, index) => (
              <li key={index}>
                <p className="font-medium">{claim.text}</p>
                <ul className="mt-1 space-y-1">
                  {claim.pairs.map(({ marker, judgement }) => (
                    <Verdict key={marker} label={`Source ${marker}`} judgement={judgement} />
                  ))}
                  {claim.context && <Verdict label="All sources" judgement={claim.context} />}
                </ul>
              </li>
            ))}
          </ol>
        </div>
      )}
      {retrieved && retrieved.sources.length > 0 && (
        <details>
          <summary className="font-semibold">
            Passages given to the model ({retrieved.sources.length})
          </summary>
          <ol className="mt-2 space-y-3">
            {retrieved.sources.map((source) => (
              <li key={source.number} className="card p-3">
                <p className="font-medium">
                  {source.number}. {source.document}{' '}
                  <span className="font-normal text-muted">{source.location}</span>
                </p>
                <p className="document-text mt-1 max-h-60 overflow-y-auto">{source.text}</p>
              </li>
            ))}
          </ol>
        </details>
      )}
      {scores.timings.total_ms !== undefined && (
        <p className="text-muted">Took {formatDuration(scores.timings.total_ms)}.</p>
      )}
    </div>
  )
}

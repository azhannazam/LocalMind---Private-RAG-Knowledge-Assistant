import { CircleCheck, TriangleAlert } from 'lucide-react'
import { useId, useState } from 'react'
import { formatCount } from '../lib/format'
import { available, formatLatency, formatMetric, metricInfo } from '../lib/metrics'
import type { EvalRun, JudgeValidation, Metrics } from '../types/admin'

export function MetricTiles({ metrics }: { metrics: Metrics }) {
  const { latency_ms: latency } = metrics
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-line bg-surface sm:grid-cols-3 lg:grid-cols-4">
      <Tile
        label="Access leaks"
        value={String(metrics.leakage)}
        meaning="Questions where content of a forbidden document appeared anywhere. Must be 0"
        icon={metrics.leakage === 0 ? 'good' : 'bad'}
      />
      {available(metrics).map((info) => (
        <Tile
          key={info.key}
          label={info.label}
          value={formatMetric(info, metrics[info.key])}
          meaning={`${info.meaning}.${info.lowerIsBetter ? ' Lower is better' : ''}`}
        />
      ))}
      <Tile
        label="Search time"
        value={formatLatency(latency.retrieval_ms?.median)}
        meaning={`Median. 9 of 10 within ${formatLatency(latency.retrieval_ms?.p90)}`}
      />
      {latency.total_ms && (
        <Tile
          label="Time to answer"
          value={formatLatency(latency.total_ms.median)}
          meaning={`Median. 9 of 10 within ${formatLatency(latency.total_ms.p90)}. When the model answered, the first word came after ${formatLatency(latency.first_token_ms?.median)}`}
        />
      )}
    </dl>
  )
}

function Tile({
  label,
  value,
  meaning,
  icon,
}: {
  label: string
  value: string
  meaning: string
  icon?: 'good' | 'bad'
}) {
  return (
    <div className="p-4 shadow-[0_0_0_1px_var(--line)]">
      <dt className="text-sm font-medium">{label}</dt>
      <dd className="mt-1 flex items-center gap-2 text-2xl font-semibold tracking-tight">
        {value}
        {icon === 'good' && <CircleCheck aria-label="as required" className="size-5 text-pine" />}
        {icon === 'bad' && (
          <TriangleAlert aria-label="not acceptable" className="size-5 text-danger" />
        )}
      </dd>
      <dd className="mt-1 text-sm leading-snug text-muted">{meaning}</dd>
    </div>
  )
}

/** One measure at a time, one bar per run. The scale always starts at 0 and ends at the maximum. */
export function RunChart({ runs }: { runs: (EvalRun & { metrics: Metrics })[] }) {
  const [key, setKey] = useState('hit_rate')
  const id = useId()
  const measured = metricInfo.filter((info) => runs.some((run) => run.metrics[info.key] != null))
  const info = measured.find((metric) => metric.key === key) ?? measured[0]
  if (!info) return null
  const rows = runs.filter((run) => run.metrics[info.key] != null).toReversed()
  return (
    <section aria-labelledby={`${id}-title`} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={`${id}-title`} className="text-lg font-semibold">
          Comparison of runs
        </h2>
        <label className="flex items-center gap-2 text-sm">
          <span>Measure</span>
          <select
            value={info.key}
            onChange={(event) => setKey(event.target.value)}
            className="field min-h-10 w-auto"
          >
            {measured.map((metric) => (
              <option key={metric.key} value={metric.key}>
                {metric.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <figure className="card space-y-4 p-4 sm:p-5">
        <table className="w-full text-sm">
          <caption className="sr-only">{info.label} per run</caption>
          <thead className="sr-only">
            <tr>
              <th scope="col">Run</th>
              <th scope="col">{info.label}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((run) => {
              const value = run.metrics[info.key] as number
              const text = formatMetric(info, value)
              return (
                <tr
                  key={run.id}
                  title={`${run.name}: ${text}`}
                  className="grid grid-cols-1 gap-x-4 rounded px-1 py-1.5 hover:bg-sunken sm:grid-cols-[14rem_1fr]"
                >
                  <th scope="row" className="truncate text-left font-normal">
                    {run.name}
                  </th>
                  <td className="flex items-center gap-3">
                    <span aria-hidden className="h-3.5 flex-1 border-l border-line">
                      <span
                        className="block h-full rounded-r bg-pine"
                        style={{ width: `${value * 100}%` }}
                      />
                    </span>
                    <span className="w-14 text-right font-medium tabular-nums">{text}</span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        <figcaption className="text-sm text-muted">
          {info.meaning}. {info.lowerIsBetter ? 'Lower is better.' : 'Higher is better.'} Each run
          has {formatCount(rows[0]?.metrics.questions ?? 0, 'question')}, so a difference of one or
          two answers says little.
        </figcaption>
      </figure>
    </section>
  )
}

export function RunSummary({ run }: { run: EvalRun }) {
  if (run.status === 'RUNNING')
    return (
      <span className="flex items-center gap-3 text-sm">
        <progress
          aria-label={`Progress of ${run.name}`}
          value={run.done}
          max={run.question_count}
          className="h-2 w-28 accent-(--pine)"
        />
        {run.done} of {run.question_count}
      </span>
    )
  if (run.status === 'FAILED' || !run.metrics)
    return <span className="text-sm text-danger">Failed</span>
  const { metrics } = run
  const shown = metricInfo.filter(({ key }) =>
    run.mode === 'full'
      ? ['correctness', 'hallucination_rate'].includes(key)
      : ['hit_rate', 'mrr'].includes(key),
  )
  return (
    <span className="flex flex-wrap gap-x-4 text-sm tabular-nums">
      {shown.map((info) => (
        <span key={info.key}>
          <span className="text-muted">{info.label}</span> {formatMetric(info, metrics[info.key])}
        </span>
      ))}
      {metrics.leakage > 0 && <span className="font-medium text-danger">Leaks found</span>}
    </span>
  )
}

/** The judge is a small local model. How far to trust it belongs next to its numbers. */
export function JudgeNote({ validation }: { validation: JudgeValidation }) {
  if (!validation.labels)
    return (
      <p className="text-sm text-muted">
        Faithfulness, hallucination rate and citation precision come from a local judge model. Its
        judgements have not been compared with a second opinion yet.
      </p>
    )
  return (
    <p className="text-sm text-muted">
      Faithfulness, hallucination rate and citation precision come from a local judge model. This
      was checked on the run “{validation.run}” with the judge {validation.judge_model}: in{' '}
      {validation.labels} judgements, drawn about equally from accepted and rejected claims, it
      agreed with a second opinion {((validation.accuracy ?? 0) * 100).toFixed(1)}% of the time
      {validation.kappa === null
        ? ''
        : ` (Cohen’s kappa ${validation.kappa.toFixed(2)}, where 1 is full agreement and 0 is chance)`}
      .{' '}
      {validation.accuracy_whole_run !== null &&
        `Over all judgements of that run, this means about ${(validation.accuracy_whole_run * 100).toFixed(1)}%. `}
      It wrongly accepted {validation.judge_supported_person_not} and wrongly rejected{' '}
      {validation.person_supported_judge_not}. Second opinion by {validation.labelled_by.join(', ')}
      .
    </p>
  )
}

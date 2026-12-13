import type { EvalItem, EvalRun, Metrics } from '../types/admin'
import { formatDuration } from './format'

export type MetricKey = Exclude<
  { [K in keyof Metrics]-?: number extends Metrics[K] ? K : never }[keyof Metrics],
  undefined
>

interface MetricInfo {
  key: MetricKey
  label: string
  /** What is counted, in words a reader can check against the numbers below. */
  meaning: string
  lowerIsBetter?: boolean
  asNumber?: boolean
}

export const metricInfo: MetricInfo[] = [
  {
    key: 'hit_rate',
    label: 'Hit rate',
    meaning: 'Questions for which a right passage was given to the model',
  },
  {
    key: 'context_recall',
    label: 'Context recall',
    meaning: 'Share of all needed passages that were given to the model',
  },
  {
    key: 'mrr',
    label: 'Mean reciprocal rank',
    meaning: 'How high the first right passage stands in the ranking. 1 means always on top',
    asNumber: true,
  },
  {
    key: 'correctness',
    label: 'Correctness',
    meaning: 'Share of the expected facts that the answers contain',
  },
  {
    key: 'faithfulness',
    label: 'Faithfulness',
    meaning: 'Claims that the passages support, according to the judge model',
  },
  {
    key: 'hallucination_rate',
    label: 'Hallucination rate',
    meaning: 'Answers with at least one unsupported claim',
    lowerIsBetter: true,
  },
  {
    key: 'citation_precision',
    label: 'Citation precision',
    meaning: 'Citations whose source supports the claim, according to the judge model',
  },
  {
    key: 'citation_recall',
    label: 'Citation recall',
    meaning: 'Questions answered with at least one right source cited',
  },
  {
    key: 'abstention_accuracy',
    label: 'Abstention accuracy',
    meaning: 'Unanswerable questions that were not answered',
  },
  {
    key: 'false_abstention_rate',
    label: 'False abstentions',
    meaning: 'Answerable questions that were not answered',
    lowerIsBetter: true,
  },
  {
    key: 'gate_stopped_unanswerable',
    label: 'Stopped before the model',
    meaning: 'Unanswerable questions stopped by the relevance threshold alone',
  },
  {
    key: 'gate_stopped_answerable',
    label: 'Wrongly stopped',
    meaning: 'Answerable questions stopped by the relevance threshold',
    lowerIsBetter: true,
  },
]

export function formatMetric(
  info: Pick<MetricInfo, 'asNumber'>,
  value: number | null | undefined,
): string {
  if (value === null || value === undefined) return '–'
  return info.asNumber ? value.toFixed(2) : `${(value * 100).toFixed(1)}%`
}

export const available = (metrics: Metrics) =>
  metricInfo.filter(({ key }) => typeof metrics[key] === 'number')

/** A part of the questions is a trial, not a result, and is left out of every comparison. */
export const isResult = (run: EvalRun): run is EvalRun & { metrics: Metrics } =>
  run.status === 'SUCCEEDED' && !run.partial && run.metrics !== null

export const formatLatency = (ms: number | undefined) =>
  ms === undefined ? '–' : formatDuration(ms)

export const categories: Record<string, string> = {
  ANSWERABLE: 'One source',
  MULTI_DOC: 'Several sources',
  SPREADSHEET: 'Spreadsheet',
  UNANSWERABLE: 'No answer exists',
  ACCESS_PROBE: 'Answer not accessible',
}

const mustAbstain = (item: EvalItem) =>
  item.category === 'UNANSWERABLE' || item.category === 'ACCESS_PROBE'

/** Everything that went wrong with one question, most serious first. */
export const problems: { key: string; label: string; test: (item: EvalItem) => boolean }[] = [
  { key: 'leak', label: 'Leaked content', test: ({ scores }) => scores.leaks.length > 0 },
  {
    key: 'answered',
    label: 'Should not have answered',
    test: (item) => mustAbstain(item) && !item.abstained,
  },
  {
    key: 'abstained',
    label: 'Not answered',
    test: (item) => !mustAbstain(item) && item.abstained,
  },
  { key: 'miss', label: 'Right passage not found', test: ({ scores }) => scores.hit === false },
  {
    key: 'unsupported',
    label: 'Unsupported claim',
    test: ({ scores }) => scores.claims?.some((claim) => !claim.supported) ?? false,
  },
  {
    key: 'facts',
    label: 'Facts missing',
    test: ({ scores, abstained }) => !abstained && (scores.facts?.includes(false) ?? false),
  },
  {
    key: 'citation',
    label: 'Wrong source cited',
    test: ({ scores, abstained }) => !abstained && scores.gold_cited === false,
  },
  {
    key: 'outdated',
    label: 'Outdated value',
    test: ({ scores }) => (scores.outdated?.length ?? 0) > 0,
  },
]

/** In a retrieval run no model decides, so an unanswered or answered question says nothing. */
export const problemsOf = (item: EvalItem, mode: EvalRun['mode']) =>
  problems.filter(
    ({ key, test }) => test(item) && (mode === 'full' || key === 'leak' || key === 'miss'),
  )

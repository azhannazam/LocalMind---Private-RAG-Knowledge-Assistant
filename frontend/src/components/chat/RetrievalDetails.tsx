import { errorMessage } from '../../api/client'
import { useRetrieval } from '../../hooks/useConversations'
import { formatDuration } from '../../lib/format'
import type { Message } from '../../types/chat'
import { ErrorBanner, Spinner } from '../ui'

const number = (value: number | null, digits = 2) => (value === null ? '–' : value.toFixed(digits))

/** Every passage that was considered, with its scores (FR-QA-12). */
export function RetrievalDetails({ message }: { message: Message }) {
  const { data, error, isPending, refetch } = useRetrieval(message.id, true)
  if (isPending) return <Spinner label="Loading details" />
  if (error) return <ErrorBanner message={errorMessage(error)} onRetry={() => void refetch()} />
  const timings = [
    ['Search', message.timings?.retrieval_ms],
    ['First word', message.timings?.first_token_ms],
    ['Total', message.timings?.total_ms],
  ] as const
  return (
    <div className="mt-2 space-y-3 rounded-lg border border-line p-3 text-sm">
      <dl className="flex flex-wrap gap-x-6 gap-y-1">
        <div>
          <dt className="inline text-muted">Searched for: </dt>
          <dd className="inline">{data.standalone_question ?? '–'}</dd>
        </div>
        {timings.map(
          ([label, value]) =>
            value != null && (
              <div key={label}>
                <dt className="inline text-muted">{label}: </dt>
                <dd className="inline tabular-nums">{formatDuration(value)}</dd>
              </div>
            ),
        )}
        <div>
          <dt className="inline text-muted">Model: </dt>
          <dd className="inline">{data.model_name}</dd>
        </div>
      </dl>
      {data.results.length === 0 ? (
        <p className="text-muted">No passages were found.</p>
      ) : (
        // Focusable, so the table can be scrolled with the keyboard.
        <div
          className="overflow-x-auto"
          role="region"
          aria-label="Passages considered"
          // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
        >
          <table className="w-full min-w-[34rem] text-left tabular-nums">
            <thead className="text-muted">
              <tr>
                {['Rank', 'Passage', 'Similarity', 'Keyword rank', 'Combined score', 'Source'].map(
                  (heading) => (
                    <th key={heading} scope="col" className="py-1 pr-3 font-medium">
                      {heading}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {data.results.map((row) => (
                <tr
                  key={row.final_rank}
                  className={`border-t border-line align-top ${row.used_in_context ? '' : 'text-muted'}`}
                >
                  <td className="py-1.5 pr-3">{row.final_rank}</td>
                  <td className="py-1.5 pr-3">
                    {row.available ? (
                      <>
                        {row.document_title}
                        <span className="block text-muted">{row.location_label}</span>
                      </>
                    ) : (
                      'Unavailable'
                    )}
                  </td>
                  <td className="py-1.5 pr-3">{number(row.vector_similarity)}</td>
                  <td className="py-1.5 pr-3">{row.keyword_rank ?? '–'}</td>
                  <td className="py-1.5 pr-3">{number(row.rerank_score ?? row.rrf_score, 4)}</td>
                  <td className="py-1.5">{row.source_number ?? 'Not used'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

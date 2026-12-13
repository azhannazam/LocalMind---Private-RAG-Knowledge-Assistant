import { useId, useState } from 'react'
import { errorMessage } from '../../api/client'
import { useSaveSettings, useSettings } from '../../hooks/useAdmin'
import type { Settings, SettingsReply, SettingValue } from '../../types/admin'
import { useToast } from '../Toast'
import { Button, ErrorBanner, Spinner } from '../ui'

interface Field {
  key: string
  label: string
  hint: string
  step?: number
  options?: string[]
  model?: boolean
}

export const groups: { title: string; note?: string; fields: Field[] }[] = [
  {
    title: 'Models',
    note: 'All models run locally in Ollama.',
    fields: [
      { key: 'llm_model', label: 'Answer model', hint: 'Writes the answers.', model: true },
      {
        key: 'embedding_model',
        label: 'Embedding model',
        hint: 'After a change the index has to be rebuilt. Search uses the old one until then.',
        model: true,
      },
      {
        key: 'answer_prompt',
        label: 'Prompt version',
        hint: 'The instructions given to the answer model.',
        options: ['answer_v3', 'answer_v4', 'answer_v5'],
      },
    ],
  },
  {
    title: 'Search',
    fields: [
      { key: 'context_top_k', label: 'Passages per answer', hint: 'At most this many are read.' },
      {
        key: 'context_token_budget',
        label: 'Token limit of all passages',
        hint: 'More text takes longer to read.',
      },
      {
        key: 'retrieval_vector_k',
        label: 'Candidates by meaning',
        hint: 'Found by comparing vectors.',
      },
      {
        key: 'retrieval_keyword_k',
        label: 'Candidates by keyword',
        hint: 'Found by words and codes. 0 turns keyword search off.',
      },
      {
        key: 'rrf_k',
        label: 'Rank fusion constant',
        hint: 'Higher values even out the two lists.',
      },
      {
        key: 'min_vector_similarity',
        label: 'Relevance threshold',
        hint: 'Below it LocalMind says that it found nothing. Depends on the embedding model.',
        step: 0.01,
      },
      {
        key: 'rerank_enabled',
        label: 'Re-rank candidates',
        hint: 'Needs the optional re-ranker model. Without it the normal order is used.',
      },
    ],
  },
  {
    title: 'Answers',
    fields: [
      {
        key: 'support_threshold',
        label: 'Support threshold',
        hint: 'Cited sentences below it are marked as weakly supported.',
        step: 0.01,
      },
      {
        key: 'history_turns',
        label: 'Earlier questions considered',
        hint: 'For follow-up questions in a conversation.',
      },
    ],
  },
  {
    title: 'Passages',
    note: 'Applies to new uploads. Existing documents follow when you read all files again under Index.',
    fields: [
      { key: 'chunk_target_tokens', label: 'Target size in tokens', hint: 'Usual passage length.' },
      { key: 'chunk_max_tokens', label: 'Largest size in tokens', hint: 'Never exceeded.' },
      {
        key: 'chunk_overlap_tokens',
        label: 'Overlap in tokens',
        hint: 'Text repeated between neighbouring passages.',
      },
      {
        key: 'sheet_rows_per_chunk',
        label: 'Spreadsheet rows per passage',
        hint: 'The column names are repeated in each.',
      },
    ],
  },
  {
    title: 'Uploads and deletion',
    fields: [
      { key: 'max_upload_mb', label: 'Largest file in MB', hint: 'Per uploaded file.' },
      {
        key: 'scrub_titles_on_delete',
        label: 'Remove titles of deleted documents from old answers',
        hint: 'Quotes are always removed.',
      },
    ],
  },
]

export function SettingsPanel() {
  const query = useSettings()
  if (query.isPending) return <Spinner label="Loading settings" />
  if (query.error)
    return <ErrorBanner message={errorMessage(query.error)} onRetry={() => void query.refetch()} />
  return <SettingsForm reply={query.data} />
}

function SettingsForm({ reply }: { reply: SettingsReply }) {
  const { settings, defaults, installed_models: models } = reply
  const [draft, setDraft] = useState<Record<string, string | boolean>>({})
  const save = useSaveSettings()
  const toast = useToast()
  const listId = useId()
  const changes = Object.fromEntries(
    Object.entries(draft)
      .map(([key, value]): [string, SettingValue] => [
        key,
        typeof settings[key] === 'number' ? Number(value) : value,
      ])
      .filter(([key, value]) => value !== settings[key]),
  ) as Settings
  const changed = Object.keys(changes).length
  const invalid = Object.entries(draft).some(
    ([key, value]) => typeof settings[key] === 'number' && String(value).trim() === '',
  )

  return (
    <form
      aria-label="Settings"
      className="space-y-6"
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate(changes, {
          onSuccess: () => {
            setDraft({})
            toast('Settings saved')
          },
        })
      }}
    >
      <datalist id={listId}>
        {models.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
      {groups.map((group) => (
        <fieldset key={group.title} className="card p-4 sm:p-5">
          <legend className="float-left mb-1 w-full text-lg font-semibold">{group.title}</legend>
          {group.note && <p className="clear-both mb-3 text-sm text-muted">{group.note}</p>}
          <div className="clear-both grid gap-x-6 gap-y-5 pt-2 sm:grid-cols-2">
            {group.fields.map((field) => (
              <SettingField
                key={field.key}
                field={field}
                value={draft[field.key] ?? settings[field.key] ?? ''}
                standard={defaults[field.key] ?? ''}
                models={models}
                listId={listId}
                onChange={(value) => setDraft((current) => ({ ...current, [field.key]: value }))}
              />
            ))}
          </div>
        </fieldset>
      ))}
      <div className="sticky bottom-0 -mx-4 space-y-3 border-t border-line bg-paper px-4 py-3 sm:mx-0 sm:px-0">
        {save.error && <ErrorBanner message={errorMessage(save.error)} />}
        <div className="flex flex-wrap items-center justify-end gap-2">
          <p aria-live="polite" className="mr-auto text-sm text-muted">
            {changed === 0
              ? 'No unsaved changes'
              : `${changed} unsaved ${changed === 1 ? 'change' : 'changes'}`}
          </p>
          <Button disabled={!changed} onClick={() => setDraft({})}>
            Discard
          </Button>
          <Button
            type="submit"
            variant="primary"
            disabled={!changed || invalid}
            busy={save.isPending}
          >
            Save settings
          </Button>
        </div>
      </div>
    </form>
  )
}

function SettingField({
  field,
  value,
  standard,
  models,
  listId,
  onChange,
}: {
  field: Field
  value: SettingValue
  standard: SettingValue
  models: string[]
  listId: string
  onChange: (value: string | boolean) => void
}) {
  const id = useId()
  const described = { id, 'aria-describedby': `${id}-hint` }
  const missing =
    field.model &&
    models.length > 0 &&
    !models.some((name) => name === value || name === `${String(value)}:latest`)
  const hint = (
    <p id={`${id}-hint`} className="text-sm text-muted">
      {field.hint}
      {String(value) !== String(standard) && ` Default: ${String(standard)}.`}
      {missing && (
        <span className="block text-warn">
          Not installed. Run <code>ollama pull {String(value)}</code> first.
        </span>
      )}
    </p>
  )
  if (typeof standard === 'boolean')
    return (
      <div className="space-y-1">
        <label className="flex items-start gap-3 text-sm font-medium">
          <input
            type="checkbox"
            checked={Boolean(value)}
            onChange={(event) => onChange(event.target.checked)}
            className="mt-0.5 size-4 shrink-0 accent-(--pine)"
            {...described}
          />
          {field.label}
        </label>
        {hint}
      </div>
    )
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium">
        {field.label}
      </label>
      {field.options ? (
        <select
          value={String(value)}
          onChange={(event) => onChange(event.target.value)}
          className="field min-h-10"
          {...described}
        >
          {field.options.map((option) => (
            <option key={option}>{option}</option>
          ))}
        </select>
      ) : (
        <input
          type={typeof standard === 'number' ? 'number' : 'text'}
          step={field.step ?? 1}
          list={field.model ? listId : undefined}
          value={String(value)}
          onChange={(event) => onChange(event.target.value)}
          className="field min-h-10"
          {...described}
        />
      )}
      {hint}
    </div>
  )
}

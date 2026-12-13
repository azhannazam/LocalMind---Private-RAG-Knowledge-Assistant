import type { FileType, Role, User } from '.'

export interface AdminUser extends User {
  is_active: boolean
  created_at: string
  last_login_at: string | null
}

export interface UserChanges {
  display_name?: string
  password?: string
  role?: Role
  is_active?: boolean
}

export type SettingValue = string | number | boolean
export type Settings = Record<string, SettingValue>

export interface SettingsReply {
  settings: Settings
  defaults: Settings
  installed_models: string[]
}

export interface Repair {
  orphan_vectors: number
  missing_vectors: number
  documents: number
  checked_at: string
}

export interface IndexStatus {
  state: 'OK' | 'INCONSISTENT' | 'REINDEX_REQUIRED' | 'REINDEXING'
  embedding_model: string
  configured_embedding_model: string
  dimension: number | null
  chunking_version: string
  chunks: number
  vectors: number
  orphan_vectors: number
  missing_vectors: number
  consistent: boolean
  checked_at: string
  repairs_waiting: number
  last_repair: Repair | null
  job: { status: string; progress: number; error_code: string | null } | null
  documents_by_status: Record<string, number>
  attention: {
    id: number
    owner: string
    file_type: FileType
    status: string
    error_code: string | null
    missing_vectors: number
  }[]
}

export interface AuditEntry {
  id: number
  occurred_at: string
  actor: string | null
  action: string
  entity_type: string
  entity_id: number | null
  detail: Record<string, unknown> | null
}

// --- evaluation ---

export interface Quality {
  questions: number
  hit_rate: number | null
  context_recall: number | null
  mrr: number | null
  correctness?: number | null
  fully_correct?: number | null
  faithfulness?: number | null
  hallucination_rate?: number | null
  citation_precision?: number | null
  citation_recall?: number | null
  claims?: number
  answered?: number
  citation_pairs?: number
}

export interface Latency {
  median: number
  p90: number
  count: number
}

export interface Metrics extends Quality {
  abstention_accuracy?: number | null
  false_abstention_rate?: number | null
  gate_stopped_unanswerable?: number | null
  gate_stopped_answerable?: number | null
  leakage: number
  outdated_answers?: number
  judgements?: Record<string, number>
  latency_ms: Partial<Record<'retrieval_ms' | 'first_token_ms' | 'total_ms', Latency>>
  by_category: Record<string, Quality & { abstained: number | null }>
}

export interface EvalRun {
  id: number
  name: string
  mode: 'full' | 'retrieval'
  status: 'RUNNING' | 'SUCCEEDED' | 'FAILED'
  partial: boolean
  dataset: string
  dataset_version: string
  llm_model: string
  embedding_model: string
  judge_model: string | null
  prompt_version: string
  judge_prompt: string | null
  chunking_version: string
  git_commit: string | null
  code_version: string | null
  hardware: string | null
  settings: Settings
  overrides: Settings
  question_count: number
  done: number
  metrics: Metrics | null
  error: string | null
  started_at: string
  finished_at: string | null
}

export interface JudgeValidation {
  labels: number
  accuracy: number | null
  accuracy_whole_run: number | null
  kappa: number | null
  labelled_by: string[]
  run: string | null
  judge_model: string | null
  judge_supported_person_not: number
  person_supported_judge_not: number
}

export interface Judgement {
  supported: boolean
  evidence: string | null
  method: string
}

export interface EvalItem {
  question_key: string
  category: string
  question: string
  answer: string | null
  abstained: boolean
  retrieved: {
    ranking: {
      document: string
      location: string
      vector_rank: number | null
      keyword_rank: number | null
    }[]
    sources: { number: number; document: string; location: string; text: string }[]
  } | null
  gold: {
    asking_user: string
    sources: { document: string; section?: string; sheet?: string; row?: number }[]
    key_facts: string[][]
    forbidden_facts: { text: string; reason: string }[]
  } | null
  scores: {
    hit?: boolean
    gold_rank?: number | null
    facts?: boolean[]
    correctness?: number
    outdated?: string[]
    gold_cited?: boolean
    leaks: string[]
    abstain_reason: string | null
    timings: Record<string, number>
    claims?: {
      text: string
      cited: number[]
      supported: boolean
      pairs: { marker: number; judgement: Judgement }[]
      context: Judgement | null
      runtime_verdict: string
    }[]
  }
}

export interface EvalRunDetail extends EvalRun {
  items: EvalItem[]
}

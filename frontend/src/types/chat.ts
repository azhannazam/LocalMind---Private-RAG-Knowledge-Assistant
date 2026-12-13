import type { Chunk, FileType } from '.'

export type MessageStatus = 'COMPLETE' | 'STREAMING' | 'ABSTAINED' | 'FAILED' | 'CANCELLED'
export type AbstainReason = 'NO_DOCUMENTS' | 'NO_RELEVANT_CONTEXT' | 'MODEL_ABSTAINED'

/** A numbered passage the answer is based on. */
export interface Citation {
  marker: number
  available: boolean
  document_title: string
  document_id: number | null
  chunk_id: number | null
  location_label: string | null
  snippet: string | null
  support_score: number | null
}

export interface Grounding {
  score: number
  sentences: number
  uncited: number
  weak: number
}

export interface Feedback {
  rating: number
  comment: string | null
}

export interface Message {
  id: number
  role: 'user' | 'assistant'
  content: string
  status: MessageStatus
  abstain_reason: AbstainReason | null
  error_code: string | null
  standalone_question: string | null
  model_name: string | null
  citations: Citation[]
  grounding: Grounding | null
  timings: {
    retrieval_ms: number | null
    first_token_ms: number | null
    total_ms: number | null
  } | null
  feedback: Feedback | null
  created_at: string
}

export interface Conversation {
  id: number
  title: string
  created_at: string
  updated_at: string
}

export interface Scope {
  document_ids: number[]
  documents: { id: number; title: string }[]
}

export interface ConversationDetail extends Conversation {
  scope: Scope | null
  messages: Message[]
}

export interface RetrievedChunk {
  final_rank: number | null
  available: boolean
  used_in_context: boolean
  source_number: number | null
  chunk_id: number | null
  document_id: number | null
  document_title: string | null
  location_label: string | null
  vector_rank: number | null
  vector_similarity: number | null
  keyword_rank: number | null
  rrf_score: number | null
  rerank_score: number | null
}

export interface RetrievalDetails {
  standalone_question: string | null
  retrieval_ms: number | null
  model_name: string | null
  prompt_version: string | null
  config: Record<string, number | boolean>
  results: RetrievedChunk[]
}

export interface ChunkContext {
  document_id: number
  document_title: string
  file_type: FileType
  chunk: Chunk
  previous: Chunk | null
  next: Chunk | null
}

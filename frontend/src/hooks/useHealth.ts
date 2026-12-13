import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'

interface ModelState {
  name: string
  present: boolean
  /** The command that gets the model, when it is missing. */
  hint?: string
}

export interface Health {
  ollama: 'ok' | 'unavailable'
  llm_model: ModelState
  embedding_model: ModelState
  max_upload_mb: number
}

/** Asks more often while something is wrong, so a notice goes away soon after it is fixed. */
export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: ({ signal }) => api<Health>('/health', { signal }),
    refetchInterval: ({ state }) => (problem(state.data) ? 5_000 : 30_000),
  })
}

export function problem(health?: Health): 'ollama' | ModelState | null {
  if (!health) return null
  if (health.ollama !== 'ok') return 'ollama'
  return [health.llm_model, health.embedding_model].find((model) => !model.present) ?? null
}

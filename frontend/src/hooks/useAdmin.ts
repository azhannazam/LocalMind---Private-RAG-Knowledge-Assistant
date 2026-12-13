import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type { Page } from '../types'
import type {
  AdminUser,
  AuditEntry,
  EvalRun,
  EvalRunDetail,
  IndexStatus,
  JudgeValidation,
  Repair,
  Settings,
  SettingsReply,
  UserChanges,
} from '../types/admin'

const WORKING_POLL_MS = 3000

export function useUsers() {
  return useQuery({
    queryKey: ['admin', 'users'],
    queryFn: ({ signal }) => api<AdminUser[]>('/users', { signal }),
  })
}

export function useUserActions() {
  const client = useQueryClient()
  const onSuccess = () =>
    Promise.all(
      [['admin', 'users'], ['directory'], ['me']].map((queryKey) =>
        client.invalidateQueries({ queryKey }),
      ),
    )
  return {
    create: useMutation({
      mutationFn: (body: Record<string, string>) =>
        api<AdminUser>('/users', { method: 'POST', body }),
      onSuccess,
    }),
    update: useMutation({
      mutationFn: ({ id, ...body }: UserChanges & { id: number }) =>
        api<AdminUser>(`/users/${id}`, { method: 'PATCH', body }),
      onSuccess,
    }),
  }
}

export function useSettings() {
  return useQuery({
    queryKey: ['admin', 'settings'],
    queryFn: ({ signal }) => api<SettingsReply>('/settings', { signal }),
  })
}

export function useSaveSettings() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: Settings) => api<SettingsReply>('/settings', { method: 'PUT', body }),
    onSuccess: (reply) => {
      client.setQueryData(['admin', 'settings'], reply)
      return client.invalidateQueries({ queryKey: ['admin', 'index'] })
    },
  })
}

export function useIndexStatus(enabled = true) {
  return useQuery({
    queryKey: ['admin', 'index'],
    enabled,
    staleTime: 60_000,
    queryFn: ({ signal }) => api<IndexStatus>('/admin/index/status', { signal }),
    refetchInterval: ({ state: { data } }) =>
      data && (data.state === 'REINDEXING' || data.repairs_waiting > 0) ? WORKING_POLL_MS : false,
  })
}

export function useIndexActions() {
  const client = useQueryClient()
  const onSettled = () => client.invalidateQueries({ queryKey: ['admin', 'index'] })
  return {
    reconcile: useMutation({
      mutationFn: () => api<Repair>('/admin/index/reconcile', { method: 'POST' }),
      onSettled,
    }),
    reindex: useMutation({
      mutationFn: (rechunk: boolean) =>
        api<IndexStatus>('/admin/index/reindex', { method: 'POST', body: { rechunk } }),
      onSettled,
    }),
    reingest: useMutation({
      mutationFn: (id: number) => api(`/documents/${id}/reingest`, { method: 'POST' }),
      onSettled,
    }),
    remove: useMutation({
      mutationFn: (id: number) => api(`/documents/${id}`, { method: 'DELETE' }),
      onSettled,
    }),
  }
}

export function useAuditLog(page: number, action: string) {
  const params = new URLSearchParams({ page: String(page), page_size: '25' })
  if (action) params.set('action', action)
  return useQuery({
    queryKey: ['admin', 'audit', page, action],
    placeholderData: keepPreviousData,
    queryFn: ({ signal }) => api<Page<AuditEntry>>(`/audit?${params}`, { signal }),
  })
}

export function useAuditCheck() {
  return useMutation({
    mutationFn: () => api<{ entries: number; intact: boolean }>('/audit/check'),
  })
}

// --- evaluation ---

export function useEvalRuns() {
  return useQuery({
    queryKey: ['evaluation', 'list'],
    queryFn: ({ signal }) =>
      api<{ runs: EvalRun[]; judge_validation: JudgeValidation }>('/evaluation/runs', { signal }),
    refetchInterval: ({ state: { data } }) =>
      data?.runs.some((run) => run.status === 'RUNNING') ? WORKING_POLL_MS : false,
  })
}

export function useEvalRun(id: number) {
  return useQuery({
    queryKey: ['evaluation', 'run', id],
    queryFn: ({ signal }) => api<EvalRunDetail>(`/evaluation/runs/${id}`, { signal }),
    refetchInterval: ({ state: { data } }) => (data?.status === 'RUNNING' ? 10_000 : false),
  })
}

export function useStartEvaluation() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: { name: string; mode: string; overrides: Settings }) =>
      api<EvalRun>('/evaluation/runs', { method: 'POST', body }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['evaluation'] }),
  })
}

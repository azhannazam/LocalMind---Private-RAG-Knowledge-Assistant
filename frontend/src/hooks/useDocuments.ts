import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../api/client'
import type {
  Chunk,
  DirectoryPerson,
  LibraryDocument,
  Page,
  UploadResult,
  Visibility,
} from '../types'

export interface DocumentFilters {
  q: string
  file_type: string
  status: string
  owner: string
  sort: string
  page: number
}

export const emptyFilters: DocumentFilters = {
  q: '',
  file_type: '',
  status: '',
  owner: '',
  sort: '-created_at',
  page: 1,
}

export function useDocuments(filters: DocumentFilters) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, String(value))
  return useQuery({
    queryKey: ['documents', 'list', filters],
    placeholderData: keepPreviousData,
    queryFn: ({ signal }) => api<Page<LibraryDocument>>(`/documents?${params}`, { signal }),
  })
}

export function useUpload() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async ({ files, visibility }: { files: File[]; visibility: Visibility }) => {
      const body = new FormData()
      for (const file of files) body.append('files', file)
      body.append('visibility', visibility)
      try {
        return await api<UploadResult>('/documents', { method: 'POST', body })
      } catch (error) {
        // When every file was refused, the per-file reasons are in the error details.
        if (error instanceof ApiError && error.details.length)
          return { accepted: [], rejected: error.details as UploadResult['rejected'] }
        throw error
      }
    },
    onSettled: () => client.invalidateQueries({ queryKey: ['documents'] }),
  })
}

export function useDocument(id: number) {
  return useQuery({
    queryKey: ['documents', 'detail', id],
    queryFn: ({ signal }) => api<LibraryDocument>(`/documents/${id}`, { signal }),
  })
}

export function useChunks(id: number, page: number) {
  return useQuery({
    queryKey: ['documents', 'chunks', id, page],
    placeholderData: keepPreviousData,
    queryFn: ({ signal }) =>
      api<Page<Chunk>>(`/documents/${id}/chunks?page=${page}&page_size=20`, { signal }),
  })
}

/** Everyone a document can be shared with. */
export function useDirectory() {
  return useQuery({
    queryKey: ['directory'],
    queryFn: ({ signal }) => api<DirectoryPerson[]>('/users/directory', { signal }),
  })
}

export function useDocumentActions(id: number) {
  const client = useQueryClient()
  const path = `/documents/${id}`
  const onSuccess = () => client.invalidateQueries({ queryKey: ['documents'] })
  return {
    rename: useMutation({
      mutationFn: (title: string) => api(path, { method: 'PATCH', body: { title } }),
      onSuccess,
    }),
    share: useMutation({
      mutationFn: (body: { visibility: Visibility; user_ids: number[] }) =>
        api(`${path}/sharing`, { method: 'PUT', body }),
      onSuccess,
    }),
    reingest: useMutation({
      mutationFn: () => api(`${path}/reingest`, { method: 'POST' }),
      onSuccess,
    }),
    replace: useMutation({
      mutationFn: (file: File) => {
        const body = new FormData()
        body.append('file', file)
        return api(`${path}/replace`, { method: 'POST', body })
      },
      onSuccess,
    }),
    remove: useMutation({
      mutationFn: () => api(path, { method: 'DELETE' }),
      onSuccess: () => {
        client.removeQueries({ queryKey: ['documents', 'detail', id] })
        return client.invalidateQueries({ queryKey: ['documents', 'list'] })
      },
    }),
  }
}

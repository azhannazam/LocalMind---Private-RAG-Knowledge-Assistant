import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { api } from '../api/client'
import type { LibraryDocument, Page } from '../types'
import type {
  ChunkContext,
  Conversation,
  ConversationDetail,
  Feedback,
  RetrievalDetails,
} from '../types/chat'

const PAGE_SIZE = 30

export function useConversations() {
  return useInfiniteQuery({
    queryKey: ['conversations'],
    initialPageParam: 1,
    queryFn: ({ pageParam, signal }) =>
      api<Page<Conversation>>(`/conversations?page=${pageParam}&page_size=${PAGE_SIZE}`, {
        signal,
      }),
    getNextPageParam: (last) =>
      last.page * last.page_size < last.total ? last.page + 1 : undefined,
  })
}

export function useConversation(id: number | null) {
  return useQuery({
    queryKey: ['conversation', id],
    enabled: id !== null,
    queryFn: ({ signal }) => api<ConversationDetail>(`/conversations/${id}`, { signal }),
    // An answer is being written, perhaps for another tab: look again until it is done.
    refetchInterval: ({ state }) =>
      state.data?.messages.some((message) => message.status === 'STREAMING') ? 3000 : false,
  })
}

const scopeBody = (ids: number[] | null) => (ids === null ? null : { document_ids: ids })

export const createConversation = (documentIds: number[] | null) =>
  api<ConversationDetail>('/conversations', {
    method: 'POST',
    body: { scope: scopeBody(documentIds) },
  })

export function useConversationActions(id: number) {
  const client = useQueryClient()
  const store = (detail: ConversationDetail) => {
    client.setQueryData(['conversation', id], detail)
    return client.invalidateQueries({ queryKey: ['conversations'] })
  }
  const patch = (body: unknown) =>
    api<ConversationDetail>(`/conversations/${id}`, { method: 'PATCH', body })
  return {
    rename: useMutation({ mutationFn: (title: string) => patch({ title }), onSuccess: store }),
    setScope: useMutation({
      mutationFn: (ids: number[] | null) => patch({ scope: scopeBody(ids) }),
      onSuccess: store,
    }),
    remove: useMutation({
      mutationFn: () => api(`/conversations/${id}`, { method: 'DELETE' }),
      onSuccess: () => {
        client.removeQueries({ queryKey: ['conversation', id] })
        return client.invalidateQueries({ queryKey: ['conversations'] })
      },
    }),
  }
}

export function useFeedback(conversationId: number, messageId: number) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (feedback: { rating: number | null; comment?: string | null }) =>
      api<Feedback | null>(`/messages/${messageId}/feedback`, { method: 'PUT', body: feedback }),
    onSuccess: (feedback) =>
      client.setQueryData<ConversationDetail>(
        ['conversation', conversationId],
        (current) =>
          current && {
            ...current,
            messages: current.messages.map((m) => (m.id === messageId ? { ...m, feedback } : m)),
          },
      ),
  })
}

export function useRetrieval(messageId: number, enabled: boolean) {
  return useQuery({
    queryKey: ['retrieval', messageId],
    enabled,
    queryFn: ({ signal }) => api<RetrievalDetails>(`/messages/${messageId}/retrieval`, { signal }),
  })
}

export function useChunk(id: number | null) {
  return useQuery({
    queryKey: ['chunk', id],
    enabled: id !== null,
    staleTime: 0, // access may have been revoked since the last look
    queryFn: ({ signal }) => api<ChunkContext>(`/chunks/${id}`, { signal }),
  })
}

export function useReadyDocuments(search = '', pageSize = 100) {
  const params = new URLSearchParams({ status: 'READY', page_size: String(pageSize) })
  if (search) params.set('q', search)
  return useQuery({
    queryKey: ['documents', 'ready', search, pageSize],
    placeholderData: keepPreviousData,
    queryFn: ({ signal }) => api<Page<LibraryDocument>>(`/documents?${params}`, { signal }),
  })
}

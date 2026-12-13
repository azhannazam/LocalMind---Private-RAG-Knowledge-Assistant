import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import type { LibraryDocument, Page } from '../types'

export function applyDocumentUpdate(client: QueryClient, updated: LibraryDocument) {
  client.setQueriesData<Page<LibraryDocument>>(
    { queryKey: ['documents', 'list'] },
    (page) =>
      page && {
        ...page,
        items: page.items.map((item) => (item.id === updated.id ? updated : item)),
      },
  )
  // The stream never carries the owner's sharing list, so keep the one already loaded.
  client.setQueryData<LibraryDocument>(
    ['documents', 'detail', updated.id],
    (current) => current && { ...updated, shared_with: current.shared_with },
  )
}

const CHECK_MS = 5_000
/** The server sends something at least every 5 seconds. */
const SILENCE_MS = 20_000

/** Answers on screen must not keep showing passages of a document that is gone or was revoked. */
function recheckSources(client: QueryClient) {
  for (const key of ['conversation', 'chunk', 'retrieval'])
    void client.invalidateQueries({ queryKey: [key] })
}

/** Keeps every cached document in step with the server while the app is open. */
export function useDocumentEvents() {
  const client = useQueryClient()
  useEffect(() => {
    if (typeof EventSource === 'undefined') return
    let connectedBefore = false
    let heard = Date.now()
    let source: EventSource

    const connect = () => {
      source = new EventSource('/api/v1/documents/events')
      heard = Date.now()
      const on = (type: string, handle: (event: MessageEvent<string>) => void) =>
        source.addEventListener(type, (event) => {
          heard = Date.now()
          handle(event as MessageEvent<string>)
        })
      on('ping', () => undefined)
      on('connected', () => {
        // Anything may have changed while the connection was down.
        if (connectedBefore) {
          void client.invalidateQueries({ queryKey: ['documents'] })
          recheckSources(client)
        }
        connectedBefore = true
      })
      on('document.updated', (event) => {
        const updated = JSON.parse(event.data) as LibraryDocument
        const known = client
          .getQueriesData<Page<LibraryDocument>>({ queryKey: ['documents', 'list'] })
          .some(([, page]) => page?.items.some((item) => item.id === updated.id))
        const before = client.getQueryData<LibraryDocument>(['documents', 'detail', updated.id])
        applyDocumentUpdate(client, updated)
        // The owner may have changed the sharing in another window.
        if (
          updated.is_owner &&
          (updated.visibility === 'SHARED' || before?.visibility !== updated.visibility)
        )
          void client.invalidateQueries({ queryKey: ['documents', 'detail', updated.id] })
        if (!known) void client.invalidateQueries({ queryKey: ['documents', 'list'] })
        // Passages change when a file is replaced, when it is ready and when ingestion fails.
        if (['QUEUED', 'READY', 'FAILED'].includes(updated.status))
          void client.invalidateQueries({ queryKey: ['documents', 'chunks', updated.id] })
      })
      on('document.removed', (event) => {
        const { id } = JSON.parse(event.data) as { id: number }
        void client.invalidateQueries({ queryKey: ['documents', 'list'] })
        void client.resetQueries({ queryKey: ['documents', 'detail', id] })
        client.removeQueries({ queryKey: ['documents', 'chunks', id] })
        recheckSources(client)
      })
      source.addEventListener('error', () => {
        // The browser reconnects by itself unless the server refuses, e.g. because the session ended.
        if (source.readyState === EventSource.CLOSED)
          void client.invalidateQueries({ queryKey: ['me'] })
      })
    }

    connect()
    // A proxy can hold a dead connection open, and a phone can sleep: silence means reconnect.
    const watch = window.setInterval(() => {
      if (Date.now() - heard < SILENCE_MS) return
      source.close()
      connect()
    }, CHECK_MS)
    return () => {
      window.clearInterval(watch)
      source.close()
    }
  }, [client])
}

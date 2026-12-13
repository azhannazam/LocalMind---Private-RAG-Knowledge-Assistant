import { CircleAlert, CircleCheck, X } from 'lucide-react'
import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from 'react'

type Tone = 'success' | 'error'
interface ToastItem {
  id: number
  tone: Tone
  text: string
}

const ToastContext = createContext<(text: string, tone?: Tone) => void>(() => undefined)

export const useToast = () => useContext(ToastContext)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([])
  const nextId = useRef(0)
  const dismiss = useCallback(
    (id: number) => setItems((current) => current.filter((item) => item.id !== id)),
    [],
  )
  const push = useCallback(
    (text: string, tone: Tone = 'success') => {
      const id = ++nextId.current
      setItems((current) => [...current.slice(-2), { id, tone, text }])
      window.setTimeout(() => dismiss(id), tone === 'error' ? 8000 : 4000)
    },
    [dismiss],
  )
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-4 bottom-24 z-50 flex flex-col items-center gap-2 sm:bottom-6"
      >
        {items.map(({ id, tone, text }) => (
          <div
            key={id}
            className="pointer-events-auto flex max-w-md items-center gap-2.5 rounded-lg bg-ink px-4 py-2.5 text-sm text-paper shadow-lg"
          >
            {tone === 'error' ? (
              <CircleAlert aria-label="Error:" className="size-4 shrink-0" />
            ) : (
              <CircleCheck aria-hidden className="size-4 shrink-0" />
            )}
            <span>{text}</span>
            <button
              type="button"
              aria-label="Dismiss"
              onClick={() => dismiss(id)}
              className="-mr-2 grid size-9 place-items-center"
            >
              <X aria-hidden className="size-3.5" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

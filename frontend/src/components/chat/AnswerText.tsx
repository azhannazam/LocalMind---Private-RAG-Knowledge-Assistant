import { createContext, memo, useContext, useMemo, type ReactNode } from 'react'
import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Citation } from '../../types/chat'
import { CitationChip } from './CitationChip'

const CITE = '#cite-'

interface Node {
  type: string
  value?: string
  url?: string
  children?: Node[]
}

/** `[2]` in running text becomes a link that is rendered as a citation chip. Code stays as it is. */
function citationLinks() {
  const split = (value: string): Node[] =>
    value
      .replace(/(\S) (?=\[\d{1,3}\])/g, '$1\u00a0') // a chip does not start a line by itself
      .split(/\[(\d{1,3})\]/)
      .map((part, index) =>
        index % 2
          ? { type: 'link', url: CITE + part, children: [{ type: 'text', value: part }] }
          : { type: 'text', value: part },
      )
      .filter((node) => node.value !== '')
  const visit = (node: Node) => {
    node.children = node.children?.flatMap((child) => {
      visit(child)
      return child.type === 'text' ? split(child.value ?? '') : [child]
    })
  }
  return visit
}

interface Processor {
  data: () => { micromarkExtensions?: unknown[] }
}

/** A line such as `[1]: Handbook` is not a link definition here; it would swallow every `[1]`. */
function noDefinitions(this: unknown) {
  const data = (this as Processor).data()
  ;(data.micromarkExtensions ??= []).push({ disable: { null: ['definition'] } })
}

interface Sources {
  citations: Citation[]
  onOpen: (citation: Citation) => void
}
const SourcesContext = createContext<Sources>({ citations: [], onOpen: () => undefined })

function Link({ href, children }: { href?: string; children?: ReactNode }) {
  const { citations, onOpen } = useContext(SourcesContext)
  if (!href?.startsWith(CITE)) return <>{children}</>
  const marker = Number(href.slice(CITE.length))
  const citation = citations.find((c) => c.marker === marker)
  return citation ? <CitationChip citation={citation} onOpen={onOpen} /> : null
}

// Defined once: new component functions on every render would replace the chips and lose the focus.
const components: Components = {
  a: Link,
  img: ({ alt }) => <>{alt}</>,
  h1: ({ children }) => <h3>{children}</h3>,
  h2: ({ children }) => <h3>{children}</h3>,
  table: ({ children }) => (
    <div className="overflow-x-auto">
      <table>{children}</table>
    </div>
  ),
}
const plugins = [remarkGfm, noDefinitions, citationLinks]

/** Model output as Markdown. Raw HTML, images and outside links are never rendered. */
export const AnswerText = memo(function AnswerText({
  text,
  citations,
  onOpen,
}: Sources & { text: string }) {
  const sources = useMemo(() => ({ citations, onOpen }), [citations, onOpen])
  return (
    <div className="answer">
      <SourcesContext value={sources}>
        <Markdown skipHtml remarkPlugins={plugins} components={components}>
          {text}
        </Markdown>
      </SourcesContext>
    </div>
  )
})

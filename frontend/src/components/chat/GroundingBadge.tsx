import { CircleCheck, CircleHelp, TriangleAlert, type LucideIcon } from 'lucide-react'
import { formatCount } from '../../lib/format'
import type { Grounding } from '../../types/chat'

/** How well the answer is backed by its sources, in words as well as colour. */
export function GroundingBadge({ grounding }: { grounding: Grounding | null }) {
  if (!grounding || !grounding.sentences) return null
  const { sentences, uncited, weak } = grounding
  const badges: [string, string, string, LucideIcon][] = []
  if (uncited)
    badges.push([
      'Uncited statements',
      `${uncited} of ${formatCount(sentences, 'statement')} without a source`,
      'bg-warn-soft text-warn',
      TriangleAlert,
    ])
  if (weak)
    badges.push([
      'Check sources',
      `${weak} of ${formatCount(sentences, 'statement')} weakly supported`,
      'bg-warn-soft text-warn',
      CircleHelp,
    ])
  if (!badges.length)
    badges.push([
      'Grounded',
      sentences === 1
        ? 'the statement is backed by its source'
        : `all ${sentences} statements are backed by their sources`,
      'bg-pine-soft text-pine-strong',
      CircleCheck,
    ])
  return (
    <ul className="mt-3 flex flex-wrap gap-2 text-sm">
      {badges.map(([label, detail, tone, Icon]) => (
        <li key={label} className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1 ${tone}`}>
          <Icon aria-hidden className="size-4 shrink-0" />
          <span>
            <strong className="font-semibold">{label}</strong>, {detail}
          </span>
        </li>
      ))}
    </ul>
  )
}

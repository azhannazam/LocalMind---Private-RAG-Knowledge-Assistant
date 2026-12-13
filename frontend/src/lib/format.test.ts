import { expect, it } from 'vitest'
import { formatDuration } from './format'

it.each([
  [420, '420 ms'],
  [1500, '1.5 s'],
  [59_970, '1 min 0 s'],
  [119_700, '2 min 0 s'],
  [122_000, '2 min 2 s'],
])('formats %i ms as %s', (ms, text) => expect(formatDuration(ms)).toBe(text))

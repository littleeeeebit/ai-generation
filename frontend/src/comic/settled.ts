// Written without JSX so node --test can render it (npm test strips types, not JSX).
import { createElement as h } from 'react'
import { settledLine, type CraftChange } from './doc.ts'

/** What settle_craft changed in the panel script, a line per change; a notice that blocks nothing. */
export function SettledNotices({ changes }: { changes: readonly CraftChange[] }) {
  if (changes.length === 0) return null
  return h('section', { 'aria-label': '작법에 맞춰 바꾼 곳', className: 'flex flex-col gap-1' },
    h('span', { className: 'text-xs font-medium text-muted-foreground' }, '작법에 맞춰 바꾼 곳'),
    h('ul', { className: 'space-y-0.5 text-xs break-words text-foreground' },
      changes.map((c, k) => h('li', { key: k }, settledLine(c)))))
}

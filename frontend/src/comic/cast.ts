import type { components } from '../api/schema'

export type CastSlot = components['schemas']['Slot']
export type CastGroups = components['schemas']['Groups']
export const GROUPS = { hair: '머리', eyes: '눈', outfit: '옷', body: '몸·기타' } as const
export const emptyGroups = (): CastGroups => ({ hair: '', eyes: '', outfit: '', body: '' })
export const groupTags = (groups: CastGroups) => Object.keys(GROUPS).map((k) => (groups[k as keyof CastGroups] ?? '').trim()).filter(Boolean).join(', ')
export const castActive = (slot: CastSlot) => [...(slot.candidates ?? []), ...(slot.redraws ?? [])].some((c) => c.status === 'queued' || c.status === 'running')
export const castLeads = (cast: CastSlot[] | null | undefined, legacy: number[] = []) => cast == null ? legacy : cast.flatMap((s) => s.sheet_id == null ? [] : [s.sheet_id])

/** Keep every appearance tag; unclassified traits remain editable in body/other. */
export function appearanceGroups(tags: string): CastGroups {
  const groups: Record<keyof typeof GROUPS, string[]> = { hair: [], eyes: [], outfit: [], body: [] }
  for (const tag of tags.split(',').map((t) => t.trim()).filter(Boolean)) {
    const words = tag.replaceAll('_', ' ')
    const key = /\b(hair|bangs|braid|braids|ponytail|twintails|ahoge|bob cut|sidelocks)\b/i.test(words) ? 'hair'
      : /\b(eyes|eye|pupils|eyelashes|heterochromia)\b/i.test(words) ? 'eyes'
      : /\b(shirt|jacket|coat|hoodie|sweater|cardigan|pants|skirt|dress|uniform|boots|shoes|socks|tie|bow|belt|gloves|hat|necklace|jewelry|earrings|collar|sleeves|shorts|swimsuit|serafuku|apron|kimono|armwear|legwear|vest|blazer|cape)\b/i.test(words) ? 'outfit' : 'body'
    groups[key].push(tag)
  }
  return Object.fromEntries(Object.entries(groups).map(([k, v]) => [k, v.join(', ')])) as CastGroups
}

import { useQuery } from '@tanstack/react-query'
import { Plus, UserRound, X } from 'lucide-react'
import { Popover } from 'radix-ui'
import { useState } from 'react'
import { charactersQuery, MAX_CHARACTERS, posterUrl, type Character } from './api'
import { Input } from './components/ui/input'

/** A sheet's face: its first reference, or a placeholder. */
export function CharacterThumb({ character, className }: { character?: Character; className: string }) {
  const first = character?.references[0]
  return first !== undefined ? (
    <img src={posterUrl(first)} alt="" className={`${className} bg-muted object-cover`} />
  ) : (
    <span className={`${className} grid place-items-center bg-muted text-muted-foreground`}><UserRound className="size-3" /></span>
  )
}

/** The request's characters, in order: their tags join the prompt, their LoRAs the request's, at
 *  run time. Added from a searchable list of the sheets. */
export function CharacterChips({ value, onChange, max = MAX_CHARACTERS }: { value: number[]; onChange: (ids: number[]) => void; max?: number }) {
  const { data: all = [] } = useQuery(charactersQuery)
  const byId = new Map(all.map((c) => [c.id, c]))
  return (
    <ul className="flex flex-wrap items-center gap-2" aria-label="Characters">
      {value.map((id) => {
        const c = byId.get(id)
        const name = c?.name ?? `deleted #${id}`
        return (
          <li key={id} title={c?.tags} className={`flex h-7 items-center rounded-[6px] border pl-1 text-xs font-medium ${c ? '' : 'text-destructive'}`}>
            <CharacterThumb character={c} className="mr-1.5 size-5 rounded-[3px]" />
            <span className="max-w-40 truncate">{name}</span>
            <button
              type="button"
              aria-label={`Remove ${name}`}
              className="grid h-7 w-7 place-items-center text-muted-foreground hover:text-foreground"
              onClick={() => onChange(value.filter((v) => v !== id))}
            >
              <X className="size-3.5" />
            </button>
          </li>
        )
      })}
      {value.length < max && (
        <li><AddCharacter characters={all.filter((c) => !value.includes(c.id))} onPick={(id) => onChange([...value, id])} /></li>
      )}
    </ul>
  )
}

function AddCharacter({ characters, onPick }: { characters: Character[]; onPick: (id: number) => void }) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const needle = q.toLowerCase()
  const shown = characters.filter((c) => c.name.toLowerCase().includes(needle) || c.tags.toLowerCase().includes(needle))
  return (
    <Popover.Root open={open} onOpenChange={(o) => { setOpen(o); setQ('') }}>
      <Popover.Trigger asChild>
        <button type="button" className="flex h-7 items-center gap-1 rounded-[6px] border border-dashed px-2 text-xs font-medium text-muted-foreground hover:text-foreground">
          <Plus className="size-3.5" />
          Character
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content side="top" align="start" sideOffset={6} className="z-50 w-80 rounded-[10px] border bg-popover p-2 text-popover-foreground shadow-lg">
          <Input
            autoFocus
            aria-label="Search characters"
            placeholder="Search by name or tag"
            value={q}
            className="mb-2 h-8 text-sm"
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && shown[0]) { e.preventDefault(); onPick(shown[0].id); setOpen(false) } }}
          />
          <ul className="max-h-72 overflow-y-auto">
            {shown.length === 0 && (
              <li className="px-2 py-1.5 text-xs text-muted-foreground">
                {characters.length === 0 && !q ? 'No characters yet: "Make character" in an image\'s drawer, or the Characters screen.' : 'No character matches.'}
              </li>
            )}
            {shown.map((c) => (
              <li key={c.id}>
                <button
                  type="button"
                  className="flex w-full items-center gap-2 rounded-[6px] px-2 py-1.5 text-left text-sm hover:bg-muted"
                  onClick={() => { onPick(c.id); setOpen(false) }}
                >
                  <CharacterThumb character={c} className="size-6 shrink-0 rounded-[4px]" />
                  <span className="truncate">{c.name}</span>
                  {c.warnings.length > 0 && <span className="ml-auto shrink-0 text-xs font-medium text-destructive">{c.warnings.length} missing</span>}
                </button>
              </li>
            ))}
          </ul>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

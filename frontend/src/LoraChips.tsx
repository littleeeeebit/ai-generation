import { useQuery } from '@tanstack/react-query'
import { Plus, Star, X } from 'lucide-react'
import { Popover } from 'radix-ui'
import { useState } from 'react'
import { loraLabel, lorasQuery, MAX_H3_LORAS, MAX_LORAS, MAX_WAN_LORAS, pickable, wanKind, type H3LoraRef, type Lora, type LoraRef, type WanLoraRef } from './api'
import { Input } from './components/ui/input'

const SUGGESTIONS = 12

export function LoraChips(props: {
  value: LoraRef[]
  prompt: string
  onChange: (loras: LoraRef[]) => void
  onPrompt: (prompt: string) => void
}) {
  const { value, prompt, onChange, onPrompt } = props
  const { data: loras = [] } = useQuery(lorasQuery)
  const byName = new Map(loras.map((l) => [l.name, l]))
  const set = (i: number, patch: Partial<LoraRef>) => onChange(value.map((r, j) => (j === i ? { ...r, ...patch } : r)))

  // Trigger words first, then training tags; anything already in the prompt is left out.
  const inPrompt = new Set(prompt.split(',').map((t) => t.trim().toLowerCase()))
  const suggestions = [...new Set(value.flatMap((r) => {
    const l = byName.get(r.name)
    return l ? [...l.trigger_words, ...l.top_tags] : []
  }))].filter((t) => !inPrompt.has(t.toLowerCase())).slice(0, SUGGESTIONS)

  return (
    // In the bar's chip row: the suggestions take a row of their own at its end.
    <>
      <ul className="flex flex-wrap items-center gap-2">
        {value.map((r, i) => (
          <li key={r.name} className="flex min-h-7 items-center gap-1 rounded-[6px] border pl-2 text-xs font-medium">
            <span className="min-w-0 wrap-anywhere" title={r.name}>{loraLabel(r.name)}</span>
            <Strength label={`${loraLabel(r.name)} 모델 강도`} short="M" value={r.strength_model ?? 1} onChange={(v) => set(i, { strength_model: v })} />
            <Strength label={`${loraLabel(r.name)} 텍스트 인코더 강도`} short="TE" value={r.strength_te ?? 1} onChange={(v) => set(i, { strength_te: v })} />
            <button
              type="button"
              aria-label={`${loraLabel(r.name)} 빼기`}
              className="grid h-7 w-7 place-items-center text-muted-foreground hover:text-foreground"
              onClick={() => onChange(value.filter((_, j) => j !== i))}
            >
              <X className="size-3.5" />
            </button>
          </li>
        ))}
        {value.length < MAX_LORAS && (
          <li>
            <AddLora
              loras={pickable(loras).filter((l) => l.family === 'anima' && !value.some((r) => r.name === l.name))}
              badge={(l) => (l.blocks === 40 ? '2.9B' : '기본')}
              onPick={(name) => onChange([...value, { name }])}
            />
          </li>
        )}
      </ul>
      {suggestions.length > 0 && (
        <ul className="order-last flex basis-full flex-wrap gap-1" aria-label="태그 제안">
          {suggestions.map((t) => (
            <li key={t}>
              <button
                type="button"
                className="h-6 rounded-[6px] bg-muted px-2 text-xs font-medium text-muted-foreground hover:text-foreground"
                onClick={() => onPrompt(prompt.trim() ? `${prompt.trim().replace(/,$/, '')}, ${t}` : t)}
              >
                + {t}
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

/** A small number field inside a chip. */
export function Strength({ label, short, value, onChange, min = -4, max = 4 }: {
  label: string
  short: string
  value: number
  onChange: (v: number) => void
  min?: number
  max?: number
}) {
  const [typed, setText] = useState(String(value))
  // Keep what is being typed ("0.", "-") unless the value changed from outside (copied params).
  const n = parseFloat(typed)
  const text = Number.isNaN(n) || n === value ? typed : String(value)
  return (
    <label className="flex items-center gap-0.5 text-muted-foreground">
      {short}
      <input
        aria-label={label}
        type="number"
        min={min}
        max={max}
        step={0.05}
        value={text}
        className="h-6 w-12 rounded-[4px] bg-transparent px-1 text-xs text-foreground tabular-nums outline-none hover:bg-muted focus:bg-muted"
        onChange={(e) => {
          setText(e.target.value)
          const v = parseFloat(e.target.value)
          if (Number.isFinite(v)) onChange(v)
        }}
      />
    </label>
  )
}

/** i2v's LoRAs: one chip per pair with a strength for each expert it has a file for. */
export function WanLoraChips({ value, onChange }: { value: WanLoraRef[]; onChange: (loras: WanLoraRef[]) => void }) {
  const { data: loras = [] } = useQuery(lorasQuery)
  const wan = loras.filter((l) => l.family === 'wan')
  const kind = (name: string) => {
    const l = wan.find((o) => o.name === name)
    return l ? wanKind(l, wan) : { key: name, label: loraLabel(name), high: true, low: true, badge: '' }
  }
  const set = (i: number, patch: Partial<WanLoraRef>) => onChange(value.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  // One entry per pair, under the first of its files; none for a pair already chosen.
  const seen = new Set(value.map((r) => kind(r.name).key))
  const offer = pickable(wan).filter((l) => {
    const key = wanKind(l, wan).key
    return !seen.has(key) && Boolean(seen.add(key))
  })
  return (
    <ul className="flex flex-wrap items-center gap-2">
      {value.map((r, i) => {
        const k = kind(r.name)
        return (
          <li key={r.name} className="flex min-h-7 items-center gap-1 rounded-[6px] border pl-2 text-xs font-medium">
            <span className="min-w-0 wrap-anywhere" title={r.name}>{k.label}</span>
            {k.high && <Strength label={`${k.label} 고노이즈 강도`} short="H" value={r.strength_high ?? 1} onChange={(v) => set(i, { strength_high: v })} />}
            {k.low && <Strength label={`${k.label} 저노이즈 강도`} short="L" value={r.strength_low ?? 1} onChange={(v) => set(i, { strength_low: v })} />}
            <button
              type="button"
              aria-label={`${k.label} 빼기`}
              className="grid h-7 w-7 place-items-center text-muted-foreground hover:text-foreground"
              onClick={() => onChange(value.filter((_, j) => j !== i))}
            >
              <X className="size-3.5" />
            </button>
          </li>
        )
      })}
      {value.length < MAX_WAN_LORAS && (
        <li>
          <AddLora loras={offer} label={(l) => wanKind(l, wan).label} badge={(l) => wanKind(l, wan).badge} onPick={(name) => onChange([...value, { name }])} />
        </li>
      )}
    </ul>
  )
}

/** H3's LoRAs: one strength each. The turbo LoRA is the form's own switch, not a chip. */
export function H3LoraChips({ value, onChange }: { value: H3LoraRef[]; onChange: (loras: H3LoraRef[]) => void }) {
  const { data: loras = [] } = useQuery(lorasQuery)
  const set = (i: number, strength: number) => onChange(value.map((r, j) => (j === i ? { ...r, strength } : r)))
  return (
    <ul className="flex flex-wrap items-center gap-2">
      {value.map((r, i) => (
        <li key={r.name} className="flex min-h-7 items-center gap-1 rounded-[6px] border pl-2 text-xs font-medium">
          <span className="min-w-0 wrap-anywhere" title={r.name}>{loraLabel(r.name)}</span>
          <Strength label={`${loraLabel(r.name)} 강도`} short="강도" value={r.strength ?? 1} onChange={(v) => set(i, v)} />
          <button
            type="button"
            aria-label={`${loraLabel(r.name)} 빼기`}
            className="grid h-7 w-7 place-items-center text-muted-foreground hover:text-foreground"
            onClick={() => onChange(value.filter((_, j) => j !== i))}
          >
            <X className="size-3.5" />
          </button>
        </li>
      ))}
      {value.length < MAX_H3_LORAS && (
        <li>
          <AddLora
            loras={pickable(loras).filter((l) => l.family === 'h3' && !value.some((r) => r.name === l.name))}
            badge={() => 'H3'}
            onPick={(name) => onChange([...value, { name }])}
          />
        </li>
      )}
    </ul>
  )
}

function AddLora({ loras, onPick, badge, label = (l) => loraLabel(l.name) }: {
  loras: Lora[]
  onPick: (name: string) => void
  badge: (l: Lora) => string
  label?: (l: Lora) => string
}) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const shown = loras.filter((l) => label(l).toLowerCase().includes(q.toLowerCase()))
  return (
    <Popover.Root open={open} onOpenChange={(o) => { setOpen(o); setQ('') }}>
      <Popover.Trigger asChild>
        <button type="button" className="flex h-7 items-center gap-1 rounded-[6px] border border-dashed px-2 text-xs font-medium text-muted-foreground hover:text-foreground">
          <Plus className="size-3.5" />
          LoRA
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content side="top" align="start" sideOffset={6} className="z-50 w-80 rounded-[10px] border bg-popover p-2 text-popover-foreground shadow-lg">
          <Input
            autoFocus
            aria-label="LoRA 검색"
            placeholder="검색"
            value={q}
            className="mb-2 h-8 text-sm"
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && shown[0]) { e.preventDefault(); onPick(shown[0].name); setOpen(false) } }}
          />
          <ul className="max-h-72 overflow-y-auto">
            {shown.length === 0 && <li className="px-2 py-1.5 text-xs text-muted-foreground">맞는 LoRA 없음</li>}
            {shown.map((l) => (
              <li key={l.name}>
                <button
                  type="button"
                  className="flex w-full items-center gap-2 rounded-[6px] px-2 py-1.5 text-left text-sm hover:bg-muted"
                  onClick={() => { onPick(l.name); setOpen(false) }}
                >
                  {l.favourite ? <Star className="size-3.5 shrink-0 fill-current" /> : <span className="size-3.5 shrink-0" />}
                  <span className="min-w-0 wrap-anywhere">{label(l)}</span>
                  <span className="ml-auto shrink-0 text-xs text-muted-foreground">{badge(l)}</span>
                </button>
              </li>
            ))}
          </ul>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

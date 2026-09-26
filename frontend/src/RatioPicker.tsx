import { Shuffle } from 'lucide-react'
import { useState } from 'react'
import { Input } from './components/ui/input'

// Presentation only: the backend accepts any W:H and does the size math.
const PRESETS = ['1:1', '4:5', '5:4', '3:4', '4:3', '2:3', '3:2', '9:16', '16:9', '21:9']
const RATIO = /^[1-9]\d{0,3}:[1-9]\d{0,3}$/

/**
 * One ratio, or with "random" on, a pool the backend draws from per image. `ratios` is undefined
 * for parameters copied from a phase 1 image; `legacy` is then that image's W:H, shown as a
 * custom ratio until another is picked.
 */
export function RatioPicker(props: {
  ratios: string[] | undefined
  legacy: string | undefined
  megapixels: unknown
  onChange: (ratios: string[]) => void
  single?: boolean // one ratio only (a clip): no Random pool
}) {
  const { ratios, legacy, megapixels, onChange, single = false } = props
  const selected = ratios ?? (legacy ? [legacy] : ['1:1'])
  const [pool, setPool] = useState(selected.length > 1)
  const [custom, setCustom] = useState('')
  const shown = [...PRESETS, ...selected.filter((r) => !PRESETS.includes(r))]

  function pick(r: string) {
    if (!pool) return onChange([r])
    const next = selected.includes(r) ? selected.filter((x) => x !== r) : [...selected, r]
    if (next.length > 0) onChange(next)
  }

  function addCustom() {
    const r = custom.trim().replace(/\s/g, '')
    if (!RATIO.test(r)) return
    setCustom('')
    pick(r)
  }

  const mp = Number(megapixels)
  return (
    <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Aspect ratio">
      {shown.map((r) => (
        <button
          key={r}
          type="button"
          aria-pressed={selected.includes(r)}
          className="h-7 rounded-[6px] border px-2 text-xs font-medium tabular-nums text-muted-foreground hover:text-foreground aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-primary-foreground"
          onClick={() => pick(r)}
        >
          {r}
        </button>
      ))}
      <Input
        aria-label="Custom ratio W:H"
        placeholder="W:H"
        value={custom}
        className="h-7 w-16 px-2 text-xs tabular-nums"
        onChange={(e) => setCustom(e.target.value)}
        onBlur={addCustom}
        onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addCustom() } }}
      />
      {!single && <button
        type="button"
        aria-pressed={pool}
        title="Random: draw a ratio from the selection for each image"
        className="flex h-7 items-center gap-1 rounded-[6px] px-2 text-xs font-medium text-muted-foreground hover:text-foreground aria-pressed:text-foreground"
        onClick={() => { if (pool) onChange([selected[0]]); setPool(!pool) }}
      >
        <Shuffle className="size-3.5" />
        Random
      </button>}
      <span className="pl-1 text-xs font-medium text-muted-foreground tabular-nums">
        ~{Number.isFinite(mp) && mp > 0 ? mp.toFixed(1) : '1.0'} MP
      </span>
    </div>
  )
}

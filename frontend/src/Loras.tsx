import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, Star } from 'lucide-react'
import { useState } from 'react'
import { fileUrl, loraLabel, lorasQuery, patchLora, pickable, type Lora, type LoraPatch } from './api'
import { Button } from './components/ui/button'
import { Input } from './components/ui/input'

/** Every file under loras_dir: usable Anima and Wan LoRAs as cards, the rest dimmed with the
 *  reason. `refuse` says why "Use" cannot add a file to the bar in its current mode. */
export function Loras({ onUse, refuse }: { onUse: (lora: Lora) => void; refuse: (lora: Lora) => string | null }) {
  const { data: loras = [], isSuccess } = useQuery(lorasQuery)
  const qc = useQueryClient()
  const patch = async (name: string, body: LoraPatch) => {
    await patchLora(name, body)
    qc.invalidateQueries({ queryKey: lorasQuery.queryKey })
  }
  const usable = pickable(loras)
  const other = loras.filter((l) => !l.selectable)

  if (isSuccess && loras.length === 0) {
    return (
      <p className="pt-24 text-center text-sm text-muted-foreground">
        No LoRAs found. Put .safetensors files in models/loras, or link it to ComfyUI's folder.
      </p>
    )
  }
  return (
    <div className="h-full space-y-6 overflow-y-auto px-4 pb-8">
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-3">
        {usable.map((l) => (
          <Card key={l.name} lora={l} refused={refuse(l)} onPatch={(b) => patch(l.name, b)} onUse={() => onUse(l)} />
        ))}
      </ul>
      {other.length > 0 && (
        <details className="group">
          <summary className="flex cursor-pointer list-none items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground">
            <ChevronRight className="size-3.5 group-open:rotate-90" />
            Not usable here ({other.length})
          </summary>
          <ul className="mt-2 space-y-1 opacity-60">
            {other.map((l) => (
              <li key={l.name} className="flex gap-3 text-sm">
                <span className="truncate">{l.name}</span>
                <span className="shrink-0 text-xs font-medium text-muted-foreground">{l.reason}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

function Card({ lora: l, refused, onPatch, onUse }: { lora: Lora; refused: string | null; onPatch: (b: LoraPatch) => void; onUse: () => void }) {
  const label = loraLabel(l.name)
  return (
    <li className="flex flex-col overflow-hidden rounded-[10px] border bg-card">
      <div className="aspect-square bg-muted">
        {l.preview_id != null ? (
          <img src={fileUrl(l.preview_id)} alt={`Preview of ${label}`} loading="lazy" className="size-full object-cover" />
        ) : (
          <div className="grid size-full place-items-center text-xs font-medium text-muted-foreground">No image yet</div>
        )}
      </div>
      <div className="flex flex-1 flex-col gap-2 p-3">
        <div className="flex items-start gap-2">
          <h3 className="min-w-0 flex-1 text-sm break-words">{label}</h3>
          <button
            type="button"
            aria-pressed={l.favourite}
            aria-label={`Favourite ${label}`}
            className="grid size-7 shrink-0 place-items-center text-muted-foreground hover:text-foreground aria-pressed:text-foreground"
            onClick={() => onPatch({ favourite: !l.favourite })}
          >
            <Star className={`size-4 ${l.favourite ? 'fill-current' : ''}`} />
          </button>
        </div>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs font-medium text-muted-foreground tabular-nums">
          <span className="rounded-[4px] bg-muted px-1.5 py-0.5 text-foreground">
            {l.family === 'wan' ? `Wan${l.expert ? ` · ${l.expert}` : ''}` : l.blocks === 40 ? '2.9B' : 'base → remapped'}
          </span>
          <span title="rank / alpha">r{l.rank ?? '?'} · α{l.alpha ?? '?'}</span>
          {l.has_te && <span title="Also trains the text encoder">TE</span>}
        </p>
        <TriggerWords value={l.trigger_words} onSave={(trigger_words) => onPatch({ trigger_words })} />
        {l.top_tags.length > 0 && (
          <p className="line-clamp-2 text-xs font-medium text-muted-foreground" title={l.top_tags.join(', ')}>{l.top_tags.join(', ')}</p>
        )}
        <Button size="sm" className="mt-auto text-sm" disabled={refused !== null} title={refused ?? undefined} onClick={onUse}>
          Use
        </Button>
      </div>
    </li>
  )
}

function TriggerWords({ value, onSave }: { value: string[]; onSave: (v: string[]) => void }) {
  const joined = value.join(', ')
  const [text, setText] = useState<string | null>(null) // null: not being edited
  const save = () => {
    if (text === null) return
    const words = text.split(',').map((w) => w.trim()).filter(Boolean)
    setText(null)
    if (words.join(', ') !== joined) onSave(words)
  }
  return (
    <Input
      aria-label="Trigger words"
      placeholder="Trigger words, comma separated"
      value={text ?? joined}
      className="h-8 text-sm"
      onChange={(e) => setText(e.target.value)}
      onBlur={save}
      onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }}
    />
  )
}

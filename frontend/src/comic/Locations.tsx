import { useQuery, useQueryClient } from '@tanstack/react-query'
import { MapPin, Plus } from 'lucide-react'
import { useState } from 'react'
import { api, errorText, locationsQuery, MAX_REFERENCES, posterUrl, type Location, type LoraRef } from '../api'
import { Field, References } from '../Characters'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../components/ui/sheet'
import { Textarea } from '../components/ui/textarea'
import { LoraChips } from '../LoraChips'

type Draft = { id?: number; name: string; tags: string; note: string; references: number[]; anima: LoraRef[] }
const EMPTY: Draft = { name: '', tags: '', note: '', references: [], anima: [] }

/** A location's face: its first reference, or a placeholder. */
export function LocationThumb({ location, className }: { location?: Location; className: string }) {
  const first = location?.references[0]
  return first !== undefined ? (
    <img src={posterUrl(first)} alt="" className={`${className} bg-muted object-cover`} />
  ) : (
    <span className={`${className} grid place-items-center bg-muted text-muted-foreground`}><MapPin className="size-3.5" /></span>
  )
}

/** Every location sheet as a card; a card opens its sheet in the editor. */
export function Locations() {
  const { data: locations = [], isSuccess } = useQuery(locationsQuery)
  const [editing, setEditing] = useState<Draft | null>(null)
  return (
    <div className="space-y-3">
      <Button size="sm" className="text-sm" onClick={() => setEditing(EMPTY)}><Plus />새 장소</Button>
      {isSuccess && locations.length === 0 ? (
        <p className="pt-24 text-center text-sm text-muted-foreground">장소 없음</p>
      ) : (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-3">
          {locations.map((l) => (
            <li key={l.id}>
              <button
                type="button"
                className="flex size-full flex-col overflow-hidden rounded-[10px] border bg-card text-left hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setEditing({ ...l, anima: (l.loras.anima ?? []) as LoraRef[] })}
              >
                <LocationThumb location={l} className="aspect-[4/3] w-full" />
                <span className="flex flex-1 flex-col gap-1 p-3">
                  <span className="text-sm break-words">{l.name}</span>
                  {l.tags && <span className="line-clamp-2 text-xs font-medium text-muted-foreground" title={l.tags}>{l.tags}</span>}
                  <span className="mt-auto text-xs font-medium text-muted-foreground tabular-nums">
                    Anima LoRA {(l.loras.anima ?? []).length} · 참고 그림 {l.references.length}
                  </span>
                  {l.warnings.length > 0 && (
                    <span className="text-xs font-medium break-words text-destructive">없음 {l.warnings.length}: {l.warnings.join(' · ')}</span>
                  )}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <Sheet open={editing !== null} onOpenChange={(open) => !open && setEditing(null)}>
        <SheetContent className="w-[420px] gap-0 overflow-y-auto sm:max-w-[420px]">
          {editing && (
            <Editor key={editing.id ?? 'new'} initial={editing} warnings={locations.find((l) => l.id === editing.id)?.warnings ?? []} onDone={() => setEditing(null)} />
          )}
        </SheetContent>
      </Sheet>
    </div>
  )
}

function Editor({ initial, warnings, onDone }: { initial: Draft; warnings: string[]; onDone: () => void }) {
  const qc = useQueryClient()
  const [d, setD] = useState(initial)
  const [error, setError] = useState<string | null>(null)
  const set = (patch: Partial<Draft>) => setD((v) => ({ ...v, ...patch }))
  async function save() {
    setError(null)
    const body = { name: d.name, tags: d.tags, note: d.note, references: d.references, loras: { anima: d.anima } }
    const r = d.id === undefined
      ? await api.POST('/locations', { body })
      : await api.PATCH('/locations/{lid}', { params: { path: { lid: d.id } }, body })
    if (r.error) return setError(errorText((r.error as { detail?: unknown }).detail))
    qc.invalidateQueries({ queryKey: locationsQuery.queryKey })
    onDone()
  }
  async function remove() {
    await api.DELETE('/locations/{lid}', { params: { path: { lid: d.id! } } })
    qc.invalidateQueries({ queryKey: locationsQuery.queryKey })
    onDone()
  }
  return (
    <form noValidate onSubmit={(e) => { e.preventDefault(); void save() }}>
      <SheetHeader>
        <SheetTitle className="text-base font-semibold">{d.id === undefined ? '새 장소' : initial.name}</SheetTitle>
        <SheetDescription className="text-xs font-medium">
          에피소드는 복사본을 씀: 고친 내용은 그 에피소드에서 시트를 새로 고쳐야 들어감
        </SheetDescription>
      </SheetHeader>
      <div className="space-y-4 px-4 pb-4">
        <Field label="이름">
          <Input autoFocus aria-label="이름" value={d.name} className="h-8 text-sm" onChange={(e) => set({ name: e.target.value })} />
        </Field>
        <Field label="태그">
          <Textarea rows={3} aria-label="태그" value={d.tags} placeholder="cafe, indoors, wooden table, window, …" className="max-h-48 min-h-16 resize-none text-sm"
            onChange={(e) => set({ tags: e.target.value })} />
        </Field>
        <Field label={`참고 그림, 그리기에는 안 쓰임 (${d.references.length}/${MAX_REFERENCES}, 끌어서 순서 변경)`}>
          <References value={d.references} onChange={(references) => set({ references })} />
        </Field>
        <Field label="Anima LoRA">
          <LoraChips value={d.anima} prompt={d.tags} onChange={(anima) => set({ anima })} onPrompt={(tags) => set({ tags })} />
        </Field>
        <Field label="메모">
          <Textarea rows={2} aria-label="메모" value={d.note} className="max-h-32 min-h-12 resize-none text-sm" onChange={(e) => set({ note: e.target.value })} />
        </Field>
        {warnings.length > 0 && (
          <ul className="space-y-1 text-xs font-medium text-destructive">{warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        )}
        {error && <p role="alert" className="text-xs font-medium text-destructive">{error}</p>}
        <div className="flex gap-2">
          <Button type="submit" className="flex-1" disabled={!d.name.trim()}>저장</Button>
          {d.id !== undefined && <Button type="button" variant="ghost" className="text-sm" onClick={() => void remove()}>삭제</Button>}
        </div>
      </div>
    </form>
  )
}

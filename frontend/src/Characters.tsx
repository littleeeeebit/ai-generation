import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, X } from 'lucide-react'
import { Popover } from 'radix-ui'
import { useState } from 'react'
import { api, awaitJob, charactersQuery, errorText, MAX_REFERENCES, posterUrl, type Character, type CharacterLoras, type H3LoraRef, type LoraRef, type WanLoraRef } from './api'
import { CharacterThumb } from './CharacterChips'
import { Button } from './components/ui/button'
import { Input } from './components/ui/input'
import { Textarea } from './components/ui/textarea'
import { H3LoraChips, LoraChips, WanLoraChips } from './LoraChips'
import { SidePanel } from './SidePanel'
import { useMounted } from './useMounted'

/** A sheet as the editor holds it; no id is a new one. */
type Draft = { id?: number; name: string; tags: string; note: string; references: number[]; loras: CharacterLoras }
const EMPTY: Draft = { name: '', tags: '', note: '', references: [], loras: {} }
const FAMILIES = [['anima', 'Anima'], ['wan', 'Wan'], ['h3', 'H3']] as const

/** Every character as a card; a card opens its sheet in the editor. */
export function Characters() {
  const { data: characters = [], isSuccess } = useQuery(charactersQuery)
  const [editing, setEditing] = useState<Draft | null>(null)
  // The cards fill the width; an open sheet docks at the right in its own column.
  return (
    <div className="flex h-full">
    <div className="min-w-0 flex-1 space-y-3 overflow-y-auto px-4 pb-8">
      <Button size="sm" className="text-sm" onClick={() => setEditing(EMPTY)}><Plus />새 캐릭터</Button>
      {isSuccess && characters.length === 0 ? (
        <p className="pt-24 text-center text-sm text-muted-foreground">캐릭터 없음</p>
      ) : (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-3">
          {characters.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                className="flex size-full flex-col overflow-hidden rounded-[10px] border bg-card text-left hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setEditing({ ...c, loras: c.loras as CharacterLoras })}
              >
                <CharacterThumb character={c} className="aspect-square w-full" />
                <span className="flex flex-1 flex-col gap-1 p-3">
                  <span className="text-sm break-words">{c.name}</span>
                  {c.tags && <span className="text-xs font-medium break-words text-muted-foreground" title={c.tags}>{c.tags}</span>}
                  <span className="mt-auto text-xs font-medium text-muted-foreground tabular-nums">
                    {[
                      ...FAMILIES.map(([k, label]) => [`${label} LoRA`, (c.loras[k] ?? []).length] as const),
                      ['참고 그림', c.references.length] as const,
                    ].filter(([, n]) => n > 0).map(([label, n]) => `${label} ${n}`).join(' · ')}
                  </span>
                  {c.warnings.length > 0 && (
                    <span className="text-xs font-medium break-all text-destructive" title={c.warnings.join('\n')}>
                      {c.warnings.length > 1 && `문제 ${c.warnings.length}개 · `}{c.warnings[0]}
                    </span>
                  )}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
      {editing && (
        <SidePanel title={editing.id === undefined ? '새 캐릭터' : editing.name} width="lg:w-[480px] xl:w-[720px]" onClose={() => setEditing(null)}>
          <Editor
            key={editing.id ?? 'new'}
            initial={editing}
            warnings={characters.find((c) => c.id === editing.id)?.warnings ?? []}
            onDone={() => setEditing(null)}
          />
        </SidePanel>
      )}
    </div>
  )
}

/** POST a new sheet or PATCH one; the error is the backend's message. */
async function saveCharacter(d: Draft): Promise<Character> {
  const body = { name: d.name, tags: d.tags, note: d.note, references: d.references, loras: d.loras }
  const r = d.id === undefined
    ? await api.POST('/characters', { body })
    : await api.PATCH('/characters/{id}', { params: { path: { id: d.id } }, body })
  if (r.error) throw new Error(errorText((r.error as { detail?: unknown }).detail))
  return r.data!
}

function Editor({ initial, warnings, onDone }: { initial: Draft; warnings: string[]; onDone: () => void }) {
  const qc = useQueryClient()
  const [d, setD] = useState(initial)
  const [error, setError] = useState<string | null>(null)
  const set = (patch: Partial<Draft>) => setD((v) => ({ ...v, ...patch }))
  const setLoras = (family: keyof CharacterLoras, v: unknown[]) => set({ loras: { ...d.loras, [family]: v } })
  const mounted = useMounted()
  async function save() {
    setError(null)
    try {
      await saveCharacter(d)
      qc.invalidateQueries({ queryKey: charactersQuery.queryKey })
      // The cards stay clickable while a save is out: a late answer must not close another sheet.
      if (mounted.current) onDone()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  async function remove() {
    await api.DELETE('/characters/{id}', { params: { path: { id: d.id! } } })
    qc.invalidateQueries({ queryKey: charactersQuery.queryKey })
    if (mounted.current) onDone()
  }
  return (
    // Two columns from 1280px: what the sheet says (name, tags, note) beside what it carries.
    <form noValidate onSubmit={(e) => { e.preventDefault(); void save() }}>
      <div className="space-y-4">
        <div className="grid gap-4 xl:grid-cols-2 xl:gap-x-6">
          <div className="space-y-4">
            <Field label="이름">
              <Input autoFocus aria-label="이름" value={d.name} className="h-8 text-sm" onChange={(e) => set({ name: e.target.value })} />
            </Field>
            <Field label="태그">
              <Textarea
                aria-label="태그"
                rows={5}
                value={d.tags}
                placeholder="aoi \(character\), blue hair, red eyes, school uniform, …"
                className="max-h-60 min-h-24 resize-y text-sm"
                onChange={(e) => set({ tags: e.target.value })}
              />
            </Field>
            <Field label="메모">
              <Textarea aria-label="메모" rows={2} value={d.note} className="max-h-32 min-h-12 resize-y text-sm" onChange={(e) => set({ note: e.target.value })} />
            </Field>
          </div>
          <div className="space-y-4">
            <Field label={`참고 그림 ${d.references.length}/${MAX_REFERENCES}`}>
              <References value={d.references} onChange={(references) => set({ references })} />
              {d.id !== undefined && (
                <MakeReference id={d.id} unsaved={d.tags !== initial.tags}
                  onMade={(art) => setD((v) => ({ ...v, references: [art, ...v.references.filter((r) => r !== art)].slice(0, MAX_REFERENCES) }))} />
              )}
            </Field>
            <Field label="Anima LoRA">
              <LoraChips value={(d.loras.anima ?? []) as LoraRef[]} prompt={d.tags} onChange={(v) => setLoras('anima', v)} onPrompt={(tags) => set({ tags })} />
            </Field>
            <Field label="Wan LoRA">
              <WanLoraChips value={(d.loras.wan ?? []) as WanLoraRef[]} onChange={(v) => setLoras('wan', v)} />
            </Field>
            <Field label="H3 LoRA">
              <H3LoraChips value={(d.loras.h3 ?? []) as H3LoraRef[]} onChange={(v) => setLoras('h3', v)} />
            </Field>
          </div>
        </div>
        {warnings.length > 0 && (
          <ul className="space-y-1 text-xs font-medium break-all text-destructive">
            {warnings.map((w) => <li key={w}>{w}</li>)}
          </ul>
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

/** The drawer's "Make character": the image as the first reference, its character and appearance
 *  tags prefilled (the tagger's, by a fixed word list), its Anima LoRAs offered to keep. */
export function MakeCharacter({ artifact, loras, onDone }: { artifact: number; loras: LoraRef[]; onDone: (c: Character) => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const [tags, setTags] = useState<string | null>(null) // null: the prefill has not arrived
  const [kept, setKept] = useState<string[]>(loras.map((l) => l.name))
  const [error, setError] = useState<string | null>(null)
  const prefill = useQuery({
    queryKey: ['appearance', artifact],
    queryFn: async () => {
      const r = await api.GET('/artifacts/{id}/appearance', { params: { path: { id: artifact } } })
      if (r.error) throw new Error(errorText((r.error as { detail?: unknown }).detail))
      return r.data!.tags
    },
    retry: false, // 503 without the tagger: the tags are typed instead
  })
  const shown = tags ?? prefill.data ?? ''
  async function save() {
    setError(null)
    try {
      const c = await saveCharacter({
        ...EMPTY, name, tags: shown, references: [artifact], loras: { anima: loras.filter((l) => kept.includes(l.name)) },
      })
      qc.invalidateQueries({ queryKey: charactersQuery.queryKey })
      onDone(c)
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <form noValidate className="space-y-3" onSubmit={(e) => { e.preventDefault(); void save() }}>
      <Field label="이름">
        <Input autoFocus value={name} className="h-8 text-sm" onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label={prefill.isPending ? '태그 (그림 읽는 중…)' : prefill.isError ? '태그 (태거가 설치되지 않음)' : '태그 (그림의 생김새)'}>
        <Textarea rows={3} value={shown} className="max-h-48 min-h-16 resize-none text-sm" onChange={(e) => setTags(e.target.value)} />
      </Field>
      {loras.length > 0 && (
        <Field label="함께 둘 LoRA">
          <ul className="space-y-1">
            {loras.map((l) => (
              <li key={l.name}>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={kept.includes(l.name)}
                    onChange={(e) => setKept(e.target.checked ? [...kept, l.name] : kept.filter((k) => k !== l.name))}
                  />
                  <span className="min-w-0 wrap-anywhere" title={l.name}>{l.name.replace(/\.safetensors$/, '')}</span>
                  <span className="ml-auto shrink-0 text-xs font-medium text-muted-foreground tabular-nums">M {l.strength_model ?? 1} · TE {l.strength_te ?? 1}</span>
                </label>
              </li>
            ))}
          </ul>
        </Field>
      )}
      {error && <p role="alert" className="text-xs font-medium text-destructive">{error}</p>}
      <Button type="submit" className="w-full" disabled={!name.trim()}>캐릭터 저장</Button>
    </form>
  )
}

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      {children}
    </div>
  )
}

/** Comic plan 24: the sheet's saved tags drawn on Anima on a white ground, whole and standing
 *  (character.reference); the job puts the picture first among the sheet's references, and the
 *  draft takes it too. A comic panel draws its lead from that first reference. */
function MakeReference({ id, unsaved, onMade }: { id: number; unsaved: boolean; onMade: (artifact: number) => void }) {
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // awaitJob, not a refetchInterval query: an interval pauses while the window is hidden, and the
  // button would stay busy after the job ended.
  async function start() {
    setError(null)
    setBusy(true)
    try {
      onMade(await awaitJob(async () => {
        const { data, error: e } = await api.POST('/characters/{id}/reference', { params: { path: { id } } })
        if (e || !data) throw new Error(errorText((e as { detail?: unknown } | undefined)?.detail))
        return data.id
      }))
      qc.invalidateQueries({ queryKey: charactersQuery.queryKey })
    } catch (e) {
      setError((e as Error).message || '그리지 못함')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2">
      <Button type="button" size="sm" variant="secondary" className="text-sm" disabled={busy} title="흰 배경 · 전신 · 정면, 첫 참고 그림이 됨" onClick={() => void start()}>
        {busy ? '그리는 중…' : '참고 그림 만들기'}
      </Button>
      {unsaved && <span className="text-xs font-medium text-muted-foreground">저장한 태그로 그림</span>}
      {error && <span role="alert" className="text-xs text-destructive break-words">{error}</span>}
    </div>
  )
}

/** Ordered reference thumbnails (at most MAX_REFERENCES): drag, or arrow keys on a focused one, to reorder. */
export function References({ value, onChange }: { value: number[]; onChange: (v: number[]) => void }) {
  const [dragged, setDragged] = useState<number | null>(null)
  const move = (from: number, to: number) => {
    if (to < 0 || to >= value.length || from === to) return
    const next = [...value]
    next.splice(to, 0, ...next.splice(from, 1))
    onChange(next)
  }
  return (
    <ul className="flex flex-wrap gap-2" title="끌어서 순서 바꿈">
      {value.map((id, i) => (
        <li
          key={`${i}-${id}`}
          draggable
          tabIndex={0}
          aria-label={`참고 ${i + 1}, 그림 #${id}`}
          className={`relative size-16 cursor-grab overflow-hidden rounded-[6px] bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none ${dragged === i ? 'opacity-40' : ''}`}
          onDragStart={() => setDragged(i)}
          onDragEnd={() => setDragged(null)}
          onDragOver={(e) => e.preventDefault()}
          onDrop={() => { if (dragged !== null) move(dragged, i); setDragged(null) }}
          onKeyDown={(e) => {
            if (e.key === 'ArrowLeft') move(i, i - 1)
            if (e.key === 'ArrowRight') move(i, i + 1)
          }}
        >
          <img src={posterUrl(id)} alt="" draggable={false} className="size-full object-cover" />
          <span className="absolute top-0.5 left-0.5 rounded-[4px] bg-background/80 px-1 text-xs font-medium tabular-nums">{i + 1}</span>
          <button
            type="button"
            aria-label={`참고 ${i + 1} 빼기`}
            className="absolute top-0 right-0 grid size-6 place-items-center bg-background/80 text-muted-foreground hover:text-foreground"
            onClick={() => onChange(value.filter((_, j) => j !== i))}
          >
            <X className="size-3.5" />
          </button>
        </li>
      ))}
      {value.length < MAX_REFERENCES && <li><PickImage onPick={(id) => onChange([...value, id])} /></li>}
    </ul>
  )
}

// ponytail: the newest images only; the gallery's tag search here if older ones are wanted.
const RECENT = 48

/** A reference from the gallery: its newest images as a grid. */
function PickImage({ onPick }: { onPick: (id: number) => void }) {
  const [open, setOpen] = useState(false)
  const { data: images = [] } = useQuery({
    queryKey: ['artifacts', 'recent-images'],
    queryFn: async () => ((await api.GET('/artifacts', { params: { query: { limit: RECENT } } })).data?.items ?? []).filter((a) => a.kind === 'image'),
    enabled: open,
  })
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <button type="button" aria-label="갤러리에서 참고 그림 추가" className="grid size-16 place-items-center rounded-[6px] border border-dashed text-muted-foreground hover:text-foreground">
          <Plus className="size-4" />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content side="bottom" align="start" sideOffset={6} className="z-50 w-80 rounded-[10px] border bg-popover p-2 text-popover-foreground shadow-lg">
          <p className="px-1 pb-2 text-xs font-medium text-muted-foreground">갤러리의 최근 그림</p>
          {images.length === 0 ? (
            <p className="px-1 pb-1 text-xs text-muted-foreground">그림이 없음</p>
          ) : (
            <ul className="grid max-h-72 grid-cols-4 gap-1.5 overflow-y-auto">
              {images.map((a) => (
                <li key={a.id}>
                  <button
                    type="button"
                    aria-label={`그림 #${a.id}`}
                    className="block aspect-square w-full overflow-hidden rounded-[4px] bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    onClick={() => { onPick(a.id!); setOpen(false) }}
                  >
                    <img src={posterUrl(a.id!)} alt="" loading="lazy" className="size-full object-cover" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

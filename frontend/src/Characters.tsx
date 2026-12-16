import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Popover } from 'radix-ui'
import { useState } from 'react'
import { api, awaitJob, charactersQuery, errorText, MAX_REFERENCES, posterUrl, type Character, type CharacterLoras, type H3LoraRef, type LoraRef, type WanLoraRef } from './api'
import { CharacterThumb } from './CharacterChips'
import { H3LoraChips, LoraChips, WanLoraChips } from './LoraChips'
import { SidePanel } from './SidePanel'
import { Icon } from './ui/icons'
import { useMounted } from './useMounted'
import './ui/characters.css'

/** A sheet as the editor holds it; no id is a new one. */
type Draft = { id?: number; name: string; tags: string; note: string; references: number[]; loras: CharacterLoras }
const EMPTY: Draft = { name: '', tags: '', note: '', references: [], loras: {} }
const FAMILIES = [['anima', 'Anima'], ['wan', 'Wan'], ['h3', 'H3']] as const

/** Every character as a card; a card opens its sheet in the editor. */
export function Characters() {
  const { data: characters = [], isSuccess } = useQuery(charactersQuery)
  const [editing, setEditing] = useState<Draft | null>(null)
  // The cards fill the left column; an open sheet docks beside them in its own column.
  return (
    <>
      <section className="library" aria-labelledby="library-title">
        <div className="local-head">
          <div className="row"><h1 id="library-title">캐릭터</h1><span className="count" id="character-count">{characters.length}</span></div>
          <button className="new" id="new-character" type="button" onClick={() => setEditing(EMPTY)}>
            <Icon name="plus" className="icon" />새 캐릭터
          </button>
        </div>
        <div className="scroll library-scroll">
          {isSuccess && characters.length === 0
            ? <p className="empty" id="no-characters">캐릭터 없음</p>
            : (
                <ul className="characters" id="characters">
                  {characters.map((c) => (
                    <li key={c.id}>
                      <button
                        type="button"
                        className="character card"
                        aria-pressed={editing?.id === c.id}
                        onClick={() => setEditing({ ...c, loras: c.loras as CharacterLoras })}
                      >
                        <CharacterThumb character={c} className="art" />
                        <span className="selected" aria-hidden="true"><Icon name="check" className="icon" /></span>
                        <span className="caption">
                          <strong>{c.name}</strong>
                          <span className="ref-count"><Icon name="ref" className="icon" />참고 그림 {c.references.length}</span>
                          {c.tags && <span className="tags" title={c.tags}>{c.tags}</span>}
                          <span className="associations">
                            {FAMILIES.map(([k, label]) => [`${label} LoRA`, (c.loras[k] ?? []).length] as const)
                              .filter(([, n]) => n > 0).map(([label, n]) => `${label} ${n}`).join(' · ')}
                          </span>
                          {c.warnings.length > 0 && (
                            <span className="warnings" title={c.warnings.join('\n')}>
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
      </section>
      {editing && (
        <SidePanel flush title={editing.id === undefined ? '새 캐릭터' : editing.name} width="lg:w-full" onClose={() => setEditing(null)}>
          <Editor
            key={editing.id ?? 'new'}
            initial={editing}
            warnings={characters.find((c) => c.id === editing.id)?.warnings ?? []}
            onDone={() => setEditing(null)}
          />
        </SidePanel>
      )}
    </>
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
    <form className="sheet" noValidate onSubmit={(e) => { e.preventDefault(); void save() }}>
      <div className="sheet-body scroll" id="sheet-scroll">
        <section className="refs" aria-labelledby="refs-title">
          <div className="section-head">
            <Icon name="ref" className="icon" aria-hidden="true" />
            <h3 id="refs-title">참고 그림</h3>
            <span className="num" id="reference-count" aria-live="polite">{d.references.length}/{MAX_REFERENCES}</span>
            <span className="hint note"><Icon name="move" className="icon" />끌어서 순서 바꿈</span>
          </div>
          <References value={d.references} onChange={(references) => set({ references })} />
          <div className="reference-actions">
            <button className="add" type="button" aria-label="갤러리에서 참고 그림 추가" aria-haspopup="dialog">
              <Icon name="ref" className="icon" />갤러리에서 추가
            </button>
            {d.id !== undefined && (
              <MakeReferenceButton id={d.id} unsaved={d.tags !== initial.tags}
                onMade={(art) => setD((v) => ({ ...v, references: [art, ...v.references.filter((r) => r !== art)].slice(0, MAX_REFERENCES) }))} />
            )}
          </div>
        </section>
        <section className="profile" aria-labelledby="profile-title">
          <div className="section-head">
            <Icon name="person" className="icon" />
            <h3 id="profile-title">캐릭터 정보</h3>
          </div>
          <div className="field name-field">
            <label htmlFor="name"><Icon name="person" className="icon" aria-hidden="true" />이름</label>
            <input id="name" name="name" aria-label="이름" autoComplete="off" value={d.name} onChange={(e) => set({ name: e.target.value })} />
          </div>
          <div className="field tags-field">
            <label htmlFor="tags"><Icon name="tag" className="icon" aria-hidden="true" />태그</label>
            <textarea
              id="tags"
              name="tags"
              aria-label="태그"
              rows={5}
              spellCheck={false}
              placeholder="aoi \(character\), blue hair, red eyes, school uniform, …"
              value={d.tags}
              onChange={(e) => set({ tags: e.target.value })}
            />
          </div>
          <div className="field memo-field">
            <label htmlFor="memo"><Icon name="file" className="icon" aria-hidden="true" />메모</label>
            <textarea id="memo" name="note" aria-label="메모" rows={2} value={d.note} onChange={(e) => set({ note: e.target.value })} />
          </div>
          {warnings.length > 0 && (
            <ul className="warnings">
              {warnings.map((w) => <li key={w}>{w}</li>)}
            </ul>
          )}
          {error && <p role="alert" className="invalid">{error}</p>}
          {d.id !== undefined && (
            <div className="management" id="management">
              <span>캐릭터 관리</span>
              <button type="button" className="danger" id="delete-character" onClick={() => void remove()}>
                <Icon name="trash" className="icon" />삭제
              </button>
            </div>
          )}
        </section>
        <section className="models" aria-labelledby="models-title">
          <div className="section-head"><Icon name="layers" className="icon" /><h3 id="models-title">LoRA</h3></div>
          <div id="model-rows">
            <div className="model-row">
              <span className="family">Anima</span>
              <div className="items grow" id="anima-items">
                <LoraChips value={(d.loras.anima ?? []) as LoraRef[]} prompt={d.tags} onChange={(v) => setLoras('anima', v)} onPrompt={(tags) => set({ tags })} />
              </div>
            </div>
            <div className="model-row">
              <span className="family">Wan</span>
              <div className="items grow" id="wan-items">
                <WanLoraChips value={(d.loras.wan ?? []) as WanLoraRef[]} onChange={(v) => setLoras('wan', v)} />
              </div>
            </div>
            <div className="model-row">
              <span className="family">H3</span>
              <div className="items grow" id="h3-items">
                <H3LoraChips value={(d.loras.h3 ?? []) as H3LoraRef[]} onChange={(v) => setLoras('h3', v)} />
              </div>
            </div>
          </div>
        </section>
      </div>
      <div className="sheet-footer">
        <button type="submit" className="primary save" disabled={!d.name.trim()}><Icon name="check" className="icon" />저장</button>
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
    <form noValidate className="stack" onSubmit={(e) => { e.preventDefault(); void save() }}>
      <Field label="이름">
        <input autoFocus value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label={prefill.isPending ? '태그 (그림 읽는 중…)' : prefill.isError ? '태그 (태거가 설치되지 않음)' : '태그 (그림의 생김새)'}>
        <textarea rows={3} value={shown} onChange={(e) => setTags(e.target.value)} />
      </Field>
      {loras.length > 0 && (
        <Field label="함께 둘 LoRA">
          <ul className="plain-list">
            {loras.map((l) => (
              <li key={l.name}>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={kept.includes(l.name)}
                    onChange={(e) => setKept(e.target.checked ? [...kept, l.name] : kept.filter((k) => k !== l.name))}
                  />
                  <span className="min-w-0 wrap-anywhere" title={l.name}>{l.name.replace(/\.safetensors$/, '')}</span>
                  <span className="muted mono">M {l.strength_model ?? 1} · TE {l.strength_te ?? 1}</span>
                </label>
              </li>
            ))}
          </ul>
        </Field>
      )}
      {error && <p role="alert" className="invalid">{error}</p>}
      <button type="submit" className="primary" disabled={!name.trim()}>캐릭터 저장</button>
    </form>
  )
}

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="field">
      <span className="label">{label}</span>
      {children}
    </div>
  )
}

/** Comic plan 24: the sheet's saved tags drawn on Anima on a white ground, whole and standing
 *  (character.reference); the job puts the picture first among the sheet's references, and the
 *  draft takes it too. A comic panel draws its lead from that first reference. */
function MakeReferenceButton({ id, unsaved, onMade }: { id: number; unsaved: boolean; onMade: (artifact: number) => void }) {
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
    <>
      <button className="generate" type="button" disabled={busy} title="흰 배경 · 전신 · 정면, 첫 참고 그림이 됨" onClick={() => void start()}>
        <Icon name="wand" className="icon" aria-hidden="true" /><span>{busy ? '그리는 중…' : '참고 그림 만들기'}</span>
      </button>
      {unsaved && <p className="generation-note note" id="unsaved">저장한 태그로 그림</p>}
      {error && <span role="alert" className="invalid">{error}</span>}
    </>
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
    <ul className="references" aria-label="참고 그림 순서" title="끌어서 순서 바꿈">
      {value.map((id, i) => (
        <li
          key={`${i}-${id}`}
          draggable
          tabIndex={0}
          aria-label={`참고 ${i + 1}, 그림 #${id}`}
          className={`reference${dragged === i ? ' dragging' : ''}`}
          onDragStart={() => setDragged(i)}
          onDragEnd={() => setDragged(null)}
          onDragOver={(e) => e.preventDefault()}
          onDrop={() => { if (dragged !== null) move(dragged, i); setDragged(null) }}
          onKeyDown={(e) => {
            if (e.key === 'ArrowLeft') move(i, i - 1)
            if (e.key === 'ArrowRight') move(i, i + 1)
          }}
        >
          <span className="picture">
            <img src={posterUrl(id)} alt="" draggable={false} className="art" />
            <span className="order" aria-hidden="true">{i + 1}</span>
          </span>
          <span className="reference-tools">
            <span className="row">
              <button type="button" className="icon-button" aria-label={`참고 ${i + 1} 앞으로`} disabled={i === 0} onClick={() => move(i, i - 1)}>
                <Icon name="back" className="icon" />
              </button>
              <button type="button" className="icon-button" aria-label={`참고 ${i + 1} 뒤로`} disabled={i === value.length - 1} onClick={() => move(i, i + 1)}>
                <Icon name="back" className="icon flip" />
              </button>
            </span>
            <button type="button" className="remove" aria-label={`참고 ${i + 1} 빼기`} onClick={() => onChange(value.filter((_, j) => j !== i))}>
              <Icon name="trash" className="icon" />빼기
            </button>
          </span>
        </li>
      ))}
      {value.length < MAX_REFERENCES && (
        <li className="reference">
          <PickImage onPick={(id) => onChange([...value, id])} />
        </li>
      )}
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
        <button type="button" aria-label="갤러리에서 참고 그림 추가" className="picture add">
          <Icon name="plus" className="icon" />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content side="bottom" align="start" sideOffset={6} className="z-50 w-80 rounded-[10px] border bg-popover p-2 text-popover-foreground shadow-lg">
          <div className="dialog-head"><h3>갤러리의 최근 그림</h3></div>
          {images.length === 0 ? (
            <p className="note">그림이 없음</p>
          ) : (
            <ul className="chooser">
              {images.map((a) => (
                <li key={a.id}>
                  <button
                    type="button"
                    aria-label={`그림 #${a.id}`}
                    onClick={() => { onPick(a.id!); setOpen(false) }}
                  >
                    <img src={posterUrl(a.id!)} alt="" loading="lazy" className="art" />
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

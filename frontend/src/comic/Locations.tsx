import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errorText, locationsQuery, MAX_REFERENCES, posterUrl, type Location, type LoraRef } from '../api'
import { Field, References } from '../Characters'
import { useMounted } from '../useMounted'
import { LoraChips } from '../LoraChips'
import { SidePanel } from '../SidePanel'
import { Icon } from '../ui/icons'
import '../ui/locations.css'

type Draft = { id?: number; name: string; tags: string; note: string; references: number[]; anima: LoraRef[] }
const EMPTY: Draft = { name: '', tags: '', note: '', references: [], anima: [] }

/** A location's face: its first reference, or a placeholder. */
export function LocationThumb({ location, className }: { location?: Location; className: string }) {
  const first = location?.references[0]
  return first !== undefined ? (
    <img src={posterUrl(first)} alt="" className={`${className} art`} />
  ) : (
    <span className={`${className} art placeholder`}><Icon name="panorama" /></span>
  )
}

/** Every location sheet as a card; a card opens its sheet in the editor. */
export function Locations() {
  const { data: locations = [], isSuccess } = useQuery(locationsQuery)
  const [editing, setEditing] = useState<Draft | null>(null)
  return (
    <div className="location-library">
      <div className="split">
        <section className="browser" aria-labelledby="browserTitle">
          <div className="browser-head row between">
            <h2 id="browserTitle">장소<span id="locationCount" className="count">{locations.length}</span></h2>
            <button type="button" id="new" className="outline" onClick={() => setEditing(EMPTY)}>
              <Icon name="plus" className="icon" />새 장소
            </button>
          </div>
          {isSuccess && locations.length === 0
            ? <p className="empty" id="no-locations">장소 없음</p>
            : (
                <ul className="locations scroll" id="locations">
                  {locations.map((l) => (
                    <li key={l.id}>
                      <button
                        type="button"
                        className="location card"
                        aria-pressed={editing?.id === l.id}
                        onClick={() => setEditing({ ...l, anima: (l.loras.anima ?? []) as LoraRef[] })}
                      >
                        <LocationThumb location={l} className="thumb" />
                        <span className="location-info">
                          <strong>{l.name}</strong>
                          <span className="assoc">Anima LoRA {(l.loras.anima ?? []).length} · 참고 그림 {l.references.length}</span>
                          {l.tags && <span className="tags" title={l.tags}>{l.tags}</span>}
                          {l.warnings.length > 0 && (
                            <span className="warnings">없음 {l.warnings.length}: {l.warnings.join(' · ')}</span>
                          )}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
        </section>
        {editing && (
          <SidePanel flush title={editing.id === undefined ? '새 장소' : editing.name} description="에피소드에는 복사본이 들어감" width="lg:w-[520px]" onClose={() => setEditing(null)}>
            <Editor key={editing.id ?? 'new'} initial={editing} warnings={locations.find((l) => l.id === editing.id)?.warnings ?? []} onDone={() => setEditing(null)} />
          </SidePanel>
        )}
      </div>
    </div>
  )
}

function Editor({ initial, warnings, onDone }: { initial: Draft; warnings: string[]; onDone: () => void }) {
  const qc = useQueryClient()
  const [d, setD] = useState(initial)
  const [error, setError] = useState<string | null>(null)
  const set = (patch: Partial<Draft>) => setD((v) => ({ ...v, ...patch }))
  const mounted = useMounted()
  async function save() {
    setError(null)
    const body = { name: d.name, tags: d.tags, note: d.note, references: d.references, loras: { anima: d.anima } }
    const r = d.id === undefined
      ? await api.POST('/locations', { body })
      : await api.PATCH('/locations/{lid}', { params: { path: { lid: d.id } }, body })
    if (r.error) return setError(errorText((r.error as { detail?: unknown }).detail))
    qc.invalidateQueries({ queryKey: locationsQuery.queryKey })
    // The cards stay clickable while a save is out: a late answer must not close another sheet.
    if (mounted.current) onDone()
  }
  async function remove() {
    await api.DELETE('/locations/{lid}', { params: { path: { lid: d.id! } } })
    qc.invalidateQueries({ queryKey: locationsQuery.queryKey })
    if (mounted.current) onDone()
  }
  return (
    <form className="sheet" noValidate onSubmit={(e) => { e.preventDefault(); void save() }}>
      <div className="editor-scroll scroll" id="editorScroll">
        <section className="references" aria-labelledby="refsTitle">
          <div className="reference-head row between">
            <div className="grow">
              <h3 id="refsTitle">참고 그림 <span className="ref-count">{d.references.length}/{MAX_REFERENCES}</span></h3>
              <p className="note" id="refUsage"><Icon name="info" className="icon" aria-hidden="true" />그리기에 안 씀</p>
            </div>
          </div>
          <References value={d.references} onChange={(references) => set({ references })} />
        </section>
        <section className="fields" aria-label="장소 정보">
          <Field label="이름">
            <input autoFocus aria-label="이름" value={d.name} autoComplete="off" onChange={(e) => set({ name: e.target.value })} />
          </Field>
          <Field label="태그">
            <textarea rows={4} aria-label="태그" value={d.tags} placeholder="cafe, indoors, wooden table, window, …" spellCheck={false}
              onChange={(e) => set({ tags: e.target.value })} />
          </Field>
          <Field label="메모">
            <textarea rows={3} aria-label="메모" value={d.note} onChange={(e) => set({ note: e.target.value })} />
          </Field>
          <section className="loras" aria-labelledby="loraTitle">
            <h3 id="loraTitle">Anima LoRA<span className="count">{(d.anima ?? []).length}</span></h3>
            <LoraChips value={d.anima} prompt={d.tags} onChange={(anima) => set({ anima })} onPrompt={(tags) => set({ tags })} />
          </section>
          {warnings.length > 0 && (
            <ul className="warnings">{warnings.map((w) => <li key={w}>{w}</li>)}</ul>
          )}
          {error && <p role="alert" className="invalid">{error}</p>}
        </section>
      </div>
      <footer className="save-area">
        <button type="submit" className="primary" disabled={!d.name.trim()}><Icon name="check" className="icon" />저장</button>
        {d.id !== undefined && (
          <button type="button" className="ghost danger" aria-label={`${d.name} 삭제`} onClick={() => void remove()}>
            <Icon name="trash" className="icon" />삭제
          </button>
        )}
      </footer>
    </form>
  )
}

import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, errorText, posterUrl } from '../api'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { Textarea } from '../components/ui/textarea'
import { appearanceGroups, castActive, emptyGroups, GROUPS, groupTags, type CastGroups, type CastSlot } from './cast'
import type { Episode } from './EpisodeEditor'

const check = (r: { data?: unknown; error?: unknown }): Episode => {
  if (!r.data) throw new Error(errorText((r.error as { detail?: unknown })?.detail))
  return r.data as Episode
}

/** Requests belong to this local episode, captured at mount. Retired screens never enqueue a
 * write or adopt a late response; accepted server jobs keep their stored results independently. */
export function CastPanel({ episode, onServer, onReload, beforeAction, generationBlocked = false, baselines, onBaseline }: {
  episode: Episode; onServer: (e: Episode) => void; onReload: () => Promise<void>; beforeAction: (revision: number) => Promise<number | null>
  generationBlocked?: boolean
  /** The draft's per-gender baseline prompts, saved with the episode before a generate or redraw (beforeAction). */
  baselines: Record<'male' | 'female', string>; onBaseline: (gender: 'male' | 'female', value: string) => void
}) {
  const qc = useQueryClient()
  const latest = useRef(episode)
  useEffect(() => { if (episode.revision >= latest.current.revision) latest.current = episode }, [episode])
  const owner = useRef({ generation: 0, active: false })
  const chain = useRef(Promise.resolve())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [nameErrors, setNameErrors] = useState<Record<string, string>>({})
  const slots = episode.cast ?? []
  const locked = episode.script.beats_status === 'accepted' || episode.run?.status === 'running'
  const running = slots.some(castActive)
  useEffect(() => {
    const scope = owner.current
    scope.generation++
    scope.active = true
    return () => { scope.active = false; scope.generation++ }
  }, [])
  useEffect(() => {
    if (!running) return
    const timer = setInterval(() => void onReload(), 1500)
    return () => clearInterval(timer)
  }, [running, onReload])

  function enqueue(fn: (e: Episode, current: () => boolean) => Promise<Episode>, visible = true): Promise<void> {
    if (!owner.current.active) return Promise.resolve()
    const ticket = owner.current.generation
    if (visible) { setBusy(true); setError(null) }
    const work = chain.current.then(async () => {
      if (owner.current.generation !== ticket) return
      const result = await fn(latest.current, () => owner.current.generation === ticket)
      if (owner.current.generation !== ticket) return
      latest.current = result
      onServer(result)
    }).catch(async (e: Error) => {
      if (owner.current.generation !== ticket) return
      setError(e.message)
      await onReload()
    }).finally(() => { if (visible && owner.current.generation === ticket) setBusy(false) })
    chain.current = work
    return work
  }

  const paths = (e: Episode, slot_id: string) => ({ path: { id: e.id, slot_id } })
  const persist = async (e: Episode, s: CastSlot, name: string, candidate_count: number) => {
    const saved = e.cast?.find((slot) => slot.id === s.id)
    if (saved?.name === name && saved.candidate_count === candidate_count) return e
    return check(await api.PATCH('/comics/{id}/cast/{slot_id}', {
      params: paths(e, s.id), body: { expected_revision: e.revision, name, candidate_count },
    }))
  }
  const edit = (s: CastSlot, name: string, candidate_count: number) => {
    setNameErrors((errors) => ({ ...errors, [s.id]: '' }))
    return enqueue((e) => persist(e, s, name, candidate_count), false)
  }
  const counts = (gender: 'male' | 'female', count: number) => enqueue(async (e) => {
    const current = e.cast ?? []
    return check(await api.PATCH('/comics/{id}/cast', { params: { path: { id: e.id } }, body: {
      expected_revision: e.revision, male: current.filter((s) => s.gender === 'male').length,
      female: current.filter((s) => s.gender === 'female').length, [gender]: count,
    } }))
  })
  const pick = (slot: CastSlot, candidateId: string) => enqueue(async (e, current) => {
    const s = e.cast!.find((x) => x.id === slot.id)!
    const candidate = s.candidates!.find((c) => c.id === candidateId)!
    const appearance = await api.GET('/artifacts/{id}/appearance', { params: { path: { id: candidate.artifact_id! } } })
    if (!appearance.data) throw new Error(errorText((appearance.error as { detail?: unknown })?.detail))
    if (!current()) return e
    return check(await api.POST('/comics/{id}/cast/{slot_id}/pick', { params: paths(e, s.id), body: {
      expected_revision: e.revision, candidate_id: candidateId, groups: appearanceGroups(appearance.data.tags),
    } }))
  })

  // A finished redraw is read through the same appearance route as a manual pick, even after reload.
  const retagging = useRef(new Set<number>())
  useEffect(() => {
    for (const s of slots) for (const r of s.redraws ?? []) {
      if (r.status !== 'done' || r.retagged || retagging.current.has(r.job_id) || locked) continue
      retagging.current.add(r.job_id)
      if (s.chosen_id === r.candidate_id) {
        void Promise.resolve().then(() => { if (owner.current.active) return pick(s, r.candidate_id) })
      }
    }
  })

  const saveSheet = (slot: CastSlot, name: string, count: number) => enqueue(async (e, current) => {
    e = await persist(e, slot, name, count)
    if (!current()) return e
    const s = e.cast!.find((x) => x.id === slot.id)!
    const picture = s.candidates!.find((c) => c.id === s.chosen_id)!
    const made = await api.POST('/characters', { body: {
      name: s.name, tags: groupTags(s.groups ?? emptyGroups()), references: [picture.artifact_id!],
      cast_slot: { episode_id: e.id, slot_id: s.id, expected_revision: e.revision },
    } })
    if (!current()) return e
    if (!made.data) {
      if ((made.error as { detail?: unknown })?.detail === '같은 이름의 캐릭터가 이미 있음') {
        setNameErrors((errors) => ({ ...errors, [s.id]: '같은 이름의 캐릭터가 이미 있음' }))
      }
      throw new Error(errorText((made.error as { detail?: unknown })?.detail))
    }
    const result = check(await api.GET('/comics/{id}', { params: { path: { id: e.id } } }))
    if (!current()) return result
    void qc.invalidateQueries({ queryKey: ['characters'] })
    return result
  })

  return <section aria-label="등장인물" className="flex min-w-0 flex-col gap-4">
    <div className="flex flex-wrap items-center gap-3">
      <h2 className="text-sm font-medium">등장인물</h2>
      {(['male', 'female'] as const).map((gender) => <label key={gender} className="flex items-center gap-2 text-sm">
        {gender === 'male' ? '남' : '여'}
        <Input aria-label={gender === 'male' ? '남 인원' : '여 인원'} type="number" min={0} max={8} className="h-8 w-16 text-sm tabular-nums"
          value={slots.filter((s) => s.gender === gender).length} disabled={locked || busy}
          onChange={(event) => { if (event.target.validity.valid && event.target.value !== '') void counts(gender, Number(event.target.value)) }} />
      </label>)}
    </div>
    <div className="grid gap-3 min-[1440px]:grid-cols-2">
      {(['male', 'female'] as const).map((gender) => <label key={gender} className="flex flex-col gap-1.5 text-xs font-medium text-muted-foreground">
        {gender === 'male' ? '남' : '여'} 기본 프롬프트
        {/* A line that wraps instead of scrolling out of sight: the whole prompt stays readable. */}
        <Textarea aria-label={`${gender === 'male' ? '남' : '여'} 기본 프롬프트`} maxLength={500} rows={1} value={baselines[gender]} disabled={locked}
          className="resize-none text-sm text-foreground"
          onKeyDown={(e) => { if (e.key === 'Enter') e.preventDefault() }} onChange={(e) => onBaseline(gender, e.target.value.replace(/\n/g, ' '))} />
      </label>)}
    </div>
    {/* Two cards a row from 1440px, where the column is wide enough for a card's candidates in one row. */}
    {slots.length > 0 && <div className="grid items-start gap-4 min-[1440px]:grid-cols-2">
    {slots.map((slot, i) => <SlotCard key={slot.id} slot={slot} index={i} locked={locked} generationBlocked={generationBlocked} busy={busy} nameError={nameErrors[slot.id]} onEdit={edit} onPick={pick} onSave={saveSheet}
      onGenerate={(name, count) => enqueue(async (e, current) => {
        e = await persist(e, slot, name, count)
        if (!current()) return e
        const rev = await beforeAction(e.revision)
        if (rev === null) throw new Error('에피소드 설정을 먼저 저장하세요.')
        if (!current()) return e
        return check(await api.POST('/comics/{id}/cast/{slot_id}/generate', { params: paths(e, slot.id), body: { expected_revision: Math.max(rev, e.revision), request_id: crypto.randomUUID() } }))
      })}
      onRedraw={(groups) => enqueue(async (e, current) => {
        const rev = await beforeAction(e.revision)
        if (rev === null) throw new Error('에피소드 설정을 먼저 저장하세요.')
        if (!current()) return e
        return check(await api.POST('/comics/{id}/cast/{slot_id}/redraw', { params: paths(e, slot.id), body: { expected_revision: Math.max(rev, e.revision), request_id: crypto.randomUUID(), groups } }))
      })}
      onRemove={() => enqueue(async (e) => check(await api.POST('/comics/{id}/cast/{slot_id}/remove', { params: paths(e, slot.id), body: { expected_revision: e.revision } })))} />)}
    </div>}
    {busy && <p role="status" className="text-xs text-muted-foreground">인물 저장 중…</p>}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
  </section>
}

function SlotCard({ slot, index, locked, generationBlocked, busy, nameError, onEdit, onPick, onSave, onGenerate, onRedraw, onRemove }: {
  slot: CastSlot; index: number; locked: boolean; busy: boolean; nameError?: string
  generationBlocked: boolean
  onEdit: (s: CastSlot, name: string, count: number) => Promise<void>; onPick: (s: CastSlot, id: string) => Promise<void>
  onSave: (s: CastSlot, name: string, count: number) => Promise<void>; onGenerate: (name: string, count: number) => Promise<void>; onRedraw: (groups: CastGroups) => Promise<void>; onRemove: () => Promise<void>
}) {
  const [name, setName] = useState(slot.name ?? '')
  const [count, setCount] = useState(slot.candidate_count ?? 1)
  const [groups, setGroups] = useState(slot.groups ?? emptyGroups())
  const shownGroups = JSON.stringify(slot.groups)
  const [incoming, setIncoming] = useState({ name: slot.name, count: slot.candidate_count, groups: shownGroups })
  if (incoming.name !== slot.name || incoming.count !== slot.candidate_count || incoming.groups !== shownGroups) {
    setIncoming({ name: slot.name, count: slot.candidate_count, groups: shownGroups })
    if (incoming.name !== slot.name && name === (incoming.name ?? '')) setName(slot.name ?? '')
    if (incoming.count !== slot.candidate_count && count === (incoming.count ?? 1)) setCount(slot.candidate_count ?? 1)
    if (incoming.groups !== shownGroups) setGroups(slot.groups ?? emptyGroups())
  }
  const saved = slot.sheet_id != null
  const active = castActive(slot)
  const disabled = locked || saved || active
  const chosen = slot.candidates?.find((c) => c.id === slot.chosen_id)
  const redrawCount = slot.redraws?.length ?? 0
  const needsRetag = slot.redraws?.some((r) => r.status === 'done' && !r.retagged && r.artifact_id === chosen?.artifact_id)
  const error = [...(slot.candidates ?? []), ...(slot.redraws ?? [])].findLast((c) => c.error)?.error
  const fieldError = name.trim() === slot.name?.trim() ? nameError : undefined
  return <article aria-label={`인물 ${index + 1}`} className="flex min-w-0 flex-col gap-3 rounded-[10px] border bg-card p-3">
    <div className="flex flex-wrap items-end gap-2">
      {/* Name and 후보 수 share a line that never breaks; the buttons wrap under it when narrow. */}
      <div className="flex min-w-0 flex-1 basis-56 items-end gap-2">
        <label className="flex min-w-0 flex-1 flex-col gap-1.5 text-xs font-medium text-muted-foreground">
          {slot.gender === 'male' ? '남' : '여'} · 이름
          <Input aria-label={`인물 ${index + 1} 이름`} title={name} maxLength={100} value={name} className="h-8 text-sm text-foreground" disabled={disabled}
            aria-invalid={!!fieldError} aria-describedby={fieldError ? `name-error-${slot.id}` : undefined} onChange={(e) => setName(e.target.value)}
            onBlur={() => { if (name !== slot.name) void onEdit(slot, name, count) }} />
        </label>
        <label className="flex shrink-0 flex-col gap-1.5 text-xs font-medium text-muted-foreground">후보 수
          <Input aria-label={`인물 ${index + 1} 후보 수`} type="number" min={1} max={8} className="h-8 w-16 text-sm text-foreground tabular-nums" value={count} disabled={disabled}
            onChange={(e) => { if (e.target.validity.valid && e.target.value !== '') setCount(Number(e.target.value)) }}
            onBlur={() => { if (count !== slot.candidate_count) void onEdit(slot, name, count) }} />
        </label>
      </div>
      <Button size="sm" variant="secondary" className="text-sm" disabled={disabled || busy || generationBlocked} onClick={() => void onGenerate(name, count)}>후보 뽑기</Button>
      <Button size="sm" variant="ghost" className="text-sm" disabled={locked || busy} onClick={() => void onRemove()}>삭제</Button>
    </div>
    {fieldError && <span id={`name-error-${slot.id}`} role="alert" className="text-xs text-destructive">{fieldError}</span>}
    {/* One row of 2:3 thumbnails 180px tall; more candidates than fit scroll sideways inside the card. */}
    {slot.candidates && slot.candidates.length > 0 && <div aria-label="후보 목록" className="flex gap-2 overflow-x-auto pb-1">
      {slot.candidates.map((c, i) => <button key={c.id} type="button" aria-label={`후보 ${i + 1} 선택`} aria-pressed={slot.chosen_id === c.id}
        className="flex w-32 shrink-0 flex-col gap-1 rounded-[6px] border p-1 text-xs tabular-nums aria-pressed:border-primary focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        disabled={disabled || busy || c.artifact_id == null} onClick={() => void onPick(slot, c.id)}>
        {c.artifact_id != null ? <img src={posterUrl(c.artifact_id)} alt={`후보 ${i + 1}`} className="aspect-[2/3] w-full rounded object-contain" /> : <span className="grid aspect-[2/3] place-items-center">{c.status === 'failed' ? '실패' : c.status === 'cancelled' ? '취소됨' : '그리는 중…'}</span>}
        <span className="break-all text-muted-foreground">시드 {c.seed}</span>
      </button>)}
    </div>}
    {chosen?.artifact_id != null && <div className="flex flex-col gap-3 sm:flex-row">
      <img src={posterUrl(chosen.artifact_id)} alt="고른 인물" className="max-h-72 w-full rounded-[6px] object-contain sm:w-40 sm:shrink-0 sm:self-start" />
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        {(Object.keys(GROUPS) as (keyof typeof GROUPS)[]).map((key) => <label key={key} className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          {GROUPS[key]}<Textarea aria-label={`${GROUPS[key]} 태그`} rows={2} maxLength={500} value={groups[key] ?? ''} className="min-h-14 text-sm text-foreground" disabled={disabled || busy}
            onChange={(e) => setGroups({ ...groups, [key]: e.target.value })} />
        </label>)}
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" className="text-sm" disabled={disabled || busy || generationBlocked || needsRetag || redrawCount >= 4 || JSON.stringify(groups) === shownGroups} onClick={() => void onRedraw(groups)}>같은 시드로 다시 그리기</Button>
          <span className="text-xs text-muted-foreground tabular-nums">다시 그리기 {redrawCount}/4</span>
          <Button size="sm" variant="secondary" className="text-sm" disabled={disabled || busy || needsRetag || !name.trim() || JSON.stringify(groups) !== shownGroups} onClick={() => void onSave(slot, name, count)}>시트로 저장</Button>
        </div>
      </div>
    </div>}
    {saved && <p className="text-xs text-muted-foreground">시트 #{slot.sheet_id} · 주연으로 연결됨</p>}
    {active && <p role="status" className="text-xs text-muted-foreground">그리는 중…</p>}
    {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
  </article>
}

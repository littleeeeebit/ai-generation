import { useQuery } from '@tanstack/react-query'
import { Check, FileJson, List, RotateCcw, Sparkles, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { api, errorText, locationsQuery, type Provider } from '../api'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { Textarea } from '../components/ui/textarea'
import { LlmPicker } from '../ExpandControls'
import type { JobState } from '../jobState'
import { ANGLES, craftLine, MAX_PAGES, MAX_PANELS, NO_LEAD, SFX_SIZES, SHOTS, type CraftRow, type CraftTone, type SfxSize } from './doc'
import type { Episode } from './EpisodeEditor'
import { beatsForm } from './runner'
import { SettledNotices } from './settled'
import { carried, handSplit, sideOf, turns, type Split, type SplitPage } from './split'

type BeatsInput = components['schemas']['BeatsInput']
type Beats = components['schemas']['Beats']
type Beat = components['schemas']['Beat']
type Run = components['schemas']['BeatsRun'] | components['schemas']['SplitRun'] | components['schemas']['PanelsRun']
type PagesInput = components['schemas']['PagesInput']
type PanelsInput = components['schemas']['PanelsInput']
type PanelsDoc = components['schemas']['PanelsScript']
type PanelScript = components['schemas']['PanelScript']
export type ScriptStep = 'beats' | 'pages' | 'panels'
type StageProps = {
  episode: Episode
  jobs: Map<number, JobState>
  onServer: (e: Episode) => void
  onReload: () => Promise<void>
  // The Beats form's draft, held by the editor so a run (RunPanel) can start from it too.
  beatsDraft: BeatsInput | null
  setBeatsDraft: (fn: (d: BeatsInput | null) => BeatsInput | null) => void
}

export const MAX_SITUATION = 2000
// What leaves the machine, said where the choice is made. Nothing is translated for the local model.
const PROVIDERS: Record<Provider, string> = {
  gemini: 'Gemini (상황을 Google로 보냄)', deepseek: 'DeepSeek (상황을 중국 DeepSeek로 보냄)', local: '로컬 (이 PC 안에서)',
}
const SOURCES = { written: '손으로 씀', generated: '생성한 초안', accepted: '확정' } as const
const TEMPLATE ={ beats: [{ summary: '', scene_hint: '', purpose: '', cast_refs: [] }] }
const pretty = (v: unknown) => JSON.stringify(v, null, 2)
const codePoints = (s: string) => [...s.normalize('NFC')].length
/** A 422's detail as `field.path: message` lines; anything else as one line. */
const pathErrors = (detail: unknown): string[] =>
  Array.isArray(detail)
    ? detail.map((d: { loc?: (string | number)[]; msg?: string }) => {
        const path = (d.loc ?? []).filter((x) => x !== 'body').join('.')
        const msg = String(d.msg).replace(/^Value error, /, '')
        return path ? `${path}: ${msg}` : msg  // a whole-document rule has no field to name
      })
    : [errorText(detail)]
const detail = (e: unknown) => (e as { detail?: unknown } | undefined)?.detail

const STATUS = { empty: '비어 있음', review: '검토', accepted: '확정' } as const


/** The script, one stage at a time, each generated, edited and accepted before the next runs
 *  from it: a situation and its cast to story beats, then the beats to a page split. Both stages
 *  stay mounted, so a draft in either survives the switch. */
export function ScriptEditor({ step, setStep, ...props }: StageProps & { step: ScriptStep; setStep: (s: ScriptStep) => void }) {
  const s = props.episode.script
  const shown = (v: typeof step) => (step === v ? 'flex' : 'hidden')
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <div role="group" aria-label="대본 단계" className="flex h-7 w-fit max-w-full shrink-0 rounded-[6px] bg-muted p-0.5">
        {([['beats', '이야기 흐름', s.beats_status], ['pages', '쪽 나누기', s.split_status], ['panels', '컷 대본', s.panels_status]] as const).map(([v, label, st]) => (
          <button key={v} type="button" aria-pressed={step === v} aria-label={`${label}, ${STATUS[st]}`} title={STATUS[st]}
            className="rounded-[4px] px-2.5 text-xs font-medium whitespace-nowrap text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => setStep(v)}>
            {/* Each stage's header states its own status. */}
            {label}
          </button>
        ))}
      </div>
      <BeatsStage {...props} className={shown('beats')} />
      <PagesStage {...props} className={shown('pages')} />
      <PanelsStage {...props} className={shown('panels')} />
    </div>
  )
}

/** The script's first stage: a situation and its cast to story beats, edited and accepted here
 *  before any page work runs from them. */
function BeatsStage({ episode, jobs, onServer, onReload, beatsDraft: draft, setBeatsDraft: setDraft, className }: StageProps & { className: string }) {
  const { data: locations = [] } = useQuery(locationsQuery)
  const s = episode.script
  const run = s.beats_run
  // Untouched, the form follows the latest run's input (a run from another tab included); typing
  // makes it the user's draft until a generation (or an episode run) starts from it.
  const form = beatsForm(episode, draft)
  const set = (patch: Partial<BeatsInput>) => setDraft((f) => ({ ...(f ?? form), ...patch }))
  const doc = useStage(episode, onServer, 'beats', s.beats, pretty(TEMPLATE))
  const { mode, setText, shownText, edited, busy, act, fail, errorList, openJson } = doc

  const generate = (input: BeatsInput) => act(async () => {
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id: episode.id } },
      body: { expected_revision: episode.revision, request_id: crypto.randomUUID(), stage: 'beats', input },
    })
    if (error || !data) return fail('form', pathErrors(detail(error)))
    // The new run holds this input now; a draft edited meanwhile, or not the one sent (Retry), stays.
    setDraft((d) => (d && JSON.stringify(beatsForm(episode, d)) === JSON.stringify(input) ? null : d))
    await onReload()
  })

  const running = run?.status === 'running'
  const status = s.beats_status === 'empty' ? '이야기 흐름 없음'
    : s.beats_status === 'accepted' ? '확정: 쪽 나누기가 이것으로 만들어짐'
    : s.beats_edited ? '확정 뒤 바뀜: 다시 확정'
    : '검토: 고친 뒤 확정'
  const names = new Map(episode.sheets.filter((x) => x.kind === 'character').map((x) => [x.id, x.name]))
  const count = codePoints(form.situation)
  // Every way to submit (the button, Enter in a field) goes through this one guard.
  const leadless = !form.lead_ids?.length // the leads are chosen above the situation, outside this form
  const canGenerate = !busy && !running && !!form.situation.trim() && count <= MAX_SITUATION && !leadless
  const submit = () => { if (canGenerate) void generate(form) }

  return (
    <div className={`${className} min-w-0 flex-col gap-4`}>
      <form noValidate aria-label="이야기 흐름 만들기" className="flex flex-col gap-4"
        onSubmit={(e) => { e.preventDefault(); submit() }}>
        <label className="flex w-28 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">쪽 수 (1–{MAX_PAGES})</span>
          <Input type="number" min={1} max={MAX_PAGES} value={form.page_count} className="h-8 text-sm tabular-nums"
            onChange={(e) => set({ page_count: Number(e.target.value) })} />
        </label>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">장소</span>
          {locations.length === 0 ? <span className="text-xs text-muted-foreground">장소 시트 없음 (만화 › 장소)</span> : (
            <ul className="flex flex-wrap gap-2" aria-label="장소">
              {locations.map((l) => {
                const on = form.location_ids?.includes(l.id) ?? false
                return (
                  <li key={l.id}>
                    <button type="button" aria-pressed={on} title={l.tags}
                      className="flex h-7 max-w-48 items-center rounded-[6px] border px-2 text-xs font-medium text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-pressed:border-primary aria-pressed:text-foreground"
                      onClick={() => set({ location_ids: on ? form.location_ids!.filter((x) => x !== l.id) : [...(form.location_ids ?? []), l.id] })}>
                      <span className="min-w-0 wrap-anywhere">{l.name}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
        <LlmPicker value={{ provider: form.provider ?? 'gemini', model: form.model }} labels={PROVIDERS} label="쓰는 모델" className="w-full"
          modelClassName="w-full" onChange={({ provider, model }) => set({ provider, model })} />
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" className="text-sm" disabled={!canGenerate} title={!form.situation.trim() ? '상황이 비어 있음' : leadless ? NO_LEAD : undefined}>
            <Sparkles />{s.beats ? '다시 만들기' : '이야기 흐름 만들기'}
          </Button>
          {!s.beats && <Button type="button" size="sm" variant="ghost" className="text-sm" disabled={busy || running} onClick={() => openJson(pretty(TEMPLATE))}>손으로 쓰기</Button>}
        </div>
        {leadless && <p role="alert" className="text-xs font-medium break-words text-destructive">{NO_LEAD}</p>}
        {errorList('form')}
        {run && (
          <RunRow run={run} jobs={jobs} doc={doc} kept="이야기 흐름은 그대로" writing="이야기 흐름 쓰는 중"
            stale="이야기 흐름이나 시트가 바뀐 뒤 끝남: 안 씀" onRetry={() => void generate(run.input)} />
        )}
        <ReplacedList label="바뀌기 전 이야기 흐름" doc={doc}
          items={s.beats_replaced.map((r) => ({ ...r, doc: r.beats, size: `흐름 ${r.beats.beats.length}개` }))} />
      </form>

      <section aria-label="이야기 흐름" className="flex min-w-0 flex-col gap-3">
        <DocHeader doc={doc} label="이야기 흐름 보기" status={status}
          accept={s.beats_status === 'review' && !edited && (
            <Button size="sm" className="ml-auto text-sm" disabled={busy || running} onClick={() => void doc.accept(s.beats_hash!)}><Check />확정</Button>
          )} />
        {mode === 'list' ? (
          <>
            {errorList('doc')}
            {s.beats && <BeatList beats={s.beats} names={names} />}
          </>
        ) : (
          <div className="flex flex-col gap-2">
            <SaveBar doc={doc} label="이야기 흐름 저장" disabled={busy || running || (!edited && !!s.beats)} saved={!!s.beats} revision={episode.revision} />
            <label htmlFor="beats-json" className="text-xs font-medium text-muted-foreground">
              JSON: cast_refs는 캐릭터 시트 id, id 없는 흐름은 저장할 때 id를 받음
            </label>
            <Textarea id="beats-json" spellCheck={false} rows={24} value={shownText} className="min-h-80 resize-y font-mono text-xs"
              onChange={(e) => setText(e.target.value)} />
          </div>
        )}
      </section>
    </div>
  )
}

function BeatList({ beats, names }: { beats: Beats; names: Map<number, string> }) {
  return (
    <ol className="flex flex-col gap-3">
      {beats.beats.map((b, i) => (
        <li key={b.id} className="flex gap-3 rounded-[10px] border bg-card p-3">
          <span className="w-5 shrink-0 text-xs font-medium text-muted-foreground tabular-nums">{i + 1}</span>
          <div className="flex min-w-0 flex-col gap-1">
            <p className="text-sm break-words">{b.summary}</p>
            {(b.scene_hint || b.purpose) && (
              <p className="text-xs font-medium text-muted-foreground break-words">{[b.scene_hint, b.purpose].filter(Boolean).join(' · ')}</p>
            )}
            {(b.cast_refs?.length ?? 0) > 0 && (
              <p className="text-xs text-muted-foreground">{b.cast_refs!.map((id) => names.get(id) ?? `#${id}`).join(' · ')}</p>
            )}
          </div>
        </li>
      ))}
    </ol>
  )
}

/** Why the run's answers were sent back for repair. */
const refused = (run: Run) =>
  ((run.usage?.calls as { refused?: string[] }[] | undefined) ?? []).flatMap((c) => c.refused ?? [])

/** Seconds across the answered calls (a repair makes two). */
const callSeconds = (usage: Record<string, unknown>) =>
  ((usage.calls as { seconds?: number }[] | undefined) ?? []).reduce((t, c) => t + (c.seconds ?? 0), 0).toFixed(1)

/** What both stages share: the busy flag, errors shown beside what raised them (the form's under
 *  Generate, the document's under Save or Accept), the JSON draft of the stage's document, and
 *  cancel, save and accept. */
function useStage(episode: Episode, onServer: (e: Episode) => void, stage: 'beats' | 'pages' | 'panels', stored: unknown, fallback: string) {
  const [mode, setMode] = useState<'list' | 'json'>('list')
  const [text, setText] = useState<string | null>(null) // the JSON being edited; null: the stored document
  const [errors, setErrors] = useState<{ at: 'form' | 'doc'; lines: string[] } | null>(null)
  const [busy, setBusy] = useState(false)
  const storedText = stored ? pretty(stored) : ''
  const shownText = text ?? (storedText || fallback)
  const edited = text !== null && text !== storedText
  const fail = (at: 'form' | 'doc', lines: string[]) => setErrors({ at, lines })

  async function act(fn: () => Promise<void>) {
    setBusy(true)
    setErrors(null)
    try { await fn() } finally { setBusy(false) }
  }
  /** A server answer: the episode it returns joins the editor, or its errors show beside `at`. */
  const land = (at: 'form' | 'doc', r: { data?: unknown; error?: unknown }) => {
    if (r.error || !r.data) {
      fail(at, pathErrors(detail(r.error)))
      return false
    }
    onServer(r.data as Episode)
    return true
  }
  const cancel = (run: Run) => act(async () => {
    land('form', await api.POST('/comics/{id}/runs/{run_id}/cancel', { params: { path: { id: episode.id, run_id: run.id } } }))
  })
  const save = () => act(async () => {
    const sent = shownText
    let value: Record<string, unknown> | null
    try {
      value = JSON.parse(sent)
    } catch (e) {
      return fail('doc', [`JSON 오류: ${(e as Error).message}`])
    }
    const params = { path: { id: episode.id } }
    const r = stage === 'beats'
      ? await api.PUT('/comics/{id}/beats', { params, body: { expected_revision: episode.revision, beats: value } })
      : stage === 'pages'
        ? await api.PUT('/comics/{id}/page-split', { params, body: { expected_revision: episode.revision, split: value } })
        : await api.PUT('/comics/{id}/panel-script', { params, body: { expected_revision: episode.revision, panels: value } })
    if (land('doc', r)) setText((t) => (t === sent ? null : t)) // text typed while saving stays a draft
  })
  const accept = (hash: string, replace: string[] = []) => act(async () => {
    land('doc', await api.POST('/comics/{id}/stages/{stage}/accept', {
      params: { path: { id: episode.id, stage } },
      body: { expected_revision: episode.revision, input_hash: hash, replace, layouts: [] },
    }))
  })
  const openJson = (content: string | null) => { setMode('json'); setText(content); setErrors(null) }
  const errorList = (at: 'form' | 'doc') => errors?.at === at && (
    <ul role="alert" aria-label="오류" className="space-y-0.5 text-xs font-medium text-destructive">
      {errors.lines.map((e) => <li key={e} className="break-words">{e}</li>)}
    </ul>
  )
  return { mode, setMode, setText, shownText, edited, busy, act, fail, land, cancel, save, accept, openJson, errorList, setErrors }
}
type Stage = ReturnType<typeof useStage>

/** A stage's latest run: where it stands, with cancel; why it failed or was sent back; Retry. */
function RunRow({ run, jobs, doc, kept, writing, stale, onRetry }: {
  run: Run; jobs: Map<number, JobState>; doc: Stage; kept: string; writing: string; stale: string; onRetry: () => void
}) {
  const running = run.status === 'running'
  const job = jobs.get(run.job_id)
  const status = run.cancelling ? '취소하는 중: 모델이 답하면 멈춤'
    : running ? job?.status === 'running' ? writing : '대기열'
    : run.status === 'failed' ? `실패: ${kept}`
    : run.status === 'cancelled' ? `취소됨: ${kept}`
    : run.status === 'stale' ? stale
    : `${String(run.usage?.model ?? run.input.provider).split('/').at(-1)}가 씀${run.usage ? ` · ${callSeconds(run.usage)}초` : ''}`
  return (
    <div className="flex flex-col gap-2">
      <div className={`relative flex h-7 items-center gap-2 overflow-hidden rounded-[6px] border pl-3 text-xs font-medium ${run.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>
        {running && <span aria-hidden className="absolute inset-y-0 left-0 w-1/3 animate-pulse bg-primary/25" />}
        <span role="status" className="relative min-w-0 wrap-anywhere" title={status}>{status}</span>
        {running && !run.cancelling && (
          <button type="button" aria-label={`작업 ${run.job_id} 취소`} className="relative ml-auto grid h-7 w-7 place-items-center hover:text-foreground"
            onClick={() => void doc.cancel(run)}>
            <X className="size-3.5" />
          </button>
        )}
      </div>
      {run.status === 'failed' && run.error && <p className="text-xs font-medium break-words text-destructive">{run.error}</p>}
      {/* The document stands; the next render asks again and fails with the same reason until it is freed. */}
      {run.warning && <p className="text-xs font-medium break-words text-muted-foreground">GPU 아직 안 풀림: {run.warning}</p>}
      {refused(run).length > 0 && run.status !== 'failed' && (
        <p className="text-xs break-words text-muted-foreground">첫 답을 한 번 돌려보냄: {refused(run).join('; ')}</p>
      )}
      {/* A failure never switches provider by itself: retrying is the user's choice. */}
      {(run.status === 'failed' || run.status === 'cancelled') && (
        <Button type="button" size="sm" variant="secondary" className="self-start text-sm" disabled={doc.busy} onClick={onRetry}>다시 시도</Button>
      )}
      {run.status === 'stale' && run.result && (
        <Button type="button" size="sm" variant="secondary" className="self-start text-sm" onClick={() => doc.openJson(pretty(run.result))}>그 결과를 JSON으로 열기</Button>
      )}
    </div>
  )
}

/** Overwritten documents, newest first; opening one and saving it restores it. */
function ReplacedList({ label, items, doc }: {
  label: string; items: { source: keyof typeof SOURCES; at: string; size: string; doc: unknown }[]; doc: Stage
}) {
  if (!items.length) return null
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <ul aria-label={label} className="flex flex-col">
        {items.map((r) => (
          <li key={r.at} className="flex h-7 items-center gap-2 text-xs text-muted-foreground">
            <span className="min-w-0 wrap-anywhere">{SOURCES[r.source]} · {r.size} · {new Date(r.at).toLocaleTimeString()}</span>
            <Button type="button" size="sm" variant="ghost" className="ml-auto h-7 text-xs" onClick={() => doc.openJson(pretty(r.doc))}>
              <FileJson />열기
            </Button>
          </li>
        ))}
      </ul>
    </div>
  )
}

function DocHeader({ doc, label, status, accept }: { doc: Stage; label: string; status: string; accept: ReactNode }) {
  return (
    <div className="sticky top-0 z-10 flex flex-wrap items-center gap-2 bg-background pb-1">
      <div role="group" aria-label={label} className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
        {(['list', 'json'] as const).map((m) => (
          <button key={m} type="button" aria-pressed={doc.mode === m}
            className="flex items-center gap-1 rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => doc.setMode(m)}>
            {m === 'list' ? <><List className="size-3.5" />목록</> : <><FileJson className="size-3.5" />JSON</>}
          </button>
        ))}
      </div>
      <span className="text-xs font-medium text-muted-foreground">{status}</span>
      {/* Last, so it going away after a click moves nothing under the pointer. */}
      {accept}
    </div>
  )
}

/** Save and Revert, above the document so a long one never pushes them or their errors out of view. */
function SaveBar({ doc, label, disabled, saved, revision }: { doc: Stage; label: string; disabled: boolean; saved: boolean; revision: number }) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" className="text-sm" disabled={disabled} onClick={() => void doc.save()}>{label}</Button>
        <Button size="sm" variant="ghost" className="text-sm" disabled={!doc.edited} onClick={() => { doc.setText(null); doc.setErrors(null) }}>되돌리기</Button>
        <span className="text-xs font-medium text-muted-foreground">{doc.edited ? '저장 안 됨' : saved ? `저장됨 · ${revision}판` : ''}</span>
      </div>
      {doc.errorList('doc')}
    </>
  )
}

const pageList = (ns: number[]) => `${ns.join(', ')}쪽`
const span = (a: number, b: number) => (a === b ? `${a}쪽` : `${a}–${b}쪽`)

const parseSplit = (text: string): Split | null => {
  try {
    const v = JSON.parse(text)
    return v && Array.isArray(v.pages) && v.pages.every((p: SplitPage) => p && Array.isArray(p.beat_ids)) ? v : null
  } catch {
    return null
  }
}

function planText(p: components['schemas']['SplitPlan']) {
  const parts = [
    p.added.length > 0 && `${pageList(p.added)} 빈 틀로 추가`,
    p.rebuilt.length > 0 && `작업 없는 ${pageList(p.rebuilt)} 틀 다시 만듦`,
    p.removed.length > 0 && `${pageList(p.removed.map((r) => r.page))} 뺌${p.removed.some((r) => r.edited) ? ' (고친 쪽은 되살릴 수 있게 보관)' : ''}`,
  ].filter(Boolean)
  return parts.length ? `확정하면: ${parts.join(' · ')}. 작업한 쪽은 그대로.` : '확정해도 모든 쪽이 그대로.'
}

/** The script's second stage: the accepted beats to an exact number of pages, each with its side,
 *  beats, panel count and, before a page turn, a hook. Accepting it makes the pages. */
function PagesStage({ episode, jobs, onServer, onReload, className }: StageProps & { className: string }) {
  const s = episode.script
  const run = s.split_run
  const beats = s.beats?.beats ?? []
  const beatsReady = s.beats_status === 'accepted'
  // As the beats form: untouched, it follows the latest run's input.
  const [draft, setDraft] = useState<PagesInput | null>(null)
  const form: PagesInput = draft ?? run?.input ?? {
    page_count: s.beats_run?.input.page_count ?? episode.pages.length,
    provider: s.beats_run?.input.provider ?? 'gemini',
    model: s.beats_run?.input.model ?? null,
  }
  const set = (patch: Partial<PagesInput>) => setDraft((f) => ({ ...(f ?? form), ...patch }))
  const doc = useStage(episode, onServer, 'pages', s.split, '')
  const { mode, setText, shownText, edited, busy, act, fail, land, errorList, openJson } = doc
  const running = run?.status === 'running'

  const generate = (input: PagesInput) => act(async () => {
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id: episode.id } },
      body: { expected_revision: episode.revision, request_id: crypto.randomUUID(), stage: 'pages', input },
    })
    if (error || !data) return fail('form', pathErrors(detail(error)))
    setDraft((d) => (d === input ? null : d))
    await onReload()
  })
  const restore = (removedId: string) => act(async () => {
    land('form', await api.POST('/comics/{id}/removed-pages/{removed_id}/restore', {
      params: { path: { id: episode.id, removed_id: removedId } },
      body: { expected_revision: episode.revision },
    }))
  })

  // The cards edit the JSON draft, so the cards and the text never disagree.
  const parsed = parseSplit(shownText)
  const edit = (fn: (pages: SplitPage[]) => SplitPage[]) => { if (parsed) setText(pretty({ ...parsed, pages: fn(parsed.pages) })) }
  const order = new Map(beats.map((b, i) => [b.id!, i]))
  const byOrder = (a: string, b: string) => (order.get(a) ?? beats.length) - (order.get(b) ?? beats.length)
  const toggleBeat = (pi: number, id: string) => edit((pages) => carried(pages.map((p, i) => (i !== pi ? p : {
    ...p, beat_ids: p.beat_ids.includes(id) ? p.beat_ids.filter((x) => x !== id) : [...p.beat_ids, id].sort(byOrder),
  }))))
  const editPage = (pi: number, patch: Partial<SplitPage>) => edit((pages) => pages.map((p, i) => (i === pi ? { ...p, ...patch } : p)))

  const removing = (s.split_plan?.removed ?? []).filter((r) => r.edited)
  const canAccept = s.split_status === 'review' && !edited && beatsReady && s.split_errors.length === 0
  const status = s.split_status === 'empty' ? (beatsReady ? '쪽 나누기 없음' : '이야기 흐름 확정이 먼저')
    : s.split_status === 'accepted' ? '확정: 쪽이 이것으로 만들어짐'
    : s.split_errors.length > 0 ? '이야기 흐름과 안 맞음: 고치거나 다시 만들기'
    : !beatsReady ? '이야기 흐름이 바뀜: 흐름을 확정한 뒤 다시 확정'
    : s.split_edited ? '확정 뒤 바뀜: 다시 확정'
    : '검토: 고친 뒤 확정'
  const count = form.page_count
  const have = episode.pages.length
  const countOk = Number.isInteger(count) && count >= 1 && count <= MAX_PAGES
  // Every way to submit (the button, Enter in the field) goes through this one guard.
  const canGenerate = !busy && !running && beatsReady && countOk
  const submit = () => { if (canGenerate) void generate(form) }

  return (
    <div className={`${className} min-w-0 flex-col gap-4`}>
      <form noValidate aria-label="쪽 나누기 만들기" className="flex flex-col gap-4"
        onSubmit={(e) => { e.preventDefault(); submit() }}>
        <label className="flex w-28 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">쪽 수 (1–{MAX_PAGES})</span>
          <Input type="number" min={1} max={MAX_PAGES} value={count} className="h-8 text-sm tabular-nums"
            onChange={(e) => set({ page_count: Number(e.target.value) })} />
        </label>
        {countOk && count !== have && (
          <p className="text-xs text-muted-foreground">
            지금 {have}쪽: {count}쪽으로 확정하면 {count < have ? `${span(count + 1, have)} 뺌` : `${span(have + 1, count)} 추가`}. 작업한 쪽은 확인해야 빠짐.
          </p>
        )}
        <LlmPicker value={{ provider: form.provider ?? 'gemini', model: form.model }} labels={PROVIDERS} label="쓰는 모델" className="w-full"
          modelClassName="w-full" onChange={({ provider, model }) => set({ provider, model })} />
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" className="text-sm" disabled={!canGenerate}>
            <Sparkles />{s.split ? '다시 만들기' : '쪽 나누기 만들기'}
          </Button>
          {!s.split && (
            <Button type="button" size="sm" variant="ghost" className="text-sm" disabled={busy || running || !beats.length || !countOk}
              onClick={() => openJson(pretty(handSplit(beats, count, episode.pages.map((p) => p.id))))}>손으로 쓰기</Button>
          )}
        </div>
        {errorList('form')}
        {run && (
          <RunRow run={run} jobs={jobs} doc={doc} kept="쪽 나누기는 그대로" writing="쪽 나누기 쓰는 중"
            stale="이야기 흐름이나 시트가 바뀐 뒤 끝남: 안 씀" onRetry={() => void generate(run.input)} />
        )}
        <ReplacedList label="바뀌기 전 쪽 나누기" doc={doc}
          items={s.split_replaced.map((r) => ({ ...r, doc: r.split, size: `${r.split.pages.length}쪽` }))} />
        {/* Edited pages an accepted split removed; Put back adds them after the last page. */}
        {s.split_removed.length > 0 && (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-muted-foreground">쪽 나누기로 빠진 쪽</span>
            <ul aria-label="쪽 나누기로 빠진 쪽" className="flex flex-col">
              {s.split_removed.map((r) => (
                <li key={r.id} className="flex min-h-7 items-center gap-2 text-xs text-muted-foreground">
                  <span className="break-words">
                    {r.pages.map((p) => `${p.page}쪽 (컷 ${p.panels}, 그림 ${p.images})`).join(', ')} · {new Date(r.at).toLocaleTimeString()}
                  </span>
                  <Button type="button" size="sm" variant="ghost" className="ml-auto h-7 text-xs" disabled={busy} onClick={() => void restore(r.id)}>
                    <RotateCcw />되살리기
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </form>

      <section aria-label="쪽 나누기" className="flex min-w-0 flex-col gap-3">
        <DocHeader doc={doc} label="쪽 나누기 보기" status={status}
          accept={canAccept && (
            <Button size="sm" className="ml-auto text-sm" disabled={busy || running} onClick={() => void doc.accept(s.split_hash!, removing.map((r) => r.page_id))}>
              <Check />{removing.length ? `확정하고 ${pageList(removing.map((r) => r.page))} 빼기` : '확정'}
            </Button>
          )} />
        {canAccept && s.split_plan && <p className="text-xs text-muted-foreground">{planText(s.split_plan)}</p>}
        {!edited && s.split_errors.length > 0 && (
          <ul aria-label="확정할 수 없는 이유" className="space-y-0.5 text-xs font-medium text-destructive">
            {s.split_errors.map((e) => <li key={e} className="break-words">{e}</li>)}
          </ul>
        )}
        {mode === 'list' ? (
          <>
            {/* Shown while there is a split, so a first edit moves no card under the pointer. */}
            {edited || s.split
              ? <SaveBar doc={doc} label="쪽 나누기 저장" disabled={busy || running || !edited} saved={!!s.split} revision={episode.revision} />
              : errorList('doc')}
            {parsed ? <SplitCards pages={parsed.pages} beats={beats} onBeat={toggleBeat} onPage={editPage} />
              : shownText && <p className="text-sm text-muted-foreground">쪽 나누기로 읽히지 않는 JSON: JSON에서 고치기</p>}
          </>
        ) : (
          <div className="flex flex-col gap-2">
            <SaveBar doc={doc} label="쪽 나누기 저장" disabled={busy || running || !edited} saved={!!s.split} revision={episode.revision} />
            <label htmlFor="split-json" className="text-xs font-medium text-muted-foreground">
              JSON: beat_ids는 흐름 id, i번째 쪽은 에피소드 i번째 쪽의 id를 씀, id 없는 쪽은 새 쪽
            </label>
            <Textarea id="split-json" spellCheck={false} rows={24} value={shownText} className="min-h-80 resize-y font-mono text-xs"
              onChange={(e) => setText(e.target.value)} />
          </div>
        )}
      </section>
    </div>
  )
}

/** The pages in reading order, each editable: summary, panel count and which beats it takes (a
 *  beat on consecutive pages carries over). Emphasis and the turn hook are shown; JSON edits them. */
function SplitCards({ pages, beats, onBeat, onPage }: {
  pages: SplitPage[]; beats: Beat[]; onBeat: (page: number, beat: string) => void; onPage: (page: number, patch: Partial<SplitPage>) => void
}) {
  const n = pages.length
  const at = new Map(beats.map((b, i) => [b.id!, i]))
  return (
    <ol className="flex flex-col gap-3">
      {pages.map((p, i) => (
        <li key={p.id ?? i} className="flex flex-col gap-2 rounded-[10px] border bg-card p-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="text-sm font-medium">{i + 1}쪽</span>
            <span className="text-xs font-medium text-muted-foreground">{SIDE[sideOf(i)]}{turns(i, n) ? ' · 다음에 넘김' : i === n - 1 ? ' · 마지막 쪽' : ''}</span>
            <label className="ml-auto flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              컷
              <Input type="number" min={1} max={MAX_PANELS} value={p.target_panel_count} className="h-8 w-16 text-sm tabular-nums"
                onChange={(e) => onPage(i, { target_panel_count: Number(e.target.value) })} />
            </label>
          </div>
          <Textarea aria-label={`${i + 1}쪽 요약`} rows={2} value={p.summary ?? ''} className="min-h-14 resize-y text-sm"
            onChange={(e) => onPage(i, { summary: e.target.value })} />
          <div role="group" aria-label={`${i + 1}쪽 이야기 흐름`} className="flex flex-wrap gap-1">
            {beats.map((b, bi) => (
              <button key={b.id} type="button" aria-pressed={p.beat_ids.includes(b.id!)} aria-label={`흐름 ${bi + 1}: ${b.summary}`} title={b.summary}
                className="h-7 min-w-7 rounded-[6px] border px-1.5 text-xs font-medium text-muted-foreground tabular-nums hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-primary-foreground"
                onClick={() => onBeat(i, b.id!)}>
                {bi + 1}
              </button>
            ))}
          </div>
          <ul className="flex flex-col gap-0.5">
            {p.beat_ids.map((id) => (
              <li key={id} className="text-xs break-words text-muted-foreground">
                <span className="font-medium tabular-nums">{at.has(id) ? at.get(id)! + 1 : '?'}</span>{' '}
                {beats[at.get(id) ?? -1]?.summary ?? '없는 흐름'}{p.continued_beat_ids?.includes(id) ? ` (${i}쪽에서 이어짐)` : ''}
              </li>
            ))}
          </ul>
          {p.emphasis_hint && <p className="text-xs font-medium break-words text-muted-foreground">강조: {p.emphasis_hint}</p>}
          {turns(i, n) && <p className="text-xs font-medium break-words text-muted-foreground">넘김 장치: {p.turn_hook || '없음'}</p>}
        </li>
      ))}
    </ol>
  )
}

const PICK = 'h-8 min-w-0 rounded-lg border border-input bg-background px-2 text-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none'
const SIDE: Record<string, string> = { left: '왼쪽', right: '오른쪽' }
const EMOTION: Record<string, string> = { normal: '보통', shout: '외침', thought: '생각', whisper: '속삭임', narration: '내레이션' }

const parsePanels = (text: string): PanelsDoc | null => {
  try {
    const v = JSON.parse(text)
    const ok = v && Array.isArray(v.scenes) && Array.isArray(v.panels)
      && v.panels.every((p: PanelScript) => p && Array.isArray(p.lines) && Array.isArray(p.sfx) && Array.isArray(p.cast_refs))
    return ok ? { extras: [], ...v } : null
  } catch {
    return null
  }
}

// A hand-written script starts within the craft rules: the scene opens wide, no shot runs three times,
// each page's first panel dominates.
const HAND_SHOTS = ['wide', 'bust', 'close_up', 'cowboy', 'full_body'] as const

/** A panel script to start from by hand: each page of the split with its panel count, panel i
 *  keeping the id of the page's frame i, all in the episode's first scene (or a new one). */
function handPanels(episode: Episode): PanelsDoc | null {
  const split = episode.script.split
  if (!split) return null
  const scene = episode.scenes[0] ?? { id: crypto.randomUUID(), location_id: null, lighting_tags: '', time_tags: '' }
  const panels = split.pages.flatMap((sp) => {
    const frames = [...(episode.pages.find((p) => p.id === sp.id)?.panels ?? [])].sort((a, b) => a.order - b.order)
    return Array.from({ length: sp.target_panel_count }, (_, i): PanelScript => ({
      id: frames[i]?.id ?? crypto.randomUUID(), page_id: sp.id!, order: i, scene_id: scene.id, cast_refs: [],
      shot: HAND_SHOTS[i % HAND_SHOTS.length], angle: 'eye_level', action_tags: '', composition: '', visual_tags: '', emphasis: i === 0 ? 0.9 : 0.5,
      continues_from: null, lines: [], sfx: [], prose: '',
    }))
  })
  return { version: 1, scenes: [{ ...scene, staging: scene.staging ?? [], setting: scene.setting ?? '' }], extras: [], panels, settled: [] }
}

/** The script's third stage: the accepted split to every panel of the episode in one call, with
 *  its scenes, extras, camera, tags, Korean lines and sounds. Accepting writes it into the pages. */
function PanelsStage({ episode, jobs, onServer, onReload, className }: StageProps & { className: string }) {
  const s = episode.script
  const run = s.panels_run
  const splitReady = s.split_status === 'accepted'
  const [draft, setDraft] = useState<PanelsInput | null>(null)
  const form: PanelsInput = draft ?? run?.input ?? {
    provider: s.split_run?.input.provider ?? s.beats_run?.input.provider ?? 'gemini',
    model: s.split_run?.input.model ?? s.beats_run?.input.model ?? null,
  }
  const doc = useStage(episode, onServer, 'panels', s.panels, '')
  const { mode, setText, shownText, edited, busy, act, fail, errorList, openJson } = doc
  const running = run?.status === 'running'
  const limits = episode.settings

  const generate = (input: PanelsInput) => act(async () => {
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id: episode.id } },
      body: { expected_revision: episode.revision, request_id: crypto.randomUUID(), stage: 'panels', input },
    })
    if (error || !data) return fail('form', pathErrors(detail(error)))
    setDraft((d) => (d === input ? null : d))
    await onReload()
  })

  // The cards edit the JSON draft, so the cards and the text never disagree.
  const parsed = parsePanels(shownText)
  const editPanel = (id: string, fn: (p: PanelScript) => PanelScript) => {
    if (parsed) setText(pretty({ ...parsed, panels: parsed.panels.map((p) => (p.id === id ? fn(p) : p)) }))
  }

  const total = (s.split?.pages ?? []).reduce((n, p) => n + p.target_panel_count, 0)
  const pageCount = s.split?.pages.length ?? 0
  const canAccept = s.panels_status === 'review' && !edited && splitReady && s.panels_errors.length === 0
  const status = s.panels_status === 'empty' ? (splitReady ? '컷 대본 없음' : '쪽 나누기 확정이 먼저')
    : s.panels_status === 'accepted' ? '확정: 쪽에 들어감'
    : s.panels_errors.length > 0 ? '이대로는 확정 못 함: 고치거나 다시 만들기'
    : !splitReady ? '쪽 나누기가 바뀜: 그것을 확정한 뒤 다시 확정'
    : s.panels_edited ? '확정 뒤 바뀜: 다시 확정'
    : '검토: 고친 뒤 확정'
  const canGenerate = !busy && !running && splitReady
  const budget = run?.budget as { prompt: number; output: number; context: number } | null | undefined
  const answered = ((run?.usage?.calls as { tokens_out?: number | null }[] | undefined) ?? []).at(-1)

  return (
    <div className={`${className} min-w-0 flex-col gap-4`}>
      <form noValidate aria-label="컷 대본 만들기" className="flex flex-col gap-4"
        onSubmit={(e) => { e.preventDefault(); if (canGenerate) void generate(form) }}>
        {splitReady && <p className="text-sm tabular-nums">{pageCount}쪽 · 컷 {total}개 · 한 번에 씀</p>}
        <p className="text-xs text-muted-foreground tabular-nums">
          대사 한 줄 {limits.max_chars}자, 컷당 {limits.bubbles_per_panel}개까지 (에피소드 설정). 넘으면 한 번 돌려보내고 그다음엔 거절.
        </p>
        <LlmPicker value={{ provider: form.provider ?? 'gemini', model: form.model }} labels={PROVIDERS} label="쓰는 모델" className="w-full"
          modelClassName="w-full" onChange={({ provider, model }) => setDraft({ provider, model })} />
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" className="text-sm" disabled={!canGenerate}>
            <Sparkles />{s.panels ? '다시 만들기' : '컷 대본 만들기'}
          </Button>
          {!s.panels && (
            <Button type="button" size="sm" variant="ghost" className="text-sm" disabled={busy || running || !s.split}
              onClick={() => openJson(pretty(handPanels(episode)))}>손으로 쓰기</Button>
          )}
        </div>
        {errorList('form')}
        {run && (
          <RunRow run={run} jobs={jobs} doc={doc} kept="컷 대본은 그대로" writing="컷 대본 쓰는 중"
            stale="쪽 나누기·시트·제한이 바뀐 뒤 끝남: 안 씀" onRetry={() => void generate(run.input)} />
        )}
        {budget && (
          <p className="text-xs text-muted-foreground tabular-nums">
            토큰: 최대 프롬프트 {budget.prompt.toLocaleString()} + 답 {budget.output.toLocaleString()} / {budget.context.toLocaleString()}
            {answered?.tokens_out != null ? ` · 답에 ${answered.tokens_out.toLocaleString()} 씀` : ''}
          </p>
        )}
        <ReplacedList label="바뀌기 전 컷 대본" doc={doc}
          items={s.panels_replaced.map((r) => ({ ...r, doc: r.panels, size: `컷 ${r.panels.panels.length}개` }))} />
      </form>

      <section aria-label="컷 대본" className="flex min-w-0 flex-col gap-3">
        <DocHeader doc={doc} label="컷 대본 보기" status={status}
          accept={canAccept && (
            <Button size="sm" className="ml-auto text-sm" disabled={busy || running} onClick={() => void doc.accept(s.panels_hash!)}><Check />확정</Button>
          )} />
        {/* Kept while editing, so a first card edit moves no card under the pointer. */}
        {s.panels_status === 'review' && s.panels_plan && (
          <p className="text-xs text-muted-foreground">
            확정하면 {pageList(s.panels_plan)}의 컷마다 태그·인물·장면·카메라·대사·효과음이 들어감. 틀과 그림은 그대로, 프롬프트가 바뀐 컷은 다시 그려야 함.
          </p>
        )}
        {!edited && s.panels_errors.length > 0 && (
          <ul aria-label="확정할 수 없는 이유" className="space-y-0.5 text-xs font-medium text-destructive">
            {s.panels_errors.map((e) => <li key={e} className="break-words">{e}</li>)}
          </ul>
        )}
        {!edited && <SettledNotices changes={s.panels?.settled ?? []} />}
        {!edited && <CraftReport craft={s.craft} />}
        {mode === 'list' ? (
          <>
            {edited || s.panels
              ? <SaveBar doc={doc} label="컷 대본 저장" disabled={busy || running || !edited} saved={!!s.panels} revision={episode.revision} />
              : errorList('doc')}
            {parsed ? <PanelCards doc={parsed} episode={episode} maxChars={limits.max_chars} onPanel={editPanel} />
              : shownText && <p className="text-sm text-muted-foreground">컷 대본으로 읽히지 않는 JSON: JSON에서 고치기</p>}
          </>
        ) : (
          <div className="flex flex-col gap-2">
            <SaveBar doc={doc} label="컷 대본 저장" disabled={busy || running || !edited} saved={!!s.panels} revision={episode.revision} />
            <label htmlFor="panels-json" className="text-xs font-medium text-muted-foreground">
              JSON: 컷 id는 들어갈 틀, cast_refs는 lead:&lt;시트 id&gt;와 extra:&lt;엑스트라 id&gt;, continues_from은 같은 장면·샷·앵글의 앞 컷
            </label>
            <Textarea id="panels-json" spellCheck={false} rows={24} value={shownText} className="min-h-80 resize-y font-mono text-xs"
              onChange={(e) => setText(e.target.value)} />
          </div>
        )}
      </section>
    </div>
  )
}

const TONE: Record<CraftTone, [string, string]> = {
  pass: ['통과', 'text-muted-foreground'], refused: ['거절', 'text-destructive'], notice: ['알림', 'text-foreground'], na: ['판단 못 함', 'text-muted-foreground'],
}

/** The panel script's manga-craft report (script.craft_report), a line per checklist row with what
 *  was measured. A failing row the script is refused for reads destructive; any other is a notice
 *  in plain foreground that blocks nothing. `pageId`: only that page (the layout gate). */
export function CraftReport({ craft, pageId }: { craft: Episode['script']['craft']; pageId?: string }) {
  const shown = pageId ? craft.filter((c) => c.page_id === pageId) : craft
  if (shown.length === 0) return null
  return (
    <section aria-label="작법 점검" className="flex flex-col gap-2">
      {!pageId && <span className="text-xs font-medium text-muted-foreground">작법 점검 · 알림은 확정을 막지 않음</span>}
      <div className="grid gap-2 sm:grid-cols-2">
        {shown.map((c) => (
          <ul key={c.page_id} aria-label={`${c.page}쪽 작법 점검`} className="flex flex-col gap-0.5 rounded-[10px] border bg-card p-3 text-xs">
            <li className="pb-0.5 text-sm font-medium">{c.page}쪽</li>
            {c.rows.map((r) => {
              const { label, text, tone } = craftLine(r as CraftRow)
              return (
                <li key={r.rule} className={`break-words tabular-nums ${TONE[tone][1]}`}>
                  <span className="font-medium">{TONE[tone][0]}</span> · {label} · {text}
                </li>
              )
            })}
          </ul>
        ))}
      </div>
    </section>
  )
}

/** The scenes and extras, then every page's panels in reading order: camera, cast, tags and the
 *  continuation link read here; a line's text and a sound's text are edited here, the rest in JSON. */
function PanelCards({ doc, episode, maxChars, onPanel }: {
  doc: PanelsDoc; episode: Episode; maxChars: number; onPanel: (id: string, fn: (p: PanelScript) => PanelScript) => void
}) {
  const leads = new Map(episode.sheets.filter((x) => x.kind === 'character').map((x) => [`lead:${x.id}`, x.name]))
  const places = new Map(episode.sheets.filter((x) => x.kind === 'location').map((x) => [x.id, x.name]))
  const extras = new Map(doc.extras.map((e) => [`extra:${e.id}`, e.name]))
  const who = (ref: string) => leads.get(ref) ?? extras.get(ref) ?? ref
  const sceneNo = new Map(doc.scenes.map((sc, i) => [sc.id, i + 1]))
  const pages = episode.script.split?.pages ?? []
  const pageNo = new Map(pages.map((p, i) => [p.id, i]))
  const groups = [
    ...pages.map((p, i) => ({
      key: p.id!, label: `${i + 1}쪽 · ${SIDE[sideOf(i)]}${turns(i, pages.length) ? ' · 다음에 넘김' : ''}`,
      panels: doc.panels.filter((x) => x.page_id === p.id).sort((a, b) => a.order - b.order),
    })),
    { key: 'stray', label: '쪽 나누기에 없는 쪽', panels: doc.panels.filter((x) => !pageNo.has(x.page_id)) },
  ].filter((g) => g.key !== 'stray' || g.panels.length > 0)
  const where = (id: string) => {
    const t = doc.panels.find((x) => x.id === id)
    return t && pageNo.has(t.page_id) ? `${pageNo.get(t.page_id)! + 1}쪽 ${t.order + 1}컷` : '대본에 없는 컷'
  }
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1 rounded-[10px] border bg-card p-3">
          <span className="text-xs font-medium text-muted-foreground">장면</span>
          <ol className="flex flex-col gap-1">
            {doc.scenes.map((sc, i) => (
              <li key={sc.id} className="text-xs break-words">
                <span className="font-medium">장면 {i + 1}</span>{sc.location_id != null && ` · ${places.get(sc.location_id) ?? `장소 #${sc.location_id}`}`}
                <span className="text-muted-foreground"> · {[sc.lighting_tags, sc.time_tags].filter(Boolean).join(' · ') || '태그 없음'}</span>
                {sc.setting && <span lang="en" className="block text-muted-foreground">{sc.setting}</span>}
              </li>
            ))}
          </ol>
        </div>
        <div className="flex flex-col gap-1 rounded-[10px] border bg-card p-3">
          <span className="text-xs font-medium text-muted-foreground">엑스트라 (에피소드 내내 같음)</span>
          {doc.extras.length === 0 ? <span className="text-xs text-muted-foreground">없음</span> : (
            <ul className="flex flex-col gap-1">
              {doc.extras.map((e) => (
                <li key={e.id} className="text-xs break-words"><span className="font-medium">{e.name}</span><span className="text-muted-foreground"> · {e.tags}</span></li>
              ))}
            </ul>
          )}
        </div>
      </div>
      {groups.map(({ key, label, panels }) => (
        <section key={key} aria-label={label} className="flex flex-col gap-2">
          <span className="text-sm font-medium">{label}</span>
          {panels.length === 0 && <p className="text-xs text-destructive">컷 없음</p>}
          {panels.map((p) => (
            <article key={p.id} aria-label={`${label}, ${p.order + 1}컷`} className="flex flex-col gap-2 rounded-[10px] border bg-card p-3">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="text-sm font-medium">{p.order + 1}컷</span>
                <span className="text-xs font-medium text-muted-foreground">
                  {SHOTS[p.shot] ?? p.shot} · {ANGLES[p.angle] ?? p.angle} · 장면 {sceneNo.get(p.scene_id) ?? '?'} · 강조 {p.emphasis}
                </span>
              </div>
              {p.continues_from && <p className="text-xs font-medium text-muted-foreground">{where(p.continues_from)}에서 이어짐</p>}
              <p className="text-xs break-words">{p.cast_refs.length ? p.cast_refs.map(who).join(' · ') : '인물 없음'}</p>
              {[p.action_tags, p.composition, p.visual_tags].some(Boolean) && (
                <p className="text-xs break-words text-muted-foreground">{[p.action_tags, p.composition, p.visual_tags].filter(Boolean).join(' · ')}</p>
              )}
              {p.prose && <p lang="en" aria-label="그림 설명" className="text-xs break-words">{p.prose}</p>}
              {p.lines.map((line, j) => {
                const n = codePoints((line.text ?? '').replace(/\n/g, ''))
                return (
                  <div key={line.id ?? j} className="flex flex-col gap-1">
                    <div className="flex items-baseline gap-2 text-xs font-medium text-muted-foreground">
                      <span className="break-words">{line.speaker_ref ? who(line.speaker_ref) : '내레이션'} · {EMOTION[line.emotion ?? 'normal'] ?? line.emotion}</span>
                      <span className={`ml-auto tabular-nums ${n > maxChars ? 'text-destructive' : ''}`}>{n}/{maxChars}</span>
                    </div>
                    <Input aria-label={`${label}, ${p.order + 1}컷, 대사 ${j + 1}`} value={line.text ?? ''} className="h-8 text-sm"
                      onChange={(e) => onPanel(p.id!, (q) => ({ ...q, lines: q.lines.map((l, k) => (k === j ? { ...l, text: e.target.value } : l)) }))} />
                  </div>
                )
              })}
              {p.sfx.length > 0 && (
                <div className="flex flex-col gap-1.5">
                  <span className="text-xs font-medium text-muted-foreground">효과음 · 크기와 내는 사람에 따라 놓임</span>
                  {p.sfx.map((x, k) => {
                    const at = `${label}, ${p.order + 1}컷, 효과음 ${k + 1}`
                    const edit = (patch: Partial<typeof x>) => onPanel(p.id!, (q) => ({ ...q, sfx: q.sfx.map((y, i) => (i === k ? { ...y, ...patch } : y)) }))
                    return (
                      <div key={x.id ?? k} className="flex flex-wrap items-center gap-2">
                        <Input aria-label={at} value={x.text} maxLength={12} className="h-8 w-28 text-sm" onChange={(e) => edit({ text: e.target.value })} />
                        <select aria-label={`${at} 크기`} className={PICK} value={x.size ?? 'medium'} onChange={(e) => edit({ size: e.target.value as SfxSize })}>
                          {(Object.keys(SFX_SIZES) as SfxSize[]).map((v) => <option key={v} value={v}>{SFX_SIZES[v]}</option>)}
                        </select>
                        <select aria-label={`${at} 내는 사람`} className={PICK} value={x.anchor ?? ''} onChange={(e) => edit({ anchor: e.target.value || null })}>
                          <option value="">동작</option>
                          {p.cast_refs.map((r) => <option key={r} value={r}>{who(r)}</option>)}
                          {x.anchor && !p.cast_refs.includes(x.anchor) && <option value={x.anchor}>{who(x.anchor)} (컷에 없음)</option>}
                        </select>
                      </div>
                    )
                  })}
                </div>
              )}
            </article>
          ))}
        </section>
      ))}
    </div>
  )
}

import { useQuery } from '@tanstack/react-query'
import { Check, FileJson, List, RotateCcw, Sparkles, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { api, errorText, locationsQuery, type Provider } from '../api'
import type { components } from '../api/schema'
import { CharacterChips } from '../CharacterChips'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { Textarea } from '../components/ui/textarea'
import { LlmPicker } from '../ExpandControls'
import type { JobState } from '../jobState'
import { MAX_PAGES, MAX_PANELS, SHOTS } from './doc'
import type { Episode } from './EpisodeEditor'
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

const MAX_SITUATION = 2000
const MAX_CAST = 8
// What leaves the machine, said where the choice is made. Nothing is translated for the local model.
const PROVIDERS: Record<Provider, string> = {
  gemini: 'Gemini (sends the situation to Google)', deepseek: 'DeepSeek (sends the situation to DeepSeek, China)', local: 'Local (stays on this PC)',
}
const SOURCES = { written: 'Written by hand', generated: 'A generated draft', accepted: 'Accepted' } as const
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

const STATUS = { empty: 'empty', review: 'to review', accepted: 'accepted' } as const

/** The Beats form as it stands: the user's draft, else the latest beats run's input, else empty. */
const beatsForm = (episode: Episode, draft: BeatsInput | null): BeatsInput => draft ?? episode.script.beats_run?.input ?? {
  situation: '', page_count: episode.pages.length, lead_ids: [], location_ids: [], provider: 'gemini', model: null,
}

/** The script, one stage at a time, each generated, edited and accepted before the next runs
 *  from it: a situation and its cast to story beats, then the beats to a page split. Both stages
 *  stay mounted, so a draft in either survives the switch. */
export function ScriptEditor({ step, setStep, ...props }: StageProps & { step: ScriptStep; setStep: (s: ScriptStep) => void }) {
  const s = props.episode.script
  const shown = (v: typeof step) => (step === v ? 'flex' : 'hidden')
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-4 lg:overflow-hidden">
      <div role="group" aria-label="Script stage" className="flex h-7 w-fit max-w-full shrink-0 overflow-x-auto rounded-[6px] bg-muted p-0.5">
        {([['beats', 'Beats', s.beats_status], ['pages', 'Page split', s.split_status], ['panels', 'Panels', s.panels_status]] as const).map(([v, label, st]) => (
          <button key={v} type="button" aria-pressed={step === v} aria-label={`${label}, ${STATUS[st]}`}
            className="rounded-[4px] px-2.5 text-xs font-medium whitespace-nowrap text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => setStep(v)}>
            {/* Three stages with their status overflow a phone; each stage's header states its own. */}
            {label}<span className="hidden sm:inline"> · {STATUS[st]}</span>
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
    setDraft((d) => (d === input ? null : d))
    await onReload()
  })

  const running = run?.status === 'running'
  const status = s.beats_status === 'empty' ? 'No beats yet: generate them, or write them by hand'
    : s.beats_status === 'accepted' ? 'Accepted: the page split runs from these'
    : s.beats_edited ? 'Changed since accepted: accept them again'
    : 'To review: edit them, then accept'
  const names = new Map(episode.sheets.filter((x) => x.kind === 'character').map((x) => [x.id, x.name]))
  const count = codePoints(form.situation)
  // Every way to submit (the button, Enter in a field, Ctrl+Enter) goes through this one guard.
  const canGenerate = !busy && !running && !!form.situation.trim() && count <= MAX_SITUATION
  const submit = () => { if (canGenerate) void generate(form) }

  return (
    <div className={`${className} min-h-0 min-w-0 flex-1 flex-col gap-6 lg:flex-row lg:overflow-hidden`}>
      <form noValidate aria-label="Situation" className="flex shrink-0 flex-col gap-4 lg:w-[400px] lg:overflow-y-auto"
        onSubmit={(e) => { e.preventDefault(); submit() }}>
        <div className="flex flex-col gap-1.5">
          <div className="flex items-baseline">
            <label htmlFor="situation" className="text-xs font-medium text-muted-foreground">Situation</label>
            <span className={`ml-auto text-xs font-medium tabular-nums ${count > MAX_SITUATION ? 'text-destructive' : 'text-muted-foreground'}`}>{count}/{MAX_SITUATION}</span>
          </div>
          <Textarea id="situation" rows={5} value={form.situation} className="min-h-28 resize-y text-sm"
            placeholder="비 오는 카페에서 두 친구가 오랜만에 만난다."
            onChange={(e) => set({ situation: e.target.value })}
            onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit() } }} />
        </div>
        <label className="flex w-28 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Pages (1–{MAX_PAGES})</span>
          <Input type="number" min={1} max={MAX_PAGES} value={form.page_count} className="h-8 text-sm tabular-nums"
            onChange={(e) => set({ page_count: Number(e.target.value) })} />
        </label>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Leads, in the order they appear (up to {MAX_CAST})</span>
          <CharacterChips value={form.lead_ids ?? []} max={MAX_CAST} onChange={(lead_ids) => set({ lead_ids })} />
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Locations (optional)</span>
          {locations.length === 0 ? <span className="text-xs text-muted-foreground">No location sheets yet: Comics → Locations.</span> : (
            <ul className="flex flex-wrap gap-2" aria-label="Locations">
              {locations.map((l) => {
                const on = form.location_ids?.includes(l.id) ?? false
                return (
                  <li key={l.id}>
                    <button type="button" aria-pressed={on} title={l.tags}
                      className="flex h-7 max-w-48 items-center rounded-[6px] border px-2 text-xs font-medium text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-pressed:border-primary aria-pressed:text-foreground"
                      onClick={() => set({ location_ids: on ? form.location_ids!.filter((x) => x !== l.id) : [...(form.location_ids ?? []), l.id] })}>
                      <span className="truncate">{l.name}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
        <LlmPicker value={{ provider: form.provider ?? 'gemini', model: form.model }} labels={PROVIDERS} label="Write with" className="w-full sm:w-80"
          onChange={({ provider, model }) => set({ provider, model })} />
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" className="text-sm" disabled={!canGenerate}>
            <Sparkles />{s.beats ? 'Generate again' : 'Generate beats'}
          </Button>
          {!s.beats && <Button type="button" size="sm" variant="ghost" className="text-sm" disabled={busy || running} onClick={() => openJson(pretty(TEMPLATE))}>Write by hand</Button>}
        </div>
        {errorList('form')}
        {run && (
          <RunRow run={run} jobs={jobs} doc={doc} kept="the beats stayed as they were" writing="Writing beats…"
            stale="Finished after the beats or sheets changed: not used" onRetry={() => void generate(run.input)} />
        )}
        <ReplacedList label="Replaced beats" doc={doc}
          items={s.beats_replaced.map((r) => ({ ...r, doc: r.beats, size: `${r.beats.beats.length} beat${r.beats.beats.length === 1 ? '' : 's'}` }))} />
      </form>

      <section aria-label="Beats" className="flex min-w-0 flex-1 flex-col gap-3 lg:max-w-[720px] lg:overflow-y-auto">
        <DocHeader doc={doc} label="Beats view" status={status}
          accept={s.beats_status === 'review' && !edited && (
            <Button size="sm" className="ml-auto text-sm" disabled={busy || running} onClick={() => void doc.accept(s.beats_hash!)}><Check />Accept</Button>
          )} />
        {mode === 'list' ? (
          <>
            {errorList('doc')}
            {s.beats ? <BeatList beats={s.beats} names={names} /> : <p className="text-sm text-muted-foreground">Beats appear here once generated or written.</p>}
          </>
        ) : (
          <div className="flex flex-col gap-2">
            <SaveBar doc={doc} label="Save beats" disabled={busy || running || (!edited && !!s.beats)} saved={!!s.beats} revision={episode.revision} />
            <label htmlFor="beats-json" className="text-xs font-medium text-muted-foreground">
              Beats as JSON: cast_refs are character sheet ids; a beat without an id gets one on save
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
      return fail('doc', [`JSON: ${(e as Error).message}`])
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
    <ul role="alert" aria-label="Errors" className="space-y-0.5 text-xs font-medium text-destructive">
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
  const status = run.cancelling ? 'Cancelling: the job stops when the model answers'
    : running ? job?.status === 'running' ? writing : 'Queued'
    : run.status === 'failed' ? `Failed: ${kept}`
    : run.status === 'cancelled' ? `Cancelled: ${kept}`
    : run.status === 'stale' ? stale
    : `Written by ${String(run.usage?.model ?? run.input.provider).split('/').at(-1)}${run.usage ? ` in ${callSeconds(run.usage)} s` : ''}`
  return (
    <div className="flex flex-col gap-2">
      <div className={`relative flex h-7 items-center gap-2 overflow-hidden rounded-[6px] border pl-3 text-xs font-medium ${run.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>
        {running && <span aria-hidden className="absolute inset-y-0 left-0 w-1/3 animate-pulse bg-primary/25" />}
        <span role="status" className="relative truncate" title={status}>{status}</span>
        {running && !run.cancelling && (
          <button type="button" aria-label={`Cancel job ${run.job_id}`} className="relative ml-auto grid h-7 w-7 place-items-center hover:text-foreground"
            onClick={() => void doc.cancel(run)}>
            <X className="size-3.5" />
          </button>
        )}
      </div>
      {run.status === 'failed' && run.error && <p className="text-xs font-medium break-words text-destructive">{run.error}</p>}
      {/* The document stands; the next render asks again and fails with the same reason until it is freed. */}
      {run.warning && <p className="text-xs font-medium break-words text-muted-foreground">GPU not released yet: {run.warning}</p>}
      {refused(run).length > 0 && run.status !== 'failed' && (
        <p className="text-xs break-words text-muted-foreground">The first answer was sent back once: {refused(run).join('; ')}</p>
      )}
      {/* A failure never switches provider by itself: retrying is the user's choice. */}
      {(run.status === 'failed' || run.status === 'cancelled') && (
        <Button type="button" size="sm" variant="secondary" className="self-start text-sm" disabled={doc.busy} onClick={onRetry}>Retry</Button>
      )}
      {run.status === 'stale' && run.result && (
        <Button type="button" size="sm" variant="secondary" className="self-start text-sm" onClick={() => doc.openJson(pretty(run.result))}>Open that result in JSON</Button>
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
            <span className="truncate">{SOURCES[r.source]} · {r.size} · {new Date(r.at).toLocaleTimeString()}</span>
            <Button type="button" size="sm" variant="ghost" className="ml-auto h-7 text-xs" onClick={() => doc.openJson(pretty(r.doc))}>
              <FileJson />Open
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
            {m === 'list' ? <><List className="size-3.5" />List</> : <><FileJson className="size-3.5" />JSON</>}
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
        <Button size="sm" variant="ghost" className="text-sm" disabled={!doc.edited} onClick={() => { doc.setText(null); doc.setErrors(null) }}>Revert</Button>
        <span className="text-xs font-medium text-muted-foreground">{doc.edited ? 'unsaved' : saved ? `saved · rev ${revision}` : ''}</span>
      </div>
      {doc.errorList('doc')}
    </>
  )
}

const pageList = (ns: number[]) => `page${ns.length === 1 ? '' : 's'} ${ns.join(', ')}`
const span = (a: number, b: number) => (a === b ? `page ${a}` : `pages ${a}–${b}`)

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
    p.added.length > 0 && `adds ${pageList(p.added)} as empty frames`,
    p.rebuilt.length > 0 && `re-frames ${pageList(p.rebuilt)}, which hold${p.rebuilt.length === 1 ? 's' : ''} no work yet`,
    p.removed.length > 0 && `removes ${pageList(p.removed.map((r) => r.page))}${p.removed.some((r) => r.edited) ? '; edited ones are kept to put back' : ''}`,
  ].filter(Boolean)
  return parts.length ? `Accepting ${parts.join('; ')}. Pages with work stay as they are.` : 'Accepting keeps every page as it is.'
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
  const status = s.split_status === 'empty' ? (beatsReady ? 'No page split yet: generate it, or write it by hand' : 'Accept the beats first: the split is made from them')
    : s.split_status === 'accepted' ? 'Accepted: the pages are made from it'
    : s.split_errors.length > 0 ? 'It no longer places the beats: fix it, or generate it again'
    : !beatsReady ? 'The beats changed: accept them, then this split again'
    : s.split_edited ? 'Changed since accepted: accept it again'
    : 'To review: edit it, then accept'
  const count = form.page_count
  const have = episode.pages.length
  const countOk = Number.isInteger(count) && count >= 1 && count <= MAX_PAGES
  // Every way to submit (the button, Enter in the field) goes through this one guard.
  const canGenerate = !busy && !running && beatsReady && countOk
  const submit = () => { if (canGenerate) void generate(form) }

  return (
    <div className={`${className} min-h-0 min-w-0 flex-1 flex-col gap-6 lg:flex-row lg:overflow-hidden`}>
      <form noValidate aria-label="Page split" className="flex shrink-0 flex-col gap-4 lg:w-[400px] lg:overflow-y-auto"
        onSubmit={(e) => { e.preventDefault(); submit() }}>
        <label className="flex w-28 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Pages (1–{MAX_PAGES})</span>
          <Input type="number" min={1} max={MAX_PAGES} value={count} className="h-8 text-sm tabular-nums"
            onChange={(e) => set({ page_count: Number(e.target.value) })} />
        </label>
        {countOk && count !== have && (
          <p className="text-xs text-muted-foreground">
            The episode has {have} page{have === 1 ? '' : 's'}: accepting a {count}-page split {count < have ? `leaves out ${span(count + 1, have)}` : `adds ${span(have + 1, count)}`}. A page with work goes only when you confirm it.
          </p>
        )}
        <LlmPicker value={{ provider: form.provider ?? 'gemini', model: form.model }} labels={PROVIDERS} label="Write with" className="w-full sm:w-80"
          onChange={({ provider, model }) => set({ provider, model })} />
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" className="text-sm" disabled={!canGenerate}>
            <Sparkles />{s.split ? 'Generate again' : 'Generate page split'}
          </Button>
          {!s.split && (
            <Button type="button" size="sm" variant="ghost" className="text-sm" disabled={busy || running || !beats.length || !countOk}
              onClick={() => openJson(pretty(handSplit(beats, count, episode.pages.map((p) => p.id))))}>Write by hand</Button>
          )}
        </div>
        {errorList('form')}
        {run && (
          <RunRow run={run} jobs={jobs} doc={doc} kept="the page split stayed as it was" writing="Writing the page split…"
            stale="Finished after the beats or sheets changed: not used" onRetry={() => void generate(run.input)} />
        )}
        <ReplacedList label="Replaced page splits" doc={doc}
          items={s.split_replaced.map((r) => ({ ...r, doc: r.split, size: `${r.split.pages.length} page${r.split.pages.length === 1 ? '' : 's'}` }))} />
        {/* Edited pages an accepted split removed; Put back adds them after the last page. */}
        {s.split_removed.length > 0 && (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-muted-foreground">Pages a split removed</span>
            <ul aria-label="Pages a split removed" className="flex flex-col">
              {s.split_removed.map((r) => (
                <li key={r.id} className="flex h-7 items-center gap-2 text-xs text-muted-foreground">
                  <span className="truncate">
                    {r.pages.map((p) => `Page ${p.page} (${p.panels} panel${p.panels === 1 ? '' : 's'}, ${p.images} image${p.images === 1 ? '' : 's'})`).join(', ')} · {new Date(r.at).toLocaleTimeString()}
                  </span>
                  <Button type="button" size="sm" variant="ghost" className="ml-auto h-7 text-xs" disabled={busy} onClick={() => void restore(r.id)}>
                    <RotateCcw />Put back
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </form>

      <section aria-label="Page split" className="flex min-w-0 flex-1 flex-col gap-3 lg:max-w-[720px] lg:overflow-y-auto">
        <DocHeader doc={doc} label="Page split view" status={status}
          accept={canAccept && (
            <Button size="sm" className="ml-auto text-sm" disabled={busy || running} onClick={() => void doc.accept(s.split_hash!, removing.map((r) => r.page_id))}>
              <Check />{removing.length ? `Accept, removing ${pageList(removing.map((r) => r.page))}` : 'Accept'}
            </Button>
          )} />
        {canAccept && s.split_plan && <p className="text-xs text-muted-foreground">{planText(s.split_plan)}</p>}
        {!edited && s.split_errors.length > 0 && (
          <ul aria-label="Why it cannot be accepted" className="space-y-0.5 text-xs font-medium text-destructive">
            {s.split_errors.map((e) => <li key={e} className="break-words">{e}</li>)}
          </ul>
        )}
        {mode === 'list' ? (
          <>
            {/* Shown while there is a split, so a first edit moves no card under the pointer. */}
            {edited || s.split
              ? <SaveBar doc={doc} label="Save page split" disabled={busy || running || !edited} saved={!!s.split} revision={episode.revision} />
              : errorList('doc')}
            {parsed ? <SplitCards pages={parsed.pages} beats={beats} onBeat={toggleBeat} onPage={editPage} />
              : <p className="text-sm text-muted-foreground">{shownText ? 'The JSON does not read as a page split: fix it in JSON.' : 'Pages appear here once generated or written.'}</p>}
          </>
        ) : (
          <div className="flex flex-col gap-2">
            <SaveBar doc={doc} label="Save page split" disabled={busy || running || !edited} saved={!!s.split} revision={episode.revision} />
            <label htmlFor="split-json" className="text-xs font-medium text-muted-foreground">
              Page split as JSON: beat_ids are the beats' ids; page i keeps the id of the episode's page i, and a page without an id is a new one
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
            <span className="text-sm font-medium">Page {i + 1}</span>
            <span className="text-xs font-medium text-muted-foreground">{sideOf(i)}{turns(i, n) ? ' · page turn after' : i === n - 1 ? ' · last page' : ''}</span>
            <label className="ml-auto flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              Panels
              <Input type="number" min={1} max={MAX_PANELS} value={p.target_panel_count} className="h-8 w-16 text-sm tabular-nums"
                onChange={(e) => onPage(i, { target_panel_count: Number(e.target.value) })} />
            </label>
          </div>
          <Textarea aria-label={`Page ${i + 1} summary`} rows={2} value={p.summary ?? ''} className="min-h-14 resize-y text-sm"
            onChange={(e) => onPage(i, { summary: e.target.value })} />
          <div role="group" aria-label={`Page ${i + 1} beats`} className="flex flex-wrap gap-1">
            {beats.map((b, bi) => (
              <button key={b.id} type="button" aria-pressed={p.beat_ids.includes(b.id!)} aria-label={`Beat ${bi + 1}: ${b.summary}`} title={b.summary}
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
                {beats[at.get(id) ?? -1]?.summary ?? 'not one of the beats'}{p.continued_beat_ids?.includes(id) ? ` (carried over from page ${i})` : ''}
              </li>
            ))}
          </ul>
          {p.emphasis_hint && <p className="text-xs font-medium break-words text-muted-foreground">Emphasis: {p.emphasis_hint}</p>}
          {turns(i, n) && <p className="text-xs font-medium break-words text-muted-foreground">Turn hook: {p.turn_hook || 'none'}</p>}
        </li>
      ))}
    </ol>
  )
}

const ANGLES: Record<PanelScript['angle'], string> = { eye_level: 'eye level', above: 'from above', below: 'from below', dutch: 'dutch angle' }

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
      shot: 'bust', angle: 'eye_level', action_tags: '', composition: '', visual_tags: '', emphasis: 0.5,
      continues_from: null, lines: [], sfx: [],
    }))
  })
  return { version: 1, scenes: [{ ...scene, staging: scene.staging ?? [] }], extras: [], panels }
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
  const status = s.panels_status === 'empty' ? (splitReady ? 'No panel script yet: generate it, or write it by hand' : 'Accept the page split first: the panels are written from it')
    : s.panels_status === 'accepted' ? 'Accepted: written into the pages'
    : s.panels_errors.length > 0 ? 'It cannot be accepted as it stands: fix it, or generate it again'
    : !splitReady ? 'The page split changed: accept it, then this script again'
    : s.panels_edited ? 'Changed since accepted: accept it again'
    : 'To review: edit it, then accept'
  const canGenerate = !busy && !running && splitReady
  const budget = run?.budget as { prompt: number; output: number; context: number } | null | undefined
  const answered = ((run?.usage?.calls as { tokens_out?: number | null }[] | undefined) ?? []).at(-1)

  return (
    <div className={`${className} min-h-0 min-w-0 flex-1 flex-col gap-6 lg:flex-row lg:overflow-hidden`}>
      <form noValidate aria-label="Panel script" className="flex shrink-0 flex-col gap-4 lg:w-[400px] lg:overflow-y-auto"
        onSubmit={(e) => { e.preventDefault(); if (canGenerate) void generate(form) }}>
        <p className="text-sm">
          {splitReady ? `${total} panel${total === 1 ? '' : 's'} over ${pageCount} page${pageCount === 1 ? '' : 's'}, written in one call.` : 'The panels are written from the accepted page split.'}
        </p>
        <p className="text-xs text-muted-foreground">
          Lines: at most {limits.max_chars} characters and {limits.bubbles_per_panel} per panel (Pages → Episode limits). A script over them is sent back once, then refused.
        </p>
        <LlmPicker value={{ provider: form.provider ?? 'gemini', model: form.model }} labels={PROVIDERS} label="Write with" className="w-full sm:w-80"
          onChange={({ provider, model }) => setDraft({ provider, model })} />
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" className="text-sm" disabled={!canGenerate}>
            <Sparkles />{s.panels ? 'Generate again' : 'Generate panels'}
          </Button>
          {!s.panels && (
            <Button type="button" size="sm" variant="ghost" className="text-sm" disabled={busy || running || !s.split}
              onClick={() => openJson(pretty(handPanels(episode)))}>Write by hand</Button>
          )}
        </div>
        {errorList('form')}
        {run && (
          <RunRow run={run} jobs={jobs} doc={doc} kept="the panel script stayed as it was" writing="Writing the panel script…"
            stale="Finished after the split, sheets or limits changed: not used" onRetry={() => void generate(run.input)} />
        )}
        {budget && (
          <p className="text-xs text-muted-foreground tabular-nums">
            Budget: {budget.prompt.toLocaleString()} prompt + {budget.output.toLocaleString()} answer tokens at worst, of {budget.context.toLocaleString()}
            {answered?.tokens_out != null ? `; the answer took ${answered.tokens_out.toLocaleString()}` : ''}
          </p>
        )}
        <ReplacedList label="Replaced panel scripts" doc={doc}
          items={s.panels_replaced.map((r) => ({ ...r, doc: r.panels, size: `${r.panels.panels.length} panel${r.panels.panels.length === 1 ? '' : 's'}` }))} />
      </form>

      <section aria-label="Panels" className="flex min-w-0 flex-1 flex-col gap-3 lg:max-w-[720px] lg:overflow-y-auto">
        <DocHeader doc={doc} label="Panel script view" status={status}
          accept={canAccept && (
            <Button size="sm" className="ml-auto text-sm" disabled={busy || running} onClick={() => void doc.accept(s.panels_hash!)}><Check />Accept</Button>
          )} />
        {/* Kept while editing, so a first card edit moves no card under the pointer. */}
        {s.panels_status === 'review' && s.panels_plan && (
          <p className="text-xs text-muted-foreground">
            Accepting writes {pageList(s.panels_plan)}: each panel's tags, cast, scene, camera, lines and sounds. Frames and art stay; a render whose prompt changes reads stale, a line edit alone keeps it.
          </p>
        )}
        {!edited && s.panels_errors.length > 0 && (
          <ul aria-label="Why it cannot be accepted" className="space-y-0.5 text-xs font-medium text-destructive">
            {s.panels_errors.map((e) => <li key={e} className="break-words">{e}</li>)}
          </ul>
        )}
        {mode === 'list' ? (
          <>
            {edited || s.panels
              ? <SaveBar doc={doc} label="Save panel script" disabled={busy || running || !edited} saved={!!s.panels} revision={episode.revision} />
              : errorList('doc')}
            {parsed ? <PanelCards doc={parsed} episode={episode} maxChars={limits.max_chars} onPanel={editPanel} />
              : <p className="text-sm text-muted-foreground">{shownText ? 'The JSON does not read as a panel script: fix it in JSON.' : 'Panels appear here once generated or written.'}</p>}
          </>
        ) : (
          <div className="flex flex-col gap-2">
            <SaveBar doc={doc} label="Save panel script" disabled={busy || running || !edited} saved={!!s.panels} revision={episode.revision} />
            <label htmlFor="panels-json" className="text-xs font-medium text-muted-foreground">
              Panel script as JSON: a panel's id is the frame it is written into; cast_refs are lead:&lt;sheet id&gt; and extra:&lt;extra id&gt;; continues_from names an earlier panel of the same scene, shot and angle
            </label>
            <Textarea id="panels-json" spellCheck={false} rows={24} value={shownText} className="min-h-80 resize-y font-mono text-xs"
              onChange={(e) => setText(e.target.value)} />
          </div>
        )}
      </section>
    </div>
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
      key: p.id!, label: `Page ${i + 1} · ${sideOf(i)}${turns(i, pages.length) ? ' · page turn after' : ''}`,
      panels: doc.panels.filter((x) => x.page_id === p.id).sort((a, b) => a.order - b.order),
    })),
    { key: 'stray', label: 'Not on a page of the split', panels: doc.panels.filter((x) => !pageNo.has(x.page_id)) },
  ].filter((g) => g.key !== 'stray' || g.panels.length > 0)
  const where = (id: string) => {
    const t = doc.panels.find((x) => x.id === id)
    return t && pageNo.has(t.page_id) ? `page ${pageNo.get(t.page_id)! + 1}, panel ${t.order + 1}` : 'a panel not in the script'
  }
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1 rounded-[10px] border bg-card p-3">
          <span className="text-xs font-medium text-muted-foreground">Scenes</span>
          <ol className="flex flex-col gap-1">
            {doc.scenes.map((sc, i) => (
              <li key={sc.id} className="text-xs break-words">
                <span className="font-medium">Scene {i + 1}</span>{sc.location_id != null && ` · ${places.get(sc.location_id) ?? `location #${sc.location_id}`}`}
                <span className="text-muted-foreground"> · {[sc.lighting_tags, sc.time_tags].filter(Boolean).join(' · ') || 'no tags'}</span>
              </li>
            ))}
          </ol>
        </div>
        <div className="flex flex-col gap-1 rounded-[10px] border bg-card p-3">
          <span className="text-xs font-medium text-muted-foreground">Extras, fixed for the episode</span>
          {doc.extras.length === 0 ? <span className="text-xs text-muted-foreground">None</span> : (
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
          {panels.length === 0 && <p className="text-xs text-destructive">No panels</p>}
          {panels.map((p) => (
            <article key={p.id} aria-label={`${label}, panel ${p.order + 1}`} className="flex flex-col gap-2 rounded-[10px] border bg-card p-3">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="text-sm font-medium">Panel {p.order + 1}</span>
                <span className="text-xs font-medium text-muted-foreground">
                  {SHOTS[p.shot] ?? p.shot} · {ANGLES[p.angle] ?? p.angle} · scene {sceneNo.get(p.scene_id) ?? '?'} · emphasis {p.emphasis}
                </span>
              </div>
              {p.continues_from && <p className="text-xs font-medium text-muted-foreground">Continues from {where(p.continues_from)}</p>}
              <p className="text-xs break-words">{p.cast_refs.length ? p.cast_refs.map(who).join(' · ') : 'Nobody drawn'}</p>
              {[p.action_tags, p.composition, p.visual_tags].some(Boolean) && (
                <p className="text-xs break-words text-muted-foreground">{[p.action_tags, p.composition, p.visual_tags].filter(Boolean).join(' · ')}</p>
              )}
              {p.lines.map((line, j) => {
                const n = codePoints((line.text ?? '').replace(/\n/g, ''))
                return (
                  <div key={line.id ?? j} className="flex flex-col gap-1">
                    <div className="flex items-baseline gap-2 text-xs font-medium text-muted-foreground">
                      <span className="truncate">{line.speaker_ref ? who(line.speaker_ref) : 'Narration'} · {line.emotion ?? 'normal'}</span>
                      <span className={`ml-auto tabular-nums ${n > maxChars ? 'text-destructive' : ''}`}>{n}/{maxChars}</span>
                    </div>
                    <Input aria-label={`${label}, panel ${p.order + 1}, line ${j + 1}`} value={line.text ?? ''} className="h-8 text-sm"
                      onChange={(e) => onPanel(p.id!, (q) => ({ ...q, lines: q.lines.map((l, k) => (k === j ? { ...l, text: e.target.value } : l)) }))} />
                  </div>
                )
              })}
              {p.sfx.length > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-medium text-muted-foreground">Sounds</span>
                  {p.sfx.map((x, k) => (
                    <Input key={x.id ?? k} aria-label={`${label}, panel ${p.order + 1}, sound ${k + 1}`} value={x.text} maxLength={12} className="h-8 w-28 text-sm"
                      onChange={(e) => onPanel(p.id!, (q) => ({ ...q, sfx: q.sfx.map((y, i) => (i === k ? { ...y, text: e.target.value } : y)) }))} />
                  ))}
                </div>
              )}
            </article>
          ))}
        </section>
      ))}
    </div>
  )
}

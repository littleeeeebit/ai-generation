import { useQuery } from '@tanstack/react-query'
import { Check, FileJson, List, Sparkles, X } from 'lucide-react'
import { useState } from 'react'
import { api, errorText, locationsQuery, type Provider } from '../api'
import type { components } from '../api/schema'
import { CharacterChips } from '../CharacterChips'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { Textarea } from '../components/ui/textarea'
import { LlmPicker } from '../ExpandControls'
import type { JobState } from '../jobState'
import { MAX_PAGES } from './doc'
import type { Episode } from './EpisodeEditor'

type BeatsInput = components['schemas']['BeatsInput']
type Beats = components['schemas']['Beats']
type Run = components['schemas']['BeatsRun']

const MAX_SITUATION = 2000
const MAX_CAST = 8
// What leaves the machine, said where the choice is made. Nothing is translated for the local model.
const PROVIDERS: Record<Provider, string> = { gemini: 'Gemini (sends the situation to Google)', local: 'Local (stays on this PC)' }
const SOURCES = { written: 'Written by hand', generated: 'A generated draft', accepted: 'Accepted' } as const
const TEMPLATE ={ beats: [{ summary: '', scene_hint: '', purpose: '', cast_refs: [] }] }
const pretty = (v: unknown) => JSON.stringify(v, null, 2)
const codePoints = (s: string) => [...s.normalize('NFC')].length
/** A 422's detail as `field.path: message` lines; anything else as one line. */
const pathErrors = (detail: unknown): string[] =>
  Array.isArray(detail)
    ? detail.map((d: { loc?: (string | number)[]; msg?: string }) =>
        `${(d.loc ?? []).filter((x) => x !== 'body').join('.') || 'beats'}: ${String(d.msg).replace(/^Value error, /, '')}`)
    : [errorText(detail)]
const detail = (e: unknown) => (e as { detail?: unknown } | undefined)?.detail

/** The script's first stage: a situation and its cast to story beats, edited and accepted here
 *  before any page work runs from them. */
export function ScriptEditor({ episode, jobs, onServer, onReload }: {
  episode: Episode
  jobs: Map<number, JobState>
  onServer: (e: Episode) => void
  onReload: () => Promise<void>
}) {
  const { data: locations = [] } = useQuery(locationsQuery)
  const s = episode.script
  const run = s.beats_run
  // Untouched, the form follows the latest run's input (a run from another tab included); typing
  // makes it the user's draft until a generation starts from it.
  const [draft, setDraft] = useState<BeatsInput | null>(null)
  const form: BeatsInput = draft ?? run?.input ?? {
    situation: '', page_count: episode.pages.length, lead_ids: [], location_ids: [], provider: 'gemini', model: null,
  }
  const [mode, setMode] = useState<'list' | 'json'>('list')
  const [text, setText] = useState<string | null>(null) // the JSON being edited; null: the stored beats
  // Shown beside what raised them: the form's under Generate, the beats' under Save or Accept.
  const [errors, setErrors] = useState<{ at: 'form' | 'beats'; lines: string[] } | null>(null)
  const fail = (at: 'form' | 'beats', lines: string[]) => setErrors({ at, lines })
  const [busy, setBusy] = useState(false)
  const set = (patch: Partial<BeatsInput>) => setDraft((f) => ({ ...(f ?? form), ...patch }))
  const stored = s.beats ? pretty(s.beats) : ''
  const shownText = text ?? (stored || pretty(TEMPLATE))
  const edited = text !== null && text !== stored

  async function act(fn: () => Promise<void>) {
    setBusy(true)
    setErrors(null)
    try { await fn() } finally { setBusy(false) }
  }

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

  const cancel = (r: Run) => act(async () => {
    const { data, error } = await api.POST('/comics/{id}/runs/{run_id}/cancel', { params: { path: { id: episode.id, run_id: r.id } } })
    if (error || !data) return fail('form', pathErrors(detail(error)))
    onServer(data as Episode)
  })

  const saveJson = () => act(async () => {
    const sent = shownText
    let beats: unknown
    try {
      beats = JSON.parse(sent)
    } catch (e) {
      return fail('beats', [`JSON: ${(e as Error).message}`])
    }
    const { data, error } = await api.PUT('/comics/{id}/beats', {
      params: { path: { id: episode.id } },
      body: { expected_revision: episode.revision, beats: beats as Record<string, unknown> },
    })
    if (error || !data) return fail('beats', pathErrors(detail(error)))
    setText((t) => (t === sent ? null : t)) // text typed while saving stays a draft
    onServer(data as Episode)
  })

  const accept = () => act(async () => {
    const { data, error } = await api.POST('/comics/{id}/stages/{stage}/accept', {
      params: { path: { id: episode.id, stage: 'beats' } },
      body: { expected_revision: episode.revision, input_hash: s.beats_hash! },
    })
    if (error || !data) return fail('beats', pathErrors(detail(error)))
    onServer(data as Episode)
  })

  const openJson = (content: string | null) => { setMode('json'); setText(content); setErrors(null) }
  const errorList = (at: 'form' | 'beats') => errors?.at === at && (
    <ul role="alert" aria-label="Errors" className="space-y-0.5 text-xs font-medium text-destructive">
      {errors.lines.map((e) => <li key={e} className="break-words">{e}</li>)}
    </ul>
  )
  const running = run?.status === 'running'
  const job = run ? jobs.get(run.job_id) : undefined
  const runStatus = !run ? null
    : run.cancelling ? 'Cancelling: the job stops when the model answers'
    : running ? job?.status === 'running' ? 'Writing beats…' : 'Queued'
    : run.status === 'failed' ? 'Failed: the beats stayed as they were'
    : run.status === 'cancelled' ? 'Cancelled: the beats stayed as they were'
    : run.status === 'stale' ? 'Finished after the beats or sheets changed: not used'
    : `Written by ${String(run.usage?.model ?? run.input.provider).split('/').at(-1)}${run.usage ? ` in ${callSeconds(run.usage)} s` : ''}`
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
    <div className="flex min-w-0 flex-1 flex-col gap-6 lg:flex-row lg:overflow-hidden">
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
          {!s.beats && <Button type="button" size="sm" variant="ghost" className="text-sm" disabled={busy} onClick={() => openJson(pretty(TEMPLATE))}>Write by hand</Button>}
        </div>
        {errorList('form')}
        {run && (
          <div className="flex flex-col gap-2">
            <div className={`relative flex h-7 items-center gap-2 overflow-hidden rounded-[6px] border pl-3 text-xs font-medium ${run.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>
              {running && <span aria-hidden className="absolute inset-y-0 left-0 w-1/3 animate-pulse bg-primary/25" />}
              <span role="status" className="relative truncate" title={runStatus ?? ''}>{runStatus}</span>
              {running && !run.cancelling && (
                <button type="button" aria-label={`Cancel job ${run.job_id}`} className="relative ml-auto grid h-7 w-7 place-items-center hover:text-foreground"
                  onClick={() => void cancel(run)}>
                  <X className="size-3.5" />
                </button>
              )}
            </div>
            {run.status === 'failed' && run.error && <p className="text-xs font-medium break-words text-destructive">{run.error}</p>}
            {/* The beats stand; the next render asks again and fails with the same reason until it is freed. */}
            {run.warning && <p className="text-xs font-medium break-words text-muted-foreground">GPU not released yet: {run.warning}</p>}
            {refused(run).length > 0 && run.status !== 'failed' && (
              <p className="text-xs break-words text-muted-foreground">The first answer was sent back once: {refused(run).join('; ')}</p>
            )}
            {/* A failure never switches provider by itself: retrying is the user's choice. */}
            {(run.status === 'failed' || run.status === 'cancelled') && (
              <Button type="button" size="sm" variant="secondary" className="self-start text-sm" disabled={busy} onClick={() => void generate(run.input)}>Retry</Button>
            )}
            {run.status === 'stale' && run.result && (
              <Button type="button" size="sm" variant="secondary" className="self-start text-sm" onClick={() => openJson(pretty(run.result))}>Open that result in JSON</Button>
            )}
          </div>
        )}
        {/* Overwritten beats, newest first; opening one and saving it restores it. */}
        {s.beats_replaced.length > 0 && (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-muted-foreground">Replaced beats</span>
            <ul aria-label="Replaced beats" className="flex flex-col">
              {s.beats_replaced.map((r) => (
                <li key={r.at} className="flex h-7 items-center gap-2 text-xs text-muted-foreground">
                  <span className="truncate">{SOURCES[r.source]} · {r.beats.beats.length} beat{r.beats.beats.length === 1 ? '' : 's'} · {new Date(r.at).toLocaleTimeString()}</span>
                  <Button type="button" size="sm" variant="ghost" className="ml-auto h-7 text-xs" onClick={() => openJson(pretty(r.beats))}>
                    <FileJson />Open
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </form>

      <section aria-label="Beats" className="flex min-w-0 flex-1 flex-col gap-3 lg:max-w-[720px] lg:overflow-y-auto">
        <div className="sticky top-0 z-10 flex flex-wrap items-center gap-2 bg-background pb-1">
          <div role="group" aria-label="Beats view" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
            {(['list', 'json'] as const).map((m) => (
              <button key={m} type="button" aria-pressed={mode === m}
                className="flex items-center gap-1 rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setMode(m)}>
                {m === 'list' ? <><List className="size-3.5" />List</> : <><FileJson className="size-3.5" />JSON</>}
              </button>
            ))}
          </div>
          <span className="text-xs font-medium text-muted-foreground">{status}</span>
          {/* Last, so it going away after a click moves nothing under the pointer. */}
          {s.beats_status === 'review' && !edited && (
            <Button size="sm" className="ml-auto text-sm" disabled={busy || running} onClick={() => void accept()}><Check />Accept</Button>
          )}
        </div>
        {mode === 'list' ? (
          <>
            {errorList('beats')}
            {s.beats ? <BeatList beats={s.beats} names={names} /> : <p className="text-sm text-muted-foreground">Beats appear here once generated or written.</p>}
          </>
        ) : (
          <div className="flex flex-col gap-2">
            {/* Above the text: a long document never pushes Save and its errors out of view. */}
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" className="text-sm" disabled={busy || running || (!edited && !!s.beats)} onClick={() => void saveJson()}>Save beats</Button>
              <Button size="sm" variant="ghost" className="text-sm" disabled={!edited} onClick={() => { setText(null); setErrors(null) }}>Revert</Button>
              <span className="text-xs font-medium text-muted-foreground">{edited ? 'unsaved' : s.beats ? `saved · rev ${episode.revision}` : ''}</span>
            </div>
            {errorList('beats')}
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

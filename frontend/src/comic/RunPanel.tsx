import { Ban, ExternalLink, Play, RotateCcw, Undo2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, errorText } from '../api'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'
import { HOSTED } from '../ExpandControls'
import { RUN_STAGES, seconds } from './doc'
import type { Episode } from './EpisodeEditor'
import { FORMATS, type Format } from './exports'

type BeatsInput = components['schemas']['BeatsInput']
type Preflight = components['schemas']['RunPreflightOut']
type Run = components['schemas']['EpisodeRun']
type StageRun = components['schemas']['StageRun']
type Gate = 'beats' | 'pages' | 'panels' | 'layout' | 'render' | 'bubbles'

const STAGE = RUN_STAGES
const GATES: Gate[] = ['beats', 'pages', 'panels', 'layout', 'render', 'bubbles']
const RESETS = ['beats', 'pages', 'panels', 'layout', 'render'] // the stages that keep a previous output
const STATUS: Record<StageRun['status'], string> = {
  pending: 'waiting', running: 'running', review: 'to review', done: 'done', skipped: 'skipped', stopped: 'stopped',
  cancelled: 'cancelled', interrupted: 'interrupted',
}
const RUN: Record<Run['status'], string> = {
  running: 'Running', paused: 'Paused for review', stopped: 'Stopped: needs a fix', done: 'Finished', cancelled: 'Cancelled',
  interrupted: 'Interrupted: the app stopped under it',
}
const POLL_MS = 1500 // ponytail: a running run is re-read on a timer; a run event on the socket if this shows

const range = (low: number, high: number) => (Math.round(low) === Math.round(high) ? seconds(low) : `${seconds(low)}–${seconds(high)}`)

/** Run to end (phase 23): the preflight for the episode as it stands, then one run through every
 *  stage to the chosen exports. Review pauses at each gate (the three script stages, layouts,
 *  renders, balloons) for the user to edit and continue; To end accepts them. Each stage row keeps
 *  its own Retry, Reopen review and Reset to previous output. `beatsDraft`: the Beats form's
 *  unsent draft, sent (else the last beats run's input) when it holds a situation; `save` saves the
 *  page draft first and gives the revision to start against; `onOpen` shows the view where a stage
 *  is edited. */
export function RunPanel({ episode, beatsDraft, save, onServer, onReload, onSent, onOpen }: {
  episode: Episode
  beatsDraft: BeatsInput | null
  save: () => Promise<number | null>
  onServer: (e: Episode) => void
  onReload: () => Promise<void>
  onSent: (input: BeatsInput) => void
  onOpen: (stage: string) => void
}) {
  const id = episode.id
  const run = episode.run
  const [mode, setMode] = useState<'review' | 'to_end'>('review')
  const [formats, setFormats] = useState<Format[]>(FORMATS.map((f) => f.id))
  const [pre, setPre] = useState<{ key: string; data: Preflight } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const input = beatsDraft ?? episode.script.beats_run?.input ?? null
  const sent = input?.situation.trim() ? input : null
  const key = JSON.stringify([id, episode.revision, formats, sent])

  useEffect(() => { // what a run would do now, re-read as the episode, the formats or the situation change
    // read back from the key: `sent` is a new object on every poll of a running run
    const [, , f, s] = JSON.parse(key) as [string, number, Format[], BeatsInput | null]
    let current = true
    const t = setTimeout(() => {
      void api.POST('/comics/{id}/run-to-end/preflight', { params: { path: { id } }, body: { formats: f, input: s } })
        .then(({ data }) => { if (current && data) setPre({ key, data }) })
    }, 300)
    return () => { current = false; clearTimeout(t) }
  }, [id, key])

  const running = run?.status === 'running'
  useEffect(() => {
    if (!running) return
    const t = setInterval(() => void onReload(), POLL_MS)
    return () => clearInterval(t)
  }, [running, onReload])

  const act = async (fn: () => Promise<{ error?: unknown; data?: unknown }>) => {
    setBusy(true)
    setError(null)
    try {
      const { error: e, data } = await fn()
      if (e) setError(errorText((e as { detail?: unknown }).detail))
      else if (data && typeof data === 'object' && 'pages' in data) onServer(data as Episode)
      await onReload()
    } finally {
      setBusy(false)
    }
  }

  const start = () => act(async () => {
    const rev = await save()
    if (rev === null) return {}
    const r = await api.POST('/comics/{id}/run-to-end', {
      params: { path: { id } },
      body: { expected_revision: rev, request_id: crypto.randomUUID(), mode, target: 'export', formats, input: sent },
    })
    if (!r.error && sent) onSent(sent)
    return r
  })
  const resume = () => act(async () => {
    const rev = await save()
    if (rev === null || !run) return {}
    return api.POST('/comics/{id}/runs/{run_id}/resume', { params: { path: { id, run_id: run.id } }, body: { expected_revision: rev } })
  })
  const cancel = () => act(() => api.POST('/comics/{id}/runs/{run_id}/cancel', { params: { path: { id, run_id: run!.id } } }))
  const reopen = (stage: Gate) => act(() => api.POST('/comics/{id}/runs/{run_id}/stages/{stage}/reopen', {
    params: { path: { id, run_id: run!.id, stage } }, body: { expected_revision: episode.revision },
  }))
  const reset = (stage: string) => act(() => api.POST('/comics/{id}/runs/{run_id}/stages/{stage}/reset', {
    params: { path: { id, run_id: run!.id, stage } }, body: { expected_revision: episode.revision },
  }))

  const active = run?.status === 'running' || run?.status === 'paused'
  const shown = pre?.key === key ? pre.data : null
  const blocked = !shown || shown.blocking.length > 0 || formats.length === 0
  const toggle = (f: Format) => setFormats((fs) => (fs.includes(f) ? fs.filter((x) => x !== f) : FORMATS.map((x) => x.id).filter((x) => x === f || fs.includes(x))))

  return (
    <div className="flex min-w-0 flex-1 flex-col gap-6 lg:flex-row lg:overflow-hidden">
      <section aria-label="Start a run" className="flex shrink-0 flex-col gap-4 lg:w-[400px] lg:overflow-y-auto">
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Mode</span>
          <div role="group" aria-label="Run mode" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
            {([['review', 'Review each gate'], ['to_end', 'Run to end']] as const).map(([m, label]) => (
              <button key={m} type="button" aria-pressed={mode === m}
                className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setMode(m)}>{label}</button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            {mode === 'review'
              ? 'Pauses at the beats, page split, panels, layouts, renders and balloons: edit what is there, then Continue.'
              : 'Accepts each review as it comes. Creative choices stay as the stages make them; nothing is mirrored or redrawn on its own.'}
          </p>
        </div>
        <fieldset className="flex flex-col gap-1.5">
          <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Exports</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-1.5">
            {FORMATS.map((f) => (
              <label key={f.id} className="flex items-center gap-1.5 text-sm" title={f.what}>
                <input type="checkbox" checked={formats.includes(f.id)} onChange={() => toggle(f.id)} />{f.label}
              </label>
            ))}
          </div>
        </fieldset>
        <Preflight pre={shown} situation={!!sent} />
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" className="text-sm" disabled={busy || active || blocked} onClick={() => void start()}>
            <Play />{mode === 'review' ? 'Run with review' : 'Run to end'}
          </Button>
          {active && <span className="text-xs font-medium text-muted-foreground">A run is {run!.status}: continue or cancel it first.</span>}
        </div>
        {error && <p role="alert" className="text-xs font-medium text-destructive">{error}</p>}
      </section>

      <section aria-label="Run" className="flex min-w-0 flex-1 flex-col gap-3 lg:max-w-[720px] lg:overflow-y-auto">
        {!run ? <p className="text-sm text-muted-foreground">No run yet. Each stage can still be run by hand from Script and Pages.</p> : (
          <RunView run={run} busy={busy} kept={{ beats: episode.script.beats_replaced.length, pages: episode.script.split_replaced.length, panels: episode.script.panels_replaced.length }}
            onResume={() => void resume()} onCancel={() => void cancel()}
            onReopen={(s) => void reopen(s)} onReset={(s) => void reset(s)} onOpen={onOpen} />
        )}
      </section>
    </div>
  )
}

function Preflight({ pre, situation }: { pre: Preflight | null; situation: boolean }) {
  if (!pre) return <p role="status" className="text-xs font-medium text-muted-foreground">Checking what a run needs…</p>
  const c = pre.counts
  const d = pre.defaults as { candidates: number; detail_faces: boolean; colour_match: boolean; unify: boolean; upscale: boolean; colour_mode: string }
  const panels = c.panels_low === c.panels_high ? `${c.panels_high}` : `${c.panels_low}–${c.panels_high}`
  return (
    <div className="flex flex-col gap-2 rounded-[10px] border bg-card p-3">
      <span className="text-xs font-medium text-muted-foreground">Before it runs</span>
      {pre.blocking.map((b) => <p key={b} role="alert" className="text-xs font-medium text-destructive">{b}</p>)}
      <p className="text-sm tabular-nums">
        {c.pages} page{c.pages === 1 ? '' : 's'} · {panels} panels · {d.candidates} candidate{d.candidates === 1 ? '' : 's'} each
        {c.renders > 0 && ` · ${c.renders} to render`}
      </p>
      <p className="text-xs text-muted-foreground">
        Face detail {d.detail_faces ? 'on' : 'off'} · scene colours {d.colour_match ? 'on' : 'off'} · unifying pass {d.unify ? 'on' : 'off'}
        {' '}· upscale {d.upscale || c.upscale > 0 ? `${c.upscale} panel${c.upscale === 1 ? '' : 's'}` : 'off'} · {d.colour_mode === 'monochrome' ? 'monochrome' : 'colour'}
        {' '}· script by {HOSTED[pre.providers.script] ?? 'the local model'}{!situation && ' (from the last beats run)'}
      </p>
      <p className="text-sm tabular-nums">About {range(pre.estimate.low, pre.estimate.high)}</p>
      <details className="text-xs text-muted-foreground">
        <summary className="cursor-pointer font-medium">By stage</summary>
        <ul className="mt-1 space-y-0.5 tabular-nums">
          {Object.entries(pre.estimate.parts).filter(([, [, hi]]) => hi > 0).map(([s, [lo, hi]]) => <li key={s}>{STAGE[s] ?? s}: {range(lo, hi)}</li>)}
        </ul>
        <p className="mt-1">Before the panel script, a page counts as 3–6 panels; timings are this episode's own once it has them.</p>
      </details>
      {pre.notices.length > 0 && (
        <ul aria-label="Notices" className="space-y-0.5 text-xs text-foreground">
          {pre.notices.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
    </div>
  )
}

function RunView({ run, busy, kept, onResume, onCancel, onReopen, onReset, onOpen }: {
  run: Run
  busy: boolean
  kept: Record<string, number> // a script stage's earlier versions: none, nothing to reset to
  onResume: () => void
  onCancel: () => void
  onReopen: (stage: Gate) => void
  onReset: (stage: string) => void
  onOpen: (stage: string) => void
}) {
  const idle = run.status !== 'running'
  const ended = ['stopped', 'cancelled', 'interrupted'].includes(run.status)
  const jobs = (run.actual_metrics.jobs as unknown[] | undefined)?.length ?? 0
  const took = run.actual_metrics.seconds as number | undefined // every drive's stage time, gates' waits excluded
  const notices = run.attention.filter((a) => !a.blocking)
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <p role="status" className="text-sm font-medium">
          {run.cancelling ? 'Cancelling…' : RUN[run.status]}
          {run.status === 'paused' && run.current_stage && ` at ${STAGE[run.current_stage]}`}
        </p>
        <span className="text-xs text-muted-foreground tabular-nums">
          {run.mode === 'review' ? 'Review' : 'To end'} · {run.formats.map((f) => FORMATS.find((x) => x.id === f)?.label ?? f).join(', ')}
          {' '}· estimated {range(run.estimate.low, run.estimate.high)}{took ? ` · took ${seconds(took)}` : ''} · {jobs} job{jobs === 1 ? '' : 's'}
        </span>
        <div className="ml-auto flex gap-2">
          {run.status === 'paused' && <Button size="sm" className="text-sm" disabled={busy} onClick={onResume}><Play />Continue</Button>}
          {ended && <Button size="sm" className="text-sm" disabled={busy} onClick={onResume}><RotateCcw />Resume</Button>}
          {(run.status === 'running' || run.status === 'paused') && (
            <Button size="sm" variant="ghost" className="text-sm" disabled={busy || run.cancelling} onClick={onCancel}><Ban />Cancel</Button>
          )}
        </div>
      </div>
      {run.status === 'paused' && run.current_stage && (
        <p className="text-xs text-muted-foreground">
          Review it where it is edited, then Continue: what is in review there is accepted as it stands.{' '}
          <button type="button" className="font-medium text-foreground underline" onClick={() => onOpen(run.current_stage!)}>Open {STAGE[run.current_stage]}</button>
        </p>
      )}
      {run.status === 'done' && <p className="text-xs text-muted-foreground">The exports are listed under Pages › Export, each with its downloads.</p>}
      {run.attention.filter((a) => a.blocking).map((a) => (
        <p key={a.message} role="alert" className="text-xs font-medium text-destructive">{STAGE[a.stage]}: {a.message}</p>
      ))}
      <ol aria-label="Stages" className="flex flex-col divide-y rounded-[10px] border bg-card">
        {run.stage_runs.map((s) => {
          const gate = GATES.includes(s.stage as Gate)
          const current = run.current_stage === s.stage && !idle
          return (
            <li key={s.stage} aria-current={run.current_stage === s.stage ? 'step' : undefined} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
              <span className={`w-28 text-sm ${s.status === 'pending' || s.status === 'skipped' ? 'text-muted-foreground' : ''}`}>{STAGE[s.stage] ?? s.stage}</span>
              <span className={`text-xs font-medium ${s.status === 'stopped' ? 'text-destructive' : current || s.status === 'review' ? 'text-foreground' : 'text-muted-foreground'}`}>
                {STATUS[s.status]}{s.note && ` · ${s.note}`}
              </span>
              {s.seconds > 0 && <span className="text-xs text-muted-foreground tabular-nums">{seconds(s.seconds)}{s.attempts > 1 && ` · ${s.attempts} jobs`}</span>}
              <div className="ml-auto flex gap-1">
                {idle && ['stopped', 'cancelled', 'interrupted'].includes(s.status) && (
                  <Button size="sm" variant="secondary" className="h-7 text-xs" disabled={busy} title="Run this stage again from the episode as it is now, then go on"
                    onClick={onResume}><RotateCcw />Retry</Button>
                )}
                {idle && gate && s.status === 'done' && (
                  <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy} title="Send what this stage accepted back to review and pause the run here"
                    onClick={() => onReopen(s.stage as Gate)}><Undo2 />Reopen review</Button>
                )}
                {idle && RESETS.includes(s.stage) && (s.status === 'done' || s.status === 'review') && kept[s.stage] !== 0 && (
                  <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy} title="Put back what this stage replaced (an earlier script version, the frames before the layout, each panel's previous render)"
                    onClick={() => onReset(s.stage)}>Reset to previous</Button>
                )}
                {gate && s.status !== 'pending' && s.status !== 'skipped' && (
                  <Button size="icon" variant="ghost" className="size-7" aria-label={`Open ${STAGE[s.stage]}`} title={`Open ${STAGE[s.stage]}`}
                    onClick={() => onOpen(s.stage)}><ExternalLink /></Button>
                )}
              </div>
            </li>
          )
        })}
      </ol>
      {notices.length > 0 && (
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted-foreground">To look at (the run did not stop for these)</span>
          <ul aria-label="Run notices" className="space-y-0.5 text-xs text-foreground">
            {notices.map((a, k) => <li key={k}>{STAGE[a.stage]}: {a.message}</li>)}
          </ul>
        </div>
      )}
    </>
  )
}

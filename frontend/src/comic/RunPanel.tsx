import { Ban, Play, RotateCcw, Undo2 } from 'lucide-react'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'
import { HOSTED } from '../ExpandControls'
import { RUN_STAGES, settledLine, 초 } from './doc'
import { ExportLinks } from './ExportPanel'
import { FORMAT_LABEL, FORMATS, type Format } from './exports'
import { PAGE_GATES, type Gate, type Runner } from './runner'

type StageRun = components['schemas']['StageRun']

const STAGE = RUN_STAGES
const GATES: Gate[] = ['beats', 'pages', 'panels', 'layout', 'render', 'bubbles']
const RESETS = ['beats', 'pages', 'panels', 'layout', 'render'] // the stages that keep a previous output
const STATUS: Record<StageRun['status'], string> = {
  pending: '대기', running: '진행 중', review: '검토', done: '끝남', skipped: '건너뜀', stopped: '멈춤', cancelled: '취소됨', interrupted: '끊김',
}

const range = (low: number, high: number) => (Math.round(low) === Math.round(high) ? 초(low) : `${초(low)}–${초(high)}`)

/** The one 끝까지 실행 control: start, the run's progress, and where it waits or stopped. A pause
 *  at a page gate (layout, render, balloons) is answered on the page; a script gate opens
 *  the 대본 tab (`onScript`). `onTarget` shows the page or panel a stop names. `asked`: the page
 *  asks for this stop (candidates to keep) with its own 계속, so the retry here would be a second one. `shown`:
 *  blocking lines the page already shows beside their cause, not repeated here. */
export function RunControl({ r, asked = false, shown = [], onScript, onTarget }: {
  r: Runner; asked?: boolean; shown?: string[]; onScript: () => void; onTarget: (target: string) => void
}) {
  const { run, pre, busy } = r
  const active = run?.status === 'running' || run?.status === 'paused'
  const blocked = !pre || pre.blocking.length > 0 || r.formats.length === 0
  const counted = run ? run.stage_runs.filter((s) => s.status !== 'skipped') : []
  const finished = counted.filter((s) => s.status === 'done').length
  const stop = run?.attention.find((a) => a.blocking)
  const exports = run?.stage_runs.find((s) => s.stage === 'export')?.exports ?? {}
  const took = run?.actual_metrics.seconds as number | undefined
  const scriptGate = run?.status === 'paused' && !PAGE_GATES.includes(run.current_stage ?? '')
  const c = pre?.counts
  return (
    <section aria-label="끝까지 실행" className="flex flex-col gap-2 rounded-[10px] border bg-card p-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Button size="sm" className="text-sm" disabled={busy || active || blocked} onClick={() => void r.start()}>
          <Play />{r.mode === 'to_end' ? '끝까지 실행' : '검토하며 실행'}
        </Button>
        {!run || !active ? (
          pre && c && (
            <span className="text-xs font-medium text-muted-foreground tabular-nums">
              {c.pages}쪽 · 컷 {c.panels_low === c.panels_high ? c.panels_high : `${c.panels_low}–${c.panels_high}`}개 · 약 {range(pre.estimate.low, pre.estimate.high)}
            </span>
          )
        ) : (
          <>
            <span role="status" className="text-sm font-medium">
              {run.cancelling ? '취소하는 중' : `${STAGE[run.current_stage ?? ''] ?? '시작'}${run.status === 'paused' ? ' 검토' : ''}`}
            </span>
            <span className="text-xs font-medium text-muted-foreground tabular-nums">{finished}/{counted.length}단계</span>
            {scriptGate && <>
              <Button size="sm" variant="secondary" className="text-sm" onClick={onScript}>대본 열기</Button>
              <Button size="sm" variant="secondary" className="text-sm" disabled={busy || r.dependencyBlocked} onClick={() => void r.resume()}><Play />계속</Button>
            </>}
            <Button size="sm" variant="ghost" className="ml-auto text-sm" disabled={busy || run.cancelling} onClick={() => void r.cancel()}><Ban />취소</Button>
          </>
        )}
      </div>
      {active && (
        <div aria-hidden className="h-1 overflow-hidden rounded-full bg-muted">
          <div className="h-full bg-primary/60 transition-[width] duration-300" style={{ width: `${(finished / Math.max(1, counted.length)) * 100}%` }} />
        </div>
      )}
      {!active && run?.status === 'done' && (
        <p role="status" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs font-medium">
          <span>끝남{took ? ` · ${초(took)}` : ''}</span>
          {Object.entries(exports).map(([fmt, eid]) => {
            const entry = r.episode.exports.find((x) => x.id === eid)
            return entry?.status === 'ready' ? <ExportLinks key={eid} id={r.episode.id} entry={entry} label={FORMAT_LABEL[fmt] ?? fmt} /> : null
          })}
        </p>
      )}
      {!active && run && ['stopped', 'cancelled', 'interrupted'].includes(run.status) && (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="min-w-0 flex-1 text-xs font-medium break-words text-destructive">
            {run.status === 'cancelled' ? '취소됨' : run.status === 'interrupted' ? '앱이 멈춰 끊김' : `${STAGE[stop?.stage ?? ''] ?? '실행'}에서 멈춤`}
            {stop && `: ${stop.message}`}
          </p>
          {stop?.target && <Button size="sm" variant="ghost" className="text-sm" onClick={() => onTarget(stop.target!)}>보기</Button>}
          {asked ? <span className="text-xs font-medium text-muted-foreground">아래 쪽에서 후보를 고른 뒤 계속</span>
            : <Button size="sm" variant="secondary" className="text-sm" disabled={busy || r.dependencyBlocked} onClick={() => void r.resume()}><RotateCcw />다시 시도</Button>}
        </div>
      )}
      {!active && pre && pre.blocking.filter((b) => !shown.includes(b)).map((b) => <p key={b} role="alert" className="text-xs font-medium break-words text-destructive">{b}</p>)}
      {!active && r.formats.length === 0 && <p role="alert" className="text-xs font-medium text-destructive">내보낼 형식이 없음</p>}
      {r.error && <p role="alert" className="text-xs font-medium break-words text-destructive">{r.error}</p>}
    </section>
  )
}

/** 고급 › 실행: the mode, the formats, what the preflight found, and each stage of the last run
 *  with its own Reopen review and Reset to previous output (Retry is the run control's 다시 시도).
 *  A gate's name opens where it is reviewed (`onOpen`). */
export function RunDetails({ r, onOpen }: { r: Runner; onOpen: (stage: string) => void }) {
  const { run, pre, busy, episode } = r
  const toggle = (f: Format) => r.setFormats((fs) => (fs.includes(f) ? fs.filter((x) => x !== f) : FORMATS.map((x) => x.id).filter((x) => x === f || fs.includes(x))))
  // a script stage's earlier versions: none, nothing to reset to
  const kept: Record<string, number> = { beats: episode.script.beats_replaced.length, pages: episode.script.split_replaced.length, panels: episode.script.panels_replaced.length }
  const idle = run?.status !== 'running'
  // what settle_craft changed in the panel script is a script-stage notice too
  const settled = (episode.script.panels?.settled ?? []).map((c) => ({ stage: 'panels', message: settledLine(c) }))
  const notices = run ? [...settled, ...run.attention.filter((a) => !a.blocking)] : []
  const d = pre?.defaults as { candidates: number; detail_faces: boolean; colour_match: boolean; unify: boolean; upscale: boolean; colour_mode: string } | undefined
  return (
    <div className="flex flex-col gap-3">
      <div role="group" aria-label="실행 방식" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
        {([['to_end', '끝까지'], ['review', '단계마다 검토']] as const).map(([m, label]) => (
          <button key={m} type="button" aria-pressed={r.mode === m}
            className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => r.setMode(m)}>{label}</button>
        ))}
      </div>
      <fieldset className="flex flex-col gap-1.5">
        <legend className="pb-1.5 text-xs font-medium text-muted-foreground">내보낼 형식</legend>
        <div className="flex flex-wrap gap-x-4 gap-y-1.5">
          {FORMATS.map((f) => (
            <label key={f.id} className="flex items-center gap-1.5 text-sm" title={f.what}>
              <input type="checkbox" checked={r.formats.includes(f.id)} onChange={() => toggle(f.id)} />{f.label}
            </label>
          ))}
        </div>
      </fieldset>
      {pre && d && (
        <div className="flex flex-col gap-1 text-xs text-muted-foreground tabular-nums">
          <span>
            후보 {d.candidates}장 · 얼굴 보정 {d.detail_faces ? '켬' : '끔'} · 장면 색 맞춤 {d.colour_match ? '켬' : '끔'} · 톤 통일 {d.unify ? '켬' : '끔'}
            {' '}· 업스케일 {d.upscale || pre.counts.upscale > 0 ? `컷 ${pre.counts.upscale}개` : '끔'} · {d.colour_mode === 'monochrome' ? '흑백' : '컬러'}
            {' '}· 대본 {HOSTED[pre.providers.script] ?? '로컬 모델'}{!r.situation && ' (지난 이야기 흐름의 상황)'}
            {pre.counts.renders > 0 && ` · 그릴 컷 ${pre.counts.renders}개`}
          </span>
          <ul aria-label="단계별 예상 시간" className="tabular-nums">
            {Object.entries(pre.estimate.parts).filter(([, [, hi]]) => hi > 0).map(([s, [lo, hi]]) => <li key={s}>{STAGE[s] ?? s} {range(lo, hi)}</li>)}
          </ul>
          {pre.notices.length > 0 && <ul aria-label="실행 전 알림" className="text-foreground">{pre.notices.map((n) => <li key={n}>{n}</li>)}</ul>}
        </div>
      )}
      {run && (
        <ol aria-label="단계" className="flex flex-col divide-y rounded-[10px] border">
          {run.stage_runs.map((s) => {
            const gate = GATES.includes(s.stage as Gate)
            return (
              <li key={s.stage} aria-current={run.current_stage === s.stage ? 'step' : undefined} className="flex flex-wrap items-center gap-x-2 gap-y-1 px-2 py-1.5">
                {gate && s.status !== 'pending' && s.status !== 'skipped'
                  ? <button type="button" className="text-left text-sm underline-offset-2 hover:underline" onClick={() => onOpen(s.stage)}>{STAGE[s.stage]}</button>
                  : <span className={`text-sm ${s.status === 'pending' || s.status === 'skipped' ? 'text-muted-foreground' : ''}`}>{STAGE[s.stage] ?? s.stage}</span>}
                <span className={`text-xs font-medium ${s.status === 'stopped' ? 'text-destructive' : 'text-muted-foreground'}`}>
                  {STATUS[s.status]}{s.seconds > 0 && ` · ${초(s.seconds)}`}{s.attempts > 1 && ` · 작업 ${s.attempts}개`}{s.note && ` · ${s.note}`}
                </span>
                <div className="ml-auto flex gap-1">
                  {idle && gate && s.status === 'done' && (
                    <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy} title="이 단계가 확정한 것을 다시 검토로 돌리고 실행을 여기서 멈춤"
                      onClick={() => void r.reopen(s.stage as Gate)}><Undo2 />다시 검토</Button>
                  )}
                  {idle && RESETS.includes(s.stage) && (s.status === 'done' || s.status === 'review') && kept[s.stage] !== 0 && (
                    <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy} title="이 단계가 바꾼 것(이전 대본, 레이아웃 전의 틀, 컷마다 이전 그림)을 되돌림"
                      onClick={() => void r.reset(s.stage)}>이전으로</Button>
                  )}
                </div>
              </li>
            )
          })}
        </ol>
      )}
      {notices.length > 0 && (
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted-foreground">살펴볼 것 · 실행은 멈추지 않음</span>
          <ul aria-label="살펴볼 것" className="space-y-0.5 text-xs break-words text-foreground">
            {notices.map((a, k) => <li key={k}>{STAGE[a.stage]}: {a.message}</li>)}
          </ul>
        </div>
      )}
    </div>
  )
}

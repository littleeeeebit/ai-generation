import { Check, RotateCcw } from 'lucide-react'
import { posterUrl } from '../api'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'

import { 초 } from './doc'

type Stage = components['schemas']['PanelStage']
type Group = components['schemas']['PanelCandidates']

const BY: Record<string, string> = { score: '최고 점수', manual: '직접 고름', single: '하나뿐' }

/**
 * A panel's candidates as a contact sheet: each image with its provisional score and seed, the
 * kept one marked and why, and Keep for the others while the render is finished and current.
 * An interrupted group offers Resume for what it is missing. Scores are the provisional scorer's
 * (phase 13) and say so: its criteria are not settled yet. Each candidate's identity check (plan 24)
 * shows how much of its leads' tags the tagger found and what it missed; one under the threshold
 * was dropped before scoring.
 */
export function CandidatePicker({ group, stage, current, mono, busy, generationBlocked = false, onKeep, onResume, label = '후보' }: {
  label?: string
  group: Group
  stage: Stage
  current: boolean // the run's inputs are the panel's (read against the draft)
  mono: boolean
  busy: boolean
  generationBlocked?: boolean
  onKeep: (index: number) => void
  onResume: () => void
}) {
  const finished = stage.run_status === 'review' || stage.run_status === 'accepted'
  const keepable = finished && current
  const scored = group.items.some((c) => c.score)
  const t = group.timing ?? {}
  const made = group.items.filter((c) => c.raw_artifact_id != null).length
  return (
    <section aria-label={label} className="flex flex-col gap-2">
      <div className="flex items-baseline gap-2">
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
        {scored && <span className="text-xs text-muted-foreground">점수는 임시 기준</span>}
      </div>
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(132px,1fr))] gap-2">
        {group.items.map((c) => {
          const kept = group.selected_index === c.index
          return (
            <li key={c.index} className={`flex min-w-0 flex-col gap-1 rounded-[6px] border p-1.5 ${kept ? 'border-foreground/60' : ''} ${current ? '' : 'opacity-60'}`}>
              {c.raw_artifact_id != null ? (
                <img src={posterUrl(c.raw_artifact_id)} alt={`후보 ${c.index + 1}`}
                  className={`aspect-square w-full rounded-[4px] bg-muted object-contain ${mono ? 'grayscale' : ''}`} />
              ) : (
                <span className="grid aspect-square w-full place-items-center rounded-[4px] bg-muted text-xs text-muted-foreground">
                  {c.status === 'failed' ? '실패' : stage.status === 'running' ? '그리는 중' : '안 그림'}
                </span>
              )}
              <span className="text-xs font-medium tabular-nums" title={c.score ? `P(aesthetic) · ${c.score.scorer} @ ${c.score.version.slice(0, 8)}` : undefined}>
                {c.index + 1}{c.score ? ` · ${c.score.value.toFixed(3)}` : finished && group.count > 1 ? ' · 점수 없음' : ''}
              </span>
              <span className="text-xs text-muted-foreground tabular-nums break-all">시드 {c.seed}{c.strength != null ? ` · 참고 강도 ${c.strength}` : ''}</span>
              {c.identity?.agreement != null && (
                <span className={`text-xs tabular-nums break-words ${c.status === 'dropped' ? 'text-destructive' : 'text-muted-foreground'}`}
                  title={c.identity.found.length ? `찾음: ${c.identity.found.join(', ')}` : undefined}>
                  인물 일치 {Math.round(c.identity.agreement * 100)}%{c.status === 'dropped' ? ' · 빠짐' : ''}
                  {c.identity.missed.length > 0 && ` · 없음: ${c.identity.missed.join(', ')}`}
                </span>
              )}
              {kept ? (
                <span className="flex h-7 items-center gap-1 text-xs font-medium"><Check className="size-3.5" />고름 · {BY[group.selected_by ?? ''] ?? ''}</span>
              ) : (
                <Button size="sm" variant="ghost" className="h-7 text-sm" disabled={busy || !keepable || c.raw_artifact_id == null}
                  aria-label={`후보 ${c.index + 1} 고르기`} onClick={() => onKeep(c.index)}>
                  고르기
                </Button>
              )}
              {c.error && <span className="text-xs text-destructive break-words">{c.error}</span>}
            </li>
          )
        })}
      </ul>
      {group.score_error && (
        <p role="alert" className="text-xs font-medium text-destructive break-words">
          점수 없음: {group.score_error}. {group.selected_index == null ? '하나를 골라야 쓰임.' : ''}
        </p>
      )}
      {!current && <p className="text-xs text-muted-foreground">이 컷이 바뀌기 전의 후보: 다시 그려야 새로 고를 수 있음</p>}
      {stage.resume != null && (
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" className="text-sm" disabled={busy || generationBlocked} onClick={onResume}>
            <RotateCcw />{stage.resume.length ? `이어 그리기: ${stage.resume.length}장 더` : '이어서 점수 매기기'}
          </Button>
          <span className="text-xs text-muted-foreground">{group.count}장 중 {made}장 그림</span>
        </div>
      )}
      {t.total != null && (
        <p className="text-xs text-muted-foreground tabular-nums">
          {초(t.total)}: {[
            t.render ? `그리기 ${초(t.render)}` : null, // a Keep's run only details
            t.identity != null ? `인물 확인 ${초(t.identity)}` : null,
            t.score != null ? `CPU 점수 ${t.score.toFixed(1)}초` : null,
            t.detail != null ? `얼굴 보정 ${초(t.detail)}` : null,
          ].filter(Boolean).join(' · ')}
        </p>
      )}
    </section>
  )
}

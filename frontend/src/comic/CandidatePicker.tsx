import { Check, RotateCcw } from 'lucide-react'
import { posterUrl } from '../api'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'

import { seconds } from './doc'

type Stage = components['schemas']['PanelStage']
type Group = components['schemas']['PanelCandidates']

const BY: Record<string, string> = { score: 'highest score', manual: 'your choice', single: 'the only one' }

/**
 * A panel's candidates as a contact sheet: each image with its provisional score and seed, the
 * kept one marked and why, and Keep for the others while the render is finished and current.
 * An interrupted group offers Resume for what it is missing. Scores are the provisional scorer's
 * (phase 13) and say so: its criteria are not settled yet.
 */
export function CandidatePicker({ group, stage, current, mono, busy, onKeep, onResume }: {
  group: Group
  stage: Stage
  current: boolean // the run's inputs are the panel's (read against the draft)
  mono: boolean
  busy: boolean
  onKeep: (index: number) => void
  onResume: () => void
}) {
  const finished = stage.run_status === 'review' || stage.run_status === 'accepted'
  const keepable = finished && current
  const scored = group.items.some((c) => c.score)
  const t = group.timing ?? {}
  const made = group.items.filter((c) => c.raw_artifact_id != null).length
  return (
    <section aria-label="Candidates" className="flex flex-col gap-2">
      <div className="flex items-baseline gap-2">
        <span className="text-xs font-medium text-muted-foreground">Candidates</span>
        {scored && <span className="text-xs text-muted-foreground">scores are provisional</span>}
      </div>
      <ul className="grid grid-cols-2 gap-2">
        {group.items.map((c) => {
          const kept = group.selected_index === c.index
          return (
            <li key={c.index} className={`flex min-w-0 flex-col gap-1 rounded-[6px] border p-1.5 ${kept ? 'border-foreground/60' : ''} ${current ? '' : 'opacity-60'}`}>
              {c.raw_artifact_id != null ? (
                <img src={posterUrl(c.raw_artifact_id)} alt={`Candidate ${c.index + 1}`}
                  className={`aspect-square w-full rounded-[4px] bg-muted object-contain ${mono ? 'grayscale' : ''}`} />
              ) : (
                <span className="grid aspect-square w-full place-items-center rounded-[4px] bg-muted text-xs text-muted-foreground">
                  {c.status === 'failed' ? 'failed' : stage.status === 'running' ? 'rendering…' : 'not rendered'}
                </span>
              )}
              <span className="text-xs font-medium tabular-nums" title={c.score ? `P(aesthetic) by ${c.score.scorer} @ ${c.score.version.slice(0, 8)}` : undefined}>
                {c.index + 1}{c.score ? ` · ${c.score.value.toFixed(3)}` : finished && group.count > 1 ? ' · no score' : ''}
              </span>
              <span className="truncate text-xs text-muted-foreground tabular-nums" title={`seed ${c.seed}`}>seed {c.seed}</span>
              {kept ? (
                <span className="flex h-7 items-center gap-1 text-xs font-medium"><Check className="size-3.5" />Kept · {BY[group.selected_by ?? ''] ?? ''}</span>
              ) : (
                <Button size="sm" variant="ghost" className="h-7 text-sm" disabled={busy || !keepable || c.raw_artifact_id == null}
                  aria-label={`Keep candidate ${c.index + 1}`} onClick={() => onKeep(c.index)}>
                  Keep
                </Button>
              )}
              {c.error && <span className="text-xs text-destructive break-words">{c.error}</span>}
            </li>
          )
        })}
      </ul>
      {group.score_error && (
        <p role="alert" className="text-xs font-medium text-destructive break-words">
          Not scored: {group.score_error}. {group.selected_index == null ? 'Keep one to use it.' : ''}
        </p>
      )}
      {!current && <p className="text-xs text-muted-foreground">Made for an earlier version of this panel: render again to choose among new ones.</p>}
      {stage.resume != null && (
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" className="text-sm" disabled={busy} onClick={onResume}>
            <RotateCcw />{stage.resume.length ? `Resume: render ${stage.resume.length} more` : 'Resume: score them'}
          </Button>
          <span className="text-xs text-muted-foreground">
            {made} of {group.count} rendered{stage.resume.length && group.count > 1 ? '; all are scored once the rest are rendered' : ''}
          </span>
        </div>
      )}
      {t.total != null && (
        <p className="text-xs text-muted-foreground tabular-nums">
          This run took {seconds(t.total)}: {[
            t.render ? `rendering ${seconds(t.render)}` : null, // a Keep's run only details
            t.score != null ? `scoring ${t.score.toFixed(1)} s on the CPU` : null,
            t.detail != null ? `face detail ${seconds(t.detail)}` : null,
          ].filter(Boolean).join(', ')}
        </p>
      )}
    </section>
  )
}

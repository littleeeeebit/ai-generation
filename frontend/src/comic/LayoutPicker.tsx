import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errorText } from '../api'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'
import { H, MAX_PANELS, PROVIDER_NAME, W, runtimeText, type LayoutFrames, type Provider } from './doc'

export type Template = components['schemas']['LayoutTemplate']
export type Generated = components['schemas']['GeneratedLayout']
export type Suggested = components['schemas']['CandidatesOut']
export type LayoutStage = components['schemas']['LayoutStage']
export type LayoutChooser = components['schemas']['LayoutChooser']
type Shape = Template['features']['main_shape']
type Order = Template['features']['order']
export type Filters = { count: number | null; shape: Shape | null; order: Order | null }

const LIMIT = 48
const REASONS: Record<string, string> = {
  missing_width: 'a width missing', nonfinite: 'a box not a number', degenerate: 'an empty box', out_of_width: 'a box off the page',
  crossing: 'a frame across two pages', empty: 'no frame', too_many: `over ${MAX_PANELS} frames`, spread: 'a spread inside the page',
  overlap: 'frames drawn over each other', small: 'a frame too thin', order: 'an order not right to left',
}

/** A template drawn from its geometry alone: the page, its frames and their reading order. */
export function LayoutThumb({ layout, className }: { layout: Pick<LayoutFrames, 'panels'>; className?: string }) {
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={className} aria-hidden="true">
      <rect width={W} height={H} className="fill-muted" />
      {layout.panels.map((p) => {
        const [[x0, y0], , [x1, y1]] = p.polygon
        return (
          <g key={p.order}>
            <rect x={x0 * W} y={y0 * H} width={(x1 - x0) * W} height={(y1 - y0) * H} className="fill-card stroke-foreground" strokeWidth={14} />
            <text x={((x0 + x1) / 2) * W} y={((y0 + y1) / 2) * H} dominantBaseline="central" textAnchor="middle" fontSize={180} className="fill-muted-foreground font-medium">
              {p.order + 1}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

const PART = {
  shot: 'shot',
  text: 'text',
  emphasis: 'emphasis',
  tiers: 'tier lines',
  order: 'reading order',
  dominant: 'lead panel',
} as Record<string, string>

const JEV_STATUS: Record<NonNullable<LayoutStage['status']>, string> = {
  running: 'Asking…', review: 'To review', accepted: 'Accepted', failed: 'Failed', cancelled: 'Cancelled', stale: 'Stale: the page changed since',
}

export type JevActions = {
  onAsk: (everyPage: boolean, provider: Provider) => void
  onAccept: (everyAnswered: boolean) => void
  onCancel: (runId: string) => void
  answered: number // pages whose answer waits for review, this one included
  busy: boolean
}


/**
 * The typed layout Choice for the page (phases 11–12): asked of hosted Jev or local Mica with the
 * shortlist below, answered with one of its cards or NONE (the generated layout). Its confidence
 * is how sure the model is of its pick, not how good the layout is. Accept applies the answer's
 * frames, saves and marks it; a card picked by hand instead reads as a manual layout. Asking
 * never falls back to the other provider: a failure is shown and asked again by the user.
 */
function JevChoice({ stage, chooser, source, actions: a }: {
  stage: LayoutStage | undefined; chooser: LayoutChooser; source: LayoutStage['source']; actions: JevActions
}) {
  const [pick, setPick] = useState<Provider>(chooser.provider)
  const r = stage?.result
  const status = stage?.status
  const want = chooser.providers.find((p) => p.id === pick)!
  const ask = !want.ready || a.busy || status === 'running'
  const name = PROVIDER_NAME[(r?.provider ?? stage?.provider ?? pick) as Provider]
  const runtime = stage?.provider === 'mica' ? runtimeText(stage.runtime) : null
  return (
    <div aria-label="Layout choice" role="group" className="flex flex-col gap-2 rounded-[6px] border p-2">
      <div className="flex items-center gap-2">
        <div role="group" aria-label="Ask" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
          {chooser.providers.map((p) => (
            <button key={p.id} type="button" aria-pressed={pick === p.id} title={`${p.name} · ${p.model}${p.why ? ` · ${p.why}` : ''}`}
              className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              onClick={() => setPick(p.id)}>
              {p.name}
            </button>
          ))}
        </div>
        <span className="min-w-0 truncate text-xs font-medium text-muted-foreground">{pick === 'jev' ? 'hosted' : 'local'}{pick === chooser.provider ? ' · default' : ''}</span>
        {status && (
          <span role="status" className={`ml-auto shrink-0 text-xs font-medium ${status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>
            {stage?.cancelling ? 'Cancelling…' : status === 'running' ? `Asking ${name}…` : JEV_STATUS[status]}
          </span>
        )}
      </div>
      {!want.ready && (
        <p className="text-xs text-muted-foreground break-words">{want.why}. Picking a card by hand works without it.</p>
      )}
      {r && (
        <div className="flex gap-2">
          <LayoutThumb layout={{ panels: r.frames.map((polygon, order) => ({ order, polygon })) }} className="aspect-[1702/2400] w-12 shrink-0 rounded-[4px]" />
          <div className="flex min-w-0 flex-col gap-0.5 text-xs tabular-nums">
            <span className="font-medium break-words">{r.choice === 'NONE' ? 'NONE · no library layout fits: the generated one' : `${r.choice} · ${r.layout_id}`}</span>
            <span className="text-muted-foreground">{name}'s confidence in its pick {Math.round(r.confidence * 100)}%</span>
            <span className="text-muted-foreground break-all">{r.model} · {r.seconds.toFixed(2)} s · {r.tokens.input ?? '?'} tokens in</span>
            {stage?.accepted && source !== 'manual' && source !== null && (
              <span className="text-muted-foreground">
                {stage.status === 'accepted' ? `Accepted at rev ${stage.accepted.revision}` : `Laid out as an earlier answer (${stage.accepted.choice}), accepted at rev ${stage.accepted.revision}`}
              </span>
            )}
            {stage?.accepted && source === 'manual' && <span className="text-muted-foreground">Laid out by hand since; the model's answer stays on record</span>}
          </div>
        </div>
      )}
      {runtime && <p className="text-xs text-muted-foreground tabular-nums break-words">Mica {runtime}</p>}
      {stage?.error && <p role="alert" className="text-xs font-medium text-destructive break-words">{stage.error}</p>}
      <div className="flex flex-wrap gap-2">
        {status === 'running' && stage?.run_id ? (
          <Button size="sm" variant="secondary" className="text-sm" disabled={stage.cancelling} onClick={() => a.onCancel(stage.run_id!)}>Cancel</Button>
        ) : status === 'review' ? (
          <Button size="sm" className="text-sm" disabled={a.busy} onClick={() => a.onAccept(false)}>Accept</Button>
        ) : null}
        <Button size="sm" variant={status === 'review' ? 'ghost' : 'secondary'} className="text-sm" disabled={ask} onClick={() => a.onAsk(false, pick)}>
          {stage ? `Ask ${PROVIDER_NAME[pick]} again` : `Ask ${PROVIDER_NAME[pick]}`}
        </Button>
        <Button size="sm" variant="ghost" className="text-sm" disabled={ask} onClick={() => a.onAsk(true, pick)}>Ask for every page</Button>
        {a.answered > 1 && (
          <Button size="sm" variant="ghost" className="text-sm" disabled={a.busy} onClick={() => a.onAccept(true)}>Accept all {a.answered} answered pages</Button>
        )}
      </div>
    </div>
  )
}

/**
 * The layouts ranked for the stored page (POST /comics/{id}/layout-candidates): the library's best
 * fits, then the one generated from the page's intent, which always fits. Ranked for a revision;
 * while the draft differs the last ranking stays, marked, with Save to rank again. Above them,
 * Jev's or Mica's Choice among the same cards; its pick is marked on its card.
 */
export function Suggestions({ episodeId, pageId, revision, unsaved, onSave, onChoose, blocked, jev }: {
  episodeId: string
  pageId: string
  revision: number
  unsaved: boolean
  onSave: () => void
  onChoose: (t: Template | Generated) => void
  blocked: (count: number) => string | null
  jev: { stage: LayoutStage | undefined; chooser: LayoutChooser; source: LayoutStage['source']; actions: JevActions }
}) {
  const q = useQuery({
    queryKey: ['layout-candidates', episodeId, pageId, revision],
    enabled: !unsaved,
    staleTime: Infinity,
    queryFn: async () => {
      const { data, error } = await api.POST('/comics/{id}/layout-candidates', {
        params: { path: { id: episodeId } }, body: { page_id: pageId, expected_revision: revision },
      })
      if (error || !data) throw new Error(errorText((error as { detail?: unknown } | undefined)?.detail))
      return data as Suggested
    },
  })
  // The model's pick, while its answer holds for the page as it is.
  const picked = jev.stage?.status === 'review' || jev.stage?.status === 'accepted' ? jev.stage.result?.layout_id : undefined
  const pickedBy = `${PROVIDER_NAME[(jev.stage?.result?.provider ?? 'jev') as Provider]}'s pick`
  const card = (key: string, layout: Pick<Template, 'panels'>, label: string, title: string, choose: () => void, count: number) => {
    const why = blocked(count)
    const pick = key === picked
    return (
      <li key={key}>
        <button type="button" disabled={!!why} title={title} aria-label={`Use ${title}${pick ? `, ${pickedBy}` : ''}`}
          className={`flex size-full flex-col gap-1.5 rounded-[10px] border bg-card p-1.5 text-left hover:bg-muted disabled:opacity-60 disabled:hover:bg-card focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none ${pick ? 'border-foreground' : ''}`}
          onClick={choose}>
          <LayoutThumb layout={layout} className="aspect-[1702/2400] w-full rounded-[6px]" />
          <span className="text-xs font-medium text-muted-foreground tabular-nums">{label}</span>
          {pick && <span className="text-xs font-medium">{pickedBy}</span>}
          {why && <span className="text-xs text-destructive">{why}</span>}
        </button>
      </li>
    )
  }
  const d = q.data
  return (
    <section aria-label="Suggested for this page" className="flex flex-col gap-2">
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium text-muted-foreground">Suggested for this page</span>
        {unsaved && <Button size="sm" variant="ghost" className="ml-auto text-sm" onClick={onSave}>Save and rank</Button>}
      </div>
      <JevChoice {...jev} />
      {unsaved && !d && <p className="text-xs text-muted-foreground">Ranked from the saved page: save to rank layouts for its panels, shots and lines.</p>}
      {q.isFetching && <p role="status" className="text-xs text-muted-foreground">Ranking…</p>}
      {q.isError && <p role="alert" className="text-xs font-medium text-destructive">Could not rank layouts: {q.error.message}</p>}
      {d && (
        <>
          <p role="status" className="text-xs text-muted-foreground tabular-nums">
            {d.candidates.length
              ? `Best ${d.candidates.length} of ${d.matching.toLocaleString()} library layouts with ${d.intent.count} panels, read right to left`
              : `No library layout fits ${d.intent.count} panel${d.intent.count === 1 ? '' : 's'}${d.manifest_hash ? '' : ' (no library imported)'}: use the generated one`}
            {unsaved ? ` · ranked at rev ${revision}` : ''}
          </p>
          <ul className="grid grid-cols-3 gap-2">
            {d.candidates.map((c, i) => card(
              c.layout_id, c.template, `${i + 1} · ${c.score.toFixed(2)}`,
              `layout ${c.layout_id}, rank ${i + 1}, score ${c.score.toFixed(3)} (${Object.entries(c.parts).map(([k, v]) => `${PART[k] ?? k} ${v.toFixed(2)}`).join(', ')}; lower fits better): ${c.template.description}`,
              () => onChoose(c.template), c.template.features.count,
            ))}
            {card(d.fallback.id, d.fallback, 'Generated', `the generated layout ${d.fallback.id}: ${d.fallback.description}`, () => onChoose(d.fallback), d.fallback.features.count)}
          </ul>
        </>
      )}
    </section>
  )
}

/** One segmented filter, as the mode switches. */
function Segments<T extends string | number>({ label, options, value, onChange }: {
  label: string; options: [T | null, string][]; value: T | null; onChange: (v: T | null) => void
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <div role="group" aria-label={label} className="flex h-7 w-fit max-w-full rounded-[6px] bg-muted p-0.5">
        {options.map(([v, text]) => (
          <button key={String(v)} type="button" aria-pressed={value === v}
            className="min-w-6 rounded-[4px] px-1.5 text-xs font-medium text-muted-foreground tabular-nums aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => onChange(v)}>
            {text}
          </button>
        ))}
      </div>
    </div>
  )
}

/**
 * The layout library (GET /comic-layouts): filters, then templates as geometry thumbnails, most
 * seen first. With `onChoose` each card is a button (the editor's picker, `compact` in the
 * inspector); `blocked` says why a template cannot be used on the page, disabling its card.
 */
export function LayoutPicker({ filters, onFilters, onChoose, blocked, compact = false }: {
  filters: Filters
  onFilters: (f: Filters) => void
  onChoose?: (t: Template) => void
  blocked?: (t: Template) => string | null
  compact?: boolean
}) {
  const { count, shape, order } = filters
  const q = useInfiniteQuery({
    queryKey: ['comic-layouts', count, shape, order],
    initialPageParam: 0,
    // openapi-fetch widens the schema's tuples (a polygon's points) to arrays; the schema's type holds.
    queryFn: async ({ pageParam }) => (await api.GET('/comic-layouts', {
      params: { query: { panel_count: count, main_shape: shape, order, offset: pageParam, limit: LIMIT } },
    })).data as components['schemas']['LayoutPage'],
    getNextPageParam: (last, pages) => (pages.length * LIMIT < last.total ? pages.length * LIMIT : undefined),
  })
  const first = q.data?.pages[0]
  const items = q.data?.pages.flatMap((p) => p.items) ?? []
  const counts = first?.import_counts as { layouts: number; retained_halves: number; halves: number; dropped: Record<string, number> } | null | undefined
  const source = first?.source as { revision: string; licence: string } | null | undefined
  const set = (patch: Partial<Filters>) => onFilters({ ...filters, ...patch })
  return (
    <div className="flex flex-col gap-3">
      {first && !first.manifest_hash ? (
        <p className="text-xs text-muted-foreground">No layout library is imported (tools/fetch_comic_layouts.py). Pages stay editable by hand.</p>
      ) : counts && source && !compact && (
        <div className="flex flex-col gap-1">
          <p className="text-xs font-medium text-muted-foreground tabular-nums">
            {counts.layouts.toLocaleString()} page layouts from {counts.retained_halves.toLocaleString()} of {counts.halves.toLocaleString()} MangaZero
            pages (rev {source.revision.slice(0, 7)}, {source.licence}). Frame boxes only, fitted into this page's margins: the source's own margins,
            bleed and slanted borders are not kept.
          </p>
          <details className="text-xs text-muted-foreground">
            <summary className="w-fit cursor-pointer font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
              Pages left out: {Object.values(counts.dropped).reduce((a, b) => a + b, 0).toLocaleString()}
            </summary>
            <ul className="mt-1 grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-x-4 tabular-nums">
              {Object.entries(counts.dropped).filter(([, n]) => n > 0).sort(([, a], [, b]) => b - a).map(([k, n]) => (
                <li key={k}>{REASONS[k] ?? k} · {n.toLocaleString()}</li>
              ))}
            </ul>
          </details>
        </div>
      )}
      <div className="flex flex-wrap gap-x-4 gap-y-2">
        <Segments label="Panels" value={count} onChange={(v) => set({ count: v })}
          options={[[null, 'Any'], ...Array.from({ length: MAX_PANELS }, (_, i) => [i + 1, String(i + 1)] as [number, string])]} />
        <Segments label="Largest panel" value={shape} onChange={(v) => set({ shape: v })}
          options={[[null, 'Any'], ['wide', 'Wide'], ['square', 'Square'], ['tall', 'Tall']]} />
        <Segments label="Reading order" value={order} onChange={(v) => set({ order: v })}
          options={[[null, 'Any'], ['rtl', 'Right to left'], ['review', 'To review']]} />
      </div>
      {first && first.manifest_hash !== '' && (
        <p role="status" className="text-xs font-medium text-muted-foreground tabular-nums">
          {first.total.toLocaleString()} layout{first.total === 1 ? '' : 's'}{items.length < first.total ? `, ${items.length} shown` : ''}
        </p>
      )}
      {q.isError && <p role="alert" className="text-xs font-medium text-destructive">Could not load layouts: {String(q.error)}</p>}
      <ul className={compact ? 'grid grid-cols-3 gap-2' : 'grid grid-cols-[repeat(auto-fill,minmax(136px,1fr))] gap-3'}>
        {items.map((t) => {
          const why = blocked?.(t) ?? null
          const provenance = `row ${t.source.row} · half ${t.source.half}${t.duplicates.length ? ` · seen ${t.duplicates.length + 1}×` : ''}`
          const body = (
            <>
              <LayoutThumb layout={t} className="aspect-[1702/2400] w-full rounded-[6px]" />
              {compact ? (
                <span className="text-xs font-medium text-muted-foreground tabular-nums">{t.features.rows.join('-')}</span>
              ) : (
                <span className="flex flex-col gap-1">
                  <span className="text-xs text-muted-foreground">{t.description}</span>
                  <span className="text-xs font-medium text-muted-foreground tabular-nums">{t.id} · {provenance}</span>
                </span>
              )}
              {why && <span className="text-xs text-destructive">{why}</span>}
            </>
          )
          const title = `${t.id} · ${t.description} ${provenance}`
          return (
            <li key={t.id}>
              {onChoose ? (
                <button type="button" disabled={!!why} title={title} aria-label={`Use layout ${t.id}: ${t.description}`}
                  className="flex size-full flex-col gap-1.5 rounded-[10px] border bg-card p-1.5 text-left hover:bg-muted disabled:opacity-60 disabled:hover:bg-card focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                  onClick={() => onChoose(t)}>
                  {body}
                </button>
              ) : (
                <div title={title} className="flex size-full flex-col gap-1.5 rounded-[10px] border bg-card p-1.5">{body}</div>
              )}
            </li>
          )
        })}
      </ul>
      {q.hasNextPage && (
        <Button size="sm" variant="secondary" className="self-start text-sm" disabled={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>
          Show {LIMIT} more
        </Button>
      )}
    </div>
  )
}

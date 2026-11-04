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
  missing_width: '너비 없음', nonfinite: '숫자가 아닌 상자', degenerate: '빈 상자', out_of_width: '쪽 밖의 상자',
  crossing: '두 쪽에 걸친 틀', empty: '틀 없음', too_many: `틀 ${MAX_PANELS}개 초과`, spread: '쪽 안의 펼침면',
  overlap: '겹친 틀', small: '너무 얇은 틀', order: '오른쪽→왼쪽이 아닌 순서',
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
  shot: '샷',
  text: '글',
  emphasis: '강조',
  tiers: '단 나눔',
  order: '읽는 순서',
  dominant: '주 컷',
  people: '인물 폭',
} as Record<string, string>

const JEV_STATUS: Record<NonNullable<LayoutStage['status']>, string> = {
  running: '묻는 중', review: '검토', accepted: '확정', failed: '실패', cancelled: '취소됨', stale: '이후 쪽이 바뀜',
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
    <div aria-label="레이아웃 고르기" role="group" className="flex flex-col gap-2 rounded-[6px] border p-2">
      <div className="flex items-center gap-2">
        <div role="group" aria-label="물어볼 곳" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
          {chooser.providers.map((p) => (
            <button key={p.id} type="button" aria-pressed={pick === p.id} title={`${p.name} · ${p.model}${p.why ? ` · ${p.why}` : ''}`}
              className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              onClick={() => setPick(p.id)}>
              {p.name}
            </button>
          ))}
        </div>
        <span className="min-w-0 text-xs font-medium text-muted-foreground">{pick === 'jev' ? '외부' : '로컬'}{pick === chooser.provider ? ' · 기본' : ''}</span>
        {status && (
          <span role="status" className={`ml-auto shrink-0 text-xs font-medium ${status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>
            {stage?.cancelling ? '취소하는 중' : status === 'running' ? `${name}에게 묻는 중` : JEV_STATUS[status]}
          </span>
        )}
      </div>
      {!want.ready && (
        <p className="text-xs text-muted-foreground break-words">{want.why} · 카드를 직접 고르면 됨</p>
      )}
      {r && (
        <div className="flex gap-2">
          <LayoutThumb layout={{ panels: r.frames.map((polygon, order) => ({ order, polygon })) }} className="aspect-[1702/2400] w-12 shrink-0 rounded-[4px]" />
          <div className="flex min-w-0 flex-col gap-0.5 text-xs tabular-nums">
            <span className="font-medium break-words">{r.choice === 'NONE' ? 'NONE · 맞는 레이아웃 없음: 생성한 것' : `${r.choice} · ${r.layout_id}`}</span>
            <span className="text-muted-foreground">{name} 확신 {Math.round(r.confidence * 100)}%</span>
            <span className="text-muted-foreground break-all">{r.model} · {r.seconds.toFixed(2)}초 · 입력 토큰 {r.tokens.input ?? '?'}</span>
            {stage?.accepted && source !== 'manual' && source !== null && (
              <span className="text-muted-foreground">
                {stage.status === 'accepted' ? `${stage.accepted.revision}판에서 확정` : `이전 답(${stage.accepted.choice})대로 배치, ${stage.accepted.revision}판에서 확정`}
              </span>
            )}
            {stage?.accepted && source === 'manual' && <span className="text-muted-foreground">이후 손으로 배치함 · 모델의 답은 기록에 남음</span>}
          </div>
        </div>
      )}
      {runtime && <p className="text-xs text-muted-foreground tabular-nums break-words">Mica {runtime}</p>}
      {stage?.error && <p role="alert" className="text-xs font-medium text-destructive break-words">{stage.error}</p>}
      <div className="flex flex-wrap gap-2">
        {status === 'running' && stage?.run_id ? (
          <Button size="sm" variant="secondary" className="text-sm" disabled={stage.cancelling} onClick={() => a.onCancel(stage.run_id!)}>취소</Button>
        ) : status === 'review' ? (
          <Button size="sm" className="text-sm" disabled={a.busy} onClick={() => a.onAccept(false)}>확정</Button>
        ) : null}
        <Button size="sm" variant={status === 'review' ? 'ghost' : 'secondary'} className="text-sm" disabled={ask} onClick={() => a.onAsk(false, pick)}>
          {PROVIDER_NAME[pick]}에게 {stage ? '다시 ' : ''}묻기
        </Button>
        <Button size="sm" variant="ghost" className="text-sm" disabled={ask} onClick={() => a.onAsk(true, pick)}>모든 쪽 묻기</Button>
        {a.answered > 1 && (
          <Button size="sm" variant="ghost" className="text-sm" disabled={a.busy} onClick={() => a.onAccept(true)}>답한 {a.answered}쪽 모두 확정</Button>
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
  const pickedBy = `${PROVIDER_NAME[(jev.stage?.result?.provider ?? 'jev') as Provider]}의 선택`
  const card = (key: string, layout: Pick<Template, 'panels'>, label: string, title: string, choose: () => void, count: number) => {
    const why = blocked(count)
    const pick = key === picked
    return (
      <li key={key}>
        <button type="button" disabled={!!why} title={title} aria-label={`${title} 쓰기${pick ? `, ${pickedBy}` : ''}`}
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
    <section aria-label="이 쪽에 맞는 레이아웃" className="flex flex-col gap-2">
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium text-muted-foreground">이 쪽에 맞는 레이아웃</span>
        {unsaved && <Button size="sm" variant="ghost" className="ml-auto text-sm" onClick={onSave}>저장하고 다시 고르기</Button>}
      </div>
      <JevChoice {...jev} />
      {q.isFetching && <p role="status" className="text-xs text-muted-foreground">고르는 중</p>}
      {q.isError && <p role="alert" className="text-xs font-medium text-destructive">레이아웃을 못 고름: {q.error.message}</p>}
      {d && (
        <>
          <p role="status" className="text-xs text-muted-foreground tabular-nums">
            {d.candidates.length
              ? `컷 ${d.intent.count}개 레이아웃 ${d.matching.toLocaleString()}개 중 상위 ${d.candidates.length}개`
              : `컷 ${d.intent.count}개에 맞는 레이아웃 없음${d.manifest_hash ? '' : ' (라이브러리 없음)'}: 생성한 것을 씀`}
            {unsaved ? ` · 저장된 ${revision}판 기준` : ''}
          </p>
          <ul className="grid grid-cols-3 gap-2">
            {d.candidates.map((c, i) => card(
              c.layout_id, c.template, `${i + 1} · ${c.score.toFixed(2)}`,
              `레이아웃 ${c.layout_id}, ${i + 1}위, 점수 ${c.score.toFixed(3)} (${Object.entries(c.parts).map(([k, v]) => `${PART[k] ?? k} ${v.toFixed(2)}`).join(', ')}; 낮을수록 잘 맞음): ${c.template.description}`,
              () => onChoose(c.template), c.template.features.count,
            ))}
            {card(d.fallback.id, d.fallback, '생성', `생성한 레이아웃 ${d.fallback.id}: ${d.fallback.description}`, () => onChoose(d.fallback), d.fallback.features.count)}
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
        <p className="text-xs text-muted-foreground">레이아웃 라이브러리 없음 (tools/fetch_comic_layouts.py)</p>
      ) : counts && source && !compact && (
        <div className="flex flex-col gap-1">
          <p className="text-xs font-medium text-muted-foreground tabular-nums">
            MangaZero {counts.halves.toLocaleString()}쪽 중 {counts.retained_halves.toLocaleString()}쪽에서 레이아웃 {counts.layouts.toLocaleString()}개
            (rev {source.revision.slice(0, 7)}, {source.licence}) · 틀 상자만, 이 쪽 여백에 맞춤
          </p>
          <details className="text-xs text-muted-foreground">
            <summary className="w-fit cursor-pointer font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
              뺀 쪽 {Object.values(counts.dropped).reduce((a, b) => a + b, 0).toLocaleString()}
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
        <Segments label="컷 수" value={count} onChange={(v) => set({ count: v })}
          options={[[null, '모두'], ...Array.from({ length: MAX_PANELS }, (_, i) => [i + 1, String(i + 1)] as [number, string])]} />
        <Segments label="가장 큰 컷" value={shape} onChange={(v) => set({ shape: v })}
          options={[[null, '모두'], ['wide', '가로'], ['square', '정사각'], ['tall', '세로']]} />
        <Segments label="읽는 순서" value={order} onChange={(v) => set({ order: v })}
          options={[[null, '모두'], ['rtl', '오른쪽→왼쪽'], ['review', '검토 필요']]} />
      </div>
      {first && first.manifest_hash !== '' && (
        <p role="status" className="text-xs font-medium text-muted-foreground tabular-nums">
          레이아웃 {first.total.toLocaleString()}개{items.length < first.total ? ` 중 ${items.length}개 표시` : ''}
        </p>
      )}
      {q.isError && <p role="alert" className="text-xs font-medium text-destructive">레이아웃을 못 불러옴: {String(q.error)}</p>}
      <ul className={compact ? 'grid grid-cols-3 gap-2' : 'grid grid-cols-[repeat(auto-fill,minmax(136px,1fr))] gap-3'}>
        {items.map((t) => {
          const why = blocked?.(t) ?? null
          const provenance = `${t.source.row}행 · ${t.source.half}${t.duplicates.length ? ` · ${t.duplicates.length + 1}번 나옴` : ''}`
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
                <button type="button" disabled={!!why} title={title} aria-label={`레이아웃 ${t.id} 쓰기: ${t.description}`}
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
          {LIMIT}개 더 보기
        </Button>
      )}
    </div>
  )
}

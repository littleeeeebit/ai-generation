import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errorText } from '../api'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'
import { PROVIDER_NAME, runtimeText, type Provider } from './doc'
import { LayoutThumb } from './LayoutPicker'

type Comparison = components['schemas']['Comparison']
type Item = components['schemas']['ComparisonItem']
type Side = components['schemas']['ComparisonSide']
type Judgment = NonNullable<Item['judgment']>

const detail = (e: unknown) => errorText((e as { detail?: unknown } | undefined)?.detail)
const STATUS: Record<Comparison['status'], string> = {
  running: '실행 중', needs_review: '판정 필요', adopted: 'Mica 채택', retained_jev: 'Jev 유지', failed: '실패',
}
const JUDGMENTS: [Judgment, string][] = [['better_a', 'A가 낫다'], ['better_b', 'B가 낫다'], ['equal', '같다'], ['neither', '둘 다 아님']]
const SHOT: Record<string, string> = { close_up: '클로즈업', bust: '흉상', cowboy: '허벅지까지', full_body: '전신', wide: '원경' }
const ANGLE: Record<string, string> = { above: '위에서', below: '아래에서', dutch: '기울임' }
const KIND: Record<string, string> = { action: '액션', against: '대치', dialogue: '대화', quiet: '정적', reveal: '드러냄' }

const listQuery = { queryKey: ['choice-comparisons'], queryFn: async () => (await api.GET('/comic-choice-comparisons')).data! }

/**
 * The layout chooser (phase 12): Jev and local Mica asked the same frozen corpus, their top-1
 * agreement against the 85% threshold, the disagreements judged blind, and Mica adopted only
 * when every check holds. Until each disagreement is judged the screen never says which of A and
 * B is Jev.
 */
export function ChoiceCompare() {
  const qc = useQueryClient()
  const list = useQuery({ ...listQuery, refetchInterval: (q) => (q.state.data?.comparisons.some((c) => c.status === 'running') ? 1000 : false) })
  const [open, setOpen] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const d = list.data
  const running = d?.comparisons.find((c) => c.status === 'running')
  const shown = open ?? d?.comparisons[0]?.id ?? null
  async function start() {
    setError(null)
    const { data, error: e } = await api.POST('/comic-choice-comparisons', { body: { corpus_id: d?.corpora[0] ?? 'v1' } })
    if (e || !data) return setError(detail(e))
    setOpen(data.id)
    await qc.invalidateQueries({ queryKey: listQuery.queryKey })
  }
  if (!d) return list.isError ? <p role="alert" className="text-xs font-medium text-destructive">비교 목록을 불러오지 못함</p> : null
  const current = d.current as Provider
  const blocked = !d.jev.ready ? 'TYPESAFE_API_KEY 없음: 설정에서 넣고 백엔드를 다시 시작' : !d.mica.ready ? String(d.mica.why) : null
  return (
    <div className="flex max-w-[960px] flex-col gap-4">
      <section aria-label="레이아웃 비교" className="flex flex-col gap-2">
        <p className="text-sm">
          기본 레이아웃 선택: <span className="font-medium">{PROVIDER_NAME[current]}</span>
        </p>
        <p className="text-xs text-muted-foreground tabular-nums break-words">
          Mica · {String(d.mica.model)} · rev {String(d.mica.revision).slice(0, 7)} · {String(d.mica.quant)} · 로컬, GPU 단독 사용
          {d.mica.ready ? '' : ` · ${String(d.mica.why)}`}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" className="text-sm" disabled={!!running || !!blocked} onClick={() => void start()}>
            {d.corpora[0]} 코퍼스로 비교 (200쪽)
          </Button>
          <span className="text-xs text-muted-foreground">약 3분</span>
        </div>
        {blocked && <p className="text-xs text-muted-foreground">{blocked}</p>}
        {error && <p role="alert" className="text-xs font-medium text-destructive break-words">{error}</p>}
      </section>
      {d.comparisons.length > 0 && (
        <section aria-label="비교 기록" className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted-foreground">비교 기록</span>
          <ul className="flex flex-col">
            {d.comparisons.map((c) => (
              <li key={c.id}>
                <button type="button" aria-pressed={c.id === shown}
                  className="flex h-7 w-full items-center gap-3 rounded-[6px] px-2 text-left text-xs tabular-nums hover:bg-muted aria-pressed:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                  onClick={() => setOpen(c.id)}>
                  <span className="text-muted-foreground">{new Date(c.created_at).toLocaleString()}</span>
                  <span className="font-medium">{STATUS[c.status as Comparison['status']] ?? c.status}</span>
                  <span className="text-muted-foreground">{c.agreements !== null ? `${c.count}쪽 중 ${c.agreements}쪽 일치` : c.error ?? ''}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {shown && <Report key={shown} id={shown} />}
    </div>
  )
}

function Report({ id }: { id: string }) {
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const q = useQuery({
    queryKey: ['choice-comparison', id],
    queryFn: async () => (await api.GET('/comic-choice-comparisons/{cid}', { params: { path: { cid: id } } })).data as Comparison,
    refetchInterval: (s) => (s.state.data?.status === 'running' ? 1000 : false),
  })
  const c = q.data
  const job = useQuery({
    queryKey: ['job', c?.job_id],
    enabled: c?.status === 'running' && c.job_id !== null,
    queryFn: async () => (await api.GET('/jobs/{id}', { params: { path: { id: c!.job_id! } } })).data,
    refetchInterval: 1000,
  })
  if (!c) return null
  const set = (next: Comparison) => {
    qc.setQueryData(['choice-comparison', id], next)
    void qc.invalidateQueries({ queryKey: listQuery.queryKey })
  }
  async function judge(item: string, judgment: Judgment) {
    setError(null)
    const { data, error: e } = await api.POST('/comic-choice-comparisons/{cid}/judgments', {
      params: { path: { cid: id } }, body: { items: [{ id: item, judgment }] },
    })
    if (e || !data) return setError(detail(e))
    set(data as Comparison)
  }
  async function adopt() {
    setBusy(true)
    setError(null)
    const { data, error: e } = await api.POST('/comic-choice-comparisons/{cid}/adopt', { params: { path: { cid: id } }, body: { report_hash: c!.report_hash } })
    setBusy(false)
    if (e || !data) return setError(detail(e))
    set(data as Comparison)
  }
  async function cancel() {
    await api.DELETE('/jobs/{id}', { params: { path: { id: c!.job_id! } } })
    void q.refetch()
  }
  const m = c.metrics as null | {
    count: number; needed: number; agreements: number; agreement_rate: number
    failed: number; failures: Record<Provider, number> | null; latency: Record<Provider, { p50: number | null; p95: number | null }>; models: Record<Provider, string[]>
  }
  const ms = (v: number | null | undefined) => (v === null || v === undefined ? '–' : `${Math.round(v * 1000)} ms`)
  const left = c.items.length - c.judged
  return (
    <section aria-label="비교 결과" className="flex flex-col gap-3 border-t pt-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-base font-semibold">{STATUS[c.status]}</h2>
        <span className="text-xs text-muted-foreground tabular-nums">
          코퍼스 {c.corpus_id} · {c.count}쪽 · 채택 기준 {c.threshold}% · 보고서 {c.report_hash.slice(0, 8)}
        </span>
        {c.status === 'running' && (
          <>
            <span role="status" className="text-xs font-medium text-muted-foreground tabular-nums">
              {job.data ? `${Math.round(job.data.progress * 100)}% · ${job.data.progress < 0.5 ? 'Jev에 묻는 중' : 'Mica에 묻는 중'}` : '대기 중'}
            </span>
            <Button size="sm" variant="secondary" className="text-sm" onClick={() => void cancel()}>취소</Button>
          </>
        )}
      </div>
      {c.error && <p role="alert" className="text-xs font-medium text-destructive break-words">{c.error}</p>}
      {m && (
        <dl className="grid grid-cols-[repeat(auto-fill,minmax(180px,1fr))] gap-2">
          <Stat label="1순위 일치" value={`${m.count}쪽 중 ${m.agreements}쪽`} note={`${(m.agreement_rate * 100).toFixed(1)}% · 채택하려면 ${m.needed}쪽`} />
          <Stat label="실패한 답" value={m.failures ? `Jev ${m.failures.jev} · Mica ${m.failures.mica}` : `모두 ${m.failed}`}
            note={m.failures ? '불일치로 셈' : '불일치로 셈 · 모두 판정하면 쪽별로 공개'} />
          <Stat label="Jev 응답 시간" value={`${ms(m.latency.jev.p50)} p50`} note={`${ms(m.latency.jev.p95)} p95 · ${m.models.jev.join(', ') || '–'}`} />
          <Stat label="Mica 응답 시간" value={`${ms(m.latency.mica.p50)} p50`} note={`${ms(m.latency.mica.p95)} p95 · ${c.quant}`} />
          <Stat label="Mica GPU 사용" value={c.memory.peak_mib !== undefined && c.memory.baseline_mib !== undefined ? `${(Number(c.memory.peak_mib) - Number(c.memory.baseline_mib)).toLocaleString()} MiB` : '–'}
            note={runtimeText(c.memory) ?? ''} />
        </dl>
      )}
      {!m && Object.keys(c.memory).length > 0 && <p className="text-xs text-muted-foreground tabular-nums">Mica {runtimeText(c.memory)}</p>}
      {c.status !== 'running' && c.status !== 'failed' && (
        <div className="flex flex-col gap-1.5">
          {c.status === 'adopted' ? (
            <p className="text-sm">{String(c.adoption?.at ?? '')}부터 Mica가 기본 레이아웃 선택</p>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" className="text-sm" disabled={!c.adoptable || busy} onClick={() => void adopt()}>Mica 채택</Button>
              <span className="text-xs text-muted-foreground">{c.adoptable ? '모든 조건 충족' : 'Jev가 기본으로 남음'}</span>
            </div>
          )}
          {c.why_not.length > 0 && c.status !== 'adopted' && (
            <ul className="list-disc pl-5 text-xs text-muted-foreground">{c.why_not.map((w) => <li key={w}>{w}</li>)}</ul>
          )}
        </div>
      )}
      {error && <p role="alert" className="text-xs font-medium text-destructive break-words">{error}</p>}
      {c.items.length > 0 && (
        <section aria-label="불일치" className="flex flex-col gap-2">
          <div className="flex flex-wrap items-baseline gap-x-3">
            <h3 className="text-sm font-medium">불일치{c.judgeable || c.judged > 0 ? ` · ${c.items.length}쪽 중 ${c.judged}쪽 판정` : ''}</h3>
            <span className="text-xs text-muted-foreground">
              {!c.judgeable && c.judged === 0 ? '눈가림 판정 불가: 쪽마다 Jev·Mica를 밝힘'
                : c.revealed ? '모두 판정함: A·B가 누구인지 공개'
                : `A·B가 누구인지는 모두 판정하면 공개 (${left}쪽 남음)`}
            </span>
          </div>
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(300px,1fr))] gap-3">
            {c.items.map((it) => <ItemCard key={it.id} item={it} onJudge={(j) => void judge(it.id, j)} locked={!c.judgeable} />)}
          </ul>
        </section>
      )}
    </section>
  )
}

function Stat({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="flex flex-col gap-0.5 rounded-[10px] border bg-card p-3">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="text-sm font-medium tabular-nums">{value}</dd>
      <dd className="text-xs text-muted-foreground tabular-nums break-words">{note}</dd>
    </div>
  )
}

type Intent = {
  side?: string; turn_hook?: string; emphasis_hint?: string
  panels: { shot?: string; angle?: string; action?: string; line_lengths?: number[]; emphasis?: number }[]
}

function Preview({ side, label, provider }: { side: Side; label: string; provider?: string | null }) {
  const who = provider ? ` · ${PROVIDER_NAME[provider as Provider]}` : ''
  return (
    <figure className="flex min-w-0 flex-1 flex-col gap-1">
      {side.frames ? (
        <LayoutThumb layout={{ panels: side.frames.map((polygon, order) => ({ order, polygon })) }} className="aspect-[1702/2400] w-full rounded-[6px]" />
      ) : (
        <div className="flex aspect-[1702/2400] w-full items-center justify-center rounded-[6px] bg-muted p-2 text-center text-xs text-muted-foreground">답 없음</div>
      )}
      <figcaption className="text-xs font-medium tabular-nums">
        {label} · {side.choice === 'NONE' ? 'NONE (생성)' : side.choice ?? '실패'}<span className="text-muted-foreground">{who}</span>
      </figcaption>
    </figure>
  )
}

function ItemCard({ item, onJudge, locked }: { item: Item; onJudge: (j: Judgment) => void; locked: boolean }) {
  const intent = item.page_intent as unknown as Intent
  return (
    <li className="flex flex-col gap-2 rounded-[10px] border bg-card p-3">
      <div className="flex items-baseline gap-2 text-xs tabular-nums">
        <span className="font-medium">{item.id}</span>
        <span className="text-muted-foreground">칸 {item.panels}개 · {KIND[item.kind] ?? item.kind} · {intent.side === 'left' ? '왼쪽' : intent.side === 'right' ? '오른쪽' : intent.side} 쪽</span>
      </div>
      {(intent.turn_hook || intent.emphasis_hint) && (
        <p className="text-xs text-muted-foreground break-words">
          {intent.turn_hook && <>넘김: {intent.turn_hook}</>}{intent.turn_hook && intent.emphasis_hint ? ' · ' : ''}{intent.emphasis_hint && <>강조: {intent.emphasis_hint}</>}
        </p>
      )}
      <ol className="text-xs text-muted-foreground tabular-nums">
        {intent.panels.map((p, i) => (
          <li key={i} className="break-words">
            {i + 1} · {SHOT[p.shot ?? ''] ?? p.shot}{p.angle && p.angle !== 'eye_level' ? `, ${ANGLE[p.angle] ?? p.angle}` : ''}
            {' · '}{p.line_lengths?.length ? `대사 ${p.line_lengths.length}줄` : '대사 없음'}
            {' · '}강조 {(p.emphasis ?? 0.5).toFixed(2)}{p.action ? ` · ${p.action}` : ''}
          </li>
        ))}
      </ol>
      <div className="flex gap-2">
        <Preview side={item.a} label="A" provider={item.a_provider} />
        <Preview side={item.b} label="B" provider={item.b_provider} />
      </div>
      <div role="group" aria-label={`${item.id} 판정`} className="grid grid-cols-2 gap-1 rounded-[6px] bg-muted p-0.5">
        {JUDGMENTS.map(([j, text]) => (
          <button key={j} type="button" aria-pressed={item.judgment === j} disabled={locked}
            className="h-6 rounded-[4px] px-1.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground disabled:opacity-60 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => onJudge(j)}>
            {text}
          </button>
        ))}
      </div>
    </li>
  )
}

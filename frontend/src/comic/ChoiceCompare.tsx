import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errorText } from '../api'
import type { components } from '../api/schema'
import { Icon } from '../ui/icons'
import { PROVIDER_NAME, runtimeText, type Provider } from './doc'
import { LayoutThumb } from './LayoutPicker'
import '../ui/layout-comparison.css'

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
const reportQuery = (id: string) => ({
  queryKey: ['choice-comparison', id],
  queryFn: async () => (await api.GET('/comic-choice-comparisons/{cid}', { params: { path: { cid: id } } })).data as Comparison,
  refetchInterval: (s: { state: { data?: Comparison } }) => (s.state.data?.status === 'running' ? 1000 : false),
})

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
  const [sheet, setSheet] = useState(false)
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
  if (!d) return list.isError ? <p role="alert" className="invalid">비교 목록을 불러오지 못함</p> : null
  const current = d.current as Provider
  const blocked = !d.jev.ready ? 'TYPESAFE_API_KEY 없음: 설정에서 넣고 백엔드를 다시 시작' : !d.mica.ready ? String(d.mica.why) : null
  return (
    <div className="layout-comparison">
      <section className="review" aria-label="불일치">
        <div className="review-inner">
          <header className="top" data-ui-shell="header">
            <div className="phone-header phone-only">
              <div className="brand"><Icon name="mark" /><span>studio</span></div>
              <span className="mobile-name phone-only">레이아웃 비교</span>
            </div>
            {shown && <ReviewHead id={shown} />}
          </header>
          {shown ? <ReviewItems id={shown} /> : <p className="empty">비교 기록 없음 · 오른쪽에서 비교를 시작하세요</p>}
        </div>
      </section>
      <aside className="results" aria-label="비교 결과">
        <div className="report-title">
          <h2>레이아웃 비교</h2>
          <span className="badge" data-state>기본: {PROVIDER_NAME[current]}</span>
        </div>
        <section aria-label="레이아웃 비교">
          <p className="model-data">
            Mica · {String(d.mica.model)} · rev {String(d.mica.revision).slice(0, 7)} · {String(d.mica.quant)} · 로컬, GPU 단독 사용
            {d.mica.ready ? '' : ` · ${String(d.mica.why)}`}
          </p>
          <div className="start-row">
            <button type="button" className="run-button" disabled={!!running || !!blocked} onClick={() => void start()}>
              <Icon name="play" />{d.corpora[0]} 코퍼스로 비교 (200쪽)
            </button>
            <span className="muted">약 3분</span>
          </div>
          {blocked && <p className="note">{blocked}</p>}
          {error && <p role="alert" className="invalid">{error}</p>}
        </section>
        {d.comparisons.length > 0 && (
          <section aria-label="비교 기록">
            <h3>비교 기록</h3>
            <ul className="history-list">
              {d.comparisons.map((c) => (
                <li key={c.id}>
                  <button type="button" className="history-row" aria-pressed={c.id === shown} onClick={() => setOpen(c.id)}>
                    <time dateTime={c.created_at}>{new Date(c.created_at).toLocaleString()}</time>
                    <span data-state>{STATUS[c.status as Comparison['status']] ?? c.status}</span>
                    <span>{c.agreements !== null ? `${c.count}쪽 중 ${c.agreements}쪽 일치` : c.error ?? ''}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {shown && <ResultsPanel id={shown} />}
      </aside>
      <button type="button" className="ghost management-open phone-only" aria-haspopup="dialog" aria-controls="management" onClick={() => setSheet(true)}>
        <Icon name="report" />비교 관리
      </button>
      <dialog id="management" open={sheet} aria-labelledby="management-title" onClose={() => setSheet(false)}>
        <div className="dialog-title">
          <h2 id="management-title">비교 관리</h2>
          <button type="button" className="icon" aria-label="닫기" onClick={() => setSheet(false)}><Icon name="close" /></button>
        </div>
        <div className="dialog-body">
          {shown && <ResultsPanel id={shown} />}
        </div>
      </dialog>
    </div>
  )
}

function useReport(id: string) {
  const q = useQuery(reportQuery(id))
  return q.data
}

function ReviewHead({ id }: { id: string }) {
  const c = useReport(id)
  if (!c) return null
  const left = c.items.length - c.judged
  return (
    <div className="review-head">
      <div className="remaining">
        <h1 aria-live="polite">{left > 0 ? <><b>{left}</b>쪽 남음</> : '모두 판정함'}</h1>
        <span className="muted">
          {!c.judgeable && c.judged === 0 ? '눈가림 판정 불가: 쪽마다 Jev·Mica를 밝힘'
            : c.revealed ? 'A·B가 누구인지 공개' : 'A·B가 누구인지는 모두 판정하면 공개'}
        </span>
      </div>
      <div className="blind pc-only">
        <Icon name={c.revealed ? 'check' : 'lock'} />
        <span className="blind-text">{c.revealed ? '모두 판정함 · A·B가 누구인지 공개' : 'A·B가 누구인지는 모두 판정하면 공개'}</span>
      </div>
    </div>
  )
}

function ReviewItems({ id }: { id: string }) {
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const c = useReport(id)
  if (!c) return null
  async function judge(item: string, judgment: Judgment) {
    setError(null)
    const { data, error: e } = await api.POST('/comic-choice-comparisons/{cid}/judgments', {
      params: { path: { cid: id } }, body: { items: [{ id: item, judgment }] },
    })
    if (e || !data) return setError(detail(e))
    qc.setQueryData(['choice-comparison', id], data as Comparison)
    void qc.invalidateQueries({ queryKey: listQuery.queryKey })
  }
  if (c.items.length === 0) return <p className="empty">불일치 없음</p>
  return (
    <section aria-label="불일치" className="review-items">
      <div className="review-bar">
        <h3>불일치{c.judgeable || c.judged > 0 ? ` · ${c.items.length}쪽 중 ${c.judged}쪽 판정` : ''}</h3>
        {error && <p role="alert" className="invalid">{error}</p>}
      </div>
      <ul className="items">
        {c.items.map((it) => <ItemCard key={it.id} item={it} onJudge={(j) => void judge(it.id, j)} locked={!c.judgeable} />)}
      </ul>
    </section>
  )
}

function ResultsPanel({ id }: { id: string }) {
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const c = useReport(id)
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
    void qc.refetchQueries({ queryKey: ['choice-comparison', id] })
  }
  const m = c.metrics as null | {
    count: number; needed: number; agreements: number; agreement_rate: number
    failed: number; failures: Record<Provider, number> | null; latency: Record<Provider, { p50: number | null; p95: number | null }>; models: Record<Provider, string[]>
  }
  const ms = (v: number | null | undefined) => (v === null || v === undefined ? '–' : `${Math.round(v * 1000)} ms`)
  const left = c.items.length - c.judged
  return (
    <section className="report" aria-label="비교 결과">
      <div className="report-title">
        <h2>비교 결과</h2>
        <span className="badge" data-state>{STATUS[c.status]}</span>
      </div>
      <p className="report-ref">코퍼스 {c.corpus_id} · {c.count}쪽 · 채택 기준 {c.threshold}% · 보고서 <span className="mono">{c.report_hash.slice(0, 8)}</span></p>
      {c.status === 'running' && (
        <div className="running">
          <span role="status">{job.data ? `${Math.round(job.data.progress * 100)}% · ${job.data.progress < 0.5 ? 'Jev에 묻는 중' : 'Mica에 묻는 중'}` : '대기 중'}</span>
          <button type="button" className="ghost" onClick={() => void cancel()}>취소</button>
        </div>
      )}
      {c.error && <p role="alert" className="invalid">{c.error}</p>}
      {m && (
        <section className="metric" aria-labelledby="agreement">
          <h3 id="agreement">1순위 일치</h3>
          <div className="metric-main">{(m.agreement_rate * 100).toFixed(1)}<small>%</small></div>
          <div className="metric-caption">{m.count}쪽 중 {m.agreements}쪽 일치</div>
          <div className="track" role="meter" aria-label="1순위 일치율" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Number((m.agreement_rate * 100).toFixed(1))}>
            <i style={{ width: `${Math.min(100, m.agreement_rate * 100)}%` }} />
          </div>
          <div className="threshold"><span>채택 기준</span><strong className="mono">{c.threshold}%</strong></div>
        </section>
      )}
      <div className="report-rows">
        <div className="report-row"><span>실패한 답</span><strong>{m ? (m.failures ? `Jev ${m.failures.jev} · Mica ${m.failures.mica}` : `모두 ${m.failed}`) : '–'}</strong></div>
        <div className="report-row"><span>불일치</span><strong>{c.items.length}쪽</strong></div>
        <div className="report-row"><span>판정</span><strong>{c.judged} / {c.items.length}쪽</strong></div>
        <div className="report-row"><span>기본 레이아웃 선택</span><strong>{c.status === 'adopted' ? 'Mica' : 'Jev'}</strong></div>
        {m && <div className="report-row"><span>Jev 응답 시간</span><strong>{ms(m.latency.jev.p50)} p50 · {ms(m.latency.jev.p95)} p95</strong></div>}
        {m && <div className="report-row"><span>Mica 응답 시간</span><strong>{ms(m.latency.mica.p50)} p50 · {ms(m.latency.mica.p95)} p95</strong></div>}
        {c.memory.peak_mib !== undefined && c.memory.baseline_mib !== undefined && (
          <div className="report-row"><span>Mica GPU 사용</span><strong>{(Number(c.memory.peak_mib) - Number(c.memory.baseline_mib)).toLocaleString()} MiB</strong></div>
        )}
      </div>
      <p className="report-ref">{runtimeText(c.memory) ?? (m ? m.models.jev.join(', ') || '–' : '')}</p>
      {c.status !== 'running' && c.status !== 'failed' && (
        <>
          {c.status === 'adopted'
            ? <p className="note">{String(c.adoption?.at ?? '')}부터 Mica가 기본 레이아웃 선택</p>
            : (
                <>
                  <button type="button" className="primary" disabled={!c.adoptable || busy} onClick={() => void adopt()}>Mica 채택</button>
                  <p className="note" role="status">{c.adoptable ? '모든 조건 충족' : 'Jev가 기본으로 남음'}</p>
                </>
              )}
          {c.why_not.length > 0 && c.status !== 'adopted' && (
            <ul className="why-not">{c.why_not.map((w) => <li key={w}>{w}</li>)}</ul>
          )}
        </>
      )}
      {error && <p role="alert" className="invalid">{error}</p>}
      <div className="results-foot">
        <Icon name={left === 0 ? 'check' : 'lock'} />
        <p>{left === 0 ? '모두 판정함 · A·B가 누구인지 공개' : `A·B가 누구인지는 모두 판정하면 공개 (${left}쪽 남음)`}</p>
      </div>
    </section>
  )
}

type Intent = {
  side?: string; turn_hook?: string; emphasis_hint?: string
  panels: { shot?: string; angle?: string; action?: string; line_lengths?: number[]; emphasis?: number }[]
}

function Preview({ side, label, provider }: { side: Side; label: string; provider?: string | null }) {
  const who = provider ? ` · ${PROVIDER_NAME[provider as Provider]}` : ''
  return (
    <figure className="preview-figure">
      {side.frames ? (
        <LayoutThumb layout={{ panels: side.frames.map((polygon, order) => ({ order, polygon })) }} className="preview-thumb" />
      ) : (
        <div className="preview-thumb none">답 없음</div>
      )}
      <figcaption>{label} · {side.choice === 'NONE' ? 'NONE (생성)' : side.choice ?? '실패'}<span className="muted">{who}</span></figcaption>
    </figure>
  )
}

function ItemCard({ item, onJudge, locked }: { item: Item; onJudge: (j: Judgment) => void; locked: boolean }) {
  const intent = item.page_intent as unknown as Intent
  return (
    <li className="item card">
      <div className="scene">
        <div className="scene-id">
          <h2 className="mono">{item.id}</h2>
          <p>칸 {item.panels}개 · {KIND[item.kind] ?? item.kind} · {intent.side === 'left' ? '왼쪽' : intent.side === 'right' ? '오른쪽' : intent.side} 쪽</p>
        </div>
        <ol>
          {intent.panels.map((p, i) => (
            <li key={i}>
              <span className="scene-no mono">{i + 1}</span>
              <div className="scene-line">
                <strong>{p.action ?? SHOT[p.shot ?? ''] ?? p.shot ?? '행동 없음'}</strong>
                <span className="muted">
                  {SHOT[p.shot ?? ''] ?? p.shot}{p.angle && p.angle !== 'eye_level' ? `, ${ANGLE[p.angle] ?? p.angle}` : ''}
                  {' · '}{p.line_lengths?.length ? `대사 ${p.line_lengths.length}줄` : '대사 없음'}
                  {' · '}강조 <span className="mono">{(p.emphasis ?? 0.5).toFixed(2)}</span>
                </span>
              </div>
            </li>
          ))}
        </ol>
      </div>
      {(intent.turn_hook || intent.emphasis_hint) && (
        <p className="note">
          {intent.turn_hook && <>넘김: {intent.turn_hook}</>}{intent.turn_hook && intent.emphasis_hint ? ' · ' : ''}{intent.emphasis_hint && <>강조: {intent.emphasis_hint}</>}
        </p>
      )}
      <div className="bench" aria-label="레이아웃 A와 B">
        <Preview side={item.a} label="A" provider={item.a_provider} />
        <Preview side={item.b} label="B" provider={item.b_provider} />
      </div>
      <div className="votes" role="group" aria-label={`${item.id} 판정`}>
        {JUDGMENTS.map(([j, text]) => (
          <button key={j} type="button" className={j === 'equal' || j === 'neither' ? 'alternative' : 'primary prefer'}
            aria-pressed={item.judgment === j} disabled={locked} onClick={() => onJudge(j)}>
            {text}
          </button>
        ))}
      </div>
    </li>
  )
}

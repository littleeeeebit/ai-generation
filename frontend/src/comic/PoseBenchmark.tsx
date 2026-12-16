import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errorText, posterUrl, runJob } from '../api'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'
import { COLORS, LIMBS, type Person } from '../openpose'
import { PoseEditor } from '../PoseEditor'
import { Icon } from '../ui/icons'
import '../ui/pose-benchmark.css'
import { failed, toEditable, toGT, toMap, toPerson, type GT, type Pred, type RunSample } from './pose'

type Bench = components['schemas']['PoseBenchmarkOut']
type Sample = components['schemas']['PoseSample']
type Row = components['schemas']['PoseCandidateRow']
type Job = components['schemas']['PoseJob']

const detail = (e: unknown) => errorText((e as { detail?: unknown } | undefined)?.detail)
const listQuery = { queryKey: ['pose-benchmarks'], queryFn: async () => (await api.GET('/comic-pose-benchmarks')).data! }
const active = (j: Job | null | undefined) => !!j && (j.status === 'queued' || j.status === 'running')
const rate = (v: number | null | undefined) => (v === null || v === undefined ? '–' : `${(v * 100).toFixed(1)}%`)
const secs = (v: number | null | undefined) => (v === null || v === undefined ? '–' : `${v.toFixed(2)} s`)
const MODE = { automatic: '자동', assisted: '보조', unqualified: '자격 없음' } as const
const STATUS: Record<Row['status'], string> = {
  done: '측정함', running: '실행 중', excluded: '제외', failed: '실패', cancelled: '취소됨', not_run: '안 돌림',
}
const SPLIT: Record<string, string> = { calibration: '보정', test: '시험' }

/**
 * The anime pose benchmark (phase 15): 120 generated images annotated by hand, frozen into a
 * 20-image calibration and 100-image test split, then each pose extractor measured on it and one
 * picked by the fixed rule. A missed test pose can be corrected and saved as a pose map.
 */
export function PoseBenchmark() {
  const qc = useQueryClient()
  const list = useQuery(listQuery)
  const [error, setError] = useState<string | null>(null)
  async function create() {
    setError(null)
    const { error: e } = await api.POST('/comic-pose-benchmarks', { body: { corpus_id: 'v1' } })
    if (e) return setError(detail(e))
    await qc.invalidateQueries({ queryKey: listQuery.queryKey })
  }
  if (!list.data) return list.isError ? <p role="alert" className="text-xs font-medium text-destructive">포즈 벤치마크를 불러오지 못함</p> : null
  const id = list.data[0]?.id // newest
  if (id) return <Benchmark key={id} id={id} />
  return (
    <section aria-label="포즈 벤치마크" className="pose-benchmark empty-bench">
      <p className="text-sm">고정 프롬프트 120장에 손으로 주석을 달고 포즈 추출기마다 점수를 냄</p>
      <Button size="sm" className="w-fit text-sm" onClick={() => void create()}>v1 벤치마크 시작</Button>
      {error && <p role="alert" className="text-xs font-medium text-destructive break-words">{error}</p>}
    </section>
  )
}

function Benchmark({ id }: { id: string }) {
  const qc = useQueryClient()
  const key = ['pose-benchmark', id]
  const q = useQuery({
    queryKey: key,
    // `as Bench`: openapi-fetch's Readable<> widens the schema's tuples (box, joints) to arrays; the JSON is the tuples
    queryFn: async () => (await api.GET('/comic-pose-benchmarks/{bid}', { params: { path: { bid: id } } })).data as Bench,
    refetchInterval: (s) => (active(s.state.data?.generation) || active(s.state.data?.runs_job) ? 1500 : false),
  })
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState('all')
  // The sample and the annotation version the editor opened on: a save against a newer one is a 409, not an overwrite.
  const [editing, setEditing] = useState<{ id: string; version: number } | null>(null)
  // Every extractor that can run starts picked; unticking one is the exception.
  const [picked, setPicked] = useState<string[] | null>(null)
  // The report row as it was when opened: a re-run replaces the row, not this run's failures.
  const [failures, setFailures] = useState<Row | null>(null)
  const d = q.data
  if (!d) return null

  async function call(p: Promise<{ data?: object; error?: unknown }>) {
    setError(null)
    const { data, error: e } = await p
    if (e || !data) return setError(detail(e))
    qc.setQueryData(key, data as Bench)
  }
  const path = { params: { path: { bid: id } } }
  const cancel = (job: number) => api.DELETE('/jobs/{id}', { params: { path: { id: job } } }).then(() => q.refetch())
  const frozen = d.status === 'frozen'
  const drawing = active(d.generation)
  const measuring = active(d.runs_job)
  const missing = d.counts.samples - d.counts.generated
  const label = Object.fromEntries(d.buckets.map((b) => [b.id, b.label]))
  const shown = d.samples.filter((s) =>
    filter === 'all' ? true : filter === 'todo' ? !s.annotation : filter === 'review' ? s.review : s.bucket === filter)
  const edited = d.samples.find((s) => s.id === editing?.id)
  const report = d.report
  const chosen = picked ?? d.candidates.filter((c) => !c.excluded && !c.missing).map((c) => c.id)

  return (
    <div className="pose-benchmark">
      <aside className="sidebar" aria-label="그림 목록">
        <div className="browser-head">
          <div className="row between"><h2>그림</h2><span className="note">{shown.length}장</span></div>
          <select aria-label="보기" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="all">전체 {d.samples.length}</option>
            <option value="todo">주석 없음 ({d.samples.length - d.counts.annotated})</option>
            <option value="review">검토 표본 ({d.counts.review})</option>
            {d.buckets.map((b) => <option key={b.id} value={b.id}>{b.label}</option>)}
          </select>
        </div>
        <ul className="browser-list scroll" id="browser">
          {shown.map((s) => (
            <li key={s.id}>
              <button type="button" className="sample-row" aria-current={editing?.id === s.id ? 'true' : undefined}
                aria-label={`${s.id} 주석`} disabled={frozen || s.artifact_id === null}
                onClick={() => setEditing({ id: s.id, version: s.annotation_version })}>
                <span className="sample-thumb"><Thumb s={s}><Overlay gt={s.annotation?.persons} /></Thumb></span>
                <span className="sample-name">
                  <strong>{s.id}</strong>
                  <span className="note">{s.annotation ? `주석 ${s.annotation.persons.length}명` : '주석 없음'}{s.review ? ' · 검토 표본' : ''}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      </aside>
      <section className="center" aria-label="그림">
        <div className="work-head">
          <div className="title-line">
            <h1>포즈 벤치마크</h1>
            <span className="badge">{d.corpus_id}</span>
            <span className="remaining muted" aria-live="polite">
              {frozen
                ? `${new Date(d.frozen!.at).toLocaleString()} 고정 · 코퍼스 ${d.frozen!.corpus_hash.slice(0, 8)} · 주석 ${d.frozen!.annotations_version.slice(0, 8)}`
                : '모으는 중'}
            </span>
          </div>
          <div className="work-tools">
            <div className="row">
              <span className="note">흰 선: 주석</span>
              <span className="divider" aria-hidden="true" />
              <span className="note tabular-nums">
                {d.counts.samples}장 중 {d.counts.generated}장 그림 · {d.counts.annotated}장 주석 (사람 {d.counts.persons}명) · 검토 {d.counts.review}장 중 {d.counts.reviewed}장 확인
              </span>
            </div>
          </div>
        </div>
        <div className="stage">
          {shown.length === 0
            ? <p className="empty muted">주석이 필요한 그림이 없습니다.</p>
            : (
                <ul className="sample-grid">
                  {shown.map((s) => (
                    <SampleCard key={s.id} s={s} bucket={label[s.bucket]} locked={frozen} onOpen={() => setEditing({ id: s.id, version: s.annotation_version })}
                      onReview={(reviewed) => void call(api.POST('/comic-pose-benchmarks/{bid}/samples/{sid}/review', { params: { path: { bid: id, sid: s.id } }, body: { reviewed, expected_version: s.annotation_version } }))} />
                  ))}
                </ul>
              )}
        </div>
      </section>
      <aside className="inspector scroll" aria-label="벤치마크">
        <section aria-label="데이터셋">
          <div className="row between"><h2>데이터셋</h2><span className="badge">{frozen ? '고정됨' : '모으는 중'}</span></div>
          <div className="progress-row">
            <div className="status-row"><span className="status-name">그림</span><b>{d.counts.generated} / {d.counts.samples}장</b></div>
            <div className="track" role="progressbar" aria-label="그림" aria-valuemin={0} aria-valuemax={d.counts.samples} aria-valuenow={d.counts.generated}>
              <i style={{ width: `${d.counts.samples ? (d.counts.generated / d.counts.samples) * 100 : 0}%` }} />
            </div>
          </div>
          <div className="progress-row">
            <div className="status-row"><span className="status-name">주석 <small>사람 {d.counts.persons}명</small></span><b>{d.counts.annotated} / {d.counts.samples}장</b></div>
            <div className="track" role="progressbar" aria-label="주석" aria-valuemin={0} aria-valuemax={d.counts.samples} aria-valuenow={d.counts.annotated}>
              <i style={{ width: `${d.counts.samples ? (d.counts.annotated / d.counts.samples) * 100 : 0}%` }} />
            </div>
          </div>
          <div className="progress-row">
            <div className="status-row"><span className="status-name">검토 표본 확인</span><b>{d.counts.reviewed} / {d.counts.review}장</b></div>
            <div className="track" role="progressbar" aria-label="검토 표본 확인" aria-valuemin={0} aria-valuemax={Math.max(1, d.counts.review)} aria-valuenow={d.counts.reviewed}>
              <i style={{ width: `${d.counts.review ? (d.counts.reviewed / d.counts.review) * 100 : 0}%` }} />
            </div>
          </div>
          {!frozen && (
            <>
              {d.blockers.length > 0 && (
                <div className="constraint note" role="status">
                  <Icon name="alert" />
                  <span>{d.blockers.join(' · ')}</span>
                </div>
              )}
              <div className="row wrap">
                {missing > 0 && (
                  <Button size="sm" className="text-sm" disabled={drawing} onClick={() => void call(api.POST('/comic-pose-benchmarks/{bid}/samples/generate', path))}>
                    빠진 {missing}장 그리기
                  </Button>
                )}
                {drawing && d.generation && (
                  <>
                    <span role="status" className="note tabular-nums">그리는 중 · {Math.round(d.generation.progress * 100)}%</span>
                    <Button size="sm" variant="secondary" className="text-sm" onClick={() => void cancel(d.generation!.job_id)}>취소</Button>
                  </>
                )}
                <Button size="sm" variant={missing > 0 ? 'secondary' : 'default'} className="text-sm primary wide" disabled={d.blockers.length > 0}
                  onClick={() => void call(api.POST('/comic-pose-benchmarks/{bid}/freeze', { ...path, body: { expected_revision: d.revision } }))}>
                  <Icon name="lock" />고정
                </Button>
              </div>
              <p className="note lock-note">보정 20장 / 시험 100장으로 나누고 주석을 잠급니다.</p>
            </>
          )}
          {d.generation?.error && <p className="note invalid">그리기 실패: {d.generation.error}</p>}
          {error && <p role="alert" className="invalid">{error}</p>}
        </section>
        <section aria-label="추출기">
          <h2><Icon name="pose" />추출기</h2>
          <ul className="extractors">
            {d.candidates.map((c) => (
              <li key={c.id}>
                <label className="extractor">
                  <input type="checkbox" className="candidate" checked={chosen.includes(c.id)}
                    onChange={(e) => setPicked(e.target.checked ? [...chosen, c.id] : chosen.filter((p) => p !== c.id))} />
                  <span>{c.name}</span>
                  <span className="note">{c.excluded ? '제외' : c.missing ? '받지 않음' : '준비됨'}</span>
                </label>
                {c.missing && (
                  <p className="note">
                    {c.missing}{!c.excluded && c.fetch && !c.missing.includes(c.fetch) ? <> · 받기: <code className="font-mono">{c.fetch}</code></> : null}
                  </p>
                )}
              </li>
            ))}
          </ul>
          <div className="measure-zone">
            <Button size="sm" className="text-sm primary wide" disabled={!frozen || measuring || chosen.length === 0}
              onClick={() => void call(api.POST('/comic-pose-benchmarks/{bid}/runs', { ...path, body: { candidate_ids: chosen } }))}>
              고른 {chosen.length}개 측정
            </Button>
            {measuring && d.runs_job && (
              <div className="row between">
                <span role="status" className="note tabular-nums">측정 중 · {Math.round(d.runs_job.progress * 100)}%</span>
                <Button size="sm" variant="secondary" className="text-sm" onClick={() => void cancel(d.runs_job!.job_id)}>취소</Button>
              </div>
            )}
            <p className="note" id="measureReason">{frozen ? 'CPU에서 120장씩 차례로' : '먼저 데이터셋을 고정하세요.'}</p>
          </div>
        </section>
        {report && <Report report={report} buckets={d.buckets} listed={d.candidates.map((c) => c.missing)} onFailures={setFailures} />}
        {failures && (
          <Failures key={failures.run_id} bid={id} rid={failures.run_id!} samples={d.samples} label={label}
            row={failures} onClose={() => setFailures(null)} />
        )}
      </aside>
      {edited && edited.artifact_id !== null && (
        <PoseEditor
          image={edited.artifact_id}
          width={edited.width!}
          height={edited.height!}
          initial={(edited.annotation?.persons ?? []).map(toPerson)}
          title={`${edited.id} · ${label[edited.bucket]}`}
          note={edited.prompt}
          saveLabel="주석 저장"
          inspector
          boxes
          onSave={async (people: Person[]) => {
            const { data, error: e } = await api.PUT('/comic-pose-benchmarks/{bid}/samples/{sid}/annotation', {
              params: { path: { bid: id, sid: edited.id } },
              body: { expected_version: editing!.version, annotation: { persons: people.map(toGT) } },
            })
            if (e || !data) throw new Error(detail(e))
            qc.setQueryData(key, data as Bench)
            setEditing(null)
          }}
          onClose={() => setEditing(null)}
        />
      )}
    </div>

  )
}

/** Annotation lines in white, predictions in the OpenPose limb colours (joints at `t` or above). */
function Overlay({ gt = [], pred = [], t = 0 }: { gt?: GT[]; pred?: Pred[]; t?: number }) {
  const line = (k: string, a: readonly [number, number, ...unknown[]], b: readonly [number, number, ...unknown[]], stroke: string) => (
    <line key={k} x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke={stroke} strokeWidth={2} vectorEffect="non-scaling-stroke" />
  )
  return (
    <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden className="pointer-events-none absolute inset-0 size-full">
      {gt.map((g) => (
        <g key={g.id}>
          <rect x={g.box[0]} y={g.box[1]} width={g.box[2] - g.box[0]} height={g.box[3] - g.box[1]} fill="none" stroke="white" strokeWidth={1} strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />
          {LIMBS.map(([a, b], i) => (g.joints[a - 1][2] && g.joints[b - 1][2] ? line(`${i}`, g.joints[a - 1], g.joints[b - 1], 'white') : null))}
        </g>
      ))}
      {pred.map((p, k) => (
        <g key={k}>{LIMBS.map(([a, b], i) => (p.body[a - 1][2] >= t && p.body[b - 1][2] >= t ? line(`${i}`, p.body[a - 1], p.body[b - 1], COLORS[i]) : null))}</g>
      ))}
    </svg>
  )
}

function Thumb({ s, children }: { s: Sample; children?: React.ReactNode }) {
  const ratio = s.width && s.height ? `${s.width} / ${s.height}` : s.ratio.replace(':', ' / ')
  return (
    <span className="relative block w-full overflow-hidden rounded-[6px] bg-muted" style={{ aspectRatio: ratio }}>
      {s.artifact_id !== null ? (
        <img src={posterUrl(s.artifact_id)} alt="" loading="lazy" className="absolute inset-0 size-full object-cover" />
      ) : (
        <span className="absolute inset-0 grid place-items-center text-xs text-muted-foreground">안 그림</span>
      )}
      {children}
    </span>
  )
}

function SampleCard({ s, bucket, locked, onOpen, onReview }: { s: Sample; bucket: string; locked: boolean; onOpen: () => void; onReview: (v: boolean) => void }) {
  const persons = s.annotation?.persons.length
  return (
    <li className="flex flex-col gap-1">
      <button type="button" disabled={locked || s.artifact_id === null} aria-label={`${s.id} 주석`}
        className="rounded-[6px] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none enabled:hover:opacity-90"
        onClick={onOpen}>
        <Thumb s={s}><Overlay gt={s.annotation?.persons} /></Thumb>
      </button>
      <span className="flex items-baseline gap-1.5 text-xs tabular-nums">
        <span className="font-medium">{s.id}</span>
        <span className="break-words text-muted-foreground">
          {persons === undefined ? '주석 없음' : `${persons}명`}{s.split ? ` · ${SPLIT[s.split] ?? s.split}` : ''}
        </span>
      </span>
      <span className="sr-only">{bucket}</span>
      {s.review && (
        <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <input type="checkbox" className="accent-foreground" checked={s.reviewed} disabled={locked || !s.annotation} onChange={(e) => onReview(e.target.checked)} />
          눈으로 확인
        </label>
      )}
    </li>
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

function Report({ report, buckets, listed, onFailures }: {
  report: NonNullable<Bench['report']>; buckets: Bench['buckets']; listed: (string | null)[]; onFailures: (row: Row) => void
}) {
  // A reason the extractor list already shows is not repeated under the table.
  const notes = report.candidates.filter((c) => c.error || (c.exclusion_reason && !listed.includes(c.exclusion_reason)))
  const done = report.candidates.filter((c) => c.status === 'done')
  const sel = report.candidates.find((c) => c.id === report.selected_id)
  const measured = done.length > 0
  return (
    <section aria-label="결과" className="flex flex-col gap-3 border-t pt-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="text-base font-semibold">{measured ? `${sel?.name ?? report.selected_id} · ${MODE[report.mode]}` : '아직 측정 안 함'}</h3>
        <span className="text-xs text-muted-foreground tabular-nums">규칙 v{report.rule_version} · 보고서 {report.report_hash.slice(0, 8)}</span>
      </div>
      <p className="text-sm break-words">{report.reason}</p>
      {measured && sel?.status === 'done' && (
        <dl className="grid grid-cols-[repeat(auto-fill,minmax(170px,1fr))] gap-2">
          <Stat label="쓸 수 있는 포즈" value={rate(sel.usable_recall)} note={`시험 인물 ${sel.persons}명 중 ${sel.usable}명 · ${rate(report.limits.automatic)} 이상이면 자동`} />
          <Stat label="찾은 사람" value={rate(sel.person_recall)} note={`IoU ≥ ${report.limits.iou} · 잘못 찾음 ${sel.false_persons}`} />
          <Stat label="10% 안의 관절" value={rate(sel.pck)} note={`PCK@${report.limits.pck} · 문턱 ${sel.threshold}`} />
          <Stat label="처리 시간" value={`${secs(sel.p95)} p95`} note={`${secs(sel.p50)} p50 · 한도 ${report.limits.p95_seconds} s`} />
          <Stat label="최대 메모리" value={sel.peak_ram_mib === null ? '–' : `${sel.peak_ram_mib.toLocaleString()} MiB`} note={`기준선 위 RAM · 한도 ${report.limits.ram_mib.toLocaleString()} MiB`} />
        </dl>
      )}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[880px] text-left text-xs tabular-nums">
          <thead className="text-muted-foreground">
            <tr className="border-b">
              {['추출기', '상태', '문턱', '찾은 사람', 'PCK', '쓸 수 있음', '정답 상자에서 쓸 수 있음', '잘못 찾음', '숨은 관절 그림', 'p50', 'p95', '로드', '최대 RAM', '한도 안', ''].map((h) => (
                <th key={h} scope="col" className="px-1.5 py-1 font-medium whitespace-nowrap">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {report.candidates.map((c) => (
              <tr key={c.id} className="border-b align-top">
                <th scope="row" className="px-1.5 py-1 font-medium">{c.name}</th>
                <td className="px-1.5 py-1 whitespace-nowrap">{STATUS[c.status]}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{c.threshold ?? '–'}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{rate(c.person_recall)}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{rate(c.pck)}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{c.usable_recall === null ? '–' : `${rate(c.usable_recall)} (${c.usable}/${c.persons})`}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{rate(c.keypoint_only?.usable_recall as number | undefined)}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{c.false_persons ?? '–'}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{rate(c.invisible_drawn)}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{secs(c.p50)}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{secs(c.p95)}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{secs(c.load_seconds)}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{c.peak_ram_mib === null ? '–' : `${c.peak_ram_mib.toLocaleString()} MiB`}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">{c.fits === null ? '–' : c.fits ? '예' : '아니오'}</td>
                <td className="px-1.5 py-1 whitespace-nowrap">
                  {c.status === 'done' && c.run_id && <Button size="sm" variant="ghost" className="h-6 text-xs" onClick={() => onFailures(c)}>실패 보기</Button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {notes.length > 0 && (
        <ul className="flex flex-col gap-1 text-xs text-muted-foreground">
          {notes.map((c) => (
            <li key={c.id} className="break-words"><span className="font-medium text-foreground">{c.name}</span> · {c.exclusion_reason ?? c.error}</li>
          ))}
        </ul>
      )}
      {measured && (
        <div className="overflow-x-auto">
          <table className="text-left text-xs tabular-nums">
            <caption className="pb-1 text-left text-xs font-medium text-muted-foreground">샷 종류별 쓸 수 있는 포즈 (시험 그림)</caption>
            <thead className="text-muted-foreground">
              <tr className="border-b">
                <th scope="col" className="px-1.5 py-1 font-medium">샷</th>
                {done.map((c) => <th key={c.id} scope="col" className="px-1.5 py-1 font-medium">{c.name}</th>)}
              </tr>
            </thead>
            <tbody>
              {buckets.map((b) => (
                <tr key={b.id} className="border-b">
                  <th scope="row" className="px-1.5 py-1 font-medium">{b.label}</th>
                  {done.map((c) => {
                    const m = c.bucket_metrics?.[b.id] as { usable?: number; persons?: number; usable_recall?: number } | undefined
                    return <td key={c.id} className="px-1.5 py-1 whitespace-nowrap">{m ? `${rate(m.usable_recall)} (${m.usable}/${m.persons})` : '–'}</td>
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <details className="text-xs text-muted-foreground">
        <summary className="w-fit cursor-pointer font-medium">고정 값과 해시</summary>
        <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 font-mono break-all">
          <dt>코퍼스</dt><dd>{report.corpus_hash}</dd>
          <dt>주석</dt><dd>{report.annotations_version}</dd>
          <dt>나눔</dt><dd>{Object.entries(report.split).map(([k, v]) => `${SPLIT[k] ?? k} ${v}`).join(' · ')}</dd>
          <dt>보고서</dt><dd>{report.report_hash}</dd>
          {report.candidates.map((c) => (
            <div key={c.id} className="contents">
              <dt>{c.id}</dt>
              <dd>
                {String(c.manifest.source ?? '')} · {String(c.manifest.licence ?? '')}
                {Object.entries(c.hashes ?? {}).map(([f, h]) => <div key={f}>{f} {h}</div>)}
              </dd>
            </div>
          ))}
        </dl>
      </details>
    </section>
  )
}

/** One run's test images that failed, annotation and prediction over each; one opens to correct
 * the prediction and save it as a pose map (the benchmark keeps its frozen annotation). */
function Failures({ bid, rid, row, samples, label, onClose }: {
  bid: string; rid: string; row: Row; samples: Sample[]; label: Record<string, string>; onClose: () => void
}) {
  const q = useQuery({
    queryKey: ['pose-run', rid],
    queryFn: async () => (await api.GET('/comic-pose-benchmarks/{bid}/runs/{rid}', { params: { path: { bid, rid } } })).data!,
  })
  const [open, setOpen] = useState<string | null>(null)
  const [saved, setSaved] = useState<{ sample: string; map: number } | null>(null)
  if (!q.data) return q.isError ? <p role="alert" className="text-xs font-medium text-destructive">측정 결과를 불러오지 못함</p> : null
  const runs = q.data.samples as Record<string, RunSample>
  const t = row.threshold ?? 0
  const bad = samples.filter((s) => s.split === 'test' && runs[s.id] && failed(runs[s.id]))
  const edited = samples.find((s) => s.id === open)
  return (
    <section aria-label={`${row.name} 실패`} className="flex flex-col gap-2 border-t pt-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="text-sm font-medium">{row.name} · 놓친 시험 그림 {bad.length}장</h3>
        <span className="text-xs text-muted-foreground">흰색: 주석 · 색: 문턱 {t}의 예측</span>
        <Button size="sm" variant="ghost" className="ml-auto text-sm" onClick={onClose}>닫기</Button>
      </div>
      {saved && <p role="status" className="text-xs font-medium">{saved.sample}을 포즈 맵 #{saved.map}로 저장함 (갤러리에서 컨트롤로 사용)</p>}
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3">
        {bad.map((s) => {
          const e = runs[s.id].eval
          return (
            <li key={s.id} className="flex flex-col gap-1">
              <button type="button" aria-label={`${s.id} 고치기`} className="rounded-[6px] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none hover:opacity-90" onClick={() => setOpen(s.id)}>
                <Thumb s={s}><Overlay gt={s.annotation?.persons} pred={runs[s.id].people} t={t} /></Thumb>
              </button>
              <span className="text-xs tabular-nums">
                <span className="font-medium">{s.id}</span>{' '}
                <span className="text-muted-foreground">
                  쓸 수 있음 {e.persons.filter((p) => p.usable).length}/{e.persons.length}{e.false.length ? ` · 잘못 찾음 ${e.false.length}` : ''}
                </span>
              </span>
            </li>
          )
        })}
      </ul>
      {edited && edited.artifact_id !== null && (
        <PoseEditor
          image={edited.artifact_id}
          width={edited.width!}
          height={edited.height!}
          initial={toEditable(runs[edited.id].people, t)}
          title={`${edited.id} · ${label[edited.bucket]} · ${row.name}`}
          note="예측을 고쳐 새 포즈 맵으로 저장 (벤치마크는 그대로)"
          saveLabel="포즈 맵으로 저장"
          inspector
          onSave={async (people) => {
            const map = await runJob('control.extract', { source: edited.artifact_id!, type: 'pose', keypoints: toMap(people) })
            setSaved({ sample: edited.id, map })
            setOpen(null)
          }}
          onClose={() => setOpen(null)}
        />
      )}
    </section>
  )
}

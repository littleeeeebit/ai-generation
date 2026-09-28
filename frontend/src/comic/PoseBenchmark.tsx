import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errorText, posterUrl, runJob } from '../api'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'
import { COLORS, LIMBS, type Person } from '../openpose'
import { PoseEditor } from '../PoseEditor'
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
const MODE = { automatic: 'automatic', assisted: 'assisted', unqualified: 'unqualified' } as const
const STATUS: Record<Row['status'], string> = {
  done: 'Measured', running: 'Running', excluded: 'Excluded', failed: 'Failed', cancelled: 'Cancelled', not_run: 'Not run',
}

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
  if (!list.data) return list.isError ? <p role="alert" className="text-xs font-medium text-destructive">Could not load the pose benchmark.</p> : null
  const id = list.data[0]?.id // newest
  if (id) return <Benchmark key={id} id={id} />
  return (
    <section aria-label="Pose benchmark" className="flex max-w-[640px] flex-col gap-2">
      <p className="text-sm">
        Measure which pose extractor reads anime bodies: 120 images from fixed prompts in 12 kinds of shot, each annotated by hand, then every extractor scored on them.
      </p>
      <Button size="sm" className="w-fit text-sm" onClick={() => void create()}>Start the v1 benchmark</Button>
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
  const [picked, setPicked] = useState<string[]>([])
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

  return (
    <div className="flex max-w-[1200px] flex-col gap-5">
      <section aria-label="Benchmark" className="flex flex-col gap-2">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 className="text-base font-semibold">Pose benchmark · {d.corpus_id}</h2>
          <span className="text-xs text-muted-foreground tabular-nums">
            {frozen ? `frozen ${new Date(d.frozen!.at).toLocaleString()} · corpus ${d.frozen!.corpus_hash.slice(0, 8)} · annotations ${d.frozen!.annotations_version.slice(0, 8)}` : 'collecting'}
          </span>
        </div>
        <p className="text-xs text-muted-foreground tabular-nums">
          {d.counts.generated} of {d.counts.samples} drawn · {d.counts.annotated} annotated ({d.counts.persons} person{d.counts.persons === 1 ? '' : 's'}) · {d.counts.reviewed} of {d.counts.review} review images checked
        </p>
        {!frozen && (
          <div className="flex flex-wrap items-center gap-2">
            {missing > 0 && (
              <Button size="sm" className="text-sm" disabled={drawing} onClick={() => void call(api.POST('/comic-pose-benchmarks/{bid}/samples/generate', path))}>
                Draw the {missing} missing image{missing === 1 ? '' : 's'}
              </Button>
            )}
            {drawing && d.generation && (
              <>
                <span role="status" className="text-xs font-medium text-muted-foreground tabular-nums">Drawing · {Math.round(d.generation.progress * 100)}%</span>
                <Button size="sm" variant="secondary" className="text-sm" onClick={() => void cancel(d.generation!.job_id)}>Cancel</Button>
              </>
            )}
            <Button size="sm" variant={missing > 0 ? 'secondary' : 'default'} className="text-sm" disabled={d.blockers.length > 0}
              onClick={() => void call(api.POST('/comic-pose-benchmarks/{bid}/freeze', { ...path, body: { expected_revision: d.revision } }))}>
              Freeze
            </Button>
            <span className="text-xs text-muted-foreground">
              Freezing splits the images 20 calibration / 100 test and hashes every image and annotation; annotations then lock.
            </span>
          </div>
        )}
        {!frozen && d.blockers.length > 0 && <ul className="list-disc pl-5 text-xs text-muted-foreground">{d.blockers.map((b) => <li key={b}>{b}</li>)}</ul>}
        {d.generation?.error && <p className="text-xs text-destructive break-words">Drawing failed: {d.generation.error}</p>}
        {error && <p role="alert" className="text-xs font-medium text-destructive break-words">{error}</p>}
      </section>

      <section aria-label="Samples" className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-medium">Images</h3>
          <select aria-label="Show" value={filter} onChange={(e) => setFilter(e.target.value)}
            className="h-7 rounded-[6px] border bg-background px-1.5 text-xs focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
            <option value="all">All {d.samples.length}</option>
            <option value="todo">Not annotated ({d.samples.length - d.counts.annotated})</option>
            <option value="review">Review sample ({d.counts.review})</option>
            {d.buckets.map((b) => <option key={b.id} value={b.id}>{b.label}</option>)}
          </select>
          <span className="text-xs text-muted-foreground">
            {frozen ? 'Annotations are locked.' : 'Open an image to mark each visible person: a body box and the 18 joints, each visible or hidden.'} White lines are the annotation.
          </span>
        </div>
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3">
          {shown.map((s) => (
            <SampleCard key={s.id} s={s} bucket={label[s.bucket]} locked={frozen} onOpen={() => setEditing({ id: s.id, version: s.annotation_version })}
              onReview={(reviewed) => void call(api.POST('/comic-pose-benchmarks/{bid}/samples/{sid}/review', { params: { path: { bid: id, sid: s.id } }, body: { reviewed, expected_version: s.annotation_version } }))} />
          ))}
        </ul>
      </section>

      <section aria-label="Candidates" className="flex flex-col gap-2">
        <h3 className="text-sm font-medium">Extractors</h3>
        <ul className="flex flex-col gap-1">
          {d.candidates.map((c) => (
            <li key={c.id} className="flex flex-col gap-0.5">
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="accent-foreground" checked={picked.includes(c.id)}
                  onChange={(e) => setPicked(e.target.checked ? [...picked, c.id] : picked.filter((p) => p !== c.id))} />
                {c.name}
                <span className="text-xs text-muted-foreground">{c.excluded ? 'excluded' : c.missing ? 'not fetched' : 'ready'}</span>
              </label>
              {c.missing && (
                <p className="pl-6 text-xs text-muted-foreground break-words">
                  {c.missing}{!c.excluded && c.fetch ? <> · fetch with <code className="font-mono">{c.fetch}</code></> : null}
                </p>
              )}
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" className="text-sm" disabled={!frozen || measuring || picked.length === 0}
            onClick={() => void call(api.POST('/comic-pose-benchmarks/{bid}/runs', { ...path, body: { candidate_ids: picked } }))}>
            Measure {picked.length || ''} selected
          </Button>
          {measuring && d.runs_job && (
            <>
              <span role="status" className="text-xs font-medium text-muted-foreground tabular-nums">Measuring · {Math.round(d.runs_job.progress * 100)}%</span>
              <Button size="sm" variant="secondary" className="text-sm" onClick={() => void cancel(d.runs_job!.job_id)}>Cancel</Button>
            </>
          )}
          <span className="text-xs text-muted-foreground">
            {frozen ? 'Each runs on the CPU over all 120 images, one after another. One not fetched or excluded is recorded as excluded, never scored zero.' : 'Freeze the benchmark first.'}
          </span>
        </div>
      </section>

      {report && <Report report={report} buckets={d.buckets} onFailures={setFailures} />}
      {failures && (
        <Failures key={failures.run_id} bid={id} rid={failures.run_id!} samples={d.samples} label={label}
          row={failures} onClose={() => setFailures(null)} />
      )}

      {edited && edited.artifact_id !== null && (
        <PoseEditor
          image={edited.artifact_id}
          width={edited.width!}
          height={edited.height!}
          initial={(edited.annotation?.persons ?? []).map(toPerson)}
          title={`${edited.id} · ${label[edited.bucket]}`}
          note={edited.prompt}
          saveLabel="Save annotation"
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
        <span className="absolute inset-0 grid place-items-center text-xs text-muted-foreground">Not drawn</span>
      )}
      {children}
    </span>
  )
}

function SampleCard({ s, bucket, locked, onOpen, onReview }: { s: Sample; bucket: string; locked: boolean; onOpen: () => void; onReview: (v: boolean) => void }) {
  const persons = s.annotation?.persons.length
  return (
    <li className="flex flex-col gap-1">
      <button type="button" disabled={locked || s.artifact_id === null} aria-label={`Annotate ${s.id}`}
        className="rounded-[6px] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none enabled:hover:opacity-90"
        onClick={onOpen}>
        <Thumb s={s}><Overlay gt={s.annotation?.persons} /></Thumb>
      </button>
      <span className="flex items-baseline gap-1.5 text-xs tabular-nums">
        <span className="font-medium">{s.id}</span>
        <span className="truncate text-muted-foreground" title={s.prompt}>
          {persons === undefined ? 'not annotated' : `${persons} person${persons === 1 ? '' : 's'}`}{s.split ? ` · ${s.split}` : ''}
        </span>
      </span>
      <span className="sr-only">{bucket}</span>
      {s.review && (
        <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <input type="checkbox" className="accent-foreground" checked={s.reviewed} disabled={locked || !s.annotation} onChange={(e) => onReview(e.target.checked)} />
          Checked by eye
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

function Report({ report, buckets, onFailures }: { report: NonNullable<Bench['report']>; buckets: Bench['buckets']; onFailures: (row: Row) => void }) {
  const done = report.candidates.filter((c) => c.status === 'done')
  const sel = report.candidates.find((c) => c.id === report.selected_id)
  const measured = done.length > 0
  return (
    <section aria-label="Report" className="flex flex-col gap-3 border-t pt-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="text-base font-semibold">{measured ? `${sel?.name ?? report.selected_id} · ${MODE[report.mode]}` : 'Not measured yet'}</h3>
        <span className="text-xs text-muted-foreground tabular-nums">rule v{report.rule_version} · report {report.report_hash.slice(0, 8)}</span>
      </div>
      <p className="text-sm break-words">{report.reason}</p>
      {measured && sel?.status === 'done' && (
        <dl className="grid grid-cols-[repeat(auto-fill,minmax(170px,1fr))] gap-2">
          <Stat label="Usable poses" value={rate(sel.usable_recall)} note={`${sel.usable} of ${sel.persons} test persons · automatic at ${rate(report.limits.automatic)}`} />
          <Stat label="Persons found" value={rate(sel.person_recall)} note={`IoU ≥ ${report.limits.iou} · ${sel.false_persons} false`} />
          <Stat label="Joints within 10%" value={rate(sel.pck)} note={`PCK@${report.limits.pck} · threshold ${sel.threshold}`} />
          <Stat label="Latency" value={`${secs(sel.p95)} p95`} note={`${secs(sel.p50)} p50 · limit ${report.limits.p95_seconds} s`} />
          <Stat label="Peak memory" value={sel.peak_ram_mib === null ? '–' : `${sel.peak_ram_mib.toLocaleString()} MiB`} note={`RAM above baseline · limit ${report.limits.ram_mib.toLocaleString()} MiB`} />
        </dl>
      )}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[880px] text-left text-xs tabular-nums">
          <thead className="text-muted-foreground">
            <tr className="border-b">
              {['Extractor', 'Status', 'Threshold', 'Persons found', 'PCK', 'Usable', 'Usable on true boxes', 'False persons', 'Hidden drawn', 'p50', 'p95', 'Load', 'Peak RAM', 'Fits', ''].map((h) => (
                <th key={h} scope="col" className="px-1.5 py-1 font-medium">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {report.candidates.map((c) => (
              <tr key={c.id} className="border-b align-top">
                <th scope="row" className="px-1.5 py-1 font-medium">{c.name}</th>
                <td className="px-1.5 py-1" title={c.exclusion_reason ?? c.error ?? undefined}>{STATUS[c.status]}</td>
                <td className="px-1.5 py-1">{c.threshold ?? '–'}</td>
                <td className="px-1.5 py-1">{rate(c.person_recall)}</td>
                <td className="px-1.5 py-1">{rate(c.pck)}</td>
                <td className="px-1.5 py-1">{c.usable_recall === null ? '–' : `${rate(c.usable_recall)} (${c.usable}/${c.persons})`}</td>
                <td className="px-1.5 py-1">{rate(c.keypoint_only?.usable_recall as number | undefined)}</td>
                <td className="px-1.5 py-1">{c.false_persons ?? '–'}</td>
                <td className="px-1.5 py-1">{rate(c.invisible_drawn)}</td>
                <td className="px-1.5 py-1">{secs(c.p50)}</td>
                <td className="px-1.5 py-1">{secs(c.p95)}</td>
                <td className="px-1.5 py-1">{secs(c.load_seconds)}</td>
                <td className="px-1.5 py-1">{c.peak_ram_mib === null ? '–' : `${c.peak_ram_mib.toLocaleString()} MiB`}</td>
                <td className="px-1.5 py-1">{c.fits === null ? '–' : c.fits ? 'yes' : 'no'}</td>
                <td className="px-1.5 py-1">
                  {c.status === 'done' && c.run_id && <Button size="sm" variant="ghost" className="h-6 text-xs" onClick={() => onFailures(c)}>Failures</Button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {report.candidates.some((c) => c.exclusion_reason || c.error) && (
        <ul className="flex flex-col gap-1 text-xs text-muted-foreground">
          {report.candidates.filter((c) => c.exclusion_reason || c.error).map((c) => (
            <li key={c.id} className="break-words"><span className="font-medium text-foreground">{c.name}</span> · {c.exclusion_reason ?? c.error}</li>
          ))}
        </ul>
      )}
      {measured && (
        <div className="overflow-x-auto">
          <table className="text-left text-xs tabular-nums">
            <caption className="pb-1 text-left text-xs font-medium text-muted-foreground">Usable poses by kind of shot (test images)</caption>
            <thead className="text-muted-foreground">
              <tr className="border-b">
                <th scope="col" className="px-1.5 py-1 font-medium">Shot</th>
                {done.map((c) => <th key={c.id} scope="col" className="px-1.5 py-1 font-medium">{c.name}</th>)}
              </tr>
            </thead>
            <tbody>
              {buckets.map((b) => (
                <tr key={b.id} className="border-b">
                  <th scope="row" className="px-1.5 py-1 font-medium">{b.label}</th>
                  {done.map((c) => {
                    const m = c.bucket_metrics?.[b.id] as { usable?: number; persons?: number; usable_recall?: number } | undefined
                    return <td key={c.id} className="px-1.5 py-1">{m ? `${rate(m.usable_recall)} (${m.usable}/${m.persons})` : '–'}</td>
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <details className="text-xs text-muted-foreground">
        <summary className="w-fit cursor-pointer font-medium">Pins and hashes</summary>
        <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 font-mono break-all">
          <dt>corpus</dt><dd>{report.corpus_hash}</dd>
          <dt>annotations</dt><dd>{report.annotations_version}</dd>
          <dt>split</dt><dd>{Object.entries(report.split).map(([k, v]) => `${k} ${v}`).join(' · ')}</dd>
          <dt>report</dt><dd>{report.report_hash}</dd>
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
  if (!q.data) return q.isError ? <p role="alert" className="text-xs font-medium text-destructive">Could not load the run.</p> : null
  const runs = q.data.samples as Record<string, RunSample>
  const t = row.threshold ?? 0
  const bad = samples.filter((s) => s.split === 'test' && runs[s.id] && failed(runs[s.id]))
  const edited = samples.find((s) => s.id === open)
  return (
    <section aria-label={`Failures of ${row.name}`} className="flex flex-col gap-2 border-t pt-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="text-sm font-medium">{row.name} · {bad.length} test image{bad.length === 1 ? '' : 's'} with a miss</h3>
        <span className="text-xs text-muted-foreground">White: annotation. Colours: the prediction at threshold {t}. Open one to correct it into a pose map.</span>
        <Button size="sm" variant="ghost" className="ml-auto text-sm" onClick={onClose}>Close</Button>
      </div>
      {saved && <p role="status" className="text-xs font-medium">Saved {saved.sample} as pose map #{saved.map}; it is in the gallery for Control.</p>}
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3">
        {bad.map((s) => {
          const e = runs[s.id].eval
          return (
            <li key={s.id} className="flex flex-col gap-1">
              <button type="button" aria-label={`Correct ${s.id}`} className="rounded-[6px] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none hover:opacity-90" onClick={() => setOpen(s.id)}>
                <Thumb s={s}><Overlay gt={s.annotation?.persons} pred={runs[s.id].people} t={t} /></Thumb>
              </button>
              <span className="text-xs tabular-nums">
                <span className="font-medium">{s.id}</span>{' '}
                <span className="text-muted-foreground">
                  {e.persons.filter((p) => p.usable).length}/{e.persons.length} usable{e.false.length ? ` · ${e.false.length} false` : ''}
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
          note="The prediction: add missed people and joints, move wrong ones, hide what is not there. It is saved as a new pose map; the benchmark does not change."
          saveLabel="Save as pose map"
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

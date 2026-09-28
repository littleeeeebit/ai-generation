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
  running: 'Running', needs_review: 'Needs your review', adopted: 'Mica adopted', retained_jev: 'Jev retained', failed: 'Failed',
}
const JUDGMENTS: [Judgment, string][] = [['better_a', 'A is better'], ['better_b', 'B is better'], ['equal', 'Equal'], ['neither', 'Neither fits']]
const SHOT: Record<string, string> = { close_up: 'close-up', bust: 'bust', cowboy: 'cowboy', full_body: 'full body', wide: 'wide' }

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
  if (!d) return list.isError ? <p role="alert" className="text-xs font-medium text-destructive">Could not load the comparisons.</p> : null
  const current = d.current as Provider
  const blocked = !d.jev.ready ? 'TYPESAFE_API_KEY is not set: enter it in Settings and restart the backend' : !d.mica.ready ? String(d.mica.why) : null
  return (
    <div className="flex max-w-[960px] flex-col gap-4">
      <section aria-label="Layout chooser" className="flex flex-col gap-2">
        <p className="text-sm">
          Layout runs ask <span className="font-medium">{PROVIDER_NAME[current]}</span> unless a page names the other.
          {current === 'jev' ? ' Mica is used by default only once a comparison adopts it.' : ''}
        </p>
        <p className="text-xs text-muted-foreground tabular-nums break-words">
          Mica · {String(d.mica.model)} · rev {String(d.mica.revision).slice(0, 7)} · {String(d.mica.quant)} · runs locally, alone on the GPU
          {d.mica.ready ? '' : ` · ${String(d.mica.why)}`}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" className="text-sm" disabled={!!running || !!blocked} onClick={() => void start()}>
            Compare on the {d.corpora[0]} corpus (200 pages)
          </Button>
          <span className="text-xs text-muted-foreground">
            Both are asked every page, Jev first, then Mica with Anima moved off the GPU. About three minutes in all.
          </span>
        </div>
        {blocked && <p className="text-xs text-muted-foreground">{blocked}</p>}
        {error && <p role="alert" className="text-xs font-medium text-destructive break-words">{error}</p>}
      </section>
      {d.comparisons.length > 0 && (
        <section aria-label="Comparisons" className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted-foreground">Comparisons</span>
          <ul className="flex flex-col">
            {d.comparisons.map((c) => (
              <li key={c.id}>
                <button type="button" aria-pressed={c.id === shown}
                  className="flex h-7 w-full items-center gap-3 rounded-[6px] px-2 text-left text-xs tabular-nums hover:bg-muted aria-pressed:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                  onClick={() => setOpen(c.id)}>
                  <span className="text-muted-foreground">{new Date(c.created_at).toLocaleString()}</span>
                  <span className="font-medium">{STATUS[c.status as Comparison['status']] ?? c.status}</span>
                  <span className="text-muted-foreground">{c.agreements !== null ? `${c.agreements} of ${c.count} agree` : c.error ?? ''}</span>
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
    <section aria-label="Comparison report" className="flex flex-col gap-3 border-t pt-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-base font-semibold">{STATUS[c.status]}</h2>
        <span className="text-xs text-muted-foreground tabular-nums">
          corpus {c.corpus_id} · {c.count} pages · adopt at {c.threshold}% · report {c.report_hash.slice(0, 8)}
        </span>
        {c.status === 'running' && (
          <>
            <span role="status" className="text-xs font-medium text-muted-foreground tabular-nums">
              {job.data ? `${Math.round(job.data.progress * 100)}% · ${job.data.progress < 0.5 ? 'asking Jev' : 'asking Mica'}` : 'queued'}
            </span>
            <Button size="sm" variant="secondary" className="text-sm" onClick={() => void cancel()}>Cancel</Button>
          </>
        )}
      </div>
      {c.error && <p role="alert" className="text-xs font-medium text-destructive break-words">{c.error}</p>}
      {m && (
        <dl className="grid grid-cols-[repeat(auto-fill,minmax(180px,1fr))] gap-2">
          <Stat label="Top-1 agreement" value={`${m.agreements} of ${m.count}`} note={`${(m.agreement_rate * 100).toFixed(1)}% · adopting needs ${m.needed}`} />
          <Stat label="Failed answers" value={m.failures ? `Jev ${m.failures.jev} · Mica ${m.failures.mica}` : `${m.failed} in all`}
            note={m.failures ? 'each counts as disagreement' : 'each counts as disagreement · by provider once all are judged'} />
          <Stat label="Jev latency" value={`${ms(m.latency.jev.p50)} p50`} note={`${ms(m.latency.jev.p95)} p95 · ${m.models.jev.join(', ') || '–'}`} />
          <Stat label="Mica latency" value={`${ms(m.latency.mica.p50)} p50`} note={`${ms(m.latency.mica.p95)} p95 · ${c.quant}`} />
          <Stat label="Mica on the GPU" value={c.memory.peak_mib !== undefined && c.memory.baseline_mib !== undefined ? `${(Number(c.memory.peak_mib) - Number(c.memory.baseline_mib)).toLocaleString()} MiB` : '–'}
            note={runtimeText(c.memory) ?? ''} />
        </dl>
      )}
      {!m && Object.keys(c.memory).length > 0 && <p className="text-xs text-muted-foreground tabular-nums">Mica {runtimeText(c.memory)}</p>}
      {c.status !== 'running' && c.status !== 'failed' && (
        <div className="flex flex-col gap-1.5">
          {c.status === 'adopted' ? (
            <p className="text-sm">Mica is the default layout chooser since {String(c.adoption?.at ?? '')}.</p>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" className="text-sm" disabled={!c.adoptable || busy} onClick={() => void adopt()}>Adopt Mica</Button>
              <span className="text-xs text-muted-foreground">{c.adoptable ? 'Every check holds: layout runs will ask Mica unless a page names Jev.' : 'Jev stays the default.'}</span>
            </div>
          )}
          {c.why_not.length > 0 && c.status !== 'adopted' && (
            <ul className="list-disc pl-5 text-xs text-muted-foreground">{c.why_not.map((w) => <li key={w}>{w}</li>)}</ul>
          )}
        </div>
      )}
      {error && <p role="alert" className="text-xs font-medium text-destructive break-words">{error}</p>}
      {c.items.length > 0 && (
        <section aria-label="Disagreements" className="flex flex-col gap-2">
          <div className="flex flex-wrap items-baseline gap-x-3">
            <h3 className="text-sm font-medium">Where they disagree{c.judgeable || c.judged > 0 ? ` · ${c.judged} of ${c.items.length} judged` : ''}</h3>
            <span className="text-xs text-muted-foreground">
              {!c.judgeable && c.judged === 0 ? 'Not judged: this comparison cannot be judged blind, so each page says which was Jev and which Mica.'
                : c.revealed ? 'All judged: each page now says which was Jev and which Mica.'
                : `A and B are Jev and Mica in an order drawn per page; which is which shows once all ${c.items.length} are judged (${left} left).`}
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
        <div className="flex aspect-[1702/2400] w-full items-center justify-center rounded-[6px] bg-muted p-2 text-center text-xs text-muted-foreground">No answer</div>
      )}
      <figcaption className="text-xs font-medium tabular-nums">
        {label} · {side.choice === 'NONE' ? 'NONE (generated)' : side.choice ?? 'failed'}<span className="text-muted-foreground">{who}</span>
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
        <span className="text-muted-foreground">{item.panels} panel{item.panels === 1 ? '' : 's'} · {item.kind} · {intent.side} page</span>
      </div>
      {(intent.turn_hook || intent.emphasis_hint) && (
        <p className="text-xs text-muted-foreground break-words">
          {intent.turn_hook && <>Turn: {intent.turn_hook}</>}{intent.turn_hook && intent.emphasis_hint ? ' · ' : ''}{intent.emphasis_hint && <>Emphasis: {intent.emphasis_hint}</>}
        </p>
      )}
      <ol className="text-xs text-muted-foreground tabular-nums">
        {intent.panels.map((p, i) => (
          <li key={i} className="truncate" title={p.action}>
            {i + 1} · {SHOT[p.shot ?? ''] ?? p.shot}{p.angle && p.angle !== 'eye_level' ? `, ${p.angle.replace('_', ' ')}` : ''}
            {' · '}{p.line_lengths?.length ? `${p.line_lengths.length} line${p.line_lengths.length === 1 ? '' : 's'}` : 'no lines'}
            {' · '}emphasis {(p.emphasis ?? 0.5).toFixed(2)}{p.action ? ` · ${p.action}` : ''}
          </li>
        ))}
      </ol>
      <div className="flex gap-2">
        <Preview side={item.a} label="A" provider={item.a_provider} />
        <Preview side={item.b} label="B" provider={item.b_provider} />
      </div>
      <div role="group" aria-label={`Judge ${item.id}`} className="grid grid-cols-2 gap-1 rounded-[6px] bg-muted p-0.5">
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

import { ChevronRight, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, onEvent, type RequestSchema, type SchemaProp } from './api'
import { Button } from './components/ui/button'
import { Input } from './components/ui/input'
import { Label } from './components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './components/ui/select'
import { Textarea } from './components/ui/textarea'

/** Form values as the inputs hold them; '' means "leave it to the backend" (default, or a drawn seed). */
export type Values = Record<string, string>

// ponytail: fixed sizes until phase 2 brings ratio + pixel budget.
const SIZES = ['1024x1024', '896x1152', '832x1216', '1152x896', '1216x832', '1152x1536', '1536x1536']
// Laid out by hand; every other schema field becomes a knob in the row under the prompt.
const PLACED = new Set(['prompt', 'negative_prompt', 'width', 'height'])

type JobState = { status: string; progress: number; error?: string | null }

export function initialValues(schema: RequestSchema): Values {
  return Object.fromEntries(
    Object.entries(schema.properties).map(([k, p]) => [k, p.default === undefined ? '' : String(p.default)]),
  )
}

function toRequest(schema: RequestSchema, values: Values) {
  const req: Record<string, unknown> = {}
  for (const [k, p] of Object.entries(schema.properties)) {
    const v = values[k]?.trim() ?? ''
    if (v === '') continue
    req[k] = p.type === 'integer' ? parseInt(v, 10) : p.type === 'number' ? parseFloat(v) : values[k]
  }
  return req
}

function errorText(detail: unknown): string {
  if (!Array.isArray(detail)) return String(detail ?? 'request failed')
  return detail.map((d: { loc?: unknown[]; msg?: string }) => `${d.loc?.at(-1) ?? ''}: ${d.msg}`).join(' · ')
}

export function GenerateBar(props: {
  pipeline: string
  schema: RequestSchema
  values: Values
  onChange: (v: Values) => void
}) {
  const { pipeline, schema, values, onChange } = props
  const [showNegative, setShowNegative] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Async ownership (U5): only jobs this bar created are tracked; other ids are ignored.
  const [jobs, setJobs] = useState<Map<number, JobState>>(new Map())
  const jobsRef = useRef(jobs)
  jobsRef.current = jobs

  // Read one tracked job's real state: after submit (events that beat the POST response were
  // ignored as "not ours"), after a failure (for its error), and after every socket (re)open
  // (events sent while it was down are gone).
  const refresh = useCallback(async (id: number) => {
    const { data: now } = await api.GET('/jobs/{id}', { params: { path: { id } } })
    if (!now?.status) return
    const { status, progress = 0, error } = now
    setJobs((prev) => {
      if (!prev.has(id)) return prev
      const next = new Map(prev)
      if (status === 'done' || status === 'cancelled') next.delete(id)
      // A progress event may already be ahead of this read; never move the chip backwards.
      else next.set(id, { status, progress: Math.max(progress, prev.get(id)!.progress), error })
      return next
    })
  }, [])

  useEffect(
    () =>
      onEvent((e) => {
        if (e.type === 'resync') return jobsRef.current.forEach((_, id) => void refresh(id))
        if (e.type !== 'job.updated') return
        setJobs((prev) => {
          if (!prev.has(e.id)) return prev
          const next = new Map(prev)
          if (e.status === 'done' || e.status === 'cancelled') next.delete(e.id)
          else next.set(e.id, { ...prev.get(e.id), status: e.status, progress: e.progress })
          return next
        })
        if (e.status === 'failed') void refresh(e.id)
      }),
    [refresh],
  )

  const set = (k: string, v: string) => onChange({ ...values, [k]: v })
  const size = `${values.width}x${values.height}`

  async function submit() {
    setError(null)
    const { data, error: err } = await api.POST('/jobs', { body: { pipeline, request: toRequest(schema, values) } })
    if (err || !data?.id) return setError(errorText((err as { detail?: unknown })?.detail))
    const id = data.id
    setJobs((prev) => (prev.has(id) ? prev : new Map(prev).set(id, { status: data.status ?? 'queued', progress: 0 })))
    await refresh(id)
  }

  const cancel = (id: number, status: string) =>
    status === 'failed'
      ? setJobs((prev) => { const next = new Map(prev); next.delete(id); return next })
      : api.DELETE('/jobs/{id}', { params: { path: { id } } })

  return (
    <div className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col items-center gap-2 px-4 pb-4">
      {jobs.size > 0 && (
        <ul className="pointer-events-auto flex w-full max-w-[960px] flex-wrap gap-2">
          {[...jobs].map(([id, j]) => (
            <JobChip key={id} id={id} job={j} onCancel={() => cancel(id, j.status)} />
          ))}
        </ul>
      )}
      <form
        className="pointer-events-auto w-full max-w-[960px] space-y-3 rounded-[10px] border bg-card p-3 shadow-lg"
        onSubmit={(e) => { e.preventDefault(); submit() }}
      >
        <Textarea
          aria-label="Prompt"
          autoFocus
          rows={2}
          value={values.prompt}
          placeholder="1girl, silver hair, cherry blossoms, …"
          className="max-h-48 min-h-14 resize-none text-sm"
          onChange={(e) => set('prompt', e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit() } }}
        />
        {showNegative && (
          <Textarea
            aria-label="Negative prompt"
            rows={2}
            value={values.negative_prompt}
            className="max-h-32 min-h-12 resize-none text-sm"
            onChange={(e) => set('negative_prompt', e.target.value)}
          />
        )}
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Size">
            <Select
              value={size}
              onValueChange={(v) => { const [w, h] = v.split('x'); onChange({ ...values, width: w, height: h }) }}
            >
              <SelectTrigger className="w-32 tabular-nums"><SelectValue /></SelectTrigger>
              <SelectContent>
                {(SIZES.includes(size) ? SIZES : [size, ...SIZES]).map((s) => (
                  <SelectItem key={s} value={s} className="tabular-nums">{s.replace('x', ' × ')}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          {Object.entries(schema.properties)
            .filter(([k]) => !PLACED.has(k))
            .map(([k, p]) => (
              <Field key={k} label={p.title ?? k}>
                {p.enum ? (
                  <Select value={values[k]} onValueChange={(v) => set(k, v)}>
                    <SelectTrigger aria-label={p.title ?? k} className="w-40"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {p.enum.map((o) => <SelectItem key={o} value={o}>{o}</SelectItem>)}
                    </SelectContent>
                  </Select>
                ) : (
                  <NumberInput name={k} prop={p} value={values[k] ?? ''} onChange={(v) => set(k, v)} />
                )}
              </Field>
            ))}
          <Button type="button" variant="ghost" size="sm" className="text-sm" onClick={() => setShowNegative((s) => !s)}>
            <ChevronRight className={showNegative ? 'rotate-90' : ''} />
            Negative
          </Button>
          <Button type="submit" className="ml-auto" disabled={!values.prompt?.trim()}>Generate</Button>
        </div>
        {error && <p role="alert" className="text-xs font-medium text-destructive">{error}</p>}
      </form>
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <Label className="text-xs font-medium text-muted-foreground">{label}</Label>
      {children}
    </div>
  )
}

function NumberInput({ name, prop, value, onChange }: { name: string; prop: SchemaProp; value: string; onChange: (v: string) => void }) {
  const max = prop.maximum ?? (prop.exclusiveMaximum !== undefined ? prop.exclusiveMaximum - 1 : undefined)
  const wide = max !== undefined && max > 9999
  return (
    <Input
      aria-label={prop.title ?? name}
      type="number"
      inputMode="numeric"
      min={prop.minimum}
      max={max}
      step={prop.multipleOf ?? (prop.type === 'number' ? 0.5 : 1)}
      placeholder={prop.default === undefined ? 'random' : undefined}
      value={value}
      className={`tabular-nums ${wide ? 'w-32' : 'w-20'}`}
      onChange={(e) => onChange(e.target.value)}
    />
  )
}

function JobChip({ id, job, onCancel }: { id: number; job: JobState; onCancel: () => void }) {
  const failed = job.status === 'failed'
  const label = failed ? `failed${job.error ? `: ${job.error}` : ''}` : job.status === 'running' ? `${Math.round(job.progress * 100)}%` : 'queued'
  return (
    <li
      title={job.error ?? undefined}
      className="relative flex h-7 max-w-full items-center gap-2 overflow-hidden rounded-[6px] border bg-card pl-3 text-xs font-medium tabular-nums shadow"
    >
      <span
        aria-hidden
        className="absolute inset-y-0 left-0 bg-primary/25 transition-[width] duration-300"
        style={{ width: `${job.progress * 100}%` }}
      />
      <span className="relative text-muted-foreground">#{id}</span>
      <span className={`relative truncate ${failed ? 'text-destructive' : ''}`}>{label}</span>
      <button
        type="button"
        aria-label={failed ? `Dismiss job ${id}` : `Cancel job ${id}`}
        className="relative grid h-7 w-7 place-items-center text-muted-foreground hover:text-foreground"
        onClick={onCancel}
      >
        <X className="size-3.5" />
      </button>
    </li>
  )
}

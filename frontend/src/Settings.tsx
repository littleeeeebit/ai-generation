import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, errorText, inTauri, onEvent, restartBackend, type Setting } from './api'
import { Button } from './components/ui/button'
import { Input } from './components/ui/input'

const settingsQuery = {
  queryKey: ['settings'],
  queryFn: async () => (await api.GET('/settings')).data!,
}

/** Everything the backend reads from its env file. A change is written at once and applies when
 *  the backend starts again; keys are write-only. */
export function Settings() {
  const { data: rows = [] } = useQuery(settingsQuery)
  const qc = useQueryClient()
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [restart, setRestart] = useState<{ busy: boolean; error: string | null }>({ busy: false, error: null })

  async function save(name: string, value: string | boolean | null) {
    const { data, error } = await api.PATCH('/settings', { body: { [name]: value } })
    setErrors((e) => ({ ...e, [name]: error ? errorText((error as { detail?: unknown }).detail) : '' }))
    if (data) qc.setQueryData(settingsQuery.queryKey, data)
  }
  async function doRestart() {
    setRestart({ busy: true, error: null })
    try {
      await restartBackend() // reloads the page onto the new backend
    } catch (e) {
      setRestart({ busy: false, error: (e as Error).message })
    }
  }
  const pending = rows.filter((r) => r.pending).length

  return (
    <div className="h-full overflow-y-auto px-4 pb-8">
      <div className="mx-auto max-w-[720px] space-y-6">
        <section className="flex min-h-9 flex-wrap items-center gap-3 rounded-[10px] border bg-card p-3" aria-live="polite">
          <p className="flex-1 text-sm">
            {pending === 0 ? 'The backend runs with these settings.' : `${pending} ${pending === 1 ? 'change waits' : 'changes wait'} for a restart.`}
          </p>
          {inTauri ? (
            <Button size="sm" disabled={pending === 0 || restart.busy} onClick={() => void doRestart()}>
              {restart.busy ? 'Restarting…' : 'Restart backend'}
            </Button>
          ) : (
            pending > 0 && <p className="text-xs font-medium text-muted-foreground">Restart the backend command to apply them.</p>
          )}
          {restart.error && <p className="w-full text-xs font-medium text-destructive">{restart.error}</p>}
        </section>
        <ul className="divide-y">
          {rows.map((s) => (
            <Row key={s.name} setting={s} error={errors[s.name]} onSave={(v) => void save(s.name, v)} />
          ))}
        </ul>
        <Backfill />
      </div>
    </div>
  )
}

function Row({ setting: s, error, onSave }: { setting: Setting; error?: string; onSave: (v: string | boolean | null) => void }) {
  const env = s.source === 'environment'
  return (
    <li className="grid gap-x-6 gap-y-2 py-3 sm:grid-cols-[1fr_320px]">
      <div className="min-w-0 space-y-1">
        <label htmlFor={s.name} className="block truncate font-mono text-xs font-medium" title={s.name}>{s.name}</label>
        <p className="text-sm text-muted-foreground">{s.help}</p>
        {env && <p className="text-xs font-medium text-muted-foreground">Set in the environment, which wins over the file: a change here does nothing.</p>}
        {s.pending && !env && (
          <p className="text-xs font-medium text-muted-foreground">
            Restart to apply{s.kind !== 'secret' && ` · running: ${s.running ?? `default (${s.default || 'off'})`}`}
          </p>
        )}
        {error && <p className="text-xs font-medium text-destructive">{error}</p>}
      </div>
      <div className="flex items-start gap-2">{control(s, onSave)}</div>
    </li>
  )
}

const selectClass = 'h-9 w-full min-w-0 rounded-[6px] border bg-background px-2 text-sm font-medium'

function control(s: Setting, onSave: (v: string | boolean | null) => void) {
  if (!s.editable) return <p className="py-2 text-sm break-all">{s.value ?? s.running ?? s.default}</p>
  if (s.kind === 'bool') {
    return (
      <select id={s.name} className={selectClass} value={s.value ?? ''} onChange={(e) => onSave(e.target.value === '' ? null : e.target.value === '1')}>
        <option value="">Default ({s.default === '1' ? 'on' : 'off'})</option>
        <option value="1">On</option>
        <option value="0">Off</option>
      </select>
    )
  }
  if (s.kind === 'choice') {
    return (
      <select id={s.name} className={selectClass} value={s.value ?? ''} onChange={(e) => onSave(e.target.value || null)}>
        <option value="">Default ({s.default})</option>
        {s.choices.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
    )
  }
  if (s.kind === 'secret') return <Secret setting={s} onSave={onSave} />
  return <TextSetting key={s.value ?? ''} setting={s} onSave={onSave} />
}

/** Saved on Enter or leaving the field; blank goes back to the default. */
function TextSetting({ setting: s, onSave }: { setting: Setting; onSave: (v: string | null) => void }) {
  const [text, setText] = useState(s.value ?? '')
  const commit = () => { if (text.trim() !== (s.value ?? '')) onSave(text.trim() || null) }
  return (
    <Input
      id={s.name}
      value={text}
      placeholder={s.default || 'not set'}
      spellCheck={false}
      className="h-9 text-sm"
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }}
    />
  )
}

/** Write-only: the field is always empty, and only "set" comes back. */
function Secret({ setting: s, onSave }: { setting: Setting; onSave: (v: string | null) => void }) {
  const [text, setText] = useState('')
  const save = () => { if (text.trim()) { onSave(text.trim()); setText('') } }
  return (
    <>
      <Input
        id={s.name}
        type="password"
        autoComplete="off"
        value={text}
        placeholder={s.set ? 'set · type to replace' : 'not set'}
        className="h-9 text-sm"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') save() }}
      />
      {text ? (
        <Button size="sm" className="h-9" onClick={save}>Save</Button>
      ) : (
        s.set && s.source === 'file' && <Button size="sm" variant="secondary" className="h-9" onClick={() => onSave(null)}>Clear</Button>
      )}
    </>
  )
}

/** tags.backfill: tags every image and video made before tagging ran in the queue, or
 *  (Re-tag all) tags every one again, replacing its tags. */
function Backfill() {
  const [job, setJob] = useState<{ id: number; status: string; progress: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(
    () => onEvent((e) => {
      if (e.type === 'job.updated') setJob((j) => (j && j.id === e.id ? { id: e.id, status: e.status, progress: e.progress } : j))
    }),
    [],
  )
  // Each start is an attempt; an answer belongs to the attempt that asked, and one arriving after
  // a newer start or after the screen closed is dropped.
  const attempt = useRef(0)
  useEffect(() => () => void attempt.current++, [])
  // A pass that could not tag some images fails and names them (their earlier tags are kept).
  useEffect(() => {
    if (job?.status !== 'failed') return
    const mine = attempt.current
    void api.GET('/jobs/{id}', { params: { path: { id: job.id } } }).then(({ data }) => {
      if (attempt.current === mine) setError(data?.error ?? 'failed')
    })
  }, [job?.id, job?.status])
  async function start(retag: boolean) {
    const mine = ++attempt.current
    setError(null)
    const { data, error: err } = await api.POST('/jobs', { body: { pipeline: 'tags.backfill', request: { retag } } })
    if (attempt.current !== mine) return
    if (err || !data?.id) return setError(errorText((err as { detail?: unknown })?.detail))
    setJob({ id: data.id, status: data.status ?? 'queued', progress: 0 })
  }
  const active = job && (job.status === 'queued' || job.status === 'running')
  return (
    <section className="space-y-2 rounded-[10px] border bg-card p-3">
      <h2 className="text-sm font-medium">Tag older images</h2>
      <p className="text-sm text-muted-foreground">
        New images and videos are tagged as they are made. This tags the ones made before, so gallery search finds them too.
        Re-tag all replaces every image's tags with the current tagger's.
      </p>
      <div className="flex items-center gap-3">
        {active ? (
          <Button size="sm" variant="secondary" onClick={() => void api.DELETE('/jobs/{id}', { params: { path: { id: job.id } } })}>Cancel</Button>
        ) : (
          <>
            <Button size="sm" onClick={() => void start(false)}>Tag untagged</Button>
            <Button size="sm" variant="secondary" onClick={() => void start(true)}>Re-tag all</Button>
          </>
        )}
        {job && (
          <p className="text-xs font-medium text-muted-foreground tabular-nums" role="status">
            #{job.id} {job.status === 'running' ? `${Math.round(job.progress * 100)}%` : job.status}
          </p>
        )}
        {error && <p className="text-xs font-medium text-destructive">{error}</p>}
      </div>
    </section>
  )
}

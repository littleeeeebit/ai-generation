import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronRight } from 'lucide-react'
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
    // shown under the row, which already names the variable
    setErrors((e) => ({ ...e, [name]: error ? errorText((error as { detail?: unknown }).detail).replace(`${name}: `, '') : '' }))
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
  const row = (s: Setting) => <Row key={s.name} setting={s} error={errors[s.name]} onSave={(v) => void save(s.name, v)} />
  const tuned = rows.filter((s) => !once(s))
  const installed = rows.filter(once)

  return (
    <div className="h-full overflow-y-auto px-4 pb-8">
      <div className="space-y-6">
        <div aria-live="polite">
          {(pending > 0 || restart.error) && (
            <section className="flex min-h-9 flex-wrap items-center gap-3 rounded-[10px] border bg-card p-3">
              <p className="flex-1 text-sm">바뀐 설정 {pending}개 · 백엔드를 다시 시작해야 적용</p>
              {inTauri && (
                <Button size="sm" disabled={pending === 0 || restart.busy} onClick={() => void doRestart()}>
                  {restart.busy ? '다시 시작하는 중…' : '백엔드 다시 시작'}
                </Button>
              )}
              {restart.error && <p className="w-full text-xs font-medium text-destructive">{restart.error}</p>}
            </section>
          )}
        </div>
        <ul className="grid gap-x-8 xl:grid-cols-2">{tuned.map(row)}</ul>
        {/* Set once per install (keys, addresses, the data folder, diagnostics, the tag backfill):
            folded, so the settings that get tuned stay at the top. */}
        <details className="group space-y-3">
          <summary className="flex cursor-pointer list-none items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground">
            <ChevronRight className="size-3.5 group-open:rotate-90" />
            설치할 때 한 번 · {installed.length}개
          </summary>
          <ul className="mt-3 grid gap-x-8 xl:grid-cols-2">{installed.map(row)}</ul>
          <Backfill />
        </details>
      </div>
    </div>
  )
}

// Names set once and left alone beyond what their kind says (keys, paths, addresses).
const ONCE = new Set(['STUDIO_MICA_PORT', 'GELBOORU_USER_ID'])
const once = (s: Setting) => !s.editable || ['secret', 'path', 'file', 'url'].includes(s.kind) || ONCE.has(s.name)

function Row({ setting: s, error, onSave }: { setting: Setting; error?: string; onSave: (v: string | boolean | null) => void }) {
  const env = s.source === 'environment'
  return (
    // Name and help over the control, which gets the cell's width up to 560px: a long model name in
    // a select is never cut.
    <li className="flex flex-col gap-2 border-b py-3">
      <div className="min-w-0 space-y-1">
        <label htmlFor={s.name} className="block font-mono text-xs font-medium break-all">{s.name}</label>
        <p className="text-sm text-muted-foreground">{s.help}</p>
        {env && <p className="text-xs font-medium text-muted-foreground">환경 변수로 정해져 있어 여기서 바꿔도 적용되지 않음</p>}
        {s.pending && !env && (
          <p className="text-xs font-medium text-muted-foreground">
            다시 시작하면 적용{s.kind !== 'secret' && ` · 지금: ${s.running ? valueText(s, s.running) : `기본 (${valueText(s, s.default) || '없음'})`}`}
          </p>
        )}
        {error && <p className="text-xs font-medium text-destructive">{error}</p>}
      </div>
      <div className="flex max-w-[560px] items-start gap-2">{control(s, onSave)}</div>
    </li>
  )
}

const selectClass = 'h-9 w-full min-w-0 rounded-[6px] border bg-background px-2 text-sm font-medium'

/** A value as the screen says it: on/off for a switch, a model tag without its hf.co/owner/ path. */
function valueText(s: Setting, v: string) {
  if (s.kind === 'bool') return v === '1' ? '켜짐' : '꺼짐'
  return s.kind === 'choice' ? v.split('/').pop()! : v
}

function control(s: Setting, onSave: (v: string | boolean | null) => void) {
  if (!s.editable) return <p className="py-2 text-sm break-all">{s.value ?? s.running ?? s.default}</p>
  if (s.kind === 'bool') {
    return (
      <select id={s.name} className={selectClass} value={s.value ?? ''} onChange={(e) => onSave(e.target.value === '' ? null : e.target.value === '1')}>
        <option value="">기본 ({valueText(s, s.default)})</option>
        <option value="1">켜짐</option>
        <option value="0">꺼짐</option>
      </select>
    )
  }
  if (s.kind === 'choice') {
    return (
      <select id={s.name} className={selectClass} value={s.value ?? ''} title={s.value ?? s.default} onChange={(e) => onSave(e.target.value || null)}>
        <option value="">기본 ({valueText(s, s.default)})</option>
        {s.choices.map((c) => <option key={c} value={c} title={c}>{valueText(s, c)}</option>)}
      </select>
    )
  }
  if (s.kind === 'secret') return <Secret setting={s} onSave={onSave} />
  return <TextSetting key={s.value ?? ''} setting={s} onSave={onSave} />
}

const NUMBER = new Set(['int', 'float', 'threshold']) // never wider than 112px (DESIGN.md)

/** Saved on Enter or leaving the field; blank goes back to the default. */
function TextSetting({ setting: s, onSave }: { setting: Setting; onSave: (v: string | null) => void }) {
  const [text, setText] = useState(s.value ?? '')
  const commit = () => { if (text.trim() !== (s.value ?? '')) onSave(text.trim() || null) }
  return (
    <Input
      id={s.name}
      value={text}
      placeholder={s.default || '없음'}
      spellCheck={false}
      inputMode={NUMBER.has(s.kind) ? 'decimal' : undefined}
      className={`h-9 text-sm ${NUMBER.has(s.kind) ? 'w-28 tabular-nums' : ''}`}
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
        placeholder={s.set ? '저장됨 · 입력하면 바뀜' : '없음'}
        className="h-9 text-sm"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') save() }}
      />
      {text ? (
        <Button size="sm" className="h-9" onClick={save}>저장</Button>
      ) : (
        s.set && s.source === 'file' && <Button size="sm" variant="secondary" className="h-9" onClick={() => onSave(null)}>지우기</Button>
      )}
    </>
  )
}

const STATUS: Record<string, string> = { queued: '대기 중', done: '끝남', failed: '실패', cancelled: '취소됨' }

/** tags.backfill: tags every image and video made before tagging ran in the queue, or
 *  ("모두 다시") tags every one again, replacing its tags. */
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
      if (attempt.current === mine) setError(data?.error ?? '실패')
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
    <section className="flex flex-wrap items-center gap-3 rounded-[10px] border bg-card p-3">
      <h2 className="mr-auto text-sm font-medium">예전 그림과 영상에 태그 달기</h2>
      {active ? (
        <Button size="sm" variant="secondary" onClick={() => void api.DELETE('/jobs/{id}', { params: { path: { id: job.id } } })}>취소</Button>
      ) : (
        <>
          <Button size="sm" onClick={() => void start(false)}>태그 없는 것만</Button>
          <Button size="sm" variant="secondary" title="지금 태거로 모든 태그를 바꿔 단다" onClick={() => void start(true)}>모두 다시</Button>
        </>
      )}
      <div className="flex w-full flex-wrap items-center gap-3 empty:hidden">
        {job && (
          <p className="text-xs font-medium text-muted-foreground tabular-nums" role="status">
            #{job.id} {job.status === 'running' ? `${Math.round(job.progress * 100)}%` : (STATUS[job.status] ?? job.status)}
          </p>
        )}
        {error && <p className="text-xs font-medium text-destructive">{error}</p>}
      </div>
    </section>
  )
}

import { useQuery } from '@tanstack/react-query'
import { useState, type Dispatch, type SetStateAction } from 'react'
import inventory from '../../docs/lab/inventory.json'
import { api, errorText, fileUrl, uploadFile, type Artifact } from './api'
import { Button } from './components/ui/button'
import { Input } from './components/ui/input'
import { Textarea } from './components/ui/textarea'
import { MaskEditor } from './MaskEditor'
import { useMounted } from './useMounted'

interface Control {
  id: string
  type: string
  label: string
  default?: unknown
  options?: { value: string | number | boolean; label: string }[]
  required?: boolean
  min?: number
  max?: number
  step?: number
  limits?: { max_mb?: number }
  multiple?: { max?: number }
  help?: string
  paint?: string
}
interface Entry {
  id: string
  name: string
  owner: string
  status: string
  summary: string
  inputs: Control[]
  presets?: { id: string; label: string }[]
  modes?: string[]
  models: { file: string }[]
  reference_edit?: { references: string[]; styles?: Record<string, string> }
  prerequisite_image?: { workflow?: { id: string; inputs: Control[]; models: { file: string }[] } }
}
export interface FreefieldDraft {
  id: string
  values: Record<string, unknown>
  job?: number
}
const entries: Entry[] = [...inventory.freefield.apps, ...inventory.smoke.freefield]
const owners: Record<string, string> = { image: '이미지', video: '영상', audio: '오디오', smoke: '모델 없는 점검' }
const groups: Record<string, string> = {
  create: '생성', identity: '인물', camera: '카메라', style: '스타일', vfx: '시각 효과', ads: '광고',
  portraits: '인물 사진', clips: '클립', play: '놀이', templates: '템플릿', edit: '편집', motion: '움직임', smoke: '점검',
}
const labels: Record<string, string> = {
  image: '이미지', prompt: '프롬프트', width: '너비', height: '높이', seed: '시드', detail: '세밀함',
  map: '지도 종류', steps: '단계', mask: '마스크', instruction: '수정 지시', aspect: '화면 비율',
}
const selectClass = 'h-9 w-full min-w-0 rounded-lg border border-input bg-background px-2 text-sm'

interface Props {
  draft: FreefieldDraft
  setDraft: Dispatch<SetStateAction<FreefieldDraft>>
  pipelines?: string[]
  missing: Record<string, string>
  onModels: () => void
  onOpen: (a: Artifact) => void
}

export function Freefield(props: Props) {
  const entry = entries.find(e => e.id === props.draft.id || e.prerequisite_image?.workflow?.id === props.draft.id) ?? entries[0]
  const stage = entry.prerequisite_image?.workflow
  const isStage = !!stage && props.draft.id === stage.id
  const workflow = isStage ? { ...entry, ...stage, name: entry.name + ' · 준비 이미지', presets: [],
    summary: '영상에 사용할 준비 이미지를 생성합니다.' } : entry
  const groupIds = entry.owner === 'video' ? inventory.freefield.video_tabs
    : entry.owner === 'smoke' ? { smoke: inventory.smoke.freefield.map(e => e.id) } : inventory.freefield.categories
  const choose = (id: string) => props.setDraft({ id, values: {} })
  return <div className="h-full overflow-auto px-4 pb-8">
    <div className="mx-auto grid max-w-5xl gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
      <nav aria-label="Freefield 카탈로그" className="space-y-3">
        <h1 className="text-lg font-semibold">Freefield</h1>
        <label className="block text-sm">분야
          <select className={selectClass} value={entry.owner} onChange={e => choose(entries.find(a => a.owner === e.target.value)!.id)}>
            {Object.entries(owners).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label className="block text-sm">워크플로
          <select className={selectClass} value={entry.id} onChange={e => choose(e.target.value)}>
            {Object.entries(groupIds).map(([group, ids]) => {
              const members = (ids as string[]).map(id => entries.find(a => a.id === id)).filter(a => a?.owner === entry.owner)
              return members.length > 0 && <optgroup key={group} label={groups[group]}>
                {members.map(a => <option key={a!.id} value={a!.id}>{a!.name}</option>)}
              </optgroup>
            })}
          </select>
        </label>
        {entry.modes?.map(id => <Button key={id} variant="outline" disabled={id === entry.id}
          onClick={() => choose(id)}>{entries.find(e => e.id === id)?.name}</Button>)}
        {stage && <Button variant="outline" onClick={() => {
          const target = isStage ? entry : stage
          props.setDraft({ id: target.id, values: Object.fromEntries(target.inputs
            .filter(c => c.id in props.draft.values).map(c => [c.id, props.draft.values[c.id]])) })
        }}>{isStage ? '영상 워크플로' : '준비 이미지 만들기'}</Button>}
      </nav>
      <Workflow key={workflow.id} entry={workflow} {...props} />
    </div>
  </div>
}

function Workflow({ entry, draft, setDraft, pipelines, missing, onModels, onOpen }: Props & { entry: Entry }) {
  const mounted = useMounted()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [paint, setPaint] = useState<Control>()
  const name = 'freefield.' + entry.id
  const values = Object.fromEntries(entry.inputs.map(c => [c.id, draft.values[c.id] ?? c.default]))
  const styleModel = entry.reference_edit?.styles?.[String(values.style)]
  const missingModel = missing[name] ?? (styleModel && missing[styleModel]) ?? (values.expand === true && missing[name + '.expand'])
  const patch = (key: string, value: unknown) => setDraft(d => {
    if (d.id !== entry.id) return d
    const values = { ...d.values, [key]: value }
    if (key === 'style' || key === 'expand') delete values.model_sha256
    return { ...d, values }
  })
  const jobId = draft.job
  const job = useQuery({
    queryKey: ['freefield-job', jobId], enabled: !!jobId,
    queryFn: async () => {
      const { data, error } = await api.GET('/jobs/{id}', { params: { path: { id: jobId! } } })
      if (!data) throw Error(errorText(error?.detail))
      return data
    },
    refetchInterval: q => ['done', 'failed', 'cancelled'].includes(q.state.data?.status ?? '') ? false : 750,
  })
  const artifacts = useQuery({
    queryKey: ['freefield-results', jobId], enabled: job.data?.status === 'done',
    queryFn: async () => {
      const { data, error } = await api.GET('/jobs/{id}/artifacts', { params: { path: { id: jobId! } } })
      if (!data) throw Error(errorText(error?.detail))
      return data
    },
  })
  const active = !!jobId && (!job.data || ['running', 'queued'].includes(job.data.status)) && !job.isError
  async function perform(action: () => Promise<void>) {
    setBusy(true)
    setError('')
    try { await action() }
    catch (e) { if (mounted.current) setError(String(e)) }
    finally { if (mounted.current) setBusy(false) }
  }
  async function submit() {
    const request = { ...draft.values, ...values }
    if (!request.preset) delete request.preset
    const { data, error } = await api.POST('/jobs', { body: { pipeline: name, request } })
    if (!data?.id) throw Error(errorText(error?.detail))
    if (mounted.current) setDraft(d => d.id === entry.id ? { ...d, job: data.id! } : d)
  }
  const unavailable = !pipelines?.includes(name)
  return <section className="min-w-0 space-y-4 rounded-lg border bg-card p-4">
    <header>
      <h2 className="text-lg font-semibold">{entry.name}{entry.status === 'draft' && ' · 초안'}</h2>
      <p className="mt-1 text-sm text-muted-foreground">{entry.summary}</p>
    </header>
    <form className="space-y-4" onSubmit={e => { e.preventDefault(); void perform(submit) }}>
      <fieldset disabled={busy} className="space-y-3">
        {entry.inputs.map(c => {
          const value = values[c.id]
          const set = (v: unknown) => patch(c.id, v)
          const label = labels[c.id] ?? c.label
          const options = c.options ?? []
          return <div key={c.id} className="space-y-1">
            <label className="block text-sm font-medium" htmlFor={'ff-' + c.id}>{label}</label>
            {c.multiple ? <div id={'ff-' + c.id} role="group" aria-label={label} className="flex flex-wrap gap-1">
              {options.map(o => {
                const selected: unknown[] = Array.isArray(value) ? value : []
                const at = selected.indexOf(o.value)
                return <Button type="button" size="sm" variant="outline" key={String(o.value)} aria-pressed={at >= 0}
                  disabled={at < 0 && selected.length >= (c.multiple!.max ?? Infinity)}
                  onClick={() => set(at < 0 ? [...selected, o.value] : selected.filter(v => v !== o.value))}>
                  {at >= 0 && (at + 1) + '. '}{o.label}</Button>
              })}
            </div> : c.type === 'select' ? <select id={'ff-' + c.id} className={selectClass}
              value={String(value ?? '')} onChange={e => set(options[e.target.selectedIndex].value)}>
              {options.map(o => <option value={String(o.value)} key={String(o.value)}>{o.label}</option>)}
            </select> : c.type === 'toggle' ? <input id={'ff-' + c.id} type="checkbox" checked={value === true}
              onChange={e => set(e.target.checked)} /> : c.type === 'textarea' ? <Textarea id={'ff-' + c.id}
              required={c.required} value={String(value ?? '')} onChange={e => set(e.target.value)} />
            : ['image', 'audio', 'video'].includes(c.type) ? <>
              <Input id={'ff-' + c.id} type="number" min={1} step={1} placeholder="아티팩트 번호"
                required={c.required} value={typeof value === 'number' ? value : ''} onChange={e => set(e.target.valueAsNumber || undefined)} />
              {c.type !== 'audio' && <Input type="file" aria-label={label + ' 업로드'} accept={c.type + '/*'}
                disabled={unavailable} onChange={e => {
                  const file = e.target.files?.[0]
                  if (file) void perform(async () => {
                    if (c.limits?.max_mb && file.size > c.limits.max_mb * 1024 ** 2) throw Error(c.limits.max_mb + ' MB 이하 파일을 선택하세요.')
                    const kind = c.paint ? 'red-mask' : c.type === 'video' ? 'video' : entry.id === 'upscale' ? 'rgba' : 'image'
                    const uploaded = await uploadFile(file, file.name, kind, c.paint ? Number(values[c.paint]) || undefined : undefined)
                    if (mounted.current) set(uploaded.artifact.id)
                  })
                }} />}
              {c.paint && <Button type="button" variant="outline" disabled={!values[c.paint]} onClick={() => setPaint(c)}>마스크 그리기</Button>}
            </> : c.type === 'text' ? <Input id={'ff-' + c.id} required={c.required} value={String(value ?? '')}
              onChange={e => set(e.target.value)} /> : <Input id={'ff-' + c.id} type="number" min={c.min}
              max={c.max} step={c.step ?? 1} required={c.required} value={typeof value === 'number' ? value : ''}
              onChange={e => set(e.target.value === '' ? undefined : e.target.valueAsNumber)} />}
            {c.help && <p className="text-xs text-muted-foreground">{c.help}</p>}
          </div>
        })}
        {!!entry.presets?.length && <label className="block text-sm">프리셋<select className={selectClass}
          value={String(draft.values.preset ?? '')} onChange={e => patch('preset', e.target.value)}>
          <option value="">기본</option>{entry.presets.map(p => <option value={p.id} key={p.id}>{p.label}</option>)}
        </select></label>}
      </fieldset>
      {unavailable && <p className="text-sm text-muted-foreground">{pipelines ? 'Studio 실행 준비 중' : '엔진 확인 중'}</p>}
      {missingModel && <Button type="button" variant="outline" onClick={onModels}>모델 관리 · {missingModel}</Button>}
      <Button type="submit" disabled={unavailable || !!missingModel || busy || active}>실행</Button>
    </form>
    {entry.models.length > 0 && <details className="text-sm">
      <summary className="cursor-pointer">사용 모델 ({entry.models.length})</summary>
      <ul className="mt-2 space-y-1 break-all text-xs text-muted-foreground">
        {entry.models.map(m => <li key={m.file}>{m.file}</li>)}
      </ul>
    </details>}
    {jobId && <div className="space-y-2 text-sm">
      <p role="status">#{jobId} · {job.data?.status ?? '조회 중'} {job.data?.status === 'running' && Math.round(job.data.progress * 100) + '%'}</p>
      {active && <Button variant="outline" disabled={busy} onClick={() => void perform(async () => {
        const r = await api.DELETE('/jobs/{id}', { params: { path: { id: jobId } } })
        if (r.error) throw Error(errorText(r.error.detail))
        await job.refetch()
      })}>취소</Button>}
      {job.data?.error && <p role="alert">{job.data.error}</p>}
      {artifacts.data?.map(a => <button key={a.id} type="button" onClick={() => onOpen(a)} className="block text-left">
        <img src={fileUrl(a.id!)} className="max-h-64 rounded" alt={entry.name + ' 결과 #' + a.id} />결과 열기 #{a.id}
      </button>)}
    </div>}
    {(error || job.error || artifacts.error) && <p role="alert" className="text-sm text-destructive">{error || String(job.error ?? artifacts.error)}</p>}
    {paint?.paint && <MaskEditor source={Number(values[paint.paint])} mask={Number(values[paint.id]) || undefined}
      onDone={id => { patch(paint.id, id); setPaint(undefined) }} onClose={() => setPaint(undefined)} />}
  </section>
}

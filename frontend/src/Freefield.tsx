import { useQuery } from '@tanstack/react-query'
import { useState, type Dispatch, type SetStateAction } from 'react'
import inventory from '../../docs/lab/inventory.json'
import { api, errorText, fileUrl, uploadFile, type Artifact } from './api'
import { MaskEditor } from './MaskEditor'
import { TopBar } from './Shell'
import { Icon } from './ui/icons'
import { useMounted } from './useMounted'
import './ui/freefield.css'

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
/** Which inputs sit in the inspector's output board and in the tuning fold, as the mockup groups them. */
const OUTPUT = new Set(['aspect', 'resolution', 'megapixels', 'width', 'height'])
const TUNING = new Set(['steps', 'seed', 'guidance', 'cfg', 'shift', 'sampler', 'scheduler', 'preset'])
const LOOK = 'look'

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
  const [query, setQuery] = useState('')
  const needle = query.trim().toLowerCase()
  const listed = Object.entries(groupIds).flatMap(([group, ids]) => {
    const members = (ids as string[]).map(id => entries.find(a => a.id === id)).filter(a => a?.owner === entry.owner && (!needle || a.name.toLowerCase().includes(needle)))
    return members.length > 0 ? [{ group, members: members as Entry[] }] : []
  })
  return (
    <>
      <TopBar title="Freefield">
        <div className="workflow-select" id="catalogueWorkflow" title="워크플로 선택">
          <Icon name="flow" />
          <select aria-label="워크플로" value={entry.id} onChange={e => choose(e.target.value)}>
            {Object.entries(groupIds).map(([group, ids]) => {
              const members = (ids as string[]).map(id => entries.find(a => a.id === id)).filter(a => a?.owner === entry.owner)
              return members.length > 0 && (
                <optgroup key={group} label={groups[group]}>
                  {members.map(a => <option key={a!.id} value={a!.id}>{a!.name}</option>)}
                </optgroup>
              )
            })}
          </select>
        </div>
      </TopBar>
      <aside id="browserDock" className="sidebar">
        <nav aria-label="Freefield 카탈로그" id="browser">
          <div className="browser-head">
            <div className="category" id="categoryPicker">
              <Icon name="folders" />
              <select aria-label="분야" id="category" value={entry.owner} onChange={e => choose(entries.find(a => a.owner === e.target.value)!.id)}>
                {Object.entries(owners).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </select>
            </div>
            <div className="searchbox">
              <Icon name="search" />
              <input id="search" type="search" placeholder="워크플로 검색" aria-label="워크플로 검색" autoComplete="off"
                value={query} onChange={e => setQuery(e.target.value)} />
            </div>
          </div>
          <div className="catalogue scroll" id="catalogue">
            {listed.map(({ group, members }) => (
              <details key={group} open>
                <summary>{groups[group]}</summary>
                {members.map(a => (
                  <button key={a.id} type="button" className="navrow" aria-current={a.id === entry.id}
                    onClick={() => choose(a.id)}>
                    <span>{a.name}</span>
                    {a.status === 'draft' && <span className="badge">초안</span>}
                  </button>
                ))}
              </details>
            ))}
            {listed.length === 0 && <p className="note">맞는 워크플로 없음</p>}
          </div>
        </nav>
      </aside>
      <Workflow key={workflow.id} entry={workflow} {...props} />
    </>
  )
}

function Workflow({ entry, draft, setDraft, pipelines, missing, onModels, onOpen }: Props & { entry: Entry }) {
  const mounted = useMounted()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [paint, setPaint] = useState<Control>()
  const [models, setModels] = useState(false)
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

  const field = (c: Control) => {
    const value = values[c.id]
    const set = (v: unknown) => patch(c.id, v)
    const label = labels[c.id] ?? c.label
    const options = c.options ?? []
    return (
      <div key={c.id} className={`field ff-${c.id}`}>
        <label className="label" htmlFor={'ff-' + c.id}>{label}</label>
        {c.multiple ? (
          <div id={'ff-' + c.id} role="group" aria-label={label} className="chips">
            {options.map(o => {
              const selected: unknown[] = Array.isArray(value) ? value : []
              const at = selected.indexOf(o.value)
              return (
                <button type="button" className="outline" key={String(o.value)} aria-pressed={at >= 0}
                  disabled={at < 0 && selected.length >= (c.multiple!.max ?? Infinity)}
                  onClick={() => set(at < 0 ? [...selected, o.value] : selected.filter(v => v !== o.value))}>
                  {at >= 0 && (at + 1) + '. '}{o.label}
                </button>
              )
            })}
          </div>
        ) : c.type === 'select' ? (
          <select id={'ff-' + c.id} value={String(value ?? '')} onChange={e => set(options[e.target.selectedIndex].value)}>
            {options.map(o => <option value={String(o.value)} key={String(o.value)}>{o.label}</option>)}
          </select>
        ) : c.type === 'toggle' ? (
          <label className="check">
            <input id={'ff-' + c.id} type="checkbox" checked={value === true} onChange={e => set(e.target.checked)} />
            <span>{label}</span>
          </label>
        ) : c.type === 'textarea' ? (
          <textarea id={'ff-' + c.id} required={c.required} value={String(value ?? '')} onChange={e => set(e.target.value)} />
        ) : ['image', 'audio', 'video'].includes(c.type) ? (
          <>
            <input id={'ff-' + c.id} type="number" min={1} step={1} placeholder="아티팩트 번호"
              required={c.required} value={typeof value === 'number' ? value : ''} onChange={e => set(e.target.valueAsNumber || undefined)} />
            {c.type !== 'audio' && (
              <input type="file" aria-label={label + ' 업로드'} accept={c.type + '/*'}
                disabled={unavailable} onChange={e => {
                  const file = e.target.files?.[0]
                  if (file) void perform(async () => {
                    if (c.limits?.max_mb && file.size > c.limits.max_mb * 1024 ** 2) throw Error(c.limits.max_mb + ' MB 이하 파일을 선택하세요.')
                    const kind = c.paint ? 'red-mask' : c.type === 'video' ? 'video' : entry.id === 'upscale' ? 'rgba' : 'image'
                    const uploaded = await uploadFile(file, file.name, kind, c.paint ? Number(values[c.paint]) || undefined : undefined)
                    if (mounted.current) set(uploaded.artifact.id)
                  })
                }} />
            )}
            {c.paint && <button type="button" className="outline" disabled={!values[c.paint]} onClick={() => setPaint(c)}>마스크 그리기</button>}
          </>
        ) : c.type === 'text' ? (
          <input id={'ff-' + c.id} required={c.required} value={String(value ?? '')} onChange={e => set(e.target.value)} />
        ) : (
          <input id={'ff-' + c.id} type="number" min={c.min} max={c.max} step={c.step ?? 1} required={c.required}
            value={typeof value === 'number' ? value : ''}
            onChange={e => set(e.target.value === '' ? undefined : e.target.valueAsNumber)} />
        )}
        {c.help && <p className="note">{c.help}</p>}
      </div>
    )
  }

  const look = entry.inputs.find(c => c.id === LOOK)
  const main = entry.inputs.filter(c => c.id !== LOOK && !OUTPUT.has(c.id) && !TUNING.has(c.id))
  const output = entry.inputs.filter(c => OUTPUT.has(c.id))
  const tuning = entry.inputs.filter(c => TUNING.has(c.id))

  return (
    <form id="workform" noValidate onSubmit={e => { e.preventDefault(); void perform(submit) }}>
      <div id="mobileScroll">
        <section className="editor scroll" id="editor" aria-labelledby="workflowTitle">
          <div className="task-head">
            <div className="category phone-only" id="categoryPickerPhone">
              <Icon name="folders" />
              <select aria-label="분야" value={entry.owner} onChange={e => setDraft({ id: entries.find(a => a.owner === e.target.value)!.id, values: {} })}>
                {Object.entries(owners).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </select>
            </div>
            <div className="task-heading" id="workflowLine" role="group" aria-label="분야와 워크플로 선택">
              <h2 id="workflowTitle">{entry.name}{entry.status === 'draft' && <span className="badge">초안</span>}</h2>
              {entry.modes?.map(id => (
                <button key={id} type="button" className="outline" disabled={id === entry.id} onClick={() => setDraft({ id, values: {} })}>
                  {entries.find(e => e.id === id)?.name}
                </button>
              ))}
              {entry.prerequisite_image?.workflow && (
                <button type="button" className="outline" onClick={() => {
                  const target = entry.prerequisite_image!.workflow!
                  setDraft({ id: target.id, values: Object.fromEntries(target.inputs
                    .filter(c => c.id in draft.values).map(c => [c.id, draft.values[c.id]])) })
                }}>{entries.find(e => e.id === entry.prerequisite_image!.workflow!.id)?.name ? '준비 이미지 만들기' : '준비 이미지 만들기'}</button>
              )}
            </div>
            {entry.summary && (
              <details className="description" id="description">
                <summary><span>{entry.summary}</span><Icon name="chevron" /></summary>
              </details>
            )}
          </div>
          <fieldset disabled={busy} className="task-body">
            <div id="mainInputs">
              {main.map(field)}
            </div>
            {look && (
              <section id="lookArea" className="look-area">
                <div className="section-head">
                  <h3><label htmlFor="ff-look">사진 스타일</label></h3>
                </div>
                <div className="look-native">
                  <select id="ff-look" aria-label="사진 스타일" value={String(values[LOOK] ?? '')}
                    onChange={e => {
                      const options = look.options ?? []
                      patch(LOOK, options[e.target.selectedIndex]?.value ?? e.target.value)
                    }}>
                    {(look.options ?? []).map(o => <option key={String(o.value)} value={String(o.value)}>{o.label}</option>)}
                  </select>
                </div>
                {look.help && <p className="helptext note">{look.help}</p>}
              </section>
            )}
          </fieldset>
          <section id="result" hidden={artifacts.data === undefined}>
            <h3>결과</h3>
            {artifacts.data?.map(a => (
              <button key={a.id} type="button" className="outline" onClick={() => onOpen(a)}>
                <img src={fileUrl(a.id!)} className="result-thumb" alt={entry.name + ' 결과 #' + a.id} />
                결과 열기 #{a.id}
              </button>
            ))}
          </section>
        </section>
        <aside className="inspector scroll" aria-labelledby="outputHeading">
          <section className="output-board" aria-labelledby="outputHeading">
            <div className="section-head">
              <Icon name="image-settings" />
              <h3 id="outputHeading"><span className="desktop-only">출력 설정</span><span className="phone-only">출력 크기</span></h3>
            </div>
            <div id="outputInputs">{output.map(field)}</div>
          </section>
          {tuning.length > 0 && (
            <details className="tuning" id="tuning" open>
              <summary><Icon name="sliders" /><span className="tuning-label">세부 설정</span><Icon name="chevron" /></summary>
              <div className="pair">{tuning.map(field)}</div>
            </details>
          )}
          {!!entry.presets?.length && (
            <div className="field">
              <label className="label" htmlFor="ff-preset">프리셋</label>
              <select id="ff-preset" value={String(draft.values.preset ?? '')} onChange={e => patch('preset', e.target.value)}>
                <option value="">기본</option>
                {entry.presets.map(p => <option value={p.id} key={p.id}>{p.label}</option>)}
              </select>
            </div>
          )}
        </aside>
      </div>
      <section className="action-area" aria-label="실행 준비">
        <div className="action-inner">
          {entry.models.length > 0 && (
            <>
              <button type="button" id="modelToggle" className="model-toggle" aria-controls="modelList" aria-expanded={models}
                onClick={() => setModels(v => !v)}>
                <Icon name="box" /><span>사용 모델 ({entry.models.length})</span><Icon name="chevron" />
              </button>
              <ul id="modelList" className="model-list" hidden={!models}>
                {entry.models.map(m => <li key={m.file}>{m.file}</li>)}
              </ul>
            </>
          )}
          {unavailable && <p className="requirement" role="status"><Icon name="alert" /><div>{pipelines ? 'Studio 실행 준비 중' : '엔진 확인 중'}</div></p>}
          {missingModel && (
            <button type="button" className="outline recover" aria-label={`모델 관리 · ${missingModel}`} aria-haspopup="dialog" onClick={onModels}>
              <span>모델 관리<span className="separator"> · </span><span className="file">{missingModel}</span></span><Icon name="chevron" />
            </button>
          )}
          {jobId && (
            <div className="job">
              <div className="row between">
                <span role="status">#{jobId} · {job.data?.status ?? '조회 중'} {job.data?.status === 'running' && Math.round(job.data.progress * 100) + '%'}</span>
                {active && (
                  <button type="button" className="outline" disabled={busy} onClick={() => void perform(async () => {
                    const r = await api.DELETE('/jobs/{id}', { params: { path: { id: jobId } } })
                    if (r.error) throw Error(errorText(r.error.detail))
                    await job.refetch()
                  })}>취소</button>
                )}
              </div>
              <div className="progress" role="progressbar" aria-label="실행 진행률" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round((job.data?.progress ?? 0) * 100)}>
                <div style={{ width: `${Math.round((job.data?.progress ?? 0) * 100)}%` }} />
              </div>
            </div>
          )}
          {job.data?.error && <p role="alert" className="invalid">{job.data.error}</p>}
          {(error || job.error || artifacts.error) && <p role="alert" className="invalid">{error || String(job.error ?? artifacts.error)}</p>}
          <button type="submit" className="primary run" disabled={unavailable || !!missingModel || busy || active}>
            <Icon name="play" />실행
          </button>
        </div>
      </section>
      {paint?.paint && (
        <MaskEditor source={Number(values[paint.paint])} mask={Number(values[paint.id]) || undefined}
          onDone={id => { patch(paint.id, id); setPaint(undefined) }} onClose={() => setPaint(undefined)} />
      )}
    </form>
  )
}

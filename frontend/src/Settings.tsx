import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, errorText, inTauri, onEvent, restartBackend, type Setting } from './api'
import { Icon } from './ui/icons'
import { TopBar } from './Shell'
import './ui/settings.css'

const settingsQuery = {
  queryKey: ['settings'],
  queryFn: async () => (await api.GET('/settings')).data!,
}

/** Short Korean names for the environment variables the screen reads; anything new falls back to
 *  its variable name. */
const LABEL: Record<string, string> = {
  STUDIO_VAE_TILING: 'VAE 타일링',
  STUDIO_COMPILE: '트랜스포머 컴파일',
  STUDIO_SAGE: 'SageAttention',
  STUDIO_STEP_CACHE: '단계 캐시',
  STUDIO_ANIMA_INT8: 'Anima INT8',
  STUDIO_SNAPREF_VERSION: 'SnapRef 버전',
  STUDIO_RAM_BUDGET_GB: '시스템 RAM 한도',
  STUDIO_GEMINI_MODEL: 'Gemini 모델',
  STUDIO_LOCAL_MODEL: '로컬 모델',
  STUDIO_LOCAL_CONTEXT: '컨텍스트 크기',
  STUDIO_TRANSLATE_PROVIDER: '한국어 번역 서비스',
  GEMINI_API_KEY: 'Gemini API 키',
  DEEPSEEK_API_KEY: 'DeepSeek API 키',
  TYPESAFE_API_KEY: 'TypeSafe API 키',
  STUDIO_LOCAL_LLM_URL: 'Ollama 주소',
  STUDIO_MICA_PORT: 'Mica 포트',
  HTTPS_PROXY: 'HTTPS 프록시',
  GELBOORU_API_KEY: 'Gelbooru API 키',
  GELBOORU_USER_ID: 'Gelbooru 사용자 번호',
  CIVITAI_TOKEN: 'Civitai 토큰',
  STUDIO_DATA_DIR: '데이터 폴더',
  STUDIO_H3_MEMTRACE: 'H3 메모리 추적',
}

/** One line saying what the setting does; the backend's own help sits behind the info button. */
const PURPOSE: Record<string, string> = {
  STUDIO_VAE_TILING: '이미지를 나눠 처리해 메모리 절약',
  STUDIO_COMPILE: '이미지 생성 단계 가속',
  STUDIO_SAGE: '어텐션 연산 가속',
  STUDIO_STEP_CACHE: 'Anima에서 건너뛸 단계의 오차 기준',
  STUDIO_ANIMA_INT8: '생성 속도 향상 및 VRAM 절약',
  STUDIO_SNAPREF_VERSION: 'Anima 참고 이미지 어댑터',
  STUDIO_RAM_BUDGET_GB: '작업 사이에 모델을 보관할 메모리',
  STUDIO_GEMINI_MODEL: '기본 Gemini 모델',
  STUDIO_LOCAL_MODEL: 'Ollama 기본 모델',
  STUDIO_LOCAL_CONTEXT: '칸 대본 요청 한 번에 담을 토큰 수',
  STUDIO_TRANSLATE_PROVIDER: '로컬 모델에 넘길 한국어 아이디어가 선택한 서비스로 전송됩니다.',
  GEMINI_API_KEY: '프롬프트 확장, 대본 작성 및 번역',
  DEEPSEEK_API_KEY: '프롬프트 확장, 대본 작성 및 번역',
  TYPESAFE_API_KEY: 'Jev의 만화 칸 배치 선택',
  STUDIO_LOCAL_LLM_URL: '로컬 언어 모델 연결',
  STUDIO_MICA_PORT: '만화 칸 배치용 로컬 도우미 연결',
  HTTPS_PROXY: '태그 사전과 Gemini, DeepSeek 요청',
  GELBOORU_API_KEY: '태그 사전 가져오기',
  GELBOORU_USER_ID: '태그 사전 가져오기',
  CIVITAI_TOKEN: 'Anima 변환 및 Wan 모델 다운로드',
  STUDIO_DATA_DIR: '모델, 결과물 및 studio.db 위치',
  STUDIO_H3_MEMTRACE: 'CUDA 메모리 스냅숏 저장 파일',
}

/** The groups the tuned settings are read in, and the headings of the once-per-install fold. */
const GROUPS: { id: string; title: string; icon: string; names: string[] }[] = [
  { id: 'generation', title: '이미지 처리', icon: 'image-settings', names: ['STUDIO_VAE_TILING', 'STUDIO_COMPILE', 'STUDIO_SAGE', 'STUDIO_STEP_CACHE', 'STUDIO_ANIMA_INT8', 'STUDIO_SNAPREF_VERSION'] },
  { id: 'memory', title: '메모리', icon: 'ram', names: ['STUDIO_RAM_BUDGET_GB'] },
  { id: 'language', title: '언어 모델', icon: 'language', names: ['STUDIO_GEMINI_MODEL', 'STUDIO_LOCAL_MODEL', 'STUDIO_LOCAL_CONTEXT'] },
  { id: 'translation', title: '번역', icon: 'translate', names: ['STUDIO_TRANSLATE_PROVIDER'] },
]

const INSTALL_GROUPS: { id: string; title: string; names: string[] }[] = [
  { id: 'credentials', title: '서비스 인증', names: ['GEMINI_API_KEY', 'DEEPSEEK_API_KEY', 'TYPESAFE_API_KEY'] },
  { id: 'connection', title: '연결 및 프록시', names: ['STUDIO_LOCAL_LLM_URL', 'STUDIO_MICA_PORT', 'HTTPS_PROXY'] },
  { id: 'downloads', title: '태그 및 모델 다운로드', names: ['GELBOORU_API_KEY', 'GELBOORU_USER_ID', 'CIVITAI_TOKEN'] },
  { id: 'diagnostics', title: '데이터 및 진단', names: ['STUDIO_DATA_DIR', 'STUDIO_H3_MEMTRACE'] },
]

// Names set once and left alone beyond what their kind says (keys, paths, addresses).
const ONCE = new Set(['STUDIO_MICA_PORT', 'GELBOORU_USER_ID'])
const once = (s: Setting) => !s.editable || ['secret', 'path', 'file', 'url'].includes(s.kind) || ONCE.has(s.name)

/** Everything the backend reads from its env file. A change is written at once and applies when
 *  the backend starts again; keys are write-only. */
export function Settings() {
  const { data: rows = [] } = useQuery(settingsQuery)
  const qc = useQueryClient()
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [restart, setRestart] = useState<{ busy: boolean; error: string | null }>({ busy: false, error: null })
  const [showIds, setShowIds] = useState(false)
  const [openHelp, setOpenHelp] = useState<Record<string, boolean>>({})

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
  const row = (s: Setting) => (
    <Row
      key={s.name}
      setting={s}
      error={errors[s.name]}
      open={!!openHelp[s.name]}
      onHelp={() => setOpenHelp((o) => ({ ...o, [s.name]: !o[s.name] }))}
      onSave={(v) => void save(s.name, v)}
    />
  )
  const tuned = rows.filter((s) => !once(s))
  const installed = rows.filter(once)
  const groupOf = <T extends { names: string[] }>(defs: readonly T[], list: Setting[]) => defs.map((g) => ({
    ...g,
    rows: g.names.map((n) => list.find((s) => s.name === n)).filter((s): s is Setting => !!s),
  })).filter((g) => g.rows.length > 0)
  const named = new Set([...GROUPS, ...INSTALL_GROUPS].flatMap((g) => g.names))
  const other = (list: Setting[]) => list.filter((s) => !named.has(s.name))
  const tunedGroups = groupOf(GROUPS, tuned)
  const extraTuned = other(tuned)
  const installGroups = groupOf(INSTALL_GROUPS, installed)
  const extraInstalled = other(installed)

  const identifiers = (
    <label className="check">
      <input type="checkbox" checked={showIds} onChange={(e) => setShowIds(e.target.checked)} />
      환경 변수 표시
    </label>
  )

  return (
    <>
      <TopBar title="설정">
        <span className="pc-only" style={{ marginLeft: 'auto' }}>{identifiers}</span>
      </TopBar>
      <div className={`settings-scroll${showIds ? ' show-ids' : ''}`} id="settings-scroll">
        <div className="page-title phone-only">
          <h1>설정</h1>
          {identifiers}
        </div>
        {pending > 0 || restart.error
          ? (
              <div className="pending-bar" role="status">
                <Icon name="restart" />
                <p>바뀐 설정 {pending}개 · 백엔드를 다시 시작해야 적용</p>
                {inTauri && (
                  <button type="button" className="secondary" disabled={pending === 0 || restart.busy} onClick={() => void doRestart()}>
                    {restart.busy ? '다시 시작하는 중…' : '백엔드 다시 시작'}
                  </button>
                )}
                {restart.error && <p className="invalid">{restart.error}</p>}
              </div>
            )
          : null}
        <div className={`score${showIds ? ' show-ids' : ''}`}>
          {tunedGroups.map((g) => (
            <section className="group" key={g.id} aria-labelledby={`${g.id}-heading`}>
              <div className="group-heading">
                <span className="group-icon"><Icon name={g.icon} /></span>
                <h2 id={`${g.id}-heading`}>{g.title}</h2>
              </div>
              <div className="staff card" id={g.id}>{g.rows.map(row)}</div>
            </section>
          ))}
          {extraTuned.length > 0 && (
            <section className="group" aria-labelledby="other-heading">
              <div className="group-heading">
                <span className="group-icon"><Icon name="sliders" /></span>
                <h2 id="other-heading">그 외</h2>
              </div>
              <div className="staff card">{extraTuned.map(row)}</div>
            </section>
          )}
          <section className="group" aria-labelledby="installation-heading">
            <div className="group-heading">
              <span className="group-icon"><Icon name="install" /></span>
              <h2 id="installation-heading">설치 및 유지 관리</h2>
            </div>
            <details className="staff card install" id="installation">
              <summary id="installation-opener">
                <Icon name="sliders" />
                <span>설치할 때 한 번 · {installed.length}개</span>
                <Icon name="down" className="chev" />
              </summary>
              <div className="install-body">
                {installGroups.map((g) => (
                  <div key={g.id}>
                    <h3 className="subheading">{g.title}</h3>
                    <div id={g.id}>{g.rows.map(row)}</div>
                  </div>
                ))}
                {extraInstalled.length > 0 && (
                  <div>
                    <h3 className="subheading">그 외</h3>
                    <div>{extraInstalled.map(row)}</div>
                  </div>
                )}
                <Backfill />
              </div>
            </details>
          </section>
        </div>
      </div>
    </>
  )
}

const LONG = new Set(['STUDIO_GEMINI_MODEL', 'STUDIO_LOCAL_MODEL', 'STUDIO_TRANSLATE_PROVIDER', 'GEMINI_API_KEY', 'DEEPSEEK_API_KEY', 'TYPESAFE_API_KEY', 'STUDIO_LOCAL_LLM_URL', 'HTTPS_PROXY', 'GELBOORU_API_KEY', 'CIVITAI_TOKEN', 'STUDIO_DATA_DIR', 'STUDIO_H3_MEMTRACE'])
const MODEL = new Set(['STUDIO_LOCAL_MODEL'])
const RESTART = new Set(['STUDIO_SNAPREF_VERSION'])

function Row({ setting: s, error, open, onHelp, onSave }: {
  setting: Setting
  error?: string
  open: boolean
  onHelp: () => void
  onSave: (v: string | boolean | null) => void
}) {
  const env = s.source === 'environment'
  const label = LABEL[s.name] ?? s.name
  const purpose = PURPOSE[s.name] ?? s.help
  const helpId = `${s.name}-help`
  const classes = `setting${LONG.has(s.name) ? ' long' : ''}${MODEL.has(s.name) ? ' model-row' : ''}${env ? ' environment' : ''}`
  return (
    <div className={classes}>
      <div className="name">
        {s.editable ? <label htmlFor={s.name}>{label}</label> : <span className="readonly-name">{label}</span>}
        <button
          type="button"
          className="icon help"
          aria-controls={helpId}
          aria-expanded={open}
          aria-label={`${label} 설명`}
          title={s.name}
          onClick={onHelp}
        >
          <Icon name="info" />
        </button>
        <code className="identifier">{s.name}</code>
      </div>
      <p className="purpose" id={`${s.name}-purpose`}>
        {purpose}
        {RESTART.has(s.name) && <span className="requirement"><Icon name="restart" />재시작 필요</span>}
      </p>
      <div className="value">{control(s, onSave)}</div>
      <div className="explanation" id={helpId} hidden={!open}>
        <code>{s.name}</code>
        {env && <p>환경 변수로 정해져 있어 여기서 바꿔도 적용되지 않음</p>}
        <p>{s.help}</p>
      </div>
      {error && <p className="invalid" id={`${s.name}-error`} role="alert">{error}</p>}
      {s.pending && !env && (
        <div className="pending-note" id={`${s.name}-pending`}>
          <Icon name="restart" />
          <span>다시 시작하면 적용{s.kind !== 'secret' && ` · 지금: ${s.running ? valueText(s, s.running) : `기본 (${valueText(s, s.default) || '없음'})`}`}</span>
        </div>
      )}
    </div>
  )
}

/** A value as the screen says it: on/off for a switch, a model tag without its hf.co/owner/ path. */
function valueText(s: Setting, v: string) {
  if (s.kind === 'bool') return v === '1' ? '켜짐' : '꺼짐'
  return s.kind === 'choice' ? v.split('/').pop()! : v
}

function control(s: Setting, onSave: (v: string | boolean | null) => void) {
  if (!s.editable) {
    return (
      <div className="readonly" id={s.name}>
        <Icon name="lock" />{s.value ?? s.running ?? s.default}
      </div>
    )
  }
  if (s.kind === 'bool' || s.kind === 'choice') {
    const choices = s.kind === 'bool' ? ['1', '0'] : s.choices
    const env = s.source === 'environment'
    const shown = s.value ?? s.default
    const write = (v: string | null) => onSave(s.kind === 'bool' && v !== null ? v === '1' : v)
    return (
      <>
        {env && (
          <span className="override" id={`${s.name}-override`}><Icon name="lock" />환경 변수로 고정</span>
        )}
        <div className={`select${env ? ' locked' : ''}${LONG.has(s.name) ? ' wide' : ''}${MODEL.has(s.name) ? ' model-field' : ''}`}>
          <select
            id={s.name}
            value={s.value ?? ''}
            title={shown}
            disabled={env}
            aria-describedby={`${s.name}-purpose${env ? ` ${s.name}-override` : ''}`}
            onChange={(e) => write(e.target.value === '' && s.kind === 'bool' ? null : e.target.value || null)}
          >
            <option value="">기본 ({valueText(s, s.default)})</option>
            {choices.map((c) => <option key={c} value={c} title={c}>{valueText(s, c)}</option>)}
          </select>
          {env && <Icon name="lock" />}
        </div>
        {MODEL.has(s.name) && <span className="full-model" id={`${s.name}-full`}>{valueText(s, shown)}</span>}
      </>
    )
  }
  if (s.kind === 'secret') return <Secret setting={s} onSave={onSave} />
  return <TextSetting key={s.value ?? ''} setting={s} onSave={onSave} />
}

const NUMBER = new Set(['int', 'float', 'threshold'])
const UNIT: Record<string, string> = { STUDIO_RAM_BUDGET_GB: 'GiB', STUDIO_LOCAL_CONTEXT: '토큰' }

/** Saved on Enter or leaving the field; blank goes back to the default. */
function TextSetting({ setting: s, onSave }: { setting: Setting; onSave: (v: string | null) => void }) {
  const [text, setText] = useState(s.value ?? '')
  const commit = () => { if (text.trim() !== (s.value ?? '')) onSave(text.trim() || null) }
  const numeric = NUMBER.has(s.kind)
  const field = (
    <input
      id={s.name}
      value={text}
      placeholder={s.default || '없음'}
      spellCheck={false}
      inputMode={numeric ? (s.kind === 'int' ? 'numeric' : 'decimal') : undefined}
      aria-describedby={`${s.name}-purpose ${s.name}-error${UNIT[s.name] ? ` ${s.name}-unit` : ''}`}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }}
    />
  )
  if (numeric) {
    return (
      <>
        <div className="numeric">{field}</div>
        {UNIT[s.name] && <span className="unit" id={`${s.name}-unit`}>{UNIT[s.name]}</span>}
      </>
    )
  }
  return field
}

/** Write-only: the field is always empty, and only "set" comes back. */
function Secret({ setting: s, onSave }: { setting: Setting; onSave: (v: string | null) => void }) {
  const [text, setText] = useState('')
  const save = () => { if (text.trim()) { onSave(text.trim()); setText('') } }
  const clearable = s.set && s.source === 'file'
  return (
    <div className="secret">
      <input
        id={s.name}
        type="password"
        autoComplete="off"
        spellCheck={false}
        value={text}
        placeholder={s.set ? '저장됨 · 입력하면 바뀜' : '없음'}
        aria-describedby={`${s.name}-purpose`}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') save() }}
      />
      <button type="button" className="primary" hidden={!text.trim()} onClick={save}>저장</button>
      <button type="button" className="secondary" hidden={!!text.trim() || !clearable} onClick={() => onSave(null)}>지우기</button>
    </div>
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
    <section className="maintenance" aria-labelledby="tags-heading">
      <h3 id="tags-heading">예전 그림과 영상에 태그 달기</h3>
      {active
        ? <button type="button" className="secondary" onClick={() => void api.DELETE('/jobs/{id}', { params: { path: { id: job.id } } })}>취소</button>
        : (
            <>
              <button type="button" className="primary" onClick={() => void start(false)}>태그 없는 것만</button>
              <button type="button" className="secondary" title="지금 태거로 모든 태그를 바꿔 단다" onClick={() => void start(true)}>모두 다시</button>
            </>
          )}
      <p role="status">
        {job && <>#{job.id} {job.status === 'running' ? `${Math.round(job.progress * 100)}%` : (STATUS[job.status] ?? job.status)}</>}
      </p>
      {error && <p className="invalid" role="alert">{error}</p>}
    </section>
  )
}

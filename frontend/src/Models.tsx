import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Fragment, useRef, useState } from 'react'
import { api, errorText, modelsQuery, type ModelInfo } from './api'
import type { components } from './api/schema'
import { TopBar } from './Shell'
import { Icon } from './ui/icons'
import './ui/models.css'

/** The model families the catalogue groups by, in the order the index beside the list shows them. */
const FAMILIES: { id: string; label: string; icon: string }[] = [
  { id: 'image', label: '그림', icon: 'gallery' },
  { id: 'control', label: '제어', icon: 'controls' },
  { id: 'video', label: '영상', icon: 'video' },
  { id: 'upscale', label: '업스케일', icon: 'upscale' },
  { id: 'llm', label: '프롬프트 확장', icon: 'prompt' },
]
const FAMILY = Object.fromEntries(FAMILIES.map((f) => [f.id, f]))
const RESIDENCY: Record<string, string> = { gpu: 'GPU에 올라감', ram: 'RAM에 있음', disk: '안 올라감' }
/** What a pipeline is called where the user starts it; several pipelines share one name. */
const USE: Record<string, string> = {
  'panorama.edit': '파노라마 수정',
  't2i.anima': '텍스트→그림', 't2i.moss': '텍스트→그림 (MOSS)', 'i2i.anima': '다시 그리기', 'inpaint.anima': '부분 다시 그리기',
  'detail.face': '얼굴 다듬기', 't2v.anima_wan': '텍스트→영상', 'i2v.wan22': '움직이기', 'comic.render': '만화',
  't2v.anima_h3': '텍스트→영상 (H3)', 't2va.h3': '텍스트→영상 (H3)', 'ref2va.h3': '텍스트→영상 (H3)', 'i2va.h3': '움직이기 (H3)',
  'fl2va.h3': '움직이기 (H3)', 'upscale.seedvr2': '업스케일', 'sam.mask': '클릭 마스크', 'tags.backfill': '태그 달기',
}
const uses = (pipelines: string[]) => [...new Set(pipelines.map((p) => USE[p] ?? p))].join(', ')

function fileSize(bytes: number) {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GiB`
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MiB`
  return bytes >= 1024 ? `${(bytes / 1024).toFixed(1)} KiB` : `${bytes} B`
}

type Transfer = components['schemas']['ModelDownloadState']
const activeDownload = (s: string) => ['downloading', 'validating', 'cancelling'].includes(s)

/** Every model the program uses: present or not, where, how big, and what is loaded now. */
export function Models() {
  const { data: models = [] } = useQuery({ ...modelsQuery, refetchInterval: 5000 })
  const transfers = useQuery({
    queryKey: ['model-downloads'],
    queryFn: async () => (await api.GET('/models/downloads')).data ?? {},
    refetchInterval: q => Object.values(q.state.data ?? {}).some(d => activeDownload(d.status)) ? 750 : 5000,
  })
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [category, setCategory] = useState('all')
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('all')
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const families = useRef<HTMLDialogElement>(null)
  const copyDialog = useRef<HTMLDialogElement>(null)
  const [fallback, setFallback] = useState('')
  const [copied, setCopied] = useState<string | null>(null)
  const [announce, setAnnounce] = useState('')

  const stateOf = (m: ModelInfo) => (m.present ? 'ready' : activeDownload(transfers.data?.[m.name]?.status ?? '') ? 'pending' : 'missing')

  async function download(name: string, cancel: boolean) {
    setError(null)
    const params = { params: { path: { name } } }
    const res = cancel ? await api.DELETE('/models/{name}/download', params) : await api.POST('/models/{name}/download', params)
    if (res.error) setError(errorText(res.error.detail))
    await qc.invalidateQueries({ queryKey: ['model-downloads'] })
  }
  async function unload(name: string) {
    setError(null)
    const { error: err } = await api.POST('/models/{name}/unload', { params: { path: { name } } })
    if (err) setError(`${name}: ${errorText((err as { detail?: unknown }).detail)}`)
    qc.invalidateQueries({ queryKey: modelsQuery.queryKey })
  }
  async function copy(name: string, command: string) {
    try {
      await navigator.clipboard.writeText(command)
      setCopied(name)
      setAnnounce('복사됨')
      setTimeout(() => setCopied((c) => (c === name ? null : c)), 1500)
    } catch {
      setFallback(command)
      copyDialog.current?.showModal()
    }
  }

  const matches = (m: ModelInfo) =>
    (category === 'all' || m.family === category)
    && (status === 'all' || stateOf(m) === status)
    && (!query.trim() || `${m.title} ${m.name} ${m.files.map((f) => f.path).join(' ')}`.toLowerCase().includes(query.trim().toLowerCase()))
  const filtered = models.filter(matches)
  const family = FAMILY[category]
  const counts = (id: string) => (id === 'all' ? models.length : models.filter((m) => m.family === id).length)
  const pick = (id: string) => {
    setCategory(id)
    families.current?.close()
  }

  const categories = (
    <>
      <button type="button" className="ghost all-categories" data-family="all" aria-pressed={category === 'all'} onClick={() => pick('all')}>
        <Icon name="folders" /><span>전체</span><span className="total">{counts('all')}</span>
      </button>
      {FAMILIES.map((f) => (
        <button key={f.id} type="button" className="ghost" data-family={f.id} aria-pressed={category === f.id} onClick={() => pick(f.id)}>
          <Icon name={f.icon} /><span>{f.label}</span><span className="total">{counts(f.id)}</span>
        </button>
      ))}
    </>
  )

  return (
    <>
      <TopBar>
        <div className="directory-title pc-only">
          <h2 id="current-title">{category === 'all' ? '전체 모델' : family?.label}</h2>
          <span className="results-count" id="result-count">{filtered.length}</span>
        </div>
        <span className="mobile-name phone-only">모델</span>
      </TopBar>
      <aside className="index" aria-label="모델 분류">
        <h1>모델 관리</h1>
        <div className="engraving" aria-hidden="true">
          <svg viewBox="0 0 274 208">
            <defs>
              <pattern id="dots" width="12" height="12" patternUnits="userSpaceOnUse">
                <circle cx="1" cy="1" r=".65" fill="#858585" stroke="none" opacity=".48" />
              </pattern>
              <clipPath id="topplate"><path d="M33 66 137 14 241 66 137 118Z" /></clipPath>
              <linearGradient id="sidePlate" x1="0" y1="0" x2="1" y2="1">
                <stop stopColor="#262626" /><stop offset="1" stopColor="#171717" />
              </linearGradient>
            </defs>
            <rect x="4" y="4" width="266" height="200" fill="url(#dots)" stroke="none" />
            <g className="registration"><path d="M5 12h14M12 5v14M255 12h14m-7-7v14M5 196h14m-7-7v14m243-7h14m-7-7v14" /></g>
            <g className="guide"><path d="M137 3v201M20 66h234M33 66v73M241 66v73M137 118v73" /></g>
            <path className="plate" d="m33 136 104-52 104 52-104 52z" />
            <path className="edge" d="m33 136 0 6 104 52 104-52v-6M137 188v6" />
            <path className="plate" d="m33 113 104-52 104 52-104 52z" />
            <path className="edge" d="m33 113 0 6 104 52 104-52v-6M137 165v6" />
            <path className="plate" d="m33 90 104-52 104 52-104 52z" />
            <path className="edge" d="m33 90 0 6 104 52 104-52v-6M137 142v6" />
            <path fill="url(#sidePlate)" stroke="#a1a1a1" d="M33 66v6l104 52 104-52v-6l-104 52z" />
            <path className="front" d="M33 66 137 14 241 66 137 118Z" />
            <path stroke="#fafafa" strokeWidth="1.2" d="M33 66 137 14 241 66 137 118Z" />
            <path className="registration" d="M137 118v6M34 141l-5 3M240 141l5 3" />
            <g clipPath="url(#topplate)" className="mesh">
              {Array.from({ length: 15 }, (_, i) => (
                <Fragment key={i}>
                  <path d={`M${33 + i * 14} 66 137 ${122 + i * 4}`} />
                  <path d={`M${241 - i * 14} 66 137 ${122 + i * 4}`} />
                </Fragment>
              ))}
            </g>
          </svg>
        </div>
        <nav id="index-nav" className="index-nav" aria-label="모델 카테고리">{categories}</nav>
      </aside>
      <section className="directory" aria-label="모델 목록">
        <div className="tools">
          <div className="mobile-title">
            <h1>모델 관리</h1>
            <button type="button" className="phone-category" id="choose-category" aria-haspopup="dialog" aria-controls="families" onClick={() => families.current?.showModal()}>
              <Icon name="folders" />
              <span id="category-name">{category === 'all' ? '전체' : family?.label}</span>
              <Icon name="chevron" className="chev" />
            </button>
          </div>
          <div className="filters">
            <div className="search">
              <Icon name="search" />
              <input
                id="query"
                type="search"
                aria-label="모델 검색"
                placeholder="모델 검색"
                autoComplete="off"
                spellCheck={false}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <button type="button" className="ghost icon clear" id="clear" aria-label="검색어 지우기" hidden={!query} onClick={() => setQuery('')}>
                <Icon name="close" />
              </button>
            </div>
            <label className="select">
              <Icon name="controls" />
              <select id="status" aria-label="설치 상태" value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="all">모든 상태</option>
                <option value="missing">없음</option>
                <option value="ready">설치됨</option>
                <option value="pending">받는 중</option>
              </select>
            </label>
          </div>
        </div>
        <div className="scroll" id="scroll">
          {error && <p role="alert" className="invalid">{error}</p>}
          <div id="listing">
            {FAMILIES.filter((f) => category === 'all' || category === f.id).map((f) => {
              const rows = filtered.filter((m) => m.family === f.id)
              return rows.length === 0 ? null : (
                <section className="category" key={f.id} aria-labelledby={`heading-${f.id}`}>
                  <div className="category-heading">
                    <Icon name={f.icon} /><h2 id={`heading-${f.id}`}>{f.label}</h2><span className="number">{rows.length}</span>
                  </div>
                  <div className="column-labels" aria-hidden="true">
                    <span>모델명</span><span>상태</span><span className="ff-title">Freefield 워크플로</span>
                    <span>파일</span><span>다운로드</span><span></span>
                  </div>
                  <ul className="model-list">
                    {rows.map((m) => (
                      <Row
                        key={m.name}
                        model={m}
                        state={stateOf(m)}
                        transfer={transfers.data?.[m.name]}
                        open={!!expanded[m.name]}
                        copied={copied === m.name}
                        onToggle={() => setExpanded((e) => ({ ...e, [m.name]: !e[m.name] }))}
                        onDownload={(cancel) => void download(m.name, cancel)}
                        onUnload={() => void unload(m.resident!)}
                        onCopy={() => void copy(m.name, m.fetch!)}
                      />
                    ))}
                  </ul>
                </section>
              )
            })}
          </div>
          <div className="empty" id="empty" hidden={filtered.length > 0}>
            <Icon name="search" />
            <h2>검색 결과 없음</h2>
            <button type="button" className="secondary" onClick={() => { setQuery(''); setStatus('all'); setCategory('all') }}>필터 초기화</button>
          </div>
        </div>
        <div className="sr" aria-live="polite">{announce}</div>
      </section>
      <dialog id="families" aria-labelledby="family-heading" ref={families}>
        <div className="dialog-title dialog-head">
          <h2 id="family-heading">모델 분류</h2>
          <button type="button" className="ghost icon" aria-label="분류 닫기" onClick={() => families.current?.close()}><Icon name="close" /></button>
        </div>
        <div id="family-options" className="menu-group">{categories}</div>
      </dialog>
      <dialog id="copy-dialog" aria-labelledby="copy-heading" ref={copyDialog}>
        <div className="dialog-title dialog-head">
          <h2 id="copy-heading">받는 명령</h2>
          <button type="button" className="ghost icon" aria-label="닫기" onClick={() => copyDialog.current?.close()}><Icon name="close" /></button>
        </div>
        <div className="dialog-body">
          <textarea className="copy-fallback" readOnly aria-label="받는 명령" value={fallback} />
          <button
            type="button"
            className="primary"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(fallback)
                copyDialog.current?.close()
                setAnnounce('복사됨')
              } catch { /* the field stays selected for a manual copy */ }
            }}
          >
            <Icon name="copy" />복사
          </button>
        </div>
      </dialog>
    </>
  )
}

const qty = (n: number) => (n ? <><span className="num">{n}</span><span className="unit">개</span></> : <span className="dash">—</span>)

function ModelName({ model: m }: { model: ModelInfo }) {
  if (!m.title.endsWith('.safetensors')) {
    return <>{m.title}{m.name.startsWith('hf.co/') && <span className="badge">Ollama</span>}</>
  }
  const base = m.title.slice(0, -'.safetensors'.length)
  return (
    <>
      {base.split(/([_-])/).map((part, i) => <Fragment key={i}>{part}{/[_-]/.test(part) && <wbr />}</Fragment>)}
      <wbr /><span className="extension">.safetensors</span>
    </>
  )
}

function Row({ model: m, state, transfer, open, copied, onToggle, onDownload, onUnload, onCopy }: {
  model: ModelInfo
  state: string
  transfer?: Transfer
  open: boolean
  copied: boolean
  onToggle: () => void
  onDownload: (cancel: boolean) => void
  onUnload: () => void
  onCopy: () => void
}) {
  const loaded = m.residency === 'gpu' || m.residency === 'ram'
  const progress = transfer?.total ? Math.min(100, Math.round((transfer.downloaded / transfer.total) * 100)) : 0
  const statusText = state === 'ready' ? '설치됨' : state === 'pending' ? (progress >= 100 ? '파일 검증 중' : '받는 중') : '없음'
  const workflows = m.pipelines.filter((p) => p.startsWith('freefield.')).map((p) => p.slice('freefield.'.length))
  const otherUses = uses(m.pipelines.filter((p) => !p.startsWith('freefield.')))
  const printable = m.title.replace(/\.safetensors$/, '')
  const id = printable.replace(/[^\w-]/g, '-')
  return (
    <li className="entry" id={`entry-${id}`}>
      <div className="record">
        <div className="identity"><Icon name="box" /><h3 id={`name-${id}`}><ModelName model={m} /></h3></div>
        <div className={`readiness ${state}`} role="status">
          <span className="dot" aria-hidden="true" /><span className="status-text">{statusText}</span>
        </div>
        <div className="quantity" aria-label={`Freefield 워크플로 ${workflows.length}개`}>{qty(workflows.length)}</div>
        <div className="quantity" aria-label={`파일 ${m.files.length}개`}>{qty(m.files.length)}</div>
        <div className="row-action">
          {state === 'pending' && (
            <button type="button" className="cancel" disabled={transfer?.status === 'cancelling'} onClick={() => onDownload(true)}>
              <Icon name="close" />다운로드 취소
            </button>
          )}
          {state === 'missing' && m.downloadable && (
            <button type="button" onClick={() => onDownload(false)}><Icon name="download" />다운로드</button>
          )}
          {state === 'missing' && !m.downloadable && m.fetch && (
            <button type="button" className="manual" onClick={onToggle}><Icon name="terminal" />받는 명령</button>
          )}
          {loaded && (
            <button type="button" className="secondary" onClick={onUnload}>내리기</button>
          )}
        </div>
        <button
          type="button"
          className="ghost icon detail-toggle"
          aria-label={`${m.title} 상세 정보`}
          title="상세 정보"
          aria-controls={`details-${id}`}
          aria-expanded={open}
          onClick={onToggle}
        >
          <span>상세 정보</span><Icon name="chevron" />
        </button>
      </div>
      <div className="details" id={`details-${id}`} role="region" aria-labelledby={`name-${id}`} hidden={!open}>
        {open && (
          <>
            <div className="command">
              {m.fetch ? (
                <>
                  <div className="detail-label">받는 명령</div>
                  <div className="command-line">
                    <code>{m.fetch}</code>
                    <button type="button" aria-label={`${m.title} 받는 명령 복사`} onClick={onCopy}>
                      <Icon name={copied ? 'check' : 'copy'} />{copied ? '복사됨' : '복사'}
                    </button>
                  </div>
                </>
              ) : <p className="uses">받는 명령 없음</p>}
              {otherUses && <p className="uses"><strong>필요한 곳</strong>　{otherUses}</p>}
              {m.residency && <p className="uses"><strong>지금</strong>　{RESIDENCY[m.residency]}</p>}
              {m.present && m.size > 0 && <p className="uses"><strong>크기</strong>　{fileSize(m.size)}</p>}
              {transfer && (
                <p className="uses" role={transfer.error ? 'alert' : 'status'}>
                  {transfer.error ?? ({ downloading: `받는 중 · ${fileSize(transfer.downloaded)}${transfer.total ? ' / ' + fileSize(transfer.total) : ''}`,
                    validating: '파일 검증 중', cancelling: '취소 중', cancelled: '다운로드 취소됨',
                    ready: '설치 완료', failed: '다운로드 실패', idle: '' })[transfer.status]}
                </p>
              )}
            </div>
            <div className="relationships">
              {workflows.length > 0 && (
                <details data-part="flows">
                  <summary><Icon name="flow" /><span>Freefield 워크플로 {workflows.length}개</span><Icon name="chevron" className="chev" /></summary>
                  <div className="workflows">{workflows.map((w) => <span className="workflow" key={w}>{w}</span>)}</div>
                </details>
              )}
              {m.files.length > 0 && (
                <details data-part="files">
                  <summary><Icon name="file" /><span>파일 {m.files.length}개</span><Icon name="chevron" className="chev" /></summary>
                  <ul className="file-list">
                    {m.files.map((f) => (
                      <li key={f.path}>
                        <code>{f.path}</code>
                        <span className="file-state">{f.present ? fileSize(f.size) : f.size > 0 ? `검증 실패 · ${fileSize(f.size)}` : '없음'}</span>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </div>
          </>
        )}
      </div>
      {state === 'pending' && (
        <div className="progress" role="progressbar" aria-label="다운로드" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}>
          <i style={{ width: `${progress}%` }} />
        </div>
      )}
    </li>
  )
}

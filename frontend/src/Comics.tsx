import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, errorText } from './api'
import type { components } from './api/schema'
import { MAX_PAGES } from './comic/doc'
import { EpisodeEditor } from './comic/EpisodeEditor'
import { ImportEpisode } from './comic/ExportPanel'
import { LayoutPicker, type Filters } from './comic/LayoutPicker'
import { Locations } from './comic/Locations'
import { PoseLibrary } from './comic/PoseLibrary'
import { Icon } from './ui/icons'
import './ui/comics.css'

type Summary = components['schemas']['EpisodeSummary']

const episodesQuery = { queryKey: ['comics'], queryFn: async () => (await api.GET('/comics')).data! }
const detail = (e: unknown) => errorText((e as { detail?: unknown } | undefined)?.detail)

const AREAS = [
  { id: 'episodes', label: '에피소드', icon: 'comic' },
  { id: 'locations', label: '장소', icon: 'panorama' },
  { id: 'layouts', label: '레이아웃', icon: 'grid' },
  { id: 'poses', label: '포즈 라이브러리', icon: 'pose' },
] as const

/** Episodes, newest first, one opening in the editor, and a layered package imported as a new one
 *  (phase 22); or the inputs a creator curates: the location sheets their scenes use, the layout
 *  library and the pose library (phase 16). The layout chooser comparison and the pose benchmark
 *  are developer-mode screens. */
export function Comics({ onScreen }: { onScreen?: (screen: 'comics' | 'comic-editor') => void } = {}) {
  const { data: episodes = [], isSuccess } = useQuery(episodesQuery)
  const qc = useQueryClient()
  const [open, setOpen] = useState<string | null>(null)
  const [imported, setImported] = useState<{ id: string; warnings: string[] } | null>(null)
  const [tab, setTab] = useState<'episodes' | 'locations' | 'layouts' | 'poses'>('episodes')
  const [filters, setFilters] = useState<Filters>({ count: null, shape: null, order: null })
  // The editor is its own screen inside the workspace; the shell's screen key follows it.
  useEffect(() => { onScreen?.(open ? 'comic-editor' : 'comics') }, [open, onScreen])
  useEffect(() => () => onScreen?.('comics'), [onScreen])
  if (open) return <EpisodeEditor key={open} id={open} onBack={() => setOpen(null)} />
  const area = AREAS.find((a) => a.id === tab)!
  return (
    <>
      <aside className="comic-rail" aria-label="만화">
        <div role="group" aria-label="만화" className="work-areas">
          {AREAS.map((a) => (
            <button key={a.id} type="button" aria-pressed={tab === a.id} data-area={a.label} onClick={() => setTab(a.id)}>
              <Icon name={a.icon} aria-hidden="true" />{a.label}
            </button>
          ))}
        </div>
      </aside>
      <section className="board" aria-labelledby="episode-title">
        <div className="board-head">
          <div className="heading">
            <h1 id="episode-title">{area.label}</h1>
            {tab === 'episodes' && <span className="total badge mono" id="count" aria-label={`에피소드 ${episodes.length}개`}>{episodes.length}</span>}
          </div>
          {tab === 'episodes' && (
            <div className="actions">
              <ImportEpisode onImported={(episodeId, warnings) => {
                void qc.invalidateQueries({ queryKey: episodesQuery.queryKey })
                setImported({ id: episodeId, warnings })
              }} />
              <NewEpisode onCreated={setOpen} />
            </div>
          )}
        </div>
        <div className="scroll-list">
          {tab === 'locations' ? <Locations />
            : tab === 'poses' ? <PoseLibrary />
              : tab === 'layouts' ? <LayoutPicker filters={filters} onFilters={setFilters} />
                : (
                    <>
                      {imported && (
                        <div className="import-state card" role="status">
                          <Icon name="upload" aria-hidden="true" />
                          <span>새 에피소드로 가져옴{imported.warnings.length > 0 && ` · ${imported.warnings.join(' · ')}`}</span>
                          <button type="button" className="ghost" onClick={() => { setImported(null); setOpen(imported.id) }}>열기</button>
                          <button type="button" className="ghost" onClick={() => setImported(null)}>닫기</button>
                        </div>
                      )}
                      <div className="ledger">
                        <div className="columns" aria-hidden="true">
                          <span>제목</span>
                          <span>쪽 수</span>
                          <span>수정일<Icon name="down" /></span>
                        </div>
                        <ul className="episodes" id="episodes" aria-label="에피소드">
                          {episodes.map((e: Summary) => (
                            <EpisodeCard key={e.id} episode={e} onOpen={() => setOpen(e.id)} />
                          ))}
                        </ul>
                        {isSuccess && episodes.length === 0 && <p className="empty" id="empty">에피소드 없음</p>}
                      </div>
                    </>
                  )}
        </div>
      </section>
    </>
  )
}

function EpisodeCard({ episode: e, onOpen }: { episode: Summary; onOpen: () => void }) {
  const qc = useQueryClient()
  const removal = useMutation({
    mutationFn: async () => {
      await qc.cancelQueries({ queryKey: episodesQuery.queryKey })
      const { error } = await api.DELETE('/comics/{id}', { params: { path: { id: e.id } } })
      if (error) throw new Error(detail(error))
    },
    onSuccess: () => {
      qc.setQueryData<Summary[]>(episodesQuery.queryKey, (held) => held?.filter((ep) => ep.id !== e.id))
      void qc.invalidateQueries({ queryKey: episodesQuery.queryKey })
    },
  })
  const when = new Date(e.updated_at)
  return (
    <li className="episode">
      <button type="button" className="open" onClick={onOpen}>
        <span className="episode-name">
          <span className="cover" aria-hidden="true"><Icon name="comic" /></span>
          <strong>{e.title}</strong>
        </span>
        <span className="metadata">
          <span className="pages">{e.page_count}쪽</span>
          <span className="date"><span>{when.toLocaleDateString()}</span> <span className="separator"> · </span><time>{when.toLocaleTimeString()}</time></span>
        </span>
      </button>
      <div className="row-options">
        {/* Rare and destructive: small, at the row's end, behind a confirmation. */}
        <button
          type="button"
          className="icon-button ghost"
          aria-label={`${e.title} 삭제`}
          title={`${e.title} 삭제`}
          disabled={removal.isPending}
          onClick={() => {
            if (window.confirm(`“${e.title}” 에피소드를 삭제할까요?\n삭제한 에피소드는 되돌릴 수 없습니다.`)) removal.mutate()
          }}
        >
          <Icon name="trash" />
        </button>
        {removal.error && <p role="alert" className="invalid">{removal.error.message}</p>}
      </div>
    </li>
  )
}

function NewEpisode({ onCreated }: { onCreated: (id: string) => void }) {
  const qc = useQueryClient()
  const dialog = useRef<HTMLDialogElement>(null)
  const [title, setTitle] = useState('')
  const [pages, setPages] = useState(4)
  const [error, setError] = useState<string | null>(null)
  async function create() {
    setError(null)
    const { data, error: e } = await api.POST('/comics', { body: { title, page_count: pages } })
    if (e || !data) return setError(detail(e))
    qc.invalidateQueries({ queryKey: episodesQuery.queryKey })
    dialog.current?.close()
    onCreated(data.id)
  }
  const clamp = (n: number) => Math.min(MAX_PAGES, Math.max(1, n))
  return (
    <>
      <button type="button" className="primary" id="create-episode" aria-haspopup="dialog" aria-controls="new-episode" onClick={() => dialog.current?.showModal()}>
        <Icon name="plus" />새 에피소드
      </button>
      <dialog id="new-episode" aria-labelledby="new-title" ref={dialog} onClose={() => { setTitle(''); setPages(4); setError(null) }}>
        <div className="dialog-title dialog-head">
          <h2 id="new-title">새 에피소드</h2>
          <button type="button" className="ghost icon" aria-label="닫기" onClick={() => dialog.current?.close()}><Icon name="close" /></button>
        </div>
        <form id="new-form" noValidate onSubmit={(e) => { e.preventDefault(); void create() }}>
          <div className="form-fields">
            <label className="form-field">
              제목
              <input id="name" name="title" placeholder="새 에피소드" autoComplete="off" value={title} onChange={(e) => setTitle(e.target.value)} />
            </label>
            <div className="form-field">
              <label htmlFor="pages">쪽 수 (1–{MAX_PAGES})</label>
              <div className="stepper">
                <button type="button" className="secondary" aria-label="쪽 수 줄이기" disabled={pages <= 1} onClick={() => setPages((n) => clamp(n - 1))}>
                  <Icon name="minus" />
                </button>
                <input id="pages" name="page_count" type="number" min={1} max={MAX_PAGES} step={1} inputMode="numeric" value={pages} onChange={(e) => setPages(clamp(Number(e.target.value) || 1))} />
                <button type="button" className="secondary" aria-label="쪽 수 늘리기" disabled={pages >= MAX_PAGES} onClick={() => setPages((n) => clamp(n + 1))}>
                  <Icon name="plus" />
                </button>
              </div>
            </div>
          </div>
          {error && <p role="alert" className="invalid">{error}</p>}
          <div className="form-actions">
            <button type="button" className="ghost" onClick={() => dialog.current?.close()}>취소</button>
            <button type="submit" className="primary" id="submit-episode" disabled={!title.trim()}><Icon name="plus" />새 에피소드</button>
          </div>
        </form>
      </dialog>
    </>
  )
}

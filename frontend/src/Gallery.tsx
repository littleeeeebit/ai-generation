import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { Search as SearchIcon, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, charactersQuery, fileUrl, HOLDS, I2V, loraLabel, lorasQuery, modeLabel, modeOf, MODES, onEvent, patchLora, posterUrl, uploadFile, type Adherence, type Artifact, type CastMember, type Control, type LoraRef, type Origin, type VideoInfo, type WanLoraRef } from './api'
import { CharacterThumb } from './CharacterChips'
import { MakeCharacter } from './Characters'
import { Button } from './components/ui/button'
import { ANIMA, fieldLabel, optionLabel } from './request' // ANIMA: whose `loras` are Anima LoRAs, which a character made from its image can keep
import { Icon } from './ui/icons'
import './ui/gallery.css'
import './ui/detail.css'
import { secs, timingLines, type Timings } from './timings'

const PAGE = 60
const SCALES = [1.5, 2, 3, 4] // upscale.seedvr2 `scale`, 1.5–4

type Copy = (pipeline: string, params: Record<string, unknown>) => void
type Redraw = (mode: 'i2i' | 'inpaint', source: number) => void
/** What the drawer can start from an image or a control map; each closes the drawer. */
export type Actions = {
  onExtract: (source: number, type: 'pose' | 'depth' | 'grey') => void
  onDetail: (artifact: Artifact) => void
  onControl: (artifact: Artifact) => void // a control map into the bar
  onUpscale: (source: number, scale: number) => void
  onAnimate: (source: number) => void // the bar in Animate, this image as the first frame
  onLastFrame?: (id: number) => void // set only while Animate has a first frame
  onReference?: (id: number) => void // set only while H3 · references has room for one more, or on MOSS Base
  onHold: (source: number, mode: (typeof HOLDS)[number]) => void
}

export function Gallery({ onCopy, onRedraw, onSuggest, actions, initialArtifact, onConsume }: {
  initialArtifact?: Artifact | null
  onConsume?: () => void
  onCopy: Copy
  onRedraw: Redraw
  onSuggest: (prompt: string) => void
  actions: Actions
}) {
  const qc = useQueryClient()
  const [upload, setUpload] = useState<{ busy: number; error: string | null }>({ busy: 0, error: null })
  const [dragging, setDragging] = useState(false)

  // Files become gallery images and videos; the new tile arrives through artifact.created like
  // any other.
  async function send(files: File[]) {
    const media = files.filter((f) => f.type.startsWith('image/') || f.type.startsWith('video/'))
    if (media.length === 0) return
    setUpload({ busy: media.length, error: null })
    for (const f of media) {
      try {
        const r = await uploadFile(f, f.name, f.type.startsWith('video/') ? 'video' : 'image')
        if (r.suggested_prompt) onSuggest(r.suggested_prompt)
        setUpload((u) => ({ ...u, busy: u.busy - 1 }))
      } catch (e) {
        setUpload((u) => ({ busy: u.busy - 1, error: `${f.name}: ${(e as Error).message}` }))
      }
    }
  }
  const sendRef = useRef(send)
  sendRef.current = send
  // Paste an image anywhere; text pastes (into the prompt) carry no files and pass through.
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const files = Array.from(e.clipboardData?.files ?? [])
      if (files.length) { e.preventDefault(); void sendRef.current(files) }
    }
    window.addEventListener('paste', onPaste)
    return () => window.removeEventListener('paste', onPaste)
  }, [])
  const open = async (id: number) => {
    const { data } = await api.GET('/artifacts/{id}', { params: { path: { id } } })
    if (data) setSelected(data)
  }
  const [search, setSearch] = useState<Search>({ tags: [], exclude: [] })
  const q = useInfiniteQuery({
    queryKey: ['artifacts', search],
    queryFn: async ({ pageParam }) =>
      (await api.GET('/artifacts', {
        params: { query: { cursor: pageParam ?? undefined, limit: PAGE, tags: search.tags.join(','), exclude: search.exclude.join(',') } },
      })).data!,
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next_cursor,
  })
  const searching = search.tags.length + search.exclude.length > 0
  const [selected, setSelected] = useState<Artifact | null>(initialArtifact ?? null)
  // An open detail is its own screen: the mockup's column layout covers the workspace while it shows.
  useEffect(() => {
    if (!selected) return
    const prev = document.documentElement.dataset.screen
    document.documentElement.dataset.screen = 'image-details'
    return () => { document.documentElement.dataset.screen = prev ?? 'gallery' }
  }, [selected])
  useEffect(() => { if (initialArtifact) onConsume?.() }, [initialArtifact, onConsume])
  // The drawer reads its artifact as the server has it now: what a job stores after
  // artifact.created (the adherence, with the tags) reaches a drawer that is already open.
  const { data: current } = useQuery({
    queryKey: ['artifacts', 'one', selected?.id],
    queryFn: async () => (await api.GET('/artifacts/{id}', { params: { path: { id: selected!.id! } } })).data ?? null,
    enabled: selected !== null,
  })
  const shown = current && current.id === selected?.id ? current : selected
  const sentinel = useRef<HTMLDivElement>(null)

  // Any job's artifact refreshes the gallery, whoever submitted it; so does a socket (re)open,
  // since artifacts created while it was down sent their event into nothing. A job's end does
  // too: its tags (generated, uploaded, the backfill's) are stored after artifact.created and
  // before that, and a tag search only matches them then. So does an image tagged on demand (an
  // open drawer's tag request, outside any job): artifact.tagged.
  useEffect(
    () =>
      onEvent((e) => {
        const ended = e.type === 'job.updated' && ['done', 'failed', 'cancelled'].includes(e.status)
        if (!['artifact.created', 'artifact.tagged', 'resync'].includes(e.type) && !ended) return
        qc.invalidateQueries({ queryKey: ['artifacts'] }) // the open drawer's artifact too (`shown`)
        if (ended) qc.invalidateQueries({ queryKey: ['artifact-tags'] }) // an open drawer's tag list
        if (ended) qc.invalidateQueries({ queryKey: ['job', e.id] }) // its timings are written at the end
        qc.invalidateQueries({ queryKey: lorasQuery.queryKey }) // a new image can become a LoRA's preview
      }),
    [qc],
  )

  const { hasNextPage, isFetchingNextPage, fetchNextPage } = q
  useEffect(() => {
    const el = sentinel.current
    if (!el) return
    const io = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting && hasNextPage && !isFetchingNextPage) fetchNextPage()
    }, { rootMargin: '600px' })
    io.observe(el)
    return () => io.disconnect()
  }, [hasNextPage, isFetchingNextPage, fetchNextPage])

  const items = q.data?.pages.flatMap((p) => p.items) ?? []
  const close = () => setSelected(null)
  return (
    // The grid fills what the compose panel leaves; the drawer docks beside it and never covers it.
    <section className="browser" aria-label="갤러리">
      <div className="gallery-tools">
        <div className="gallery-heading"><h1>갤러리</h1><output aria-live="polite">{q.data ? items.length : ''}</output></div>
        <SearchBar value={search} onChange={setSearch} />
      </div>
      <div className="gallery-body">
      <div
        className={`scroll gallery-scroll${dragging ? ' dragging' : ''}`}
        id="gallery-scroll"
        onDragOver={(e) => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setDragging(true) } }}
        onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false) }}
        onDrop={(e) => { e.preventDefault(); setDragging(false); void send(Array.from(e.dataTransfer.files)) }}
      >
        {(upload.busy > 0 || upload.error) && (
          <p role="status" className={`upload-state${upload.error ? ' invalid' : ''}`}>
            {upload.busy > 0 ? `${upload.busy}개 올리는 중…` : upload.error}
          </p>
        )}
        {q.isSuccess && items.length === 0 ? (
          <p id="empty" className="empty">{searching ? '맞는 그림 없음' : '그림 없음'}</p>
        ) : (
          // Equal squares, each image centre-cropped: every row lines up at any width. The drawer
          // shows the whole image.
          <ul id="artwork">
            {items.map((a) => (
              <li key={a.id}>
                <Tile artifact={a} selected={a.id === selected?.id} onOpen={() => setSelected(a)} />
              </li>
            ))}
          </ul>
        )}
        <div ref={sentinel} />
      </div>
      {selected && shown && (
        <Detail
          key={selected.id}
          artifact={shown}
          onClose={close}
          onCopy={(params) => { onCopy(selected.pipeline, params); close() }}
          onRedraw={(mode) => { onRedraw(mode, selected.id!); close() }}
          onOpen={open}
          onTag={(tag) => {
            setSearch((s) => (s.tags.includes(tag) ? s : { tags: [...s.tags, tag], exclude: s.exclude.filter((t) => t !== tag) }))
            close()
          }}
          actions={{
            onExtract: (source, type) => { actions.onExtract(source, type); close() },
            onDetail: (a) => { actions.onDetail(a); close() },
            onControl: (a) => { actions.onControl(a); close() },
            onUpscale: (source, scale) => { actions.onUpscale(source, scale); close() },
            onAnimate: (source) => { actions.onAnimate(source); close() },
            onLastFrame: actions.onLastFrame && ((id) => { actions.onLastFrame!(id); close() }),
            onReference: actions.onReference && ((id) => { actions.onReference!(id); close() }),
            onHold: (source, mode) => { actions.onHold(source, mode); close() },
          }}
        />
      )}
      </div>
    </section>
  )
}

const videoInfo = (a: Artifact) => (JSON.parse(a.request_json) as { video?: VideoInfo }).video
const CONTROL: Record<string, string> = { pose: '포즈', depth: '깊이', any: '선' }
/** A stored parameter as one line: a list of objects (controls) as JSON, not "[object Object]". */
const shownValue = (v: unknown): string =>
  Array.isArray(v) ? v.map((x) => (typeof x === 'object' && x !== null ? JSON.stringify(x) : String(x))).join(', ')
    : typeof v === 'object' && v !== null ? JSON.stringify(v) : typeof v === 'boolean' ? (v ? '예' : '아니오') : String(v)
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`

/** A gallery tile: the poster; a video plays muted while hovered. */
function Tile({ artifact: a, selected, onOpen }: { artifact: Artifact; selected: boolean; onOpen: () => void }) {
  const [hover, setHover] = useState(false)
  const video = videoInfo(a)
  return (
    <button
      type="button"
      aria-label={`${video ? '영상' : '그림'} ${a.id} 열기`}
      aria-pressed={selected}
      className="thumb"
      onClick={onOpen}
      onPointerEnter={() => setHover(true)}
      onPointerLeave={() => setHover(false)}
    >
      {video && hover ? (
        <video src={fileUrl(a.id!)} poster={posterUrl(a.id!)} autoPlay muted loop playsInline className="art" />
      ) : (
        <img src={posterUrl(a.id!)} alt="" loading="lazy" className="art" />
      )}
      {a.pipeline === 'upload' && (
        <span className="provenance" aria-hidden="true"><Icon name="upload" />업로드 · #{a.id}</span>
      )}
      {video && (
        <span className="provenance duration" aria-hidden="true">{clock(video.duration)}</span>
      )}
    </button>
  )
}

const STEP_LABEL: Record<string, string> = {
  't2i.anima': '그림', 'detail.face': '얼굴', 'i2v.wan22': '영상', 'upscale.seedvr2': '업스케일', 'video.retime': '프레임 유지',
}

/** A job's other artifacts: a recipe's steps (image, clip, upscale, hold) or a clip and its held
 *  child, in the order they were made, each with the step it came from. */
function SameJob({ artifact, onOpen }: { artifact: Artifact; onOpen: (id: number) => void }) {
  const { data: all = [] } = useQuery({
    queryKey: ['job-artifacts', artifact.job_id],
    queryFn: async () => (await api.GET('/jobs/{id}/artifacts', { params: { path: { id: artifact.job_id } } })).data ?? [],
    enabled: artifact.pipeline !== 'upload',
  })
  if (all.length < 2) return null
  return (
    <section className="space-y-2">
      <h3 className="text-xs font-medium text-muted-foreground">작업 #{artifact.job_id}</h3>
      <ol className="flex flex-wrap gap-2">
        {all.map((a) => {
          const from = (JSON.parse(a.parent_ids ?? '[]') as number[]).filter((p) => all.some((o) => o.id === p))
          const label = `${STEP_LABEL[a.pipeline] ?? a.pipeline} #${a.id}${from.length ? ` ← #${from.join(', #')}` : ''}`
          return (
            <li key={a.id}>
              <button
                type="button"
                aria-current={a.id === artifact.id ? 'true' : undefined}
                disabled={a.id === artifact.id}
                className="flex h-7 items-center gap-1.5 rounded-[6px] border bg-card pr-2 pl-1 text-xs font-medium tabular-nums hover:bg-muted aria-[current]:bg-muted"
                onClick={() => onOpen(a.id!)}
              >
                <img src={posterUrl(a.id!)} alt="" className="size-5 rounded-[3px] bg-muted object-cover" />
                {label}
              </button>
            </li>
          )
        })}
      </ol>
    </section>
  )
}

/** Where the job that made this artifact spent its time; nothing for an upload or a job that
 *  ended before timings were recorded. */
function JobTime({ artifact }: { artifact: Artifact }) {
  const { data: job } = useQuery({
    queryKey: ['job', artifact.job_id],
    queryFn: async () => (await api.GET('/jobs/{id}', { params: { path: { id: artifact.job_id } } })).data,
    enabled: artifact.pipeline !== 'upload',
  })
  const t = job?.timings as Timings | null | undefined
  if (!t) return null
  return (
    <section className="space-y-1">
      <h3 className="text-xs font-medium text-muted-foreground">걸린 시간 · 작업 #{artifact.job_id} · {secs(t.total)}</h3>
      <ul className="text-xs tabular-nums">
        {timingLines(t).map((line) => <li key={line}>{line}</li>)}
      </ul>
    </section>
  )
}

type Search = { tags: string[]; exclude: string[] }
const tagLabel = (t: string) => t.replace(/_/g, ' ')

/** Tag chips (a leading "-" excludes), typed with suggestions from the tag dictionary. */
function SearchBar({ value, onChange }: { value: Search; onChange: (s: Search) => void }) {
  const [text, setText] = useState('')
  const [active, setActive] = useState(0)
  const [open, setOpen] = useState(false)
  const negate = text.startsWith('-')
  const typed = text.replace(/^-/, '').trim()
  const { data: suggestions = [] } = useQuery({
    queryKey: ['tag-suggest', typed],
    queryFn: async () => (await api.GET('/tags/suggest', { params: { query: { q: typed, limit: 8 } } })).data ?? [],
    enabled: typed.length > 0,
    placeholderData: (prev) => prev,
  })
  const shown = open && typed ? suggestions : []
  function add(raw: string) {
    const tag = raw.trim().toLowerCase().replace(/\s+/g, '_')
    if (!tag) return
    const tags = value.tags.filter((t) => t !== tag)
    const exclude = value.exclude.filter((t) => t !== tag)
    onChange(negate ? { tags, exclude: [...exclude, tag] } : { tags: [...tags, tag], exclude })
    setText('')
    setActive(0)
  }
  const remove = (tag: string) => onChange({ tags: value.tags.filter((t) => t !== tag), exclude: value.exclude.filter((t) => t !== tag) })
  const chips = [...value.tags.map((t) => ({ t, ex: false })), ...value.exclude.map((t) => ({ t, ex: true }))]
  return (
    <div className="search-area">
      <div className="search-line">
        <SearchIcon className="icon" aria-hidden />
        {chips.map(({ t, ex }) => (
          <span key={t} className={`chip${ex ? ' excluded' : ''}`}>
            {ex && '−'}{tagLabel(t)}
            <button type="button" aria-label={`${tagLabel(t)} 빼기`} className="icon-button" onClick={() => remove(t)}>
              <X className="icon" />
            </button>
          </span>
        ))}
        <input
          role="combobox"
          aria-label="태그로 검색"
          aria-expanded={shown.length > 0}
          aria-controls="tag-suggestions"
          aria-activedescendant={shown.length ? `tag-suggestion-${active}` : undefined}
          value={text}
          placeholder={chips.length ? '' : '태그로 검색, -태그는 빼기'}
          
          onChange={(e) => { setText(e.target.value); setActive(0); setOpen(true) }}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown' && shown.length) { e.preventDefault(); setActive((a) => (a + 1) % shown.length) }
            else if (e.key === 'ArrowUp' && shown.length) { e.preventDefault(); setActive((a) => (a - 1 + shown.length) % shown.length) }
            else if (e.key === 'Enter') { e.preventDefault(); add(shown[active]?.name ?? typed) }
            else if (e.key === 'Escape') setOpen(false)
            else if (e.key === 'Backspace' && text === '' && chips.length) remove(chips.at(-1)!.t)
          }}
        />
      </div>
      {shown.length > 0 && (
        <ul id="tag-suggestions" role="listbox" className="card">
          {shown.map((s, i) => (
            <li
              key={s.name}
              id={`tag-suggestion-${i}`}
              role="option"
              aria-selected={i === active}
              className="flex cursor-pointer items-center gap-2 px-3 py-1.5 text-sm aria-selected:bg-muted"
              onPointerDown={(e) => { e.preventDefault(); add(s.name) }}
              onPointerEnter={() => setActive(i)}
            >
              <span className="min-w-0 flex-1 wrap-anywhere">{negate && '−'}{tagLabel(s.name)}</span>
              <span className="text-xs font-medium text-muted-foreground tabular-nums">{s.count.toLocaleString()}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** The tagger's tags of an image or a video's poster, each a search. */
function Tags({ artifact, onTag }: { artifact: Artifact; onTag: (tag: string) => void }) {
  const { data: tags = [] } = useQuery({
    queryKey: ['artifact-tags', artifact.id],
    queryFn: async () => (await api.GET('/artifacts/{id}/tags', { params: { path: { id: artifact.id! } } })).data ?? [],
    enabled: artifact.kind === 'image' || artifact.kind === 'video',
    retry: false, // 503 without the tagger
  })
  if (tags.length === 0) return null
  return (
    <section className="space-y-2">
      <h3 className="text-xs font-medium text-muted-foreground">태그</h3>
      <ul className="flex flex-wrap gap-1.5">
        {tags.map((t) => (
          <li key={t.tag}>
            <button
              type="button"
              title={`${tagLabel(t.tag)} 검색`}
              className="flex h-7 items-center gap-1.5 rounded-[6px] border bg-card px-2 text-xs font-medium hover:bg-muted"
              onClick={() => onTag(t.tag)}
            >
              {tagLabel(t.tag)}
              <span className="text-muted-foreground tabular-nums">{t.score.toFixed(2)}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Detail({ artifact, onClose, onCopy, onRedraw, onOpen, onTag, actions }: {
  artifact: Artifact
  onClose: () => void
  onCopy: (params: Record<string, unknown>) => void
  onRedraw: (mode: 'i2i' | 'inpaint') => void
  onOpen: (id: number) => void
  onTag: (tag: string) => void
  actions: Actions
}) {
  const request = JSON.parse(artifact.request_json) as Record<string, unknown>
  const parents = JSON.parse(artifact.parent_ids ?? '[]') as number[]
  const upload = artifact.pipeline === 'upload'
  const image = artifact.kind === 'image'
  const video = videoInfo(artifact)
  const [scale, setScale] = useState(2)
  const [hold, setHold] = useState<(typeof HOLDS)[number]>('twos')
  const [making, setMaking] = useState(false)
  const [made, setMade] = useState<string | null>(null)
  const cast = (request.cast as CastMember[] | undefined) ?? []
  const controls = (request.controls as Control[] | undefined) ?? []
  const wan = modeOf(artifact.pipeline) === I2V // Wan or H3 from a first frame
  const refs = (request.references as number[] | undefined) ?? []
  const parentLabel = (id: number) =>
    id === request.mask ? `마스크 #${id}`
      : refs.includes(id) ? `참조 ${refs.indexOf(id) + 1} #${id}`
      : wan ? `${id === request.last ? '마지막 프레임' : '첫 프레임'} #${id}`
        : `${CONTROL[controls.find((c) => c.map === id)?.type ?? ''] ?? '원본'} #${id}`
  // Copied into the bar only by a pipeline that is one of its modes.
  const copyable = !upload && (artifact.pipeline.startsWith('freefield.') || MODES.some((m) => m.pipeline === modeOf(artifact.pipeline)))
  const loras = (request.loras as (LoraRef & WanLoraRef)[] | undefined) ?? []
  const origin = request.origin as Origin | null | undefined
  const adherence = artifact.adherence as Adherence | null | undefined
  // Shown in their own sections or the header, or (expand) always null on a stored image.
  // `characters` is always empty on a result: `cast` says who it was made with. An upload's
  // `filename` and `kind` are the header's.
  const params = Object.entries(request).filter(([k]) => !['loras', 'origin', 'expand', 'video', 'cast', 'characters', 'filename', 'kind'].includes(k))
  // The locked tags and the idea back in the bar, so Generate writes new variants.
  const expandAgain = (o: Origin) => {
    const { origin: _, ...rest } = request
    onCopy({ ...rest, prompt: o.locked, expand: { idea: o.idea, provider: o.provider, model: o.model } })
  }
  const qc = useQueryClient()
  const { data: known = [] } = useQuery(lorasQuery)
  const { data: characters = [] } = useQuery(charactersQuery)
  const setPreview = async (name: string) => {
    await patchLora(name, { preview_artifact_id: artifact.id! })
    qc.invalidateQueries({ queryKey: lorasQuery.queryKey })
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <article className="detail scroll" aria-labelledby="detail-title">
      <div className="detail-head">
        <div className="grow">
          <h1 id="detail-title" tabIndex={-1}>
            {{ mask: '마스크', control: '컨트롤 맵', video: '영상' }[artifact.kind ?? ''] ?? '그림'} <span id="picture-id">#{artifact.id}</span>
          </h1>
          <div className="provenance">
            {upload ? `업로드${request.filename ? ` · ${String(request.filename)}` : ''}` : artifact.pipeline}
            {' · '}{artifact.width} × {artifact.height}
            {video && ` · ${clock(video.duration)} · ${video.fps} fps${video.audio ? '' : ' · 소리 없음'}`}
          </div>
        </div>
        <button type="button" className="icon-button" aria-label="닫기" title="닫기" onClick={onClose}><Icon name="close" /></button>
      </div>
      {/* The whole image or clip, uncropped: the gallery's tile is a square crop. */}
      {video ? (
        <video key={artifact.id} src={fileUrl(artifact.id!)} poster={posterUrl(artifact.id!)} controls playsInline className="original" />
      ) : (
        <a className="original" href={fileUrl(artifact.id!)} target="_blank" rel="noreferrer"
          aria-label={`그림 ${artifact.id} 원본 열기`} title="원본 열기">
          <img src={fileUrl(artifact.id!)} alt={`그림 ${artifact.id}`} />
          <span className="original-link" aria-hidden="true">원본 열기<Icon name="expand" /></span>
        </a>
      )}
      {/* Into the bar as it is: its parameters, or this image as the next reference. */}
      {(copyable || (image && actions.onReference)) && (
        <div className="row between copy-row">
          {copyable && <Button className="flex-1" onClick={() => onCopy(request)}>이 설정 불러오기</Button>}
          {image && actions.onReference && (
            <Button variant="secondary" className="flex-1" title="H3 · 참조의 다음 참조, 또는 MOSS Base의 참조 그림" onClick={() => actions.onReference!(artifact.id!)}>
              참조로 쓰기
            </Button>
          )}
        </div>
      )}
      {artifact.kind === 'control' && <Button className="w-full" onClick={() => actions.onControl(artifact)}>컨트롤로 쓰기</Button>}
      {/* What starts from this artifact, in three groups: editing it, what can be taken out of
          it, and the clip it starts, ends or is. */}
      {(image || video) && (
        <div className="actions">
          {image && (
            <section className="action-group" aria-labelledby="edit-label">
              <h3 id="edit-label"><Icon name="edit" />편집</h3>
              <div className="action-items edit-items">
                <button type="button" className="edit-main" onClick={() => onRedraw('i2i')}>{modeLabel('i2i.anima')}</button>
                <button type="button" onClick={() => onRedraw('inpaint')}>{modeLabel('inpaint.anima')}</button>
                <button type="button" onClick={() => actions.onDetail(artifact)}>{modeLabel('detail.face')}</button>
                <div className="scale">
                  <select aria-label="업스케일 배율" value={scale} onChange={(e) => setScale(Number(e.target.value))}>
                    {SCALES.map((s) => <option key={s} value={s}>×{s}</option>)}
                  </select>
                  <button type="button" onClick={() => actions.onUpscale(artifact.id!, scale)}><Icon name="upscale" />업스케일</button>
                </div>
              </div>
            </section>
          )}
          {image && (
            <section className="action-group" aria-labelledby="extract-label">
              <h3 id="extract-label"><Icon name="tag" />추출</h3>
              <div className="action-items extract-items">
                <button type="button" onClick={() => actions.onExtract(artifact.id!, 'pose')}>포즈</button>
                <button type="button" onClick={() => actions.onExtract(artifact.id!, 'depth')}>깊이</button>
                <button type="button" title="회색조, 선 컨트롤용" onClick={() => actions.onExtract(artifact.id!, 'grey')}>선</button>
                <button type="button" className="character" aria-expanded={making}
                  title="이 그림을 첫 참조로 하는 캐릭터"
                  onClick={() => { setMaking((m) => !m); setMade(null) }}>
                  <Icon name="person" />캐릭터 만들기
                </button>
              </div>
            </section>
          )}
          {image && making && (
            <MakeCharacter
              artifact={artifact.id!}
              loras={ANIMA.has(artifact.pipeline) ? (request.loras as LoraRef[] | undefined) ?? [] : []}
              onDone={(c) => { setMaking(false); setMade(c.name) }}
            />
          )}
          {made && <p role="status" className="note">"{made}" 저장됨</p>}
          {(image || video) && (
            <section className="action-group" aria-labelledby="video-label">
              <h3 id="video-label"><Icon name="video" />영상</h3>
              <div className="action-items video-items">
                {image && <button type="button" onClick={() => actions.onAnimate(artifact.id!)}>{modeLabel(I2V)}</button>}
                {image && (
                  <button type="button" disabled={!actions.onLastFrame}
                    title={actions.onLastFrame ? '영상이 이 그림에서 끝난다' : `먼저 ${modeLabel(I2V)}로 첫 프레임을 고르세요`}
                    onClick={() => actions.onLastFrame?.(artifact.id!)}>
                    마지막 프레임으로
                  </button>
                )}
                {video && (
                  <div className="scale">
                    <select aria-label="프레임 유지 방식" value={hold} onChange={(e) => setHold(e.target.value as (typeof HOLDS)[number])}>
                      {HOLDS.map((h) => <option key={h} value={h}>{optionLabel('hold', h)}</option>)}
                    </select>
                    <button type="button" title="24fps 영상에서 그림 한 장을 2~3프레임씩 보여 손그림 느낌을 낸다 (자동: 빠른 움직임에 2프레임씩)"
                      onClick={() => actions.onHold(artifact.id!, hold)}>프레임 유지</button>
                  </div>
                )}
                {video && (
                  <div className="scale">
                    <select aria-label="업스케일 배율" value={scale} onChange={(e) => setScale(Number(e.target.value))}>
                      {SCALES.map((s) => <option key={s} value={s}>×{s}</option>)}
                    </select>
                    <button type="button" onClick={() => actions.onUpscale(artifact.id!, scale)}><Icon name="upscale" />업스케일</button>
                  </div>
                )}
              </div>
              {image && !actions.onLastFrame && (
                <div className="video-info" id="frame-reason">
                  <Icon name="info" /><span>먼저 {modeLabel(I2V)}로 첫 프레임을 고르세요.</span>
                </div>
              )}
            </section>
          )}
        </div>
      )}
      {parents.length > 0 && (
        <section className="detail-section">
          <h3>만든 재료</h3>
          <ul className="parent-list">
            {parents.map((id) => (
              <li key={id}>
                <button type="button" className="parent-chip" onClick={() => onOpen(id)}>
                  <img src={posterUrl(id)} alt="" /><span>{parentLabel(id)}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <SameJob artifact={artifact} onOpen={onOpen} />
      {origin && (
        <section className="detail-section">
          <h3>확장한 아이디어</h3>
          <p>{origin.idea}</p>
          {origin.idea_en && <p className="muted">{origin.idea_en}</p>}
          <p className="note tabular-nums">
            {origin.provider} · {origin.model}{origin.variant !== undefined && ` · 변형 ${origin.variant + 1}`}
            {origin.kind && ` · ${origin.kind === 'instruction' ? '지시' : '묘사'}`}
          </p>
          {origin.fixed && origin.fixed.length > 0 && (
            <p><span className="label">고침 </span>{origin.fixed.map(([from, to]) => `${from} → ${to}`).join(', ')}</p>
          )}
          {origin.repaired && origin.repaired.length > 0 && (
            <p><span className="label">사전으로 바꿈 </span>{origin.repaired.map(([from, to]) => `${from} → ${to}`).join(', ')}</p>
          )}
          {origin.dropped && origin.dropped.length > 0 && (
            <p><span className="label">뺌 </span>{origin.dropped.map(([tag, reason]) => `${tag} (${reason})`).join(', ')}</p>
          )}
          {origin.rare && origin.rare.length > 0 && (
            <p><span className="label">드문 태그 </span>{origin.rare.map(([tag, posts]) => `${tag} (게시물 ${posts})`).join(', ')}</p>
          )}
          {adherence && (
            <p className="tabular-nums" title={adherence.outside.length ? `태거 어휘 밖: ${adherence.outside.map(tagLabel).join(', ')}` : undefined}>
              <span className="label">반영 </span>
              요청한 태그 {adherence.found.length + adherence.missed.length}개 중 {adherence.found.length}개 보임
              {adherence.outside.length > 0 && ` · ${adherence.outside.length}개는 태거 어휘 밖`}
            </p>
          )}
          {adherence && adherence.missed.length > 0 && (
            <p><span className="label">안 보임 </span>{adherence.missed.map(tagLabel).join(', ')}</p>
          )}
          <Button variant="secondary" className="w-full" onClick={() => expandAgain(origin)}>다시 확장</Button>
        </section>
      )}
      {cast.length > 0 && (
        <section className="detail-section">
          <h3>캐릭터</h3>
          <ul className="parent-list">
            {cast.map((m) => (
              <li key={m.id} title={m.tags} className="parent-chip static">
                <CharacterThumb character={characters.find((c) => c.id === m.id)} className="size-5 rounded-[3px]" />
                <span>{m.name}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {loras.length > 0 && (
        <section className="detail-section">
          <h3>LoRA</h3>
          <ul className="lora-list">
            {loras.map((l) => {
              const pinned = known.find((k) => k.name === l.name)?.preview_artifact_id === artifact.id
              return (
                <li key={l.name}>
                  <span className="min-w-0 wrap-anywhere" title={l.name}>{loraLabel(l.name)}</span>
                  <span className="note tabular-nums">
                    {wan ? `H ${l.strength_high ?? 1} · L ${l.strength_low ?? 1}` : `M ${l.strength_model ?? 1} · TE ${l.strength_te ?? 1}`}
                  </span>
                  <Button variant="ghost" size="sm" className="ml-auto shrink-0 text-sm" disabled={pinned} onClick={() => setPreview(l.name)}>
                    {pinned ? '미리보기' : '미리보기로 지정'}
                  </Button>
                </li>
              )
            })}
          </ul>
        </section>
      )}
      <Tags artifact={artifact} onTag={onTag} />
      <dl className="detail-params">
        {params.map(([k, v]) => (
          <div key={k}>
            <dt>{fieldLabel(k)}</dt>
            <dd>{shownValue(v)}</dd>
          </div>
        ))}
      </dl>
      <JobTime artifact={artifact} />
    </article>
  )
}

import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { Search as SearchIcon, UserRound, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, charactersQuery, fileUrl, HOLDS, I2V, loraLabel, lorasQuery, modeOf, MODES, onEvent, patchLora, posterUrl, uploadFile, type Adherence, type Artifact, type CastMember, type Control, type LoraRef, type Origin, type VideoInfo, type WanLoraRef } from './api'
import { CharacterThumb } from './CharacterChips'
import { MakeCharacter } from './Characters'
import { Button } from './components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from './components/ui/sheet'
import { timingLines, type Timings } from './timings'

const PAGE = 60
// Whose `loras` are Anima LoRAs, which a character made from its image can keep.
const ANIMA = new Set(['t2i.anima', 'i2i.anima', 'inpaint.anima', 'detail.face'])
const ROW_H = 240 // px, target row height of the justified grid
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

export function Gallery({ onCopy, onRedraw, onSuggest, actions }: {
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
  const [selected, setSelected] = useState<Artifact | null>(null)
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
  return (
    <div
      className={`h-full overflow-y-auto px-4 pb-64 ${dragging ? 'outline-2 -outline-offset-8 outline-dashed outline-primary/60' : ''}`}
      onDragOver={(e) => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setDragging(true) } }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false) }}
      onDrop={(e) => { e.preventDefault(); setDragging(false); void send(Array.from(e.dataTransfer.files)) }}
    >
      <SearchBar value={search} onChange={setSearch} />
      {(upload.busy > 0 || upload.error) && (
        <p role="status" className={`pb-2 text-xs font-medium ${upload.error ? 'text-destructive' : 'text-muted-foreground'}`}>
          {upload.busy > 0 ? `Uploading ${upload.busy}…` : upload.error}
        </p>
      )}
      {q.isSuccess && items.length === 0 ? (
        <p className="pt-24 text-center text-sm text-muted-foreground">
          {searching ? 'Nothing matches these tags.' : 'No images yet. Write a prompt below, or drop an image or a video here.'}
        </p>
      ) : (
        // Justified rows: each tile grows by its aspect, so a row fills the width at about ROW_H
        // and every image keeps its shape. The trailing filler stops a short last row stretching.
        <ul className="flex flex-wrap gap-2">
          {items.map((a) => (
            <li key={a.id} style={{ flexGrow: a.width / a.height, flexBasis: (a.width / a.height) * ROW_H }}>
              <Tile artifact={a} onOpen={() => setSelected(a)} />
            </li>
          ))}
          <li aria-hidden className="grow-[10]" />
        </ul>
      )}
      <div ref={sentinel} />
      <Sheet open={selected !== null} onOpenChange={(open) => !open && setSelected(null)}>
        <SheetContent className="w-[420px] gap-0 overflow-y-auto sm:max-w-[420px]">
          {selected && shown && (
            <Detail
              key={selected.id}
              artifact={shown}
              onCopy={(params) => { onCopy(selected.pipeline, params); setSelected(null) }}
              onRedraw={(mode) => { onRedraw(mode, selected.id!); setSelected(null) }}
              onOpen={open}
              onTag={(tag) => {
                setSearch((s) => (s.tags.includes(tag) ? s : { tags: [...s.tags, tag], exclude: s.exclude.filter((t) => t !== tag) }))
                setSelected(null)
              }}
              actions={{
                onExtract: (source, type) => { actions.onExtract(source, type); setSelected(null) },
                onDetail: (a) => { actions.onDetail(a); setSelected(null) },
                onControl: (a) => { actions.onControl(a); setSelected(null) },
                onUpscale: (source, scale) => { actions.onUpscale(source, scale); setSelected(null) },
                onAnimate: (source) => { actions.onAnimate(source); setSelected(null) },
                onLastFrame: actions.onLastFrame && ((id) => { actions.onLastFrame!(id); setSelected(null) }),
                onReference: actions.onReference && ((id) => { actions.onReference!(id); setSelected(null) }),
                onHold: (source, mode) => { actions.onHold(source, mode); setSelected(null) },
              }}
            />
          )}
        </SheetContent>
      </Sheet>
    </div>
  )
}

const videoInfo = (a: Artifact) => (JSON.parse(a.request_json) as { video?: VideoInfo }).video
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`

/** A gallery tile: the poster; a video plays muted while hovered. */
function Tile({ artifact: a, onOpen }: { artifact: Artifact; onOpen: () => void }) {
  const [hover, setHover] = useState(false)
  const video = videoInfo(a)
  return (
    <button
      type="button"
      aria-label={`Open ${video ? 'video' : 'image'} ${a.id}`}
      style={{ aspectRatio: `${a.width} / ${a.height}` }}
      className="relative block w-full overflow-hidden rounded-[6px] bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      onClick={onOpen}
      onPointerEnter={() => setHover(true)}
      onPointerLeave={() => setHover(false)}
    >
      {video && hover ? (
        <video src={fileUrl(a.id!)} poster={posterUrl(a.id!)} autoPlay muted loop playsInline className="size-full object-cover" />
      ) : (
        <img src={posterUrl(a.id!)} alt="" loading="lazy" className="size-full object-cover" />
      )}
      {a.pipeline === 'upload' && (
        <span className="absolute top-1.5 left-1.5 rounded-[4px] bg-background/80 px-1.5 text-xs font-medium">upload</span>
      )}
      {video && (
        <span className="absolute right-1.5 bottom-1.5 rounded-[4px] bg-background/80 px-1.5 text-xs font-medium tabular-nums">
          {clock(video.duration)}
        </span>
      )}
    </button>
  )
}

const STEP_LABEL: Record<string, string> = {
  't2i.anima': 'image', 'detail.face': 'faces', 'i2v.wan22': 'clip', 'upscale.seedvr2': 'upscaled', 'video.retime': 'held',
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
      <h3 className="text-xs font-medium text-muted-foreground">Job #{artifact.job_id}</h3>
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
      <h3 className="text-xs font-medium text-muted-foreground">Time · job #{artifact.job_id} · {t.total.toFixed(1)} s</h3>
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
    <div className="relative mx-auto mb-3 max-w-[720px]">
      <div className="flex min-h-9 flex-wrap items-center gap-1.5 rounded-[6px] border bg-card px-2 py-1 focus-within:ring-2 focus-within:ring-ring">
        <SearchIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
        {chips.map(({ t, ex }) => (
          <span key={t} className={`flex h-6 items-center gap-1 rounded-[4px] pl-2 text-xs font-medium ${ex ? 'bg-destructive/15 text-destructive' : 'bg-muted'}`}>
            {ex && '−'}{tagLabel(t)}
            <button type="button" aria-label={`Remove ${tagLabel(t)}`} className="grid size-6 place-items-center opacity-60 hover:opacity-100" onClick={() => remove(t)}>
              <X className="size-3" />
            </button>
          </span>
        ))}
        <input
          role="combobox"
          aria-label="Search by tag"
          aria-expanded={shown.length > 0}
          aria-controls="tag-suggestions"
          aria-activedescendant={shown.length ? `tag-suggestion-${active}` : undefined}
          value={text}
          placeholder={chips.length ? '' : 'Search by tag, -tag to exclude'}
          className="h-7 min-w-32 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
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
        <ul id="tag-suggestions" role="listbox" className="absolute inset-x-0 top-full z-20 mt-1 overflow-hidden rounded-[6px] border bg-card py-1 shadow-lg">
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
              <span className="min-w-0 flex-1 truncate">{negate && '−'}{tagLabel(s.name)}</span>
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
      <h3 className="text-xs font-medium text-muted-foreground">Tags</h3>
      <ul className="flex flex-wrap gap-1.5">
        {tags.map((t) => (
          <li key={t.tag}>
            <button
              type="button"
              title={`Search for ${tagLabel(t.tag)}`}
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

function Detail({ artifact, onCopy, onRedraw, onOpen, onTag, actions }: {
  artifact: Artifact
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
    id === request.mask ? `mask #${id}`
      : refs.includes(id) ? `ref ${refs.indexOf(id) + 1} #${id}`
      : wan ? `${id === request.last ? 'last' : 'first'} #${id}`
        : `${controls.find((c) => c.map === id)?.type ?? 'from'} #${id}`
  // Copied into the bar only by a pipeline that is one of its modes.
  const copyable = !upload && MODES.some((m) => m.pipeline === modeOf(artifact.pipeline))
  const loras = (request.loras as (LoraRef & WanLoraRef)[] | undefined) ?? []
  const origin = request.origin as Origin | null | undefined
  const adherence = artifact.adherence as Adherence | null | undefined
  // Shown in their own sections or the header, or (expand) always null on a stored image.
  // `characters` is always empty on a result: `cast` says who it was made with.
  const params = Object.entries(request).filter(([k]) => !['loras', 'origin', 'expand', 'video', 'cast', 'characters'].includes(k))
  // The locked tags and the idea back in the bar, so Generate writes new variants.
  const expandAgain = (o: Origin) => {
    const { origin: _, ...rest } = request
    onCopy({ ...rest, prompt: o.locked, expand: { on: true, idea: o.idea, provider: o.provider, model: o.model } })
  }
  const qc = useQueryClient()
  const { data: known = [] } = useQuery(lorasQuery)
  const { data: characters = [] } = useQuery(charactersQuery)
  const setPreview = async (name: string) => {
    await patchLora(name, { preview_artifact_id: artifact.id! })
    qc.invalidateQueries({ queryKey: lorasQuery.queryKey })
  }
  return (
    <>
      <SheetHeader>
        <SheetTitle className="text-base font-semibold">
          {{ mask: 'Mask', control: 'Control map', video: 'Video' }[artifact.kind ?? ''] ?? 'Image'} #{artifact.id}
        </SheetTitle>
        <SheetDescription className="text-xs font-medium tabular-nums">
          {upload ? `upload · ${request.filename || 'pasted'}` : artifact.pipeline} · {artifact.width} × {artifact.height}
          {video && ` · ${clock(video.duration)} · ${video.fps} fps${video.audio ? '' : ' · no sound'}`}
        </SheetDescription>
      </SheetHeader>
      <div className="space-y-4 px-4 pb-4">
        {video ? (
          <video key={artifact.id} src={fileUrl(artifact.id!)} poster={posterUrl(artifact.id!)} controls playsInline className="w-full rounded-[6px] bg-muted" />
        ) : (
          <a className="block" href={fileUrl(artifact.id!)} target="_blank" rel="noreferrer">
            <img src={fileUrl(artifact.id!)} alt={`Image ${artifact.id}`} className="w-full rounded-[6px] bg-muted" />
          </a>
        )}
        {parents.length > 0 && (
          <section className="space-y-2">
            <h3 className="text-xs font-medium text-muted-foreground">Made from</h3>
            <ul className="flex flex-wrap gap-2">
              {parents.map((id) => (
                <li key={id}>
                  <button
                    type="button"
                    className="flex h-7 items-center gap-1.5 rounded-[6px] border bg-card pr-2 pl-1 text-xs font-medium tabular-nums hover:bg-muted"
                    onClick={() => onOpen(id)}
                  >
                    <img src={posterUrl(id)} alt="" className="size-5 rounded-[3px] bg-muted object-cover" />
                    {parentLabel(id)}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        <SameJob artifact={artifact} onOpen={onOpen} />
        <JobTime artifact={artifact} />
        {copyable && <Button className="w-full" onClick={() => onCopy(request)}>Copy parameters to generate bar</Button>}
        {image && (
          <div className="grid grid-cols-2 gap-2">
            <Button variant="secondary" onClick={() => actions.onAnimate(artifact.id!)}>Animate</Button>
            <Button
              variant="secondary"
              disabled={!actions.onLastFrame}
              title={actions.onLastFrame ? 'The clip ends on this image' : 'Pick a first frame with "Animate" first'}
              onClick={() => actions.onLastFrame?.(artifact.id!)}
            >
              Use as last frame
            </Button>
            {actions.onReference && (
              <Button variant="secondary" className="col-span-2" title="The next reference of H3 · references, or MOSS Base's Picture 1" onClick={() => actions.onReference!(artifact.id!)}>
                Use as reference
              </Button>
            )}
            <Button variant="secondary" onClick={() => onRedraw('i2i')}>Redraw (i2i)</Button>
            <Button variant="secondary" onClick={() => onRedraw('inpaint')}>Inpaint</Button>
            <Button variant="secondary" onClick={() => actions.onDetail(artifact)}>Detail faces</Button>
            <Button variant="secondary" onClick={() => actions.onExtract(artifact.id!, 'pose')}>Extract pose</Button>
            <Button variant="secondary" onClick={() => actions.onExtract(artifact.id!, 'depth')}>Extract depth</Button>
            <Button variant="secondary" onClick={() => actions.onExtract(artifact.id!, 'grey')} title="Greyscale, for the Lines control">
              Extract lines
            </Button>
            <Button
              variant={making ? 'secondary' : 'ghost'}
              className="col-span-2 border"
              aria-expanded={making}
              title="A character sheet from this image: it becomes the first reference"
              onClick={() => { setMaking((m) => !m); setMade(null) }}
            >
              <UserRound />
              Make character
            </Button>
          </div>
        )}
        {image && making && (
          <MakeCharacter
            artifact={artifact.id!}
            loras={ANIMA.has(artifact.pipeline) ? (request.loras as LoraRef[] | undefined) ?? [] : []}
            onDone={(c) => { setMaking(false); setMade(c.name) }}
          />
        )}
        {made && <p role="status" className="text-xs font-medium text-muted-foreground">Saved "{made}": add it from the Character chip in the bar.</p>}
        {(image || video) && (
          <div className="flex gap-2">
            <select
              aria-label="Upscale factor"
              className="h-9 rounded-[6px] border bg-background px-2 text-sm font-medium tabular-nums"
              value={scale}
              onChange={(e) => setScale(Number(e.target.value))}
            >
              {SCALES.map((s) => <option key={s} value={s}>×{s}</option>)}
            </select>
            <Button variant="secondary" className="flex-1" onClick={() => actions.onUpscale(artifact.id!, scale)}>Upscale</Button>
          </div>
        )}
        {video && (
          <div className="flex gap-2">
            <select
              aria-label="Hold"
              className="h-9 rounded-[6px] border bg-background px-2 text-sm font-medium"
              value={hold}
              onChange={(e) => setHold(e.target.value as (typeof HOLDS)[number])}
            >
              {HOLDS.map((h) => <option key={h} value={h}>{h === 'auto' ? 'auto (twos when fast)' : `on ${h}`}</option>)}
            </select>
            <Button
              variant="secondary"
              className="flex-1"
              title="Show each drawing for two or three frames of a 24 fps clip, for a hand-drawn feel"
              onClick={() => actions.onHold(artifact.id!, hold)}
            >
              Hold frames
            </Button>
          </div>
        )}
        {artifact.kind === 'control' && <Button className="w-full" onClick={() => actions.onControl(artifact)}>Use as control</Button>}
        {origin && (
          <section className="space-y-2">
            <h3 className="text-xs font-medium text-muted-foreground">Expanded from</h3>
            <p className="text-sm break-words">{origin.idea}</p>
            {origin.idea_en && <p className="text-sm break-words text-muted-foreground">{origin.idea_en}</p>}
            <p className="text-xs font-medium text-muted-foreground tabular-nums">
              {origin.provider} · {origin.model}{origin.variant !== undefined && ` · variant ${origin.variant + 1}`}
            </p>
            {origin.fixed && origin.fixed.length > 0 && (
              <p className="text-sm break-words">
                <span className="text-xs font-medium text-muted-foreground">Fixed </span>
                {origin.fixed.map(([from, to]) => `${from} → ${to}`).join(', ')}
              </p>
            )}
            {origin.repaired && origin.repaired.length > 0 && (
              <p className="text-sm break-words">
                <span className="text-xs font-medium text-muted-foreground">Repaired </span>
                {origin.repaired.map(([from, to]) => `${from} → ${to}`).join(', ')}
              </p>
            )}
            {origin.dropped && origin.dropped.length > 0 && (
              <p className="text-sm break-words">
                <span className="text-xs font-medium text-muted-foreground">Dropped </span>
                {origin.dropped.map(([tag, reason]) => `${tag} (${reason})`).join(', ')}
              </p>
            )}
            {origin.rare && origin.rare.length > 0 && (
              <p className="text-sm break-words">
                <span className="text-xs font-medium text-muted-foreground">Rare </span>
                {origin.rare.map(([tag, posts]) => `${tag} (${posts} posts)`).join(', ')}
              </p>
            )}
            {adherence && (
              <p className="text-sm tabular-nums" title={adherence.outside.length ? `Outside: ${adherence.outside.map(tagLabel).join(', ')}` : undefined}>
                <span className="text-xs font-medium text-muted-foreground">Adherence </span>
                {adherence.found.length} / {adherence.found.length + adherence.missed.length} requested tags found
                {adherence.outside.length > 0 && ` · ${adherence.outside.length} outside the tagger's vocabulary`}
              </p>
            )}
            {adherence && adherence.missed.length > 0 && (
              <p className="text-sm break-words">
                <span className="text-xs font-medium text-muted-foreground">Missed </span>
                {adherence.missed.map(tagLabel).join(', ')}
              </p>
            )}
            <Button variant="secondary" className="w-full" onClick={() => expandAgain(origin)}>Expand again</Button>
          </section>
        )}
        {cast.length > 0 && (
          <section className="space-y-2">
            <h3 className="text-xs font-medium text-muted-foreground">Characters</h3>
            <ul className="flex flex-wrap gap-2">
              {cast.map((m) => (
                <li key={m.id} title={m.tags} className="flex h-7 items-center gap-1.5 rounded-[6px] border bg-card pr-2 pl-1 text-xs font-medium">
                  <CharacterThumb character={characters.find((c) => c.id === m.id)} className="size-5 rounded-[3px]" />
                  {m.name}
                </li>
              ))}
            </ul>
          </section>
        )}
        {loras.length > 0 && (
          <section className="space-y-2">
            <h3 className="text-xs font-medium text-muted-foreground">LoRAs</h3>
            <ul className="space-y-1">
              {loras.map((l) => {
                const pinned = known.find((k) => k.name === l.name)?.preview_artifact_id === artifact.id
                return (
                  <li key={l.name} className="flex items-center gap-2 text-sm">
                    <span className="min-w-0 truncate" title={l.name}>{loraLabel(l.name)}</span>
                    <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                      {wan ? `H ${l.strength_high ?? 1} · L ${l.strength_low ?? 1}` : `M ${l.strength_model ?? 1} · TE ${l.strength_te ?? 1}`}
                    </span>
                    <Button variant="ghost" size="sm" className="ml-auto shrink-0 text-sm" disabled={pinned} onClick={() => setPreview(l.name)}>
                      {pinned ? 'Preview' : 'Set as preview'}
                    </Button>
                  </li>
                )
              })}
            </ul>
          </section>
        )}
        <Tags artifact={artifact} onTag={onTag} />
        <dl className="space-y-3">
          {params.map(([k, v]) => (
            <div key={k} className="space-y-0.5">
              <dt className="text-xs font-medium text-muted-foreground">{k}</dt>
              <dd className="text-sm break-words tabular-nums">{typeof v === 'object' && v !== null ? (Array.isArray(v) ? v.join(', ') : JSON.stringify(v)) : String(v)}</dd>
            </div>
          ))}
        </dl>
      </div>
    </>
  )
}

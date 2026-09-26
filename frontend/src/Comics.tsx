import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Download, ImageUp, Plus, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, baseUrl, errorText, onEvent, posterUrl } from './api'
import type { components } from './api/schema'
import { dirty, H, land, lineLength, MAX_LINE, MAX_PAGES, rebase, W, type Doc, type Page } from './comic/doc'
import { PageCanvas, type Target } from './comic/PageCanvas'
import { Button } from './components/ui/button'
import { Input } from './components/ui/input'
import { Textarea } from './components/ui/textarea'
import { advance, type JobState } from './jobState'

type Summary = components['schemas']['EpisodeSummary']
type Stage = components['schemas']['PanelStage']
/** The episode as GET /comics/{id} returns it, its pages typed. */
type Episode = Omit<components['schemas']['EpisodeDoc'], 'pages'> & Doc

const episodesQuery = { queryKey: ['comics'], queryFn: async () => (await api.GET('/comics')).data! }
const detail = (e: unknown) => errorText((e as { detail?: unknown } | undefined)?.detail)

/** Episodes, newest first; one opens in the editor. */
export function Comics() {
  const { data: episodes = [], isSuccess } = useQuery(episodesQuery)
  const [open, setOpen] = useState<string | null>(null)
  if (open) return <Editor key={open} id={open} onBack={() => setOpen(null)} />
  return (
    <div className="h-full space-y-3 overflow-y-auto px-4 pb-8">
      <NewEpisode onCreated={setOpen} />
      {isSuccess && episodes.length === 0 ? (
        <p className="pt-24 text-center text-sm text-muted-foreground">No episodes yet. Name one above and create it.</p>
      ) : (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-3">
          {episodes.map((e: Summary) => (
            <li key={e.id}>
              <button
                type="button"
                className="flex size-full flex-col gap-1 rounded-[10px] border bg-card p-3 text-left hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setOpen(e.id)}
              >
                <span className="text-sm break-words">{e.title}</span>
                <span className="text-xs font-medium text-muted-foreground tabular-nums">
                  {e.page_count} page{e.page_count === 1 ? '' : 's'} · {new Date(e.updated_at).toLocaleString()}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function NewEpisode({ onCreated }: { onCreated: (id: string) => void }) {
  const qc = useQueryClient()
  const [title, setTitle] = useState('')
  const [pages, setPages] = useState(4)
  const [error, setError] = useState<string | null>(null)
  async function create() {
    setError(null)
    const { data, error: e } = await api.POST('/comics', { body: { title, page_count: pages } })
    if (e || !data) return setError(detail(e))
    qc.invalidateQueries({ queryKey: episodesQuery.queryKey })
    onCreated(data.id)
  }
  return (
    <form noValidate className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); void create() }}>
      <label className="flex min-w-48 flex-1 flex-col gap-1.5 sm:max-w-80">
        <span className="text-xs font-medium text-muted-foreground">Title</span>
        <Input value={title} className="h-8 text-sm" placeholder="A new episode" onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label className="flex w-24 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Pages (1–{MAX_PAGES})</span>
        <Input type="number" min={1} max={MAX_PAGES} value={pages} className="h-8 text-sm tabular-nums" onChange={(e) => setPages(Number(e.target.value))} />
      </label>
      <Button type="submit" size="sm" className="text-sm" disabled={!title.trim()}><Plus />New episode</Button>
      {error && <p role="alert" className="w-full text-xs font-medium text-destructive">{error}</p>}
    </form>
  )
}

/** The canvas width that fits both the column and the window's height. */
function useFitWidth() {
  // A callback ref: the column appears only once the episode has loaded.
  const [el, ref] = useState<HTMLDivElement | null>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    if (!el) return
    const fit = () => setWidth(Math.floor(Math.min(el.clientWidth, ((window.innerHeight - 120) * W) / H)))
    fit()
    const ro = new ResizeObserver(fit)
    ro.observe(el)
    window.addEventListener('resize', fit)
    return () => { ro.disconnect(); window.removeEventListener('resize', fit) }
  }, [el])
  return [ref, width] as const
}

function Editor({ id, onBack }: { id: string; onBack: () => void }) {
  const qc = useQueryClient()
  // `base` is the last document the server sent, `draft` what the form shows (base + local edits).
  const [doc, setDoc] = useState<{ base: Episode; draft: Episode } | null>(null)
  const [conflict, setConflict] = useState(false)
  const [note, setNote] = useState<{ text: string; error: boolean } | null>(null)
  const [pageIx, setPageIx] = useState(0)
  const [selected, setSelected] = useState<Target | null>(null)
  const [preview, setPreview] = useState<{ page: string; svg: string } | null>(null) // the last one that drew
  const [jobs, setJobs] = useState<Map<number, JobState>>(new Map())
  const [exports, setExports] = useState<{ id: string; page: number }[]>([])
  const [busy, setBusy] = useState(false)
  const [canvasRef, width] = useFitWidth()
  // The draft a pending save sent: a reload that reads it back before the save's response is
  // our own write, not another window's.
  const sending = useRef<Episode | null>(null)

  const reload = useCallback(async (discard = false) => {
    const { data } = await api.GET('/comics/{id}', { params: { path: { id } } })
    if (!data) return
    const server = data as Episode
    if (discard) setConflict(false)
    setDoc((d) => {
      if (!d || discard) return { base: server, draft: server }
      const draft = rebase(d.base, d.draft, server) ?? (sending.current && rebase(sending.current, d.draft, server))
      if (!draft) {
        setConflict(true)
        return d
      }
      return { base: server, draft }
    })
  }, [id])
  useEffect(() => void reload(), [reload])

  // Comic jobs' progress from the events; a comic job's end re-reads the episode.
  useEffect(
    () =>
      onEvent((e) => {
        if (e.type === 'resync') return void reload()
        if (e.type !== 'job.updated' || !e.pipeline.startsWith('comic.')) return
        const seen = { status: e.status, progress: e.progress }
        setJobs((prev) => advance(prev.has(e.id) ? prev : new Map(prev).set(e.id, seen), e.id, seen))
        if (['done', 'failed', 'cancelled'].includes(e.status)) void reload()
      }),
    [reload],
  )

  const page = doc?.draft.pages[pageIx]
  // The preview is the backend's SVG of the draft page, the same one an export renders.
  const pageKey = page ? JSON.stringify(page) : ''
  const [previewError, setPreviewError] = useState<string | null>(null)
  useEffect(() => {
    if (!pageKey) return
    const aborted = new AbortController() // a newer edit or another page replaces this preview
    const t = setTimeout(async () => {
      try {
        const r = await fetch(`${baseUrl}/comics/${id}/preview`, {
          method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ page: JSON.parse(pageKey) }),
          signal: aborted.signal,
        })
        const body = r.ok ? await r.text() : detail(await r.json())
        if (aborted.signal.aborted) return
        if (r.ok) {
          setPreview({ page: JSON.parse(pageKey).id, svg: body })
          setPreviewError(null)
        } else {
          setPreviewError(body)
        }
      } catch (e) {
        if (!aborted.signal.aborted) setPreviewError(String(e))
      }
    }, 250)
    return () => {
      clearTimeout(t)
      aborted.abort()
    }
  }, [pageKey, id])

  if (!doc || !page) return <p className="p-4 text-sm text-muted-foreground">Opening the episode…</p>
  const { base, draft } = doc
  const changed = dirty(base, draft)
  const edit = (change: (p: Page) => Page) =>
    setDoc((d) => d && { ...d, draft: { ...d.draft, pages: d.draft.pages.map((p, i) => (i === pageIx ? change(p) : p)) } })

  /** Save when there is something to save; the revision to act on next. */
  async function save(): Promise<number | null> {
    if (!doc || !changed) return base.revision
    sending.current = draft
    const { data, error, response } = await api.PATCH('/comics/{id}', {
      params: { path: { id } },
      body: { expected_revision: base.revision, pages: draft.pages, title: draft.title },
    }).finally(() => (sending.current = null))
    if (response.status === 409) {
      setConflict(true)
      return null
    }
    if (error || !data) {
      setNote({ text: detail(error), error: true })
      return null
    }
    const server = data as Episode
    setDoc((d) => d && { base: server, draft: land(draft, d.draft, server) }) // typing went on meanwhile
    qc.invalidateQueries({ queryKey: episodesQuery.queryKey })
    return data.revision
  }

  async function act(fn: () => Promise<void>) {
    setBusy(true)
    setNote(null)
    try {
      await fn()
    } finally {
      setBusy(false)
    }
  }

  const renderPanel = (panelId: string) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id } },
      body: { expected_revision: revision, request_id: crypto.randomUUID(), stage: 'render', panel_ids: [panelId] },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    // Its events can beat this response; never step an entry they already advanced back.
    setJobs((prev) => (prev.has(data.job_id) ? prev : new Map(prev).set(data.job_id, { status: 'queued', progress: 0 })))
    await reload()
  })

  const importImage = (panelId: string, file: File) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const form = new FormData()
    form.append('file', file, file.name)
    form.append('panel_id', panelId)
    form.append('expected_revision', String(revision))
    const r = await fetch(`${baseUrl}/comics/${id}/imports`, { method: 'POST', body: form })
    const body = await r.json()
    if (!r.ok) return setNote({ text: detail(body), error: true })
    const server = body as Episode
    setDoc((d) => d && { base: server, draft: land(draft, d.draft, server) })
  })

  const exportPage = () => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/exports', {
      params: { path: { id } },
      body: { expected_revision: revision, format: 'png', page_ids: [page.id] },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    setExports((xs) => [...data.map((x) => ({ id: x.id, page: page.index + 1 })), ...xs])
    for (const x of data) {
      const a = document.createElement('a')
      a.href = `${baseUrl}/comics/${id}/exports/${x.id}`
      a.download = ''
      a.click()
    }
    setNote({ text: `Exported page ${page.index + 1} · ${W} × ${H}`, error: false })
  })

  const focusField = (t: Target) => {
    setSelected(t)
    document.getElementById(`field-${t.id}`)?.focus()
  }

  return (
    <div className="flex h-full flex-col gap-3 overflow-y-auto px-4 pb-8 lg:flex-row lg:overflow-hidden">
      <aside className="flex shrink-0 flex-col gap-2 lg:w-40 lg:overflow-y-auto">
        <Button variant="ghost" size="sm" className="self-start text-sm" onClick={onBack}><ArrowLeft />Comics</Button>
        <Input
          aria-label="Title"
          value={draft.title}
          className="h-8 text-sm"
          onChange={(e) => setDoc((d) => d && { ...d, draft: { ...d.draft, title: e.target.value } })}
        />
        <p className="text-xs font-medium text-muted-foreground">Pages, read right to left</p>
        <ol className="flex flex-wrap gap-2 lg:flex-col">
          {draft.pages.map((p, i) => {
            const art = p.panels[0]?.image_id
            return (
              <li key={p.id}>
                <button
                  type="button"
                  aria-current={i === pageIx ? 'page' : undefined}
                  className="flex items-center gap-2 rounded-[6px] p-1 pr-2 text-left text-xs font-medium text-muted-foreground hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-[current=page]:bg-muted aria-[current=page]:text-foreground lg:w-full"
                  onClick={() => { setPageIx(i); setSelected(null) }}
                >
                  <span className="grid h-10 w-7 shrink-0 place-items-center overflow-hidden rounded-[4px] bg-card">
                    {art != null && <img src={posterUrl(art)} alt="" className="size-full object-cover" />}
                  </span>
                  <span className="tabular-nums">{i + 1} · {p.side}</span>
                </button>
              </li>
            )
          })}
        </ol>
      </aside>

      <div ref={canvasRef} className="flex min-w-0 flex-1 flex-col items-center gap-2">
        {width > 0 && (
          <div role="img" aria-label={`Page ${page.index + 1}, ${page.side} page`}>
            <PageCanvas key={page.id} svg={preview?.page === page.id ? preview.svg : null} page={page} width={width} selected={selected} onSelect={focusField} />
          </div>
        )}
        {previewError && <p role="alert" className="text-xs font-medium text-destructive">Preview: {previewError}</p>}
      </div>

      <section aria-label="Inspector" className="flex shrink-0 flex-col gap-4 lg:w-80 lg:overflow-y-auto">
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" className="text-sm" disabled={busy || !changed} onClick={() => void act(async () => { await save() })}>Save</Button>
          <Button size="sm" variant="secondary" className="text-sm" disabled={busy} onClick={() => void exportPage()}><Download />Export PNG</Button>
          <span className="text-xs font-medium text-muted-foreground tabular-nums">{changed ? 'unsaved' : `saved · rev ${base.revision}`}</span>
        </div>
        {conflict && (
          <div role="alert" className="space-y-2 rounded-[6px] border border-destructive/50 p-2 text-xs font-medium text-destructive">
            <p>This episode was changed elsewhere. Reloading discards the edits made here.</p>
            <Button size="sm" variant="secondary" className="text-sm" onClick={() => void reload(true)}>Reload</Button>
          </div>
        )}
        {/* Always in the layout, so a note coming or going never moves the fields below it. */}
        <p role={note?.error ? 'alert' : 'status'} className={`-mt-2 min-h-4 text-xs font-medium ${note?.error ? 'text-destructive' : 'text-muted-foreground'}`}>{note?.text}</p>

        {page.panels.map((p, n) => (
          <PanelFields
            key={p.id}
            label={page.panels.length > 1 ? `Panel ${n + 1}` : 'Panel'}
            prompt={p.prompt}
            imageId={p.image_id}
            fieldId={`field-${p.id}`}
            stage={base.panels[p.id]}
            job={base.panels[p.id] ? jobs.get(base.panels[p.id].job_id) : undefined}
            busy={busy}
            onPrompt={(prompt) => edit((pg) => ({ ...pg, panels: pg.panels.map((q) => (q.id === p.id ? { ...q, prompt } : q)) }))}
            onRender={() => void renderPanel(p.id)}
            onImport={(f) => void importImage(p.id, f)}
          />
        ))}

        {page.bubbles.map((b, n) => (
          <label key={b.id} className="flex flex-col gap-1.5">
            <span className="flex text-xs font-medium text-muted-foreground">
              {page.bubbles.length > 1 ? `Line ${n + 1}` : 'Line'} (Enter breaks the line)
              <span className={`ml-auto tabular-nums ${lineLength(b.text) > MAX_LINE ? 'text-destructive' : ''}`}>{lineLength(b.text)}/{MAX_LINE}</span>
            </span>
            <Textarea
              id={`field-${b.id}`}
              rows={3}
              value={b.text}
              placeholder="대사를 입력하세요"
              className="min-h-16 resize-none text-sm"
              onFocus={() => setSelected({ kind: 'bubble', id: b.id })}
              onChange={(e) => edit((pg) => ({ ...pg, bubbles: pg.bubbles.map((q) => (q.id === b.id ? { ...q, text: e.target.value } : q)) }))}
            />
          </label>
        ))}

        {page.sfx.map((s) => {
          const setSfx = (patch: Partial<typeof s>) =>
            edit((pg) => ({ ...pg, sfx: pg.sfx.map((q) => (q.id === s.id ? { ...q, ...patch } : q)) }))
          return (
            <fieldset key={s.id} className="flex flex-col gap-1.5">
              <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Sound effect (bold, outlined)</legend>
              <Input
                id={`field-${s.id}`}
                aria-label="Sound effect text"
                value={s.text}
                maxLength={12}
                placeholder="쾅!"
                className="h-8 text-sm"
                onFocus={() => setSelected({ kind: 'sfx', id: s.id })}
                onChange={(e) => setSfx({ text: e.target.value })}
              />
              <div className="flex gap-2">
                <label className="flex flex-1 flex-col gap-1.5">
                  <span className="text-xs font-medium text-muted-foreground">Size (px)</span>
                  <Input type="number" min={24} max={400} value={s.size} className="h-8 text-sm tabular-nums" onChange={(e) => setSfx({ size: Number(e.target.value) })} />
                </label>
                <label className="flex flex-1 flex-col gap-1.5">
                  <span className="text-xs font-medium text-muted-foreground">Rotation (°)</span>
                  <Input type="number" min={-180} max={180} value={s.rotation} className="h-8 text-sm tabular-nums" onChange={(e) => setSfx({ rotation: Number(e.target.value) })} />
                </label>
              </div>
            </fieldset>
          )
        })}

        {exports.length > 0 && (
          <ul aria-label="Exports" className="space-y-1 text-xs font-medium">
            {exports.map((x) => (
              <li key={x.id}><a className="text-muted-foreground underline hover:text-foreground" href={`${baseUrl}/comics/${id}/exports/${x.id}`}>Page {x.page} PNG</a></li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}

function PanelFields({ label, prompt, imageId, fieldId, stage, job, busy, onPrompt, onRender, onImport }: {
  label: string
  prompt: string
  imageId: number | null
  fieldId: string
  stage?: Stage
  job?: JobState
  busy: boolean
  onPrompt: (v: string) => void
  onRender: () => void
  onImport: (f: File) => void
}) {
  const file = useRef<HTMLInputElement>(null)
  const running = stage?.status === 'running'
  const status = running
    ? job?.status === 'running' ? `Rendering ${Math.round(job.progress * 100)}%` : 'Queued'
    : stage?.status === 'failed' ? `Failed: ${stage.error ?? 'unknown error'}`
    : stage?.status === 'cancelled' ? 'Cancelled'
    : stage?.status === 'stale' ? 'The prompt changed since this image was made'
    : imageId != null ? `Image #${imageId}` : 'No image yet'
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={fieldId} className="text-xs font-medium text-muted-foreground">{label} prompt</label>
      <Textarea id={fieldId} rows={4} value={prompt} placeholder="1girl, cafe, holding cup, window light, …" className="min-h-20 resize-none text-sm" onChange={(e) => onPrompt(e.target.value)} />
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" className="text-sm" disabled={busy || running || !prompt.trim()} onClick={onRender}>Render</Button>
        <Button size="sm" variant="ghost" className="text-sm" disabled={busy || running} onClick={() => file.current?.click()}><ImageUp />Image file</Button>
        <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) onImport(f); e.target.value = '' }} />
      </div>
      <div className={`relative flex h-7 items-center gap-2 overflow-hidden rounded-[6px] border pl-3 text-xs font-medium tabular-nums ${stage?.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>
        {running && <span aria-hidden className="absolute inset-y-0 left-0 bg-primary/25 transition-[width] duration-300" style={{ width: `${(job?.progress ?? 0) * 100}%` }} />}
        <span role="status" className="relative truncate" title={stage?.error ?? undefined}>{status}</span>
        {running && stage && (
          <button type="button" aria-label={`Cancel job ${stage.job_id}`} className="relative ml-auto grid h-7 w-7 place-items-center hover:text-foreground"
            onClick={() => void api.DELETE('/jobs/{id}', { params: { path: { id: stage.job_id } } })}>
            <X className="size-3.5" />
          </button>
        )}
      </div>
    </div>
  )
}

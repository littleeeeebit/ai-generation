import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowLeft, ArrowLeftRight, ArrowUp, Blend, Check, Crosshair, Download, FlipHorizontal2, ImageUp, LayoutGrid, LockOpen, Maximize2, MessageSquare, Palette, Plus, Redo2, RefreshCw, RotateCcw, ScanFace, Sparkles, Trash2, Undo2, X } from 'lucide-react'
import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { api, baseUrl, errorText, locationsQuery, loraLabel, MAX_CONTROLS, onEvent, posesQuery, posterUrl, runJob, type Location, type Provider } from '../api'
import type { components } from '../api/schema'
import { CharacterChips } from '../CharacterChips'
import { ControlChips } from '../ControlChips'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { Textarea } from '../components/ui/textarea'
import { LlmPicker } from '../ExpandControls'
import { advance, type JobState } from '../jobState'
import {
  addLine, addPanel, applyLayout, blankPage, panelsBeyond, bounds, clampBox, clampPoint, differences, dirty, draftHash, editLine, EMOTION_FONT, EMOTIONS, emptyHistory,
  estimateText, type Estimate,
  fitPolygon, FONTS, H, inOrder, insertVertex, land, lineLength, linesToRemoveFirst, MAX_PAGES, MAX_PANELS, MAX_SCENES, MAX_SFX, MAX_VERTICES, MIN_VERTICES,
  hinted, moveLine, newSfx, owners, panelState, previewBalloon, prune, rebase, remember, removeLine, removePanel, removeScene, renderInputs, renumber, reorderPanel, setBleed, SIDES, staged,
  RUN_STAGES, seconds, step, unlink, W, withFrame, withOwned, DEFAULT_POSE, artRect, onArt, ofArt, speakers as speakersOf, cast as castOf, MAX_REGIONS, type SpeakerAnchor, DEFAULT_SCENE_COLOUR, colourMode, entryLabel, UNIFY_STRENGTH, unifyTargets, upscaleTargets, type UnifySettings, type UpscaleSettings, type SceneColour, type Box, type Bubble, type ColourMode, type Doc, type FontId, type History, type Line, type Page, type Panel,
  type PanelPose,
  type PanelState, type Point, type Scene, type Settings, type Sfx, type Snapshot, PROVIDER_NAME, type Provider as Chooser,
} from './doc'
import { CandidatePicker } from './CandidatePicker'
import { ExportPanel } from './ExportPanel'
import { downloadFiles, runExport } from './exports'
import { LayoutPicker, Suggestions, type Filters, type Generated, type LayoutStage, type Template } from './LayoutPicker'
import { LocationThumb } from './Locations'
import { PageCanvas, type Change, type Lettered, type Occupancy, type Target } from './PageCanvas'
import { PoseCapture, Skeleton, type Entry, type Plan } from './PoseLibrary'
import { RunPanel } from './RunPanel'
import { ScriptEditor, type ScriptStep } from './ScriptEditor'

type Stage = components['schemas']['PanelStage']
type Refresh = components['schemas']['RefreshOut']
type Resolved = components['schemas']['Resolved']
type SceneColourView = components['schemas']['SceneColourView']
type PanelColourView = components['schemas']['PanelColourView']
type PanelUnifyView = components['schemas']['PanelUnifyView']
type UnifyRun = components['schemas']['UnifyRun']
type PanelUpscaleView = components['schemas']['PanelUpscaleView']
type UpscaleRun = components['schemas']['UpscaleRun']
type PagePlacement = components['schemas']['PagePlacement']
type Placement = components['schemas']['Placement']
type PanelOccupancy = components['schemas']['PanelOccupancy']
type BubblesRun = components['schemas']['BubblesRun']
type PanelStaging = components['schemas']['PanelStaging']
type PanelMirror = components['schemas']['PanelMirror']
// bubbles.FACE_GROW and BODY_GROW: the canvas draws the boxes placement avoids, grown as it grows them.
const FACE_GROW = 0.1
const BODY_GROW = 0.05
/** What a placement flag means, as the line inspector says it (bubbles.place). */
const ATTENTION: Record<Placement['attention'][number], string> = {
  unknown_speaker: 'No tail: the speaker has no anchor here',
  collision: 'Covers a face, another balloon, or reads out of order: move it',
  overflow: "Doesn't fit the panel even at 24 px: shorten the line or enlarge the panel",
  uncertain_detection: 'Detection may have missed someone: check the art, protect what was missed',
}
/** The episode as GET /comics/{id} returns it, its pages typed. */
export type Episode = Omit<components['schemas']['EpisodeDoc'], 'pages' | 'settings' | 'scenes'> & Doc

const detail = (e: unknown) => errorText((e as { detail?: unknown } | undefined)?.detail)
const snapshot = (d: Doc): Snapshot => ({ title: d.title, settings: d.settings, pages: d.pages, scenes: d.scenes })
/** Native selects, sized as the inspector's inputs. */
const SELECT = 'h-8 w-full min-w-0 rounded-lg border border-input bg-background px-2.5 text-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none'
const EMOTION_LABEL: Record<Line['emotion'], string> = { normal: 'Normal', shout: 'Shout', thought: 'Thought', whisper: 'Whisper', narration: 'Narration' }
// What leaves the machine, said where the choice is made.
const EXPAND_WITH: Record<Provider, string> = {
  gemini: "Gemini (sends each panel's tags to Google)", deepseek: "DeepSeek (sends each panel's tags to DeepSeek, China)", local: 'Local (stays on this PC)',
}
const MODE_LABEL: Record<ColourMode, string> = { colour: 'Colour', monochrome: 'Monochrome' }
// How comic.crop placed a continuation's cut (service.crop_box), as the last-source row says it.
const CROP_PLACED: Record<string, string> = { faces: 'around its faces ', focus: 'on your point ', centre: 'at the centre (no face found) ' }
const CANDIDATE_READ_MS = 3000 // how often a running render's episode is re-read for its candidates

/** What a panel's stage reads as, on its frame and in the object list. */
const BADGE: Record<string, string> = {
  running: 'rendering', cancelling: 'cancelling', review: 'to review', accepted: 'accepted', stale: 'stale', failed: 'failed', cancelled: 'cancelled',
}
/** A failed or cancelled rerun leaves the older image on the panel: say when it no longer fits. */
const badge = (s: PanelState) => BADGE[s.status] + ((s.status === 'failed' || s.status === 'cancelled') && s.imageStale ? ' · stale' : '')

/** The canvas width that fits both the column and the window's height. */
function useFitWidth() {
  // A callback ref: the column appears only once the episode has loaded.
  const [el, ref] = useState<HTMLDivElement | null>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    if (!el) return
    const fit = () => setWidth(Math.floor(Math.min(el.clientWidth, ((window.innerHeight - 156) * W) / H)))
    fit()
    const ro = new ResizeObserver(fit)
    ro.observe(el)
    window.addEventListener('resize', fit)
    return () => { ro.disconnect(); window.removeEventListener('resize', fit) }
  }, [el])
  return [ref, width] as const
}

export function EpisodeEditor({ id, onBack }: { id: string; onBack: () => void }) {
  const qc = useQueryClient()
  // `base` is the last document the server sent, `draft` what the editor shows (base + local
  // edits), `history` the local undo stack: saved state is what a reload trusts, not this.
  const [doc, setDoc] = useState<{ base: Episode; draft: Episode; history: History } | null>(null)
  // Another window saved: its document, until the user keeps theirs or loads it.
  const [conflict, setConflict] = useState<Episode | null>(null)
  const [stash, setStash] = useState<Snapshot | null>(null) // the draft set aside by "Load theirs"
  const [note, setNote] = useState<{ text: string; error: boolean } | null>(null)
  const [shownPage, setPageIx] = useState(0)
  const [view, setView] = useState<'pages' | 'script' | 'run'>('pages')
  const [scriptStep, setScriptStep] = useState<ScriptStep>('beats')
  // The Beats form's draft: the Script view edits it, a run (phase 23) can start from it.
  const [beatsDraft, setBeatsDraft] = useState<components['schemas']['BeatsInput'] | null>(null)
  const [selected, setSelectedObject] = useState<Target | null>(null)
  // The inspector shows the selected object, or a scene, or a sheet refresh to confirm: one at a time.
  const [sceneId, setSceneId] = useState<string | null>(null)
  const [refresh, setRefresh] = useState<Refresh | null>(null)
  const [picking, setPicking] = useState<Filters | null>(null) // the layout library replaces the inspector
  const [placing, setPlacing] = useState<string | null>(null) // the speaker whose anchor the next click on the page places
  const setSelected = useCallback((t: Target | null) => { setSelectedObject(t); setSceneId(null); setRefresh(null); setPicking(null); setPlacing(null) }, [])
  const showScene = (sid: string) => { setSelectedObject(null); setRefresh(null); setPicking(null); setSceneId(sid) }
  const { data: locations = [] } = useQuery(locationsQuery)
  // The last preview that drew, with its panels' input hashes (what an unsaved edit makes stale),
  // the render inputs they were made from (a hash counts only while those still hold) and each
  // panel's request as a render would send it.
  const [preview, setPreview] = useState<{
    key: string; balloon_art: Record<string, Bubble['generated']>
    page: string; sheets: string; svg: string; hashes: Record<string, string>; inputs: Record<string, string>; lettered: Record<string, Lettered>
    resolved: Record<string, Resolved>; problems: string[]
  } | null>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [jobs, setJobs] = useState<Map<number, JobState>>(new Map())
  const [busy, setBusy] = useState(false)
  const [canvasRef, width] = useFitWidth()
  // The draft a pending save sent: a reload that reads it back before the save's response is
  // our own write, not another window's.
  const sending = useRef<Episode | null>(null)

  /** A server document joining the editor: the draft keeps its edits on it when only the server's
   *  own fields changed, otherwise the choice between the two goes to the user. */
  const absorb = useCallback((server: Episode) => {
    setDoc((d) => {
      if (!d) return { base: server, draft: server, history: emptyHistory }
      const draft = rebase(d.base, d.draft, server) ?? (sending.current && rebase(sending.current, d.draft, server))
      if (!draft) {
        setConflict(server)
        return d
      }
      return { ...d, base: server, draft }
    })
  }, [])

  const reload = useCallback(async () => {
    const { data } = await api.GET('/comics/{id}', { params: { path: { id } } })
    if (data) absorb(data as Episode)
  }, [id, absorb])
  useEffect(() => void reload(), [reload])

  // Comic jobs' progress from the events; a comic job's end re-reads (and so reconciles) the episode.
  // A running render or unifying pass is re-read every few seconds too, so its candidates (a pass's
  // finished panels and the one it is on) show as they are recorded;
  // an event inside that window is read once it ends, so a phase begun after the last event (scoring
  // on the CPU sends none) still shows.
  const lastRead = useRef(0)
  const trailing = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => {
    const off = onEvent((e) => {
      if (e.type === 'resync') return void reload()
      if (e.type !== 'job.updated' || !e.pipeline.startsWith('comic.')) return
      const seen = { status: e.status, progress: e.progress }
      setJobs((prev) => advance(prev.has(e.id) ? prev : new Map(prev).set(e.id, seen), e.id, seen))
      if (['done', 'failed', 'cancelled'].includes(e.status)) void reload()
      // ponytail: a timed re-read, one GET per CANDIDATE_READ_MS while rendering; an event per recorded candidate if that shows
      else if (['comic.render', 'comic.unify', 'comic.upscale', 'comic.balloon_art'].includes(e.pipeline) && !trailing.current) {
        const wait = Math.max(0, lastRead.current + CANDIDATE_READ_MS - Date.now())
        trailing.current = setTimeout(() => {
          trailing.current = undefined
          lastRead.current = Date.now()
          void reload()
        }, wait)
      }
    })
    return () => { off(); clearTimeout(trailing.current); trailing.current = undefined }
  }, [reload])

  // The page shown, kept within the pages there are (an undo or another window can remove one).
  const pageIx = Math.min(shownPage, Math.max(0, (doc?.draft.pages.length ?? 1) - 1))
  const page = doc?.draft.pages[pageIx]
  // The preview is the backend's SVG of the draft page, the same one an export renders, with the
  // draft scenes and settings: a scene edit or a colour mode changes what the page's panels render with.
  // Every draft page goes too (phase 19.5): a derived staging reads who speaks first across the
  // scene, so an edit on another page can move this page's render hints.
  const pageKey = page ? JSON.stringify({ page, pages: doc!.draft.pages, scenes: doc!.draft.scenes, settings: doc!.draft.settings }) : ''
  const everyDraft = doc ? doc.draft.pages.flatMap((pg) => inOrder(pg.panels)) : []
  // What the preview reads from the server beyond the draft page, which changes its hashes and what a
  // render may draw from with no edit here: the episode's sheet copies (a refresh), and every saved
  // panel's image and run (a panel continues from one that may sit on another page), and the pose
  // library (an Auto panel takes whatever fits it now), and each panel's stored colour match: the
  // preview draws it under the draft's settings, so the saved `shown_id` (under the saved ones) can
  // miss a match the draft would show; the same for each panel's stored unifying pass (phase 18) and
  // its stored upscale (phase 21).
  const library = useQuery(posesQuery)
  const sheetsKey = doc ? JSON.stringify([doc.base.sheets.map((s) => s.hash), doc.base.pages.map((pg) => pg.panels.map((q) => q.image_id)),
    Object.entries(doc.base.panels).map(([k, s]) => [k, s.status, s.input_hash, s.detail_stale, s.source_stale]),
    library.data?.map((e) => [e.id, e.revision]), Object.entries(doc.base.colour).map(([k, t]) => [k, t.result?.hash ?? null, t.result?.matched_id ?? null]),
    Object.entries(doc.base.unify).map(([k, u]) => [k, u.result?.hash ?? null, u.result?.unified_id ?? null]),
    Object.entries(doc.base.upscale).map(([k, u]) => [k, u.result?.hash ?? null, u.result?.output_id ?? null, u.result?.status ?? null])]) : ''
  const previewKey = JSON.stringify([id, pageKey, sheetsKey])
  useEffect(() => {
    if (!pageKey) return
    const aborted = new AbortController() // a newer edit or another page replaces this preview
    const t = setTimeout(async () => {
      try {
        const r = await fetch(`${baseUrl}/comics/${id}/preview`, {
          method: 'POST', headers: { 'content-type': 'application/json' }, body: pageKey, signal: aborted.signal,
        })
        const body = await r.json()
        if (aborted.signal.aborted) return
        if (r.ok) {
          const { page: sent, pages, scenes, settings }: { page: Page; pages: Page[]; scenes: Scene[]; settings: Settings } = JSON.parse(pageKey)
          const all = pages.flatMap((pg) => inOrder(pg.panels))
          const inputs = Object.fromEntries(sent.panels.map((p) => [p.id, renderInputs(p, scenes, settings, hinted(p, scenes, all))]))
          const lettered = Object.fromEntries((body.objects as Lettered[]).map((o) => [o.id, o]))
          setPreview({ key: previewKey, balloon_art: body.balloon_art, page: sent.id, sheets: sheetsKey, svg: body.svg, hashes: body.input_hashes, inputs, lettered, resolved: body.resolved, problems: body.problems })
          setPreviewError(null)
        } else {
          setPreviewError(detail(body))
        }
      } catch (e) {
        if (!aborted.signal.aborted) setPreviewError(String(e))
      }
    }, 250)
    return () => {
      clearTimeout(t)
      aborted.abort()
    }
  }, [pageKey, sheetsKey, id, previewKey])

  /** One edit to the draft, remembered for undo; edits sharing `key` within a second are one command.
   *  A continuation to a panel the edit deleted goes with it, and so does a scene's staging of
   *  someone its panels no longer draw. */
  const change = useCallback((fn: (d: Episode) => Episode, key: string | null = null) =>
    setDoc((d) => {
      if (!d) return d
      const next = fn(d.draft)
      return { ...d, draft: prune({ ...next, pages: unlink(next.pages) }), history: remember(d.history, snapshot(d.draft), key, Date.now()) }
    }), [])
  const editPage = useCallback((fn: (p: Page) => Page, key: string | null = null) =>
    change((d) => ({ ...d, pages: d.pages.map((p, i) => (i === pageIx ? fn(p) : p)) }), key), [change, pageIx])

  const travel = useCallback((from: 'past' | 'future') => setDoc((d) => {
    const moved = d && step(d.history, snapshot(d.draft), from)
    if (!d || !moved) return d
    return { ...d, history: moved[0], draft: withOwned(moved[1], d.draft) }
  }), [])

  // Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y outside text fields (they keep their own undo), while the pages
  // are what is shown: the script view never undoes a page edit it cannot show.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (view !== 'pages' || !(e.ctrlKey || e.metaKey) || t.closest('input, textarea, [contenteditable]')) return
      const k = e.key.toLowerCase()
      if (k === 'z' || k === 'y') {
        e.preventDefault()
        travel(k === 'y' || e.shiftKey ? 'future' : 'past')
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [travel, view])

  if (!doc || !page) return <p className="p-4 text-sm text-muted-foreground">Opening the episode…</p>
  const { base, draft, history } = doc
  const changed = dirty(base, draft)

  /** Save when there is something to save (`next`: a draft an action just made, not rendered yet);
   *  the revision to act on next. */
  async function save(next: Episode = draft): Promise<number | null> {
    if (!dirty(base, next)) return base.revision
    sending.current = next
    const { data, error, response } = await api.PATCH('/comics/{id}', {
      params: { path: { id } },
      body: { expected_revision: base.revision, pages: next.pages, title: next.title, settings: next.settings, scenes: next.scenes },
    }).finally(() => (sending.current = null))
    if (response.status === 409) {
      await reload() // shows what the other window saved, next to this draft
      return null
    }
    if (error || !data) {
      setNote({ text: detail(error), error: true })
      return null
    }
    const server = data as Episode
    setDoc((d) => d && { ...d, base: server, draft: land(next, d.draft, server) }) // typing went on meanwhile
    qc.invalidateQueries({ queryKey: ['comics'] }) // the episode list (Comics.tsx)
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

  /** Render the panel's candidates (the episode's count), or with `resume` finish its interrupted ones. */
  const renderPanel = (panelId: string, resume = false) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id } },
      body: { expected_revision: revision, request_id: crypto.randomUUID(), stage: 'render', panel_ids: [panelId], resume },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    // Its events can beat this response; never step an entry they already advanced back.
    setJobs((prev) => (prev.has(data.job_id) ? prev : new Map(prev).set(data.job_id, { status: 'queued', progress: 0 })))
    await reload()
  })

  const acceptPanel = (stage: Stage) => act(async () => {
    const revision = await save() // the accept is checked against what is stored
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/stages/{stage}/accept', {
      params: { path: { id, stage: 'render' } },
      body: { expected_revision: revision, run_id: stage.run_id, input_hash: stage.input_hash, replace: [], layouts: [] },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    absorb(data as Episode)
  })

  /** Keep another candidate as the panel's image: the server's field, so no save goes first. With
   *  face detail on, a candidate not detailed yet is detailed by a run first; keeping the kept one
   *  again redoes a stale detail. */
  const keepCandidate = (panelId: string, index: number) => act(async () => {
    const { data, error, response } = await api.POST('/comics/{id}/panels/{panel_id}/keep', {
      params: { path: { id, panel_id: panelId } },
      body: { expected_revision: base.revision, candidate_index: index },
    })
    if (response.status === 409) await reload() // a render or another window wrote meanwhile: shown now
    if (error || !data) return setNote({ text: detail(error), error: true })
    const s = data.panels[panelId]
    if (s?.status === 'running') setJobs((prev) => (prev.has(s.job_id) ? prev : new Map(prev).set(s.job_id, { status: 'queued', progress: 0 })))
    absorb(data as Episode)
  })

  /** Match a scene's colours (phase 17), with the scene's settings saved first. A run with nothing
   *  to compute (every panel left as rendered) queues no job. */
  const matchColours = (sceneId: string) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id } },
      body: { expected_revision: revision, request_id: crypto.randomUUID(), stage: 'colour', scene_ids: [sceneId] },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    const job = data.job_id
    if (job != null) setJobs((prev) => (prev.has(job) ? prev : new Map(prev).set(job, { status: 'queued', progress: 0 })))
    await reload()
  })

  /** The unifying pass (phase 18) over the named panels, with the draft saved first. */
  // The panels that need a pass (of `panelIds`, or all), chosen after the save from the episode as
  // saved: the draft may have deleted panels, or staled or restored passes, the last read predates.
  const unifyPanels = (panelIds?: string[]) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data: saved } = await api.GET('/comics/{id}', { params: { path: { id } } })
    if (!saved) return
    const ep = saved as Episode
    const ids = unifyTargets(ep.pages.flatMap((pg) => inOrder(pg.panels).map((p) => p.id)).filter((pid) => !panelIds || panelIds.includes(pid)),
      ep.unify, ep.settings.unify, ep.settings.unify).wanted
    if (!ids.length) return absorb(ep) // nothing left to pass; the status lines say so
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id } },
      body: { expected_revision: revision, request_id: crypto.randomUUID(), stage: 'unify', panel_ids: ids },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    const job = data.job_id
    if (job != null) setJobs((prev) => (prev.has(job) ? prev : new Map(prev).set(job, { status: 'queued', progress: 0 })))
    await reload()
  })

  /** Per-panel SeedVR2 (phase 21) over the named panels, with the draft saved first; the panels are
   *  chosen from the episode as saved (its overrides and sources), as Unify's are. */
  const upscalePanels = (panelIds?: string[]) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data: saved } = await api.GET('/comics/{id}', { params: { path: { id } } })
    if (!saved) return
    const ep = saved as Episode
    const ids = upscaleTargets(ep.pages.flatMap((pg) => inOrder(pg.panels).map((p) => p.id)).filter((pid) => !panelIds || panelIds.includes(pid)),
      ep.upscale).wanted
    if (!ids.length) return absorb(ep)
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id } },
      body: { expected_revision: revision, request_id: crypto.randomUUID(), stage: 'upscale', panel_ids: ids },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    const job = data.job_id
    if (job != null) setJobs((prev) => (prev.has(job) ? prev : new Map(prev).set(job, { status: 'queued', progress: 0 })))
    await reload()
  })

  /** Place the page's balloons (phase 19), with the draft saved first. Panels detected already
   *  (a text or anchor edit) are placed on the request: no job. */
  const placeBalloons = (pageId: string) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id } },
      body: { expected_revision: revision, request_id: crypto.randomUUID(), stage: 'bubbles', page_ids: [pageId] },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    const job = data.job_id
    if (job != null) setJobs((prev) => (prev.has(job) ? prev : new Map(prev).set(job, { status: 'queued', progress: 0 })))
    await reload()
  })

  const generateBalloon = (bubbleId: string) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id } },
      body: { expected_revision: revision, request_id: crypto.randomUUID(), stage: 'balloon_art', bubble_ids: [bubbleId] },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    if (data.job_id != null) setJobs((prev) => new Map(prev).set(data.job_id!, { status: 'queued', progress: 0 }))
    await reload()
    setNote({ text: 'Balloon artwork queued.', error: false })
  })
  const saveInterior = (bubbleId: string, polygon: Point[]) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/bubbles/{bubble_id}/interior', {
      params: { path: { id, bubble_id: bubbleId } }, body: { expected_revision: revision, polygon },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    absorb(data as Episode)
    setNote({ text: 'Manual interior saved; editable text fitted.', error: false })
  })

  /** Mirror a panel's art, or show it as drawn again (phase 19.5), with the draft saved first: the
   *  server flips the panel's anchors, areas and focal points in the same write. CPU work, no job. */
  const mirrorPanel = (panelId: string, on: boolean) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id } },
      body: { expected_revision: revision, request_id: crypto.randomUUID(), stage: 'mirror', panel_ids: [panelId], mirror: on },
    })
    if (error) setNote({ text: detail(error), error: true })
    await reload()
  })

  const cancelRun = (runId: string) => act(async () => {
    const { data, error } = await api.POST('/comics/{id}/runs/{run_id}/cancel', { params: { path: { id, run_id: runId } } })
    if (error || !data) return setNote({ text: detail(error), error: true })
    absorb(data as Episode)
  })

  // --- the layout Choice: Jev (phase 11) or Mica (phase 12) ---
  const askJev = (pageIds: string[], provider: Chooser) => act(async () => {
    const revision = await save() // the question is made from the stored pages
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/runs', {
      params: { path: { id } },
      body: { expected_revision: revision, request_id: crypto.randomUUID(), stage: 'layout', page_ids: pageIds, provider },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    setJobs((prev) => (prev.has(data.job_id) ? prev : new Map(prev).set(data.job_id, { status: 'queued', progress: 0 })))
    await reload()
  })
  /** Apply each answer's frames to its page (undoable), save, then mark the answers accepted. */
  const acceptJev = (pageIds: string[]) => act(async () => {
    // An answer is checked against the saved page: applied over unsaved edits, it would save them
    // with it before the server could say the answer no longer fits.
    if (dirty(base, draft)) return setNote({ text: 'Save your edits first: the answer is for the saved page, and they may make it stale.', error: true })
    const picks = new Map(pageIds.flatMap((pid) => {
      const s = base.layouts[pid]
      return s?.status === 'review' && s.result ? [[pid, s.result] as const] : []
    }))
    const losing = draft.pages.filter((p) => picks.has(p.id) && panelsBeyond(p, picks.get(p.id)!.frames.length) > 0)
    if (losing.length) return setNote({ text: `Page ${losing.map((p) => p.index + 1).join(', ')} has more panels holding work than the chosen layout has frames: ask again.`, error: true })
    const apply = (p: Page) => {
      const r = picks.get(p.id)
      return r ? applyLayout(p, { id: r.layout_id, panels: r.frames.map((polygon, order) => ({ order, polygon: polygon as Point[] })) }) : p
    }
    const next = { ...draft, pages: draft.pages.map(apply) }
    change((d) => ({ ...d, pages: d.pages.map(apply) }))
    const revision = await save(next)
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/stages/{stage}/accept', {
      params: { path: { id, stage: 'layout' } },
      body: { expected_revision: revision, input_hash: '', replace: [], layouts: [...picks].map(([page_id, r]) => ({ page_id, question_hash: r.question_hash })) },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    absorb(data as Episode)
    const nums = draft.pages.filter((p) => picks.has(p.id)).map((p) => p.index + 1)
    setNote({ text: `Page ${nums.join(', ')} laid out as chosen, saved and accepted. Undo takes the frames back.`, error: false })
  })
  const answered = draft.pages.filter((p) => base.layouts[p.id]?.status === 'review').map((p) => p.id)
  const accepted = base.layouts[page.id]?.accepted
  const layoutSource: LayoutStage['source'] = accepted && page.layout_id === accepted.layout_id ? (accepted.provider ?? 'jev') : page.layout_id ? 'manual' : null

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
    setDoc((d) => d && { ...d, base: server, draft: land(draft, d.draft, server) })
  })

  /** This page's PNG, at once; what needs attention goes through the Export section, which asks. */
  const exportPage = () => act(async () => {
    const revision = await save()
    if (revision === null) return
    try {
      await downloadFiles(await runExport(id, { expected_revision: revision, request_id: crypto.randomUUID(), format: 'png', page_ids: [page.id], override_attention: false }))
      setNote({ text: `Exported page ${page.index + 1} · ${W} × ${H}`, error: false })
    } catch (e) {
      setNote({ text: `${(e as Error).message} (Export below lets you export anyway.)`, error: true })
    } finally {
      await reload()
    }
  })

  // --- the episode's copies of its sheets: replaced only here, after the user saw what goes stale ---
  const reviewRefresh = () => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/refresh-sheets', { params: { path: { id } }, body: { expected_revision: revision, apply: false } })
    if (error || !data) return setNote({ text: detail(error), error: true })
    setSelectedObject(null)
    setSceneId(null)
    setPicking(null)
    setRefresh(data)
  })
  const applyRefresh = (r: Refresh) => act(async () => {
    const { data, error } = await api.POST('/comics/{id}/refresh-sheets', {
      params: { path: { id } }, body: { expected_revision: r.revision, apply: true, review: r.review },
    })
    setRefresh(null)
    if (error || !data) return setNote({ text: detail(error), error: true })
    await reload()
    const n = data.affected.length
    setNote({ text: `Sheets refreshed${n ? ` · ${n} panel${n === 1 ? '' : 's'} to render again` : ''}`, error: false })
  })

  // --- scenes ---
  const addScene = () => {
    const s: Scene = { id: crypto.randomUUID(), location_id: null, lighting_tags: '', time_tags: '' }
    change((d) => ({ ...d, scenes: [...d.scenes, s] }))
    showScene(s.id)
  }
  const editScene = (sid: string, patch: Partial<Scene>, key: string | null = null) =>
    change((d) => ({ ...d, scenes: d.scenes.map((s) => (s.id === sid ? { ...s, ...patch } : s)) }), key)
  // The episode's copy names what renders; a location not bound yet goes by its sheet.
  const locationName = (lid: number | null) =>
    lid === null ? 'no location' : base.sheets.find((s) => s.kind === 'location' && s.id === lid)?.name ?? locations.find((l) => l.id === lid)?.name ?? `location #${lid}`
  const sceneLabel = (s: Scene) => `${draft.scenes.indexOf(s) + 1} · ${locationName(s.location_id)}`

  // --- conflicts: the draft is never dropped without the user choosing it ---
  const keepMine = () => {
    if (!conflict) return
    setDoc((d) => d && { ...d, base: conflict, draft: withOwned(snapshot(d.draft), conflict) }) // Save now overwrites theirs
    setConflict(null)
  }
  const loadTheirs = () => {
    if (!conflict) return
    setStash(snapshot(draft))
    setDoc({ base: conflict, draft: conflict, history: emptyHistory })
    setConflict(null)
  }
  const restoreStash = () => {
    if (!stash) return
    change((d) => withOwned(stash, d))
    setStash(null)
  }

  // --- pages ---
  const setPages = (fn: (ps: Page[]) => Page[]) => change((d) => ({ ...d, pages: renumber(fn(d.pages)) }))
  const addPage = () => { setPages((ps) => [...ps.slice(0, pageIx + 1), blankPage(0), ...ps.slice(pageIx + 1)]); showPage(pageIx + 1) }
  const movePage = (by: -1 | 1) => {
    setPages((ps) => { const next = [...ps]; [next[pageIx], next[pageIx + by]] = [next[pageIx + by], next[pageIx]]; return next })
    showPage(pageIx + by)
  }
  const deletePage = () => { setPages((ps) => ps.filter((_, i) => i !== pageIx)); showPage(Math.max(0, pageIx - 1)) }
  // The layout library stays open across pages: choosing layouts page after page is one task.
  const showPage = (i: number) => { setPageIx(i); setSelectedObject(null); setSceneId(null); setRefresh(null) }
  const pickLayout = () => {
    setSelected(null)
    setPicking({ count: page.panels.length, shape: null, order: null })
  }
  const chooseLayout = (t: Template | Generated) => {
    editPage((p) => applyLayout(p, t))
    setNote({ text: `Page ${pageIx + 1} laid out as ${t.id} (${t.features.count} panels). Undo takes it back.`, error: false })
  }
  const beyond = (count: number) => {
    const n = panelsBeyond(page, count)
    return n ? `${n} panel${n === 1 ? '' : 's'} with content past panel ${count}` : null
  }

  // --- objects on the page ---
  /** Where a panel's art is drawn on the page (px), sized as detected, else as rendered; null with no art. */
  const artOf = (p: Panel) => {
    const size = base.occupancy[p.id]?.detected?.size ?? p.render_size
    return p.image_id != null && size ? artRect(p, size) : null
  }
  const editPanel = (panelId: string, fn: (q: Panel) => Panel, key: string | null = null) =>
    editPage((p) => ({ ...p, panels: p.panels.map((q) => (q.id === panelId ? fn(q) : q)) }), key)
  /** A speaker's anchor put at `point` (a fraction of the art) by the user: manual and confirmed. */
  const setAnchor = (panelId: string, speaker: string, point: Point, key: string | null = null) => editPanel(panelId, (q) => {
    const a: SpeakerAnchor = { speaker_ref: speaker, point, source: 'manual', confirmed: true }
    const was = q.anchors ?? []
    return { ...q, anchors: was.some((x) => x.speaker_ref === speaker) ? was.map((x) => (x.speaker_ref === speaker ? a : x)) : [...was, a] }
  }, key)
  const onCanvas = (c: Change) => {
    if (c.kind === 'panel') editPanel(c.id, (q) => withFrame(q, c.polygon))
    else if (c.kind === 'bubble') {
      // Placed by hand: Place balloons keeps it where it is from now on (Reset placement frees it).
      editPage((p) => ({
        ...p,
        bubbles: p.bubbles.map((q) => (q.id === c.id ? {
          ...q, ...(c.box && { box: c.box }), ...(c.tail && { tail: c.tail }), ...(c.rotation !== undefined && { rotation: c.rotation }), position_locked: true,
        } : q)),
      }))
    } else if (c.kind === 'anchor' || c.kind === 'region') {
      const panel = page.panels.find((q) => q.id === c.panelId)
      const art = panel && artOf(panel)
      if (!panel || !art) return
      if (c.kind === 'anchor') {
        setAnchor(panel.id, c.speaker, ofArt(c.at, art))
        setPlacing(null)
      } else {
        editPanel(panel.id, (q) => ({ ...q, protected: (q.protected ?? []).map((r) => {
          if (r.id !== c.id) return r
          const [x, y] = ofArt(c.at, art)
          return { ...r, x: Math.min(x, 1 - r.w), y: Math.min(y, 1 - r.h) }
        }) }))
      }
    } else editPage((p) => ({ ...p, sfx: p.sfx.map((q) => (q.id === c.id ? { ...q, x: c.x, y: c.y, ...(c.font_px && { font_px: c.font_px }), ...(c.rotation !== undefined && { rotation: c.rotation }) } : q)) }))
  }
  const editBubble = (id: string, patch: Partial<Bubble>, key: string | null = null) =>
    editPage((p) => ({ ...p, bubbles: p.bubbles.map((q) => (q.id === id ? { ...q, ...patch } : q)) }), key)
  const editSfx = (id: string, patch: Partial<Sfx>, key: string | null = null) =>
    editPage((p) => ({ ...p, sfx: p.sfx.map((q) => (q.id === id ? { ...q, ...patch } : q)) }), key)
  const addSound = () => { const s = newSfx(); editPage((p) => ({ ...p, sfx: [...p.sfx, s] })); setSelected({ kind: 'sfx', id: s.id }) }
  const newPanel = () => {
    const pid = crypto.randomUUID()
    editPage((p) => addPanel(p, pid))
    setSelected({ kind: 'panel', id: pid })
  }

  const panels = inOrder(page.panels)
  // Read against the draft: the preview's hash while it still matches the panel (see draftHash).
  const shownPreview = preview?.page === page.id && preview.sheets === sheetsKey ? preview : undefined
  const savedPanels = new Map(base.pages.flatMap((p) => p.panels).map((p) => [p.id, p]))
  const everySaved = base.pages.flatMap((pg) => inOrder(pg.panels))
  const savedOrder = (p: Panel) => { const q = savedPanels.get(p.id); return q ? hinted(q, base.scenes, everySaved) : [] }
  const states: Record<string, PanelState> = Object.fromEntries(panels.flatMap((p) => (base.panels[p.id]
    ? [[p.id, panelState(base.panels[p.id], draftHash(p, savedPanels.get(p.id), shownPreview, draft.scenes, base.scenes, draft.settings, base.settings,
      hinted(p, draft.scenes, everyDraft), savedOrder(p)))]] : [])))
  // A panel whose colour mode overrides the episode's says so, on its frame and in the list.
  const badges = Object.fromEntries(panels.flatMap((p) => {
    const tint = base.colour[p.id]
    const pass = base.unify[p.id]
    const up = base.upscale[p.id]
    const label = [states[p.id] && badge(states[p.id]), p.colour_mode && p.colour_mode !== draft.settings.colour_mode && (p.colour_mode === 'monochrome' ? 'mono' : 'colour'),
      tint?.required && !tint.current && (tint.result ? 'colour stale' : 'colour to match'),
      pass?.required && !pass.current && (pass.result ? 'pass stale' : 'to unify'),
      up?.required && up.status !== 'done' && (up.status === 'failed' ? 'upscale failed' : up.result ? 'upscale stale' : 'to upscale'),
      base.staging[p.id]?.attention && 'staging']
      .filter(Boolean).join(' · ')
    return label ? [[p.id, label]] : []
  }))
  const chosen = selected && (
    selected.kind === 'panel' ? page.panels.find((p) => p.id === selected.id)
    : selected.kind === 'bubble' ? page.bubbles.find((b) => b.id === selected.id)
    : page.sfx.find((s) => s.id === selected.id))
  const diff = conflict ? differences(snapshot(draft), snapshot(conflict)) : []
  const lettered = (preview?.page === page.id ? preview.lettered : undefined) ?? {} // the server's state never changes it: no flicker while it is read again
  const lineOf = owners(page)
  const limits = draft.settings
  const candidates = draft.settings.candidates
  // Add a line goes to the selected panel (or the selected line's) while it has room, else to the
  // first panel with room, in reading order.
  const hasRoom = (p: Panel) => p.lines.length < limits.bubbles_per_panel
  const near = selected?.kind === 'panel' ? selected.id
    : selected?.kind === 'bubble' ? lineOf.get(page.bubbles.find((b) => b.id === selected.id)?.line_id ?? '')?.panel.id : undefined
  const lineTarget = [page.panels.find((p) => p.id === near), ...panels].find((p) => p && hasRoom(p))
  const newLine = () => {
    if (!lineTarget) return
    const [next, bubbleId] = addLine(page, lineTarget.id)
    editPage(() => next)
    setSelected({ kind: 'bubble', id: bubbleId })
  }
  const chosenLine = chosen && selected?.kind === 'bubble' ? lineOf.get((chosen as Bubble).line_id) : undefined
  const chosenScene = draft.scenes.find((s) => s.id === sceneId)
  // Phase 19: who a speaker_ref names, the page's placement and the occupancy of the panel in hand.
  const sheetName = new Map(base.sheets.filter((s) => s.kind === 'character').map((s) => [`lead:${s.id}`, s.name]))
  const extraName = new Map((base.script.panels?.extras ?? []).map((e) => [`extra:${e.id}`, e.name]))
  const who = (ref: string) => sheetName.get(ref) ?? extraName.get(ref) ?? ref
  const placement: PagePlacement | undefined = base.bubbles[page.id]
  const flagged = Object.fromEntries(Object.entries(placement?.placements ?? {})
    .map(([bid, r]) => [bid, r.attention.some((a) => a === 'collision' || a === 'overflow')]))
  const inHand = selected?.kind === 'panel' ? page.panels.find((p) => p.id === selected.id) : chosenLine?.panel
  const occupancy: Occupancy | undefined = (() => {
    const art = inHand && artOf(inHand)
    if (!inHand || !art) return undefined
    const found = base.occupancy[inHand.id]?.detected
    const place = (b: readonly number[], k: number): Box => {
      const [x0, y0] = onArt([b[0], b[1]], art)
      const [x1, y1] = onArt([b[2], b[3]], art)
      return { x: x0 - (x1 - x0) * k, y: y0 - (y1 - y0) * k, w: (x1 - x0) * (1 + 2 * k), h: (y1 - y0) * (1 + 2 * k) }
    }
    return {
      panelId: inHand.id,
      // Phase 19.5: a face the tagger told apart carries its name.
      faces: (found?.faces ?? []).map((f) => ({ ...place(f.box, FACE_GROW), label: f.identified ? who(f.identified) : null })),
      bodies: (found?.bodies ?? []).map((f) => place(f.box, BODY_GROW)),
      regions: (inHand.protected ?? []).map((r) => ({ id: r.id, ...place([r.x, r.y, r.x + r.w, r.y + r.h], 0) })),
      anchors: (inHand.anchors ?? []).map((a) => ({ speaker: a.speaker_ref, label: who(a.speaker_ref), at: onArt(a.point, art), confirmed: a.confirmed })),
    }
  })()
  // A panel's resolved request, while the preview was made from what the panel now is.
  /** The panels p can continue from: read earlier in the episode, of its scene, shot and angle
   *  (service.source's rule), plus the one it links to now, whatever it is, so the select shows it. */
  const sourcesFor = (p: Panel) => {
    const all = draft.pages.flatMap((pg) => pg.panels.map((q) => ({ q, at: [pg.index, q.order] as const, label: `Page ${pg.index + 1}, panel ${q.order + 1}` })))
    const here = all.find((e) => e.q.id === p.id)?.at
    return all
      .filter(({ q, at }) => q.id === p.continues_from || (here && (at[0] < here[0] || (at[0] === here[0] && at[1] < here[1]))
        && q.scene_id === p.scene_id && q.shot === p.shot && q.angle === p.angle))
      .sort((a, b) => a.at[0] - b.at[0] || a.at[1] - b.at[1])
      .map(({ q, label }) => ({ id: q.id, label: `${label} · ${q.prompt.trim().slice(0, 40) || 'no prompt'}` }))
  }
  const resolvedOf = (p: Panel) => (shownPreview?.inputs[p.id] === renderInputs(p, draft.scenes, draft.settings, hinted(p, draft.scenes, everyDraft)) ? shownPreview.resolved[p.id] : undefined)
  const setSettings = (patch: Partial<Settings>, key: string | null = null) => change((d) => ({ ...d, settings: { ...d.settings, ...patch } }), key)
  const overrides = draft.pages.reduce((n, pg) => n + pg.panels.filter((p) => p.colour_mode && p.colour_mode !== draft.settings.colour_mode).length, 0)
  const moss = draft.settings.renderer === 'moss'
  const inScene = (sid: string) => draft.pages.reduce((n, pg) => n + pg.panels.filter((p) => p.scene_id === sid).length, 0)
  // The script, the pages and the run are three views of one episode; an unsaved page draft waits in Pages.
  const run = base.run
  const views = (
    <>
      <div role="group" aria-label="Episode view" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
        {(['pages', 'script', 'run'] as const).map((v) => (
          <button key={v} type="button" aria-pressed={view === v}
            className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => setView(v)}>
            {v === 'pages' ? 'Pages' : v === 'script' ? 'Script' : 'Run'}
          </button>
        ))}
      </div>
      {run && (run.status === 'running' || run.status === 'paused' || run.status === 'stopped') && view !== 'run' && (
        <button type="button" className="text-left text-xs font-medium text-foreground underline-offset-2 hover:underline" onClick={() => setView('run')}>
          {run.status === 'running' ? `Running: ${RUN_STAGES[run.current_stage ?? ''] ?? 'starting'}`
            : run.status === 'paused' ? `Paused for review at ${RUN_STAGES[run.current_stage ?? ''] ?? '…'}` : 'Run stopped: needs a fix'}
        </button>
      )}
    </>
  )
  // Where a run's stage is reviewed and edited.
  const openStage = (stage: string) => {
    if (stage === 'beats' || stage === 'pages' || stage === 'panels') {
      setScriptStep(stage)
      setView('script')
    } else {
      setView('pages')
    }
  }

  // Both views stay mounted: switching hides one, so neither loses what is typed but unsaved.
  const shown = (v: typeof view) => (view === v ? 'flex' : 'hidden')

  return (
    <>
    <div className={`${shown('script')} h-full flex-col gap-3 overflow-y-auto px-4 pb-8 lg:flex-row lg:overflow-hidden`}>
      <aside className="flex shrink-0 flex-col gap-2 lg:w-40">
        <Button variant="ghost" size="sm" className="self-start text-sm" onClick={onBack}><ArrowLeft />Comics</Button>
        {views}
        <p className="text-sm break-words">{base.title}</p>
        {changed && <p className="text-xs font-medium text-muted-foreground">Unsaved page edits wait in Pages.</p>}
      </aside>
      <ScriptEditor episode={base} jobs={jobs} onServer={absorb} onReload={reload} step={scriptStep} setStep={setScriptStep}
        beatsDraft={beatsDraft} setBeatsDraft={setBeatsDraft} />
    </div>
    <div className={`${shown('run')} h-full flex-col gap-3 overflow-y-auto px-4 pb-8 lg:flex-row lg:overflow-hidden`}>
      <aside className="flex shrink-0 flex-col gap-2 lg:w-40">
        <Button variant="ghost" size="sm" className="self-start text-sm" onClick={onBack}><ArrowLeft />Comics</Button>
        {views}
        <p className="text-sm break-words">{base.title}</p>
        {changed && <p className="text-xs font-medium text-muted-foreground">Unsaved page edits are saved when a run starts.</p>}
      </aside>
      <RunPanel episode={base} beatsDraft={beatsDraft} save={save} onServer={absorb} onReload={reload} onOpen={openStage}
        onSent={(sent) => setBeatsDraft((d) => (d === sent ? null : d))} />
    </div>
    <div className={`${shown('pages')} h-full flex-col gap-3 overflow-y-auto px-4 pb-8 lg:flex-row lg:overflow-hidden`}>
      <aside className="flex shrink-0 flex-col gap-2 lg:w-40 lg:overflow-y-auto">
        <Button variant="ghost" size="sm" className="self-start text-sm" onClick={onBack}><ArrowLeft />Comics</Button>
        {views}
        <Input
          aria-label="Title"
          value={draft.title}
          className="h-8 text-sm"
          onChange={(e) => change((d) => ({ ...d, title: e.target.value }), 'title')}
        />
        <p className="text-xs font-medium text-muted-foreground">Pages, read right to left</p>
        <ol className="flex flex-wrap gap-2 lg:flex-col">
          {draft.pages.map((p, i) => {
            const art = inOrder(p.panels).find((q) => q.image_id != null)?.image_id
            return (
              <li key={p.id}>
                <button
                  type="button"
                  aria-current={i === pageIx ? 'page' : undefined}
                  className="flex items-center gap-2 rounded-[6px] p-1 pr-2 text-left text-xs font-medium text-muted-foreground hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-[current=page]:bg-muted aria-[current=page]:text-foreground lg:w-full"
                  onClick={() => showPage(i)}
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
        <div role="group" aria-label={`Page ${pageIx + 1}`} className="flex flex-wrap gap-1">
          <Button size="icon" variant="ghost" className="size-7" aria-label="Add a page after this one" title="Add a page after this one" disabled={draft.pages.length >= MAX_PAGES} onClick={addPage}><Plus /></Button>
          <Button size="icon" variant="ghost" className="size-7" aria-label="Move this page earlier" title="Move this page earlier" disabled={pageIx === 0} onClick={() => movePage(-1)}><ArrowUp /></Button>
          <Button size="icon" variant="ghost" className="size-7" aria-label="Move this page later" title="Move this page later" disabled={pageIx === draft.pages.length - 1} onClick={() => movePage(1)}><ArrowDown /></Button>
          <Button size="icon" variant="ghost" className="size-7" aria-label="Delete this page" title="Delete this page (undo brings it back)" disabled={draft.pages.length === 1} onClick={deletePage}><Trash2 /></Button>
          <Button size="icon" variant={picking ? 'secondary' : 'ghost'} className="size-7" aria-label="Choose a layout for this page" title="Choose a layout for this page"
            aria-pressed={!!picking} onClick={() => (picking ? setPicking(null) : pickLayout())}><LayoutGrid /></Button>
        </div>
        <LayoutLine page={page} source={layoutSource} choice={accepted?.choice} />
        <fieldset className="flex flex-col gap-2">
          <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Episode limits (checked on save)</legend>
          <Num label="Characters per line" value={limits.max_chars} min={1} max={200}
            onChange={(v) => change((d) => ({ ...d, settings: { ...d.settings, max_chars: Math.round(v) } }), 'max_chars')} />
          <Num label="Lines per panel" value={limits.bubbles_per_panel} min={1} max={8}
            onChange={(v) => change((d) => ({ ...d, settings: { ...d.settings, bubbles_per_panel: Math.round(v) } }), 'bubbles_per_panel')} />
        </fieldset>
        <fieldset className="flex min-w-0 flex-col gap-2">
          <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Renders</legend>
          <div role="group" aria-label="Renderer" className="flex h-7 w-full rounded-[6px] bg-muted p-0.5">
            {(['anima', 'moss'] as const).map((m) => (
              <button key={m} type="button" aria-pressed={(draft.settings.renderer ?? 'anima') === m}
                className="flex-auto rounded-[4px] px-1.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setSettings({ renderer: m })}>
                {m === 'anima' ? 'Anima' : 'MOSS + CharRef'}
              </button>
            ))}
          </div>
          {moss && (
            <p className="text-xs text-muted-foreground">
              Each panel draws its first staged character from that character's first reference. Pose controls, face detail,
              continuing from a panel and the unifying pass are Anima's: skipped, and listed on each panel.
            </p>
          )}
          <div role="group" aria-label="Colour mode" className="flex h-7 w-full rounded-[6px] bg-muted p-0.5">
            {(['colour', 'monochrome'] as const).map((m) => (
              <button key={m} type="button" aria-pressed={draft.settings.colour_mode === m}
                className="flex-auto rounded-[4px] px-1.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setSettings({ colour_mode: m })}>
                {m === 'colour' ? 'Colour' : 'Monochrome'}
              </button>
            ))}
          </div>
          {overrides > 0 && <p className="text-xs text-muted-foreground">{overrides} panel{overrides === 1 ? ' keeps its' : 's keep their'} own mode</p>}
          <Button size="sm" variant={draft.settings.expand ? 'secondary' : 'ghost'} aria-pressed={!!draft.settings.expand} className="self-start text-sm"
            onClick={() => setSettings({ expand: draft.settings.expand ? null : { provider: 'gemini', model: null } })}>
            <Sparkles />Expand prompts
          </Button>
          {draft.settings.expand && (
            <LlmPicker value={{ provider: draft.settings.expand.provider, model: draft.settings.expand.model }} labels={EXPAND_WITH} label="Expand with"
              className="w-full" modelClassName="w-full" onChange={(v) => setSettings({ expand: v })} />
          )}
          <Num label="Candidates per render" value={candidates} min={1} max={8}
            onChange={(v) => setSettings({ candidates: Math.round(v) }, 'candidates')} />
          <p className={`text-xs ${candidates > 1 && base.scorer_missing ? 'font-medium text-destructive' : 'text-muted-foreground'}`}>
            {candidates === 1 ? 'One image per render, not scored.'
              : base.scorer_missing ? `Can't render ${candidates}: ${base.scorer_missing}.`
              : `The highest provisional score is kept; you can keep another.`}
          </p>
          {!moss && <>
            <Num label="CFG end" value={draft.settings.cfg_end} min={0.5} max={1} step={0.05}
              onChange={(v) => setSettings({ cfg_end: Math.round(v * 100) / 100 }, 'cfg_end')} />
            <Button size="sm" variant={draft.settings.detail_faces ? 'secondary' : 'ghost'} aria-pressed={draft.settings.detail_faces} className="self-start text-sm"
              onClick={() => setSettings({ detail_faces: !draft.settings.detail_faces })}>
              <ScanFace />Detail faces
            </Button>
            {draft.settings.detail_faces && (
              <Num label="Face detail strength" value={draft.settings.detail_strength} min={0.05} max={1} step={0.05}
                onChange={(v) => setSettings({ detail_strength: Math.round(v * 100) / 100 }, 'detail_strength')} />
            )}
            <p className="text-xs text-muted-foreground">
              {draft.settings.detail_faces ? "The kept image's faces are redrawn; a panel with none keeps its image." : 'Kept images are used as rendered.'}
            </p>
          </>}
          <Button size="sm" variant={draft.settings.colour_match ? 'secondary' : 'ghost'} aria-pressed={draft.settings.colour_match} className="self-start text-sm"
            onClick={() => setSettings({ colour_match: !draft.settings.colour_match })}>
            <Palette />Scene colours
          </Button>
          <p className="text-xs text-muted-foreground">
            {!draft.settings.colour_match ? 'Pages show and export the art as rendered.'
              : draft.settings.colour_mode === 'monochrome' ? 'Monochrome panels are never matched.'
              : "A scene's panels take its reference's colours; set it in the scene."}
          </p>
          {!moss && <UnifyControls
            settings={draft.settings.unify}
            saved={base.settings.unify}
            views={base.unify}
            order={draft.pages.flatMap((pg) => inOrder(pg.panels).map((p) => [p.id, `Page ${pg.index + 1}, panel ${p.order + 1}`] as const))}
            run={base.unify_run}
            estimate={base.unify_estimate}
            job={base.unify_run?.job_id != null ? jobs.get(base.unify_run.job_id) : undefined}
            busy={busy}
            onChange={(patch, key) => setSettings({ unify: { ...draft.settings.unify, ...patch } }, key && `unify-${key}`)}
            onRun={() => void unifyPanels()}
            onCancel={(runId) => void cancelRun(runId)}
          />}
          <UpscaleControls
            settings={draft.settings.upscale}
            views={base.upscale}
            order={draft.pages.flatMap((pg) => inOrder(pg.panels).map((p) => [p.id, `Page ${pg.index + 1}, panel ${p.order + 1}`] as const))}
            run={base.upscale_run}
            estimate={base.upscale_estimate}
            job={base.upscale_run?.job_id != null ? jobs.get(base.upscale_run.job_id) : undefined}
            unsaved={JSON.stringify(draft.settings.upscale) !== JSON.stringify(base.settings.upscale)}
            busy={busy}
            onChange={(patch) => setSettings({ upscale: { ...draft.settings.upscale, ...patch } })}
            onRun={() => void upscalePanels()}
            onCancel={(runId) => void cancelRun(runId)}
          />
        </fieldset>
        <BalloonControls
          page={page}
          placement={placement}
          occupancy={base.occupancy}
          staging={base.staging}
          run={base.bubbles_run}
          job={base.bubbles_run?.job_id != null ? jobs.get(base.bubbles_run.job_id) : undefined}
          unsaved={changed}
          busy={busy}
          onRun={() => void placeBalloons(page.id)}
          onCancel={(runId) => void cancelRun(runId)}
        />
        <nav aria-label="Scenes" className="flex flex-col gap-1">
          <div className="flex items-center">
            <span className="text-xs font-medium text-muted-foreground">Scenes</span>
            <Button size="icon" variant="ghost" className="ml-auto size-7" aria-label="Add a scene" title="Add a scene"
              disabled={draft.scenes.length >= MAX_SCENES} onClick={addScene}><Plus /></Button>
          </div>
          <ul className="flex flex-col gap-0.5">
            {draft.scenes.map((s) => (
              <li key={s.id}>
                <button type="button" aria-pressed={sceneId === s.id} title={[s.lighting_tags, s.time_tags].filter(Boolean).join(', ')}
                  className="flex h-7 w-full items-center rounded-[6px] px-2 text-left text-xs font-medium text-muted-foreground hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-pressed:bg-muted aria-pressed:text-foreground"
                  onClick={() => showScene(s.id)}>
                  <span className="truncate">{sceneLabel(s)}</span>
                </button>
              </li>
            ))}
          </ul>
          {draft.scenes.length === 0 && <p className="text-xs text-muted-foreground">A scene sets a location and its light for the panels in it.</p>}
        </nav>
        {base.sheets.length > 0 && (
          <nav aria-label="Sheets this episode renders with" className="flex flex-col gap-1">
            <span className="text-xs font-medium text-muted-foreground">Sheets, as the episode keeps them</span>
            <ul className="flex flex-col gap-0.5">
              {base.sheets.map((s) => (
                <li key={`${s.kind}-${s.id}`} className="flex h-7 items-center gap-2 px-2 text-xs font-medium text-muted-foreground" title={s.tags}>
                  <span className="truncate">{s.name}</span>
                  {s.live !== 'same' && <span className="ml-auto shrink-0 text-foreground">{s.live}</span>}
                </li>
              ))}
            </ul>
            <Button size="sm" variant="ghost" className="self-start text-sm" disabled={busy} onClick={() => void reviewRefresh()}>
              <RefreshCw />Refresh sheets…
            </Button>
          </nav>
        )}
      </aside>

      <div ref={canvasRef} className="flex min-w-0 flex-1 flex-col items-center gap-2">
        {width > 0 && (
          <PageCanvas key={page.id} svg={preview?.page === page.id ? preview.svg : null} page={page} lettered={lettered} width={width}
            selected={selected} badges={badges} flagged={flagged} occupancy={occupancy} placing={placing} onSelect={setSelected} onChange={onCanvas} />
        )}
        {placing && (
          <p role="status" className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            Click where {who(placing)} is in the art.
            <Button size="sm" variant="ghost" className="text-sm" onClick={() => setPlacing(null)}>Cancel</Button>
          </p>
        )}
        {previewError && <p role="alert" className="text-xs font-medium text-destructive">Preview: {previewError}</p>}
        {!previewError && shownPreview?.problems.map((p) => <p key={p} role="alert" className="text-xs font-medium text-destructive">{p}; Save refuses it.</p>)}
      </div>

      <section aria-label="Inspector" className="relative flex shrink-0 flex-col gap-4 lg:w-80 lg:overflow-y-auto">
        {/* Stays in view while the inspector scrolls: Save and Undo are always one click away. */}
        <div className="sticky top-0 z-10 flex flex-wrap items-center gap-2 bg-background pb-1">
          <Button size="sm" className="text-sm" disabled={busy || !changed} onClick={() => void act(async () => { await save() })}>Save</Button>
          <Button size="sm" variant="secondary" className="text-sm" disabled={busy} onClick={() => void exportPage()}><Download />Export PNG</Button>
          <Button size="icon" variant="ghost" className="size-7" aria-label="Undo" title="Undo (Ctrl+Z)" disabled={!history.past.length} onClick={() => travel('past')}><Undo2 /></Button>
          <Button size="icon" variant="ghost" className="size-7" aria-label="Redo" title="Redo (Ctrl+Shift+Z)" disabled={!history.future.length} onClick={() => travel('future')}><Redo2 /></Button>
          <span className="text-xs font-medium text-muted-foreground tabular-nums">{changed ? 'unsaved' : `saved · rev ${base.revision}`}</span>
        </div>
        {conflict && (
          <div role="alert" className="space-y-2 rounded-[6px] border border-destructive/50 p-2 text-xs font-medium">
            <p className="text-destructive">This episode was saved elsewhere (rev {conflict.revision}). Your edits stay here until you choose.</p>
            {diff.length > 0 && (
              <ul aria-label="What differs" className="max-h-40 space-y-1 overflow-y-auto">
                {diff.map((x) => (
                  <li key={x.label}>
                    <span className="text-foreground">{x.label}</span>
                    <span className="block truncate text-muted-foreground" title={`yours: ${x.mine}\ntheirs: ${x.theirs}`}>yours {x.mine} · theirs {x.theirs}</span>
                  </li>
                ))}
              </ul>
            )}
            <div className="flex gap-2">
              <Button size="sm" variant="secondary" className="text-sm" onClick={keepMine}>Keep mine</Button>
              <Button size="sm" variant="ghost" className="text-sm" onClick={loadTheirs}>Load theirs</Button>
            </div>
          </div>
        )}
        {stash && !conflict && (
          <div role="status" className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            Your draft from before is kept.
            <Button size="sm" variant="ghost" className="text-sm" onClick={restoreStash}>Restore it</Button>
            <Button size="icon" variant="ghost" className="size-7" aria-label="Discard the kept draft" onClick={() => setStash(null)}><X /></Button>
          </div>
        )}
        {base.attention.length > 0 && (
          <ul aria-label="Needs attention" className="space-y-1 rounded-[6px] border p-2 text-xs font-medium text-muted-foreground break-words">
            {base.attention.map((a) => <li key={a.target + a.message}>{a.message}</li>)}
          </ul>
        )}
        {/* Always in the layout, so a note coming or going never moves the fields below it. */}
        <p role={note?.error ? 'alert' : 'status'} className={`-mt-2 min-h-4 shrink-0 text-xs font-medium ${note?.error ? 'text-destructive' : 'text-muted-foreground'}`}>{note?.text}</p>

        {picking && (
          <section aria-label={`Layouts for page ${pageIx + 1}`} className="flex flex-col gap-2">
            <div className="flex items-center">
              <span className="text-xs font-medium text-muted-foreground">Layouts for page {pageIx + 1}</span>
              <Button size="icon" variant="ghost" className="ml-auto size-7" aria-label="Close the layouts" title="Close the layouts" onClick={() => setPicking(null)}><X /></Button>
            </div>
            <p className="text-xs text-muted-foreground">
              The panels keep their reading order and content and take the frames in order; balloons move with their panel. Undo takes it back.
            </p>
            <Suggestions episodeId={id} pageId={page.id} revision={base.revision} unsaved={changed} blocked={beyond} onChoose={chooseLayout}
              onSave={() => void act(async () => { await save() })}
              jev={{
                stage: base.layouts[page.id], chooser: base.layout_chooser, source: layoutSource,
                actions: {
                  onAsk: (every, provider) => void askJev(every ? draft.pages.map((p) => p.id) : [page.id], provider),
                  onAccept: (every) => void acceptJev(every ? answered : [page.id]),
                  onCancel: (runId) => void cancelRun(runId),
                  answered: answered.length,
                  busy,
                },
              }} />
            <span className="pt-2 text-xs font-medium text-muted-foreground">The whole library</span>
            <LayoutPicker compact filters={picking} onFilters={setPicking} onChoose={chooseLayout} blocked={(t) => beyond(t.features.count)} />
          </section>
        )}
        {!picking && <>
        <ObjectList
          page={page}
          panels={panels}
          selected={selected}
          badges={badges}
          onSelect={setSelected}
          lettered={lettered}
          onAddPanel={page.panels.length < MAX_PANELS ? newPanel : undefined}
          onAddLine={lineTarget ? newLine : undefined}
          addLineLabel={lineTarget ? `Add a line to panel ${lineTarget.order + 1}` : `Every panel holds ${limits.bubbles_per_panel} lines`}
          onAddSound={page.sfx.length < MAX_SFX ? addSound : undefined}
        />

        {!chosen && !chosenScene && !refresh && !picking && <p className="text-xs font-medium text-muted-foreground">Select a panel, line or sound on the page or in the list above.</p>}
        {refresh && (
          <RefreshReview refresh={refresh} busy={busy} onApply={() => void applyRefresh(refresh)} onCancel={() => setRefresh(null)}
            onShow={(pid) => {
              const at = draft.pages.findIndex((pg) => pg.panels.some((p) => p.id === pid))
              if (at >= 0) setPageIx(at)
              setSelected({ kind: 'panel', id: pid })
            }} />
        )}
        {chosenScene && (
          <SceneInspector
            key={chosenScene.id}
            scene={chosenScene}
            label={sceneLabel(chosenScene)}
            locations={locations}
            panels={inScene(chosenScene.id)}
            staging={staged(chosenScene, draft.pages.flatMap((pg) => inOrder(pg.panels)).filter((p) => p.scene_id === chosenScene.id))}
            who={who}
            onChange={(patch, key) => editScene(chosenScene.id, patch, key)}
            onDelete={() => { change((d) => removeScene(d, chosenScene.id)); setSceneId(null) }}
            colour={{
              settings: draft.settings.scene_colour[chosenScene.id] ?? DEFAULT_SCENE_COLOUR,
              enabled: draft.settings.colour_match,
              members: draft.pages.flatMap((pg) => inOrder(pg.panels).filter((p) => p.scene_id === chosenScene.id)
                .map((p) => ({ panel: p, label: `Page ${pg.index + 1}, panel ${p.order + 1}`, mono: colourMode(p, draft.settings) === 'monochrome' }))),
              view: base.colour_scenes[chosenScene.id],
              tints: base.colour,
              job: (() => { const j = base.colour_scenes[chosenScene.id]?.run?.job_id; return j != null ? jobs.get(j) : undefined })(),
              unsaved: changed,
              busy,
              onChange: (patch, key) => setSettings({ scene_colour: {
                ...draft.settings.scene_colour, [chosenScene.id]: { ...(draft.settings.scene_colour[chosenScene.id] ?? DEFAULT_SCENE_COLOUR), ...patch },
              } }, key && `${chosenScene.id}:colour-${key}`),
              onMatch: () => void matchColours(chosenScene.id),
              onCancel: (runId) => void cancelRun(runId),
            }}
          />
        )}
        {chosen && selected?.kind === 'panel' && 'polygon' in chosen && (
          <PanelInspector
            key={chosen.id}
            panel={chosen}
            scenes={draft.scenes}
            sceneLabel={sceneLabel}
            resolved={resolvedOf(chosen)}
            episodeMode={draft.settings.colour_mode}
            count={page.panels.length}
            linesFirst={linesToRemoveFirst(chosen as Panel)}
            stage={base.panels[chosen.id]}
            state={states[chosen.id]}
            job={base.panels[chosen.id] ? jobs.get(base.panels[chosen.id].job_id) : undefined}
            busy={busy}
            onChange={(patch, key) => editPage((p) => ({
              ...p, panels: p.panels.map((q) => (q.id === chosen.id ? { ...q, ...(typeof patch === 'function' ? patch(q) : patch) } : q)),
            }), key)}
            onReorder={(by) => editPage((p) => reorderPanel(p, chosen.id, by))}
            onDelete={() => { editPage((p) => removePanel(p, chosen.id)); setSelected(null) }}
            candidates={candidates}
            estimate={base.render_estimate}
            blocked={candidates > 1 ? base.scorer_missing : null}
            onRender={() => void renderPanel(chosen.id)}
            onResume={() => void renderPanel(chosen.id, true)}
            onKeep={(i) => void keepCandidate(chosen.id, i)}
            sources={sourcesFor(chosen as Panel)}
            detailFaces={draft.settings.detail_faces}
            episodeId={id}
            poses={library.data ?? []}
            onAccept={(s) => void acceptPanel(s)}
            onCancel={(s) => void cancelRun(s.run_id)}
            onImport={(f) => void importImage(chosen.id, f)}
          />
        )}
        {chosen && selected?.kind === 'panel' && 'polygon' in chosen && (
          <PanelSpeakers
            key={`speakers-${chosen.id}`}
            panel={chosen}
            view={base.occupancy[chosen.id]}
            who={who}
            placing={placing}
            onPlace={setPlacing}
            onChange={(fn, key) => editPanel(chosen.id, fn, key)}
            staging={base.staging[chosen.id]}
            busy={busy}
            onMirror={() => void mirrorPanel(chosen.id, !(chosen as Panel).mirror)}
            onRender={() => void renderPanel(chosen.id)}
          />
        )}
        {chosen && selected?.kind === 'panel' && 'polygon' in chosen && chosen.image_id != null && (
          <MirrorControl
            key={`mirror-${chosen.id}`}
            panel={chosen}
            view={base.mirror[chosen.id]}
            mono={colourMode(chosen as Panel, draft.settings) === 'monochrome'}
            busy={busy}
            onMirror={(on) => void mirrorPanel(chosen.id, on)}
          />
        )}
        {chosen && selected?.kind === 'panel' && base.unify[chosen.id] && (
          <PanelPass
            key={`pass-${chosen.id}`}
            view={base.unify[chosen.id]}
            settings={draft.settings.unify}
            original={draft.settings.unify.original.includes(chosen.id)}
            mono={colourMode(chosen as Panel, draft.settings) === 'monochrome'}
            busy={busy || base.unify_run?.status === 'running'}
            onOriginal={(on) => setSettings({ unify: { ...draft.settings.unify,
              original: on ? [...draft.settings.unify.original, chosen.id] : draft.settings.unify.original.filter((x) => x !== chosen.id) } })}
            onRun={() => void unifyPanels([chosen.id])}
          />
        )}
        {chosen && selected?.kind === 'panel' && base.upscale[chosen.id] && (
          <PanelUpscaleControl
            key={`upscale-${chosen.id}`}
            view={base.upscale[chosen.id]}
            settings={draft.settings.upscale}
            panelId={chosen.id}
            unsaved={JSON.stringify(draft.settings.upscale) !== JSON.stringify(base.settings.upscale)}
            mono={colourMode(chosen as Panel, draft.settings) === 'monochrome'}
            busy={busy || base.upscale_run?.status === 'running'}
            onChange={(patch) => setSettings({ upscale: { ...draft.settings.upscale, ...patch } })}
            onRun={() => void upscalePanels([chosen.id])}
          />
        )}
        {chosen && chosenLine && selected?.kind === 'bubble' && (
          <LineInspector
            key={chosen.id}
            bubble={previewBalloon(chosen as Bubble, previewKey, previewError ? null : preview)}
            artworkChecking={preview?.key !== previewKey || !!previewError}
            artworkError={previewError}
            artworkBusy={busy || base.balloon_art_run?.status === 'running'}
            artworkStatus={base.balloon_art_run?.targets.includes(chosen.id) ? base.balloon_art_run : null}
            artworkJob={base.balloon_art_run ? jobs.get(base.balloon_art_run.job_id) : undefined}
            onCancelArt={() => base.balloon_art_run && void cancelRun(base.balloon_art_run.id)}
            pageSvg={preview?.svg ?? ''}
            onGenerate={() => void generateBalloon(chosen.id)}
            onInterior={(polygon) => void saveInterior(chosen.id, polygon)}
            line={chosenLine.line}
            owner={chosenLine.panel}
            panels={panels}
            limits={limits}
            lettered={lettered[chosen.id]}
            who={who}
            placement={placement?.placements[chosen.id]}
            placementStatus={placement?.status ?? 'none'}
            onLine={(patch, key) => editPage((p) => editLine(p, chosenLine.line.id, patch), key)}
            onBubble={(patch, key) => editBubble(chosen.id, patch, key)}
            onMove={(panelId) => editPage((p) => moveLine(p, chosenLine.line.id, panelId))}
            onDelete={() => { editPage((p) => removeLine(p, chosenLine.line.id)); setSelected(null) }}
          />
        )}
        {chosen && selected?.kind === 'sfx' && 'font_px' in chosen && (
          <SfxInspector
            key={chosen.id}
            sfx={chosen}
            onChange={(patch, key) => editSfx(chosen.id, patch, key)}
            onDelete={() => { editPage((p) => ({ ...p, sfx: p.sfx.filter((q) => q.id !== chosen.id) })); setSelected(null) }}
          />
        )}
        </>}

        <ExportPanel id={id} pageId={page.id} pageIndex={pageIx} pages={draft.pages} exports={base.exports} revision={base.revision}
          disabled={busy} save={save} onExported={reload} />
      </section>
    </div>
    </>
  )
}

/** The library template the page's frames came from, and whether they were changed since. */
function LayoutLine({ page, source, choice }: { page: Page; source: LayoutStage['source']; choice?: string }) {
  const id = page.layout_id
  const generated = !!id?.startsWith('gen-') // made for the page (layouts.fallback), never in the library
  const { data: t, isError } = useQuery({
    queryKey: ['comic-layout', id],
    queryFn: async () => ((await api.GET('/comic-layouts/{layout_id}', { params: { path: { layout_id: id! } } })).data ?? null) as Template | null,
    enabled: !!id && !generated,
    staleTime: Infinity,
  })
  if (!id) return null
  const by = source && source !== 'manual' ? ` · chosen by ${PROVIDER_NAME[source]} (${choice})` : ' · picked by hand'
  if (generated) return <p className="text-xs font-medium text-muted-foreground tabular-nums break-words">Layout {id} · generated{by}</p>
  const frames = inOrder(page.panels).map((p) => JSON.stringify(p.polygon))
  const edited = t && (t.panels.length !== frames.length || t.panels.some((p, i) => JSON.stringify(p.polygon) !== frames[i]))
  return (
    <p className="text-xs font-medium text-muted-foreground tabular-nums break-words" title={t ? `${t.description} MangaZero row ${t.source.row}, half ${t.source.half}` : undefined}>
      Layout {id}{by}{edited ? ' · frames edited' : ''}{isError || t === null ? ' · not in the library' : ''}
    </p>
  )
}

const pct =(v: number) => Math.round(v * 1000) / 10

/** A number field that lets a value be typed through invalid middles ("", "0.") and passes on only
 *  valid numbers within its range. The stepper arrows are the keyboard's resize and move. */
function Num({ label, value, min, max, step = 1, hideLabel = false, onChange }: {
  label: string; value: number; min: number; max: number; step?: number; hideLabel?: boolean; onChange: (v: number) => void
}) {
  const [text, setText] = useState(String(value))
  const [focused, setFocused] = useState(false)
  return (
    <label className="flex min-w-0 flex-col gap-1.5">
      <span className={hideLabel ? 'sr-only' : 'text-xs font-medium text-muted-foreground'}>{label}</span>
      <Input type="number" value={focused ? text : String(value)} min={min} max={max} step={step} className="h-8 text-sm tabular-nums"
        onFocus={() => { setText(String(value)); setFocused(true) }} onBlur={() => setFocused(false)}
        onChange={(e) => {
          setText(e.target.value)
          const v = Number(e.target.value)
          if (e.target.value.trim() !== '' && Number.isFinite(v)) onChange(Math.min(Math.max(v, min), max))
        }} />
    </label>
  )
}

/** The frame's vertices in percent of the page, clockwise: the keyboard's way to shape it. A vertex
 *  is added in the middle of the edge after it; a frame keeps MIN_VERTICES to MAX_VERTICES. */
function Vertices({ polygon, onChange }: { polygon: Point[]; onChange: (p: Point[], key: string | null) => void }) {
  const n = polygon.length
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Corners (% of the page, clockwise)</legend>
      <ol className="flex flex-col gap-1.5">
        {polygon.map(([x, y], i) => (
          <li key={i} className="grid grid-cols-[1.25rem_1fr_1fr_auto_auto] items-center gap-1.5">
            <span className="text-xs font-medium text-muted-foreground tabular-nums">{i + 1}</span>
            {([0, 1] as const).map((a) => (
              <Num key={a} label={`Corner ${i + 1} ${a ? 'Y' : 'X'} (%)`} hideLabel value={pct(a ? y : x)} min={0} max={100} step={0.5}
                onChange={(v) => onChange(polygon.map((q, j) => (j === i ? (a ? [q[0], v / 100] : [v / 100, q[1]]) as Point : q)), `v${i}${a}`)} />
            ))}
            <Button size="icon" variant="ghost" className="size-7" aria-label={`Add a corner after corner ${i + 1}`} title="Add a corner in the middle of the next edge"
              disabled={n >= MAX_VERTICES} onClick={() => onChange(insertVertex(polygon, i), null)}><Plus /></Button>
            <Button size="icon" variant="ghost" className="size-7" aria-label={`Remove corner ${i + 1}`} title="Remove this corner"
              disabled={n <= MIN_VERTICES} onClick={() => onChange(polygon.filter((_, j) => j !== i), null)}><X /></Button>
          </li>
        ))}
      </ol>
    </fieldset>
  )
}

/** X, Y, width and height in percent of the page; the box stays inside it. */
function BoxFields({ label, box, onChange }: { label: string; box: Box; onChange: (b: Box, key: string) => void }) {
  return (
    <fieldset className="grid grid-cols-2 gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">{label} (% of the page)</legend>
      {(['x', 'y', 'w', 'h'] as const).map((f) => (
        <Num key={f} label={{ x: 'X', y: 'Y', w: 'Width', h: 'Height' }[f]} value={pct(box[f])} min={f === 'w' || f === 'h' ? 2 : 0} max={100} step={0.5}
          onChange={(v) => onChange(clampBox({ ...box, [f]: v / 100 }), f)} />
      ))}
    </fieldset>
  )
}

function ObjectList({ page, panels, selected, badges, lettered, onSelect, onAddPanel, onAddLine, addLineLabel, onAddSound }: {
  page: Page
  panels: Page['panels']
  selected: Target | null
  badges: Record<string, string>
  lettered: Record<string, Lettered>
  onSelect: (t: Target) => void
  onAddPanel?: () => void
  onAddLine?: () => void
  addLineLabel: string
  onAddSound?: () => void
}) {
  const item = (t: Target, label: string, hint?: string, error = false) => (
    <li key={t.id}>
      <button type="button" aria-pressed={selected?.id === t.id}
        className="flex h-7 w-full items-center gap-2 rounded-[6px] px-2 text-left text-xs font-medium text-muted-foreground hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-pressed:bg-muted aria-pressed:text-foreground"
        onClick={() => onSelect(t)}>
        <span className="truncate">{label}</span>
        {hint && <span className={`ml-auto shrink-0 ${error ? 'text-destructive' : ''}`}>{hint}</span>}
      </button>
    </li>
  )
  const drawn = new Map(page.bubbles.map((b) => [b.line_id, b]))
  const lines = panels.flatMap((p) => p.lines.flatMap((l, n) => {
    const b = drawn.get(l.id)
    if (!b) return []
    const over = lettered[b.id]?.overflow
    const label = `${p.order + 1}.${n + 1} · ${l.text.trim().replace(/\n/g, ' ') || 'empty'}`
    return [item({ kind: 'bubble', id: b.id }, label, over ? 'overflow' : l.emotion === 'normal' ? undefined : l.emotion, over)]
  }))
  const group = (title: string, add: (() => void) | undefined, addLabel: string, items: ReactNode) => (
    <div className="flex flex-col gap-1">
      <div className="flex items-center">
        <span className="text-xs font-medium text-muted-foreground">{title}</span>
        <Button size="icon" variant="ghost" className="ml-auto size-7" aria-label={addLabel} title={addLabel} disabled={!add} onClick={add}><Plus /></Button>
      </div>
      <ul className="flex flex-col gap-0.5">{items}</ul>
    </div>
  )
  return (
    <nav aria-label={`Objects on page ${page.index + 1}`} className="flex flex-col gap-2">
      {group('Panels, in reading order', onAddPanel, 'Add a panel (the page becomes equal rows)', panels.map((p) => item({ kind: 'panel', id: p.id }, `${p.order + 1} · ${p.prompt.trim() || 'no prompt'}`, badges[p.id])))}
      {group('Lines, by panel', onAddLine, addLineLabel, lines)}
      {group('Sounds', onAddSound, 'Add a sound effect', page.sfx.map((s, n) => item({ kind: 'sfx', id: s.id }, `${n + 1} · ${s.text.trim() || 'empty'}`)))}
    </nav>
  )
}

/** A panel edit: the fields to set, or, for a result that lands later, the fields computed from
 *  what the panel is when it lands. */
type PanelPatch = Partial<Panel> | ((now: Panel) => Partial<Panel>)

function PanelInspector({ panel, scenes, sceneLabel, resolved, episodeMode, count, linesFirst, stage, state, job, busy, candidates, estimate, blocked,
  sources, detailFaces, episodeId, poses, onChange, onReorder, onDelete, onRender, onResume, onKeep, onAccept, onCancel, onImport }: {
  panel: Page['panels'][number]
  scenes: Scene[]
  sceneLabel: (s: Scene) => string
  resolved?: Resolved // undefined while the preview catches up with an edit
  episodeMode: ColourMode
  count: number
  linesFirst: number // written lines to delete before a panel can go
  stage?: Stage
  state?: PanelState // the stage read against the draft
  job?: JobState
  busy: boolean
  candidates: number // what a render makes (the episode's setting)
  estimate?: Estimate | null
  blocked: string | null | undefined // why a render cannot start (no scorer for more than one)
  sources: { id: string; label: string }[] // the panels it can continue from
  detailFaces: boolean // the episode's setting: a stale detail is redone, or the raw image used
  episodeId: string
  poses: Entry[] // the pose library
  onChange: (patch: PanelPatch, key: string | null) => void
  onReorder: (by: -1 | 1) => void
  onDelete: () => void
  onRender: () => void
  onResume: () => void
  onKeep: (index: number) => void
  onAccept: (s: Stage) => void
  onCancel: (s: Stage) => void
  onImport: (f: File) => void
}) {
  const file = useRef<HTMLInputElement>(null)
  const shown = state?.status
  const running = shown === 'running' || shown === 'cancelling'
  const group = stage?.candidates
  const kept = stage?.images
  const [view, setView] = useState<'detailed' | 'raw'>('detailed')
  const redetail = !!stage?.detail_stale && (shown === 'review' || shown === 'accepted') // a stale run is rendered again instead
  // Before phase 13 a run's last output was its image; a candidate run shows all of them below.
  const late = stage && !group && stage.outputs.length > 0 && stage.outputs.at(-1) !== panel.image_id ? stage.outputs.at(-1) : undefined
  const older = state?.imageStale && panel.image_id != null ? ' · image stale' : '' // one line: the row keeps its height
  const made = group ? group.items.filter((c) => c.raw_artifact_id != null).length : 0
  const progress = job?.status === 'running'
    ? stage?.phase === 'detailing' ? 'Detailing faces'
    : group && group.count > 1 && (stage?.phase === 'scoring' || job.progress >= 0.999) ? `Scoring ${group.count} candidates on the CPU`
    : `Rendering${group && group.count > 1 ? ` · ${made} of ${group.count} candidates` : ''} ${Math.round(job.progress * 100)}%`
    : 'Queued'
  const when = estimateText(candidates, estimate)
  const status = shown === 'cancelling' ? 'Cancelling: the job stops at its next step'
    : running ? progress
    : shown === 'failed' ? `Failed: ${stage?.error ?? 'unknown error'}${older}`
    : shown === 'cancelled' ? `Cancelled${older}`
    : shown === 'stale' ? late != null ? 'Finished after the panel changed: not used'
      : stage?.source_stale ? 'Its source is to be detailed again: detail that panel, then render this one'
      : stage?.continuation && resolved?.source_id != null && resolved.source_id !== stage.continuation.source
        ? `Drawn from #${stage.continuation.source}; its source is now #${resolved.source_id}`
      : 'The panel changed since this image was made'
    : shown === 'review' ? stage?.detail_stale ? 'To review: its face detail is not the episode\'s setting now' : 'To review: accept it or render again'
    : shown === 'accepted' ? 'Accepted'
    : panel.image_id != null ? 'Imported image' : 'No image yet'
  const b = bounds(panel.polygon)
  const key = (f: string) => `${panel.id}:${f}`
  const mono = (panel.colour_mode ?? episodeMode) === 'monochrome'
  // An expanding render's final prompt is known once its job expanded it (service.record_expansion).
  const sent = stage?.snapshot?.expanded ? stage.snapshot as { prompt: string; mono: { enabled: boolean; removed_tags: string[] } } : undefined
  // MOSS 3: the run's Picture 1 and the Anima-only stages it skipped (service.ANIMA_ONLY), each with its reason.
  const moss = stage?.snapshot?.renderer === 'moss'
    ? stage.snapshot as { picture?: { lead: number | null; artifact_id: number | null }; skipped?: { stage: string; reason: string }[] } : undefined
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`field-${panel.id}`} className="text-xs font-medium text-muted-foreground">Panel {panel.order + 1} prompt</label>
        <Textarea id={`field-${panel.id}`} rows={4} value={panel.prompt} placeholder="1girl, holding cup, smile, … (leads and scene tags join after these)" className="min-h-20 resize-none text-sm"
          onChange={(e) => onChange({ prompt: e.target.value }, key('prompt'))} />
      </div>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Scene</span>
        <select className={SELECT} value={panel.scene_id ?? ''} onChange={(e) => onChange({ scene_id: e.target.value || null }, null)}>
          <option value="">No scene</option>
          {scenes.map((s) => <option key={s.id} value={s.id}>Scene {sceneLabel(s)}</option>)}
        </select>
      </label>
      <div className="flex flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Leads, in the order their tags join</span>
        <CharacterChips value={panel.leads} onChange={(leads) => onChange({ leads }, null)} />
      </div>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Colour mode{panel.colour_mode ? ' · this panel only' : ''}</span>
        <select className={SELECT} value={panel.colour_mode ?? ''} onChange={(e) => onChange({ colour_mode: (e.target.value || null) as ColourMode | null }, null)}>
          <option value="">As the episode ({MODE_LABEL[episodeMode]})</option>
          <option value="colour">Colour</option>
          <option value="monochrome">Monochrome</option>
        </select>
      </label>
      <div className="flex items-end gap-2">
        <label className="flex min-w-0 flex-auto flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Continues from</span>
          <select className={SELECT} value={panel.continues_from ?? ''} onChange={(e) => onChange({ continues_from: e.target.value || null }, null)}>
            <option value="">None: drawn from its prompt</option>
            {sources.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
        </label>
        {panel.continues_from && (
          <div className="w-24 shrink-0">
            <Num label="Strength" value={panel.continuation_strength} min={0.2} max={0.8} step={0.05}
              onChange={(v) => onChange({ continuation_strength: Math.min(0.8, Math.max(0.2, Math.round(v * 100) / 100)) }, key('continuation-strength'))} />
          </div>
        )}
      </div>
      {!panel.continues_from && sources.length === 0 && (
        <p className="-mt-2 text-xs text-muted-foreground">No earlier panel has this scene, shot and angle to continue from.</p>
      )}
      {panel.continues_from && (
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Crop of the source, when its shape differs</span>
          <div role="group" aria-label="Crop of the source" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
            {([null, 'point'] as const).map((m) => (
              <button key={String(m)} type="button" aria-pressed={(panel.continuation_focus != null) === (m === 'point')}
                className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => onChange({ continuation_focus: m ? panel.continuation_focus ?? [0.5, 0.5] : null }, null)}>
                {m ? 'Centre on a point' : 'Around its faces'}
              </button>
            ))}
          </div>
          {panel.continuation_focus && (
            <div className="grid grid-cols-2 gap-2">
              {(['x', 'y'] as const).map((axis, i) => (
                <Num key={axis} label={`Source ${axis.toUpperCase()} (%)`} value={pct(panel.continuation_focus![i])} min={0} max={100} step={1}
                  onChange={(v) => {
                    const f = [...panel.continuation_focus!] as [number, number]
                    f[i] = Math.min(1, Math.max(0, v / 100))
                    onChange({ continuation_focus: f }, key(`continuation-focus-${axis}`))
                  }} />
              ))}
            </div>
          )}
        </div>
      )}
      <PoseFields panel={panel} poses={poses} resolved={resolved} stage={stage} episodeId={episodeId} onChange={onChange} />
      <div className="flex flex-col gap-1 rounded-[6px] border p-2" aria-label="What a render sends">
        <span className="text-xs font-medium text-muted-foreground">Renders with</span>
        {!resolved ? <span className="text-xs text-muted-foreground">Resolving…</span>
          : resolved.error ? <span role="alert" className="text-xs font-medium text-destructive">{resolved.error}</span>
          : <>
            <span className="line-clamp-4 text-xs break-words" title={resolved.prompt ?? ''}>{resolved.prompt}</span>
            {resolved.colour_mode === 'monochrome' && (
              <span className="text-xs text-muted-foreground break-words">
                {resolved.removed_tags.length ? `Monochrome removes ${resolved.removed_tags.join(' · ')}` : 'Monochrome: no colour tags to remove'}
              </span>
            )}
            {/* Phase 19.5: the prompt ends with who stands where, after any expansion. */}
            {(resolved.hint || resolved.hint_note) && (
              <span className="text-xs text-muted-foreground break-words">
                {resolved.hint ? `Ends with the scene's staging: ${resolved.hint}` : `${resolved.hint_note[0].toUpperCase()}${resolved.hint_note.slice(1)}.`}
              </span>
            )}
            {resolved.expand && (
              <span className="text-xs text-muted-foreground">An LLM expands these as it renders{resolved.colour_mode === 'monochrome' ? ', and its colour tags go too' : ''}</span>
            )}
            {resolved.loras.length > 0 && (
              <span className="text-xs font-medium text-muted-foreground tabular-nums">
                {resolved.loras.map((l) => `${loraLabel(String(l.name))} ×${l.strength_model ?? 1}`).join(' · ')}
              </span>
            )}
          </>}
        {resolved && (
          <span className="text-xs font-medium text-muted-foreground tabular-nums">
            {resolved.render_size.join(' × ')} px{resolved.ratio_clamped ? ': the frame is past 4:1, so it shows a crop of this' : ''}
          </span>
        )}
        {resolved?.source_error ? <span role="alert" className="text-xs font-medium text-destructive break-words">{resolved.source_error}</span>
          : resolved?.source_id != null && (
            <span className="text-xs font-medium text-muted-foreground tabular-nums">
              Redrawn from image #{resolved.source_id} at {panel.continuation_strength}; if its shape differs, cropped
              {panel.continuation_focus ? ' on your point' : ' around its faces'}
            </span>
          )}
      </div>
      {stage?.continuation && (
        <div className="flex items-center gap-2 rounded-[6px] border p-2" aria-label="What the last render was drawn from">
          <img src={posterUrl(stage.continuation.crop_artifact_id ?? stage.continuation.source)} alt="The last render's source"
            className={`h-12 w-auto rounded-[4px] object-cover ${mono ? 'grayscale' : ''}`} />
          <span className="text-xs text-muted-foreground tabular-nums break-words">
            Last render drawn from #{stage.continuation.source}
            {stage.continuation.crop ? `, cropped ${CROP_PLACED[stage.continuation.crop.placed ?? ''] ?? ''}to ${stage.continuation.crop.size.join(' × ')} px (#${stage.continuation.crop_artifact_id ?? '…'})` : ''}
            {` at ${stage.continuation.strength}`}
          </span>
        </div>
      )}
      {sent && (
        <div className="flex flex-col gap-1 rounded-[6px] border p-2" aria-label="What the last render sent">
          <span className="text-xs font-medium text-muted-foreground">Last render sent, expanded</span>
          <span className="line-clamp-4 text-xs break-words" title={sent.prompt}>{sent.prompt}</span>
          {sent.mono.enabled && sent.mono.removed_tags.length > 0 && (
            <span className="text-xs text-muted-foreground break-words">Monochrome removed {sent.mono.removed_tags.join(' · ')}</span>
          )}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" className="text-sm" disabled={busy || running || !!blocked || (resolved ? !!resolved.error || !!resolved.source_error || !!resolved.pose_error : !panel.prompt.trim())}
          onClick={onRender} title={blocked ?? resolved?.pose_error ?? undefined}>
          {panel.image_id != null || group ? 'Render again' : 'Render'}
        </Button>
        <Button size="sm" variant="ghost" className="text-sm" disabled={busy || running} onClick={() => file.current?.click()}><ImageUp />Image file</Button>
        <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) onImport(f); e.target.value = '' }} />
        {/* Last, so it going away after a click moves nothing under the pointer. */}
        {stage && shown === 'review' && <Button size="sm" className="text-sm" disabled={busy || stage.detail_stale} onClick={() => onAccept(stage)}><Check />Accept</Button>}
      </div>
      <p className={`-mt-1 text-xs tabular-nums ${blocked ? 'font-medium text-destructive' : 'text-muted-foreground'}`}>
        {blocked ? `Can't render ${candidates} candidates: set 1 under Renders, or fetch the scorer (Models screen)`
          : `${candidates} candidate${candidates === 1 ? '' : 's'} per render${when ? ` · ${when}` : ''}`}
      </p>
      <div className={`relative flex h-7 items-center gap-2 overflow-hidden rounded-[6px] border pl-3 text-xs font-medium tabular-nums ${shown === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>
        {running && <span aria-hidden className="absolute inset-y-0 left-0 bg-primary/25 transition-[width] duration-300" style={{ width: `${(job?.progress ?? 0) * 100}%` }} />}
        <span role="status" className="relative truncate" title={status}>{status}</span>
        {shown === 'running' && stage && (
          <button type="button" aria-label={`Cancel job ${stage.job_id}`} className="relative ml-auto grid h-7 w-7 place-items-center hover:text-foreground"
            onClick={() => onCancel(stage)}>
            <X className="size-3.5" />
          </button>
        )}
      </div>
      {moss && (
        <ul aria-label="Rendered on MOSS" className="-mt-1 space-y-0.5 text-xs text-muted-foreground">
          <li>MOSS + CharRef · {moss.picture?.artifact_id != null ? `Picture 1: #${moss.picture.artifact_id}` : 'no reference picture: drawn from its tags'}</li>
          {(moss.skipped ?? []).map((s) => <li key={s.stage}>Skipped: {s.reason}</li>)}
        </ul>
      )}
      {group && stage && kept?.selected_raw_id != null && (
        <section aria-label="Kept image" className="flex flex-col gap-1.5">
          <div className="flex h-7 items-center gap-2">
            <span className="text-xs font-medium text-muted-foreground">Kept image</span>
            {kept.detailed_id != null && (
              <div role="group" aria-label="Kept image view" className="ml-auto flex h-7 rounded-[6px] bg-muted p-0.5">
                {(['detailed', 'raw'] as const).map((v) => (
                  <button key={v} type="button" aria-pressed={view === v}
                    className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    onClick={() => setView(v)}>
                    {v === 'detailed' ? 'Face detail' : 'Raw'}
                  </button>
                ))}
              </div>
            )}
          </div>
          <img src={posterUrl(view === 'raw' || kept.detailed_id == null ? kept.selected_raw_id : kept.detailed_id)}
            alt={view === 'raw' || kept.detailed_id == null ? 'The kept image as rendered' : 'The kept image with its faces detailed'}
            className={`max-h-48 w-full rounded-[6px] bg-muted object-contain ${mono ? 'grayscale' : ''}`} />
          <p className={`text-xs tabular-nums ${redetail ? 'font-medium text-destructive' : 'text-muted-foreground'}`}>
            {running && stage.phase === 'detailing' ? `#${kept.selected_raw_id} · its faces are being detailed`
              : redetail ? `${detailFaces ? 'The face detail setting changed since: detail it again' : 'Face detail is off now: use the raw image'}${shown === 'review' ? ' before accepting' : ''}`
              : kept.detail_status === 'done' ? `#${view === 'raw' ? kept.selected_raw_id : kept.detailed_id} · faces detailed in ${seconds(kept.detail_seconds ?? 0)}`
              : kept.detail_status === 'no_faces' ? `#${kept.selected_raw_id} · no face found, so the raw image is used`
              : kept.detail_status === 'disabled' ? `#${kept.selected_raw_id} · face detail was off`
              : `#${kept.selected_raw_id} · made before face detail`}
          </p>
          {redetail && group.selected_index != null && (
            <Button size="sm" variant="secondary" className="self-start text-sm" disabled={busy || running} onClick={() => onKeep(group.selected_index!)}>
              {detailFaces ? <><ScanFace />Detail again</> : 'Use the raw image'}
            </Button>
          )}
        </section>
      )}
      {group && stage && (
        <CandidatePicker group={group} stage={stage} current={shown !== 'stale'} mono={mono} busy={busy || running} onKeep={onKeep} onResume={onResume} />
      )}
      {!group && (panel.image_id != null || late != null) && (
        <div className="flex gap-2" aria-label="Images">
          {panel.image_id != null && (
            <figure className="flex flex-col gap-1">
              <img src={posterUrl(panel.image_id)} alt="The panel's image" className={`h-20 w-auto rounded-[6px] object-cover ${mono ? 'grayscale' : ''}`} />
              <figcaption className="text-xs font-medium text-muted-foreground tabular-nums">#{panel.image_id}{panel.seed != null ? ` · seed ${panel.seed}` : ' · imported'}</figcaption>
            </figure>
          )}
          {late != null && (
            <figure className="flex flex-col gap-1 opacity-70">
              <img src={posterUrl(late)} alt="A late result, kept in the episode" className="h-20 w-auto rounded-[6px] object-cover" />
              <figcaption className="text-xs font-medium text-muted-foreground tabular-nums">#{late} · late, kept</figcaption>
            </figure>
          )}
        </div>
      )}
      <div className="flex items-center gap-1">
        <span className="text-xs font-medium text-muted-foreground">Reading order</span>
        <Button size="sm" variant="ghost" className="ml-auto text-sm" disabled={panel.order === 0} onClick={() => onReorder(-1)}>Earlier</Button>
        <Button size="sm" variant="ghost" className="text-sm" disabled={panel.order === count - 1} onClick={() => onReorder(1)}>Later</Button>
      </div>
      <BoxFields label="Frame" box={b} onChange={(box, f) => onChange(withFrame(panel, fitPolygon(panel.polygon, box)), key(f))} />
      <Vertices polygon={panel.polygon} onChange={(polygon, k) => onChange(withFrame(panel, polygon), k && key(k))} />
      <fieldset className="flex flex-col gap-2">
        <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Border and bleed (recompose, no new render)</legend>
        <div className="flex items-end gap-2">
          <div role="group" aria-label="Border" className="flex h-8 w-fit shrink-0 rounded-[6px] bg-muted p-0.5">
            {([true, false] as const).map((on) => (
              <button key={String(on)} type="button" aria-pressed={panel.border.enabled === on}
                className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => onChange({ border: { ...panel.border, enabled: on } }, null)}>
                {on ? 'Bordered' : 'Borderless'}
              </button>
            ))}
          </div>
          {panel.border.enabled && (
            <Num label="Line (px)" value={panel.border.width} min={1} max={40} step={1}
              onChange={(v) => onChange({ border: { ...panel.border, width: Math.round(v) } }, key('border-width'))} />
          )}
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Bleed to the page edge (its nearest edge moves there)</span>
          <div role="group" aria-label="Bleed" className="flex h-7 w-full rounded-[6px] bg-muted p-0.5">
            {SIDES.map((s) => (
              <button key={s} type="button" aria-pressed={panel.bleed_edges.includes(s)}
                className="flex-auto rounded-[4px] px-1.5 text-xs font-medium text-muted-foreground capitalize aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => onChange(setBleed(panel, s, !panel.bleed_edges.includes(s)), null)}>
                {s}
              </button>
            ))}
          </div>
        </div>
      </fieldset>
      <fieldset className="flex flex-col gap-2">
        <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Crop (recomposes, no new render)</legend>
        <div role="group" aria-label="Fit" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
          {(['cover', 'contain'] as const).map((m) => (
            <button key={m} type="button" aria-pressed={panel.crop.mode === m}
              className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              onClick={() => onChange({ crop: { ...panel.crop, mode: m } }, null)}>
              {m === 'cover' ? 'Fill the frame' : 'Show all'}
            </button>
          ))}
        </div>
        <div className="grid grid-cols-2 gap-2">
          {(['x', 'y'] as const).map((axis, i) => (
            <Num key={axis} label={`Focus ${axis.toUpperCase()} (%)`} value={pct(panel.crop.focal[i])} min={0} max={100} step={1}
              onChange={(v) => { const f = [...panel.crop.focal] as [number, number]; f[i] = v / 100; onChange({ crop: { ...panel.crop, focal: f } }, key(`focal-${axis}`)) }} />
          ))}
        </div>
      </fieldset>
      <Button size="sm" variant="ghost" className="self-start text-sm" disabled={count === 1 || linesFirst > 0} onClick={onDelete}><Trash2 />Delete panel</Button>
      {count > 1 && linesFirst > 0 && (
        <p className="-mt-2 text-xs font-medium text-muted-foreground">
          Its {linesFirst} written line{linesFirst === 1 ? '' : 's'} would go with it: delete {linesFirst === 1 ? 'it' : 'them'} or move {linesFirst === 1 ? 'it' : 'them'} to another panel first.
        </p>
      )}
    </div>
  )
}

const POSE_MODE: Record<PanelPose['mode'], string> = { auto: 'Auto', pinned: 'Pinned', off: 'Off' }

/** The panel's pose (phase 16): Auto takes the library's best fit when it renders, Pinned one entry
 *  at one revision, Off none. The preview shows the skeleton a render takes now, and why; the last
 *  render's map and reason sit under it. Depth and line maps of its image join the pose, three
 *  controls in all. Save pose adds its rendered image to the library. */
function PoseFields({ panel, poses, resolved, stage, episodeId, onChange }: {
  panel: Panel
  poses: Entry[]
  resolved?: Resolved
  stage?: Stage
  episodeId: string
  onChange: (patch: PanelPatch, key: string | null) => void
}) {
  const pose = panel.pose ?? DEFAULT_POSE
  const controls = panel.controls ?? []
  const [capture, setCapture] = useState(false)
  const [extracting, setExtracting] = useState<{ busy: string | null; error: string | null }>({ busy: null, error: null })
  const set = (patch: Partial<PanelPose>, k: string | null = null) => onChange({ pose: { ...pose, ...patch } }, k && `${panel.id}:pose-${k}`)
  const plan = resolved?.pose as Plan | undefined
  const last = stage?.pose as Plan | null | undefined
  const pinned = poses.find((e) => e.id === pose.pose_id)
  const [w, h] = resolved?.render_size ?? [1, 1]
  const pick = (e: Entry) => set({ mode: 'pinned', pose_id: e.id, pose_revision: e.revision })
  async function extract(type: 'depth' | 'grey') {
    setExtracting({ busy: `Extracting ${type === 'grey' ? 'lines' : 'depth'}…`, error: null })
    try {
      const map = await runJob('control.extract', { source: panel.image_id, type })
      // Onto the controls the panel has now: chips edited or removed while this ran stay as they are.
      onChange((now) => ({ controls: [...(now.controls ?? []), { type: type === 'grey' ? 'any' : 'depth', map, strength: 1, start: 0, end: 1 }] }), null)
      setExtracting({ busy: null, error: null })
    } catch (e) {
      setExtracting({ busy: null, error: `extract ${type === 'grey' ? 'lines' : 'depth'}: ${(e as Error).message}` })
    }
  }
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Pose from the library</legend>
      <div role="group" aria-label="Pose" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
        {(['auto', 'pinned', 'off'] as const).map((m) => (
          <button key={m} type="button" aria-pressed={pose.mode === m} disabled={m === 'pinned' && poses.length === 0}
            title={m === 'pinned' && poses.length === 0 ? 'The library is empty: save a pose first' : undefined}
            className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => {
              if (m === pose.mode) return
              if (m !== 'pinned') return set({ mode: m, pose_id: null, pose_revision: null })
              pick(poses.find((e) => e.id === plan?.entry_id) ?? poses[0])
            }}>
            {POSE_MODE[m]}
          </button>
        ))}
      </div>
      {pose.mode === 'pinned' && (
        <div className="flex items-end gap-2">
          <label className="flex min-w-0 flex-auto flex-col gap-1.5">
            <span className="text-xs font-medium text-muted-foreground">Pinned pose</span>
            <select className={SELECT} value={pose.pose_id ?? ''} onChange={(e) => { const p = poses.find((q) => q.id === e.target.value); if (p) pick(p) }}>
              {!pinned && <option value={pose.pose_id ?? ''}>{pose.pose_id?.slice(0, 8)} (deleted)</option>}
              {poses.map((e) => <option key={e.id} value={e.id}>{e.id.slice(0, 8)} · {entryLabel(e)}</option>)}
            </select>
          </label>
          {pinned && pinned.revision !== pose.pose_revision && (
            <Button size="sm" variant="secondary" className="text-sm" onClick={() => pick(pinned)}>Pin revision {pinned.revision}</Button>
          )}
        </div>
      )}
      {pose.mode !== 'off' && (
        <>
          <div className="grid grid-cols-3 gap-2">
            <Num label="Strength" value={pose.strength} min={0} max={2} step={0.05} onChange={(v) => set({ strength: v }, 'strength')} />
            <Num label="From" value={pose.start} min={0} max={1} step={0.05} onChange={(v) => set({ start: v, end: Math.max(v, pose.end) }, 'start')} />
            <Num label="To" value={pose.end} min={0} max={1} step={0.05} onChange={(v) => set({ end: v, start: Math.min(v, pose.start) }, 'end')} />
          </div>
          <div role="group" aria-label="Pose fit" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
            {(['contain', 'cover'] as const).map((f) => (
              <button key={f} type="button" aria-pressed={pose.fit === f}
                className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => set({ fit: f })}>
                {f === 'contain' ? 'Whole pose, centred' : 'Fill the render'}
              </button>
            ))}
          </div>
        </>
      )}
      <div className="flex gap-2 rounded-[6px] border p-2" aria-label="The pose a render takes">
        {plan?.status === 'applied' && (
          <Skeleton people={plan.keypoints ?? []} w={w} h={h} className="h-20 w-auto shrink-0 rounded-[4px] bg-black" />
        )}
        <span role={plan?.status === 'error' || resolved?.pose_error ? 'alert' : undefined}
          className={`text-xs break-words ${plan?.status === 'error' || resolved?.pose_error ? 'font-medium text-destructive' : plan?.status === 'no_match' ? 'font-medium' : 'text-muted-foreground'}`}>
          {!plan ? 'Resolving…' : resolved?.pose_error && plan.status !== 'error' ? `${plan.reason}. Can't render: ${resolved.pose_error}` : plan.reason}
        </span>
      </div>
      {last && (
        <div className="flex items-center gap-2" aria-label="The last render's pose">
          {last.control_artifact_id != null && (
            <img src={posterUrl(last.control_artifact_id)} alt="The last render's pose map" className="h-12 w-auto rounded-[4px] bg-black object-contain" />
          )}
          <span className="text-xs text-muted-foreground tabular-nums break-words">
            Last render{last.control_artifact_id != null ? ` (map #${last.control_artifact_id})` : ''}: {last.reason}
          </span>
        </div>
      )}
      <div className="flex flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Depth and lines of its image ({MAX_CONTROLS} controls with the pose)</span>
        <ControlChips value={controls} busy={extracting.busy} error={extracting.error}
          onChange={(cs) => onChange({ controls: cs as Panel['controls'] }, null)} onEdit={() => {}} />
      </div>
      {panel.image_id != null && (
        <div className="flex flex-wrap gap-1">
          <Button size="sm" variant="ghost" className="text-sm" disabled={!!extracting.busy || controls.length >= MAX_CONTROLS} onClick={() => void extract('depth')}>Depth</Button>
          <Button size="sm" variant="ghost" className="text-sm" disabled={!!extracting.busy || controls.length >= MAX_CONTROLS} onClick={() => void extract('grey')}>Lines</Button>
          <Button size="sm" variant="secondary" className="ml-auto text-sm" disabled={panel.seed == null}
            title={panel.seed == null ? 'An imported image cannot join the library: render the panel' : `Add image #${panel.image_id}'s pose to the library`}
            onClick={() => setCapture(true)}>
            Save pose
          </Button>
        </div>
      )}
      {capture && panel.image_id != null && (
        <PoseCapture episodeId={episodeId} panelId={panel.id} source={panel.image_id} onClose={() => setCapture(false)} />
      )}
    </fieldset>
  )
}

/** The selected line: what it says (text, emotion, panel) and how its balloon draws it (font
 *  override, box, rotation, tail). The status row under the text is the preview's lettering:
 *  the size it fits at, a balloon grown to fit, or an overflow that blocks the export. */
function LineInspector({ bubble, line, owner, panels, limits, lettered, who, placement, placementStatus, onLine, onBubble, onMove, onDelete, artworkBusy, artworkChecking, artworkError, artworkStatus, artworkJob, onCancelArt, pageSvg, onGenerate, onInterior }: {
  bubble: Bubble
  line: Line
  owner: Panel
  panels: Panel[]
  limits: Doc['settings']
  lettered?: Lettered
  who: (ref: string) => string
  placement?: Placement // its balloon's latest placement
  placementStatus: PagePlacement['status']
  onLine: (patch: Partial<Line>, key: string | null) => void
  onBubble: (patch: Partial<Bubble>, key: string | null) => void
  onMove: (panelId: string) => void
  onDelete: () => void
  artworkBusy: boolean
  artworkChecking: boolean
  artworkError: string | null
  artworkStatus?: components['schemas']['BalloonArtRun'] | null
  artworkJob?: JobState
  onCancelArt: () => void
  pageSvg: string
  onGenerate: () => void
  onInterior: (polygon: Point[]) => void
}) {
  const [drawing, setDrawing] = useState<string | null>(null)
  const [polygon, setPolygon] = useState<Point[]>([])
  const [coordinates, setCoordinates] = useState('')
  const artworkKey = bubble.generated ? `${bubble.generated.art_id}:${bubble.generated.hash}` : null
  const drawingCurrent = artworkKey !== null && drawing === artworkKey
  const coordinatePoints = coordinates.trim().split('\n').filter(Boolean).map((s) => s.split(',').map(Number))
  const validCoordinates = coordinatePoints.length >= 3 && coordinatePoints.length <= 512 && coordinatePoints.every((p) => p.length === 2 && p.every((v) => Number.isFinite(v) && v >= 0 && v <= 100))
  const repairArt = artRect(owner, bubble.generated?.size ?? owner.render_size ?? [W,H])
  const count = lineLength(line.text)
  const font = bubble.style_overrides.font_id
  const status = !line.text.trim() || !lettered ? null
    : lettered.overflow ? { error: true, text: 'Does not fit even at 24 px: shorten it, add a break or enlarge the balloon. Export is blocked.' }
    : { error: false, text: `Fits at ${Math.round(lettered.font_px)} px${lettered.grown ? ' · balloon grown to fit' : ''}` }
  const key = (f: string) => `${bubble.id}:${f}`
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="sr-only">Line</legend>
      <label className="flex flex-col gap-1.5 text-xs font-medium text-muted-foreground">
        Balloon mode
        <select aria-label="Balloon mode" className={SELECT} value={bubble.mode} disabled={artworkBusy}
          onChange={(e) => onBubble({ mode: e.target.value as Bubble['mode'], position_locked: true }, null)}>
          <option value="vector">Vector</option><option value="generated">Generated</option>
        </select>
      </label>
      {bubble.mode === 'generated' && <div className="flex flex-col gap-2">
        <p role="status" className="text-xs text-muted-foreground break-words">
          {artworkStatus?.status === 'running' ? `${artworkStatus.cancelling ? 'Cancelling' : 'Generating'}${artworkJob ? ` · ${Math.round(artworkJob.progress * 100)}%` : ''}`
            : artworkStatus?.status === 'failed' ? `Failed: ${artworkStatus.error}`
            : artworkChecking ? artworkError ? `Artwork unavailable: ${artworkError}` : 'Checking artwork…'
            : bubble.generated ? `${bubble.generated.detection} · ${bubble.generated.reason ?? `confidence ${Math.round(bubble.generated.confidence * 100)}%`}` : 'Generate an empty balloon after placing its box. Text stays editable.'}
        </p>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" disabled={artworkBusy || !owner.image_id} onClick={onGenerate}>{bubble.generated ? 'Retry' : 'Generate artwork'}</Button>
          <Button size="sm" variant="ghost" disabled={artworkBusy || !bubble.generated} onClick={() => { setDrawing(drawingCurrent ? null : artworkKey); setPolygon([]); setCoordinates('') }}>Draw interior</Button>
          <Button size="sm" variant="ghost" disabled={artworkBusy} onClick={() => onBubble({ mode: 'vector' }, null)}>Use vector</Button>
          {artworkStatus?.status === 'running' && <Button size="sm" variant="ghost" disabled={artworkStatus.cancelling} onClick={onCancelArt}>Cancel artwork</Button>}
        </div>
        {drawingCurrent && bubble.generated && <div className="flex flex-col gap-2">
          <p className="text-xs text-muted-foreground">Click the interior corners in order. Coordinates below also work with the keyboard.</p>
          <svg role="img" aria-label="Draw balloon interior" viewBox={`0 0 ${W} ${H}`} className="w-full rounded-md border border-border cursor-crosshair"
            onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); const points: Point[] = [...polygon, [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]]; setPolygon(points); setCoordinates(points.map(([x,y]) => `${(x*100).toFixed(2)},${(y*100).toFixed(2)}`).join('\n')) }}>
            <image href={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(pageSvg)}`} width={W} height={H} />
            {bubble.generated && <>
              <clipPath id={`interior-panel-${bubble.id}`}><polygon points={owner.polygon.map(([x,y]) => `${x * W},${y * H}`).join(' ')} /></clipPath>
              <image href={`${baseUrl}/artifacts/${bubble.generated.art_id}/file`} x={repairArt.x} y={repairArt.y} width={repairArt.w} height={repairArt.h}
                preserveAspectRatio="none" clipPath={`url(#interior-panel-${bubble.id})`} />
            </>}
            <polygon points={polygon.map(([x,y]) => `${x * W},${y * H}`).join(' ')} fill="rgba(214,41,181,0.3)" stroke="#d629b5" strokeWidth={8} />
          </svg>
          <label className="flex flex-col gap-1.5 text-xs text-muted-foreground">Interior coordinates (x,y in page %, one vertex per line)
            <Textarea aria-label="Interior coordinates" rows={4} value={coordinates}
              onChange={(e) => { setCoordinates(e.target.value); const pts = e.target.value.split('\n').filter(Boolean).map((s) => s.split(',').map(Number)); if (pts.every((p) => p.length === 2 && p.every((v) => Number.isFinite(v) && v >= 0 && v <= 100))) setPolygon(pts.map(([x,y]) => [x/100,y/100])) }} />
          </label>
          <div className="flex gap-2"><Button size="sm" disabled={artworkBusy || !bubble.generated || !validCoordinates} onClick={() => onInterior(polygon)}>Save interior</Button>
            <Button size="sm" variant="ghost" onClick={() => { setPolygon([]); setCoordinates('') }}>Clear points</Button></div>
        </div>}
      </div>}
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`field-${bubble.id}`} className="flex text-xs font-medium text-muted-foreground">
          Line (Enter breaks the line)
          <span className={`ml-auto tabular-nums ${count > limits.max_chars ? 'text-destructive' : ''}`}>{count}/{limits.max_chars}</span>
        </label>
        <Textarea id={`field-${bubble.id}`} rows={3} value={line.text} placeholder="대사를 입력하세요" className="min-h-16 resize-none text-sm"
          onChange={(e) => onLine({ text: e.target.value }, key('text'))} />
        {/* Always in the layout: the fields below never move as the status comes and goes. */}
        <p role={status?.error ? 'alert' : 'status'} className={`min-h-4 text-xs font-medium ${status?.error ? 'text-destructive' : 'text-muted-foreground'}`}>{status?.text}</p>
      </div>
      <div role="group" aria-label="Emotion" className="flex flex-wrap gap-0.5 rounded-[6px] bg-muted p-0.5">
        {EMOTIONS.map((e) => (
          <button key={e} type="button" aria-pressed={line.emotion === e}
            className="h-6 flex-1 rounded-[4px] px-1.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => onLine({ emotion: e }, null)}>
            {EMOTION_LABEL[e]}
          </button>
        ))}
      </div>
      {line.emotion !== 'narration' && (
        <label className="flex min-w-0 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Speaker (the tail points at their anchor)</span>
          <select className={SELECT} value={line.speaker_ref ?? ''} onChange={(e) => onLine({ speaker_ref: e.target.value || null }, null)}>
            <option value="">No one named: no tail</option>
            {[...new Set([...castOf(owner), ...(line.speaker_ref ? [line.speaker_ref] : [])])].map((ref) => (
              <option key={ref} value={ref}>{who(ref)}{castOf(owner).includes(ref) ? '' : ' (not in this panel)'}</option>
            ))}
          </select>
        </label>
      )}
      <div className="grid grid-cols-2 gap-2">
        <label className="flex min-w-0 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Panel</span>
          <select className={SELECT} value={owner.id} onChange={(e) => onMove(e.target.value)}>
            {panels.map((p) => (
              <option key={p.id} value={p.id} disabled={p.id !== owner.id && p.lines.length >= limits.bubbles_per_panel}>Panel {p.order + 1}</option>
            ))}
          </select>
        </label>
        <label className="flex min-w-0 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Font</span>
          <select className={SELECT} value={font ?? ''}
            onChange={(e) => onBubble({ style_overrides: { font_id: (e.target.value || null) as FontId | null } }, null)}>
            <option value="">{FONTS[EMOTION_FONT[line.emotion]]} (emotion)</option>
            {(Object.keys(FONTS) as FontId[]).map((f) => <option key={f} value={f}>{FONTS[f]}</option>)}
          </select>
        </label>
      </div>
      <Placed placement={placement} status={placementStatus} locked={!!bubble.position_locked} written={!!line.text.trim()}
        onReset={() => onBubble({ position_locked: false }, null)} />
      {/* A box, turn or tail set here is placed by hand, as a drag on the page is: Place balloons keeps it. */}
      <BoxFields label="Balloon" box={bubble.box} onChange={(box, f) => onBubble({ box, position_locked: true }, key(f))} />
      <Num label="Rotation (°)" value={bubble.rotation} min={-180} max={180} onChange={(v) => onBubble({ rotation: Math.round(v), position_locked: true }, key('rotation'))} />
      <div className="flex flex-col gap-1.5">
        <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          <input type="checkbox" className="size-4 accent-primary" checked={bubble.tail !== null} disabled={line.emotion === 'narration'}
            onChange={(e) => onBubble({ tail: e.target.checked ? clampPoint([bubble.box.x + bubble.box.w / 2, bubble.box.y + bubble.box.h + 0.06]) : null, position_locked: true }, null)} />
          {line.emotion === 'narration' ? 'Narration has no tail' : line.emotion === 'thought' ? 'Tail, as bubbles (drag its tip on the page)' : 'Tail (drag its tip on the page)'}
        </label>
        {bubble.tail && line.emotion !== 'narration' && (
          <div className="grid grid-cols-2 gap-2">
            {(['x', 'y'] as const).map((axis, i) => (
              <Num key={axis} label={`Tip ${axis.toUpperCase()} (%)`} value={pct(bubble.tail![i])} min={0} max={100} step={0.5}
                onChange={(v) => { const t = [...bubble.tail!] as [number, number]; t[i] = v / 100; onBubble({ tail: clampPoint(t), position_locked: true }, key(`tail-${axis}`)) }} />
            ))}
          </div>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="ghost" className="text-sm" disabled={font === null && bubble.rotation === 0}
          onClick={() => onBubble({ style_overrides: { font_id: null }, rotation: 0 }, null)}><RotateCcw />Reset style</Button>
        <Button size="sm" variant="ghost" className="text-sm" onClick={onDelete}><Trash2 />Delete line</Button>
      </div>
    </fieldset>
  )
}

/** A balloon's placement (phase 19): placed by hand or not, what was flagged, and why it went where
 *  it did — the cost's terms, which the inspector shows rather than a bare score. */
function Placed({ placement, status, locked, written, onReset }: {
  placement?: Placement; status: PagePlacement['status']; locked: boolean; written: boolean; onReset: () => void
}) {
  const e = placement?.explain as Record<string, number | string | boolean | null> | undefined
  const share = (k: string) => `${Math.round(Number(e?.[k] ?? 0) * 100)}%`
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium text-muted-foreground">
          {locked ? 'Placed by hand: Place balloons keeps it' : !written ? 'Empty: never placed' : !placement ? 'Not placed yet' : status === 'stale' ? 'Placed automatically, before your last edits' : 'Placed automatically'}
        </span>
        {locked && <Button size="sm" variant="ghost" className="ml-auto text-sm" onClick={onReset}><LockOpen />Reset placement</Button>}
      </div>
      {placement?.attention.map((a) => (
        <p key={a} role={a === 'collision' || a === 'overflow' ? 'alert' : undefined}
          className={`text-xs font-medium break-words ${a === 'collision' || a === 'overflow' ? 'text-destructive' : 'text-foreground'}`}>
          {ATTENTION[a]}{a === 'unknown_speaker' && e?.speaker ? ` (${e.speaker})` : ''}{a === 'uncertain_detection' && e?.detection ? ` (${e.detection})` : ''}
        </p>
      ))}
      {e && (
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer font-medium">Why here · cost {Number(e.cost).toFixed(2)}</summary>
          <p className="pt-1 tabular-nums break-words">
            Covers {share('face')} face, {share('body')} body, {share('bubble')} balloons · tail {share('tail')} of the panel away · {share('reading')} from its reading start
            {e.inverted ? ' · reads out of order' : ''}{e.crosses ? ' · its line to the speaker crosses another face or tail' : ''} · lettered at {placement!.px} px · {String(e.clean)} clean of {String(e.fits)} positions that fit
          </p>
        </details>
      )}
    </div>
  )
}

type ColourProps = {
  settings: SceneColour // the draft's
  enabled: boolean // the episode's Scene colours
  members: { panel: Panel; label: string; mono: boolean }[] // the scene's panels, in reading order
  view?: SceneColourView // the saved episode's
  tints: Record<string, PanelColourView>
  job?: JobState
  unsaved: boolean
  busy: boolean
  onChange: (patch: Partial<SceneColour>, key: string | null) => void
  onMatch: () => void
  onCancel: (runId: string) => void
}

const REFERENCE_BY: Record<string, string> = { user: 'your pick', accepted: 'the first accepted panel', only: 'its only colour panel' }

/** What a panel's colour match is, in a few words (phase 17). */
function tintText(t: PanelColourView | undefined, mono: boolean, excluded: boolean): string {
  if (mono) return 'monochrome: never matched'
  if (excluded) return 'left as rendered'
  if (!t) return 'no image yet'
  const r = t.result
  if (!r) return t.planned === 'done' || t.planned === null ? 'not matched yet' : 'as rendered'
  if (!t.current) return t.required ? 'stale: match again' : 'as rendered'
  return r.status === 'done' ? `matched · #${r.matched_id} at ${r.strength}` : 'as rendered'
}

/** A scene's colour match: the reference, the strength, each panel before and after, and Match. */
function SceneColours({ c }: { c: ColourProps }) {
  const [after, setAfter] = useState<Record<string, boolean>>({})
  const run = c.view?.run
  const running = run?.status === 'running'
  const withArt = c.members.filter((m) => m.panel.image_id != null)
  const refId = c.view?.reference_panel_id
  const refLabel = c.members.find((m) => m.panel.id === refId)?.label
  const stale = c.members.filter((m) => c.tints[m.panel.id]?.required && !c.tints[m.panel.id]?.current).length
  // An unsaved strength: the saved matches are not what Match makes now.
  const restrength = !!c.view && c.settings.strength !== c.view.strength
  // colour.GAP, judged by the server: the panel's mean colour is further from the reference's than drift
  const far = c.members.filter((m) => c.tints[m.panel.id]?.far && !c.settings.excluded.includes(m.panel.id)).map((m) => m.label)
  const status = running ? (run.cancelling ? 'Cancelling' : c.job?.status === 'running' ? `Matching ${Math.round(c.job.progress * 100)}%` : 'Queued')
    : run?.status === 'failed' ? `Failed: ${run.error ?? 'unknown error'}` : run?.status === 'cancelled' ? 'Cancelled'
    : restrength ? `Strength ${c.settings.strength}, unsaved: Match to apply it`
    : stale ? `${stale} panel${stale === 1 ? '' : 's'} to match` : withArt.length ? 'Every panel is current' : 'No panel has an image yet'
  return (
    <fieldset className="flex flex-col gap-2" disabled={!c.enabled}>
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Colour match{c.enabled ? '' : ' · off for this episode (Renders)'}</legend>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Reference</span>
        <select className={SELECT} value={c.settings.reference_panel_id ?? ''} onChange={(e) => c.onChange({ reference_panel_id: e.target.value || null }, null)}>
          <option value="">Auto: the first accepted panel</option>
          {withArt.map((m) => <option key={m.panel.id} value={m.panel.id}>{m.label}</option>)}
          {c.settings.reference_panel_id && !withArt.some((m) => m.panel.id === c.settings.reference_panel_id) && (
            <option value={c.settings.reference_panel_id}>A panel no longer in this scene</option>
          )}
        </select>
      </label>
      <p role={c.view?.error ? 'alert' : undefined} className={`text-xs tabular-nums break-words ${c.view?.error ? 'font-medium text-destructive' : 'text-muted-foreground'}`}>
        {c.view?.error ? `Can't match: ${c.view.error}`
          : refLabel ? `Matched to ${refLabel} (#${c.view?.reference_artifact_id}), ${REFERENCE_BY[c.view?.reference_by ?? ''] ?? ''}` : 'No reference yet'}
        {c.unsaved ? ' · as saved; Match saves your edits first' : ''}
      </p>
      <Num label="Strength (0: as rendered)" value={c.settings.strength} min={0} max={1} step={0.05}
        onChange={(v) => c.onChange({ strength: Math.min(1, Math.max(0, Math.round(v * 100) / 100)) }, 'strength')} />
      <ul aria-label="Panels of the scene" className="flex flex-col gap-2">
        {c.members.map((m) => {
          const t = c.tints[m.panel.id]
          const excluded = c.settings.excluded.includes(m.panel.id)
          const matched = t?.current && t.result?.status === 'done' ? t.result : null // a stale match is not offered
          const showAfter = !!matched && (after[m.panel.id] ?? true)
          const src = showAfter ? matched!.matched_id! : matched ? matched.source_id : m.panel.image_id
          return (
            <li key={m.panel.id} className="flex items-center gap-2">
              <span className="grid h-12 w-9 shrink-0 place-items-center overflow-hidden rounded-[4px] bg-muted">
                {src != null && <img src={posterUrl(src)} alt={`${m.label}, ${showAfter ? 'matched' : 'as rendered'}`} className={`size-full object-cover ${m.mono ? 'grayscale' : ''}`} />}
              </span>
              <span className="flex min-w-0 flex-auto flex-col">
                <span className="truncate text-xs font-medium">{m.label}{m.panel.id === refId ? ' · reference' : ''}</span>
                <span className={`truncate text-xs tabular-nums ${t?.required && !t.current ? 'font-medium text-foreground' : 'text-muted-foreground'}`}>
                  {tintText(t, m.mono, excluded)}{restrength && matched && t?.current ? ', strength changed' : ''}
                </span>
              </span>
              {matched && (
                <div role="group" aria-label={`${m.label} view`} className="flex h-7 shrink-0 rounded-[6px] bg-muted p-0.5">
                  {([false, true] as const).map((v) => (
                    <button key={String(v)} type="button" aria-pressed={showAfter === v}
                      className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      onClick={() => setAfter((a) => ({ ...a, [m.panel.id]: v }))}>
                      {v ? 'After' : 'Before'}
                    </button>
                  ))}
                </div>
              )}
              {!m.mono && (
                <label className="flex shrink-0 items-center gap-1 text-xs font-medium text-muted-foreground" title="Leave this panel as rendered: its light is meant to differ">
                  <input type="checkbox" className="size-4 accent-primary" checked={excluded}
                    onChange={(e) => c.onChange({ excluded: e.target.checked ? [...c.settings.excluded, m.panel.id] : c.settings.excluded.filter((x) => x !== m.panel.id) }, null)} />
                  Skip
                </label>
              )}
            </li>
          )
        })}
      </ul>
      {far.length > 0 && (
        <p className="text-xs font-medium break-words text-foreground">
          {far.join(', ')} {far.length === 1 ? 'differs' : 'differ'} from the reference by more than drift, so the match pushes its colours.
          If the light differs, give the scene one lighting and time of day and render again; if it is the shot (a close-up against a wide one) or the light is meant to differ, Skip it.
        </p>
      )}
      <div className="flex items-center gap-2">
        <Button size="sm" variant="secondary" className="text-sm" disabled={c.busy || running || !withArt.length || (!!c.view?.error && !c.unsaved)} onClick={c.onMatch}>
          <Palette />Match colours
        </Button>
        {running && run && (
          <Button size="icon" variant="ghost" className="size-7" aria-label={`Cancel the colour match`} onClick={() => c.onCancel(run.id)}><X /></Button>
        )}
        <span role="status" className={`min-w-0 truncate text-xs font-medium tabular-nums ${run?.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`} title={status}>{status}</span>
      </div>
    </fieldset>
  )
}

/** Balloons (phase 19): Place balloons for the page shown, and what the page's placement is. */
function BalloonControls({ page, placement, occupancy, staging, run, job, unsaved, busy, onRun, onCancel }: {
  page: Page
  placement?: PagePlacement // the saved page's
  occupancy: Record<string, PanelOccupancy>
  staging: Record<string, PanelStaging> // phase 19.5
  run?: BubblesRun | null
  job?: JobState
  unsaved: boolean
  busy: boolean
  onRun: () => void // saves, then places the page
  onCancel: (runId: string) => void
}) {
  const running = run?.status === 'running' && run.targets.includes(page.id)
  const records = Object.values(placement?.placements ?? {})
  const count = (a: Placement['attention'][number]) => records.filter((r) => r.attention.includes(a)).length
  const blocking = count('collision') + count('overflow')
  const uncertain = page.panels.filter((p) => occupancy[p.id]?.uncertain).length
  const flagged = (a: PanelStaging['attention']) => page.panels.filter((p) => staging[p.id]?.attention === a).length
  const against = flagged('staging_reversed')
  const unverified = flagged('staging_unverified')
  const written = page.panels.reduce((n, p) => n + p.lines.filter((l) => l.text.trim()).length, 0)
  const status = running ? (run.cancelling ? 'Cancelling' : `Detecting ${Math.min(run.done + 1, run.steps)} of ${run.steps} panels${job?.status === 'running' ? ` · ${Math.round(job.progress * 100)}%` : ''}`)
    : run?.status === 'failed' && run.targets.includes(page.id) ? `Failed: ${run.error ?? 'unknown error'}`
    : !written ? 'No written line on this page.'
    : !placement || placement.status === 'none' ? 'Not placed yet.'
    : [placement.status === 'stale' || unsaved ? 'Edited since placed: place again to check' : 'Placed as the page is now',
      blocking && `${blocking} to fix`, count('unknown_speaker') && `${count('unknown_speaker')} without a speaker`,
      uncertain && `${uncertain} panel${uncertain === 1 ? '' : 's'} uncertain`,
      against && `${against} panel${against === 1 ? '' : 's'} staged against the scene`,
      unverified && `${unverified} panel${unverified === 1 ? '' : 's'} with staging not verified`].filter(Boolean).join(' · ')
  return (
    <fieldset className="flex min-w-0 flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Balloons</legend>
      <p className="text-xs text-muted-foreground">Placed off faces, right to left then down; balloons you moved stay put.</p>
      <div className="flex items-center gap-2">
        <Button size="sm" variant="secondary" className="text-sm" disabled={busy || running || !written} onClick={onRun}>
          <MessageSquare />Place balloons
        </Button>
        {running && <Button size="icon" variant="ghost" className="size-7" aria-label="Cancel placing balloons" onClick={() => onCancel(run.id)}><X /></Button>}
      </div>
      <p role="status" className={`text-xs font-medium tabular-nums break-words ${blocking || run?.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>{status}</p>
    </fieldset>
  )
}

/** The panel's speakers (phase 19): where each is in the art, proposed or confirmed, and the areas
 *  balloons stay off beside what was detected. Anchors and areas are fractions of the art. */
function PanelSpeakers({ panel, view, who, placing, onPlace, onChange, staging, busy, onMirror, onRender }: {
  panel: Panel
  view?: PanelOccupancy
  who: (ref: string) => string
  placing: string | null
  onPlace: (speaker: string | null) => void
  onChange: (fn: (q: Panel) => Panel, key: string | null) => void
  staging?: PanelStaging // phase 19.5: the saved panel's check against its scene's staging
  busy: boolean
  onMirror: () => void // saves, then mirrors the panel (or shows it as drawn again)
  onRender: () => void
}) {
  const anchors = panel.anchors ?? []
  const regions = panel.protected ?? []
  const refs = [...new Set([...speakersOf(panel), ...castOf(panel), ...anchors.map((a) => a.speaker_ref)])]
  const found = view?.detected
  const hasArt = panel.image_id != null
  const detection = !hasArt ? 'No art yet: speakers are placed on it.'
    : !found ? 'Not detected yet: Place balloons detects faces and bodies.'
    : `${found.faces.length} face${found.faces.length === 1 ? '' : 's'}, ${found.bodies.length} bod${found.bodies.length === 1 ? 'y' : 'ies'} found for ${view.people} ${view.people === 1 ? 'person' : 'people'}`
  const edit = (speaker: string, fn: (a: SpeakerAnchor) => SpeakerAnchor | null, key: string | null = null) =>
    onChange((q) => ({ ...q, anchors: (q.anchors ?? []).flatMap((a) => (a.speaker_ref === speaker ? [fn(a)].filter((x): x is SpeakerAnchor => !!x) : [a])) }), key)
  // Kept as drawn is read from the draft, so the choice shows before it is saved.
  const kept = hasArt && panel.staging_kept === panel.image_id
  const reversed = staging?.status === 'reversed' && !kept
  const standing = (refs: readonly string[]) => refs.map(who).join(', ')
  // Not detected yet: the detection line says so for both.
  const stagedText = !staging || staging.status === 'not_staged' || (staging.status === 'unverified' && !found) ? null
    : staging.status === 'staged' ? `Staged as the scene: ${standing(staging.staging)}, right to left.`
    : staging.status === 'reversed' ? `${kept ? 'Kept as drawn: ' : 'Staged against the scene: '}${staging.reason}.`
    : `Staging not verified: ${staging.reason}.`
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Speakers</legend>
      <p role={view?.uncertain ? 'alert' : undefined} className={`text-xs break-words ${view?.uncertain ? 'font-medium text-foreground' : 'text-muted-foreground'}`}>
        {detection}{view?.uncertain && found ? `. Uncertain: ${view.uncertain}.` : ''}
      </p>
      {stagedText && (
        <p role={reversed ? 'alert' : undefined} className={`text-xs break-words ${reversed ? 'font-medium text-foreground' : 'text-muted-foreground'}`}>{stagedText}</p>
      )}
      {staging?.status === 'reversed' && (
        <div className="flex flex-wrap gap-1">
          {!kept && <Button size="sm" variant="secondary" className="h-7 text-xs" disabled={busy} onClick={onMirror}><FlipHorizontal2 />{panel.mirror ? 'Show as drawn' : 'Mirror panel'}</Button>}
          {!kept && <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy} onClick={onRender}><RefreshCw />Render again</Button>}
          <Button size="sm" variant="ghost" className="h-7 text-xs" aria-pressed={kept}
            onClick={() => onChange((q) => ({ ...q, staging_kept: kept ? null : q.image_id }), null)}>{kept ? "Don't keep as drawn" : 'Keep as drawn'}</Button>
        </div>
      )}
      {refs.length === 0 && <p className="text-xs text-muted-foreground">No line names a speaker, and the panel names no one.</p>}
      <ul className="flex flex-col gap-2">
        {refs.map((ref) => {
          const a = anchors.find((x) => x.speaker_ref === ref)
          return (
            <li key={ref} className="flex flex-col gap-1.5">
              <div className="flex items-center gap-1">
                <span className="min-w-0 flex-auto truncate text-xs font-medium">{who(ref)}</span>
                <span className="shrink-0 text-xs text-muted-foreground">{!a ? 'no anchor' : a.confirmed ? 'anchored' : a.source === 'staging' ? 'proposed: staging' : 'proposed: the only face'}</span>
                {a && !a.confirmed && (
                  <Button size="icon" variant="ghost" className="size-7" aria-label={`Confirm ${who(ref)}'s anchor`} title="Confirm"
                    onClick={() => edit(ref, (x) => ({ ...x, confirmed: true }))}><Check /></Button>
                )}
                <Button size="icon" variant={placing === ref ? 'secondary' : 'ghost'} className="size-7" aria-pressed={placing === ref} disabled={!hasArt}
                  aria-label={`Place ${who(ref)}'s anchor on the page`} title="Place on the page" onClick={() => onPlace(placing === ref ? null : ref)}><Crosshair /></Button>
                {a && <Button size="icon" variant="ghost" className="size-7" aria-label={`Remove ${who(ref)}'s anchor`} title="Remove" onClick={() => edit(ref, () => null)}><X /></Button>}
              </div>
              {a && (
                <div className="grid grid-cols-2 gap-2">
                  {(['x', 'y'] as const).map((axis, i) => (
                    <Num key={axis} label={`${axis.toUpperCase()} (% of the art)`} value={pct(a.point[i])} min={0} max={100} step={0.5}
                      onChange={(v) => edit(ref, (x) => { const p = [...x.point] as Point; p[i] = v / 100; return { ...x, point: clampPoint(p), source: 'manual', confirmed: true } }, `${ref}-${axis}`)} />
                  ))}
                </div>
              )}
            </li>
          )
        })}
      </ul>
      <div className="flex items-center">
        <span className="text-xs font-medium text-muted-foreground">Protected areas</span>
        <Button size="icon" variant="ghost" className="ml-auto size-7" aria-label="Add a protected area" title="Add a protected area (drag it on the page)"
          disabled={!hasArt || regions.length >= MAX_REGIONS}
          onClick={() => onChange((q) => ({ ...q, protected: [...(q.protected ?? []), { id: crypto.randomUUID(), x: 0.35, y: 0.35, w: 0.3, h: 0.3 }] }), null)}><Plus /></Button>
      </div>
      {regions.map((r, n) => (
        <div key={r.id} className="flex flex-col gap-1.5">
          <div className="flex items-center">
            <span className="text-xs font-medium">Area {n + 1}</span>
            <Button size="icon" variant="ghost" className="ml-auto size-7" aria-label={`Remove area ${n + 1}`} title="Remove"
              onClick={() => onChange((q) => ({ ...q, protected: (q.protected ?? []).filter((x) => x.id !== r.id) }), null)}><Trash2 /></Button>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {(['x', 'y', 'w', 'h'] as const).map((f) => (
              <Num key={f} label={`${{ x: 'X', y: 'Y', w: 'Width', h: 'Height' }[f]} (% of the art)`} value={pct(r[f])} min={f === 'w' || f === 'h' ? 2 : 0} max={100} step={0.5}
                onChange={(v) => onChange((q) => ({ ...q, protected: (q.protected ?? []).map((x) => (x.id === r.id ? { ...x, ...clampBox({ ...x, [f]: v / 100 }) } : x)) }), `${r.id}-${f}`)} />
            ))}
          </div>
        </div>
      ))}
    </fieldset>
  )
}

/** The unifying pass in Renders (phase 18): on by default, its strength, whether poses are sent
 *  again, and the run over every panel that needs it, with its cost before and its progress during. */
function UnifyControls({ settings, saved, views, order, run, estimate, job, busy, onChange, onRun, onCancel }: {
  settings: UnifySettings // the draft's
  saved: UnifySettings // the saved episode's, which `views` were read under
  views: Record<string, PanelUnifyView>
  order: (readonly [string, string])[] // every draft panel's id and label, in reading order
  run?: UnifyRun | null
  estimate?: Estimate | null
  job?: JobState
  busy: boolean
  onChange: (patch: Partial<UnifySettings>, key: string | null) => void
  onRun: () => void // saves, then passes what the saved episode needs
  onCancel: (runId: string) => void
}) {
  const label = new Map(order)
  const inScene = order.filter(([pid]) => views[pid])
  // Unsaved knobs stale every pass once saved: the run then covers every panel it may pass.
  const edited = (['strength', 'steps', 'retain_pose'] as const).some((k) => settings[k] !== saved[k])
  const { wanted, waiting } = unifyTargets(inScene.map(([pid]) => pid), views, settings, saved)
  const running = run?.status === 'running'
  const cost = estimateText(wanted.length, estimate, ['pass', 'passes'])
  const status = running
    ? (run.cancelling ? 'Cancelling'
      : `Unifying ${Math.min(run.done + 1, run.targets.length)} of ${run.targets.length}${run.at ? `: ${label.get(run.at) ?? 'a panel'} from #${run.at_source}` : ''}${job?.status === 'running' ? ` · ${Math.round(job.progress * 100)}%` : ''}`)
    : run?.status === 'failed' ? `Failed: ${run.error ?? 'unknown error'}; the panels passed before it are kept`
    : run?.status === 'cancelled' ? `Cancelled after ${run.done} of ${run.targets.length}; Unify passes the rest`
    : !settings.enabled ? 'Off: pages show and export each panel as it was before the pass.'
    : wanted.length ? `${wanted.length} panel${wanted.length === 1 ? '' : 's'} to unify${edited ? ' at the new settings' : ''} · ${cost ?? 'time not measured yet'}`
    : inScene.length ? 'Every scene panel is unified.' : 'No scene panel has an image yet.'
  return (
    <>
      <Button size="sm" variant={settings.enabled ? 'secondary' : 'ghost'} aria-pressed={settings.enabled} className="self-start text-sm"
        onClick={() => onChange({ enabled: !settings.enabled }, null)}>
        <Blend />Unifying pass
      </Button>
      <p className="text-xs text-muted-foreground">
        {settings.enabled ? 'Each scene panel is redrawn lightly from its matched art, so a scene reads as one light. Every panel costs a GPU pass.'
          : 'Pages show the art before the pass; passes already made are kept.'}
      </p>
      {settings.enabled && (
        <>
          <Num label={`Pass strength (${UNIFY_STRENGTH.min}–${UNIFY_STRENGTH.max})`} value={settings.strength} min={UNIFY_STRENGTH.min} max={UNIFY_STRENGTH.max} step={0.05}
            onChange={(v) => onChange({ strength: Math.min(UNIFY_STRENGTH.max, Math.max(UNIFY_STRENGTH.min, Math.round(v * 100) / 100)) }, 'strength')} />
          <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground" title="Send the render's pose and picked maps again; off lets the light pass move lines a little">
            <input type="checkbox" className="size-4 accent-primary" checked={settings.retain_pose} onChange={(e) => onChange({ retain_pose: e.target.checked }, null)} />
            Keep poses in the pass
          </label>
          {waiting.length > 0 && (
            <p className="text-xs font-medium break-words text-foreground">
              {waiting.map((pid) => label.get(pid)).join(', ')} {waiting.length === 1 ? 'waits' : 'wait'}: {views[waiting[0]].error}
            </p>
          )}
          <div className="flex items-center gap-2">
            <Button size="sm" variant="secondary" className="text-sm" disabled={busy || running || !wanted.length} onClick={onRun}>
              <Blend />Unify
            </Button>
            {running && (
              <Button size="icon" variant="ghost" className="size-7" aria-label="Cancel the unifying pass" onClick={() => onCancel(run.id)}><X /></Button>
            )}
          </div>
        </>
      )}
      <p role="status" className={`text-xs font-medium tabular-nums break-words ${run?.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>{status}</p>
    </>
  )
}

/** A panel's unifying pass (phase 18): before and after, what it is, and Use original. */
function PanelPass({ view, settings, original, mono, busy, onOriginal, onRun }: {
  view: PanelUnifyView // the saved episode's
  settings: UnifySettings // the draft's
  original: boolean // the draft's Use original
  mono: boolean
  busy: boolean
  onOriginal: (on: boolean) => void
  onRun: () => void
}) {
  const [after, setAfter] = useState(true)
  const r = view.result
  const passed = view.current && r ? r : null // a stale pass is not offered
  const src = passed ? (after ? passed.unified_id : passed.pre_unify_id) : view.shown_id
  const text = !settings.enabled ? 'Off for this episode: the page shows the art before the pass.'
    : view.error ? `Can't pass: ${view.error}`
    : !r ? 'Not unified yet.'
    : !view.current ? 'Stale: unify again. The page shows the art before the pass.'
    : `Unified · #${r.unified_id} from #${r.pre_unify_id}${r.seconds != null ? ` in ${seconds(r.seconds)}` : ''}${original ? '; the page shows the original' : ''}`
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Unifying pass</legend>
      <div className="flex items-center gap-2">
        <span className="grid h-16 w-12 shrink-0 place-items-center overflow-hidden rounded-[4px] bg-muted">
          {src != null && <img src={posterUrl(src)} alt={passed && after ? 'After the pass' : 'Before the pass'} className={`size-full object-cover ${mono ? 'grayscale' : ''}`} />}
        </span>
        <p role={view.error && settings.enabled ? 'alert' : undefined}
          className={`min-w-0 flex-auto text-xs tabular-nums break-words ${view.error && settings.enabled ? 'font-medium text-destructive' : view.required && !view.current ? 'font-medium text-foreground' : 'text-muted-foreground'}`}>
          {text}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {passed && (
          <div role="group" aria-label="Pass view" className="flex h-7 shrink-0 rounded-[6px] bg-muted p-0.5">
            {([false, true] as const).map((v) => (
              <button key={String(v)} type="button" aria-pressed={after === v}
                className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setAfter(v)}>
                {v ? 'After' : 'Before'}
              </button>
            ))}
          </div>
        )}
        <label className="flex items-center gap-1 text-xs font-medium text-muted-foreground" title="The page shows and exports the art before the pass; the pass is kept">
          <input type="checkbox" className="size-4 accent-primary" checked={original} disabled={!settings.enabled} onChange={(e) => onOriginal(e.target.checked)} />
          Use original
        </label>
        {settings.enabled && !original && !view.error && !view.current && (
          <Button size="sm" variant="ghost" className="text-sm" disabled={busy} onClick={onRun}><Blend />Unify this panel</Button>
        )}
      </div>
    </fieldset>
  )
}

/** Per-panel SeedVR2 in Renders (phase 21): off by default (no SeedVR2 load), and the run over every
 *  panel that needs it, one at a time, with its cost before and its progress during. */
function UpscaleControls({ settings, views, order, run, estimate, job, unsaved, busy, onChange, onRun, onCancel }: {
  settings: UpscaleSettings // the draft's
  views: Record<string, PanelUpscaleView> // the saved episode's
  order: (readonly [string, string])[] // every draft panel's id and label, in reading order
  run?: UpscaleRun | null
  estimate?: Estimate | null
  job?: JobState
  unsaved: boolean // the draft's upscale settings differ from the saved ones `views` were read under
  busy: boolean
  onChange: (patch: Partial<UpscaleSettings>) => void
  onRun: () => void // saves, then upscales what the saved episode needs
  onCancel: (runId: string) => void
}) {
  const label = new Map(order)
  const withArt = order.filter(([pid]) => views[pid])
  const { wanted, waiting } = upscaleTargets(withArt.map(([pid]) => pid), views)
  const running = run?.status === 'running'
  const overrides = Object.entries(settings.panels).filter(([pid, on]) => label.has(pid) && on !== settings.enabled).length
  const cost = estimateText(wanted.length, estimate, ['upscale', 'upscales'])
  const status = running
    ? (run.cancelling ? 'Cancelling'
      : `Upscaling ${Math.min(run.done + 1, run.targets.length)} of ${run.targets.length}${run.at ? `: ${label.get(run.at) ?? 'a panel'}` : ''}${job?.status === 'running' ? ` · ${Math.round(job.progress * 100)}%` : ''}`)
    : run?.status === 'failed' ? `Failed: ${run.error ?? 'unknown error'}; each panel not upscaled keeps its source`
    : run?.status === 'cancelled' ? `Cancelled after ${run.done} of ${run.targets.length}; Upscale runs the rest`
    : unsaved ? 'Upscale saves the changed settings first, then runs what they need.'
    : wanted.length ? `${wanted.length} panel${wanted.length === 1 ? '' : 's'} to upscale · ${cost ?? 'time not measured yet'}`
    : withArt.some(([pid]) => views[pid].required) ? 'Every panel that needs it is upscaled.'
    : 'Nothing to upscale: pages show and export each panel as it is.'
  return (
    <>
      <Button size="sm" variant={settings.enabled ? 'secondary' : 'ghost'} aria-pressed={settings.enabled} className="self-start text-sm"
        onClick={() => onChange({ enabled: !settings.enabled })}>
        <Maximize2 />Panel upscale
      </Button>
      <p className="text-xs text-muted-foreground">
        {settings.enabled ? 'Panels with fewer pixels than their frame are enlarged by SeedVR2 before balloons. Each costs a GPU run; pages stay 2400 px tall.'
          : 'Off: SeedVR2 is never loaded. Turn it on here, or for one panel in its inspector.'}
        {overrides > 0 && ` ${overrides} panel${overrides === 1 ? ' overrides' : 's override'} this.`}
      </p>
      {waiting.length > 0 && (
        <p className="text-xs font-medium break-words text-foreground">
          {waiting.map((pid) => label.get(pid)).join(', ')} {waiting.length === 1 ? 'waits' : 'wait'}: {views[waiting[0]].waits}
        </p>
      )}
      {(settings.enabled || overrides > 0 || running || wanted.length > 0) && (
        <div className="flex items-center gap-2">
          <Button size="sm" variant="secondary" className="text-sm" disabled={busy || running || (!unsaved && !wanted.length)} onClick={onRun}>
            <Maximize2 />Upscale
          </Button>
          {running && (
            <Button size="icon" variant="ghost" className="size-7" aria-label="Cancel the upscale" onClick={() => onCancel(run.id)}><X /></Button>
          )}
        </div>
      )}
      <p role="status" className={`text-xs font-medium tabular-nums break-words ${run?.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>{status}</p>
    </>
  )
}

/** A panel's upscale (phase 21): the episode default or this panel's override, the estimated target,
 *  before and after, and Use source (the page shows and exports the source; the upscale is kept). */
function PanelUpscaleControl({ view, settings, panelId, unsaved, mono, busy, onChange, onRun }: {
  view: PanelUpscaleView // the saved episode's
  settings: UpscaleSettings // the draft's
  panelId: string
  unsaved: boolean
  mono: boolean
  busy: boolean
  onChange: (patch: Partial<UpscaleSettings>) => void
  onRun: () => void
}) {
  const [after, setAfter] = useState(true)
  const override = settings.panels[panelId] as boolean | undefined
  const on = override ?? settings.enabled
  const useSource = settings.original.includes(panelId)
  const done = view.status === 'done' && view.output_id != null
  const src = done && after ? view.output_id : view.source_id
  const [tw, th] = view.target_size
  const short = view.shortfall ? `; ${Math.round(view.shortfall * 100)}% short of the frame under the 2400 px cap` : ''
  const target = view.scale == null ? `Its ${tw} × ${th} art covers the frame${short}.` : `Estimated ${tw} × ${th} at ×${view.scale}${short}.`
  const failed = view.status === 'failed'
  const text = !on ? 'Off: the page shows the source and SeedVR2 is not loaded.'
    : !view.enabled ? 'On once saved: Upscale this panel saves first.'
    : view.status === 'skipped_sufficient' ? 'Not needed: the source covers its frame.'
    : view.waits ? `Waits: ${view.waits}`
    : failed ? `Failed: ${view.error ?? 'unknown error'}. The page shows the source; upscale again, or use the source.`
    : done ? `Upscaled · #${view.output_id}${view.output_size ? ` at ${view.output_size[0]} × ${view.output_size[1]}` : ''} from #${view.source_id}${view.seconds != null ? ` in ${seconds(view.seconds)}` : ''}${useSource ? '; the page shows the source' : ''}`
    : view.result ? 'Stale: upscale again. The page shows the source.'
    : 'Not upscaled yet.'
  const runnable = on && !useSource && view.status !== 'skipped_sufficient' && !done && (!view.waits || !view.enabled)
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Upscale</legend>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="sr-only">Upscale this panel</span>
        <select aria-label="Upscale this panel" className={SELECT} value={override === undefined ? '' : override ? 'on' : 'off'}
          onChange={(e) => {
            const panels = { ...settings.panels }
            if (e.target.value === '') delete panels[panelId]
            else panels[panelId] = e.target.value === 'on'
            onChange({ panels })
          }}>
          <option value="">As the episode ({settings.enabled ? 'On' : 'Off'})</option>
          <option value="on">On</option>
          <option value="off">Off</option>
        </select>
      </label>
      <div className="flex items-center gap-2">
        <span className="grid h-16 w-12 shrink-0 place-items-center overflow-hidden rounded-[4px] bg-muted">
          {src != null && <img src={posterUrl(src)} alt={done && after ? 'After the upscale' : 'Before the upscale'} className={`size-full object-cover ${mono ? 'grayscale' : ''}`} />}
        </span>
        <div className="flex min-w-0 flex-auto flex-col gap-0.5">
          <p role={failed && on ? 'alert' : undefined}
            className={`text-xs tabular-nums break-words ${failed && on ? 'font-medium text-destructive' : view.required && !done ? 'font-medium text-foreground' : 'text-muted-foreground'}`}>
            {text}
          </p>
          <p className="text-xs tabular-nums text-muted-foreground">{target}</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {done && (
          <div role="group" aria-label="Upscale view" className="flex h-7 shrink-0 rounded-[6px] bg-muted p-0.5">
            {([false, true] as const).map((v) => (
              <button key={String(v)} type="button" aria-pressed={after === v}
                className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setAfter(v)}>
                {v ? 'After' : 'Before'}
              </button>
            ))}
          </div>
        )}
        <label className="flex items-center gap-1 text-xs font-medium text-muted-foreground" title="The page shows and exports the source; the upscale is kept">
          <input type="checkbox" className="size-4 accent-primary" checked={useSource} disabled={!on}
            onChange={(e) => onChange({ original: e.target.checked ? [...settings.original, panelId] : settings.original.filter((x) => x !== panelId) })} />
          Use source
        </label>
        {runnable && (
          <Button size="sm" variant="ghost" className="text-sm" disabled={busy} onClick={onRun}><Maximize2 />{unsaved ? 'Save and upscale' : 'Upscale this panel'}</Button>
        )}
      </div>
    </fieldset>
  )
}

/** A panel's mirror (phase 19.5): the server's flag, set by a run. Before and after compare the art
 *  as drawn with its mirrored copy; turning it off keeps the copy. */
function MirrorControl({ panel, view, mono, busy, onMirror }: {
  panel: Panel // with art
  view?: PanelMirror // the saved episode's copy, if one was made
  mono: boolean
  busy: boolean
  onMirror: (on: boolean) => void
}) {
  const [after, setAfter] = useState(true)
  const copy = view?.current ? view.copy_id : null // a copy of an older image is not offered
  const src = copy != null && after ? copy : panel.image_id
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Mirror</legend>
      <div className="flex items-center gap-2">
        <span className="grid h-16 w-12 shrink-0 place-items-center overflow-hidden rounded-[4px] bg-muted">
          {src != null && <img src={posterUrl(src)} alt={copy != null && after ? 'Mirrored' : 'As drawn'} className={`size-full object-cover ${mono ? 'grayscale' : ''}`} />}
        </span>
        <p className="min-w-0 flex-auto text-xs break-words text-muted-foreground">
          {panel.mirror ? 'The page shows the panel mirrored.' : 'The page shows the panel as drawn.'} Text, scars, parted hair and handedness flip with the panel.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {copy != null && (
          <div role="group" aria-label="Mirror view" className="flex h-7 shrink-0 rounded-[6px] bg-muted p-0.5">
            {([false, true] as const).map((v) => (
              <button key={String(v)} type="button" aria-pressed={after === v}
                className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setAfter(v)}>
                {v ? 'After' : 'Before'}
              </button>
            ))}
          </div>
        )}
        <label className="flex items-center gap-1 text-xs font-medium text-muted-foreground" title="The page, its passes and the export use the mirrored copy; the render is kept">
          <input type="checkbox" className="size-4 accent-primary" checked={panel.mirror ?? false} disabled={busy} onChange={(e) => onMirror(e.target.checked)} />
          Mirror
        </label>
      </div>
    </fieldset>
  )
}

/** A scene: its location (whose references show here, for the person only), its own tags and,
 *  phase 17, its colour match. */
function SceneInspector({ scene, label, locations, panels, staging, who, onChange, onDelete, colour }: {
  scene: Scene
  label: string
  locations: Location[]
  panels: number // how many panels are in it
  staging: string[] // phase 19.5: the effective staging, right to left (doc.staged)
  who: (ref: string) => string
  onChange: (patch: Partial<Scene>, key: string | null) => void
  onDelete: () => void
  colour: ColourProps
}) {
  const loc = locations.find((l) => l.id === scene.location_id)
  const key = (f: string) => `${scene.id}:${f}`
  const stagingRow = useRef<HTMLOListElement>(null)
  /** Swap the people at i and i + 1 (i + 1 stands left of i); the chip moved keeps the focus. */
  const swap = (i: number, focus: number | null = null) => {
    if (i < 0 || i + 1 >= staging.length) return
    const next = [...staging];
    [next[i], next[i + 1]] = [next[i + 1], next[i]]
    onChange({ staging: next }, null)
    if (focus !== null) requestAnimationFrame(() => stagingRow.current?.querySelector<HTMLElement>(`[data-at="${focus}"]`)?.focus())
  }
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Scene {label}</legend>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Location (Comics → Locations holds the sheets)</span>
        <select className={SELECT} value={scene.location_id ?? ''} onChange={(e) => onChange({ location_id: e.target.value ? Number(e.target.value) : null }, null)}>
          <option value="">No location</option>
          {locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          {scene.location_id !== null && !loc && <option value={scene.location_id}>A deleted location (#{scene.location_id})</option>}
        </select>
      </label>
      {loc && (
        <div className="flex flex-col gap-1.5">
          {loc.references.length > 0 ? (
            <ul aria-label={`${loc.name} references`} className="flex flex-wrap gap-1.5">
              {loc.references.map((r) => <li key={r}><img src={posterUrl(r)} alt="" className="size-12 rounded-[6px] bg-muted object-cover" /></li>)}
            </ul>
          ) : <LocationThumb location={loc} className="size-12 rounded-[6px]" />}
          <span className="text-xs font-medium text-muted-foreground">References are for you; the render gets the tags: {loc.tags || 'none'}</span>
        </div>
      )}
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Lighting tags</span>
        <Input value={scene.lighting_tags} placeholder="window light, soft lighting" className="h-8 text-sm" onChange={(e) => onChange({ lighting_tags: e.target.value }, key('lighting'))} />
      </label>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Time of day tags</span>
        <Input value={scene.time_tags} placeholder="afternoon" className="h-8 text-sm" onChange={(e) => onChange({ time_tags: e.target.value }, key('time'))} />
      </label>
      <p className="text-xs font-medium text-muted-foreground tabular-nums">
        {panels === 0 ? 'No panel is in this scene yet: pick it in a panel\'s Scene field.' : `${panels} panel${panels === 1 ? '' : 's'} in this scene; an edit here makes their renders stale.`}
      </p>
      {staging.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <span id={`staging-${scene.id}`} className="text-xs font-medium text-muted-foreground">Stands right → left</span>
          {/* Right to left as on the page: the first entry stands stage right and reads first. */}
          <ol ref={stagingRow} aria-labelledby={`staging-${scene.id}`} className="flex flex-row-reverse flex-wrap items-center gap-1">
            {staging.map((ref, i) => (
              <Fragment key={ref}>
                <li>
                  <button type="button" data-at={i} title="Arrow keys move this person left or right"
                    aria-label={`${who(ref)}, ${i === 0 ? 'rightmost' : `${i + 1} from the right`}`}
                    className="h-7 rounded-[6px] border px-2 text-xs font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    onKeyDown={(e) => {
                      if (e.key === 'ArrowRight' && i > 0) { e.preventDefault(); swap(i - 1, i - 1) }
                      else if (e.key === 'ArrowLeft' && i + 1 < staging.length) { e.preventDefault(); swap(i, i + 1) }
                    }}>
                    {who(ref)}
                  </button>
                </li>
                {i + 1 < staging.length && (
                  <li>
                    <Button size="icon" variant="ghost" className="size-7" aria-label={`Swap ${who(ref)} and ${who(staging[i + 1])}`} title="Swap"
                      onClick={() => swap(i)}><ArrowLeftRight /></Button>
                  </li>
                )}
              </Fragment>
            ))}
          </ol>
          <div className="flex items-center gap-2">
            <span className="min-w-0 flex-auto text-xs text-muted-foreground">
              {scene.staging?.length ? 'Set here.' : 'In speaking order: the first to speak stands right.'} Renders of two or more of them say it, so a change here makes those stale; balloons check it.
            </span>
            {!!scene.staging?.length && (
              <Button size="sm" variant="ghost" className="h-7 shrink-0 text-xs" onClick={() => onChange({ staging: [] }, null)}><RotateCcw />Reset to speaking order</Button>
            )}
          </div>
        </div>
      )}
      {panels > 0 && <SceneColours c={colour} />}
      <Button size="sm" variant="ghost" className="self-start text-sm" onClick={onDelete}><Trash2 />Delete scene</Button>
    </fieldset>
  )
}

/** What a sheet refresh would change, before it is applied: the copies it replaces, what is wrong
 *  with the live sheets, and the panels that would read stale. */
function RefreshReview({ refresh, busy, onApply, onCancel, onShow }: {
  refresh: Refresh; busy: boolean; onApply: () => void; onCancel: () => void; onShow: (panelId: string) => void
}) {
  const n = refresh.affected.length
  return (
    <section aria-label="Refresh sheets" className="flex flex-col gap-3 rounded-[6px] border p-2">
      <p className="text-xs font-medium">Refresh the episode's sheet copies</p>
      {refresh.changes.length === 0 ? (
        <p className="text-xs text-muted-foreground">No sheet changed since the episode copied it. Nothing to refresh.</p>
      ) : (
        <ul className="space-y-1 text-xs">
          {refresh.changes.map((c) => (
            <li key={`${c.kind}-${c.id}`}>
              {c.kind === 'character' ? 'Character' : 'Location'} {c.name} <span className="text-muted-foreground">· {c.renders ? 'tags or LoRAs changed' : 'name only'}</span>
            </li>
          ))}
        </ul>
      )}
      {refresh.warnings.length > 0 && (
        <ul className="space-y-1 text-xs font-medium text-destructive">{refresh.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
      )}
      {n > 0 && (
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted-foreground">These panels will need rendering again; their images stay until then</span>
          <ul className="flex flex-wrap gap-1">
            {refresh.affected.map((a) => (
              <li key={a.panel_id}>
                <Button size="sm" variant="ghost" className="h-7 text-xs tabular-nums" onClick={() => onShow(a.panel_id)}>Page {a.page} · panel {a.panel}</Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex gap-2">
        <Button size="sm" className="text-sm" disabled={busy || refresh.changes.length === 0} onClick={onApply}>
          {n > 0 ? `Refresh · ${n} panel${n === 1 ? '' : 's'} stale` : 'Refresh'}
        </Button>
        <Button size="sm" variant="ghost" className="text-sm" onClick={onCancel}>Cancel</Button>
      </div>
    </section>
  )
}

function SfxInspector({ sfx, onChange, onDelete }: {
  sfx: Sfx; onChange: (patch: Partial<Sfx>, key: string | null) => void; onDelete: () => void
}) {
  const key = (f: string) => `${sfx.id}:${f}`
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Sound effect</legend>
      <div className="grid grid-cols-2 gap-2">
        <Input id={`field-${sfx.id}`} aria-label="Sound effect text" value={sfx.text} maxLength={12} placeholder="쾅!" className="h-8 text-sm"
          onChange={(e) => onChange({ text: e.target.value }, key('text'))} />
        <select aria-label="Font" className={SELECT} value={sfx.font_id} onChange={(e) => onChange({ font_id: e.target.value as FontId }, null)}>
          {(Object.keys(FONTS) as FontId[]).map((f) => <option key={f} value={f}>{FONTS[f]}</option>)}
        </select>
      </div>
      <div className="grid grid-cols-2 gap-2">
        {([['x', 'X (%)', 0, 100, 0.5], ['y', 'Y (%)', 0, 100, 0.5], ['font_px', 'Size (px)', 24, 400, 1], ['rotation', 'Rotation (°)', -180, 180, 1]] as const).map(([f, label, min, max, st]) => (
          <Num key={f} label={label} value={f === 'x' || f === 'y' ? pct(sfx[f]) : sfx[f]} min={min} max={max} step={st}
            onChange={(v) => onChange({ [f]: f === 'x' || f === 'y' ? v / 100 : Math.round(v) }, key(f))} />
        ))}
        {(['fill', 'stroke'] as const).map((f) => (
          <label key={f} className="flex min-w-0 flex-col gap-1.5">
            <span className="text-xs font-medium text-muted-foreground">{f === 'fill' ? 'Fill' : 'Outline'}</span>
            <input type="color" value={sfx[f]} className="h-8 w-full cursor-pointer rounded-lg border border-input bg-background p-0.5"
              onChange={(e) => onChange({ [f]: e.target.value }, key(f))} />
          </label>
        ))}
        <Num label="Outline (px)" value={sfx.stroke_px} min={0} max={60} onChange={(v) => onChange({ stroke_px: Math.round(v) }, key('stroke_px'))} />
      </div>
      <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
        <input type="checkbox" className="size-4 accent-primary" checked={sfx.behind_bubbles} onChange={(e) => onChange({ behind_bubbles: e.target.checked }, null)} />
        Behind the balloons
      </label>
      <Button size="sm" variant="ghost" className="self-start text-sm" onClick={onDelete}><Trash2 />Delete sound</Button>
    </fieldset>
  )
}

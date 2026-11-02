import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowLeft, ArrowLeftRight, ArrowUp, Blend, Check, ChevronDown, Crosshair, FlipHorizontal2, ImageUp, Images, LayoutGrid, LockOpen, Maximize2, MessageSquare, Palette, Play, Plus, Redo2, RefreshCw, RotateCcw, ScanFace, Settings2, Sparkles, Trash2, Undo2, X } from 'lucide-react'
import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { api, baseUrl, errorText, locationsQuery, loraLabel, MAX_CONTROLS, onEvent, posesQuery, posterUrl, runJob, type Location, type Provider } from '../api'
import type { components } from '../api/schema'
import { CharacterChips } from '../CharacterChips'
import { ControlChips } from '../ControlChips'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { Textarea } from '../components/ui/textarea'
import { LlmPicker } from '../ExpandControls'
import { LoraChips } from '../LoraChips'
import { advance, type JobState } from '../jobState'
import {
  NO_LEAD, addLine, addPanel, applyLayout, blankPage, panelsBeyond, bounds, clampBox, clampPoint, differences, dirty, draftHash, editLine, EMOTION_FONT, EMOTIONS, emptyHistory,
  estimateKo, type Estimate, KO,
  fitPolygon, FONTS, H, inOrder, insertVertex, land, lineLength, linesToRemoveFirst, MAX_PAGES, MAX_PANELS, MAX_SCENES, MAX_SFX, MAX_VERTICES, MIN_VERTICES,
  hinted, moveLine, newSfx, outdatedPlacement, owners, panelState, previewBalloon, prune, rebase, remember, removeLine, removePanel, removeScene, renderInputs, renumber, reorderPanel, setBleed, SIDES, staged,
  RUN_STAGES, 초, step, unlink, W, withFrame, withOwned, DEFAULT_POSE, artRect, onArt, ofArt, speakers as speakersOf, cast as castOf, MAX_REGIONS, type SpeakerAnchor, DEFAULT_SCENE_COLOUR, colourMode, entryLabel, UNIFY_STRENGTH, unifyTargets, upscaleTargets, type UnifySettings, type UpscaleSettings, type SceneColour, type Box, type Bubble, type ColourMode, type Doc, type FontId, type History, type Line, type Page, type Panel,
  type PanelPose, type Renderer,
  type PanelState, type Point, type Scene, type Settings, type Sfx, type SfxSize, SFX_SIZES, type Snapshot, PROVIDER_NAME, type Provider as Chooser,
} from './doc'
import { CandidatePicker } from './CandidatePicker'
import { CastPanel } from './CastPanel'
import { Dependencies } from './Dependencies'
import { useDependencies } from './useComicDependencies'
import { ExportPanel } from './ExportPanel'
import { LayoutPicker, LayoutThumb, Suggestions, type Filters, type Generated, type LayoutStage, type Template } from './LayoutPicker'
import { LocationThumb } from './Locations'
import { PageCanvas, type Change, type Lettered, type Occupancy, type Target } from './PageCanvas'
import { PoseCapture, Skeleton, type Entry, type Plan } from './PoseLibrary'
import { RunControl, RunDetails } from './RunPanel'
import { beatsForm, PAGE_GATES, useRunner, type Runner } from './runner'
import { CraftReport, MAX_SITUATION, ScriptEditor, type ScriptStep } from './ScriptEditor'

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
/** The placement energy's terms (studio.comic.bubbles), in the order the inspector lists them. */
const ENERGY: [string, string][] = [
  ['face', '얼굴 가림'], ['body', '몸 가림'], ['bubble', '말풍선·효과음 가림'], ['tail', '화자에게서 멂'], ['reading', '읽기 시작점에서 멂'],
]
const ATTENTION: Record<Placement['attention'][number], string> = {
  unknown_speaker: '꼬리 없음: 이 컷에 화자 위치가 없음',
  collision: '얼굴이나 다른 말풍선을 가리거나 읽는 순서가 어긋남: 옮김',
  overflow: '24px로도 컷에 안 들어감: 대사를 줄이거나 컷을 키움',
  uncertain_detection: '사람을 놓쳤을 수 있음: 그림을 보고 놓친 곳을 보호',
}
/** The episode as GET /comics/{id} returns it, its pages typed. */
export type Episode = Omit<components['schemas']['EpisodeDoc'], 'pages' | 'settings' | 'scenes'> & Doc

const detail = (e: unknown) => errorText((e as { detail?: unknown } | undefined)?.detail)
const snapshot = (d: Doc): Snapshot => ({ title: d.title, settings: d.settings, pages: d.pages, scenes: d.scenes })
/** Native selects, sized as the inspector's inputs. */
const SELECT = 'h-8 w-full min-w-0 rounded-lg border border-input bg-background px-2.5 text-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none'
const EMOTION_LABEL: Record<Line['emotion'], string> = { normal: '보통', shout: '외침', thought: '생각', whisper: '속삭임', narration: '내레이션' }
// What leaves the machine, said where the choice is made.
const EXPAND_WITH: Record<Provider, string> = {
  gemini: 'Gemini (컷마다 태그를 Google로 보냄)', deepseek: 'DeepSeek (컷마다 태그를 중국 DeepSeek로 보냄)', local: '로컬 (이 PC 안에서)',
}
const MODE_LABEL: Record<ColourMode, string> = { colour: '컬러', monochrome: '흑백' }
const RENDERER_LABEL: Record<Renderer, string> = { anima: 'Anima', moss: 'MOSS + CharRef', moss_page: 'MOSS 페이지' }
// How comic.crop placed a continuation's cut (service.crop_box), as the last-source row says it.
const CROP_PLACED: Record<string, string> = { faces: '얼굴 둘레로 ', focus: '고른 점에 맞춰 ', centre: '가운데로(얼굴 없음) ' }
const CANDIDATE_READ_MS = 3000 // how often a running render's episode is re-read for its candidates
const MAX_CAST = 8 // ScriptEditor's leads limit (script.MAX_CAST)
const LIVE: Record<string, string> = { changed: '바뀜', deleted: '지워짐' } // a sheet copy against its live sheet
const SIDE: Record<string, string> = { top: '위', right: '오른쪽', bottom: '아래', left: '왼쪽' }

/** What a panel's stage reads as, on its frame and in the object list. Accepted is the finished
 *  state: no badge, so a finished page shows its art and balloons uncovered. */
const BADGE: Record<string, string> = {
  running: '그리는 중', cancelling: '취소하는 중', review: '검토', accepted: '', stale: '다시 그릴 것', failed: '실패', cancelled: '취소됨',
}
/** A failed or cancelled rerun leaves the older image on the panel: say when it no longer fits. */
const badge = (s: PanelState) => BADGE[s.status] + ((s.status === 'failed' || s.status === 'cancelled') && s.imageStale ? ' · 옛 그림' : '')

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
  const dependencies = useDependencies(id, !!doc && (doc.draft.settings.renderer ?? 'anima') !== 'anima')
  const modelsReady = dependencies.data?.ready
  useEffect(() => {
    if (modelsReady !== undefined) void qc.invalidateQueries({ queryKey: ['models'] })
  }, [modelsReady, qc])
  // Another window saved: its document, until the user keeps theirs or loads it.
  const [conflict, setConflict] = useState<Episode | null>(null)
  const [stash, setStash] = useState<Snapshot | null>(null) // the draft set aside by "Load theirs"
  const [note, setNote] = useState<{ text: string; error: boolean } | null>(null)
  const [shownPage, setPageIx] = useState(0)
  const [scriptStep, setScriptStep] = useState<ScriptStep>('beats')
  const inspector = useRef<HTMLDetailsElement>(null) // 세부 설정
  const sections = useRef<Record<string, HTMLDetailsElement | null>>({}) // its sections, by name
  const pagesRef = useRef<HTMLElement>(null)
  const [tool, setTool] = useState<'pick' | 'lines' | null>(null) // what the selected panel's actions show on the page
  // The Beats form's draft: the situation region and 세부 설정 › 대본 edit it; a run (phase 23) starts from it.
  const [beatsDraft, setBeatsDraft] = useState<components['schemas']['BeatsInput'] | null>(null)
  const [selected, setSelectedObject] = useState<Target | null>(null)
  // The inspector shows the selected object, or a scene, or a sheet refresh to confirm: one at a time.
  const [sceneId, setSceneId] = useState<string | null>(null)
  const [refresh, setRefresh] = useState<Refresh | null>(null)
  const [picking, setPicking] = useState<Filters | null>(null) // the layout library replaces the inspector
  const [placing, setPlacing] = useState<string | null>(null) // the speaker whose anchor the next click on the page places
  const setSelected = useCallback((t: Target | null) => {
    setSelectedObject(t); setSceneId(null); setRefresh(null); setPicking(null); setPlacing(null); setTool(t?.kind === 'bubble' ? 'lines' : null)
  }, [])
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
  // Pages placed under older placement rules (bubbles.VERSION) are placed again on open, and on each
  // read after until they are sent: a running placement is waited out (its end re-reads), a
  // revision conflict is tried again at the new revision, any other refusal is shown and not resent.
  // A detected page is placed on the request, no job.
  const sentOutdated = useRef(new Set<string>())
  const sendingOutdated = useRef(false)
  const opened = doc?.base
  useEffect(() => {
    const due = opened && !sendingOutdated.current ? outdatedPlacement(opened, sentOutdated.current) : null
    if (!opened || !due) return
    sendingOutdated.current = true
    void (async () => {
      try {
        const { data, error, response } = await api.POST('/comics/{id}/runs', {
          params: { path: { id } },
          body: { expected_revision: opened.revision, request_id: crypto.randomUUID(), stage: 'bubbles', page_ids: due.pages },
        })
        if (data) {
          sentOutdated.current.add(due.key)
          if (data.job_id != null) setJobs((prev) => new Map(prev).set(data.job_id!, { status: 'queued', progress: 0 }))
        } else if (response.status !== 409) {
          sentOutdated.current.add(due.key)
          setNote({ text: `말풍선 다시 놓기: ${detail(error)}`, error: true })
        }
      } finally {
        sendingOutdated.current = false
      }
      await reload()
    })()
  }, [opened, id, reload])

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

  // Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y outside text fields (they keep their own undo).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (!(e.ctrlKey || e.metaKey) || t.closest('input, textarea, [contenteditable]')) return
      const k = e.key.toLowerCase()
      if (k === 'z' || k === 'y') {
        e.preventDefault()
        travel(k === 'y' || e.shiftKey ? 'future' : 'past')
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [travel])

  if (!doc || !page) return <p className="p-4 text-sm text-muted-foreground">에피소드 여는 중</p>
  const { base, draft, history } = doc
  const changed = dirty(base, draft)

  /** Save when there is something to save (`next`: a draft an action just made, not rendered yet);
   *  the revision to act on next. */
  async function save(next: Episode = draft, revision = base.revision): Promise<number | null> {
    if (!dirty(base, next)) return revision
    sending.current = next
    const { data, error, response } = await api.PATCH('/comics/{id}', {
      params: { path: { id } },
      body: { expected_revision: revision, pages: next.pages, title: next.title, settings: next.settings, scenes: next.scenes },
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
    if (dependencies.blocked) return setNote({ text: 'MOSS 모델을 먼저 준비하세요.', error: true })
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
    setNote({ text: '말풍선 그림 대기열에 넣음', error: false })
  })
  const saveInterior = (bubbleId: string, polygon: Point[]) => act(async () => {
    const revision = await save()
    if (revision === null) return
    const { data, error } = await api.POST('/comics/{id}/bubbles/{bubble_id}/interior', {
      params: { path: { id, bubble_id: bubbleId } }, body: { expected_revision: revision, polygon },
    })
    if (error || !data) return setNote({ text: detail(error), error: true })
    absorb(data as Episode)
    setNote({ text: '안쪽 영역 저장, 글자 다시 맞춤', error: false })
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
    if (dirty(base, draft)) return setNote({ text: '먼저 저장: 답은 저장된 쪽에 대한 것', error: true })
    const picks = new Map(pageIds.flatMap((pid) => {
      const s = base.layouts[pid]
      return s?.status === 'review' && s.result ? [[pid, s.result] as const] : []
    }))
    const losing = draft.pages.filter((p) => picks.has(p.id) && panelsBeyond(p, picks.get(p.id)!.frames.length) > 0)
    if (losing.length) return setNote({ text: `${losing.map((p) => p.index + 1).join(', ')}쪽: 작업한 컷이 고른 레이아웃의 틀보다 많음, 다시 물어봄`, error: true })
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
    setNote({ text: `${nums.join(', ')}쪽 레이아웃 확정 · 되돌리기로 틀을 되돌림`, error: false })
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
    setNote({ text: `시트 새로 고침${n ? ` · 다시 그릴 컷 ${n}개` : ''}`, error: false })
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
    lid === null ? '장소 없음' : base.sheets.find((s) => s.kind === 'location' && s.id === lid)?.name ?? locations.find((l) => l.id === lid)?.name ?? `장소 #${lid}`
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
    setNote({ text: `${pageIx + 1}쪽을 ${t.id} (컷 ${t.features.count}개)로 배치 · 되돌리기로 취소`, error: false })
  }
  const beyond = (count: number) => {
    const n = panelsBeyond(page, count)
    return n ? `${count}컷 뒤에 내용 있는 컷 ${n}개` : null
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
    } else editPage((p) => ({ ...p, sfx: p.sfx.map((q) => (q.id === c.id ? {
      // Placed by hand, as a balloon: placement keeps it from now on.
      ...q, x: c.x, y: c.y, ...(c.font_px && { font_px: c.font_px }), ...(c.rotation !== undefined && { rotation: c.rotation }), position_locked: true,
    } : q)) }))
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
    const label = [states[p.id] && badge(states[p.id]), p.colour_mode && p.colour_mode !== draft.settings.colour_mode && MODE_LABEL[p.colour_mode],
      tint?.required && !tint.current && '색 맞출 것',
      pass?.required && !pass.current && '톤 통일할 것',
      up?.required && up.status !== 'done' && (up.status === 'failed' ? '업스케일 실패' : '업스케일할 것'),
      base.staging[p.id]?.attention && '배치 확인']
      .filter(Boolean).join(' · ')
    return label ? [[p.id, label]] : []
  }))
  const chosen = selected && (
    selected.kind === 'panel' ? page.panels.find((p) => p.id === selected.id)
    : selected.kind === 'bubble' ? page.bubbles.find((b) => b.id === selected.id)
    : page.sfx.find((s) => s.id === selected.id))
  const diff = conflict ? differences(snapshot(draft), snapshot(conflict), KO) : []
  const lettered = (preview?.page === page.id ? preview.lettered : undefined) ?? {} // the server's state never changes it: no flicker while it is read again
  const lineOf = owners(page)
  const limits = draft.settings
  const candidates = draft.settings.candidates
  // What one draw makes: a page render (MOSS 4) is always one unscored candidate, so it needs no scorer.
  const drawn = draft.settings.renderer === 'moss_page' ? 1 : candidates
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
    const all = draft.pages.flatMap((pg) => pg.panels.map((q) => ({ q, at: [pg.index, q.order] as const, label: `${pg.index + 1}쪽 ${q.order + 1}컷` })))
    const here = all.find((e) => e.q.id === p.id)?.at
    return all
      .filter(({ q, at }) => q.id === p.continues_from || (here && (at[0] < here[0] || (at[0] === here[0] && at[1] < here[1]))
        && q.scene_id === p.scene_id && q.shot === p.shot && q.angle === p.angle))
      .sort((a, b) => a.at[0] - b.at[0] || a.at[1] - b.at[1])
      .map(({ q, label }) => ({ id: q.id, label: `${label} · ${q.prompt.trim().slice(0, 40) || '프롬프트 없음'}` }))
  }
  const resolvedOf = (p: Panel) => (shownPreview?.inputs[p.id] === renderInputs(p, draft.scenes, draft.settings, hinted(p, draft.scenes, everyDraft)) ? shownPreview.resolved[p.id] : undefined)
  const setSettings = (patch: Partial<Settings>, key: string | null = null) => change((d) => ({ ...d, settings: { ...d.settings, ...patch } }), key)
  const overrides = draft.pages.reduce((n, pg) => n + pg.panels.filter((p) => p.colour_mode && p.colour_mode !== draft.settings.colour_mode).length, 0)
  const moss = (draft.settings.renderer ?? 'anima') !== 'anima' // either MOSS renderer: Anima-only controls are off
  const inScene = (sid: string) => draft.pages.reduce((n, pg) => n + pg.panels.filter((p) => p.scene_id === sid).length, 0)
  // 세부 설정: one fold; a section opens itself when something needs it (a script gate, a layout to pick).
  const reveal = (name: string) => {
    const s = sections.current[name]
    if (inspector.current) inspector.current.open = true
    if (!s) return
    s.open = true
    // Only the fold scrolls (the whole column below lg): scrollIntoView would move the app's header too.
    requestAnimationFrame(() => {
      const box = inspector.current!
      const scroller = box.scrollHeight > box.clientHeight ? box : box.parentElement!
      scroller.scrollBy({ top: s.getBoundingClientRect().top - scroller.getBoundingClientRect().top, behavior: 'smooth' })
    })
  }
  const toPages = () => pagesRef.current?.scrollIntoView({ block: 'start', behavior: 'smooth' })
  // Where a run's stage is reviewed and edited.
  const openStage = (stage: string) => {
    if (stage === 'beats' || stage === 'pages' || stage === 'panels') {
      setScriptStep(stage)
      reveal('script')
    } else if (stage === 'layout') reveal('page')
    else toPages()
  }
  /** A run's stop names a page or a panel: show it. */
  const showTarget = (target: string) => {
    const at = draft.pages.findIndex((pg) => pg.id === target || pg.panels.some((p) => p.id === target))
    if (at < 0) return
    showPage(at)
    if (draft.pages[at].id !== target) setSelected({ kind: 'panel', id: target })
    toPages()
  }
  const section = (name: string, title: ReactNode, body: ReactNode) => (
    <details ref={(el) => { sections.current[name] = el }} className="group/s border-t">
      <summary className="flex h-9 cursor-pointer list-none items-center gap-2 text-sm font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none [&::-webkit-details-marker]:hidden">
        {title}<ChevronDown className="ml-auto size-4 text-muted-foreground transition-transform group-open/s:rotate-180" />
      </summary>
      <div className="flex flex-col gap-4 pt-1 pb-4">{body}</div>
    </details>
  )

  // The situation region edits the Beats form's situation and leads; 세부 설정 › 대본 the rest.
  const form = beatsForm(base, beatsDraft)
  const setForm = (patch: Partial<components['schemas']['BeatsInput']>) => setBeatsDraft((f) => ({ ...(f ?? form), ...patch }))
  const situationLength = [...form.situation.normalize('NFC')].length
  const order = draft.pages.flatMap((pg) => inOrder(pg.panels).map((p) => [p.id, `${pg.index + 1}쪽 ${p.order + 1}컷`] as const))
  const monoOf = (p: Panel) => colourMode(p, draft.settings) === 'monochrome'
  // The panel whose actions show on the page: the one selected, or the selected line's.
  const actionPanel = selected?.kind === 'panel' ? page.panels.find((p) => p.id === selected.id) : chosenLine?.panel
  const run = base.run
  // A kept candidate's face detail runs the panel again: it stays in the ask (live check: the ask
  // vanished and came back while a pick was detailed).
  const toPick = (pg: Page) => inOrder(pg.panels).filter((p) => {
    const s = base.panels[p.id]
    return s?.candidates && (s.status === 'review' || (s.status === 'running' && s.candidates.selected_index != null))
  })
  const pickHere = toPick(page)
  const pickElsewhere = draft.pages.flatMap((pg, i) => (i !== pageIx && toPick(pg).length ? [i] : []))
  // A run paused at a page gate asks here, on the page; a script gate opens 세부 설정 › 대본. So does
  // a run that stopped at renders with candidates still in review: to_end could not accept a group
  // none of whose candidates was scored, and the stop names no panel.
  // Continue accepts every group in review, which fails while one has no kept candidate.
  const unkept = draft.pages.reduce((n, pg) => n + toPick(pg).filter((p) => base.panels[p.id].candidates!.selected_index == null).length, 0)
  const detailing = draft.pages.some((pg) => toPick(pg).some((p) => base.panels[p.id].status === 'running'))
  const renderStop = run?.status === 'stopped' && run.current_stage === 'render' && (pickHere.length > 0 || pickElsewhere.length > 0)
  const gate = run?.status === 'paused' && PAGE_GATES.includes(run.current_stage ?? '') ? run.current_stage : renderStop ? 'render' : null
  const ask = base.layouts[page.id]
  const gateAsk = (runner: Runner) => gate && (
    <section aria-label={`${RUN_STAGES[gate]} 검토`} className="flex flex-col gap-3 rounded-[10px] border border-primary/40 bg-card p-3">
      {gate === 'layout' && (ask?.status === 'review' && ask.result ? (
        <div className="flex gap-3">
          <LayoutThumb layout={{ panels: ask.result.frames.map((polygon, order) => ({ order, polygon })) }} className="aspect-[1702/2400] w-16 shrink-0 rounded-[4px]" />
          <div className="flex min-w-0 flex-col gap-1 text-xs tabular-nums">
            <span className="text-sm font-medium">{pageIx + 1}쪽 레이아웃</span>
            <span className="break-words text-muted-foreground">
              {PROVIDER_NAME[ask.result.provider]} ·{ask.result.choice === 'NONE' ? '맞는 틀이 없어 생성한 것' : ask.result.choice} · 확신 {Math.round(ask.result.confidence * 100)}%
            </span>
          </div>
        </div>
      ) : <p className="text-sm font-medium">{pageIx + 1}쪽 레이아웃 · {page.layout_id ? '그대로' : '답 없음'}</p>)}
      {gate === 'layout' && <CraftReport craft={base.script.craft} pageId={page.id} />}
      {gate === 'render' && (pickHere.length ? pickHere.map((p) => (
        <CandidatePicker key={p.id} label={`${p.order + 1}컷 후보`} group={base.panels[p.id].candidates!} stage={base.panels[p.id]} current={states[p.id]?.status !== 'stale'} mono={monoOf(p)}
          busy={busy || runner.busy} generationBlocked={dependencies.blocked} onKeep={(i) => void keepCandidate(p.id, i)} onResume={() => void renderPanel(p.id, true)} />
      )) : <p className="text-sm font-medium">{pageIx + 1}쪽에 고를 후보 없음</p>)}
      {gate === 'render' && pickElsewhere.length > 0 && (
        <div className="flex flex-wrap items-center gap-1 text-xs font-medium text-muted-foreground">
          고를 쪽
          {pickElsewhere.map((i) => <Button key={i} size="sm" variant="ghost" className="h-7 text-xs tabular-nums" onClick={() => showPage(i)}>{i + 1}쪽</Button>)}
        </div>
      )}
      {gate === 'bubbles' && <p className="text-sm font-medium">말풍선 검토 · 고칠 말풍선을 눌러 고침</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" className="text-sm" disabled={busy || runner.busy || dependencies.blocked || (gate === 'render' && (unkept > 0 || detailing))} onClick={() => void runner.resume()}>
          <Play />{gate === 'layout' && ask?.status === 'review' ? '이대로 계속' : '계속'}
        </Button>
        {gate === 'render' && (unkept > 0 || detailing) && (
          <span className="self-center text-xs font-medium text-muted-foreground">
            {unkept > 0 ? `점수 없는 컷 ${unkept}개: 후보를 하나씩 고르면 계속` : '고른 후보의 얼굴 보정 중'}
          </span>
        )}
        {gate === 'layout' && (
          <Button size="sm" variant="ghost" className="text-sm" onClick={() => { reveal('page'); pickLayout() }}><LayoutGrid />다른 레이아웃</Button>
        )}
      </div>
    </section>
  )

  return (
    <WithRunner episode={base} beatsDraft={beatsDraft} save={save} onServer={absorb} onReload={reload} readinessVersion={dependencies.version} dependencyBlocked={dependencies.blocked}
      onSent={(sent) => setBeatsDraft((d) => (d && JSON.stringify(beatsForm(base, d)) === JSON.stringify(sent) ? null : d))}>
      {(runner) => (
    // each scroller is `relative`: an sr-only label inside takes it as its containing block instead of
    // <main>, which it stretched into a second, document-wide scrollbar (found in the live check)
    <div className="relative flex h-full flex-col gap-4 overflow-y-auto px-4 pb-8 lg:flex-row lg:overflow-hidden lg:pb-0">
      <div className="relative flex min-w-0 flex-1 flex-col lg:overflow-y-auto">
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 lg:pb-8">
          <header className="flex items-center gap-2">
            <Button variant="ghost" size="sm" className="text-sm" onClick={onBack}><ArrowLeft />만화</Button>
            <h1 className="min-w-0 text-base font-semibold break-words">{draft.title}</h1>
          </header>
          {conflict && (
            <div role="alert" className="space-y-2 rounded-[6px] border border-destructive/50 p-2 text-xs font-medium">
              <p className="text-destructive">다른 창에서 저장함 ({conflict.revision}판). 고친 내용은 고를 때까지 여기 남음.</p>
              {diff.length > 0 && (
                <ul aria-label="다른 점" className="max-h-40 space-y-1 overflow-y-auto">
                  {diff.map((x) => (
                    <li key={x.label}>
                      <span className="text-foreground">{x.label}</span>
                      <span className="block break-words text-muted-foreground">내 것 {x.mine} · 저쪽 {x.theirs}</span>
                    </li>
                  ))}
                </ul>
              )}
              <div className="flex gap-2">
                <Button size="sm" variant="secondary" className="text-sm" onClick={keepMine}>내 것 유지</Button>
                <Button size="sm" variant="ghost" className="text-sm" onClick={loadTheirs}>저쪽 불러오기</Button>
              </div>
            </div>
          )}
          {stash && !conflict && (
            <div role="status" className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              이전 초안 보관함
              <Button size="sm" variant="ghost" className="text-sm" onClick={restoreStash}>되살리기</Button>
              <Button size="icon" variant="ghost" className="size-7" aria-label="보관한 초안 버리기" title="보관한 초안 버리기" onClick={() => setStash(null)}><X /></Button>
            </div>
          )}

          {moss && <Dependencies state={dependencies} />}
          <CastPanel key={id} episode={base} onServer={absorb} onReload={reload} generationBlocked={dependencies.blocked} beforeAction={(revision) => save(draft, revision)} />

          <section aria-label="상황" className="flex flex-col gap-2">
            <div className="flex items-baseline">
              <label htmlFor="situation" className="text-xs font-medium text-muted-foreground">상황</label>
              <span className={`ml-auto text-xs font-medium tabular-nums ${situationLength > MAX_SITUATION ? 'text-destructive' : 'text-muted-foreground'}`}>{situationLength}/{MAX_SITUATION}</span>
            </div>
            <Textarea id="situation" rows={3} value={form.situation} className="min-h-20 resize-y text-sm"
              placeholder="비 오는 카페에서 두 친구가 오랜만에 만난다." onChange={(e) => setForm({ situation: e.target.value })} />
            {base.cast == null && (form.lead_ids?.length ?? 0) > 0 && <CharacterChips value={form.lead_ids ?? []} max={MAX_CAST} onChange={(lead_ids) => setForm({ lead_ids })} />}
          </section>

          <RunControl r={runner} asked={renderStop} shown={form.lead_ids?.length ? [] : [NO_LEAD]} onScript={() => openStage(run?.current_stage ?? 'beats')} onTarget={showTarget} />

          <section ref={pagesRef} aria-label="쪽" className="flex scroll-mt-2 flex-col gap-2">
            <div className="flex flex-wrap items-center gap-1">
              <ol aria-label="쪽 목록" className="flex flex-wrap gap-1">
                {draft.pages.map((p, i) => {
                  const art = inOrder(p.panels).find((q) => q.image_id != null)?.image_id
                  return (
                    <li key={p.id}>
                      <button type="button" aria-current={i === pageIx ? 'page' : undefined}
                        className="flex h-8 items-center gap-1.5 rounded-[6px] pr-2 pl-1 text-xs font-medium text-muted-foreground tabular-nums hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-[current=page]:bg-muted aria-[current=page]:text-foreground"
                        onClick={() => showPage(i)}>
                        <span className="grid h-6 w-[17px] shrink-0 place-items-center overflow-hidden rounded-[3px] bg-card">
                          {art != null && <img src={posterUrl(art)} alt="" className="size-full object-cover" />}
                        </span>
                        {i + 1}쪽
                      </button>
                    </li>
                  )
                })}
              </ol>
              <div className="ml-auto flex items-center gap-1">
                <Button size="icon" variant="ghost" className="size-7" aria-label="되돌리기" title="되돌리기 (Ctrl+Z)" disabled={!history.past.length} onClick={() => travel('past')}><Undo2 /></Button>
                <Button size="icon" variant="ghost" className="size-7" aria-label="다시 하기" title="다시 하기 (Ctrl+Shift+Z)" disabled={!history.future.length} onClick={() => travel('future')}><Redo2 /></Button>
                <Button size="sm" variant="secondary" className="text-sm" disabled={busy || !changed} onClick={() => void act(async () => { await save() })}>저장</Button>
                <span className="text-xs font-medium text-muted-foreground tabular-nums">{changed ? '저장 안 됨' : `저장됨 · ${base.revision}판`}</span>
              </div>
            </div>
            {/* Always in the layout, so a note coming or going never moves the page below it. */}
            <p role={note?.error ? 'alert' : 'status'} className={`min-h-4 text-xs font-medium break-words ${note?.error ? 'text-destructive' : 'text-muted-foreground'}`}>{note?.text}</p>
            {gateAsk(runner)}
            <div ref={canvasRef} className="flex w-full flex-col items-center gap-2">
              {width > 0 && (
                <PageCanvas key={page.id} svg={preview?.page === page.id ? preview.svg : null} page={page} lettered={lettered} width={width}
                  selected={selected} badges={badges} flagged={flagged} occupancy={occupancy} placing={placing} onSelect={setSelected} onChange={onCanvas} />
              )}
              {placing && (
                <p role="status" className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  그림에서 {who(placing)}의 위치를 누름
                  <Button size="sm" variant="ghost" className="text-sm" onClick={() => setPlacing(null)}>취소</Button>
                </p>
              )}
              {previewError && <p role="alert" className="text-xs font-medium break-words text-destructive">미리보기: {previewError}</p>}
              {!previewError && shownPreview?.problems.map((p) => <p key={p} role="alert" className="text-xs font-medium break-words text-destructive">{p} · 저장 안 됨</p>)}
            </div>
            {actionPanel && (
              <PanelActions
                key={actionPanel.id}
                panel={actionPanel}
                bubbles={page.bubbles}
                lettered={lettered}
                maxChars={limits.max_chars}
                stage={base.panels[actionPanel.id]}
                state={states[actionPanel.id]}
                job={base.panels[actionPanel.id] ? jobs.get(base.panels[actionPanel.id].job_id) : undefined}
                resolved={resolvedOf(actionPanel)}
                busy={busy}
                blocked={dependencies.blocked ? 'MOSS 모델을 먼저 준비하세요.' : drawn > 1 ? base.scorer_missing : null}
                candidates={drawn}
                estimate={base.render_estimate}
                mono={monoOf(actionPanel)}
                tool={tool}
                onTool={setTool}
                onRender={() => void renderPanel(actionPanel.id)}
                onResume={() => void renderPanel(actionPanel.id, true)}
                onKeep={(i) => void keepCandidate(actionPanel.id, i)}
                onAccept={(s) => void acceptPanel(s)}
                onCancel={(s) => void cancelRun(s.run_id)}
                onLine={(lineId, patch, key) => editPage((p) => editLine(p, lineId, patch), key)}
                onPlace={() => void placeBalloons(page.id)}
              />
            )}
          </section>
        </div>
      </div>

      {/* Every stage's controls, folded: their defaults apply without opening it. */}
      <details ref={inspector} aria-label="세부 설정" className="group/i relative shrink-0 lg:overflow-y-auto lg:open:w-[440px]">
        <summary className="flex h-8 w-fit cursor-pointer list-none items-center gap-1.5 rounded-[6px] px-2 text-sm font-medium text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none group-open/i:text-foreground [&::-webkit-details-marker]:hidden">
          <Settings2 className="size-4" />세부 설정<ChevronDown className="size-4 transition-transform group-open/i:rotate-180" />
        </summary>
        <div className="flex flex-col pt-2 lg:pr-1 lg:pb-8">
          {section('run', '실행', <>
            <RunDetails r={runner} onOpen={openStage} />
            {base.attention.length > 0 && (
              <ul aria-label="에피소드에서 살펴볼 것" className="space-y-1 rounded-[6px] border p-2 text-xs font-medium text-muted-foreground break-words">
                {base.attention.map((a) => <li key={a.target + a.message}>{a.message}</li>)}
              </ul>
            )}
          </>)}
          {section('script', '대본', (
            <ScriptEditor episode={base} jobs={jobs} onServer={absorb} onReload={reload} step={scriptStep} setStep={setScriptStep}
              beatsDraft={beatsDraft} setBeatsDraft={setBeatsDraft} />
          ))}
          {section('episode', '에피소드', <>
            <label className="flex flex-col gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">제목</span>
              <Input value={draft.title} className="h-8 text-sm" onChange={(e) => change((d) => ({ ...d, title: e.target.value }), 'title')} />
            </label>
            <fieldset className="flex min-w-0 flex-col gap-2">
              <legend className="pb-1.5 text-xs font-medium text-muted-foreground">그리기</legend>
              <label className="flex flex-col gap-1.5">
                <span className="text-xs font-medium text-muted-foreground">화풍 태그</span>
                <Textarea rows={2} maxLength={500} value={draft.settings.style_tags ?? ''} className="min-h-16 resize-none text-sm"
                  placeholder="watercolor, soft lines, …"
                  onChange={(e) => setSettings({ style_tags: e.target.value }, 'style_tags')} />
              </label>
              <fieldset className="flex min-w-0 flex-col gap-2">
                <legend className="pb-1.5 text-xs font-medium text-muted-foreground">화풍 LoRA · Anima</legend>
                <LoraChips value={draft.settings.style_loras ?? []} prompt={draft.settings.style_tags ?? ''}
                  onChange={(refs) => setSettings({ style_loras: refs.map((ref) => ({ strength_model: 1, strength_te: 1, ...ref })) })}
                  onPrompt={(style_tags) => setSettings({ style_tags }, 'style_tags')} />
                {moss && (draft.settings.style_loras?.length ?? 0) > 0 && (
                  <p className="text-xs text-muted-foreground">MOSS는 화풍 태그만 사용하고 Anima LoRA는 건너뜀</p>
                )}
              </fieldset>
              <div role="group" aria-label="렌더러" className="flex h-7 w-full rounded-[6px] bg-muted p-0.5">
                {(['anima', 'moss', 'moss_page'] as const).map((m) => (
                  <button key={m} type="button" aria-pressed={(draft.settings.renderer ?? 'anima') === m}
                    className="flex-auto rounded-[4px] px-1.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    onClick={() => setSettings({ renderer: m })}>
                    {RENDERER_LABEL[m]}
                  </button>
                ))}
              </div>
              {draft.settings.renderer === 'moss' && <p className="text-xs text-muted-foreground">컷마다 첫 인물을 그 인물의 첫 참고 그림으로 그림 · 포즈, 얼굴 보정, 이어 그리기, 톤 통일은 건너뜀</p>}
              {draft.settings.renderer === 'moss_page' && <p className="text-xs text-muted-foreground">쪽마다 한 번에 그림: 컷 틀에 맞춰 장면과 효과음까지 그리고, 말풍선과 대사는 그 위에 얹음 · 쪽의 첫 인물을 그 인물의 첫 참고 그림으로 그림 · 포즈, 얼굴 보정, 이어 그리기, 톤 통일, 색 맞추기는 건너뜀</p>}
              <div role="group" aria-label="색 모드" className="flex h-7 w-full rounded-[6px] bg-muted p-0.5">
                {(['colour', 'monochrome'] as const).map((m) => (
                  <button key={m} type="button" aria-pressed={draft.settings.colour_mode === m}
                    className="flex-auto rounded-[4px] px-1.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    onClick={() => setSettings({ colour_mode: m })}>
                    {MODE_LABEL[m]}
                  </button>
                ))}
              </div>
              {overrides > 0 && <p className="text-xs text-muted-foreground tabular-nums">컷 {overrides}개는 자기 색 모드</p>}
              <Button size="sm" variant={draft.settings.expand ? 'secondary' : 'ghost'} aria-pressed={!!draft.settings.expand} className="self-start text-sm"
                onClick={() => setSettings({ expand: draft.settings.expand ? null : { provider: 'gemini', model: null } })}>
                <Sparkles />프롬프트 확장
              </Button>
              {draft.settings.expand && (
                <LlmPicker value={{ provider: draft.settings.expand.provider, model: draft.settings.expand.model }} labels={EXPAND_WITH} label="확장 모델"
                  className="w-full" modelClassName="w-full" onChange={(v) => setSettings({ expand: v })} />
              )}
              <Num label="그리기당 후보 수" value={candidates} min={1} max={8}
                onChange={(v) => setSettings({ candidates: Math.round(v) }, 'candidates')} />
              <p className={`text-xs ${drawn > 1 && base.scorer_missing ? 'font-medium text-destructive' : 'text-muted-foreground'}`}>
                {drawn === 1 ? '점수 없이 한 장' : base.scorer_missing ? `${candidates}장은 못 그림: ${base.scorer_missing}` : '점수가 가장 높은 후보를 씀'}
              </p>
              {!moss && <>
                <Num label="CFG 끝" value={draft.settings.cfg_end} min={0.5} max={1} step={0.05}
                  onChange={(v) => setSettings({ cfg_end: Math.round(v * 100) / 100 }, 'cfg_end')} />
                {draft.settings.detail_faces
                  ? <Num label="얼굴 보정 세기" value={draft.settings.detail_strength} min={0.05} max={1} step={0.05}
                      onChange={(v) => setSettings({ detail_strength: Math.round(v * 100) / 100 }, 'detail_strength')} />
                  : <Nondefault what="얼굴 보정 꺼짐" fix="켜기" onFix={() => setSettings({ detail_faces: true })} />}
              </>}
              {!draft.settings.colour_match && <Nondefault what="장면 색 맞춤 꺼짐" fix="켜기" onFix={() => setSettings({ colour_match: true })} />}
              {!moss && <UnifyControls
                settings={draft.settings.unify}
                saved={base.settings.unify}
                views={base.unify}
                order={order}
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
                order={order}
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
            <fieldset className="grid grid-cols-2 gap-2">
              <legend className="pb-1.5 text-xs font-medium text-muted-foreground">제한 (저장할 때 확인)</legend>
              <Num label="대사 한 줄 글자 수" value={limits.max_chars} min={1} max={200}
                onChange={(v) => change((d) => ({ ...d, settings: { ...d.settings, max_chars: Math.round(v) } }), 'max_chars')} />
              <Num label="컷당 대사 수" value={limits.bubbles_per_panel} min={1} max={8}
                onChange={(v) => change((d) => ({ ...d, settings: { ...d.settings, bubbles_per_panel: Math.round(v) } }), 'bubbles_per_panel')} />
            </fieldset>
          </>)}
          {section('page', `이 쪽 · ${pageIx + 1}쪽`, <>
            <div role="group" aria-label={`${pageIx + 1}쪽`} className="flex flex-wrap items-center gap-1">
              <Button size="icon" variant="ghost" className="size-7" aria-label="뒤에 쪽 추가" title="뒤에 쪽 추가" disabled={draft.pages.length >= MAX_PAGES} onClick={addPage}><Plus /></Button>
              <Button size="icon" variant="ghost" className="size-7" aria-label="앞으로" title="앞으로" disabled={pageIx === 0} onClick={() => movePage(-1)}><ArrowUp /></Button>
              <Button size="icon" variant="ghost" className="size-7" aria-label="뒤로" title="뒤로" disabled={pageIx === draft.pages.length - 1} onClick={() => movePage(1)}><ArrowDown /></Button>
              <Button size="icon" variant="ghost" className="size-7" aria-label="쪽 삭제" title="쪽 삭제 (되돌리기로 살림)" disabled={draft.pages.length === 1} onClick={deletePage}><Trash2 /></Button>
              <Button size="sm" variant={picking ? 'secondary' : 'ghost'} className="ml-auto text-sm" aria-pressed={!!picking}
                onClick={() => (picking ? setPicking(null) : pickLayout())}><LayoutGrid />레이아웃 고르기</Button>
            </div>
            <LayoutLine page={page} source={layoutSource} choice={accepted?.choice} />
            {picking && (
              <section aria-label={`${pageIx + 1}쪽 레이아웃`} className="flex flex-col gap-2">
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
                <span className="pt-2 text-xs font-medium text-muted-foreground">전체 라이브러리</span>
                <LayoutPicker compact filters={picking} onFilters={setPicking} onChoose={chooseLayout} blocked={(t) => beyond(t.features.count)} />
              </section>
            )}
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
            <ObjectList
              page={page}
              panels={panels}
              selected={selected}
              badges={badges}
              onSelect={setSelected}
              lettered={lettered}
              onAddPanel={page.panels.length < MAX_PANELS ? newPanel : undefined}
              onAddLine={lineTarget ? newLine : undefined}
              addLineLabel={lineTarget ? `${lineTarget.order + 1}컷에 대사 추가` : `모든 컷에 대사 ${limits.bubbles_per_panel}개`}
              onAddSound={page.sfx.length < MAX_SFX ? addSound : undefined}
            />
          </>)}
          {section('selected', '고른 것', <>
            {!chosen && <p className="text-xs text-muted-foreground">고른 것 없음</p>}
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
                busy={busy}
                onChange={(patch, key) => editPage((p) => ({
                  ...p, panels: p.panels.map((q) => (q.id === chosen.id ? { ...q, ...(typeof patch === 'function' ? patch(q) : patch) } : q)),
                }), key)}
                onReorder={(by) => editPage((p) => reorderPanel(p, chosen.id, by))}
                onDelete={() => { editPage((p) => removePanel(p, chosen.id)); setSelected(null) }}
                onKeep={(i) => void keepCandidate(chosen.id, i)}
                sources={sourcesFor(chosen as Panel)}
                detailFaces={draft.settings.detail_faces}
                episodeId={id}
                poses={library.data ?? []}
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
                mono={monoOf(chosen as Panel)}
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
                mono={monoOf(chosen as Panel)}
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
                mono={monoOf(chosen as Panel)}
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
                placement={placement?.placements[chosen.id]}
                placementStatus={placement?.status ?? 'none'}
                onChange={(patch, key) => editSfx(chosen.id, patch, key)}
                onDelete={() => { editPage((p) => ({ ...p, sfx: p.sfx.filter((q) => q.id !== chosen.id) })); setSelected(null) }}
              />
            )}
          </>)}
          {section('scenes', '장면과 시트', <>
            <nav aria-label="장면" className="flex flex-col gap-1">
              <div className="flex items-center">
                <span className="text-xs font-medium text-muted-foreground">장면</span>
                <Button size="icon" variant="ghost" className="ml-auto size-7" aria-label="장면 추가" title="장면 추가"
                  disabled={draft.scenes.length >= MAX_SCENES} onClick={addScene}><Plus /></Button>
              </div>
              <ul className="flex flex-col gap-0.5">
                {draft.scenes.map((s) => (
                  <li key={s.id}>
                    <button type="button" aria-pressed={sceneId === s.id} title={[s.lighting_tags, s.time_tags].filter(Boolean).join(', ')}
                      className="flex min-h-7 w-full items-center rounded-[6px] px-2 text-left text-xs font-medium text-muted-foreground hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-pressed:bg-muted aria-pressed:text-foreground"
                      onClick={() => (sceneId === s.id ? setSceneId(null) : showScene(s.id))}>
                      <span className="break-words">{sceneLabel(s)}</span>
                    </button>
                  </li>
                ))}
              </ul>
              {draft.scenes.length === 0 && <p className="text-xs text-muted-foreground">장면 없음</p>}
            </nav>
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
                    .map((p) => ({ panel: p, label: `${pg.index + 1}쪽 ${p.order + 1}컷`, mono: monoOf(p) }))),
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
            {base.sheets.length > 0 && (
              <nav aria-label="에피소드가 쓰는 시트" className="flex flex-col gap-1">
                <span className="text-xs font-medium text-muted-foreground">시트 (에피소드의 복사본)</span>
                <ul className="flex flex-col gap-0.5">
                  {base.sheets.map((s) => (
                    <li key={`${s.kind}-${s.id}`} className="flex min-h-7 items-center gap-2 px-2 text-xs font-medium text-muted-foreground" title={s.tags}>
                      <span className="break-words">{s.name}</span>
                      {s.live !== 'same' && <span className="ml-auto shrink-0 text-foreground">{LIVE[s.live] ?? s.live}</span>}
                    </li>
                  ))}
                </ul>
                <Button size="sm" variant="ghost" className="self-start text-sm" disabled={busy} onClick={() => void reviewRefresh()}>
                  <RefreshCw />시트 새로 고침
                </Button>
              </nav>
            )}
            {refresh && (
              <RefreshReview refresh={refresh} busy={busy} onApply={() => void applyRefresh(refresh)} onCancel={() => setRefresh(null)}
                onShow={(pid) => {
                  const at = draft.pages.findIndex((pg) => pg.panels.some((p) => p.id === pid))
                  if (at >= 0) setPageIx(at)
                  setSelected({ kind: 'panel', id: pid })
                  toPages()
                }} />
            )}
          </>)}
          {section('export', '내보내기', (
            <ExportPanel id={id} pageId={page.id} pageIndex={pageIx} pages={draft.pages} exports={base.exports} revision={base.revision}
              disabled={busy} save={save} onExported={reload} />
          ))}
        </div>
      </details>
    </div>
      )}
    </WithRunner>
  )
}

/** The runner's state for the editor: a hook, so it lives in a component the loaded editor renders. */
function WithRunner({ children, ...props }: Parameters<typeof useRunner>[0] & { children: (r: Runner) => ReactNode }) {
  return <>{children(useRunner(props))}</>
}

/** A setting an older episode turned off that the phases keep on (or on that they keep off): one
 *  line, and the way back to the default. The switch itself is gone. */
function Nondefault({ what, fix, onFix }: { what: string; fix: string; onFix: () => void }) {
  return (
    <p className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
      {what} (이 에피소드)
      <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={onFix}>{fix}</Button>
    </p>
  )
}

/** The selected panel's actions, on the page: where its render stands, 다시 그리기, 후보 고르기, and
 *  말풍선 고치기 (its lines' text and emotion, then the page's balloons placed again). */
function PanelActions({ panel, bubbles, lettered, maxChars, stage, state, job, resolved, busy, blocked, candidates, estimate, mono, tool, onTool,
  onRender, onResume, onKeep, onAccept, onCancel, onLine, onPlace }: {
  panel: Panel
  bubbles: Bubble[]
  lettered: Record<string, Lettered>
  maxChars: number
  stage?: Stage
  state?: PanelState
  job?: JobState
  resolved?: Resolved
  busy: boolean
  blocked: string | null | undefined
  candidates: number
  estimate?: Estimate | null
  mono: boolean
  tool: 'pick' | 'lines' | null
  onTool: (t: 'pick' | 'lines' | null) => void
  onRender: () => void
  onResume: () => void
  onKeep: (index: number) => void
  onAccept: (s: Stage) => void
  onCancel: (s: Stage) => void
  onLine: (lineId: string, patch: Partial<Line>, key: string | null) => void
  onPlace: () => void
}) {
  const shown = state?.status
  const running = shown === 'running' || shown === 'cancelling'
  const group = stage?.candidates
  const late = stage && !group && stage.outputs.length > 0 && stage.outputs.at(-1) !== panel.image_id ? stage.outputs.at(-1) : undefined
  const older = state?.imageStale && panel.image_id != null ? ' · 옛 그림' : ''
  const made = group ? group.items.filter((c) => c.raw_artifact_id != null).length : 0
  const progress = job?.status === 'running'
    ? stage?.phase === 'detailing' ? '얼굴 보정 중'
    : group && group.count > 1 && (stage?.phase === 'scoring' || job.progress >= 0.999) ? `후보 ${group.count}장 점수 매기는 중 (CPU)`
    : `그리는 중${group && group.count > 1 ? ` · 후보 ${made}/${group.count}` : ''} · ${Math.round(job.progress * 100)}%`
    : '대기열'
  const status = shown === 'cancelling' ? '취소하는 중'
    : running ? progress
    : shown === 'failed' ? `실패: ${stage?.error ?? '알 수 없는 오류'}${older}`
    : shown === 'cancelled' ? `취소됨${older}`
    : shown === 'stale' ? late != null ? '컷이 바뀐 뒤 끝남: 안 씀'
      : stage?.source_stale ? '이어 그릴 원본 컷을 먼저 다시 보정'
      : stage?.continuation && resolved?.source_id != null && resolved.source_id !== stage.continuation.source
        ? `#${stage.continuation.source}에서 그림, 원본은 이제 #${resolved.source_id}`
      : '그린 뒤 컷이 바뀜'
    : shown === 'review' ? stage?.detail_stale ? '검토 · 얼굴 보정이 지금 설정과 다름' : '검토'
    : shown === 'accepted' ? '확정'
    : panel.image_id != null ? '가져온 그림' : '그림 없음'
  const when = estimateKo(candidates, estimate)
  const canRender = !busy && !running && !blocked && (resolved ? !resolved.error && !resolved.source_error && !resolved.pose_error : !!panel.prompt.trim())
  const drawn = new Map(bubbles.map((b) => [b.line_id, b]))
  const toggle = (t: 'pick' | 'lines') => onTool(tool === t ? null : t)
  return (
    <section aria-label={`${panel.order + 1}컷`}
      className="sticky bottom-2 z-10 flex max-h-[60vh] w-full flex-col gap-2 overflow-y-auto rounded-[10px] border bg-card p-3 shadow-md">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="text-sm font-medium">{panel.order + 1}컷</span>
        <span role="status" className={`min-w-0 text-xs font-medium tabular-nums break-words ${shown === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>{status}</span>
        {shown === 'running' && stage && (
          <Button size="icon" variant="ghost" className="size-7" aria-label="그리기 취소" title="그리기 취소" onClick={() => onCancel(stage)}><X /></Button>
        )}
        <div className="ml-auto flex flex-wrap gap-1">
          <Button size="sm" variant="secondary" className="text-sm" disabled={!canRender} onClick={onRender}
            title={blocked ?? resolved?.pose_error ?? resolved?.error ?? `후보 ${candidates}장${when ? ` · ${when}` : ''}`}>
            <RefreshCw />{panel.image_id != null || group ? '다시 그리기' : '그리기'}
          </Button>
          {group && (
            <Button size="sm" variant={tool === 'pick' ? 'secondary' : 'ghost'} aria-pressed={tool === 'pick'} className="text-sm" onClick={() => toggle('pick')}>
              <Images />후보 고르기
            </Button>
          )}
          {panel.lines.length > 0 && (
            <Button size="sm" variant={tool === 'lines' ? 'secondary' : 'ghost'} aria-pressed={tool === 'lines'} className="text-sm" onClick={() => toggle('lines')}>
              <MessageSquare />말풍선 고치기
            </Button>
          )}
          {stage && shown === 'review' && <Button size="sm" className="text-sm" disabled={busy || stage.detail_stale} onClick={() => onAccept(stage)}><Check />확정</Button>}
        </div>
      </div>
      {running && (
        <div aria-hidden className="h-1 overflow-hidden rounded-full bg-muted">
          <div className="h-full bg-primary/60 transition-[width] duration-300" style={{ width: `${(job?.progress ?? 0) * 100}%` }} />
        </div>
      )}
      {blocked && <p role="alert" className="text-xs font-medium break-words text-destructive">후보 {candidates}장은 못 그림: {blocked}</p>}
      {tool === 'pick' && group && stage && (
        <CandidatePicker group={group} stage={stage} current={shown !== 'stale'} mono={mono} busy={busy || running} generationBlocked={!!blocked} onKeep={onKeep} onResume={onResume} />
      )}
      {tool === 'lines' && (
        <div className="flex flex-col gap-3">
          {panel.lines.map((l, n) => {
            const b = drawn.get(l.id)
            const fit = b && lettered[b.id]
            const count = lineLength(l.text)
            return (
              <div key={l.id} className="flex flex-col gap-1.5">
                <div className="flex items-baseline text-xs font-medium text-muted-foreground">
                  <label htmlFor={`quick-${l.id}`}>대사 {n + 1}</label>
                  <span className={`ml-auto tabular-nums ${count > maxChars ? 'text-destructive' : ''}`}>{count}/{maxChars}</span>
                </div>
                <Textarea id={`quick-${l.id}`} rows={2} value={l.text} className="min-h-12 resize-none text-sm"
                  onChange={(e) => onLine(l.id, { text: e.target.value }, `${l.id}:text`)} />
                <div role="group" aria-label={`대사 ${n + 1} 감정`} className="flex flex-wrap gap-0.5 rounded-[6px] bg-muted p-0.5">
                  {EMOTIONS.map((e) => (
                    <button key={e} type="button" aria-pressed={l.emotion === e}
                      className="h-6 flex-1 rounded-[4px] px-1.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      onClick={() => onLine(l.id, { emotion: e }, null)}>
                      {EMOTION_LABEL[e]}
                    </button>
                  ))}
                </div>
                {fit?.overflow && <p role="alert" className="text-xs font-medium text-destructive">24px로도 안 들어감: 줄이거나 말풍선을 키움</p>}
              </div>
            )
          })}
          <Button size="sm" variant="secondary" className="self-start text-sm" disabled={busy} onClick={onPlace}><MessageSquare />말풍선 다시 놓기</Button>
        </div>
      )}
    </section>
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
  const by = source && source !== 'manual' ? ` · ${PROVIDER_NAME[source]}가 고름 (${choice})` : ' · 손으로 고름'
  if (generated) return <p className="text-xs font-medium text-muted-foreground tabular-nums break-words">레이아웃 {id} · 생성{by}</p>
  const frames = inOrder(page.panels).map((p) => JSON.stringify(p.polygon))
  const edited = t && (t.panels.length !== frames.length || t.panels.some((p, i) => JSON.stringify(p.polygon) !== frames[i]))
  return (
    <p className="text-xs font-medium text-muted-foreground tabular-nums break-words" title={t ? `${t.description} · MangaZero ${t.source.row}행 ${t.source.half}` : undefined}>
      레이아웃 {id}{by}{edited ? ' · 틀 고침' : ''}{isError || t === null ? ' · 라이브러리에 없음' : ''}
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
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">꼭짓점 (쪽의 %, 시계 방향)</legend>
      <ol className="flex flex-col gap-1.5">
        {polygon.map(([x, y], i) => (
          <li key={i} className="grid grid-cols-[1.25rem_1fr_1fr_auto_auto] items-center gap-1.5">
            <span className="text-xs font-medium text-muted-foreground tabular-nums">{i + 1}</span>
            {([0, 1] as const).map((a) => (
              <Num key={a} label={`꼭짓점 ${i + 1} ${a ? 'Y' : 'X'} (%)`} hideLabel value={pct(a ? y : x)} min={0} max={100} step={0.5}
                onChange={(v) => onChange(polygon.map((q, j) => (j === i ? (a ? [q[0], v / 100] : [v / 100, q[1]]) as Point : q)), `v${i}${a}`)} />
            ))}
            <Button size="icon" variant="ghost" className="size-7" aria-label={`꼭짓점 ${i + 1} 뒤에 추가`} title="다음 변 가운데에 꼭짓점 추가"
              disabled={n >= MAX_VERTICES} onClick={() => onChange(insertVertex(polygon, i), null)}><Plus /></Button>
            <Button size="icon" variant="ghost" className="size-7" aria-label={`꼭짓점 ${i + 1} 삭제`} title="꼭짓점 삭제"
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
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">{label} (쪽의 %)</legend>
      {(['x', 'y', 'w', 'h'] as const).map((f) => (
        <Num key={f} label={{ x: 'X', y: 'Y', w: '너비', h: '높이' }[f]} value={pct(box[f])} min={f === 'w' || f === 'h' ? 2 : 0} max={100} step={0.5}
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
        <span className="truncate" title={label}>{label}</span>
        {hint && <span className={`ml-auto shrink-0 ${error ? 'text-destructive' : ''}`}>{hint}</span>}
      </button>
    </li>
  )
  const drawn = new Map(page.bubbles.map((b) => [b.line_id, b]))
  const lines = panels.flatMap((p) => p.lines.flatMap((l, n) => {
    const b = drawn.get(l.id)
    if (!b) return []
    const over = lettered[b.id]?.overflow
    const label = `${p.order + 1}.${n + 1} · ${l.text.trim().replace(/\n/g, ' ') || '빈 대사'}`
    return [item({ kind: 'bubble', id: b.id }, label, over ? '넘침' : l.emotion === 'normal' ? undefined : EMOTION_LABEL[l.emotion], over)]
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
    <nav aria-label={`${page.index + 1}쪽의 개체`} className="flex flex-col gap-2">
      {group('컷 (읽는 순서)', onAddPanel, '컷 추가 (쪽이 같은 높이 줄로 나뉨)', panels.map((p) => item({ kind: 'panel', id: p.id }, `${p.order + 1} · ${p.prompt.trim() || '프롬프트 없음'}`, badges[p.id])))}
      {group('대사 (컷별)', onAddLine, addLineLabel, lines)}
      {group('효과음', onAddSound, '효과음 추가', page.sfx.map((s, n) => item({ kind: 'sfx', id: s.id }, `${n + 1} · ${s.text.trim() || '빈 효과음'}`)))}
    </nav>
  )
}

/** A panel edit: the fields to set, or, for a result that lands later, the fields computed from
 *  what the panel is when it lands. */
type PanelPatch = Partial<Panel> | ((now: Panel) => Partial<Panel>)

function PanelInspector({ panel, scenes, sceneLabel, resolved, episodeMode, count, linesFirst, stage, state, busy,
  sources, detailFaces, episodeId, poses, onChange, onReorder, onDelete, onKeep, onImport }: {
  panel: Page['panels'][number]
  scenes: Scene[]
  sceneLabel: (s: Scene) => string
  resolved?: Resolved // undefined while the preview catches up with an edit
  episodeMode: ColourMode
  count: number
  linesFirst: number // written lines to delete before a panel can go
  stage?: Stage
  state?: PanelState // the stage read against the draft
  busy: boolean
  sources: { id: string; label: string }[] // the panels it can continue from
  detailFaces: boolean // the episode's setting: a stale detail is redone, or the raw image used
  episodeId: string
  poses: Entry[] // the pose library
  onChange: (patch: PanelPatch, key: string | null) => void
  onReorder: (by: -1 | 1) => void
  onDelete: () => void
  onKeep: (index: number) => void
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
  const b = bounds(panel.polygon)
  const key = (f: string) => `${panel.id}:${f}`
  const mono = (panel.colour_mode ?? episodeMode) === 'monochrome'
  // An expanding render's final prompt is known once its job expanded it (service.record_expansion).
  const sent = stage?.snapshot?.expanded ? stage.snapshot as { prompt: string; mono: { enabled: boolean; removed_tags: string[] } } : undefined
  // MOSS 3: the run's Picture 1 and the Anima-only stages it skipped (service.ANIMA_ONLY), each with its reason.
  const moss = stage?.snapshot?.renderer === 'moss' || stage?.snapshot?.renderer === 'moss_page'
    ? stage.snapshot as { renderer: 'moss' | 'moss_page'; picture?: { lead: number | null; artifact_id: number | null }; skipped?: { stage: string; reason: string }[] }
    : undefined
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`field-${panel.id}`} className="text-xs font-medium text-muted-foreground">{panel.order + 1}컷 프롬프트</label>
        <Textarea id={`field-${panel.id}`} rows={4} value={panel.prompt} placeholder="1girl, holding cup, smile, … (주요 인물과 장면 태그가 뒤에 붙음)" className="min-h-20 resize-none text-sm"
          onChange={(e) => onChange({ prompt: e.target.value }, key('prompt'))} />
      </div>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">장면</span>
        <select className={SELECT} value={panel.scene_id ?? ''} onChange={(e) => onChange({ scene_id: e.target.value || null }, null)}>
          <option value="">장면 없음</option>
          {scenes.map((s) => <option key={s.id} value={s.id}>장면 {sceneLabel(s)}</option>)}
        </select>
      </label>
      <div className="flex flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">주요 인물 (태그가 붙는 순서)</span>
        <CharacterChips value={panel.leads} onChange={(leads) => onChange({ leads }, null)} />
      </div>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">색 모드{panel.colour_mode ? ' · 이 컷만' : ''}</span>
        <select className={SELECT} value={panel.colour_mode ?? ''} onChange={(e) => onChange({ colour_mode: (e.target.value || null) as ColourMode | null }, null)}>
          <option value="">에피소드대로 ({MODE_LABEL[episodeMode]})</option>
          <option value="colour">{MODE_LABEL.colour}</option>
          <option value="monochrome">{MODE_LABEL.monochrome}</option>
        </select>
      </label>
      <div className="flex items-end gap-2">
        <label className="flex min-w-0 flex-auto flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">이어 그릴 컷</span>
          <select className={SELECT} value={panel.continues_from ?? ''} onChange={(e) => onChange({ continues_from: e.target.value || null }, null)}>
            <option value="">없음: 프롬프트로 그림</option>
            {sources.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
        </label>
        {panel.continues_from && (
          <div className="w-24 shrink-0">
            <Num label="세기" value={panel.continuation_strength} min={0.2} max={0.8} step={0.05}
              onChange={(v) => onChange({ continuation_strength: Math.min(0.8, Math.max(0.2, Math.round(v * 100) / 100)) }, key('continuation-strength'))} />
          </div>
        )}
      </div>
      {!panel.continues_from && sources.length === 0 && (
        <p className="-mt-2 text-xs text-muted-foreground">장면·샷·앵글이 같은 앞 컷 없음</p>
      )}
      {panel.continues_from && (
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">원본 모양이 다를 때 자르기</span>
          <div role="group" aria-label="원본 자르기" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
            {([null, 'point'] as const).map((m) => (
              <button key={String(m)} type="button" aria-pressed={(panel.continuation_focus != null) === (m === 'point')}
                className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => onChange({ continuation_focus: m ? panel.continuation_focus ?? [0.5, 0.5] : null }, null)}>
                {m ? '고른 점 가운데' : '얼굴 둘레'}
              </button>
            ))}
          </div>
          {panel.continuation_focus && (
            <div className="grid grid-cols-2 gap-2">
              {(['x', 'y'] as const).map((axis, i) => (
                <Num key={axis} label={`원본 ${axis.toUpperCase()} (%)`} value={pct(panel.continuation_focus![i])} min={0} max={100} step={1}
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
      <div className="flex flex-col gap-1 rounded-[6px] border p-2" aria-label="그리기가 보내는 것">
        <span className="text-xs font-medium text-muted-foreground">그릴 때 쓰는 것</span>
        {!resolved ? <span className="text-xs text-muted-foreground">계산 중</span>
          : resolved.error ? <span role="alert" className="text-xs font-medium text-destructive">{resolved.error}</span>
          : <>
            <span className="line-clamp-4 text-xs break-words" title={resolved.prompt ?? ''}>{resolved.prompt}</span>
            {resolved.colour_mode === 'monochrome' && (
              <span className="text-xs text-muted-foreground break-words">
                {resolved.removed_tags.length ? `흑백: ${resolved.removed_tags.join(' · ')} 뺌` : '흑백: 뺄 색 태그 없음'}
              </span>
            )}
            {/* Phase 19.5: the prompt ends with who stands where, after any expansion. */}
            {(resolved.hint || resolved.hint_note) && (
              <span className="text-xs text-muted-foreground break-words">
                {resolved.hint ? `끝에 장면 배치: ${resolved.hint}` : `${resolved.hint_note[0].toUpperCase()}${resolved.hint_note.slice(1)}.`}
              </span>
            )}
            {resolved.expand && (
              <span className="text-xs text-muted-foreground">LLM이 그릴 때 확장{resolved.colour_mode === 'monochrome' ? ' · 색 태그도 뺌' : ''}</span>
            )}
            {resolved.loras.length > 0 && (
              <span className="text-xs font-medium text-muted-foreground tabular-nums">
                {resolved.loras.map((l) => `${loraLabel(String(l.name))} ×${l.strength_model ?? 1}`).join(' · ')}
              </span>
            )}
          </>}
        {resolved && (
          <span className="text-xs font-medium text-muted-foreground tabular-nums">
            {resolved.render_size.join(' × ')} px{resolved.ratio_clamped ? ': 틀이 4:1을 넘어 이 그림의 일부만 보임' : ''}
          </span>
        )}
        {resolved?.source_error ? <span role="alert" className="text-xs font-medium text-destructive break-words">{resolved.source_error}</span>
          : resolved?.source_id != null && (
            <span className="text-xs font-medium text-muted-foreground tabular-nums">
              #{resolved.source_id}에서 세기 {panel.continuation_strength}로 다시 그림 · 모양이 다르면 {panel.continuation_focus ? '고른 점에 맞춰' : '얼굴 둘레로'} 자름
            </span>
          )}
      </div>
      {stage?.continuation && (
        <div className="flex items-center gap-2 rounded-[6px] border p-2" aria-label="지난 그리기의 원본">
          <img src={posterUrl(stage.continuation.crop_artifact_id ?? stage.continuation.source)} alt="지난 그리기의 원본"
            className={`h-12 w-auto rounded-[4px] object-cover ${mono ? 'grayscale' : ''}`} />
          <span className="text-xs text-muted-foreground tabular-nums break-words">
            지난 그리기: #{stage.continuation.source}
            {stage.continuation.crop ? ` · ${CROP_PLACED[stage.continuation.crop.placed ?? ''] ?? ''}${stage.continuation.crop.size.join(' × ')} px로 자름 (#${stage.continuation.crop_artifact_id ?? '…'})` : ''}
            {` · 세기 ${stage.continuation.strength}`}
          </span>
        </div>
      )}
      {sent && (
        <div className="flex flex-col gap-1 rounded-[6px] border p-2" aria-label="지난 그리기가 보낸 것">
          <span className="text-xs font-medium text-muted-foreground">지난 그리기가 보낸 확장 프롬프트</span>
          <span className="line-clamp-4 text-xs break-words" title={sent.prompt}>{sent.prompt}</span>
          {sent.mono.enabled && sent.mono.removed_tags.length > 0 && (
            <span className="text-xs text-muted-foreground break-words">흑백: {sent.mono.removed_tags.join(' · ')} 뺌</span>
          )}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="ghost" className="text-sm" disabled={busy || running} onClick={() => file.current?.click()}><ImageUp />그림 파일</Button>
        <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) onImport(f); e.target.value = '' }} />
      </div>
      {moss && (
        <ul aria-label="MOSS로 그림" className="-mt-1 space-y-0.5 text-xs text-muted-foreground">
          <li>{RENDERER_LABEL[moss.renderer]} · {moss.picture?.artifact_id != null ? `그림 1: #${moss.picture.artifact_id}` : '참고 그림 없음: 태그로 그림'}</li>
          {(moss.skipped ?? []).map((s) => <li key={s.stage}>건너뜀: {s.reason}</li>)}
        </ul>
      )}
      {group && stage && kept?.selected_raw_id != null && (
        <section aria-label="쓰는 그림" className="flex flex-col gap-1.5">
          <div className="flex h-7 items-center gap-2">
            <span className="text-xs font-medium text-muted-foreground">쓰는 그림</span>
            {kept.detailed_id != null && (
              <div role="group" aria-label="쓰는 그림 보기" className="ml-auto flex h-7 rounded-[6px] bg-muted p-0.5">
                {(['detailed', 'raw'] as const).map((v) => (
                  <button key={v} type="button" aria-pressed={view === v}
                    className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    onClick={() => setView(v)}>
                    {v === 'detailed' ? '얼굴 보정' : '원본'}
                  </button>
                ))}
              </div>
            )}
          </div>
          <img src={posterUrl(view === 'raw' || kept.detailed_id == null ? kept.selected_raw_id : kept.detailed_id)}
            alt={view === 'raw' || kept.detailed_id == null ? '보정 전 그림' : '얼굴 보정한 그림'}
            className={`max-h-48 w-full rounded-[6px] bg-muted object-contain ${mono ? 'grayscale' : ''}`} />
          <p className={`text-xs tabular-nums ${redetail ? 'font-medium text-destructive' : 'text-muted-foreground'}`}>
            {running && stage.phase === 'detailing' ? `#${kept.selected_raw_id} · 얼굴 보정 중`
              : redetail ? `${detailFaces ? '얼굴 보정 설정이 바뀜: 다시 보정' : '얼굴 보정 꺼짐: 원본 씀'}${shown === 'review' ? ' (확정 전)' : ''}`
              : kept.detail_status === 'done' ? `#${view === 'raw' ? kept.selected_raw_id : kept.detailed_id} · 얼굴 보정 ${초(kept.detail_seconds ?? 0)}`
              : kept.detail_status === 'no_faces' ? `#${kept.selected_raw_id} · 얼굴 없음: 원본 씀`
              : kept.detail_status === 'disabled' ? `#${kept.selected_raw_id} · 얼굴 보정 꺼져 있었음`
              : `#${kept.selected_raw_id} · 얼굴 보정 이전 그림`}
          </p>
          {redetail && group.selected_index != null && (
            <Button size="sm" variant="secondary" className="self-start text-sm" disabled={busy || running} onClick={() => onKeep(group.selected_index!)}>
              {detailFaces ? <><ScanFace />다시 보정</> : '원본 쓰기'}
            </Button>
          )}
        </section>
      )}
      {!group && (panel.image_id != null || late != null) && (
        <div className="flex gap-2" aria-label="그림">
          {panel.image_id != null && (
            <figure className="flex flex-col gap-1">
              <img src={posterUrl(panel.image_id)} alt="컷 그림" className={`h-20 w-auto rounded-[6px] object-cover ${mono ? 'grayscale' : ''}`} />
              <figcaption className="text-xs font-medium text-muted-foreground tabular-nums">#{panel.image_id}{panel.seed != null ? ` · 시드 ${panel.seed}` : ' · 가져옴'}</figcaption>
            </figure>
          )}
          {late != null && (
            <figure className="flex flex-col gap-1 opacity-70">
              <img src={posterUrl(late)} alt="늦게 끝난 결과" className="h-20 w-auto rounded-[6px] object-cover" />
              <figcaption className="text-xs font-medium text-muted-foreground tabular-nums">#{late} · 늦게 끝남</figcaption>
            </figure>
          )}
        </div>
      )}
      <div className="flex items-center gap-1">
        <span className="text-xs font-medium text-muted-foreground">읽는 순서</span>
        <Button size="sm" variant="ghost" className="ml-auto text-sm" disabled={panel.order === 0} onClick={() => onReorder(-1)}>앞으로</Button>
        <Button size="sm" variant="ghost" className="text-sm" disabled={panel.order === count - 1} onClick={() => onReorder(1)}>뒤로</Button>
      </div>
      <BoxFields label="틀" box={b} onChange={(box, f) => onChange(withFrame(panel, fitPolygon(panel.polygon, box)), key(f))} />
      <Vertices polygon={panel.polygon} onChange={(polygon, k) => onChange(withFrame(panel, polygon), k && key(k))} />
      <fieldset className="flex flex-col gap-2">
        <legend className="pb-1.5 text-xs font-medium text-muted-foreground">테두리와 블리드 (다시 그리지 않음)</legend>
        <div className="flex items-end gap-2">
          <div role="group" aria-label="테두리" className="flex h-8 w-fit shrink-0 rounded-[6px] bg-muted p-0.5">
            {([true, false] as const).map((on) => (
              <button key={String(on)} type="button" aria-pressed={panel.border.enabled === on}
                className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => onChange({ border: { ...panel.border, enabled: on } }, null)}>
                {on ? '테두리' : '테두리 없음'}
              </button>
            ))}
          </div>
          {panel.border.enabled && (
            <Num label="선 (px)" value={panel.border.width} min={1} max={40} step={1}
              onChange={(v) => onChange({ border: { ...panel.border, width: Math.round(v) } }, key('border-width'))} />
          )}
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">쪽 끝까지 블리드 (가까운 변이 끝으로 감)</span>
          <div role="group" aria-label="블리드" className="flex h-7 w-full rounded-[6px] bg-muted p-0.5">
            {SIDES.map((s) => (
              <button key={s} type="button" aria-pressed={panel.bleed_edges.includes(s)}
                className="flex-auto rounded-[4px] px-1.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => onChange(setBleed(panel, s, !panel.bleed_edges.includes(s)), null)}>
                {SIDE[s]}
              </button>
            ))}
          </div>
        </div>
      </fieldset>
      <fieldset className="flex flex-col gap-2">
        <legend className="pb-1.5 text-xs font-medium text-muted-foreground">자르기 (다시 그리지 않음)</legend>
        <div role="group" aria-label="맞춤" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
          {(['cover', 'contain'] as const).map((m) => (
            <button key={m} type="button" aria-pressed={panel.crop.mode === m}
              className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              onClick={() => onChange({ crop: { ...panel.crop, mode: m } }, null)}>
              {m === 'cover' ? '틀 채우기' : '전부 보이기'}
            </button>
          ))}
        </div>
        <div className="grid grid-cols-2 gap-2">
          {(['x', 'y'] as const).map((axis, i) => (
            <Num key={axis} label={`초점 ${axis.toUpperCase()} (%)`} value={pct(panel.crop.focal[i])} min={0} max={100} step={1}
              onChange={(v) => { const f = [...panel.crop.focal] as [number, number]; f[i] = v / 100; onChange({ crop: { ...panel.crop, focal: f } }, key(`focal-${axis}`)) }} />
          ))}
        </div>
      </fieldset>
      <Button size="sm" variant="ghost" className="self-start text-sm" disabled={count === 1 || linesFirst > 0} onClick={onDelete}><Trash2 />컷 삭제</Button>
      {count > 1 && linesFirst > 0 && (
        <p className="-mt-2 text-xs font-medium text-muted-foreground">
          대사 {linesFirst}개가 함께 지워짐: 먼저 지우거나 다른 컷으로 옮김
        </p>
      )}
    </div>
  )
}

const POSE_MODE: Record<PanelPose['mode'], string> = { auto: '자동', pinned: '고정', off: '끔' }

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
    setExtracting({ busy: `${type === 'grey' ? '선' : '깊이'} 추출 중`, error: null })
    try {
      const map = await runJob('control.extract', { source: panel.image_id, type })
      // Onto the controls the panel has now: chips edited or removed while this ran stay as they are.
      onChange((now) => ({ controls: [...(now.controls ?? []), { type: type === 'grey' ? 'any' : 'depth', map, strength: 1, start: 0, end: 1 }] }), null)
      setExtracting({ busy: null, error: null })
    } catch (e) {
      setExtracting({ busy: null, error: `${type === 'grey' ? '선' : '깊이'} 추출: ${(e as Error).message}` })
    }
  }
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">포즈</legend>
      <div role="group" aria-label="포즈" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
        {(['auto', 'pinned', 'off'] as const).map((m) => (
          <button key={m} type="button" aria-pressed={pose.mode === m} disabled={m === 'pinned' && poses.length === 0}
            title={m === 'pinned' && poses.length === 0 ? '포즈 라이브러리가 비어 있음' : undefined}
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
            <span className="text-xs font-medium text-muted-foreground">고정한 포즈</span>
            <select className={SELECT} value={pose.pose_id ?? ''} onChange={(e) => { const p = poses.find((q) => q.id === e.target.value); if (p) pick(p) }}>
              {!pinned && <option value={pose.pose_id ?? ''}>{pose.pose_id?.slice(0, 8)} (지워짐)</option>}
              {poses.map((e) => <option key={e.id} value={e.id}>{e.id.slice(0, 8)} · {entryLabel(e)}</option>)}
            </select>
          </label>
          {pinned && pinned.revision !== pose.pose_revision && (
            <Button size="sm" variant="secondary" className="text-sm" onClick={() => pick(pinned)}>{pinned.revision}판으로 고정</Button>
          )}
        </div>
      )}
      {pose.mode !== 'off' && (
        <>
          <div className="grid grid-cols-3 gap-2">
            <Num label="세기" value={pose.strength} min={0} max={2} step={0.05} onChange={(v) => set({ strength: v }, 'strength')} />
            <Num label="시작" value={pose.start} min={0} max={1} step={0.05} onChange={(v) => set({ start: v, end: Math.max(v, pose.end) }, 'start')} />
            <Num label="끝" value={pose.end} min={0} max={1} step={0.05} onChange={(v) => set({ end: v, start: Math.min(v, pose.start) }, 'end')} />
          </div>
          <div role="group" aria-label="포즈 맞춤" className="flex h-7 w-fit rounded-[6px] bg-muted p-0.5">
            {(['contain', 'cover'] as const).map((f) => (
              <button key={f} type="button" aria-pressed={pose.fit === f}
                className="rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => set({ fit: f })}>
                {f === 'contain' ? '포즈 전체, 가운데' : '그림 채우기'}
              </button>
            ))}
          </div>
        </>
      )}
      <div className="flex gap-2 rounded-[6px] border p-2" aria-label="그릴 때 쓰는 포즈">
        {plan?.status === 'applied' && (
          <Skeleton people={plan.keypoints ?? []} w={w} h={h} className="h-20 w-auto shrink-0 rounded-[4px] bg-black" />
        )}
        <span role={plan?.status === 'error' || resolved?.pose_error ? 'alert' : undefined}
          className={`text-xs break-words ${plan?.status === 'error' || resolved?.pose_error ? 'font-medium text-destructive' : plan?.status === 'no_match' ? 'font-medium' : 'text-muted-foreground'}`}>
          {!plan ? '계산 중' : resolved?.pose_error && plan.status !== 'error' ? `${plan.reason} · 못 그림: ${resolved.pose_error}` : plan.reason}
        </span>
      </div>
      {last && (
        <div className="flex items-center gap-2" aria-label="지난 그리기의 포즈">
          {last.control_artifact_id != null && (
            <img src={posterUrl(last.control_artifact_id)} alt="지난 그리기의 포즈 맵" className="h-12 w-auto rounded-[4px] bg-black object-contain" />
          )}
          <span className="text-xs text-muted-foreground tabular-nums break-words">
            지난 그리기{last.control_artifact_id != null ? ` (맵 #${last.control_artifact_id})` : ''}: {last.reason}
          </span>
        </div>
      )}
      <div className="flex flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">그림의 깊이와 선 (포즈 포함 컨트롤 {MAX_CONTROLS}개)</span>
        <ControlChips value={controls} busy={extracting.busy} error={extracting.error}
          onChange={(cs) => onChange({ controls: cs as Panel['controls'] }, null)} onEdit={() => {}} />
      </div>
      {panel.image_id != null && (
        <div className="flex flex-wrap gap-1">
          <Button size="sm" variant="ghost" className="text-sm" disabled={!!extracting.busy || controls.length >= MAX_CONTROLS} onClick={() => void extract('depth')}>깊이</Button>
          <Button size="sm" variant="ghost" className="text-sm" disabled={!!extracting.busy || controls.length >= MAX_CONTROLS} onClick={() => void extract('grey')}>선</Button>
          <Button size="sm" variant="secondary" className="ml-auto text-sm" disabled={panel.seed == null}
            title={panel.seed == null ? '가져온 그림은 라이브러리에 못 넣음' : `#${panel.image_id}의 포즈를 라이브러리에 추가`}
            onClick={() => setCapture(true)}>
            포즈 저장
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
    : lettered.overflow ? { error: true, text: '24px로도 안 들어감: 줄이거나 줄을 바꾸거나 말풍선을 키움 · 내보내기 막힘' }
    : { error: false, text: `${Math.round(lettered.font_px)}px로 들어감${lettered.grown ? ' · 말풍선을 키움' : ''}` }
  const key = (f: string) => `${bubble.id}:${f}`
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="sr-only">대사</legend>
      <label className="flex flex-col gap-1.5 text-xs font-medium text-muted-foreground">
        말풍선 방식
        <select aria-label="말풍선 방식" className={SELECT} value={bubble.mode} disabled={artworkBusy}
          onChange={(e) => onBubble({ mode: e.target.value as Bubble['mode'], position_locked: true }, null)}>
          <option value="vector">벡터</option><option value="generated">생성</option>
        </select>
      </label>
      {bubble.mode === 'generated' && <div className="flex flex-col gap-2">
        <p role="status" className="text-xs text-muted-foreground break-words">
          {artworkStatus?.status === 'running' ? `${artworkStatus.cancelling ? '취소하는 중' : '만드는 중'}${artworkJob ? ` · ${Math.round(artworkJob.progress * 100)}%` : ''}`
            : artworkStatus?.status === 'failed' ? `실패: ${artworkStatus.error}`
            : artworkChecking ? artworkError ? `그림 없음: ${artworkError}` : '그림 확인 중'
            : bubble.generated ? `${bubble.generated.detection} · ${bubble.generated.reason ?? `확신 ${Math.round(bubble.generated.confidence * 100)}%`}` : '상자를 놓은 뒤 빈 말풍선 그림을 만듦'}
        </p>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" disabled={artworkBusy || !owner.image_id} onClick={onGenerate}>{bubble.generated ? '다시 시도' : '말풍선 그림 만들기'}</Button>
          <Button size="sm" variant="ghost" disabled={artworkBusy || !bubble.generated} onClick={() => { setDrawing(drawingCurrent ? null : artworkKey); setPolygon([]); setCoordinates('') }}>안쪽 그리기</Button>
          <Button size="sm" variant="ghost" disabled={artworkBusy} onClick={() => onBubble({ mode: 'vector' }, null)}>벡터로</Button>
          {artworkStatus?.status === 'running' && <Button size="sm" variant="ghost" disabled={artworkStatus.cancelling} onClick={onCancelArt}>그림 취소</Button>}
        </div>
        {drawingCurrent && bubble.generated && <div className="flex flex-col gap-2">
          <p className="text-xs text-muted-foreground">안쪽 꼭짓점을 차례로 누름 (아래 좌표로도 됨)</p>
          <svg role="img" aria-label="말풍선 안쪽 그리기" viewBox={`0 0 ${W} ${H}`} className="w-full rounded-md border border-border cursor-crosshair"
            onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); const points: Point[] = [...polygon, [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]]; setPolygon(points); setCoordinates(points.map(([x,y]) => `${(x*100).toFixed(2)},${(y*100).toFixed(2)}`).join('\n')) }}>
            <image href={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(pageSvg)}`} width={W} height={H} />
            {bubble.generated && <>
              <clipPath id={`interior-panel-${bubble.id}`}><polygon points={owner.polygon.map(([x,y]) => `${x * W},${y * H}`).join(' ')} /></clipPath>
              <image href={`${baseUrl}/artifacts/${bubble.generated.art_id}/file`} x={repairArt.x} y={repairArt.y} width={repairArt.w} height={repairArt.h}
                preserveAspectRatio="none" clipPath={`url(#interior-panel-${bubble.id})`} />
            </>}
            <polygon points={polygon.map(([x,y]) => `${x * W},${y * H}`).join(' ')} fill="rgba(214,41,181,0.3)" stroke="#d629b5" strokeWidth={8} />
          </svg>
          <label className="flex flex-col gap-1.5 text-xs text-muted-foreground">안쪽 좌표 (쪽의 % x,y, 한 줄에 한 점)
            <Textarea aria-label="안쪽 좌표" rows={4} value={coordinates}
              onChange={(e) => { setCoordinates(e.target.value); const pts = e.target.value.split('\n').filter(Boolean).map((s) => s.split(',').map(Number)); if (pts.every((p) => p.length === 2 && p.every((v) => Number.isFinite(v) && v >= 0 && v <= 100))) setPolygon(pts.map(([x,y]) => [x/100,y/100])) }} />
          </label>
          <div className="flex gap-2"><Button size="sm" disabled={artworkBusy || !bubble.generated || !validCoordinates} onClick={() => onInterior(polygon)}>안쪽 저장</Button>
            <Button size="sm" variant="ghost" onClick={() => { setPolygon([]); setCoordinates('') }}>점 지우기</Button></div>
        </div>}
      </div>}
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`field-${bubble.id}`} className="flex text-xs font-medium text-muted-foreground">
          대사 (Enter로 줄 바꿈)
          <span className={`ml-auto tabular-nums ${count > limits.max_chars ? 'text-destructive' : ''}`}>{count}/{limits.max_chars}</span>
        </label>
        <Textarea id={`field-${bubble.id}`} rows={3} value={line.text} placeholder="대사를 입력하세요" className="min-h-16 resize-none text-sm"
          onChange={(e) => onLine({ text: e.target.value }, key('text'))} />
        {/* Always in the layout: the fields below never move as the status comes and goes. */}
        <p role={status?.error ? 'alert' : 'status'} className={`min-h-4 text-xs font-medium ${status?.error ? 'text-destructive' : 'text-muted-foreground'}`}>{status?.text}</p>
      </div>
      <div role="group" aria-label="감정" className="flex flex-wrap gap-0.5 rounded-[6px] bg-muted p-0.5">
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
          <span className="text-xs font-medium text-muted-foreground">화자 (꼬리가 그 위치를 가리킴)</span>
          <select className={SELECT} value={line.speaker_ref ?? ''} onChange={(e) => onLine({ speaker_ref: e.target.value || null }, null)}>
            <option value="">없음: 꼬리 없음</option>
            {[...new Set([...castOf(owner), ...(line.speaker_ref ? [line.speaker_ref] : [])])].map((ref) => (
              <option key={ref} value={ref}>{who(ref)}{castOf(owner).includes(ref) ? '' : ' (이 컷에 없음)'}</option>
            ))}
          </select>
        </label>
      )}
      <div className="grid grid-cols-2 gap-2">
        <label className="flex min-w-0 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">컷</span>
          <select className={SELECT} value={owner.id} onChange={(e) => onMove(e.target.value)}>
            {panels.map((p) => (
              <option key={p.id} value={p.id} disabled={p.id !== owner.id && p.lines.length >= limits.bubbles_per_panel}>{p.order + 1}컷</option>
            ))}
          </select>
        </label>
        <label className="flex min-w-0 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">글꼴</span>
          <select className={SELECT} value={font ?? ''}
            onChange={(e) => onBubble({ style_overrides: { font_id: (e.target.value || null) as FontId | null } }, null)}>
            <option value="">{FONTS[EMOTION_FONT[line.emotion]]} (감정)</option>
            {(Object.keys(FONTS) as FontId[]).map((f) => <option key={f} value={f}>{FONTS[f]}</option>)}
          </select>
        </label>
      </div>
      <Placed placement={placement} status={placementStatus} locked={!!bubble.position_locked} written={!!line.text.trim()}
        onReset={() => onBubble({ position_locked: false }, null)} />
      {/* A box, turn or tail set here is placed by hand, as a drag on the page is: Place balloons keeps it. */}
      <BoxFields label="말풍선" box={bubble.box} onChange={(box, f) => onBubble({ box, position_locked: true }, key(f))} />
      <Num label="회전 (°)" value={bubble.rotation} min={-180} max={180} onChange={(v) => onBubble({ rotation: Math.round(v), position_locked: true }, key('rotation'))} />
      <div className="flex flex-col gap-1.5">
        <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          <input type="checkbox" className="size-4 accent-primary" checked={bubble.tail !== null} disabled={line.emotion === 'narration'}
            onChange={(e) => onBubble({ tail: e.target.checked ? clampPoint([bubble.box.x + bubble.box.w / 2, bubble.box.y + bubble.box.h + 0.06]) : null, position_locked: true }, null)} />
          {line.emotion === 'narration' ? '내레이션은 꼬리 없음' : line.emotion === 'thought' ? '꼬리, 거품 모양 (쪽에서 끝을 끌기)' : '꼬리 (쪽에서 끝을 끌기)'}
        </label>
        {bubble.tail && line.emotion !== 'narration' && (
          <div className="grid grid-cols-2 gap-2">
            {(['x', 'y'] as const).map((axis, i) => (
              <Num key={axis} label={`꼬리 끝 ${axis.toUpperCase()} (%)`} value={pct(bubble.tail![i])} min={0} max={100} step={0.5}
                onChange={(v) => { const t = [...bubble.tail!] as [number, number]; t[i] = v / 100; onBubble({ tail: clampPoint(t), position_locked: true }, key(`tail-${axis}`)) }} />
            ))}
          </div>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="ghost" className="text-sm" disabled={font === null && bubble.rotation === 0}
          onClick={() => onBubble({ style_overrides: { font_id: null }, rotation: 0 }, null)}><RotateCcw />스타일 되돌리기</Button>
        <Button size="sm" variant="ghost" className="text-sm" onClick={onDelete}><Trash2 />대사 삭제</Button>
      </div>
    </fieldset>
  )
}

/** A balloon's placement (phase 19): placed by hand or not, what was flagged, and why it went where
 *  it did — the cost's terms, which the inspector shows rather than a bare score. */
function Placed({ placement, status, locked, written, sound = false, onReset }: {
  placement?: Placement; status: PagePlacement['status']; locked: boolean; written: boolean; sound?: boolean; onReset: () => void
}) {
  const e = placement?.explain as Record<string, number | string | boolean | null | Record<string, number>> | undefined
  const weights = (e?.weights ?? {}) as Record<string, number>
  // The energy's terms (bubbles.WEIGHTS, or SFX_WEIGHTS for a sound): weight × term = its share of the cost.
  const terms = ENERGY.filter(([k]) => weights[k] !== undefined && (weights[k] !== 0 || Number(e?.[k] ?? 0) !== 0))
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium text-muted-foreground">
          {locked ? '손으로 놓음: 자동 배치가 건드리지 않음' : !written ? (sound ? '빈 효과음: 놓지 않음' : '빈 대사: 놓지 않음') : !placement ? '아직 안 놓음' : status === 'stale' ? '자동으로 놓음 (마지막 수정 전)' : '자동으로 놓음'}
        </span>
        {locked && <Button size="sm" variant="ghost" className="ml-auto text-sm" onClick={onReset}><LockOpen />자동 배치로</Button>}
      </div>
      {placement?.attention.map((a) => (
        <p key={a} role={a === 'collision' || a === 'overflow' ? 'alert' : undefined}
          className={`text-xs font-medium break-words ${a === 'collision' || a === 'overflow' ? 'text-destructive' : 'text-foreground'}`}>
          {a === 'overflow' && sound ? '가장 작은 크기로도 컷에 안 들어감: 효과음을 줄이거나 컷을 키움' : ATTENTION[a]}{a === 'unknown_speaker' && e?.speaker ? ` (${e.speaker})` : ''}{a === 'uncertain_detection' && e?.detection ? ` (${e.detection})` : ''}
        </p>
      ))}
      {e && (
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer font-medium">여기 놓은 이유 · 에너지 {Number(e.cost).toFixed(2)}</summary>
          <table aria-label="에너지 항" className="mt-1 w-full tabular-nums">
            <tbody>
              {terms.map(([k, label]) => (
                <tr key={k}>
                  <td className="pr-2">{k === 'tail' && sound ? '내는 곳에서 멂' : label}</td>
                  <td className="text-right">{weights[k]} × {Number(e[k] ?? 0).toFixed(3)}</td>
                  <td className="pl-2 text-right font-medium text-foreground">{(weights[k] * Number(e[k] ?? 0)).toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="pt-1 tabular-nums break-words">
            {e.inverted ? '읽는 순서가 어긋남 · ' : ''}{e.crosses ? '화자까지 선이 다른 얼굴이나 꼬리와 겹침 · ' : ''}글자 {placement!.px}px · 들어가는 자리 {String(e.fits)}곳 중 깨끗한 곳 {String(e.clean)}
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

const REFERENCE_BY: Record<string, string> = { user: '직접 고름', accepted: '첫 확정 컷', only: '하나뿐인 컬러 컷' }

/** What a panel's colour match is, in a few words (phase 17). */
function tintText(t: PanelColourView | undefined, mono: boolean, excluded: boolean): string {
  if (mono) return '흑백: 안 맞춤'
  if (excluded) return '그린 대로'
  if (!t) return '그림 없음'
  const r = t.result
  if (!r) return t.planned === 'done' || t.planned === null ? '아직 안 맞춤' : '그린 대로'
  if (!t.current) return t.required ? '다시 맞출 것' : '그린 대로'
  return r.status === 'done' ? `맞춤 · #${r.matched_id} 세기 ${r.strength}` : '그린 대로'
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
  const status = running ? (run.cancelling ? '취소하는 중' : c.job?.status === 'running' ? `맞추는 중 ${Math.round(c.job.progress * 100)}%` : '대기열')
    : run?.status === 'failed' ? `실패: ${run.error ?? '알 수 없는 오류'}` : run?.status === 'cancelled' ? '취소됨'
    : restrength ? `세기 ${c.settings.strength} 저장 안 됨: 색 맞추기로 적용`
    : stale ? `맞출 컷 ${stale}개` : withArt.length ? '모든 컷 맞춤' : '그림 있는 컷 없음'
  return (
    <fieldset className="flex flex-col gap-2" disabled={!c.enabled}>
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">장면 색 맞춤{c.enabled ? '' : ' · 이 에피소드는 꺼짐 (세부 설정 › 에피소드)'}</legend>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">기준</span>
        <select className={SELECT} value={c.settings.reference_panel_id ?? ''} onChange={(e) => c.onChange({ reference_panel_id: e.target.value || null }, null)}>
          <option value="">자동: 첫 확정 컷</option>
          {withArt.map((m) => <option key={m.panel.id} value={m.panel.id}>{m.label}</option>)}
          {c.settings.reference_panel_id && !withArt.some((m) => m.panel.id === c.settings.reference_panel_id) && (
            <option value={c.settings.reference_panel_id}>이 장면에 없는 컷</option>
          )}
        </select>
      </label>
      <p role={c.view?.error ? 'alert' : undefined} className={`text-xs tabular-nums break-words ${c.view?.error ? 'font-medium text-destructive' : 'text-muted-foreground'}`}>
        {c.view?.error ? `못 맞춤: ${c.view.error}`
          : refLabel ? `기준 ${refLabel} (#${c.view?.reference_artifact_id}) · ${REFERENCE_BY[c.view?.reference_by ?? ''] ?? ''}` : '기준 없음'}
        {c.unsaved ? ' · 저장된 것 기준, 색 맞추기가 먼저 저장' : ''}
      </p>
      <Num label="세기 (0: 그린 대로)" value={c.settings.strength} min={0} max={1} step={0.05}
        onChange={(v) => c.onChange({ strength: Math.min(1, Math.max(0, Math.round(v * 100) / 100)) }, 'strength')} />
      <ul aria-label="장면의 컷" className="flex flex-col gap-2">
        {c.members.map((m) => {
          const t = c.tints[m.panel.id]
          const excluded = c.settings.excluded.includes(m.panel.id)
          const matched = t?.current && t.result?.status === 'done' ? t.result : null // a stale match is not offered
          const showAfter = !!matched && (after[m.panel.id] ?? true)
          const src = showAfter ? matched!.matched_id! : matched ? matched.source_id : m.panel.image_id
          return (
            <li key={m.panel.id} className="flex items-center gap-2">
              <span className="grid h-12 w-9 shrink-0 place-items-center overflow-hidden rounded-[4px] bg-muted">
                {src != null && <img src={posterUrl(src)} alt={`${m.label}, ${showAfter ? '맞춘 뒤' : '그린 대로'}`} className={`size-full object-cover ${m.mono ? 'grayscale' : ''}`} />}
              </span>
              <span className="flex min-w-0 flex-auto flex-col">
                <span className="truncate text-xs font-medium">{m.label}{m.panel.id === refId ? ' · 기준' : ''}</span>
                <span className={`truncate text-xs tabular-nums ${t?.required && !t.current ? 'font-medium text-foreground' : 'text-muted-foreground'}`}>
                  {tintText(t, m.mono, excluded)}{restrength && matched && t?.current ? ', 세기 바뀜' : ''}
                </span>
              </span>
              {matched && (
                <div role="group" aria-label={`${m.label} 보기`} className="flex h-7 shrink-0 rounded-[6px] bg-muted p-0.5">
                  {([false, true] as const).map((v) => (
                    <button key={String(v)} type="button" aria-pressed={showAfter === v}
                      className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      onClick={() => setAfter((a) => ({ ...a, [m.panel.id]: v }))}>
                      {v ? '후' : '전'}
                    </button>
                  ))}
                </div>
              )}
              {!m.mono && (
                <label className="flex shrink-0 items-center gap-1 text-xs font-medium text-muted-foreground" title="이 컷은 그린 대로 둠 (빛이 일부러 다름)">
                  <input type="checkbox" className="size-4 accent-primary" checked={excluded}
                    onChange={(e) => c.onChange({ excluded: e.target.checked ? [...c.settings.excluded, m.panel.id] : c.settings.excluded.filter((x) => x !== m.panel.id) }, null)} />
                  빼기
                </label>
              )}
            </li>
          )
        })}
      </ul>
      {far.length > 0 && (
        <p className="text-xs font-medium break-words text-foreground">
          {far.join(', ')}: 기준과 색 차이가 큼 · 조명과 시간 태그를 맞춰 다시 그리거나, 일부러 다르면 빼기
        </p>
      )}
      <div className="flex items-center gap-2">
        <Button size="sm" variant="secondary" className="text-sm" disabled={c.busy || running || !withArt.length || (!!c.view?.error && !c.unsaved)} onClick={c.onMatch}>
          <Palette />색 맞추기
        </Button>
        {running && run && (
          <Button size="icon" variant="ghost" className="size-7" aria-label="색 맞추기 취소" onClick={() => c.onCancel(run.id)}><X /></Button>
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
  const status = running ? (run.cancelling ? '취소하는 중' : `컷 ${run.steps}개 중 ${Math.min(run.done + 1, run.steps)}번째 찾는 중${job?.status === 'running' ? ` · ${Math.round(job.progress * 100)}%` : ''}`)
    : run?.status === 'failed' && run.targets.includes(page.id) ? `실패: ${run.error ?? '알 수 없는 오류'}`
    : !written ? '이 쪽에 쓴 대사 없음'
    : !placement || placement.status === 'none' ? '아직 안 놓음'
    : [placement.status === 'stale' || unsaved ? '놓은 뒤 고침: 다시 놓아 확인' : '지금 쪽대로 놓음',
      blocking && `고칠 것 ${blocking}`, count('unknown_speaker') && `화자 없음 ${count('unknown_speaker')}`,
      uncertain && `불확실한 컷 ${uncertain}`,
      against && `장면 배치와 반대인 컷 ${against}`,
      unverified && `배치 확인 못 한 컷 ${unverified}`].filter(Boolean).join(' · ')
  return (
    <fieldset className="flex min-w-0 flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">말풍선</legend>
      <div className="flex items-center gap-2">
        <Button size="sm" variant="secondary" className="text-sm" disabled={busy || running || !written} onClick={onRun}>
          <MessageSquare />말풍선 놓기
        </Button>
        {running && <Button size="icon" variant="ghost" className="size-7" aria-label="말풍선 놓기 취소" onClick={() => onCancel(run.id)}><X /></Button>}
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
  const detection = !hasArt ? '그림 없음'
    : !found ? '아직 안 찾음: 말풍선 놓기가 얼굴과 몸을 찾음'
    : `얼굴 ${found.faces.length}, 몸 ${found.bodies.length} 찾음 (인물 ${view.people}명)`
  const edit = (speaker: string, fn: (a: SpeakerAnchor) => SpeakerAnchor | null, key: string | null = null) =>
    onChange((q) => ({ ...q, anchors: (q.anchors ?? []).flatMap((a) => (a.speaker_ref === speaker ? [fn(a)].filter((x): x is SpeakerAnchor => !!x) : [a])) }), key)
  // Kept as drawn is read from the draft, so the choice shows before it is saved.
  const kept = hasArt && panel.staging_kept === panel.image_id
  const reversed = staging?.status === 'reversed' && !kept
  const standing = (refs: readonly string[]) => refs.map(who).join(', ')
  // Not detected yet: the detection line says so for both.
  const stagedText = !staging || staging.status === 'not_staged' || (staging.status === 'unverified' && !found) ? null
    : staging.status === 'staged' ? `장면 배치대로: ${standing(staging.staging)} (오른쪽부터)`
    : staging.status === 'reversed' ? `${kept ? '그린 대로 둠: ' : '장면 배치와 반대: '}${staging.reason}`
    : `배치 확인 못 함: ${staging.reason}`
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">화자</legend>
      <p role={view?.uncertain ? 'alert' : undefined} className={`text-xs break-words ${view?.uncertain ? 'font-medium text-foreground' : 'text-muted-foreground'}`}>
        {detection}{view?.uncertain && found ? ` · 불확실: ${view.uncertain}` : ''}
      </p>
      {stagedText && (
        <p role={reversed ? 'alert' : undefined} className={`text-xs break-words ${reversed ? 'font-medium text-foreground' : 'text-muted-foreground'}`}>{stagedText}</p>
      )}
      {staging?.status === 'reversed' && (
        <div className="flex flex-wrap gap-1">
          {!kept && <Button size="sm" variant="secondary" className="h-7 text-xs" disabled={busy} onClick={onMirror}><FlipHorizontal2 />{panel.mirror ? '그린 대로 보이기' : '좌우 반전'}</Button>}
          {!kept && <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy} onClick={onRender}><RefreshCw />다시 그리기</Button>}
          <Button size="sm" variant="ghost" className="h-7 text-xs" aria-pressed={kept}
            onClick={() => onChange((q) => ({ ...q, staging_kept: kept ? null : q.image_id }), null)}>{kept ? '그린 대로 두지 않기' : '그린 대로 두기'}</Button>
        </div>
      )}
      {refs.length === 0 && <p className="text-xs text-muted-foreground">화자 없음</p>}
      <ul className="flex flex-col gap-2">
        {refs.map((ref) => {
          const a = anchors.find((x) => x.speaker_ref === ref)
          return (
            <li key={ref} className="flex flex-col gap-1.5">
              <div className="flex items-center gap-1">
                <span className="min-w-0 flex-auto truncate text-xs font-medium">{who(ref)}</span>
                <span className="shrink-0 text-xs text-muted-foreground">{!a ? '위치 없음' : a.confirmed ? '위치 확정' : a.source === 'staging' ? '제안: 장면 배치' : '제안: 하나뿐인 얼굴'}</span>
                {a && !a.confirmed && (
                  <Button size="icon" variant="ghost" className="size-7" aria-label={`${who(ref)} 위치 확정`} title="확정"
                    onClick={() => edit(ref, (x) => ({ ...x, confirmed: true }))}><Check /></Button>
                )}
                <Button size="icon" variant={placing === ref ? 'secondary' : 'ghost'} className="size-7" aria-pressed={placing === ref} disabled={!hasArt}
                  aria-label={`쪽에서 ${who(ref)} 위치 놓기`} title="쪽에서 놓기" onClick={() => onPlace(placing === ref ? null : ref)}><Crosshair /></Button>
                {a && <Button size="icon" variant="ghost" className="size-7" aria-label={`${who(ref)} 위치 지우기`} title="지우기" onClick={() => edit(ref, () => null)}><X /></Button>}
              </div>
              {a && (
                <div className="grid grid-cols-2 gap-2">
                  {(['x', 'y'] as const).map((axis, i) => (
                    <Num key={axis} label={`${axis.toUpperCase()} (그림의 %)`} value={pct(a.point[i])} min={0} max={100} step={0.5}
                      onChange={(v) => edit(ref, (x) => { const p = [...x.point] as Point; p[i] = v / 100; return { ...x, point: clampPoint(p), source: 'manual', confirmed: true } }, `${ref}-${axis}`)} />
                  ))}
                </div>
              )}
            </li>
          )
        })}
      </ul>
      <div className="flex items-center">
        <span className="text-xs font-medium text-muted-foreground">보호 영역</span>
        <Button size="icon" variant="ghost" className="ml-auto size-7" aria-label="보호 영역 추가" title="보호 영역 추가 (쪽에서 끌기)"
          disabled={!hasArt || regions.length >= MAX_REGIONS}
          onClick={() => onChange((q) => ({ ...q, protected: [...(q.protected ?? []), { id: crypto.randomUUID(), x: 0.35, y: 0.35, w: 0.3, h: 0.3 }] }), null)}><Plus /></Button>
      </div>
      {regions.map((r, n) => (
        <div key={r.id} className="flex flex-col gap-1.5">
          <div className="flex items-center">
            <span className="text-xs font-medium">영역 {n + 1}</span>
            <Button size="icon" variant="ghost" className="ml-auto size-7" aria-label={`영역 ${n + 1} 지우기`} title="지우기"
              onClick={() => onChange((q) => ({ ...q, protected: (q.protected ?? []).filter((x) => x.id !== r.id) }), null)}><Trash2 /></Button>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {(['x', 'y', 'w', 'h'] as const).map((f) => (
              <Num key={f} label={`${{ x: 'X', y: 'Y', w: '너비', h: '높이' }[f]} (그림의 %)`} value={pct(r[f])} min={f === 'w' || f === 'h' ? 2 : 0} max={100} step={0.5}
                onChange={(v) => onChange((q) => ({ ...q, protected: (q.protected ?? []).map((x) => (x.id === r.id ? { ...x, ...clampBox({ ...x, [f]: v / 100 }) } : x)) }), `${r.id}-${f}`)} />
            ))}
          </div>
        </div>
      ))}
    </fieldset>
  )
}

/** The unifying pass (phase 18), on by default: its strength and the run over every panel that
 *  needs it, with its cost before and its progress during. An episode saved with it off, or with
 *  poses held in the pass, says so in one line with the way back to the default. */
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
  const cost = estimateKo(wanted.length, estimate)
  const status = running
    ? (run.cancelling ? '취소하는 중'
      : `${run.targets.length}개 중 ${Math.min(run.done + 1, run.targets.length)}번째${run.at ? `: ${label.get(run.at) ?? '컷'} (#${run.at_source})` : ''}${job?.status === 'running' ? ` · ${Math.round(job.progress * 100)}%` : ''}`)
    : run?.status === 'failed' ? `실패: ${run.error ?? '알 수 없는 오류'} · 그 전에 끝난 컷은 남음`
    : run?.status === 'cancelled' ? `${run.targets.length}개 중 ${run.done}개 뒤 취소됨 · 톤 통일이 나머지를 함`
    : !settings.enabled ? null
    : wanted.length ? `톤 통일할 컷 ${wanted.length}개${edited ? ' (새 설정)' : ''} · ${cost ?? '시간 측정 전'}`
    : inScene.length ? '장면 컷 모두 톤 통일됨' : '그림 있는 장면 컷 없음'
  return (
    <div className="flex flex-col gap-2">
      <span className="text-xs font-medium text-muted-foreground">톤 통일</span>
      {!settings.enabled ? <Nondefault what="톤 통일 꺼짐" fix="켜기" onFix={() => onChange({ enabled: true }, null)} /> : (
        <>
          <Num label={`세기 (${UNIFY_STRENGTH.min}–${UNIFY_STRENGTH.max})`} value={settings.strength} min={UNIFY_STRENGTH.min} max={UNIFY_STRENGTH.max} step={0.05}
            onChange={(v) => onChange({ strength: Math.min(UNIFY_STRENGTH.max, Math.max(UNIFY_STRENGTH.min, Math.round(v * 100) / 100)) }, 'strength')} />
          {settings.retain_pose && <Nondefault what="톤 통일이 포즈를 붙잡음" fix="기본으로" onFix={() => onChange({ retain_pose: false }, null)} />}
          {waiting.length > 0 && (
            <p className="text-xs font-medium break-words text-foreground">
              {waiting.map((pid) => label.get(pid)).join(', ')} 대기: {views[waiting[0]].error}
            </p>
          )}
          <div className="flex items-center gap-2">
            <Button size="sm" variant="secondary" className="text-sm" disabled={busy || running || !wanted.length} onClick={onRun}>
              <Blend />톤 통일
            </Button>
            {running && (
              <Button size="icon" variant="ghost" className="size-7" aria-label="톤 통일 취소" title="톤 통일 취소" onClick={() => onCancel(run.id)}><X /></Button>
            )}
          </div>
        </>
      )}
      {status && <p role="status" className={`text-xs font-medium tabular-nums break-words ${run?.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>{status}</p>}
    </div>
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
  const text = !settings.enabled ? '이 에피소드는 톤 통일 꺼짐'
    : view.error ? `못 함: ${view.error}`
    : !r ? '아직 안 함'
    : !view.current ? '다시 할 것 · 쪽은 톤 통일 전 그림'
    : `톤 통일 · #${r.unified_id} (#${r.pre_unify_id}에서)${r.seconds != null ? ` · ${초(r.seconds)}` : ''}${original ? ' · 쪽은 원래 그림' : ''}`
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">톤 통일</legend>
      <div className="flex items-center gap-2">
        <span className="grid h-16 w-12 shrink-0 place-items-center overflow-hidden rounded-[4px] bg-muted">
          {src != null && <img src={posterUrl(src)} alt={passed && after ? '톤 통일 후' : '톤 통일 전'} className={`size-full object-cover ${mono ? 'grayscale' : ''}`} />}
        </span>
        <p role={view.error && settings.enabled ? 'alert' : undefined}
          className={`min-w-0 flex-auto text-xs tabular-nums break-words ${view.error && settings.enabled ? 'font-medium text-destructive' : view.required && !view.current ? 'font-medium text-foreground' : 'text-muted-foreground'}`}>
          {text}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {passed && (
          <div role="group" aria-label="톤 통일 보기" className="flex h-7 shrink-0 rounded-[6px] bg-muted p-0.5">
            {([false, true] as const).map((v) => (
              <button key={String(v)} type="button" aria-pressed={after === v}
                className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setAfter(v)}>
                {v ? '후' : '전'}
              </button>
            ))}
          </div>
        )}
        <label className="flex items-center gap-1 text-xs font-medium text-muted-foreground" title="쪽과 내보내기에 톤 통일 전 그림을 씀 (통일한 것은 보관)">
          <input type="checkbox" className="size-4 accent-primary" checked={original} disabled={!settings.enabled} onChange={(e) => onOriginal(e.target.checked)} />
          원래 그림 쓰기
        </label>
        {settings.enabled && !original && !view.error && !view.current && (
          <Button size="sm" variant="ghost" className="text-sm" disabled={busy} onClick={onRun}><Blend />이 컷 톤 통일</Button>
        )}
      </div>
    </fieldset>
  )
}

/** Per-panel SeedVR2 (phase 21): off by default (no SeedVR2 load), and the run over every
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
  const cost = estimateKo(wanted.length, estimate)
  const status = running
    ? (run.cancelling ? '취소하는 중'
      : `${run.targets.length}개 중 ${Math.min(run.done + 1, run.targets.length)}번째${run.at ? `: ${label.get(run.at) ?? '컷'}` : ''}${job?.status === 'running' ? ` · ${Math.round(job.progress * 100)}%` : ''}`)
    : run?.status === 'failed' ? `실패: ${run.error ?? '알 수 없는 오류'} · 안 된 컷은 원본 그대로`
    : run?.status === 'cancelled' ? `${run.targets.length}개 중 ${run.done}개 뒤 취소됨 · 업스케일이 나머지를 함`
    : unsaved ? '업스케일이 바뀐 설정을 먼저 저장함'
    : wanted.length ? `업스케일할 컷 ${wanted.length}개 · ${cost ?? '시간 측정 전'}`
    : withArt.some(([pid]) => views[pid].required) ? '필요한 컷 모두 업스케일됨'
    : '업스케일할 컷 없음'
  return (
    <div className="flex flex-col gap-2">
      <Button size="sm" variant={settings.enabled ? 'secondary' : 'ghost'} aria-pressed={settings.enabled} className="self-start text-sm"
        title="틀보다 작은 컷을 말풍선 전에 SeedVR2로 키움" onClick={() => onChange({ enabled: !settings.enabled })}>
        <Maximize2 />컷 업스케일
      </Button>
      {overrides > 0 && <p className="text-xs text-muted-foreground tabular-nums">컷 {overrides}개는 따로 정함</p>}
      {waiting.length > 0 && (
        <p className="text-xs font-medium break-words text-foreground">
          {waiting.map((pid) => label.get(pid)).join(', ')} 대기: {views[waiting[0]].waits}
        </p>
      )}
      {(settings.enabled || overrides > 0 || running || wanted.length > 0) && (
        <div className="flex items-center gap-2">
          <Button size="sm" variant="secondary" className="text-sm" disabled={busy || running || (!unsaved && !wanted.length)} onClick={onRun}>
            <Maximize2 />업스케일
          </Button>
          {running && (
            <Button size="icon" variant="ghost" className="size-7" aria-label="업스케일 취소" title="업스케일 취소" onClick={() => onCancel(run.id)}><X /></Button>
          )}
        </div>
      )}
      <p role="status" className={`text-xs font-medium tabular-nums break-words ${run?.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>{status}</p>
    </div>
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
  const short = view.shortfall ? ` · 2400px 상한 때문에 틀보다 ${Math.round(view.shortfall * 100)}% 작음` : ''
  const target = view.scale == null ? `${tw} × ${th} 그림이 틀을 채움${short}` : `예상 ${tw} × ${th} (×${view.scale})${short}`
  const failed = view.status === 'failed'
  const text = !on ? '꺼짐: 원본을 씀'
    : !view.enabled ? '저장하면 켜짐'
    : view.status === 'skipped_sufficient' ? '필요 없음: 원본이 틀을 채움'
    : view.waits ? `대기: ${view.waits}`
    : failed ? `실패: ${view.error ?? '알 수 없는 오류'} · 쪽은 원본을 씀`
    : done ? `업스케일 · #${view.output_id}${view.output_size ? ` ${view.output_size[0]} × ${view.output_size[1]}` : ''} (#${view.source_id}에서)${view.seconds != null ? ` · ${초(view.seconds)}` : ''}${useSource ? ' · 쪽은 원본' : ''}`
    : view.result ? '다시 할 것 · 쪽은 원본'
    : '아직 안 함'
  const runnable = on && !useSource && view.status !== 'skipped_sufficient' && !done && (!view.waits || !view.enabled)
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">업스케일</legend>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="sr-only">이 컷 업스케일</span>
        <select aria-label="이 컷 업스케일" className={SELECT} value={override === undefined ? '' : override ? 'on' : 'off'}
          onChange={(e) => {
            const panels = { ...settings.panels }
            if (e.target.value === '') delete panels[panelId]
            else panels[panelId] = e.target.value === 'on'
            onChange({ panels })
          }}>
          <option value="">에피소드대로 ({settings.enabled ? '켬' : '끔'})</option>
          <option value="on">켬</option>
          <option value="off">끔</option>
        </select>
      </label>
      <div className="flex items-center gap-2">
        <span className="grid h-16 w-12 shrink-0 place-items-center overflow-hidden rounded-[4px] bg-muted">
          {src != null && <img src={posterUrl(src)} alt={done && after ? '업스케일 후' : '업스케일 전'} className={`size-full object-cover ${mono ? 'grayscale' : ''}`} />}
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
          <div role="group" aria-label="업스케일 보기" className="flex h-7 shrink-0 rounded-[6px] bg-muted p-0.5">
            {([false, true] as const).map((v) => (
              <button key={String(v)} type="button" aria-pressed={after === v}
                className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setAfter(v)}>
                {v ? '후' : '전'}
              </button>
            ))}
          </div>
        )}
        <label className="flex items-center gap-1 text-xs font-medium text-muted-foreground" title="쪽과 내보내기에 원본을 씀 (업스케일한 것은 보관)">
          <input type="checkbox" className="size-4 accent-primary" checked={useSource} disabled={!on}
            onChange={(e) => onChange({ original: e.target.checked ? [...settings.original, panelId] : settings.original.filter((x) => x !== panelId) })} />
          원본 쓰기
        </label>
        {runnable && (
          <Button size="sm" variant="ghost" className="text-sm" disabled={busy} onClick={onRun}><Maximize2 />{unsaved ? '저장하고 업스케일' : '이 컷 업스케일'}</Button>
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
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">좌우 반전</legend>
      <div className="flex items-center gap-2">
        <span className="grid h-16 w-12 shrink-0 place-items-center overflow-hidden rounded-[4px] bg-muted">
          {src != null && <img src={posterUrl(src)} alt={copy != null && after ? '반전' : '그린 대로'} className={`size-full object-cover ${mono ? 'grayscale' : ''}`} />}
        </span>
        <p className="min-w-0 flex-auto text-xs break-words text-muted-foreground">
          {panel.mirror ? '쪽에 반전해서 보임' : '쪽에 그린 대로 보임'} · 글자, 흉터, 가르마, 손잡이도 같이 뒤집힘
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {copy != null && (
          <div role="group" aria-label="반전 보기" className="flex h-7 shrink-0 rounded-[6px] bg-muted p-0.5">
            {([false, true] as const).map((v) => (
              <button key={String(v)} type="button" aria-pressed={after === v}
                className="rounded-[4px] px-2 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setAfter(v)}>
                {v ? '후' : '전'}
              </button>
            ))}
          </div>
        )}
        <label className="flex items-center gap-1 text-xs font-medium text-muted-foreground" title="쪽, 후처리, 내보내기가 반전본을 씀 (원래 그림은 보관)">
          <input type="checkbox" className="size-4 accent-primary" checked={panel.mirror ?? false} disabled={busy} onChange={(e) => onMirror(e.target.checked)} />
          좌우 반전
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
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">장면 {label}</legend>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">장소 (만화 › 장소)</span>
        <select className={SELECT} value={scene.location_id ?? ''} onChange={(e) => onChange({ location_id: e.target.value ? Number(e.target.value) : null }, null)}>
          <option value="">장소 없음</option>
          {locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          {scene.location_id !== null && !loc && <option value={scene.location_id}>지워진 장소 (#{scene.location_id})</option>}
        </select>
      </label>
      {loc && (
        <div className="flex flex-col gap-1.5">
          {loc.references.length > 0 ? (
            <ul aria-label={`${loc.name} 참고 그림`} className="flex flex-wrap gap-1.5">
              {loc.references.map((r) => <li key={r}><img src={posterUrl(r)} alt="" className="size-12 rounded-[6px] bg-muted object-cover" /></li>)}
            </ul>
          ) : <LocationThumb location={loc} className="size-12 rounded-[6px]" />}
          <span className="text-xs font-medium text-muted-foreground">참고 그림은 보기용, 그리기엔 태그만: {loc.tags || '없음'}</span>
        </div>
      )}
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">조명 태그</span>
        <Input value={scene.lighting_tags} placeholder="window light, soft lighting" className="h-8 text-sm" onChange={(e) => onChange({ lighting_tags: e.target.value }, key('lighting'))} />
      </label>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">시간대 태그</span>
        <Input value={scene.time_tags} placeholder="afternoon" className="h-8 text-sm" onChange={(e) => onChange({ time_tags: e.target.value }, key('time'))} />
      </label>
      <p className="text-xs font-medium text-muted-foreground tabular-nums">
        {panels === 0 ? '이 장면의 컷 없음' : `컷 ${panels}개 · 고치면 다시 그려야 함`}
      </p>
      {staging.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <span id={`staging-${scene.id}`} className="text-xs font-medium text-muted-foreground">서는 순서 (오른쪽 → 왼쪽)</span>
          {/* Right to left as on the page: the first entry stands stage right and reads first. */}
          <ol ref={stagingRow} aria-labelledby={`staging-${scene.id}`} className="flex flex-row-reverse flex-wrap items-center gap-1">
            {staging.map((ref, i) => (
              <Fragment key={ref}>
                <li>
                  <button type="button" data-at={i} title="화살표 키로 좌우 이동"
                    aria-label={`${who(ref)}, ${i === 0 ? '맨 오른쪽' : `오른쪽에서 ${i + 1}번째`}`}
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
                    <Button size="icon" variant="ghost" className="size-7" aria-label={`${who(ref)}, ${who(staging[i + 1])} 자리 바꾸기`} title="자리 바꾸기"
                      onClick={() => swap(i)}><ArrowLeftRight /></Button>
                  </li>
                )}
              </Fragment>
            ))}
          </ol>
          <div className="flex items-center gap-2">
            <span className="min-w-0 flex-auto text-xs text-muted-foreground">
              {scene.staging?.length ? '직접 정함' : '말하는 순서대로 (먼저 말한 사람이 오른쪽)'} · 바꾸면 둘 이상 나온 컷은 다시 그려야 함
            </span>
            {!!scene.staging?.length && (
              <Button size="sm" variant="ghost" className="h-7 shrink-0 text-xs" onClick={() => onChange({ staging: [] }, null)}><RotateCcw />말하는 순서로</Button>
            )}
          </div>
        </div>
      )}
      {panels > 0 && <SceneColours c={colour} />}
      <Button size="sm" variant="ghost" className="self-start text-sm" onClick={onDelete}><Trash2 />장면 삭제</Button>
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
    <section aria-label="시트 새로 고침" className="flex flex-col gap-3 rounded-[6px] border p-2">
      <p className="text-xs font-medium">에피소드의 시트 복사본 새로 고침</p>
      {refresh.changes.length === 0 ? (
        <p className="text-xs text-muted-foreground">복사한 뒤 바뀐 시트 없음</p>
      ) : (
        <ul className="space-y-1 text-xs">
          {refresh.changes.map((c) => (
            <li key={`${c.kind}-${c.id}`}>
              {c.kind === 'character' ? '캐릭터' : '장소'} {c.name} <span className="text-muted-foreground">· {c.renders ? '태그나 LoRA 바뀜' : '이름만'}</span>
            </li>
          ))}
        </ul>
      )}
      {refresh.warnings.length > 0 && (
        <ul className="space-y-1 text-xs font-medium text-destructive">{refresh.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
      )}
      {n > 0 && (
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted-foreground">다시 그려야 할 컷 (그때까지 그림은 그대로)</span>
          <ul className="flex flex-wrap gap-1">
            {refresh.affected.map((a) => (
              <li key={a.panel_id}>
                <Button size="sm" variant="ghost" className="h-7 text-xs tabular-nums" onClick={() => onShow(a.panel_id)}>{a.page}쪽 {a.panel}컷</Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex gap-2">
        <Button size="sm" className="text-sm" disabled={busy || refresh.changes.length === 0} onClick={onApply}>
          {n > 0 ? `새로 고침 · 다시 그릴 컷 ${n}개` : '새로 고침'}
        </Button>
        <Button size="sm" variant="ghost" className="text-sm" onClick={onCancel}>취소</Button>
      </div>
    </section>
  )
}

function SfxInspector({ sfx, placement, placementStatus, onChange, onDelete }: {
  sfx: Sfx; placement?: Placement; placementStatus: PagePlacement['status']
  onChange: (patch: Partial<Sfx>, key: string | null) => void; onDelete: () => void
}) {
  const key = (f: string) => `${sfx.id}:${f}`
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">효과음</legend>
      <Placed placement={placement} status={placementStatus} locked={!!sfx.position_locked} written={!!sfx.text.trim()} sound
        onReset={() => onChange({ position_locked: false }, null)} />
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">크기 (대본)</span>
        <select aria-label="효과음 크기" className={SELECT} value={sfx.size ?? 'medium'} onChange={(e) => onChange({ size: e.target.value as SfxSize }, null)}>
          {(Object.keys(SFX_SIZES) as SfxSize[]).map((k) => <option key={k} value={k}>{SFX_SIZES[k]}</option>)}
        </select>
      </label>
      <div className="grid grid-cols-2 gap-2">
        <Input id={`field-${sfx.id}`} aria-label="효과음 글자" value={sfx.text} maxLength={12} placeholder="쾅!" className="h-8 text-sm"
          onChange={(e) => onChange({ text: e.target.value }, key('text'))} />
        <select aria-label="글꼴" className={SELECT} value={sfx.font_id} onChange={(e) => onChange({ font_id: e.target.value as FontId }, null)}>
          {(Object.keys(FONTS) as FontId[]).map((f) => <option key={f} value={f}>{FONTS[f]}</option>)}
        </select>
      </div>
      <div className="grid grid-cols-2 gap-2">
        {([['x', 'X (%)', 0, 100, 0.5], ['y', 'Y (%)', 0, 100, 0.5], ['font_px', '크기 (px)', 24, 400, 1], ['rotation', '회전 (°)', -180, 180, 1]] as const).map(([f, label, min, max, st]) => (
          <Num key={f} label={label} value={f === 'x' || f === 'y' ? pct(sfx[f]) : sfx[f]} min={min} max={max} step={st}
            onChange={(v) => onChange({ [f]: f === 'x' || f === 'y' ? v / 100 : Math.round(v), position_locked: true }, key(f))} />
        ))}
        {(['fill', 'stroke'] as const).map((f) => (
          <label key={f} className="flex min-w-0 flex-col gap-1.5">
            <span className="text-xs font-medium text-muted-foreground">{f === 'fill' ? '채움' : '외곽선'}</span>
            <input type="color" value={sfx[f]} className="h-8 w-full cursor-pointer rounded-lg border border-input bg-background p-0.5"
              onChange={(e) => onChange({ [f]: e.target.value }, key(f))} />
          </label>
        ))}
        <Num label="외곽선 (px)" value={sfx.stroke_px} min={0} max={60} onChange={(v) => onChange({ stroke_px: Math.round(v) }, key('stroke_px'))} />
      </div>
      <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
        <input type="checkbox" className="size-4 accent-primary" checked={sfx.behind_bubbles} onChange={(e) => onChange({ behind_bubbles: e.target.checked }, null)} />
        말풍선 뒤에
      </label>
      <Button size="sm" variant="ghost" className="self-start text-sm" onClick={onDelete}><Trash2 />효과음 삭제</Button>
    </fieldset>
  )
}

import createClient, { type Client } from 'openapi-fetch'
import type { components, paths } from './api/schema'
import { artifactOf } from './jobResult'
import { TURBO_MODEL } from './turbo'

export type Artifact = components['schemas']['Artifact']
export type Job = components['schemas']['Job']
export type Lora = components['schemas']['LoraInfo']
export type LoraPatch = components['schemas']['LoraPatch']
export type LlmInfo = components['schemas']['LlmInfo']
export type Provider = keyof LlmInfo
/** The bar's expansion box: an idea there is what expands (no switch); a blank one sends nothing. */
export type ExpandValue = { idea: string; provider: Provider; model?: string | null }
/** Image tags expand with DeepSeek by default (user, 2026-10-28); video prompts keep Gemini. */
export const EXPAND_EMPTY: ExpandValue = { idea: '', provider: 'deepseek' }
export const VIDEO_EXPAND_EMPTY: ExpandValue = { ...EXPAND_EMPTY, provider: 'gemini' }
/** What an expanded prompt came from: t2i.anima's `origin`, or i2v.wan22's, which has one
 *  variant and no tag fixes. */
export type Origin = {
  idea: string
  idea_en?: string | null
  /** instruction: the idea said what to change ("random outfit"); description: it described a scene */
  kind?: 'instruction' | 'description' | null
  provider: Provider
  model: string
  variant?: number
  locked: string
  fixed?: [string, string][]
  repaired?: [string, string][]
  dropped?: [string, string][]
  rare?: [string, number][]
}
/** An expanded image's requested tags as the tagger saw them (Artifact.adherence): found or
 *  missed in the render, or outside the tagger's vocabulary (not counted). */
export type Adherence = { found: string[]; missed: string[]; outside: string[] }
/** One entry of a request's `loras`; strengths left out take the backend's default (1.0). */
export type LoraRef = { name: string; strength_model?: number; strength_te?: number }
export type SchemaProp = {
  type?: string
  title?: string
  default?: unknown
  minimum?: number
  maximum?: number
  exclusiveMaximum?: number
  multipleOf?: number
  enum?: string[]
  anyOf?: SchemaProp[] // a nullable field: `X | None` in the request model
}
export type RequestSchema = { properties: Record<string, SchemaProp>; required?: string[] }

export const I2V = 'i2v.wan22'
export const T2I = 't2i.anima'
/** MOSS-Image text to image: one pipeline, Base or SFT by its `variant` field. */
export const MOSS = 't2i.moss'
/** What the backend puts before a MOSS prompt with a reference picture (pipelines/t2i_moss.PREFIX). */
export const MOSS_PREFIX = 'Same character and art style as Picture 1.'
export const T2V = 't2v.anima_wan'
/** The bar's modes: one pipeline each; Text to video is the t2v recipe (t2i's fields plus the
 *  video's). Only the `text` ones are in the mode row; the rest start from an image's drawer,
 *  whose buttons carry the same labels. */
export const MODES: { pipeline: string; label: string; text?: boolean }[] = [
  { pipeline: T2I, label: '텍스트→그림', text: true },
  { pipeline: T2V, label: '텍스트→영상', text: true },
  { pipeline: 'i2i.anima', label: '다시 그리기' },
  { pipeline: 'inpaint.anima', label: '부분 다시 그리기' },
  { pipeline: 'detail.face', label: '얼굴 다듬기' },
  { pipeline: I2V, label: '움직이기' },
]
/** A mode's label by its pipeline (the mode's own, as modeOf names it). */
export const modeLabel = (mode: string) => MODES.find((m) => m.pipeline === mode)?.label ?? mode
/** Whether a mode is in the mode row: it needs no image. */
export const isTextMode = (mode: string) => MODES.some((m) => m.pipeline === mode && m.text)

/** MiniMax H3's pipelines. "Animate" with H3 sends fl2va when a last frame is set, i2va otherwise. */
export const H3 = { i2va: 'i2va.h3', fl2va: 'fl2va.h3', t2va: 't2va.h3', ref2va: 'ref2va.h3', recipe: 't2v.anima_h3' } as const
/** The H3 pipelines with a form of their own in the bar (the recipe's is under the image's). */
export const H3_FORMS = new Set<string>([H3.i2va, H3.t2va, H3.ref2va])
/** Which model a mode runs, picked under the mode; a mode opens with the one last used. `values`:
 *  the request fields that make the choice when one pipeline serves several (MOSS's variant);
 *  `model`: the catalogue entry only this choice needs (see missingModels). */
export type Engine = { pipeline: string; label: string; title: string; values?: Record<string, unknown>; model?: string }
export const ENGINES: Record<string, Engine[]> = {
  [T2I]: [
    { pipeline: T2I, label: 'Anima', title: 'Anima 2.9B: 태그, LoRA, 컨트롤' },
    { pipeline: MOSS, label: 'MOSS Base', title: 'MOSS-Image Base: 문장이나 태그, 50스텝', values: { variant: 'base' }, model: 'moss-base-int8' },
    { pipeline: MOSS, label: 'MOSS SFT', title: 'MOSS-Image SFT: 글자와 구도가 더 깔끔함, 50스텝', values: { variant: 'sft' }, model: 'moss-sft-int8' },
  ],
  [I2V]: [
    { pipeline: I2V, label: 'Wan', title: 'Wan2.2: 빠름, 소리 없음' },
    { pipeline: H3.i2va, label: 'H3', title: 'MiniMax H3: 소리 있음, 느림' },
  ],
  [T2V]: [
    { pipeline: T2V, label: 'Anima → Wan', title: 'Anima가 첫 프레임을 그리고 Wan이 움직임' },
    { pipeline: H3.recipe, label: 'Anima → H3', title: 'Anima가 첫 프레임을 그리고 H3가 소리와 함께 움직임' },
    { pipeline: H3.t2va, label: 'H3', title: 'H3가 텍스트만으로, 소리와 함께' },
    { pipeline: H3.ref2va, label: 'H3 · 참조', title: 'H3가 텍스트와 갤러리 그림 9장까지로' },
  ],
}
/** Whether `values` are this engine's: its pipeline, and its `values` when it has any. */
export const isEngine = (e: Engine, pipeline: string, values: Record<string, unknown>) =>
  e.pipeline === pipeline && Object.entries(e.values ?? {}).every(([k, v]) => values[k] === v)
/** The bar mode a pipeline belongs to. */
export const modeOf = (pipeline: string) =>
  Object.entries(ENGINES).find(([, es]) => es.some((e) => e.pipeline === pipeline))?.[0] ?? (pipeline === H3.fl2va ? I2V : pipeline)
/** One entry of an H3 request's `loras` (H3LoraRef). */
export type H3LoraRef = { name: string; strength?: number }
/** H3Request.loras and Ref2VARequest.references max_length. */
export const MAX_H3_LORAS = 4
export const MAX_REFERENCES = 9

/** One entry of an i2v request's `loras`: a high/low pair (or a file for both) under any of its
 *  file names. */
export type WanLoraRef = { name: string; strength_high?: number; strength_low?: number }
/** The i2v request's `loras` limit (I2VRequest.loras max_length). */
export const MAX_WAN_LORAS = 4
/** video.retime `mode`. */
export const HOLDS = ['twos', 'threes', 'auto'] as const

/** One entry of a request's `controls`; a strength left out takes the type's default. */
export type Control = { type: 'pose' | 'depth' | 'any'; map: number; strength?: number; start?: number; end?: number }
/** The backend's defaults (anima_base.CONTROL_STRENGTH): pose is weak, so it starts higher. */
export const CONTROL_STRENGTH: Record<Control['type'], number> = { pose: 1.5, depth: 1, any: 1 }
/** The request's `controls` limit (AnimaRequest.controls max_length). */
export const MAX_CONTROLS = 3
/** The control a map feeds, from its artifact's request: a pose, a depth map, or `any` for a
 *  greyscale extraction or a sketch. */
export const controlType = (request: Record<string, unknown>): Control['type'] =>
  request.type === 'pose' ? 'pose' : request.type === 'depth' ? 'depth' : 'any'

/** A 422's detail list (or any other detail) as one line. */
export function errorText(detail: unknown): string {
  if (!Array.isArray(detail)) return String(detail ?? '요청 실패')
  return detail.map((d: { loc?: unknown[]; msg?: string }) => {
    const at = d.loc?.at(-1)
    const msg = String(d.msg).replace(/^Value error, /, '') // pydantic's prefix on a validator's own message
    return at ? `${at}: ${msg}` : msg // a check over the whole request names no field
  }).join(' · ')
}

/** Submit a job and wait for the artifact it makes (a mask, a control map). */
export async function runJob(pipeline: string, request: Record<string, unknown>): Promise<number> {
  return awaitJob(async () => {
    const { data, error } = await api.POST('/jobs', { body: { pipeline, request } })
    if (error || !data?.id) throw new Error(errorText((error as { detail?: unknown })?.detail))
    return data.id
  })
}
/** Submit a job some other way (`submit` returns its id) and wait for the artifact it makes. */
export async function awaitJob(submit: () => Promise<number>): Promise<number> {
  const created = new Map<number, number>() // job id -> artifact id; an event can beat the POST's response
  const off = onEvent((e) => { if (e.type === 'artifact.created' && !created.has(e.job_id)) created.set(e.job_id, e.id) })
  try {
    const job = await submit()
    return await artifactOf({
      fromEvent: () => created.get(job),
      status: async () => (await api.GET('/jobs/{id}', { params: { path: { id: job } } })).data,
      artifacts: async () =>
        ((await api.GET('/jobs/{id}/artifacts', { params: { path: { id: job } } })).data ?? []).map((a) => a.id!),
      sleep: () => new Promise((r) => setTimeout(r, 150)),
    })
  } finally {
    off()
  }
}
export type Uploaded = components['schemas']['Uploaded']

/** POST /uploads. Multipart, so plain fetch; the backend's message comes back as the error. */
export async function uploadFile(file: Blob, name: string, kind: 'image' | 'mask' | 'control' | 'video' | 'rgba' | 'red-mask', parent?: number): Promise<Uploaded> {
  const form = new FormData()
  form.append('file', file, name)
  form.append('kind', kind)
  if (parent !== undefined) form.append('parent', String(parent))
  const r = await fetch(`${baseUrl}/uploads`, { method: 'POST', body: form })
  const body = await r.json()
  if (!r.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'upload failed')
  return body as Uploaded
}

export type ServerEvent =
  | { type: 'job.updated'; id: number; pipeline: string; status: string; progress: number }
  | { type: 'artifact.created'; id: number; job_id: number }
  // An image tagged on demand (its tags endpoint, outside any job): its tags and adherence are in
  | { type: 'artifact.tagged'; id: number }
  // Local, not from the server: the socket (re)opened, so anything sent while it was down is lost
  // and subscribers must re-read the state they care about.
  | { type: 'resync' }

export let baseUrl = ''
export let api: Client<paths>
const listeners = new Set<(e: ServerEvent) => void>()

/** In the Tauri app the shell owns the backend and can start it again; a browser session runs
 *  it from a terminal. */
export const inTauri = '__TAURI_INTERNALS__' in window
/** Which start of the backend this page talks to (Tauri only). */
let generation: number | undefined

/** In Tauri the shell spawned the backend and knows its port; in a browser, VITE_API_URL.
 *  `after`: wait for a backend started later than that generation. */
export async function resolveBaseUrl(after?: number): Promise<string> {
  if (inTauri) {
    const { invoke } = await import('@tauri-apps/api/core')
    const r = await invoke<{ url: string; generation: number }>('backend_url', { after: after ?? null })
    generation = r.generation
    return r.url
  }
  return import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8765'
}

/** POST /restart, then (Tauri) wait for the shell's new backend and reload onto it. A settings
 *  change applies this way. */
export async function restartBackend(): Promise<void> {
  const { error } = await api.POST('/restart')
  if (error) throw new Error(errorText((error as { detail?: unknown }).detail))
  if (!inTauri) return
  await resolveBaseUrl(generation)
  location.reload()
}

export type Setting = components['schemas']['SettingInfo']
export type ModelInfo = components['schemas']['ModelInfo']
export type ArtifactTag = components['schemas']['ArtifactTag']

/** The models screen, and the bar's missing-model check. */
export const modelsQuery = {
  queryKey: ['models'],
  queryFn: async () => (await api.GET('/models')).data!,
}

/** Pipeline -> the title of a model it cannot run without that is missing. A model only one engine
 *  choice needs (an `Engine.model`) is keyed by its own name instead, so it blocks that choice
 *  alone (MOSS SFT missing leaves MOSS Base runnable). */
export function missingModels(models: ModelInfo[]): Record<string, string> {
  // Turbo's LoRA is a model of its own too: no pipeline needs it, the image bar's Turbo does.
  const own = new Set([...Object.values(ENGINES).flat().map((e) => e.model), TURBO_MODEL])
  const out: Record<string, string> = {}
  for (const m of models) {
    if (m.present) continue
    if (own.has(m.name) || m.name.startsWith('freefield-')) out[m.name] = m.title
    for (const p of m.pipelines) {
      if (p === 'freefield.create-image' && ['moss-configs', 'freefield-qwen3.5_9b_flux3_prompt_upsampler_w4a8'].includes(m.name)) {
        out[p + '.expand'] ??= m.title
      } else if (!own.has(m.name) || p.startsWith('freefield.')) out[p] ??= m.title
    }
  }
  return out
}
/** The title of a missing model this engine choice needs. */
export const engineMissing = (e: Engine, missing: Record<string, string>) =>
  missing[e.pipeline] ?? (e.model ? missing[e.model] : undefined)

/** One client and one event socket for the whole app; the socket reconnects until the page goes. */
export function connect(url: string) {
  baseUrl = url
  api = createClient<paths>({ baseUrl: url })
  const open = () => {
    const ws = new WebSocket(`${url.replace(/^http/, 'ws')}/events`)
    ws.onopen = () => listeners.forEach((fn) => fn({ type: 'resync' }))
    ws.onmessage = (m) => listeners.forEach((fn) => fn(JSON.parse(m.data)))
    ws.onclose = () => setTimeout(open, 1000)
  }
  open()
}

/** Subscribe to server events; returns the unsubscribe function (fits useEffect). */
export function onEvent(fn: (e: ServerEvent) => void) {
  listeners.add(fn)
  return () => void listeners.delete(fn)
}

export const fileUrl = (id: number) => `${baseUrl}/artifacts/${id}/file`
/** A still for tiles and thumbnails: a video's first frame, an image itself. */
export const posterUrl = (id: number) => `${baseUrl}/artifacts/${id}/poster`
/** What the queue measured on a video artifact (request_json `video`). */
export type VideoInfo = { fps: number; duration: number; audio: boolean }

/** Shared by the bar, the LoRA screen and the drawer; PATCH invalidates it. */
export const lorasQuery = {
  queryKey: ['loras'],
  queryFn: async () => (await api.GET('/loras')).data!,
}

/** Which expansion providers are ready; re-read when the bar's provider select opens. */
export const llmQuery = {
  queryKey: ['llm'],
  queryFn: async () => (await api.GET('/llm')).data!,
}

export const patchLora =(name: string, body: LoraPatch) =>
  api.PATCH('/loras/{name}', { params: { path: { name } }, body })

/** The request's `loras` limit (T2IAnimaRequest.loras max_length). */
export const MAX_LORAS = 8

export type Character = components['schemas']['CharacterInfo']
/** A sheet's LoRAs per family, as POST /characters takes them. */
export type CharacterLoras = { anima?: LoraRef[]; wan?: WanLoraRef[]; h3?: H3LoraRef[] }
/** A result's `cast`: the characters it was made with, as they were then. */
export type CastMember = { id: number; name: string; tags?: string }
/** A request's `characters` limit (pipelines/cast.MAX_CHARACTERS). */
export const MAX_CHARACTERS = 3

/** Shared by the Characters screen, the chips and the drawer; every write invalidates it. */
export const charactersQuery = {
  queryKey: ['characters'],
  queryFn: async () => (await api.GET('/characters')).data!,
}

export type Location = components['schemas']['LocationInfo']
/** Shared by the Locations screen and the scene inspector; every write invalidates it. */
export const locationsQuery = {
  queryKey: ['locations'],
  queryFn: async () => (await api.GET('/locations')).data!,
}
/** The comic pose library (phase 16), by entry id. */
export const posesQuery = {
  queryKey: ['comic-poses'],
  queryFn: async () => (await api.GET('/comic-poses')).data!,
}

/** Selectable files, favourites first, then by name. */
export const pickable = (loras: Lora[]) =>
  loras.filter((l) => l.selectable).sort((a, b) => Number(b.favourite) - Number(a.favourite) || a.name.localeCompare(b.name))

/** "yuni_dropout_0519-000016.safetensors" -> "yuni_dropout_0519-000016" */
export const loraLabel = (name: string) => name.replace(/\.safetensors$/, '').split('/').at(-1)!

/** What a Wan file is among `all`: a pair's two halves are one chip (`key`), named by either
 *  file; a file for one expert has that strength only. */
export function wanKind(l: Lora, all: Lora[]): { key: string; label: string; high: boolean; low: boolean; badge: string } {
  const partner = l.pair ? all.find((o) => o.pair === l.pair && o.expert !== l.expert && o.family === 'wan') : undefined
  if (partner) return { key: l.pair!, label: loraLabel(l.pair!).replace('*', 'high/low'), high: true, low: true, badge: '쌍' }
  if (l.expert) return { key: l.name, label: loraLabel(l.name), high: l.expert === 'high', low: l.expert === 'low', badge: l.expert === 'high' ? '고노이즈만' : '저노이즈만' }
  return { key: l.name, label: loraLabel(l.name), high: true, low: true, badge: '둘 다' }
}

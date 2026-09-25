import createClient, { type Client } from 'openapi-fetch'
import type { components, paths } from './api/schema'
import { artifactOf } from './jobResult'

export type Artifact = components['schemas']['Artifact']
export type Job = components['schemas']['Job']
export type Lora = components['schemas']['LoraInfo']
export type LoraPatch = components['schemas']['LoraPatch']
export type LlmInfo = components['schemas']['LlmInfo']
export type Provider = keyof LlmInfo
/** The bar's Expand state. `on` is the switch; it stays in the bar and is never sent. */
export type ExpandValue = { on: boolean; idea: string; provider: Provider; model?: string | null }
export const EXPAND_OFF: ExpandValue = { on: false, idea: '', provider: 'gemini' }
/** What an expanded image's prompt came from (t2i.anima `origin`). */
export type Origin = {
  idea: string
  idea_en?: string | null
  provider: Provider
  model: string
  variant: number
  locked: string
  fixed: [string, string][]
  dropped: [string, string][]
}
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

/** The bar's modes: one Anima pipeline each. */
export const MODES = [
  { pipeline: 't2i.anima', label: 'Text' },
  { pipeline: 'i2i.anima', label: 'Image' },
  { pipeline: 'inpaint.anima', label: 'Inpaint' },
  { pipeline: 'detail.face', label: 'Faces' },
] as const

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
  if (!Array.isArray(detail)) return String(detail ?? 'request failed')
  return detail.map((d: { loc?: unknown[]; msg?: string }) => `${d.loc?.at(-1) ?? ''}: ${d.msg}`).join(' · ')
}

/** Submit a job and wait for the artifact it makes (a mask, a control map). */
export async function runJob(pipeline: string, request: Record<string, unknown>): Promise<number> {
  const created = new Map<number, number>() // job id -> artifact id; an event can beat the POST's response
  const off = onEvent((e) => { if (e.type === 'artifact.created' && !created.has(e.job_id)) created.set(e.job_id, e.id) })
  try {
    const { data, error } = await api.POST('/jobs', { body: { pipeline, request } })
    if (error || !data?.id) throw new Error(errorText((error as { detail?: unknown })?.detail))
    const job = data.id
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
export async function uploadFile(file: Blob, name: string, kind: 'image' | 'mask' | 'control' | 'video', parent?: number): Promise<Uploaded> {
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
  // Local, not from the server: the socket (re)opened, so anything sent while it was down is lost
  // and subscribers must re-read the state they care about.
  | { type: 'resync' }

export let baseUrl = ''
export let api: Client<paths>
const listeners = new Set<(e: ServerEvent) => void>()

/** In Tauri the shell spawned the backend and knows its port; in a browser, VITE_API_URL. */
export async function resolveBaseUrl(): Promise<string> {
  if ('__TAURI_INTERNALS__' in window) {
    const { invoke } = await import('@tauri-apps/api/core')
    return invoke<string>('backend_url')
  }
  return import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8765'
}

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

/** Selectable files, favourites first, then by name. */
export const pickable = (loras: Lora[]) =>
  loras.filter((l) => l.selectable).sort((a, b) => Number(b.favourite) - Number(a.favourite) || a.name.localeCompare(b.name))

/** "yuni_dropout_0519-000016.safetensors" -> "yuni_dropout_0519-000016" */
export const loraLabel = (name: string) => name.replace(/\.safetensors$/, '').split('/').at(-1)!

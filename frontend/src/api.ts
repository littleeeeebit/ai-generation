import createClient, { type Client } from 'openapi-fetch'
import type { components, paths } from './api/schema'

export type Artifact = components['schemas']['Artifact']
export type Job = components['schemas']['Job']
export type SchemaProp = {
  type?: string
  title?: string
  default?: unknown
  minimum?: number
  maximum?: number
  exclusiveMaximum?: number
  multipleOf?: number
  enum?: string[]
}
export type RequestSchema = { properties: Record<string, SchemaProp>; required?: string[] }

export type ServerEvent =
  | { type: 'job.updated'; id: number; status: string; progress: number }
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

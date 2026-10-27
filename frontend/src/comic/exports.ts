import { api, baseUrl, errorText } from '../api'
import type { components } from '../api/schema'

export type Format = components['schemas']['ExportIn']['format']
export type Status = components['schemas']['ExportStatus']

export const FORMATS: { id: Format; label: string; what: string }[] = [
  { id: 'png', label: 'PNG', what: 'one 1702 × 2400 PNG per page' },
  { id: 'pdf', label: 'PDF', what: 'pages in order at 300 DPI, marked right to left' },
  { id: 'cbz', label: 'CBZ', what: 'numbered PNGs with ComicInfo (right-to-left manga)' },
  { id: 'layered', label: 'Layered', what: 'page JSON and SVG, every image layer and the fonts: re-opens as an episode' },
]
export const FORMAT_LABEL: Record<string, string> = Object.fromEntries(FORMATS.map((f) => [f.id, f.label]))
const POLL_MS = 400 // how often a running export is read

/** An export refusal's detail as a sentence; an attention refusal carries its flags apart. */
export function failure(detail: unknown): { text: string; attention?: string[] } {
  const d = detail as { message?: string; attention?: unknown } | null | undefined
  if (d && typeof d === 'object' && !Array.isArray(d) && Array.isArray(d.attention)) {
    return { text: `${d.message ?? 'needs attention'}: ${d.attention.join('; ')}`, attention: d.attention as string[] }
  }
  return { text: errorText(detail) }
}

export const size = (n: number) =>
  n >= 1024 ** 3 ? `${(n / 1024 ** 3).toFixed(1)} GB` : n >= 1024 ** 2 ? `${(n / 1024 ** 2).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`

/** Save each file of a ready export to the user's downloads, one after another. */
export async function downloadFiles(st: Status) {
  for (const f of st.files) {
    const r = await fetch(`${baseUrl}${f.download_url}`)
    if (!r.ok) throw new Error(`${f.name ?? 'the file'}: download failed (${r.status}). The export is kept.`)
    const url = URL.createObjectURL(await r.blob())
    const a = document.createElement('a')
    a.href = url
    a.download = f.name ?? 'export'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}

/** Start an export and wait for it to end; `onStart` gets its id (to cancel it). Throws with the
 * reason it was refused, cancelled or failed. */
export async function runExport(id: string, body: components['schemas']['ExportIn'], onStart?: (exportId: string) => void): Promise<Status> {
  const { data, error } = await api.POST('/comics/{id}/exports', { params: { path: { id } }, body })
  if (error || !data) throw new Error(failure((error as { detail?: unknown } | undefined)?.detail).text)
  onStart?.(data.export_id)
  for (;;) {
    const { data: st, error: e } = await api.GET('/comics/{id}/exports/{export_id}', { params: { path: { id, export_id: data.export_id } } })
    if (e || !st) throw new Error(errorText((e as { detail?: unknown } | undefined)?.detail))
    if (st.status === 'ready') return st
    if (st.status !== 'running') throw new Error(st.status === 'cancelled' ? 'Export cancelled; nothing was kept.' : `Export failed: ${st.error}`)
    await new Promise((done) => setTimeout(done, POLL_MS))
  }
}

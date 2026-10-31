import { api, baseUrl, errorText } from '../api'
import type { components } from '../api/schema'

export type Format = components['schemas']['ExportIn']['format']
export type Status = components['schemas']['ExportStatus']

export const FORMATS: { id: Format; label: string; what: string }[] = [
  { id: 'png', label: 'PNG', what: '쪽마다 1702 × 2400 PNG 한 장' },
  { id: 'pdf', label: 'PDF', what: '쪽 순서대로 300 DPI, 오른쪽에서 왼쪽으로 읽기' },
  { id: 'cbz', label: 'CBZ', what: '번호 붙은 PNG와 ComicInfo (오른쪽에서 왼쪽 만화)' },
  { id: 'layered', label: '레이어', what: '쪽 JSON과 SVG, 그림 레이어 전부와 글꼴: 에피소드로 다시 열림' },
]
export const FORMAT_LABEL: Record<string, string> = Object.fromEntries(FORMATS.map((f) => [f.id, f.label]))
const POLL_MS = 400 // how often a running export is read

/** An export refusal's detail as a sentence; an attention refusal carries its flags apart. */
export function failure(detail: unknown): { text: string; attention?: string[] } {
  const d = detail as { message?: string; attention?: unknown } | null | undefined
  if (d && typeof d === 'object' && !Array.isArray(d) && Array.isArray(d.attention)) {
    return { text: `${d.message ?? '확인 필요'}: ${d.attention.join('; ')}`, attention: d.attention as string[] }
  }
  return { text: errorText(detail) }
}

export const size = (n: number) =>
  n >= 1024 ** 3 ? `${(n / 1024 ** 3).toFixed(1)} GB` : n >= 1024 ** 2 ? `${(n / 1024 ** 2).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`

/** Save each file of a ready export to the user's downloads, one after another. */
export async function downloadFiles(st: Status) {
  for (const f of st.files) {
    const r = await fetch(`${baseUrl}${f.download_url}`)
    if (!r.ok) throw new Error(`${f.name ?? '파일'}: 내려받기 실패 (${r.status}). 내보낸 것은 남아 있음.`)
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
    if (st.status !== 'running') throw new Error(st.status === 'cancelled' ? '내보내기 취소됨. 남은 것 없음.' : `내보내기 실패: ${st.error}`)
    await new Promise((done) => setTimeout(done, POLL_MS))
  }
}

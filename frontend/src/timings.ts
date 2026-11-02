/** A finished job's timings as the backend stores them (studio.engine.timing.Recorder.summary). */
export type Timings = {
  phases: Record<string, number>
  steps: number
  total: number
  other: number
  peak_vram_gib: number | null
  notes?: string[] // what ran differently than asked (a cache or CFG tail off, a size lowered)
}

export const secs = (s: number) => `${s.toFixed(1)}초`

// The backend's phase names (Recorder.phase calls); one it adds later shows as it is.
const PHASE: Record<string, string> = {
  'model load': '모델 불러오기', 'model move': '모델 옮기기', 'LoRA merge': 'LoRA 합치기', 'text encode': '텍스트 인코딩',
  'VAE encode': 'VAE 인코딩', sampling: '샘플링', 'VAE decode': 'VAE 디코딩', detailer: '얼굴 다듬기', tagging: '태깅',
  upscale: '업스케일', 'reference encode': '참고 그림 인코딩',
}

/** One line per phase in the order they first ran, sampling with its steps and s/step, then the
 *  time in no phase and the peak VRAM. */
export function timingLines(t: Timings): string[] {
  const lines = Object.entries(t.phases).map(([name, s]) => {
    const label = PHASE[name] ?? name
    return name === 'sampling' && t.steps > 0 ? `${label} ${secs(s)} · ${t.steps} × ${(s / t.steps).toFixed(3)}초/스텝` : `${label} ${secs(s)}`
  })
  if (t.other >= 0.05) lines.push(`기타 ${secs(t.other)}`)
  if (t.peak_vram_gib != null) lines.push(`최대 VRAM ${t.peak_vram_gib.toFixed(2)} GiB`)
  lines.push(...(t.notes ?? []))
  return lines
}

/** A finished job's timings as the backend stores them (studio.engine.timing.Recorder.summary). */
export type Timings = {
  phases: Record<string, number>
  steps: number
  total: number
  other: number
  peak_vram_gib: number | null
}

const secs = (s: number) => `${s.toFixed(1)} s`

/** One line per phase in the order they first ran, sampling with its steps and s/step, then the
 *  time in no phase and the peak VRAM. */
export function timingLines(t: Timings): string[] {
  const lines = Object.entries(t.phases).map(([name, s]) =>
    name === 'sampling' && t.steps > 0 ? `sampling ${secs(s)} · ${t.steps} × ${(s / t.steps).toFixed(3)} s/step` : `${name} ${secs(s)}`,
  )
  if (t.other >= 0.05) lines.push(`other ${secs(t.other)}`)
  if (t.peak_vram_gib != null) lines.push(`peak VRAM ${t.peak_vram_gib.toFixed(2)} GiB`)
  return lines
}

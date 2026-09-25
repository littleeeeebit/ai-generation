export type JobState = { status: string; progress: number; error?: string | null; pipeline?: string }

// done and cancelled remove the chip, so they need no rank.
const RANK: Record<string, number> = { queued: 0, running: 1, failed: 2 }

/**
 * Apply one observation of a tracked job — a socket event or a GET response.
 *
 * A job's state only moves forward on the server, so an observation ranking below what the chip
 * already shows is stale (a slow refresh answered after a newer event) and is dropped. Progress
 * never moves backwards either. Untracked ids are ignored; the queue adds a job before advancing it.
 */
export function advance(jobs: Map<number, JobState>, id: number, seen: JobState): Map<number, JobState> {
  const current = jobs.get(id)
  if (!current) return jobs
  const next = new Map(jobs)
  if (seen.status === 'done' || seen.status === 'cancelled') {
    next.delete(id)
    return next
  }
  if ((RANK[seen.status] ?? 0) < (RANK[current.status] ?? 0)) return jobs
  next.set(id, {
    ...current,
    status: seen.status,
    progress: Math.max(seen.progress, current.progress),
    error: seen.error ?? current.error,
  })
  return next
}

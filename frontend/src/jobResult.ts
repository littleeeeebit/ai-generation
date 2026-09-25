/** How to read one job's state; injected so the wait is testable without a server. */
export type JobSource = {
  /** The artifact id an artifact.created event reported for this job, if one arrived. */
  fromEvent: () => number | undefined
  status: () => Promise<{ status?: string; error?: string | null } | undefined>
  /** The job's artifacts, read back from the server (GET /jobs/{id}/artifacts). */
  artifacts: () => Promise<number[]>
  sleep: () => Promise<void>
}

/**
 * The artifact a job made. The event is the fast path; a job that is done without one (the
 * socket was down when it was sent) is read back from the server, so a lost event cannot leave
 * the caller waiting forever.
 */
export async function artifactOf(job: JobSource): Promise<number> {
  for (;;) {
    const id = job.fromEvent()
    if (id !== undefined) return id
    const now = await job.status()
    if (now?.status === 'failed' || now?.status === 'cancelled') throw new Error(now.error ?? `job ${now.status}`)
    if (now?.status === 'done') {
      const [first] = await job.artifacts()
      if (first === undefined) throw new Error('the job finished without a result')
      return first
    }
    await job.sleep()
  }
}

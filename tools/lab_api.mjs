// The lab browser check's API reads. Under H3 the host drops below 1 GiB of free RAM and the
// backend's event loop can miss a request; as in tools/lab.py, an unanswered request from a live
// backend is no answer rather than a failure. A rejected fetch (no HTTP response at all) is retried
// every second for up to `budgetMs` (the lab's default 120 s stall window) and each miss recorded;
// any HTTP response, error statuses included, is returned as before.
export function apiReader(base, misses, { budgetMs = 120_000, fetchImpl = fetch, sleep = (ms) => new Promise((r) => setTimeout(r, ms)), now = Date.now } = {}) {
  return async (path) => {
    const start = now()
    for (;;) {
      try {
        return await (await fetchImpl(`${base}${path}`)).json()
      } catch (e) {
        if (!(e instanceof TypeError) || now() - start >= budgetMs) throw e
        misses.push({ path, t: now(), error: String(e) })
        await sleep(1000)
      }
    }
  }
}

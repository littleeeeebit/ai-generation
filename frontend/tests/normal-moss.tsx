// Real normal-backend editor, restricted to the episode this verification created.
import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { connect, resolveBaseUrl } from '../src/api'
import { EpisodeEditor } from '../src/comic/EpisodeEditor'
import '../src/index.css'

export async function mount(id: string, browserBackend?: string) {
  if (!/^[\da-f-]{36}$/.test(id)) throw new Error('An agent-created episode UUID is required')
  const backend = browserBackend ?? await resolveBaseUrl()
  const rawFetch = window.fetch.bind(window)
  const jobs = new Set<number>(), artifacts = new Set<number>()
  const evidence = { backend, id, calls: [] as { method: string; path: string; status: number }[], blocked: [] as string[] }
  Object.assign(window, { normalMossEvidence: evidence })
  window.fetch = async (input, init) => {
    const url = new URL(input instanceof Request ? input.url : String(input), location.href)
    const method = init?.method ?? (input instanceof Request ? input.method : 'GET')
    const job = /^\/jobs\/(\d+)$/.exec(url.pathname)
    const art = /^\/artifacts\/(\d+)\/(appearance|file|poster)$/.exec(url.pathname)
    const allowed = url.origin === backend && (
      url.pathname === `/comics/${id}` || url.pathname.startsWith(`/comics/${id}/`)
      || ['/comic-dependencies', '/models', '/llm', '/health'].includes(url.pathname)
      || (url.pathname === '/characters' && method === 'POST')
      || (job && jobs.has(Number(job[1]))) || (art && artifacts.has(Number(art[1])))
    )
    if (!allowed) { evidence.blocked.push(`${method} ${url.pathname}`); throw new Error('Outside this verification episode') }
    const response = await rawFetch(input, init)
    evidence.calls.push({ method, path: url.pathname, status: response.status })
    if (response.ok && (url.pathname === `/comics/${id}` || url.pathname.startsWith(`/comics/${id}/cast`))) {
      const ep = await response.clone().json()
      for (const slot of ep.cast ?? []) for (const c of [...slot.candidates, ...slot.redraws]) {
        jobs.add(c.job_id)
        if (c.artifact_id != null) artifacts.add(c.artifact_id)
      }
    }
    return response
  }
  const ready = await (await fetch(`${backend}/comic-dependencies`)).json()
  if (!ready.models_directory.endsWith('ai-generation\\models')) throw new Error('This is not the normal model directory')
  connect(backend)
  const client = new QueryClient({ defaultOptions: { queries: { enabled: false, retry: false } } })
  for (const key of ['loras', 'characters', 'locations', 'comic-poses']) client.setQueryData([key], [])
  function View() {
    const [generation, setGeneration] = useState(0)
    return <QueryClientProvider client={client}>
      <div className="h-screen overflow-y-auto bg-background text-foreground">
        <header className="flex flex-wrap gap-3 border-b p-3 text-xs">
          <span>Agent-owned normal-app verification</span><span>{ready.models_directory}</span>
          <button onClick={() => setGeneration((g) => g + 1)}>Reopen verification episode</button>
        </header>
        <EpisodeEditor key={generation} id={id} onBack={() => setGeneration((g) => g + 1)} />
      </div>
    </QueryClientProvider>
  }
  createRoot(document.getElementById('root')!).render(<View />)
}

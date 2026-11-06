// Browser-only harness: the production cast component against synthetic API responses.
import { StrictMode, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { CastPanel } from '../src/comic/CastPanel'
import { api, connect, resolveBaseUrl } from '../src/api'
import '../src/index.css'
import type { Episode } from '../src/comic/EpisodeEditor'

export async function mount(initial: Episode) {
  connect(await resolveBaseUrl())
  const client = new QueryClient()
  function Harness() {
    const [episode, setEpisode] = useState(initial)
    const [shown, setShown] = useState(true)
    return <QueryClientProvider client={client}>
      <button onClick={() => setShown(false)}>Leave cast</button>
      <button onClick={async () => {
        const result = await api.GET('/comics/{id}', { params: { path: { id: initial.id } } })
        if (result.data) { setEpisode(result.data); setShown(true) }
      }}>Reopen cast</button>
      {shown && <CastPanel episode={episode} onServer={setEpisode} onReload={async () => {}} beforeAction={async (revision) => revision}
        baselines={{ male: '', female: '' }} onBaseline={() => {}} />}
    </QueryClientProvider>
  }
  createRoot(document.getElementById('root')!).render(<StrictMode><Harness /></StrictMode>)
}

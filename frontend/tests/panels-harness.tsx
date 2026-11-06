// Browser-only harness: the production side-panel screens against synthetic API responses.
import { StrictMode, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { connect, resolveBaseUrl } from '../src/api'
import { Characters } from '../src/Characters'
import { Locations } from '../src/comic/Locations'
import { SidePanel } from '../src/SidePanel'
import '../src/index.css'

export async function mount(screen: 'bare' | 'characters' | 'locations') {
  connect(await resolveBaseUrl())
  /** A bare panel over background buttons, opened from `opener`. */
  function Bare() {
    const [open, setOpen] = useState(false)
    return <div className="flex h-full">
      <div className="flex-1 space-y-2 p-4">
        <button>behind 1</button>
        <button onClick={() => setOpen(true)}>opener</button>
        <button>behind 2</button>
      </div>
      {open && <SidePanel title="bare" onClose={() => setOpen(false)}>
        <input aria-label="first field" />
        <button disabled>skipped</button>
        <button>middle</button>
        <textarea aria-label="last field" />
      </SidePanel>}
    </div>
  }
  const client = new QueryClient()
  const Screen = { bare: Bare, characters: Characters, locations: Locations }[screen]
  createRoot(document.getElementById('root')!).render(
    <StrictMode><QueryClientProvider client={client}><Screen /></QueryClientProvider></StrictMode>)
}

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, Copy } from 'lucide-react'
import { useState } from 'react'
import { api, errorText, modelsQuery, type ModelInfo } from './api'
import { Button } from './components/ui/button'

const FAMILIES: [string, string][] = [
  ['image', 'Image'], ['control', 'Control'], ['video', 'Video'], ['upscale', 'Upscale'], ['llm', 'Prompt expansion'],
]
const RESIDENCY: Record<string, string> = { gpu: 'on GPU', ram: 'in RAM', disk: 'not loaded' }

const gb = (bytes: number) => (bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1024 ** 2))} MB`)

/** Every model the program uses: present or not, where, how big, and what is loaded now. */
export function Models() {
  const { data: models = [] } = useQuery({ ...modelsQuery, refetchInterval: 5000 })
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  async function unload(name: string) {
    setError(null)
    const { error: err } = await api.POST('/models/{name}/unload', { params: { path: { name } } })
    if (err) setError(`${name}: ${errorText((err as { detail?: unknown }).detail)}`)
    qc.invalidateQueries({ queryKey: modelsQuery.queryKey })
  }
  const inPlace = models.filter((m) => m.location === 'comfyui')
  return (
    <div className="h-full overflow-y-auto px-4 pb-8">
      <div className="mx-auto max-w-[960px] space-y-6">
        {inPlace.length > 0 && (
          <p className="text-sm text-muted-foreground">
            {inPlace.length} {inPlace.length === 1 ? 'model is' : 'models are'} still read in place from ComfyUI's folder
            ({gb(inPlace.reduce((n, m) => n + m.size, 0))}); they move into the data dir once ComfyUI is retired.
          </p>
        )}
        {error && <p role="alert" className="text-xs font-medium text-destructive">{error}</p>}
        {FAMILIES.map(([family, label]) => {
          const rows = models.filter((m) => m.family === family)
          return rows.length > 0 && (
            <section key={family} className="space-y-2">
              <h2 className="text-xs font-medium text-muted-foreground">{label}</h2>
              <ul className="divide-y rounded-[10px] border bg-card">
                {rows.map((m) => <Row key={m.name} model={m} onUnload={() => void unload(m.resident!)} />)}
              </ul>
            </section>
          )
        })}
      </div>
    </div>
  )
}

function Row({ model: m, onUnload }: { model: ModelInfo; onUnload: () => void }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    await navigator.clipboard.writeText(m.fetch!)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }
  const loaded = m.residency === 'gpu' || m.residency === 'ram'
  return (
    <li className="space-y-2 p-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span
          aria-hidden
          className={`size-2 shrink-0 rounded-full ${m.present ? (loaded ? 'bg-primary' : 'bg-muted-foreground') : 'bg-destructive'}`}
        />
        <h3 className="min-w-0 text-sm font-medium break-words">{m.title}</h3>
        <span className="text-xs font-medium text-muted-foreground tabular-nums">
          {m.present ? (m.size > 0 ? gb(m.size) : 'installed') : 'missing'}
        </span>
        {m.location === 'comfyui' && (
          <span className="rounded-[4px] bg-muted px-1.5 py-0.5 text-xs font-medium" title="Read in place from ComfyUI's models folder">
            ComfyUI, temporary
          </span>
        )}
        {m.location === 'ollama' && <span className="rounded-[4px] bg-muted px-1.5 py-0.5 text-xs font-medium">Ollama</span>}
        {m.residency && <span className="text-xs font-medium text-muted-foreground">{RESIDENCY[m.residency]}</span>}
        <span className="ml-auto flex gap-2">
          {loaded && <Button size="sm" variant="secondary" onClick={onUnload}>Unload</Button>}
        </span>
      </div>
      {m.pipelines.length > 0 && (
        <p className="text-xs font-medium text-muted-foreground">Needed by {m.pipelines.join(', ')}</p>
      )}
      {m.fetch && (
        <div className="flex items-center gap-2">
          <code className="min-w-0 flex-1 truncate rounded-[6px] bg-muted px-2 py-1.5 font-mono text-xs" title={m.fetch}>{m.fetch}</code>
          <Button size="sm" variant="secondary" aria-label={`Copy the command for ${m.title}`} onClick={() => void copy()}>
            <Copy className="size-3.5" />
            {copied ? 'Copied' : 'Copy'}
          </Button>
        </div>
      )}
      {!m.present && !m.fetch && m.location !== 'ollama' && (
        <p className="text-xs font-medium text-muted-foreground">No command fetches this one: put the files below in place by hand.</p>
      )}
      {m.files.length > 0 && (
        <details className="group">
          <summary className="flex cursor-pointer list-none items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground">
            <ChevronRight className="size-3.5 group-open:rotate-90" />
            {m.files.length} {m.files.length === 1 ? 'file' : 'files'}
          </summary>
          <ul className="mt-1 space-y-0.5">
            {m.files.map((f) => (
              <li key={f.path} className="flex gap-3 text-xs">
                <span className={`min-w-0 flex-1 truncate font-mono ${f.present ? '' : 'text-destructive'}`} title={f.path}>{f.path}</span>
                <span className="shrink-0 font-medium text-muted-foreground tabular-nums">{f.present ? gb(f.size) : 'missing'}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </li>
  )
}

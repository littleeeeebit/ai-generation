import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type RequestSchema } from './api'
import { Gallery } from './Gallery'
import { GenerateBar, initialValues, type Values } from './GenerateBar'

const PIPELINE = 't2i.anima'

export default function App() {
  const health = useQuery({
    queryKey: ['health'],
    queryFn: async () => (await api.GET('/health')).data!,
    refetchInterval: 5000,
  })
  const pipelines = useQuery({
    queryKey: ['pipelines'],
    queryFn: async () => (await api.GET('/pipelines')).data!,
  })
  const schema = pipelines.data?.find((p) => p.name === PIPELINE)?.schema as RequestSchema | undefined
  // Owned here so the detail drawer can copy an image's parameters into the bar.
  const [values, setValues] = useState<Values | null>(null)
  const current = values ?? (schema ? initialValues(schema) : null)

  const h = health.data
  return (
    <div className="flex h-screen flex-col">
      <header className="flex items-center justify-between gap-4 px-4 py-2">
        <h1 className="text-base font-semibold">studio</h1>
        <p className="text-xs font-medium text-muted-foreground tabular-nums">
          {h ? [h.ready ? 'ready' : 'starting', h.gpu, h.attention, h.model].filter(Boolean).join(' · ') : 'offline'}
        </p>
      </header>
      <main className="relative min-h-0 flex-1">
        <Gallery onCopy={(params) => setValues(Object.fromEntries(Object.entries(params).map(([k, v]) => [k, String(v)])))} />
        {schema && current && <GenerateBar pipeline={PIPELINE} schema={schema} values={current} onChange={setValues} />}
      </main>
    </div>
  )
}

import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, MAX_LORAS, type LoraRef, type RequestSchema } from './api'
import { Gallery } from './Gallery'
import { GenerateBar } from './GenerateBar'
import { Loras } from './Loras'
import { initialValues, type Values } from './request'

const PIPELINE = 't2i.anima'
const VIEWS = ['Gallery', 'LoRAs'] as const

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
  const [view, setView] = useState<(typeof VIEWS)[number]>('Gallery')

  const chosen = (current?.loras as LoraRef[] | undefined) ?? []
  function addLora(name: string) {
    if (!current || chosen.length >= MAX_LORAS) return
    if (!chosen.some((l) => l.name === name)) setValues({ ...current, loras: [...chosen, { name }] })
    setView('Gallery')
  }

  const h = health.data
  return (
    <div className="flex h-screen flex-col">
      <header className="flex items-center gap-4 px-4 py-2">
        <h1 className="text-base font-semibold">studio</h1>
        <nav className="flex gap-1">
          {VIEWS.map((v) => (
            <button
              key={v}
              type="button"
              aria-current={view === v ? 'page' : undefined}
              className="h-7 rounded-[6px] px-2 text-sm font-medium text-muted-foreground hover:text-foreground aria-[current=page]:bg-muted aria-[current=page]:text-foreground"
              onClick={() => setView(v)}
            >
              {v}
            </button>
          ))}
        </nav>
        <p className="ml-auto text-xs font-medium text-muted-foreground tabular-nums">
          {h ? [h.ready ? 'ready' : 'starting', h.gpu, h.attention, h.model].filter(Boolean).join(' · ') : 'offline'}
        </p>
      </header>
      <main className="relative min-h-0 flex-1">
        {view === 'Gallery' ? (
          <>
            <Gallery onCopy={setValues} />
            {schema && current && <GenerateBar pipeline={PIPELINE} schema={schema} values={current} onChange={setValues} />}
          </>
        ) : (
          <Loras onUse={addLora} full={chosen.length >= MAX_LORAS} />
        )}
      </main>
    </div>
  )
}

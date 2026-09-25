import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, MAX_LORAS, MODES, type LoraRef, type RequestSchema } from './api'
import { Gallery } from './Gallery'
import { GenerateBar } from './GenerateBar'
import { Loras } from './Loras'
import { MaskEditor } from './MaskEditor'
import { initialValues, retarget, type Values } from './request'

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
  const schemaOf = (name: string) => pipelines.data?.find((p) => p.name === name)?.schema as RequestSchema | undefined
  // Owned here so the detail drawer can copy an image's parameters into the bar, or hand it an
  // image to redraw.
  const [pipeline, setPipeline] = useState<string>(MODES[0].pipeline)
  const [values, setValues] = useState<Values | null>(null)
  const schema = schemaOf(pipeline)
  const current = values ?? (schema ? initialValues(schema) : null)
  const [view, setView] = useState<(typeof VIEWS)[number]>('Gallery')
  const [masking, setMasking] = useState(false)

  function toMode(name: string, patch: Values = {}) {
    const next = schemaOf(name)
    if (!next || !current) return
    setPipeline(name)
    setValues({ ...retarget(next, current), ...patch })
  }
  // A stored image's own request, in its own pipeline's bar (an upload has none to copy).
  function copy(name: string, params: Values) {
    if (!schemaOf(name)) return
    setPipeline(name)
    setValues(params)
  }
  function redraw(mode: 'i2i' | 'inpaint', source: number) {
    toMode(`${mode}.anima`, { source, mask: '' })
    if (mode === 'inpaint') setMasking(true)
  }
  // The tagger's prompt for an upload fills the bar only when the bar has none. It arrives seconds
  // after the drop, so it reads the bar as it is then, not as it was when the file was dropped.
  const suggest = (prompt: string) =>
    setValues((v) => {
      const now = v ?? (schema ? initialValues(schema) : null)
      return now && String(now.prompt ?? '').trim() === '' ? { ...now, prompt } : v
    })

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
            <Gallery onCopy={copy} onRedraw={redraw} onSuggest={suggest} />
            {schema && current && (
              <GenerateBar
                pipeline={pipeline}
                schema={schema}
                values={current}
                onChange={setValues}
                onMode={(name) => toMode(name)}
                onMask={() => setMasking(true)}
              />
            )}
            {masking && typeof current?.source === 'number' && (
              <MaskEditor
                source={current.source}
                mask={typeof current.mask === 'number' ? current.mask : undefined}
                onDone={(mask) => { setValues({ ...current, mask }); setMasking(false) }}
                onClose={() => setMasking(false)}
              />
            )}
          </>
        ) : (
          <Loras onUse={addLora} full={chosen.length >= MAX_LORAS} />
        )}
      </main>
    </div>
  )
}

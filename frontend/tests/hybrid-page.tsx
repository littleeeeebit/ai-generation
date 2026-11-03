import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { api, connect, fileUrl, missingModels, type RequestSchema } from '../src/api'
import { GenerateBar } from '../src/GenerateBar'
import { MaskEditor } from '../src/MaskEditor'
import type { Values } from '../src/request'
import '../src/index.css'

/** Prefill the production form's reference knob for the isolated one-page experiment. */
export async function mount(config: { pipeline: string; request: Values; title: string }) {
  connect('http://127.0.0.1:8765')
  const [{ data: pipelines }, { data: models }, { data: ready }] = await Promise.all([
    api.GET('/pipelines'), api.GET('/models'), api.GET('/comic-dependencies'),
  ])
  if (!ready?.models_directory.endsWith('romcom-approved\\data\\models')) throw Error('Not the isolated trial backend')
  const schema = pipelines?.find(p => p.name === config.pipeline)?.schema as RequestSchema | undefined
  if (!schema?.properties || typeof schema.properties !== 'object' || !models) throw Error('Trial configuration unavailable')
  const client = new QueryClient({ defaultOptions: { queries: { enabled: false, retry: false } } })
  for (const key of ['characters', 'loras']) client.setQueryData([key], [])
  function Trial() {
    const [values, setValues] = useState(config.request)
    const [masking, setMasking] = useState(false)
    const refs = (values.snapref as { images?: number[] } | undefined)?.images ?? []
    return <QueryClientProvider client={client}>
      <main className="relative h-screen bg-background text-foreground">
        <header className="p-4 text-sm">
          <h1>{config.title}</h1><p>{ready!.models_directory} · {ready!.instance_id}</p>
          {refs.map(id => <figure key={id} className="inline-block p-2">
            <img src={fileUrl(id)} alt={`참고 그림 #${id}`} className="h-36" /><figcaption>참고 그림 #{id}</figcaption>
          </figure>)}
        </header>
        <GenerateBar pipeline={config.pipeline} schema={schema!} values={values} onChange={setValues}
          onMode={() => {}} onEngine={() => {}} missing={missingModels(models!)} onModels={() => {}}
          onMask={() => setMasking(true)} controls={{ busy: null, error: null, onEdit: () => {}, onSketch: () => {} }} />
        {masking && <MaskEditor source={values.source as number} mask={values.mask as number | undefined}
          onClose={() => setMasking(false)} onDone={id => { setValues(v => ({ ...v, mask: id })); setMasking(false) }} />}
      </main>
    </QueryClientProvider>
  }
  createRoot(document.getElementById('root')!).render(<Trial />)
}

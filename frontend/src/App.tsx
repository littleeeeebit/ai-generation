import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, controlType, errorText, MAX_CONTROLS, MAX_LORAS, MODES, runJob, type Artifact, type Control, type LoraRef, type RequestSchema } from './api'
import { Gallery } from './Gallery'
import { GenerateBar } from './GenerateBar'
import { Loras } from './Loras'
import { MaskEditor } from './MaskEditor'
import { PoseEditor } from './PoseEditor'
import { initialValues, ratioSize, retarget, type Values } from './request'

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
  // The full-screen editor open over the gallery; `index` names the control chip it edits.
  const [editor, setEditor] = useState<
    { kind: 'mask' } | { kind: 'sketch'; index?: number } | { kind: 'pose'; index: number } | null
  >(null)
  const [extracting, setExtracting] = useState<{ busy: string | null; error: string | null }>({ busy: null, error: null })

  function toMode(name: string, patch: Values = {}) {
    const next = schemaOf(name)
    if (!next || !current) return
    setPipeline(name)
    setValues({ ...retarget(next, current), ...patch })
  }

  // Controls change after async work (an extraction, an editor's save), so they update the bar as
  // it is then.
  function editControls(change: (controls: Control[]) => Control[]) {
    setValues((v) => {
      const now = v ?? (schema ? initialValues(schema) : null)
      return now ? { ...now, controls: change((now.controls as Control[] | undefined) ?? []) } : v
    })
  }
  const addControl = (c: Control) =>
    editControls((cs) => (cs.length >= MAX_CONTROLS ? cs : [...cs, c]))
  const replaceMap = (i: number, map: number) => editControls((cs) => cs.map((c, j) => (j === i ? { ...c, map } : c)))

  async function extract(source: number, type: 'pose' | 'depth' | 'grey') {
    setExtracting({ busy: `Extracting ${type === 'grey' ? 'lines' : type}…`, error: null })
    try {
      const map = await runJob('control.extract', { source, type })
      addControl({ type: type === 'grey' ? 'any' : type, map })
      setExtracting({ busy: null, error: null })
    } catch (e) {
      setExtracting({ busy: null, error: `extract ${type}: ${(e as Error).message}` })
    }
  }

  // Queued like any job; its chip joins the bar's queue through the job's events.
  async function upscale(source: number, scale: number) {
    const { error } = await api.POST('/jobs', { body: { pipeline: 'upscale.seedvr2', request: { source, scale } } })
    if (error) setExtracting({ busy: null, error: `upscale: ${errorText((error as { detail?: unknown }).detail)}` })
  }

  // The image's own settings, so its faces are redrawn as it was drawn (an upload has none: the
  // backend tags it for a prompt).
  function detailFaces(a: Artifact) {
    const next = schemaOf('detail.face')
    if (!next) return
    const request = JSON.parse(a.request_json) as Values
    const own = a.pipeline === 'upload' ? {} : Object.fromEntries(
      ['prompt', 'negative_prompt', 'loras', 'cfg', 'sampler', 'scheduler', 'shift', 'seed', 'controls']
        .filter((k) => k in request).map((k) => [k, request[k]]),
    )
    setPipeline('detail.face')
    setValues({ ...initialValues(next), ...own, source: a.id! })
  }
  // A stored image's own request, in its own pipeline's bar (an upload has none to copy).
  function copy(name: string, params: Values) {
    if (!schemaOf(name)) return
    setPipeline(name)
    setValues(params)
  }
  function redraw(mode: 'i2i' | 'inpaint', source: number) {
    toMode(`${mode}.anima`, { source, mask: '' })
    if (mode === 'inpaint') setEditor({ kind: 'mask' })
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

  const chosenControls = (current?.controls as Control[] | undefined) ?? []
  const source = typeof current?.source === 'number' ? current.source : undefined
  // A sketch without a source is drawn at the size t2i will make (its first ratio).
  const sketchSize = ratioSize(
    ((current?.ratios as string[] | undefined) ?? ['1:1'])[0],
    Number(current?.megapixels) || 1,
  )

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
            <Gallery
              onCopy={copy}
              onRedraw={redraw}
              onSuggest={suggest}
              actions={{
                onExtract: (id, type) => void extract(id, type),
                onDetail: detailFaces,
                onControl: (a) => addControl({ type: controlType(JSON.parse(a.request_json)), map: a.id! }),
                onUpscale: (source, scale) => void upscale(source, scale),
              }}
            />
            {schema && current && (
              <GenerateBar
                pipeline={pipeline}
                schema={schema}
                values={current}
                onChange={setValues}
                onMode={(name) => toMode(name)}
                onMask={() => setEditor({ kind: 'mask' })}
                controls={{
                  ...extracting,
                  onEdit: (index, kind) => setEditor({ kind, index }),
                  onSketch: () => setEditor({ kind: 'sketch' }),
                }}
              />
            )}
            {editor?.kind === 'mask' && source !== undefined && (
              <MaskEditor
                source={source}
                mask={typeof current?.mask === 'number' ? current.mask : undefined}
                onDone={(mask) => { setValues({ ...current, mask }); setEditor(null) }}
                onClose={() => setEditor(null)}
              />
            )}
            {editor?.kind === 'sketch' && (
              <MaskEditor
                sketch
                source={source}
                size={sketchSize}
                mask={editor.index === undefined ? undefined : chosenControls[editor.index]?.map}
                onDone={(map) => {
                  if (editor.index === undefined) addControl({ type: 'any', map })
                  else replaceMap(editor.index, map)
                  setEditor(null)
                }}
                onClose={() => setEditor(null)}
              />
            )}
            {editor?.kind === 'pose' && chosenControls[editor.index] && (
              <PoseEditor
                map={chosenControls[editor.index].map}
                onDone={(map) => { replaceMap(editor.index, map); setEditor(null) }}
                onClose={() => setEditor(null)}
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

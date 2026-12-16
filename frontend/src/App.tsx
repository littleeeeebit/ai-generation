import { useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useEffect, useState } from 'react'
import { api, controlType, ENGINES, errorText, H3, H3_FORMS, I2V, isTextMode, lorasQuery, posterUrl, MAX_CONTROLS, MAX_H3_LORAS, MAX_LORAS, MAX_REFERENCES, MAX_WAN_LORAS, missingModels, modelsQuery, modeLabel, modeOf, MODES, MOSS, runJob, T2I, T2V, wanKind, type Artifact, type Control, type H3LoraRef, type Lora, type LoraRef, type RequestSchema, type WanLoraRef } from './api'
import { Characters } from './Characters'
import { ChoiceCompare } from './comic/ChoiceCompare'
import { PoseBenchmark } from './comic/PoseBenchmark'
import { Comics } from './Comics'
import { Gallery } from './Gallery'
import type { FreefieldDraft } from './Freefield'
import { GenerateBar } from './GenerateBar'
import { Loras } from './Loras'
import { MaskEditor } from './MaskEditor'
import { Models } from './Models'
import { Panorama } from './Panorama'
import { PoseMapEditor } from './PoseEditor'
import { detailValues, initialValues, ownRequest, pick, ratioSize, switchValues, t2vSchema, type Values } from './request'
import { Settings } from './Settings'
import { Shell } from './Shell'
import { Icon } from './ui/icons'
import './ui/compose-stage.css'
import { setLoras, setTurbo, TURBO_MODEL } from './turbo'
import { VIEW_LABEL, type DeveloperView, type NormalView } from './views'
const EXTRACTING = { pose: '포즈', depth: '깊이', grey: '선' } as const
const Freefield = lazy(() => import('./Freefield').then(m => ({ default: m.Freefield })))

/** useState whose value outlives a reload of the tab (Chrome reloaded it as an H3 job pinned its
 * 25 GiB of RAM, phase 9); closing the tab drops it. */
function useDraft<T>(key: string, initial: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      const saved = sessionStorage.getItem(`draft.${key}`)
      return saved === null ? initial : (JSON.parse(saved) as T)
    } catch {
      return initial
    }
  })
  useEffect(() => {
    try {
      sessionStorage.setItem(`draft.${key}`, JSON.stringify(value))
    } catch {
      // storage blocked: the form is simply not kept
    }
  }, [key, value])
  return [value, setValue] as const
}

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
  const byName = (name: string) => pipelines.data?.find((p) => p.name === name)?.schema as RequestSchema | undefined
  // The bar's form for a mode: Text to video is t2i's fields (plus its switch) over the Animate form.
  const schemaOf = (name: string) => {
    if (name !== T2V && name !== H3.recipe) return byName(name)
    const t2i = byName('t2i.anima')
    return t2i && byName(T2V) ? t2vSchema(t2i) : undefined
  }
  // Owned here so the detail drawer can copy an image's parameters into the bar, or hand it an
  // image to redraw. `values` are the Anima form's (`anima` names its mode), `wan` the Animate
  // form's: the two mean different things by the same names (cfg, loras, prompt), so neither is
  // carried into the other, and switching back finds each as it was left.
  const [pipeline, setPipeline] = useDraft<string>('pipeline', MODES[0].pipeline)
  const [anima, setAnima] = useDraft<string>('anima', MODES[0].pipeline)
  const [values, setValues] = useDraft<Values | null>('values', null)
  const [wan, setWan] = useDraft<Values | null>('wan', null)
  const schema = schemaOf(anima)
  // Pipelines a missing model keeps from running: disabled in the bar, with a way to the Models screen.
  const { data: models } = useQuery(modelsQuery)
  const missing = models ? missingModels(models) : {}
  // A new Anima form. Text to image starts in Turbo mode when its LoRA is installed: speed plan
  // 1's quality gate kept Turbo on by default.
  const formOf = (v: Values) => ({ steps: v.steps, cfg: v.cfg, maxLoras: MAX_LORAS })
  const fresh = () => {
    if (!schema) return null
    const v = initialValues(schema)
    return anima === T2I && models && !missing[TURBO_MODEL] ? setTurbo(v, true, formOf(v)) : v
  }
  const current = values ?? fresh()
  const i2vSchema = byName(I2V)
  const wanNow = wan ?? (i2vSchema ? initialValues(i2vSchema) : null)
  // One H3 form for its four pipelines (and the H3 recipe's video): each shows and sends only its
  // own fields of it, so switching keeps the prompt, the knobs and the frames or references.
  const [h3, setH3] = useDraft<Values | null>('h3', null)
  const fl2va = byName(H3.fl2va)
  const ref2va = byName(H3.ref2va)
  const h3Now = h3 ?? (fl2va && ref2va ? initialValues({ properties: { ...fl2va.properties, ...ref2va.properties } }) : null)
  const h3Of = (name: string) => {
    const s = byName(name)
    return s && h3Now ? { schema: s, values: pick(s, h3Now), onChange: (v: Values) => setH3({ ...h3Now, ...v }) } : undefined
  }
  // Per video mode, the model it last ran (ENGINES); a mode button opens that one.
  const [engine, setEngine] = useDraft<Record<string, string>>('engine', {})
  // A mode started from an image is not reopened by a reload: the page opens in Text to image
  // (its drawer started it, and the image may be long out of view). The bar waits until it has;
  // the switch happens while rendering, so the old mode is never drawn.
  const [leaving, setLeaving] = useState(() => !isTextMode(modeOf(pipeline)))
  if (leaving && schemaOf(T2I) && current) {
    setLeaving(false)
    toMode(engine[T2I] ?? T2I)
  }
  const { data: loraList = [] } = useQuery(lorasQuery)
  // Kept across a reload: a backend restart from Settings reloads the page onto the new backend.
  const [view, setView] = useDraft<NormalView>('view', 'Gallery')
  const [freefield, setFreefield] = useDraft<FreefieldDraft>('freefield', { id: 'create-image', values: {} })
  const [opened, setOpened] = useState<Artifact | null>(null)
  // Developer mode swaps the header's list for the measurement screens; each mode keeps its own view.
  const [comicScreen, setComicScreen] = useState<'comics' | 'comic-editor'>('comics')
  const [developer, setDeveloper] = useDraft('developer', false)
  const [devView, setDevView] = useDraft<DeveloperView>('devView', 'PoseBenchmark')
  const at = developer ? devView : view
  // The full-screen editor open over the gallery; `index` names the control chip it edits. A pose
  // just extracted is named by its map, since its chip is only added on the next render.
  const [editor, setEditor] = useState<
    { kind: 'mask' } | { kind: 'sketch'; index?: number } | { kind: 'pose'; index: number } | { kind: 'pose'; map: number } | null
  >(null)
  const [extracting, setExtracting] = useState<{ busy: string | null; error: string | null }>({ busy: null, error: null })

  function toMode(name: string, patch: Values = {}) {
    if (name === I2V) {
      if (!wanNow) return
      setPipeline(I2V)
      setWan({ ...wanNow, ...patch })
      return
    }
    if (H3_FORMS.has(name)) {
      if (!h3Now) return
      setPipeline(name)
      setH3({ ...h3Now, ...patch })
      return
    }
    const next = schemaOf(name)
    if (!next || !current) return
    setPipeline(name)
    setAnima(name)
    setValues({ ...switchValues(next, anima, name, current), ...patch })
  }
  // Switching Animate's model keeps its frames; the prompts stay each model's own (their styles differ).
  // `values` pick the model within one pipeline (MOSS Base or SFT).
  function toEngine(name: string, values: Values = {}) {
    setEngine({ ...engine, [modeOf(name)]: name })
    const from = pipeline === I2V ? wanNow : pipeline === H3.i2va ? h3Now : null
    // MOSS SFT takes no reference picture (CharRef is a Base LoRA).
    const noPicture = values.variant === 'sft' ? { reference: '' } : {}
    toMode(name, { ...(modeOf(name) === I2V && from ? { source: from.source ?? '', last: from.last ?? '' } : {}), ...values, ...noPicture })
  }
  // A new first frame keeps the last one unless it is that same image; Animate's model decides
  // whose form takes it.
  const animateWith = engine[I2V] ?? I2V
  const animForm = animateWith === I2V ? wanNow : h3Now
  const animate = (id: number) => toMode(animateWith, { source: id, ...(animForm?.last === id ? { last: '' } : {}) })
  const lastFrame = (pipeline === I2V || pipeline === H3.i2va) && typeof animForm?.source === 'number'
    ? (id: number) => (pipeline === I2V ? setWan : setH3)({ ...animForm, last: id })
    : undefined
  const references = Array.isArray(h3Now?.references) ? (h3Now.references as number[]) : []
  const reference = pipeline === H3.ref2va && h3Now && references.length < MAX_REFERENCES
    ? (id: number) => setH3({ ...h3Now, references: [...references, id] })
    : pipeline === MOSS && current && current.variant !== 'sft'
      ? (id: number) => setValues({ ...current, reference: id }) // Picture 1, replacing the last
      : undefined

  // Controls change after async work (an extraction, an editor's save), so they update the bar as
  // it is then.
  function editControls(change: (controls: Control[]) => Control[]) {
    setValues((v) => {
      const now = v ?? fresh()
      return now ? { ...now, controls: change((now.controls as Control[] | undefined) ?? []) } : v
    })
  }
  const addControl = (c: Control) =>
    editControls((cs) => (cs.length >= MAX_CONTROLS ? cs : [...cs, c]))
  const replaceMap = (i: number, map: number) => editControls((cs) => cs.map((c, j) => (j === i ? { ...c, map } : c)))

  async function extract(source: number, type: 'pose' | 'depth' | 'grey') {
    setExtracting({ busy: `${EXTRACTING[type]} 추출 중…`, error: null })
    try {
      const map = await runJob('control.extract', { source, type })
      addControl({ type: type === 'grey' ? 'any' : type, map })
      // RTMW reads anime poses in assisted mode (comic phase 15): every extraction opens for a check
      if (type === 'pose') setEditor({ kind: 'pose', map })
      setExtracting({ busy: null, error: null })
    } catch (e) {
      setExtracting({ busy: null, error: `${EXTRACTING[type]} 추출 실패: ${(e as Error).message}` })
    }
  }

  // Queued like any job; its chip joins the bar's queue through the job's events.
  async function queue(pipeline: string, request: Record<string, unknown>) {
    const { error } = await api.POST('/jobs', { body: { pipeline, request } })
    if (error) setExtracting({ busy: null, error: `${pipeline}: ${errorText((error as { detail?: unknown }).detail)}` })
  }

  function detailFaces(a: Artifact) {
    const next = schemaOf('detail.face')
    if (!next) return
    setPipeline('detail.face')
    setAnima('detail.face')
    setValues(detailValues(next, a.pipeline, JSON.parse(a.request_json) as Values, a.id!))
  }
  // A stored artifact's own request, in its own pipeline's bar (an upload has none to copy).
  function copy(name: string, params: Values) {
    if (name.startsWith('freefield.')) {
      setFreefield({ id: name.slice('freefield.'.length), values: params })
      setView('Freefield')
      return
    }
    if (!schemaOf(name)) return
    const h3Form = name === H3.fl2va ? H3.i2va : name // a last frame is part of H3's Animate
    // The mode's model follows the copied clip: the gallery's Animate and last-frame actions read it.
    if (ENGINES[modeOf(h3Form)]) setEngine({ ...engine, [modeOf(h3Form)]: h3Form })
    if (H3_FORMS.has(h3Form)) {
      setPipeline(h3Form)
      return setH3(params)
    }
    setPipeline(name)
    if (name === I2V) return setWan(params)
    setAnima(name)
    setValues(ownRequest(name, params))
  }
  function redraw(mode: 'i2i' | 'inpaint', source: number) {
    toMode(`${mode}.anima`, { source, mask: '' })
    if (mode === 'inpaint') setEditor({ kind: 'mask' })
  }
  // The tagger's prompt for an upload fills the bar only when the bar has none. It arrives seconds
  // after the drop, so it reads the bar as it is then, not as it was when the file was dropped.
  const suggest = (prompt: string) =>
    setValues((v) => {
      const now = v ?? fresh()
      return now && String(now.prompt ?? '').trim() === '' ? { ...now, prompt } : v
    })

  const chosen = (current?.loras as LoraRef[] | undefined) ?? []
  const wanChosen = (wanNow?.loras as WanLoraRef[] | undefined) ?? []
  const h3Chosen = (h3Now?.loras as H3LoraRef[] | undefined) ?? []
  const h3Bar = H3_FORMS.has(pipeline) || pipeline === H3.recipe
  // Why the LoRA screen's "Use" cannot put this file in the bar as it is now; null: it can.
  function refuse(l: Lora): string | null {
    if (l.family === 'h3') {
      if (!h3Bar) return 'H3 모드 전용'
      return h3Chosen.length >= MAX_H3_LORAS ? `H3 LoRA가 이미 ${MAX_H3_LORAS}개` : null
    }
    if (l.family === 'wan') {
      if (pipeline !== I2V && pipeline !== T2V) return 'Wan 움직이기 · 텍스트→영상 전용'
      return wanChosen.length >= MAX_WAN_LORAS ? `Wan LoRA가 이미 ${MAX_WAN_LORAS}개` : null
    }
    if (pipeline === I2V) return '움직이기는 Wan LoRA를 씀'
    if (H3_FORMS.has(pipeline)) return 'H3는 H3 LoRA를 씀'
    return chosen.length >= MAX_LORAS ? `LoRA가 이미 ${MAX_LORAS}개` : null
  }
  function addLora(l: Lora) {
    if (refuse(l)) return
    if (l.family === 'h3') {
      if (h3Now && !h3Chosen.some((r) => r.name === l.name)) setH3({ ...h3Now, loras: [...h3Chosen, { name: l.name }] })
    } else if (l.family === 'wan') {
      const wans = loraList.filter((o) => o.family === 'wan')
      const key = wanKind(l, wans).key
      const has = wanChosen.some((r) => { const o = wans.find((w) => w.name === r.name); return (o ? wanKind(o, wans).key : r.name) === key })
      if (!has && wanNow) setWan({ ...wanNow, loras: [...wanChosen, { name: l.name }] })
    } else if (current && schema && !chosen.some((r) => r.name === l.name)) {
      // the Turbo LoRA brings Turbo's steps and CFG, as its button does
      setValues(setLoras(current, [...chosen, { name: l.name }], formOf(initialValues(schema))))
    }
    setView('Gallery')
  }

  const chosenControls = (current?.controls as Control[] | undefined) ?? []
  const poseIndex = editor?.kind !== 'pose' ? -1 : 'map' in editor ? chosenControls.findIndex((c) => c.map === editor.map) : editor.index
  const source = typeof current?.source === 'number' ? current.source : undefined
  // Animate keeps its first frame in its own form (Wan or H3), not in the image form.
  const animSource = pipeline === I2V
    ? (typeof wanNow?.source === 'number' ? wanNow.source : undefined)
    : H3_FORMS.has(pipeline) ? (typeof h3Now?.source === 'number' ? h3Now.source : undefined) : undefined
  const stageSource = pipeline === I2V || H3_FORMS.has(pipeline) ? animSource : source
  // A sketch without a source is drawn at the size t2i will make (its first ratio).
  const sketchSize = ratioSize(
    ((current?.ratios as string[] | undefined) ?? ['1:1'])[0],
    Number(current?.megapixels) || 1,
  )

  const wanForm = i2vSchema && wanNow ? { schema: i2vSchema, values: wanNow, onChange: setWan } : undefined
  // A video form alone in the bar. Animate with H3 shows FL2VA's fields: its last frame is optional.
  const videoForm = pipeline === I2V ? wanForm : h3Of(pipeline === H3.i2va ? H3.fl2va : pipeline)

  const h = health.data
  const screen = developer
    ? (devView === 'PoseBenchmark' ? 'pose-benchmark' : 'layout-comparison')
    : view === 'Gallery'
      ? editor?.kind === 'mask' ? 'mask-editor'
        : editor?.kind === 'sketch' ? 'sketch-editor'
          : editor?.kind === 'pose' ? 'pose-editor'
            : pipeline === 'i2i.anima' || pipeline === 'inpaint.anima' ? 'redraw'
              : pipeline === 'detail.face' ? 'face-refinement'
                : pipeline === I2V || H3_FORMS.has(pipeline) ? 'animate'
                  : pipeline === T2V || pipeline === H3.recipe ? 'text-to-video'
                    : 'gallery'
      : view === 'Freefield' ? 'freefield'
        : view === 'Panorama' ? 'panorama'
          : view === 'Comics' ? comicScreen
            : view === 'Characters' ? 'characters'
              : view === 'LoRAs' ? 'loras'
                : view === 'Models' ? 'models'
                  : 'settings'
  return (
    <Shell
      screen={screen}
      title={screen === 'loras' ? undefined : VIEW_LABEL[at]}
      view={at}
      developer={developer}
      health={h}
      top={!['settings', 'models', 'layout-comparison', 'freefield', 'comic-editor'].includes(screen)}
      header={screen === 'loras' ? <span className="mobile-name phone-only">LoRA</span> : undefined}
      onNavigate={(v) => (developer ? setDevView(v as DeveloperView) : setView(v as NormalView))}
      onDeveloper={setDeveloper}
    >
        {developer ? (
          devView === 'PoseBenchmark' ? <PoseBenchmark /> : <ChoiceCompare />
        ) : view === 'Gallery' ? (
          // The compose panel is a fixed column at the right edge; the gallery fills the rest and
          // the drawer docks between them. On a phone the panel stacks under the gallery.
          <>
            <Gallery
              initialArtifact={opened}
              onConsume={() => setOpened(null)}
              onCopy={copy}
              onRedraw={redraw}
              onSuggest={suggest}
              actions={{
                onExtract: (id, type) => void extract(id, type),
                onDetail: detailFaces,
                onControl: (a) => addControl({ type: controlType(JSON.parse(a.request_json)), map: a.id! }),
                onUpscale: (source, scale) => void queue('upscale.seedvr2', { source, scale }),
                onAnimate: animate,
                onLastFrame: lastFrame,
                onReference: reference,
                onHold: (source, mode) => void queue('video.retime', { source, mode }),
              }}
            />
            {stageSource !== undefined && (pipeline === 'i2i.anima' || pipeline === 'inpaint.anima' || pipeline === 'detail.face' || pipeline === I2V || H3_FORMS.has(pipeline)) && (
              <section className="compose-stage" aria-label="원본 미리보기">
                <div className="stage-head">
                  <h1>{pipeline === 'i2i.anima' || pipeline === 'inpaint.anima' ? modeLabel(pipeline) : pipeline === 'detail.face' ? modeLabel('detail.face') : modeLabel(I2V)}</h1>
                  <span className="frame-id">
                    <Icon name="image" />{pipeline === 'i2i.anima' || pipeline === 'inpaint.anima' || pipeline === 'detail.face' ? '원본' : '첫 프레임'} <strong>#{stageSource}</strong>
                  </span>
                </div>
                <div className="stage-body">
                  <img src={posterUrl(stageSource)} alt={`원본 그림 ${stageSource}`} />
                </div>
              </section>
            )}
            {leaving ? null : pipeline === I2V || H3_FORMS.has(pipeline) ? (
              videoForm && (
                <GenerateBar
                  pipeline={pipeline}
                  schema={videoForm.schema}
                  values={videoForm.values}
                  onChange={videoForm.onChange}
                  onMode={(name) => toMode(engine[name] ?? name)}
                  onEngine={toEngine}
                  missing={missing}
                  onModels={() => setView('Models')}
                  onMask={() => setEditor({ kind: 'mask' })}
                  controls={{ ...extracting, onEdit: () => {}, onSketch: () => {} }}
                />
              )
            ) : schema && current && (
              <GenerateBar
                pipeline={pipeline}
                schema={schema}
                values={current}
                video={pipeline === T2V ? wanForm : pipeline === H3.recipe ? h3Of(H3.i2va) : undefined}
                onChange={setValues}
                onMode={(name) => toMode(engine[name] ?? name)}
                onEngine={toEngine}
                missing={missing}
                onModels={() => setView('Models')}
                onMask={() => setEditor({ kind: 'mask' })}
                controls={{
                  ...extracting,
                  onEdit: (index, kind) => setEditor(kind === 'pose' ? { kind, index } : { kind, index }),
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
            {editor?.kind === 'pose' && chosenControls[poseIndex] && (
              <PoseMapEditor
                map={chosenControls[poseIndex].map}
                onDone={(map) => { replaceMap(poseIndex, map); setEditor(null) }}
                onClose={() => setEditor(null)}
              />
            )}
          </>
        ) : view === 'Freefield' ? (
          <Suspense fallback={<p role="status" className="px-4 text-sm">카탈로그 불러오는 중</p>}>
            <Freefield draft={freefield} setDraft={setFreefield} pipelines={pipelines.data?.map(p => p.name)}
              missing={missing} onModels={() => setView('Models')}
              onOpen={a => { setOpened(a); setView('Gallery') }} />
          </Suspense>
        ) : view === 'Panorama' ? (
          <Panorama onModels={() => setView('Models')} />
        ) : view === 'Comics' ? (
          <Comics onScreen={setComicScreen} />
        ) : view === 'Characters' ? (
          <Characters />
        ) : view === 'LoRAs' ? (
          <Loras onUse={addLora} refuse={refuse} />
        ) : view === 'Models' ? (
          <Models />
        ) : (
          <Settings />
        )}
    </Shell>
  )
}

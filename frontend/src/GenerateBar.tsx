import { Brush, ChevronRight, Maximize2, ScanFace, Sparkles, X, Zap } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { AnimatePanel } from './AnimatePanel'
import { useQuery } from '@tanstack/react-query'
import { api, charactersQuery, T2I, engineMissing, ENGINES, errorText, EXPAND_OFF, fileUrl, H3, H3_FORMS, I2V, isEngine, MAX_LORAS, MAX_REFERENCES, modeOf, MODES, MOSS_PREFIX, onEvent, type Control, type ExpandValue, type LoraRef, type RequestSchema } from './api'
import { CharacterChips } from './CharacterChips'
import { ControlChips } from './ControlChips'
import { Button } from './components/ui/button'
import { Input } from './components/ui/input'
import { Textarea } from './components/ui/textarea'
import { ExpandControls } from './ExpandControls'
import { advance, type JobState } from './jobState'
import { Knobs } from './Knobs'
import { LoraChips } from './LoraChips'
import { isTurbo, setLoras, setTurbo, TURBO, TURBO_MODEL, turboFits } from './turbo'
import { RatioPicker } from './RatioPicker'
import { split, t2vRequest, toRequest, type Values } from './request'

// Laid out by hand (origin is shown in the drawer, never edited; engine is never shown: a new
// form sends the schema default, copied parameters send what ran; variant is the Model choice
// (MOSS Base or SFT); source, mask and MOSS's reference are chips,
// never numbers; controls are chips, detail_faces and upscale switches); every other schema field
// becomes a knob in the row under the prompt (MOSS's reference strength only with a reference).
const PLACED = new Set([
  'prompt', 'negative_prompt', 'ratios', 'loras', 'expand', 'origin', 'engine', 'source', 'mask',
  'controls', 'detail_faces', 'face_prompt', 'upscale', 'characters', 'cast', 'variant', 'reference',
])

export function GenerateBar(props: {
  pipeline: string
  schema: RequestSchema
  values: Values
  onChange: (v: Values) => void
  onMode: (pipeline: string) => void
  onEngine: (pipeline: string, values?: Values) => void // the model a mode runs (ENGINES)
  missing: Record<string, string> // pipeline -> a model it needs that is not installed
  onModels: () => void // to the Models screen
  onMask: () => void
  controls: { busy: string | null; error: string | null; onEdit: (i: number, kind: 'pose' | 'sketch') => void; onSketch: () => void }
  // Text to video: the Animate bar's fields, under the image's.
  video?: { schema: RequestSchema; values: Values; onChange: (v: Values) => void }
}) {
  const { pipeline, schema, values, onChange, onMode, onEngine, missing, onModels, onMask, controls, video } = props
  const mode = modeOf(pipeline)
  // A mode with several models stays open while any of them can run.
  const modeMissing = (m: string) => ((ENGINES[m] ?? [{ pipeline: m, label: m, title: m }]).every((e) => engineMissing(e, missing)) ? missing[m] : undefined)
  const chosen = ENGINES[mode]?.find((e) => isEngine(e, pipeline, values))
  const blocked = missing[pipeline === H3.i2va && values.last ? H3.fl2va : pipeline] ?? (chosen && engineMissing(chosen, missing))
  const animate = mode === I2V
  // A video form of its own (Animate, or H3 from text): the Animate panel alone.
  const panel = pipeline === I2V || H3_FORMS.has(pipeline)
  const [showNegative, setShowNegative] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // The queue: every running and waiting job on the server, whoever submitted it (the bar, the
  // drawer's upscale, another window), plus failures seen here until dismissed.
  const [jobs, setJobs] = useState<Map<number, JobState>>(new Map())
  const jobsRef = useRef(jobs)
  jobsRef.current = jobs

  // Read one tracked job's real state: after submit (events that beat the POST response were
  // ignored as "not ours"), after a failure (for its error), and after every socket (re)open
  // (events sent while it was down are gone).
  // Responses can land in any order relative to events; `advance` drops the stale ones.
  const refresh = useCallback(async (id: number) => {
    const { data: now } = await api.GET('/jobs/{id}', { params: { path: { id } } })
    if (!now?.status) return
    const seen = { status: now.status, progress: now.progress ?? 0, error: now.error }
    setJobs((prev) => advance(prev, id, seen))
  }, [])

  // The server's queue as it is now: on open, and after every socket (re)open.
  const load = useCallback(async () => {
    const { data } = await api.GET('/jobs')
    setJobs((prev) => {
      const next = new Map(prev)
      for (const j of data ?? []) if (!next.has(j.id!)) next.set(j.id!, { status: j.status!, progress: j.progress ?? 0, pipeline: j.pipeline })
      return next
    })
  }, [])
  useEffect(() => void load(), [load])

  useEffect(
    () =>
      onEvent((e) => {
        if (e.type === 'resync') {
          void load()
          return jobsRef.current.forEach((_, id) => void refresh(id))
        }
        if (e.type !== 'job.updated') return
        const seen = { status: e.status, progress: e.progress }
        setJobs((prev) => {
          const joined = !prev.has(e.id) && (e.status === 'queued' || e.status === 'running')
          return advance(joined ? new Map(prev).set(e.id, { ...seen, pipeline: e.pipeline }) : prev, e.id, seen)
        })
        if (e.status === 'failed') void refresh(e.id)
      }),
    [load, refresh],
  )

  const set = (k: string, v: unknown) => onChange({ ...values, [k]: v })
  const form = { steps: schema.properties.steps?.default, cfg: schema.properties.cfg?.default, maxLoras: MAX_LORAS }
  const prompt = String(values.prompt ?? '')
  // Absent, null (a copied image) or '' (the schema default) all mean the switch is off; a schema
  // without it (MOSS) has no switch.
  const canExpand = 'expand' in schema.properties
  const expand = canExpand && typeof values.expand === 'object' && values.expand !== null ? (values.expand as ExpandValue) : EXPAND_OFF
  const source = typeof values.source === 'number' ? values.source : undefined
  const mask = typeof values.mask === 'number' ? values.mask : undefined
  const last = typeof values.last === 'number' ? values.last : undefined
  const references = Array.isArray(values.references) ? (values.references as number[]) : []
  const characters = Array.isArray(values.characters) ? (values.characters as number[]) : []
  // A character brings its references (H3 · references) and its tags (the prompt may be blank),
  // when its sheet has them.
  const sheets = useQuery(charactersQuery).data?.filter((c) => characters.includes(c.id)) ?? []
  const tagged = sheets.some((c) => c.tags.replace(/[\s,]/g, '') !== '')
  const referenced = sheets.some((c) => c.references.length > 0)
  // MOSS Base's one reference picture (CharRef): its own, else the first character's first
  // reference in chip order (pipelines/cast.apply). The prompt then starts with MOSS_PREFIX.
  const picturing = 'reference' in schema.properties && values.variant !== 'sft'
  const picture = typeof values.reference === 'number' ? values.reference : undefined
  const lent = characters.map((id) => sheets.find((c) => c.id === id)).find((c) => c && c.references.length > 0)
  const pictured = picturing && (picture !== undefined || lent !== undefined)
  const needs = ('source' in schema.properties && source === undefined) || ('mask' in schema.properties && mask === undefined)
    || ('references' in schema.properties && references.length === 0 && !referenced)
  // Detailing faces may leave the prompt blank: the backend tags the image for one.
  const faces = 'face_prompt' in schema.properties
  const said = (v: Values) => {
    const e = typeof v.expand === 'object' && v.expand !== null ? (v.expand as ExpandValue) : EXPAND_OFF
    return e.on ? e.idea.trim() !== '' : String(v.prompt ?? '').trim() !== '' || tagged
  }
  const ready = !blocked && !needs && (faces || said(values)) && (!video || said(video.values))
  const detail = typeof values.detail_faces === 'object' && values.detail_faces !== null
  // Copied phase 1 parameters carry width/height instead of ratios; the backend converts them.
  const legacy = values.width !== undefined || values.height !== undefined
    ? { ratio: `${values.width ?? 1024}:${values.height ?? 1024}`, mp: (Number(values.width ?? 1024) * Number(values.height ?? 1024)) / 1024 ** 2 }
    : undefined

  async function submit() {
    if (!ready) return
    setError(null)
    const requests = video ? [t2vRequest(schema, video.schema, values, video.values)] : split(toRequest(schema, values))
    // H3 with a last frame is its own pipeline.
    const name = pipeline === H3.i2va && last !== undefined ? H3.fl2va : pipeline
    for (const request of requests) {
      const { data, error: err } = await api.POST('/jobs', { body: { pipeline: name, request } })
      if (err || !data?.id) return setError(errorText((err as { detail?: unknown })?.detail))
      const id = data.id
      setJobs((prev) => (prev.has(id) ? prev : new Map(prev).set(id, { status: data.status ?? 'queued', progress: 0, pipeline: name })))
      void refresh(id)
    }
  }

  const cancel = (id: number, status: string) =>
    status === 'failed'
      ? setJobs((prev) => { const next = new Map(prev); next.delete(id); return next })
      : api.DELETE('/jobs/{id}', { params: { path: { id } } })

  return (
    <div className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col items-center gap-2 px-4 pb-4">
      {jobs.size > 0 && (
        <ul className="pointer-events-auto flex w-full max-w-[960px] flex-wrap gap-2">
          {[...jobs].sort(([a], [b]) => a - b).map(([id, j], _, all) => (
            <JobChip
              key={id}
              id={id}
              job={j}
              // 1 = runs next
              place={j.status === 'queued' ? all.filter(([k, o]) => o.status === 'queued' && k <= id).length : undefined}
              onCancel={() => cancel(id, j.status)}
            />
          ))}
        </ul>
      )}
      <form
        // Text to video is tall: in a short window the bar scrolls inside rather than losing its top.
        className="pointer-events-auto max-h-[calc(100dvh-7rem)] w-full max-w-[960px] space-y-3 overflow-y-auto rounded-[10px] border bg-card p-3 shadow-lg"
        noValidate // the backend validates and its message is shown below
        onSubmit={(e) => { e.preventDefault(); submit() }}
      >
        <div className="flex flex-wrap items-center gap-2">
          <div role="radiogroup" aria-label="Mode" className="flex flex-wrap rounded-[6px] bg-muted p-0.5">
            {MODES.map((m) => (
              <button
                key={m.pipeline}
                type="button"
                role="radio"
                aria-checked={mode === m.pipeline}
                disabled={!!modeMissing(m.pipeline) && mode !== m.pipeline}
                title={modeMissing(m.pipeline) && `Needs ${modeMissing(m.pipeline)}, which is not installed`}
                className="h-6 rounded-[4px] px-2.5 text-xs font-medium whitespace-nowrap text-muted-foreground hover:text-foreground disabled:opacity-40 disabled:hover:text-muted-foreground aria-checked:bg-card aria-checked:text-foreground aria-checked:shadow-sm"
                onClick={() => onMode(m.pipeline)}
              >
                {m.label}
              </button>
            ))}
          </div>
          {ENGINES[mode] && (
            <div role="radiogroup" aria-label="Model" className="flex flex-wrap gap-0.5">
              {ENGINES[mode].map((e) => (
                <button
                  key={e.label}
                  type="button"
                  role="radio"
                  aria-checked={isEngine(e, pipeline, values) || (e.pipeline === H3.i2va && pipeline === H3.fl2va)}
                  disabled={!!engineMissing(e, missing) && !isEngine(e, pipeline, values)}
                  title={engineMissing(e, missing) ? `Needs ${engineMissing(e, missing)}, which is not installed` : e.title}
                  className="h-6 rounded-[4px] border border-transparent px-2 text-xs font-medium whitespace-nowrap text-muted-foreground hover:text-foreground disabled:opacity-40 disabled:hover:text-muted-foreground aria-checked:border-border aria-checked:text-foreground"
                  onClick={() => onEngine(e.pipeline, e.values)}
                >
                  {e.label}
                </button>
              ))}
            </div>
          )}
          {Object.keys(missing).length > 0 && (
            <button
              type="button"
              className={`h-6 px-1 text-xs font-medium underline-offset-2 hover:underline ${blocked ? 'text-destructive' : 'text-muted-foreground hover:text-foreground'}`}
              onClick={onModels}
            >
              {blocked ? `Needs ${blocked}: see Models` : 'Some models are missing'}
            </button>
          )}
          {'source' in schema.properties && (
            source === undefined ? (
              <span className="text-xs font-medium text-muted-foreground">
                {animate ? 'Pick a first frame: "Animate" in an image\'s drawer' : 'Pick an image in the gallery: use the buttons in its drawer'}
              </span>
            ) : (
              <Chip label={`${animate ? 'first' : 'from'} #${source}`} src={fileUrl(source)} onClear={() => onChange({ ...values, source: '', mask: '' })} />
            )
          )}
          {'last' in schema.properties && source !== undefined && (
            last === undefined ? (
              <span className="text-xs font-medium text-muted-foreground">Last frame (optional): "Use as last frame" in an image's drawer</span>
            ) : (
              <Chip label={`last #${last}`} src={fileUrl(last)} onClear={() => onChange({ ...values, last: '' })} />
            )
          )}
          {'references' in schema.properties && (<>
            {references.map((id, i) => (
              <Chip key={`${i}-${id}`} label={`ref ${i + 1} #${id}`} src={fileUrl(id)} onClear={() => onChange({ ...values, references: references.filter((_, j) => j !== i) })} />
            ))}
            {references.length < MAX_REFERENCES && (
              <span className="text-xs font-medium text-muted-foreground">
                {references.length === 0
                  ? referenced ? "The characters' references come first; add more from an image's drawer"
                    : 'Pick references: "Use as reference" in an image\'s drawer (up to 9, in order), or a character'
                  : `+ up to ${MAX_REFERENCES - references.length} more`}
              </span>
            )}
          </>)}
          {picturing && (
            picture !== undefined ? (
              <Chip label={`Picture 1 #${picture}`} src={fileUrl(picture)} onClear={() => onChange({ ...values, reference: '' })} />
            ) : lent ? (
              <span className="flex h-7 items-center gap-1.5 rounded-[6px] border bg-card px-1 text-xs font-medium" title="The character's first reference; remove the character or pick another image to change it">
                <img src={fileUrl(lent.references[0])} alt="" className="size-5 rounded-[3px] bg-muted object-cover" />
                Picture 1: {lent.name}
              </span>
            ) : (
              <span className="text-xs font-medium text-muted-foreground">Reference (optional): "Use as reference" in an image's drawer, or a character with references</span>
            )
          )}
          {'mask' in schema.properties && source !== undefined && (
            mask === undefined ? (
              <Button type="button" variant="secondary" size="sm" className="h-7 text-sm" onClick={onMask}>
                <Brush />
                Draw mask
              </Button>
            ) : (
              <Chip label={`mask #${mask}`} src={fileUrl(mask)} onOpen={onMask} onClear={() => onChange({ ...values, mask: '' })} />
            )
          )}
        </div>
        {panel ? (
          <AnimatePanel schema={schema} values={values} onChange={onChange} onSubmit={submit}>
            <Button type="submit" className="ml-auto" disabled={!ready}>Generate</Button>
          </AnimatePanel>
        ) : (<>
        {pictured && !prompt.startsWith(MOSS_PREFIX) && (
          <p className="text-xs text-muted-foreground" title="Added before the prompt when the job runs, once">
            Starts with: <span className="font-medium text-foreground">{MOSS_PREFIX}</span>
          </p>
        )}
        <Textarea
          aria-label="Prompt"
          autoFocus
          rows={2}
          value={prompt}
          placeholder={
            expand.on ? 'Locked tags (optional): masterpiece, score_7, @artist, …'
              : faces ? "The image's prompt (blank: tagged from the image)"
                : tagged ? "Tags before the characters' own (optional): 1girl, sitting, cherry blossoms, …"
                  : '1girl, silver hair, cherry blossoms, …'
          }
          className="max-h-48 min-h-14 resize-none text-sm"
          onChange={(e) => set('prompt', e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit() } }}
        />
        {expand.on && <ExpandControls value={expand} onChange={(v) => set('expand', v)} onSubmit={submit} />}
        {showNegative && (
          <Textarea
            aria-label="Negative prompt"
            rows={2}
            value={String(values.negative_prompt ?? '')}
            className="max-h-32 min-h-12 resize-none text-sm"
            onChange={(e) => set('negative_prompt', e.target.value)}
          />
        )}
        {'characters' in schema.properties && (
          <CharacterChips value={characters} onChange={(v) => set('characters', v)} />
        )}
        {'loras' in schema.properties && (
          <LoraChips
            value={(values.loras as LoraRef[] | undefined) ?? []}
            prompt={prompt}
            onChange={(v) => onChange(setLoras(values, v, form))}
            onPrompt={(v) => set('prompt', v)}
          />
        )}
        {'controls' in schema.properties && (
          <ControlChips
            value={(values.controls as Control[] | undefined) ?? []}
            busy={controls.busy}
            error={controls.error}
            onChange={(v) => set('controls', v)}
            onEdit={controls.onEdit}
            onSketch={controls.onSketch}
          />
        )}
        {faces && (
          <Input
            aria-label="Face prompt"
            value={String(values.face_prompt ?? '')}
            placeholder="Added for the faces: blue eyes, smile, …"
            className="h-8 text-sm"
            onChange={(e) => set('face_prompt', e.target.value)}
          />
        )}
        {'ratios' in schema.properties && (
          <RatioPicker
            ratios={values.ratios as string[] | undefined}
            legacy={legacy?.ratio}
            megapixels={values.megapixels ?? legacy?.mp}
            onChange={(v) => set('ratios', v)}
          />
        )}
        <div className="flex flex-wrap items-end gap-3">
          <Knobs schema={schema} values={values} keys={(k) => !PLACED.has(k) && (k !== 'reference_strength' || pictured)} onChange={set} />
          <Button type="button" variant="ghost" size="sm" className="text-sm" onClick={() => setShowNegative((s) => !s)}>
            <ChevronRight className={showNegative ? 'rotate-90' : ''} />
            Negative
          </Button>
          {canExpand && (
            <Button
              type="button"
              variant={expand.on ? 'secondary' : 'ghost'}
              size="sm"
              className="text-sm"
              aria-pressed={expand.on}
              onClick={() => set('expand', { ...expand, on: !expand.on })}
            >
              <Sparkles />
              Expand
            </Button>
          )}
          {'detail_faces' in schema.properties && (
            <Button
              type="button"
              variant={detail ? 'secondary' : 'ghost'}
              size="sm"
              className="text-sm"
              aria-pressed={detail}
              title="Redraw each face enlarged into a second image; the original is kept"
              onClick={() => set('detail_faces', detail ? null : {})}
            >
              <ScanFace />
              Faces
            </Button>
          )}
          {pipeline === T2I && (
            <Button
              type="button"
              variant={isTurbo(values) ? 'secondary' : 'ghost'}
              size="sm"
              className="text-sm"
              aria-pressed={isTurbo(values)}
              disabled={!isTurbo(values) && (!!missing[TURBO_MODEL] || !turboFits(values, MAX_LORAS))}
              title={missing[TURBO_MODEL]
                ? `Needs ${missing[TURBO_MODEL]}, which is not installed`
                : !turboFits(values, MAX_LORAS)
                  ? `${MAX_LORAS} LoRAs are already selected: remove one to make room for the Turbo LoRA`
                  : `The official Turbo LoRA: ${TURBO.steps} steps at CFG ${TURBO.cfg}, a few times faster`}
              onClick={() => onChange(setTurbo(values, !isTurbo(values), form))}
            >
              <Zap />
              Turbo
            </Button>
          )}
          {'upscale' in schema.properties && (
            <Button
              type="button"
              variant={values.upscale === true ? 'secondary' : 'ghost'}
              size="sm"
              className="text-sm"
              aria-pressed={values.upscale === true}
              title="Double the clip with SeedVR2 when it is done; the clip itself is kept"
              onClick={() => set('upscale', values.upscale !== true)}
            >
              <Maximize2 />
              Upscale ×2
            </Button>
          )}
          {!video && <Button type="submit" className="ml-auto" disabled={!ready}>Generate</Button>}
        </div>
        {video && (
          <AnimatePanel recipe schema={video.schema} values={video.values} onChange={video.onChange} onSubmit={submit}>
            <Button type="submit" className="ml-auto" disabled={!ready}>Generate</Button>
          </AnimatePanel>
        )}
        </>)}
        {/* The drawer's queued actions (upscale, hold) report here where there are no control chips. */}
        {!('controls' in schema.properties) && controls.error && (
          <p role="alert" className="text-xs font-medium text-destructive">{controls.error}</p>
        )}
        {error && <p role="alert" className="text-xs font-medium text-destructive">{error}</p>}
      </form>
    </div>
  )
}

/** An image the request names: thumbnail, label, and a clear button. */
function Chip({ label, src, onOpen, onClear }: { label: string; src: string; onOpen?: () => void; onClear: () => void }) {
  const body = (
    <>
      <img src={src} alt="" className="size-5 rounded-[3px] bg-muted object-cover" />
      <span>{label}</span>
    </>
  )
  return (
    <span className="flex h-7 items-center rounded-[6px] border bg-card pl-1 text-xs font-medium tabular-nums">
      {onOpen ? (
        <button type="button" className="flex h-full items-center gap-1.5 pr-1 hover:text-foreground" title="Edit mask" onClick={onOpen}>{body}</button>
      ) : (
        <span className="flex items-center gap-1.5 pr-1">{body}</span>
      )}
      <button type="button" aria-label={`Remove ${label}`} className="grid h-7 w-7 place-items-center text-muted-foreground hover:text-foreground" onClick={onClear}>
        <X className="size-3.5" />
      </button>
    </span>
  )
}

function JobChip({ id, job, place, onCancel }: { id: number; job: JobState; place?: number; onCancel: () => void }) {
  const failed = job.status === 'failed'
  const label = failed ? `failed${job.error ? `: ${job.error}` : ''}` : job.status === 'running' ? `${Math.round(job.progress * 100)}%` : `queued · ${place}`
  return (
    <li
      title={job.error ?? undefined}
      className="relative flex h-7 max-w-full items-center gap-2 overflow-hidden rounded-[6px] border bg-card pl-3 text-xs font-medium tabular-nums shadow"
    >
      <span
        aria-hidden
        className="absolute inset-y-0 left-0 bg-primary/25 transition-[width] duration-300"
        style={{ width: `${job.progress * 100}%` }}
      />
      <span className="relative text-muted-foreground">#{id} {job.pipeline?.split('.')[0]}</span>
      <span className={`relative truncate ${failed ? 'text-destructive' : ''}`}>{label}</span>
      <button
        type="button"
        aria-label={failed ? `Dismiss job ${id}` : `Cancel job ${id}`}
        className="relative grid h-7 w-7 place-items-center text-muted-foreground hover:text-foreground"
        onClick={onCancel}
      >
        <X className="size-3.5" />
      </button>
    </li>
  )
}

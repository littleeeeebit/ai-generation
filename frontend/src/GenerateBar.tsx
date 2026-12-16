import { ArrowLeft, Brush, ChevronRight, Maximize2, ScanFace, X, Zap } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { AnimatePanel } from './AnimatePanel'
import { useQuery } from '@tanstack/react-query'
import { api, charactersQuery, T2I, T2V, engineMissing, ENGINES, errorText, EXPAND_EMPTY, fileUrl, H3, H3_FORMS, I2V, isEngine, isTextMode, MAX_LORAS, MAX_REFERENCES, modeLabel, modeOf, MODES, MOSS_PREFIX, onEvent, type Control, type ExpandValue, type LoraRef, type RequestSchema } from './api'
import { CharacterChips } from './CharacterChips'
import { ControlChips } from './ControlChips'
import { Button } from './components/ui/button'
import { Icon } from './ui/icons'
import { Textarea } from './components/ui/textarea'
import { Expansion } from './ExpandControls'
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
// Anima's snapref is set by the comic renderer and the character sheet, not here (comic plan 24).
const PLACED = new Set([
  'prompt', 'negative_prompt', 'ratios', 'loras', 'expand', 'origin', 'engine', 'source', 'mask',
  'controls', 'detail_faces', 'face_prompt', 'upscale', 'characters', 'cast', 'variant', 'reference', 'snapref',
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
  // Absent, null (a copied image) or '' (the schema default) all mean an empty expansion box; a
  // schema without it (MOSS) has no box.
  const canExpand = 'expand' in schema.properties
  const ideaOf = (v: Values) => (typeof v.expand === 'object' && v.expand !== null ? (v.expand as ExpandValue) : EXPAND_EMPTY)
  const expand = ideaOf(values)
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
  // Either box says what to draw (or a character's tags do).
  const said = (v: Values, s: RequestSchema) =>
    ('expand' in s.properties && ideaOf(v).idea.trim() !== '') || String(v.prompt ?? '').trim() !== '' || tagged
  const ready = !blocked && !needs && (faces || said(values, schema)) && (!video || said(video.values, video.schema))
  const text = isTextMode(mode)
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
    // The compose panel: the sections scroll inside it and the dock (the queue, Generate) stays at
    // the bottom. On a phone the panel stacks under the gallery and scrolls with it.
    <form
      className="composer"
      noValidate // the backend validates and its message is shown below
      onSubmit={(e) => { e.preventDefault(); submit() }}
    >
      {/* `relative`: Radix's hidden native select inside takes this scroller as its containing
          block, instead of the page, which it stretched into a document scrollbar. */}
      <div className="composer-scroll scroll relative">
        <section aria-labelledby="composer-title">
        <h2 id="composer-title" className="composer-title">{isTextMode(mode) ? (mode === T2V ? '영상 생성' : '그림 생성') : modeLabel(mode)}</h2>
        <div className="flex flex-wrap items-center gap-2">
          {text ? (
            <div role="radiogroup" aria-label="모드" className="mode">
              {MODES.filter((m) => m.text).map((m) => (
                <button
                  key={m.pipeline}
                  type="button"
                  role="radio"
                  aria-checked={mode === m.pipeline}
                  disabled={!!modeMissing(m.pipeline) && mode !== m.pipeline}
                  title={modeMissing(m.pipeline) && `${modeMissing(m.pipeline)} 설치 필요`}
                  onClick={() => onMode(m.pipeline)}
                >
                  {m.label}
                </button>
              ))}
            </div>
          ) : (<>
            {/* A mode started from an image: the way back is the only mode control; another
                image's drawer is the way to a different source. */}
            <Button type="button" variant="ghost" size="sm" className="back" onClick={() => onMode(T2I)}>
              <ArrowLeft />
              {modeLabel(T2I)}
            </Button>
            <span className="text-sm font-medium">{modeLabel(mode)}</span>
          </>)}
        </div>
        {ENGINES[mode] && (
          <div className="field engine-field">
            <span className="label" id="engine-label">모델</span>
            <div role="radiogroup" aria-label="모델" aria-labelledby="engine-label" className="engines">
              {ENGINES[mode].map((e) => (
                <button
                  key={e.label}
                  type="button"
                  role="radio"
                  aria-checked={isEngine(e, pipeline, values) || (e.pipeline === H3.i2va && pipeline === H3.fl2va)}
                  disabled={!!engineMissing(e, missing) && !isEngine(e, pipeline, values)}
                  title={engineMissing(e, missing) ? `${engineMissing(e, missing)} 설치 필요` : e.title}
                  onClick={() => onEngine(e.pipeline, e.values)}
                >
                  {e.label}
                </button>
              ))}
            </div>
          </div>
          )}
        <div className="attachments chips empty:hidden">
          {source !== undefined && <Chip label={`${animate ? '첫 프레임 ' : ''}#${source}`} src={fileUrl(source)} />}
          {'last' in schema.properties && last !== undefined && (
            <Chip label={`마지막 프레임 #${last}`} src={fileUrl(last)} onClear={() => onChange({ ...values, last: '' })} />
          )}
          {'references' in schema.properties && (<>
            {references.map((id, i) => (
              <Chip key={`${i}-${id}`} label={`참조 ${i + 1} #${id}`} src={fileUrl(id)} onClear={() => onChange({ ...values, references: references.filter((_, j) => j !== i) })} />
            ))}
            {/* The count says what Generate waits for; the references come from images' drawers. */}
            <span className={`text-xs font-medium tabular-nums ${references.length === 0 && !referenced ? 'text-destructive' : 'text-muted-foreground'}`}>
              참조 {references.length}/{MAX_REFERENCES}{referenced && ' + 캐릭터'}
            </span>
          </>)}
          {picturing && (
            picture !== undefined ? (
              <Chip label={`참조 그림 #${picture}`} src={fileUrl(picture)} onClear={() => onChange({ ...values, reference: '' })} />
            ) : lent && (
              <span className="flex h-7 items-center gap-1.5 rounded-[6px] border bg-card px-1 text-xs font-medium" title="캐릭터의 첫 참조 그림">
                <img src={fileUrl(lent.references[0])} alt="" className="size-5 rounded-[3px] bg-muted object-cover" />
                참조 그림: {lent.name}
              </span>
            )
          )}
          {'mask' in schema.properties && source !== undefined && (
            mask === undefined ? (
              <Button type="button" variant="secondary" size="sm" className="h-7 text-sm" onClick={onMask}>
                <Brush />
                마스크 그리기
              </Button>
            ) : (
              <Chip label={`마스크 #${mask}`} src={fileUrl(mask)} onOpen={onMask} onClear={() => onChange({ ...values, mask: '' })} />
            )
          )}
        </div>
        </section>
        {panel ? (
          <AnimatePanel schema={schema} values={values} onChange={onChange} onSubmit={submit} />
        ) : (<>
        <section aria-label="프롬프트와 입력">
        {pictured && !prompt.startsWith(MOSS_PREFIX) && (
          <p className="text-xs text-muted-foreground" title="실행할 때 프롬프트 앞에 한 번 붙음">
            앞에 붙음: <span className="font-medium text-foreground">{MOSS_PREFIX}</span>
          </p>
        )}
        <div className="field prompt-area">
          <div className="row between">
            <label htmlFor="prompt">프롬프트</label>
            <small>{prompt.length}자</small>
          </div>
          <textarea
            id="prompt"
            aria-label="프롬프트"
            autoFocus
            rows={4}
            value={prompt}
            title={faces ? '비우면 그림에서 태그를 읽음' : undefined}
            placeholder={
              faces ? '그림의 프롬프트: 1girl, smile, …'
                : canExpand && expand.idea.trim() ? '고정 태그 (선택): masterpiece, score_7, @artist, …'
                  : tagged ? '캐릭터 태그 앞에 붙일 태그 (선택): 1girl, sitting, cherry blossoms, …'
                    : '1girl, silver hair, cherry blossoms, …'
            }
            spellCheck={false}
            onChange={(e) => set('prompt', e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit() } }}
          />
        </div>
        {canExpand && (
          <Expansion
            value={expand}
            placeholder="확장할 아이디어, 어떤 언어로든 (선택): 비 오는 밤 버스를 기다리는 소녀"
            onChange={(v) => set('expand', v)}
            onSubmit={submit}
          />
        )}
        {faces && (
          <div className="field">
            <label htmlFor="face-prompt">얼굴 프롬프트</label>
            <input
              id="face-prompt"
              aria-label="얼굴 프롬프트"
              value={String(values.face_prompt ?? '')}
              placeholder="얼굴에 더할 태그: blue eyes, smile, …"
              onChange={(e) => set('face_prompt', e.target.value)}
            />
          </div>
        )}
        {/* What joins the request as chips: characters, LoRAs (their tag suggestions under them),
            controls; one wrapping row. */}
        <div className="attachments chips">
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
        </div>
        </section>
        <section aria-labelledby="output-title">
        <div className="row between output-head">
          <div className="row"><Icon name="image-settings" className="icon" /><h3 id="output-title">출력 설정</h3></div>
        </div>
        {'ratios' in schema.properties && (
          <RatioPicker
            ratios={values.ratios as string[] | undefined}
            legacy={legacy?.ratio}
            megapixels={values.megapixels ?? legacy?.mp}
            onChange={(v) => set('ratios', v)}
          />
        )}
        <div className="knobs row">
          <Knobs schema={schema} values={values} keys={(k) => !PLACED.has(k) && (k !== 'reference_strength' || pictured)} onChange={set} />
        </div>
        </section>
        <section id="tuning" aria-label="세부 설정">
        <div className="flex flex-wrap items-center gap-1">
          <Button type="button" variant="ghost" size="sm" className="text-sm" aria-expanded={showNegative} onClick={() => setShowNegative((s) => !s)}>
            <ChevronRight className={showNegative ? 'rotate-90' : ''} />
            네거티브
          </Button>
          {'detail_faces' in schema.properties && (
            <Button
              type="button"
              variant={detail ? 'secondary' : 'ghost'}
              size="sm"
              className="text-sm"
              aria-pressed={detail}
              title="얼굴마다 크게 다시 그린 그림을 하나 더 만든다; 원본은 남는다"
              onClick={() => set('detail_faces', detail ? null : {})}
            >
              <ScanFace />
              얼굴 다듬기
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
                ? `${missing[TURBO_MODEL]} 설치 필요`
                : !turboFits(values, MAX_LORAS)
                  ? `LoRA가 이미 ${MAX_LORAS}개: 터보 LoRA 자리를 비우려면 하나를 빼세요`
                  : `공식 터보 LoRA: CFG ${TURBO.cfg}에서 ${TURBO.steps}스텝, 몇 배 빠름`}
              onClick={() => onChange(setTurbo(values, !isTurbo(values), form))}
            >
              <Zap />
              터보
            </Button>
          )}
          {'upscale' in schema.properties && (
            <Button
              type="button"
              variant={values.upscale === true ? 'secondary' : 'ghost'}
              size="sm"
              className="text-sm"
              aria-pressed={values.upscale === true}
              title="끝나면 SeedVR2로 영상을 두 배로 키운다; 원래 영상은 남는다"
              onClick={() => set('upscale', values.upscale !== true)}
            >
              <Maximize2 />
              업스케일 ×2
            </Button>
          )}
        </div>
        {showNegative && (
          <Textarea
            aria-label="네거티브 프롬프트"
            rows={3}
            value={String(values.negative_prompt ?? '')}
            className="max-h-48 min-h-16 resize-y text-sm"
            onChange={(e) => set('negative_prompt', e.target.value)}
          />
        )}
        {video && <AnimatePanel recipe schema={video.schema} values={video.values} onChange={video.onChange} onSubmit={submit} />}
        </section>
        </>)}
      </div>
      {/* What pressing Generate leads to sits with it: the queue above the button, then why it
          cannot run, then the request's error. */}
      <div className="generate-dock">
        {jobs.size > 0 && (
          <ul aria-label="작업" className="flex max-h-32 flex-wrap gap-2 overflow-y-auto">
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
        {/* The drawer's queued actions (upscale, hold) report here where there are no control chips. */}
        {!('controls' in schema.properties) && controls.error && (
          <p role="alert" className="text-xs font-medium text-destructive">{controls.error}</p>
        )}
        {error && <p role="alert" className="text-xs font-medium text-destructive">{error}</p>}
        {blocked && (
          <button type="button" id="blocker" onClick={onModels}>
            <Icon name="alert" className="icon" /><span>{blocked} 없음: 모델 화면</span>
          </button>
        )}
        <button type="submit" id="generate" className="primary" disabled={!ready} title="Ctrl + Enter"><Icon name="play" className="icon" />생성</button>
      </div>
    </form>
  )
}

/** An image the request names: thumbnail, label, and a clear button when it can be cleared. */
function Chip({ label, src, onOpen, onClear }: { label: string; src: string; onOpen?: () => void; onClear?: () => void }) {
  const body = (
    <>
      <img src={src} alt="" className="size-5 rounded-[3px] bg-muted object-cover" />
      <span>{label}</span>
    </>
  )
  return (
    <span className={`flex h-7 items-center rounded-[6px] border bg-card pl-1 text-xs font-medium tabular-nums ${onClear ? '' : 'pr-1'}`}>
      {onOpen ? (
        <button type="button" className="flex h-full items-center gap-1.5 pr-1 hover:text-foreground" title="마스크 고치기" onClick={onOpen}>{body}</button>
      ) : (
        <span className="flex items-center gap-1.5 pr-1">{body}</span>
      )}
      {onClear && (
        <button type="button" aria-label={`${label} 빼기`} className="grid h-7 w-7 place-items-center text-muted-foreground hover:text-foreground" onClick={onClear}>
          <X className="size-3.5" />
        </button>
      )}
    </span>
  )
}

// A job chip's name for its pipeline, by the pipeline's first part (any job on the server shows).
const JOB: Record<string, string> = {
  t2i: '그림', i2i: '다시 그리기', inpaint: '부분 다시 그리기', detail: '얼굴 다듬기', i2v: '움직이기', i2va: '움직이기',
  fl2va: '움직이기', t2v: '텍스트→영상', t2va: '텍스트→영상', ref2va: '텍스트→영상', upscale: '업스케일',
  control: '추출', sam: '개체 선택', video: '프레임 유지', comic: '만화', tags: '태그',
}

function JobChip({ id, job, place, onCancel }: { id: number; job: JobState; place?: number; onCancel: () => void }) {
  const failed = job.status === 'failed'
  const label = failed ? `실패${job.error ? `: ${job.error}` : ''}` : job.status === 'running' ? `${Math.round(job.progress * 100)}%` : `대기 ${place}`
  const kind = job.pipeline?.split('.')[0]
  return (
    <li
      title={job.error ?? undefined}
      className="relative flex min-h-7 max-w-full items-center gap-2 overflow-hidden rounded-[6px] border bg-card pl-3 text-xs font-medium tabular-nums shadow"
    >
      <span
        aria-hidden
        className="absolute inset-y-0 left-0 bg-primary/25 transition-[width] duration-300"
        style={{ width: `${job.progress * 100}%` }}
      />
      <span className="relative text-muted-foreground">#{id} {kind && (JOB[kind] ?? kind)}</span>
      <span className={`relative min-w-0 wrap-anywhere ${failed ? 'text-destructive' : ''}`}>{label}</span>
      <button
        type="button"
        aria-label={failed ? `작업 ${id} 닫기` : `작업 ${id} 취소`}
        className="relative grid h-7 w-7 place-items-center text-muted-foreground hover:text-foreground"
        onClick={onCancel}
      >
        <X className="size-3.5" />
      </button>
    </li>
  )
}

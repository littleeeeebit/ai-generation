import { useEffect, useRef, useState } from 'react'
import type { PreviewFrame } from './PanoramaPreview'
import { api, baseUrl, errorText, fileUrl, uploadFile, type Artifact } from './api'
import type { components } from './api/schema'
import { Button } from './components/ui/button'
import { PanoramaTimeline } from './PanoramaTimeline'
import { PanoramaImport } from './PanoramaImport'

type Camera = components['schemas']['Camera']
type Scene = Required<components['schemas']['studio__panorama__Scene']>
type Saved = { id: string; revision: number; scene: Scene }
type Capture = components['schemas']['PanoramaCapture']
type Job = components['schemas']['Job']
type Stroke = components['schemas']['Stroke']
type World = components['schemas']['WorldObject']
type Vector = [number, number, number]
const field = 'h-8 rounded-md border bg-background px-2 text-sm'
const wrap = (n: number) => ((n + 540) % 360) - 180
const statusLabel: Record<string, string> = { queued: '대기', running: '진행 중', done: '완료', failed: '실패', cancelled: '취소됨' }
const frontOrder = (scene: Scene) => Math.max(0, ...scene.stickers.map((s) => s.order ?? 0),
  ...['groups', 'raster_objects'].flatMap((key) => (scene.legacy?.painting?.[key] as { z_index?: number }[] ?? []).map((item) => item.z_index ?? 0))) + 1

/** One local Studio backend, captured on mount. Scene generations own arriving results;
 * a completed write may persist after navigation, but must not replace the new scene's draft. */
export function Panorama({ onModels }: { onModels: () => void }) {
  const [host] = useState(baseUrl)
  const generation = useRef(0)
  const [scenes, setScenes] = useState<Saved[]>([])
  const [saved, setSaved] = useState<Saved | null>(null)
  const [scene, setScene] = useState<Scene | null>(null)
  const [captures, setCaptures] = useState<Capture[]>([])
  const [captureId, setCaptureId] = useState('')
  const [history, setHistory] = useState<Saved[]>([])
  const [selected, setSelected] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [playing, setPlaying] = useState(false)
  const playbackStart = useRef(0)
  const previewLatency = useRef(0)
  const [frame, setFrame] = useState('')
  const displayedFrame = useRef(0)
  const [previewPort, setPreviewPort] = useState<BroadcastChannel | null>(null)
  const [erp, setErp] = useState('')
  const [mask, setMask] = useState('')
  const previewUrls = useRef(new Map<string, string>())
  const [tool, setTool] = useState<'look' | 'paint' | 'mask' | 'erase' | 'erase-mask'>('look')
  const [radius, setRadius] = useState(3)
  const [color, setColor] = useState('#ffffff')
  const [undo, setUndo] = useState<Scene[]>([])
  const [redo, setRedo] = useState<Scene[]>([])
  const [exports, setExports] = useState<Artifact[]>([])
  const [prompt, setPrompt] = useState('')
  const [seed, setSeed] = useState(123)
  const [steps, setSteps] = useState(25)
  const [cache, setCache] = useState(false)
  const [useMask, setUseMask] = useState(false)
  const [mode, setMode] = useState<'capture' | 'outpaint' | 'seam' | 'anyangle'>('capture')
  const [worldId, setWorldId] = useState('')
  const [reference, setReference] = useState<number | null>(null)
  const [level, setLevel] = useState(9)
  const [refine, setRefine] = useState(3)
  const [fov, setFov] = useState(0)
  const [project, setProject] = useState(true)
  const [applyMask, setApplyMask] = useState(true)
  const [strength, setStrength] = useState(1)
  const [jobs, setJobs] = useState<Job[]>([])
  const [results, setResults] = useState<Record<number, Artifact[]>>({})

  function crossViewInput(job: Job, guide: Artifact) {
    if (!saved || job.pipeline !== 'panorama.video') return null
    const rendered = JSON.parse(job.request_json).scene as Scene
    if (!rendered?.world?.length) return null
    const width = Math.floor(guide.width / 32) * 32
    const height = Math.floor(guide.height / 32) * 32
    const frames = rendered.timeline?.length ?? 1
    if (rendered.timeline?.fps !== 24 || frames < 22 || frames > 141 || frames % 17 !== 5)
      return <p>CrossView에는 24fps, 22~141프레임(17n + 5)의 카메라 영상이 필요합니다.</p>
    if (!width || !height || Math.max(width, height) > 2048 || width * height > 524288)
      return <p>CrossView에는 32픽셀 단위로 맞춘 면적이 0.5MP 이하인 카메라 영상이 필요합니다.</p>
    const sceneId = saved.id
    return <label className="grid gap-1 text-sm">원본 영상을 선택해 CrossView 새 시점 생성
      <span className="text-xs text-muted-foreground">H3 출력 {width} × {height} · {frames}프레임 · 24fps</span>
      <input aria-label="CrossView 원본 동영상" type="file" accept="video/mp4,video/webm,video/quicktime" disabled={busy}
        onChange={e => {
          const file = e.target.files?.[0]
          e.target.value = ''
          if (file) void action(async ticket => {
            const source = (await uploadFile(file, file.name, 'video')).artifact
            if (ticket !== generation.current) return
            const { error } = await api.POST('/jobs', { body: { pipeline: 'panorama.crossview', request: {
              scene_id: sceneId, source: source.id, guide: guide.id, width, height, frames, prompt: 'crossview', seed: 1234,
            } } })
            if (error) throw new Error(errorText(error.detail))
            if (ticket === generation.current) setPoll(n => n + 1)
          })
        }} />
    </label>
  }
  const [poll, setPoll] = useState(0)
  const gesture = useRef<{ x: number; y: number; before: Scene; stroke?: Stroke } | null>(null)
  const dirty = !!scene && JSON.stringify(scene) !== JSON.stringify(saved?.scene)

  useEffect(() => {
    if (!previewPort) return
    return () => { previewPort.postMessage('close'); previewPort.close() }
  }, [previewPort])

  useEffect(() => {
    if (!previewPort || !scene || !frame || displayedFrame.current !== scene.timeline.frame) return
    const state: PreviewFrame = {image:frame, index:scene.timeline.frame, length:scene.timeline.length,
      yaw:scene.camera.yaw, pitch:scene.camera.pitch}
    previewPort.onmessage = ({data}) => {
      if (data === 'ready') previewPort.postMessage(state)
      else if (data === 'closed') setPreviewPort(null)
      else if (Number.isFinite(data?.value)) {
        const {key,value} = data
        setPlaying(false)
        if (key === 'index' && Number.isInteger(value) && value >= 0 && value < scene.timeline.length) {
          setScene({...scene,timeline:{...scene.timeline,frame:value}})
        } else if ((key === 'yaw' && Math.abs(value)<=180) || (key === 'pitch' && Math.abs(value)<=90)) {
          change({...scene,camera:{...scene.camera,[key]:value}})
        }
      }
    }
    previewPort.postMessage(state)
    return () => { previewPort.onmessage = null }
  }, [previewPort, scene, frame])

  async function openPreview() {
    const channel = crypto.randomUUID()
    const port = new BroadcastChannel(channel)
    try {
      if ('__TAURI_INTERNALS__' in window) {
        const {invoke} = await import('@tauri-apps/api/core')
        await invoke('panorama_preview',{channel})
      } else if (!window.open('?panorama-preview='+channel,'_blank','popup,width=800,height=600')) {
        throw new Error('미리보기 창을 열 수 없습니다. 팝업을 허용하세요.')
      }
      setPreviewPort(port)
    } catch (e) { port.close(); setError(String(e)) }
  }

  async function request<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
    const response = await fetch(`${host}/panoramas${path}`, {
      method, headers: body instanceof FormData ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
    })
    const data = await response.json()
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
    return data
  }

  useEffect(() => {
    let mounted = true
    const ticket = generation.current
    request<Saved[]>('').then((rows) => {
      if (mounted) setScenes((current) => [...current, ...rows.filter((row) => !current.some((s) => s.id === row.id))])
    }).catch((e) => {
      if (mounted && ticket === generation.current) setError(String(e))
    })
    return () => { mounted = false; generation.current++ }
    // The backend URL is fixed for this screen's lifetime.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [host])

  useEffect(() => {
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  useEffect(() => {
    setJobs([]); setResults({})
    if (!saved) return
    let retired = false
    let timer: ReturnType<typeof setTimeout>
    const seen = new Set<number>()
    const refresh = async () => {
      try {
        const rows = await request<Job[]>(`/${saved.id}/edits`)
        if (retired) return
        setJobs(rows)
        for (const job of rows) if (job.id && job.status === 'done' && !seen.has(job.id)) {
          const response = await fetch(`${host}/jobs/${job.id}/artifacts`)
          if (!response.ok) throw new Error('생성 결과를 불러오지 못했습니다')
          const arts: Artifact[] = await response.json()
          if (retired) return
          seen.add(job.id); setResults((old) => ({ ...old, [job.id!]: arts }))
        }
      } catch (e) { if (!retired) setError(String(e)) }
      if (!retired) timer = setTimeout(refresh, 3000)
    }
    void refresh()
    return () => { retired = true; clearTimeout(timer) }
    // The selected scene, not a later render, owns the polling cycle.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [saved?.id, host, poll])

  function accept(next: Saved) {
    if (next.id !== saved?.id) { setPlaying(false); setWorldId(''); setReference(null) }
    setSaved(next); setScene(next.scene)
    setScenes((rows) => [next, ...rows.filter((row) => row.id !== next.id)])
  }

  async function open(id: string) {
    const ticket = ++generation.current
    setSaved(null); setScene(null); setCaptures([]); setCaptureId(''); setSelected(''); setExports([])
    setUndo([]); setRedo([]); setBusy(false); setError('')
    try {
      const [next, shots, versions] = await Promise.all([
        request<Saved>(`/${id}`), request<Capture[]>(`/${id}/captures`), request<Saved[]>(`/${id}/history`),
      ])
      if (ticket !== generation.current) return
      accept(next); setCaptures(shots); setCaptureId(shots.at(-1)?.id ?? ''); setHistory(versions)
    } catch (e) { if (ticket === generation.current) setError(String(e)) }
  }

  async function action(fn: (ticket: number) => Promise<void>, ticket = generation.current) {
    setBusy(true); setError('')
    try { await fn(ticket) } catch (e) { if (ticket === generation.current) setError(String(e)) }
    finally { if (ticket === generation.current) setBusy(false) }
  }

  function change(next: Scene) {
    if (scene) setUndo((rows) => [...rows.slice(-49), scene])
    const tracks = Object.fromEntries(Object.entries(next.timeline.tracks ?? {}).filter(([target]) =>
      target === 'camera' || target === 'background' || next.stickers.some(s => 'sky:'+s.id === target) || next.world.some(s => 'world:'+s.id === target)))
    setPlaying(false); setRedo([]); setScene({...next, timeline:{...next.timeline, tracks}})
  }

  async function persist(ticket: number) {
    if (!saved || !scene) throw new Error('장면을 먼저 선택하세요')
    const next = await request<Saved>(`/${saved.id}`, 'PUT', { revision: saved.revision, scene })
    if (ticket === generation.current) {
      accept(next); setHistory((rows) => [...rows, next])
    }
    return next
  }

  useEffect(() => {
    setFrame(''); setErp(''); setMask('')
    const urls = previewUrls.current
    return () => { urls.forEach(URL.revokeObjectURL); urls.clear() }
  }, [saved?.id])

  useEffect(() => {
    setMask('')
    if (!saved || !scene) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    const render = async () => {
      const queries = ['frame=true','frame=false', ...(['mask','erase-mask'].includes(tool) ? ['frame=false&mask=true'] : [])]
      const {frame: current, fps, length} = scene.timeline
      const started = performance.now()
      const elapsed = Math.floor((started + previewLatency.current - playbackStart.current) * fps / 1000)
      const index = playing ? Math.min(length-1, Math.max(current+1, elapsed)) : current
      const draft = {...scene, timeline:{...scene.timeline, frame:index}}
      try {
        const blobs = await Promise.all(queries.map(async query => {
          const response = await fetch(`${host}/panoramas/${saved.id}/preview?${query}`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
            body: JSON.stringify({ revision: saved.revision, scene: draft }),
          })
          if (!response.ok) throw new Error(JSON.stringify((await response.json()).detail))
          return response.blob()
        }))
        const show = () => {
          if (controller.signal.aborted) return
          displayedFrame.current = index
          blobs.forEach((blob,i) => {
            const key=queries[i], old=previewUrls.current.get(key), url=URL.createObjectURL(blob)
            previewUrls.current.set(key,url); [setFrame,setErp,setMask][i](url)
            if (old) URL.revokeObjectURL(old)
          })
          if (playing) {
            setScene(draft)
            if (index === scene.timeline.length-1) setPlaying(false)
          }
        }
        if (playing && !controller.signal.aborted) {
          previewLatency.current = performance.now() - started
          timer = setTimeout(show, Math.max(0, playbackStart.current + index * 1000/fps - performance.now()))
        }
        else show()
      } catch (e) { if (!controller.signal.aborted) { setPlaying(false); setError(String(e)) } }
    }
    timer = setTimeout(render, playing ? 0 : 100)
    return () => { clearTimeout(timer); controller.abort() }
  }, [host, saved, scene, tool, playing])

  async function media(file: File) {
    const form = new FormData(); form.append('file', file)
    if (!file.type.startsWith('video/') && !/\.(mp4|mov|webm)$/i.test(file.name)) return request<Artifact>('/assets', 'POST', form)
    return (await uploadFile(file,file.name,'video')).artifact
  }

  async function upload(file: File, kind: 'background' | 'sticker' | 'return') {
    await action(async (ticket) => {
      const art = await media(file)
      if (ticket !== generation.current || !scene || !saved) return
      const meta = art.kind==='video' ? JSON.parse(art.request_json) : null
      const sourceFps = meta?.source_fps ?? meta?.video.fps
      const fps = meta && scene.timeline.length===1 ? sourceFps : scene.timeline.fps
      const frames = meta && (meta.source_frames ?? Math.round(meta.video.duration * sourceFps))
      const timeline = meta ? {...scene.timeline, fps, length:Math.max(scene.timeline.length, Math.ceil(frames * fps / sourceFps - 1e-7))} : scene.timeline
      if (kind === 'return') {
        const next = dirty ? await persist(ticket) : saved
        if (ticket !== generation.current) return
        const result = await request<Saved>(`/${next.id}/reinsert`, 'POST', { revision: next.revision, capture: captureId, asset: art.id })
        if (ticket === generation.current) { accept(result); setHistory((rows) => [...rows, result]) }
      } else if (kind === 'background') {
        if (art.width !== art.height && art.width !== 2 * art.height) throw new Error('360°는 2:1, 180°는 정사각형 그림을 선택하세요')
        change({ ...scene, timeline, background: art.id, coverage: art.width === art.height ? 180 : 360 })
      } else {
        const id = crypto.randomUUID()
        change({ ...scene, timeline, stickers: [...scene.stickers, { id, asset: art.id, camera: { ...scene.camera, width: art.width, height: art.height }, opacity: 1, visible: true, order: frontOrder(scene) }] })
        setSelected(id)
      }
    })
  }

  const picker = (label: string, kind: 'background' | 'sticker' | 'return', disabled = false) => <label className={`${field} inline-flex items-center cursor-pointer ${disabled || busy ? 'pointer-events-none opacity-50' : ''}`}>
    {label}<input aria-label={label} type="file" accept={kind === 'return' ? 'image/png,image/jpeg,image/webp' : 'image/png,image/jpeg,image/webp,video/mp4,video/quicktime,video/webm'} className="sr-only" disabled={disabled || busy}
      onChange={(e) => { const file = e.target.files?.[0]; if (file) void upload(file, kind); e.target.value = '' }} />
  </label>
  const number = (label: string, value: number, onChange: (value: number) => void, min: number, max: number, step = 1) => <label key={label} className="flex flex-col gap-1 text-xs text-muted-foreground">
    {label}<input aria-label={label} type="number" className={`${field} w-24 tabular-nums text-foreground`} value={value} min={min} max={max} step={step} disabled={busy}
      onChange={(e) => { const n = e.target.valueAsNumber; if (Number.isFinite(n)) onChange(Math.max(min, Math.min(max, n))) }} />
  </label>
  const cameraFields = (camera: Camera, update: (camera: Camera) => void, prefix: string) => <div className="grid grid-cols-3 gap-2">
    {number(`${prefix} 좌우`, camera.yaw, (yaw) => update({ ...camera, yaw }), -180, 180)}
    {number(`${prefix} 상하`, camera.pitch, (pitch) => update({ ...camera, pitch }), -90, 90)}
    {number(`${prefix} 회전`, camera.roll, (roll) => update({ ...camera, roll }), -180, 180)}
    {number(`${prefix} 화각`, camera.hfov, (hfov) => update({ ...camera, hfov }), .1, Math.min(360, 179 / camera.curve), .1)}
    {camera.sampling !== 'legacy' && camera.vfov == null && number(`${prefix} 렌즈 곡률`, camera.curve,
      (curve) => update({ ...camera, curve, hfov: Math.min(camera.hfov, 179 / curve) }), 0, 1, .01)}
    {camera.vfov != null && number(`${prefix} 세로 화각`, camera.vfov, (vfov) => update({ ...camera, vfov }), .1, 179, .1)}
    {number(`${prefix} 너비`, camera.width, (width) => update({ ...camera, width }), 16, 4096, 16)}
    {number(`${prefix} 높이`, camera.height, (height) => update({ ...camera, height }), 16, 4096, 16)}
  </div>
  const sticker = scene?.stickers.find((s) => s.id === selected)
  const worldObject = scene?.world.find((obj) => obj.id === worldId)
  const vectorFields = (label: string, value: Vector, update: (v: Vector) => void, limit = 1000000) =>
    <div className="grid grid-cols-3 gap-2">{['X', 'Y', 'Z'].map((axis, index) =>
      number(`${label} ${axis}`, value[index], (n) => { const v: Vector = [...value]; v[index] = n; update(v) }, -limit, limit, .1))}</div>
  function updateWorld(patch: Partial<World>) {
    if (scene) change({ ...scene, world: scene.world.map((obj) => obj.id === worldId ? { ...obj, ...patch } : obj) })
  }
  function addWorld(obj: Partial<World>, camera?: Camera, animationSeconds = 0, mediaFps?: number) {
    if (!scene) return
    const item: World = { id: crypto.randomUUID(), position: [0, 0, 0], rotation: [0, 0, 0], scale: 1, opacity: 1, visible: true, animation_speed: 1, crop: { x0: 0, y0: 0, x1: 1, y1: 1 }, ...obj }
    const fps = scene.timeline.length === 1 ? obj.depth_fps ?? mediaFps ?? scene.timeline.fps : scene.timeline.fps
    const frames = obj.depth_times?.length || (obj.depth_frames?.length ? obj.depth_frames.length + 1 : Math.ceil(animationSeconds * fps - 1e-7))
    const end = obj.depth_times?.length && obj.depth_fps ? Math.ceil((obj.depth_times.at(-1)! + 1 / obj.depth_fps)*fps - 1e-7) : frames
    change({ ...scene, timeline: {...scene.timeline, fps, length:Math.max(scene.timeline.length,end)}, camera: camera ?? scene.camera, world: [...scene.world, item] })
    setWorldId(item.id)
  }
  const worldFile = (label: string, kind: 'mesh' | 'plane' | 'reference' | 'reconstruct') =>
    <label className={`${field} inline-flex items-center cursor-pointer`}>{label}<input type="file" aria-label={label} className="sr-only" disabled={busy}
      accept={kind === 'mesh' ? '.glb,.gltf,.obj,.stl,.ply,.splat,.ksplat,.spz,.npz' : kind === 'reference' ? 'image/png,image/jpeg,image/webp' : 'image/png,image/jpeg,image/webp,video/mp4,video/quicktime,video/webm'} onChange={(e) => {
        const file = e.target.files?.[0]; e.target.value = ''
        if (file) void action(async (ticket) => {
          const form = new FormData(); form.append('file', file)
          if (kind === 'mesh') {
            const { animations, ...geometry } = await request<{ geometry: string; depth_frames?: string[]; animations?: Record<string, number> }>('/world-assets', 'POST', form)
            if (ticket === generation.current) {
              const first = Object.entries(animations ?? {})[0]
              addWorld({...geometry, animation_clip: first?.[0]}, undefined, first?.[1])
            }
          } else {
            const art = await media(file)
            if (ticket !== generation.current) return
            if (kind === 'plane') {
              const meta = art.kind === 'video' ? JSON.parse(art.request_json) : null
              addWorld({ image: art.id, position: [0, 0, -2] }, undefined,
                meta ? meta.source_frames / meta.source_fps : 0, meta?.source_fps)
            }
            else setReference(art.id!)
          }
        })
      }} /></label>
  const isFrameEdit = mode === 'capture' || mode === 'anyangle'
  const capture = captures.find((c) => c.id === captureId)
  function finishGesture() {
    const before = gesture.current?.before
    gesture.current = null
    if (before) { setUndo((rows) => [...rows.slice(-49), before]); setRedo([]) }
  }

  return <div className="h-full overflow-y-auto px-4 pb-8 space-y-4">
    <div className="flex flex-wrap gap-2 items-center">
      <Button size="sm" disabled={busy || dirty} onClick={() => void action(async (ticket) => {
        const next = await request<Saved>('', 'POST', {})
        if (ticket === generation.current) { accept(next); setCaptures([]); setCaptureId(''); setHistory([next]); setSelected(''); setUndo([]); setRedo([]); setExports([]) }
      }, ++generation.current)}>새 파노라마</Button>
      <select aria-label="파노라마 선택" className={`${field} max-w-full`} value={saved?.id ?? ''} disabled={dirty}
        onChange={(e) => void open(e.target.value)}><option value="" disabled>파노라마 선택</option>{scenes.map((s) => <option key={s.id} value={s.id}>{s.scene.title}</option>)}</select>
      {scene && <><Button size="sm" disabled={!dirty || busy} onClick={() => void action(async (ticket) => { await persist(ticket) })}>저장</Button>
        <span className="text-xs text-muted-foreground" role="status">{busy ? '처리 중' : dirty ? '저장 안 됨' : `저장됨 · ${saved?.revision}`}</span>
        <Button size="sm" variant="outline" disabled={busy} onClick={() => void action(async (ticket) => {
          const next = await request<Saved>('', 'POST', { ...scene, upstream: null, title: `${scene.title.slice(0, 95)} 복제` })
          if (ticket === generation.current) await open(next.id)
        }, ++generation.current)}>장면 복제</Button>
        <Button size="sm" variant="outline" disabled={busy} title="원본 장면의 변경을 이어받고 개별 수정은 유지합니다" onClick={() => void action(async (ticket) => {
          const current = dirty ? await persist(ticket) : saved!
          const next = await request<Saved>(`/${current.id}/fork?revision=${current.revision}`, 'POST')
          if (ticket === generation.current) await open(next.id)
        }, ++generation.current)}>연결 복제</Button>
        {scene.upstream && <span className="text-xs text-muted-foreground">연결 원본 · {scenes.find((s) => s.id === scene.upstream?.id)?.scene.title ?? scene.upstream.id}</span>}
        <Button size="sm" variant="outline" disabled={!undo.length || busy} onClick={() => { setRedo((rows) => [scene, ...rows]); setScene(undo.at(-1)!); setUndo(undo.slice(0, -1)) }}>실행 취소</Button>
        <Button size="sm" variant="outline" disabled={!redo.length || busy} onClick={() => { setUndo((rows) => [...rows, scene]); setScene(redo[0]); setRedo(redo.slice(1)) }}>다시 실행</Button>
        <select aria-label="저장 기록" className={field} value="" disabled={busy} onChange={(e) => { const row = history.find((r) => r.revision === Number(e.target.value)); if (row) change(row.scene) }}>
          <option value="">저장 기록</option>{history.map((r) => <option key={r.revision} value={r.revision}>{r.revision} · {r.scene.title}</option>)}</select></>}
    </div>
    {error && <p role="alert" className="text-sm text-destructive wrap-anywhere">{error}</p>}
    <PanoramaImport host={host} disabled={busy || dirty} beginImport={() => {
      const ticket = ++generation.current
      return (id) => { if (ticket === generation.current) void open(id) }
    }} />
    {!scene || !saved ? <p className="text-sm text-muted-foreground">파노라마를 만들거나 선택하세요.</p> : <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_352px]">
      <section className="min-w-0 space-y-4" aria-label="파노라마 미리보기">
        <div className="flex gap-2 flex-wrap">{picker('배경 불러오기', 'background')}{picker('스티커 추가', 'sticker')}
          <Button size="sm" variant="outline" disabled={!frame} onClick={() => void openPreview()}>미리보기 창 열기</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => void action(async (ticket) => {
            const next = dirty ? await persist(ticket) : saved
            const art = await request<Artifact>(`/${next.id}/export?revision=${next.revision}`, 'POST')
            if (ticket === generation.current) setExports([art])
          })}>PNG 내보내기</Button>
          <Button size="sm" variant="outline" disabled={busy || scene.coverage !== 360} onClick={() => void action(async (ticket) => {
            const next = dirty ? await persist(ticket) : saved
            const arts = await request<Artifact[]>(`/${next.id}/seam`, 'POST', { revision: next.revision, ...scene.seam })
            if (ticket === generation.current) setExports(arts)
          })}>이음새 준비</Button>
        </div>
        <PanoramaTimeline key={saved.id} scene={scene} busy={busy} playing={playing}
          change={timeline => change({...scene, timeline})}
          seek={frame => { setPlaying(false); setScene({...scene,timeline:{...scene.timeline,frame}}) }}
          play={() => {
            if (!playing) {
              const start = scene.timeline.frame===scene.timeline.length-1 ? 0 : scene.timeline.frame
                previewLatency.current = 0
              playbackStart.current = performance.now() - start * 1000/scene.timeline.fps
              if (start !== scene.timeline.frame) setScene({...scene,timeline:{...scene.timeline,frame:start}})
            }
            setPlaying(p => !p)
          }}
          render={() => void action(async ticket => {
            setPlaying(false)
            const next = dirty ? await persist(ticket) : saved
            await request<Job>(`/${next.id}/video?revision=${next.revision}`, 'POST')
            if (ticket===generation.current) setPoll(n=>n+1)
          })} />
        <div className="relative border rounded-[10px] overflow-hidden touch-none" style={{ aspectRatio: scene.camera.width / scene.camera.height }}
          onPointerDown={(e) => { if (busy) return; e.currentTarget.setPointerCapture(e.pointerId); gesture.current = { x: e.clientX, y: e.clientY, before: scene } }}
          onPointerMove={(e) => { const g = gesture.current; if (!g) return; setScene({ ...g.before, camera: { ...g.before.camera, yaw: wrap(g.before.camera.yaw - (e.clientX - g.x) * .2), pitch: Math.max(-90, Math.min(90, g.before.camera.pitch + (e.clientY - g.y) * .2)) } }) }}
          onPointerUp={finishGesture}
          onPointerCancel={() => { gesture.current = null }}>
          {frame && <img src={frame} alt="카메라 미리보기" className="w-full h-full object-contain pointer-events-none" />}
        </div>
        <div className="flex gap-2 flex-wrap" aria-label="그리기 도구">{(['look', 'paint', 'mask', 'erase', 'erase-mask'] as const).map((t) => <Button key={t} size="sm" variant={tool === t ? 'default' : 'outline'} onClick={() => setTool(t)}>{({ look: '둘러보기', paint: '칠하기', mask: '마스크', erase: '칠 지우기', 'erase-mask': '마스크 지우기' })[t]}</Button>)}
          {number('붓 크기', radius, setRadius, .1, 45, .5)}<label className="text-xs">색<input aria-label="붓 색" type="color" value={color} onChange={(e) => setColor(e.target.value)} className="block h-8 w-12" /></label>
        </div>
        <div className="relative border rounded-[10px] overflow-hidden touch-none" style={{ aspectRatio: scene.coverage / 180 }}
          onPointerDown={(e) => {
            if (busy) return
            const rect = e.currentTarget.getBoundingClientRect()
            const point = { yaw: (e.clientX - rect.left) / rect.width * scene.coverage - scene.coverage / 2, pitch: 90 - (e.clientY - rect.top) / rect.height * 180 }
            if (tool === 'look') { change({ ...scene, camera: { ...scene.camera, ...point } }); return }
            e.currentTarget.setPointerCapture(e.pointerId)
            const stroke: Stroke = { points: [point], radius, color, opacity: 1, target: tool === 'mask' || tool === 'erase-mask' ? 'mask' : 'paint', erase: tool === 'erase' || tool === 'erase-mask' }
            gesture.current = { x: e.clientX, y: e.clientY, before: scene, stroke }
            setScene({ ...scene, strokes: [...scene.strokes, stroke] })
          }}
          onPointerMove={(e) => {
            const g = gesture.current; if (!g?.stroke || g.stroke.points.length >= 2048) return
            const rect = e.currentTarget.getBoundingClientRect()
            const point = { yaw: Math.max(-scene.coverage / 2, Math.min(scene.coverage / 2, (e.clientX - rect.left) / rect.width * scene.coverage - scene.coverage / 2)), pitch: Math.max(-90, Math.min(90, 90 - (e.clientY - rect.top) / rect.height * 180)) }
            g.stroke = { ...g.stroke, points: [...g.stroke.points, point] }
            setScene({ ...g.before, strokes: [...g.before.strokes, g.stroke] })
          }}
          onPointerUp={finishGesture}
          onPointerCancel={() => { gesture.current = null }}>
          {erp && <img src={erp} alt="펼친 파노라마" className="w-full h-full object-contain pointer-events-none" />}
          {mask && <div className="absolute inset-0 pointer-events-none opacity-50" style={{ background: 'var(--mask-overlay)', maskImage: `url(${mask})`, maskMode: 'luminance', maskSize: '100% 100%' }} />}
        </div>
        <div className="flex gap-2 flex-wrap">{exports.map((art, i) => <a className="text-sm underline" href={fileUrl(art.id!)} download={`panorama-${art.id}.png`} key={art.id}>{i === 0 ? '파노라마 PNG' : i === 1 ? '마스크 PNG' : '흐린 마스크 PNG'}</a>)}</div>
      </section>
      <aside className="min-w-0 space-y-6" aria-label="파노라마 설정">
        <section className="space-y-2"><h2 className="text-sm font-medium">장면</h2><input aria-label="파노라마 이름" className={`${field} w-full`} value={scene.title} disabled={busy} onChange={(e) => change({ ...scene, title: e.target.value })} />
          <div className="flex gap-2 items-end"><label className="text-xs">범위<select aria-label="파노라마 범위" className={`${field} block`} value={scene.coverage} disabled={busy || !!scene.background} onChange={(e) => change({ ...scene, coverage: Number(e.target.value) as 180 | 360 })}><option value={360}>360°</option><option value={180}>180°</option></select></label>
            {number('파노라마 너비', scene.width, (width) => change({ ...scene, width }), 32, scene.coverage === 180 ? 4096 : 8192, 2)}
            <label className="text-xs">배경색<input aria-label="배경색" type="color" value={scene.background_color} disabled={busy} onChange={(e) => change({ ...scene, background_color: e.target.value })} className="block h-8 w-12" /></label></div>
        </section>
        <section className="space-y-2"><h2 className="text-sm font-medium">이음새</h2><div className="flex flex-wrap gap-2">
          {number('이음새 너비', scene.seam.width, (width) => change({ ...scene, seam: { ...scene.seam, width } }), 1, Math.min(2048, scene.width))}
          {number('이음새 이동', scene.seam.offset, (offset) => change({ ...scene, seam: { ...scene.seam, offset } }), -scene.width, scene.width)}
          {number('마스크 흐림', scene.seam.blur, (blur) => change({ ...scene, seam: { ...scene.seam, blur } }), 0, 256)}
        </div></section>
        <section className="space-y-2"><h2 className="text-sm font-medium">카메라</h2>
          {!!scene.legacy?.shots?.length && <select aria-label="가져온 카메라" className={field} value="" disabled={busy} onChange={(e) => { const camera = scene.legacy?.shots?.[Number(e.target.value)]; if (camera) change({ ...scene, camera }) }}>
            <option value="">가져온 카메라</option>{scene.legacy.shots.map((_, i) => <option key={i} value={i}>{i + 1}</option>)}
          </select>}
          <label className="text-sm">카메라 투영 <select aria-label="카메라 투영" className={field} value={scene.camera.projection} onChange={(e) => change({ ...scene, camera: { ...scene.camera, projection: e.target.value as Camera['projection'] } })}>
            <option value="perspective">프레임</option><option value="erp">파노라마</option></select></label>
          {scene.camera.projection === 'erp' && <select aria-label="카메라 파노라마 범위" className={field} value={scene.camera.erp_range} onChange={(e) => change({ ...scene, camera: { ...scene.camera, erp_range: Number(e.target.value) as 180 | 360 } })}><option value={360}>360°</option><option value={180}>180°</option></select>}
          {cameraFields(scene.camera, (camera) => change({ ...scene, camera }), '카메라')}
          {vectorFields('카메라 위치', scene.camera.position, (position) => change({ ...scene, camera: { ...scene.camera, position } }))}
          <Button size="sm" disabled={busy} onClick={() => void action(async (ticket) => {
            const next = dirty ? await persist(ticket) : saved
            const shot = await request<Capture>(`/${next.id}/capture?revision=${next.revision}`, 'POST')
            if (ticket === generation.current) { setCaptures((rows) => [...rows, shot]); setCaptureId(shot.id) }
          })}>현재 뷰 캡처</Button>
        </section>
        <section className="space-y-2"><h2 className="text-sm font-medium">월드 · {scene.world.length}</h2>
          <div className="flex flex-wrap gap-2">{worldFile('3D 파일 추가', 'mesh')}{worldFile('평면 그림 추가', 'plane')}</div>
          <select aria-label="월드 개체" className={field} value={worldId} onChange={(e) => setWorldId(e.target.value)}>
            <option value="">개체 선택</option>{scene.world.map((obj, i) => <option key={obj.id} value={obj.id}>{i+1} · {obj.geometry?.split('.').at(-1)?.toUpperCase() ?? '그림'}</option>)}</select>
          {worldObject && <>{vectorFields('개체 위치', worldObject.position, (position) => updateWorld({ position }))}
            <label className="block text-sm"><input type="checkbox" checked={worldObject.visible} onChange={(e) => updateWorld({ visible: e.target.checked })} /> 개체 표시</label>
            {worldObject.geometry && /\.(glb|gltf)$/.test(worldObject.geometry) && <>
              <label className="grid gap-1 text-xs">애니메이션 클립<input className={field} value={worldObject.animation_clip ?? ''} onChange={e => updateWorld({animation_clip:e.target.value || null})} /></label>
              {number('애니메이션 속도', worldObject.animation_speed ?? 1, animation_speed=>updateWorld({animation_speed}), .01, 16, .01)}
            </>}
            {worldObject.image && <>
              <div className="grid grid-cols-2 gap-2">{(['x0','y0','x1','y1'] as const).map((key) => number(`자르기 ${key}`, worldObject.crop![key], (v) => updateWorld({ crop: { ...worldObject.crop!, [key]: v } }), 0, 1, .01))}</div>
              <label className="text-sm"><input type="checkbox" checked={!!worldObject.lens} onChange={(e) => updateWorld({ lens: e.target.checked ? { hfov: 90, curve: 1 } : null })} /> 곡면 렌즈</label>
              {worldObject.lens && <div className="flex gap-2">{number('개체 렌즈 화각', worldObject.lens.hfov, (hfov) => updateWorld({ lens: { ...worldObject.lens!, hfov } }), .1, Math.min(360, 179/worldObject.lens.curve), .1)}
                {number('개체 렌즈 곡률', worldObject.lens.curve, (curve) => updateWorld({ lens: { hfov: Math.min(worldObject.lens!.hfov, 179/curve), curve } }), 0, 1, .01)}</div>}</>}
            <div className="grid grid-cols-3 gap-2">{['좌우', '상하', '회전'].map((name, i) => number(`개체 ${name}`, worldObject.rotation[i], (v) => {
              const rotation: Vector = [...worldObject.rotation]; rotation[i] = v; updateWorld({ rotation })
            }, i === 1 ? -90 : -180, i === 1 ? 90 : 180))}</div>
            <div className="flex gap-2">{number('개체 크기', worldObject.scale, (scale) => updateWorld({ scale }), .001, 1000000, .1)}
              {number('개체 불투명도', worldObject.opacity, (opacity) => updateWorld({ opacity }), 0, 1, .05)}</div>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => change({ ...scene, world: scene.world.filter((obj) => obj.id !== worldId) })}>개체 제거</Button></>}
        </section>
        <section className="space-y-2"><h2 className="text-sm font-medium">사진으로 월드 만들기 · MoGe 3</h2>
          {worldFile('원본 사진', 'reconstruct')}{reference && <span className="ml-2 text-xs">#{reference}</span>}
          <div className="grid grid-cols-3 gap-2">{number('해상도 단계', level, setLevel, 0, 9)}{number('정밀화 횟수', refine, setRefine, 0, 10)}
            {number('원본 화각 · 0 자동', fov, setFov, 0, 178, .1)}</div>
          <label className="block text-sm"><input type="checkbox" checked={project} onChange={(e) => setProject(e.target.checked)} /> 카메라 투영 적용</label>
          <label className="block text-sm"><input type="checkbox" checked={applyMask} onChange={(e) => setApplyMask(e.target.checked)} /> 유효 영역 마스크 적용</label>
          <Button size="sm" disabled={!reference || busy} onClick={() => void action(async (ticket) => {
            const next = dirty ? await persist(ticket) : saved
            const response = await fetch(`${host}/jobs`, { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({
              pipeline: 'panorama.reconstruct', request: { source: reference, scene_id: next.id, resolution_level: level, refine_steps: refine, fov_x: fov, force_projection: project, apply_mask: applyMask },
            }) })
            if (!response.ok) throw new Error(JSON.stringify((await response.json()).detail))
            if (ticket === generation.current) setPoll((n) => n+1)
          })}>월드 복원</Button>
        </section>
        <section className="space-y-2"><h2 className="text-sm font-medium">스카이 스티커 · {scene.stickers.length}</h2>
          <select aria-label="스티커 선택" className={`${field} w-full`} value={selected} onChange={(e) => setSelected(e.target.value)}><option value="">스티커 선택</option>{scene.stickers.map((s, i) => <option key={s.id} value={s.id}>{i + 1} · #{s.asset}</option>)}</select>
          {sticker && <>{cameraFields(sticker.camera!, (camera) => change({ ...scene, stickers: scene.stickers.map((s) => s.id === selected ? { ...s, camera } : s) }), '스티커')}
            {number('불투명도', sticker.opacity, (opacity) => change({ ...scene, stickers: scene.stickers.map((s) => s.id === selected ? { ...s, opacity } : s) }), 0, 1, .05)}
            {sticker.crop && <div className="grid grid-cols-2 gap-2">{(['x0', 'y0', 'x1', 'y1'] as const).map((key) => number(`자르기 ${key}`, sticker.crop![key] ?? (key.endsWith('1') ? 1 : 0), (value) => change({ ...scene, stickers: scene.stickers.map((s) => s.id === selected ? { ...s, crop: { ...s.crop, [key]: value } } : s) }), 0, 1, .01))}</div>}
            <div className="flex gap-2"><Button size="sm" variant="outline" disabled={busy} onClick={() => change({ ...scene, stickers: [...scene.stickers.filter((s) => s.id !== selected), { ...sticker, order: frontOrder(scene) }] })}>맨 앞으로</Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => change({ ...scene, stickers: scene.stickers.filter((s) => s.id !== selected) })}>스티커 제거</Button></div></>}
        </section>
        <section className="space-y-2"><h2 className="text-sm font-medium">캡처와 되넣기</h2>
          <select aria-label="캡처 선택" className={`${field} w-full`} value={captureId} onChange={(e) => setCaptureId(e.target.value)}><option value="">캡처 선택</option>{captures.map((c, i) => <option key={c.id} value={c.id}>{i + 1} · 장면 {c.revision}</option>)}</select>
          {capture && <><img className="w-full rounded-md" src={fileUrl(capture.image)} alt="저장된 캡처" />{picker('수정한 그림 되넣기', 'return')}
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void action(async (ticket) => {
              const next = dirty ? await persist(ticket) : saved
              const result = await request<Saved>(`/${next.id}/reinsert`, 'POST', { revision: next.revision, capture: capture.id, asset: capture.image })
              if (ticket === generation.current) { accept(result); setHistory((rows) => [...rows, result]) }
            })}>원본 캡처 되넣기</Button></>}
          <Button size="sm" variant="outline" disabled={busy} onClick={() => void action(async (ticket) => {
            if (dirty) await persist(ticket)
            if (ticket === generation.current) onModels()
          })}>모델 관리</Button>
        </section>
        <section className="space-y-2"><h2 className="text-sm font-medium">Qwen-Image 2.1 수정</h2>
          <select aria-label="수정 방식" className={`${field} w-full`} value={mode} onChange={(e) => {
            setMode(e.target.value as typeof mode)
            if (e.target.value === 'anyangle' && !prompt) setPrompt('Change the camera angle from <image2> to <image1>.')
          }}><option value="capture">캡처 수정</option><option value="anyangle">새 시점 채우기 · AnyAngle</option><option value="outpaint">360° 배경 채우기</option><option value="seam">이음새 수정</option></select>
          {mode === 'anyangle' && <>{worldFile('시점 참조 사진', 'reference')}{reference && <span className="ml-2 text-xs">#{reference}</span>}
            {jobs.some((j) => j.pipeline === 'panorama.reconstruct') && <select aria-label="복원에 사용한 사진" className={field} value={reference ?? ''} onChange={(e) => setReference(Number(e.target.value) || null)}><option value="">복원에 사용한 사진</option>
              {[...new Set(jobs.filter((j) => j.pipeline === 'panorama.reconstruct').map((j) => Number(JSON.parse(j.request_json).source)))].map((id) => <option key={id} value={id}>#{id}</option>)}</select>}
            {number('AnyAngle 강도', strength, setStrength, 0, 2, .05)}</>}
          <textarea aria-label="수정 프롬프트" className="min-h-24 w-full rounded-md border bg-background p-2 text-sm" value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          <div className="flex gap-2">{number('시드', seed, setSeed, 0, 2147483647)}{number('단계', steps, setSteps, 1, 100)}</div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={useMask} onChange={(e) => setUseMask(e.target.checked)} disabled={mode === 'seam'} />{mode === 'anyangle' ? '빈 영역과 마스크만 채우기' : '그린 마스크만 수정'}</label>
          <label className="flex items-center gap-2 text-sm" title="10GB GPU에서 2MP 이하만 지원합니다. 더 큰 그림은 캐시를 끄세요."><input type="checkbox" checked={cache} onChange={(e) => setCache(e.target.checked)} />조건 캐시 실험 · 2MP 이하</label>
          <Button size="sm" disabled={busy || !prompt.trim() || (isFrameEdit && !capture) || (mode === 'anyangle' && !reference) || (!isFrameEdit && scene.coverage !== 360)} onClick={() => void action(async (ticket) => {
            const next = dirty ? await persist(ticket) : saved
            if (ticket !== generation.current) return
            await request<Job>(`/${next.id}/generate`, 'POST', { revision: next.revision, capture: captureId || null, prompt, seed, steps, cache, mode, use_mask: useMask,
              ...(mode === 'anyangle' && { reference, adapter_strength: strength }) })
            if (ticket === generation.current) setPoll((n) => n + 1)
          })}>수정 생성</Button>
          {jobs.slice().reverse().map((job) => <div key={job.id} className="rounded-md border p-2 space-y-2 text-xs">
            <div className="flex justify-between gap-2"><span>#{job.id} · {statusLabel[job.status] ?? job.status} · {Math.round(job.progress * 100)}%</span>
              {['queued', 'running'].includes(job.status) && <button type="button" aria-label={`작업 ${job.id} 취소`} className="underline" onClick={() => void action(async () => { const response = await fetch(`${host}/jobs/${job.id}`, { method: 'DELETE' }); if (!response.ok) throw new Error('취소하지 못했습니다') })}>취소</button>}</div>
            {job.error && <p className="text-destructive wrap-anywhere">{job.error}</p>}
            {['panorama.video', 'panorama.crossview'].includes(job.pipeline) && ['cancelled', 'failed'].includes(job.status) &&
              <Button size="sm" variant="outline" disabled={busy} aria-label={`작업 ${job.id} 다시 렌더링`} onClick={() => void action(async (ticket) => {
                const { error } = await api.POST('/jobs', { body: { pipeline: job.pipeline, request: JSON.parse(job.request_json) } })
                if (error) throw new Error(errorText(error.detail))
                if (ticket === generation.current) setPoll(n => n + 1)
              })}>원래 설정으로 다시 렌더링</Button>}
            {results[job.id!]?.map((art) => art.kind === 'video' ? <div key={art.id}>
              <video aria-label="렌더링한 동영상" className="w-full" controls src={fileUrl(art.id!)} />
              {crossViewInput(job, art)}
            </div> : <div key={art.id} className="space-y-2"><img src={fileUrl(art.id!)} alt={`수정 결과 ${job.id}`} className="w-full rounded-md" />
              <Button size="sm" variant="outline" disabled={busy} onClick={() => void action(async (ticket) => {
                const params = JSON.parse(job.request_json)
                if (job.pipeline === 'panorama.reconstruct') {
                  const output = JSON.parse(art.request_json)
                  const scale = Math.min(1, 4096 / Math.max(art.width, art.height))
                  addWorld({ geometry: output.geometry, depth_frames: output.depth_frames, depth_fps: output.depth_fps, depth_times: output.depth_times }, { ...scene.camera, projection: 'perspective', sampling: 'modern', position: [0,0,0], yaw: 0, pitch: 0, roll: 0, curve: 1, vfov: null, hfov: output.hfov, width: Math.max(16, Math.round(art.width*scale)), height: Math.max(16, Math.round(art.height*scale)) })
                  setReference(params.source)
                } else if (params.mode === 'capture' || params.mode === 'anyangle') {
                  const next = dirty ? await persist(ticket) : saved
                  if (ticket !== generation.current) return
                  const returned = await request<Saved>(`/${next.id}/reinsert`, 'POST', { revision: next.revision, capture: params.capture_id, asset: art.id })
                  if (ticket === generation.current) { accept(returned); setHistory((rows) => [...rows, returned]) }
                } else {
                  const next = await request<Saved>('', 'POST', { ...scene, upstream: null, legacy: null, title: `${scene.title.slice(0, 95)} 결과`, background: art.id, coverage: 360, width: art.width, stickers: [], strokes: [], world: [] })
                  if (ticket === generation.current) await open(next.id)
                }
              }, ['seam', 'outpaint'].includes(JSON.parse(job.request_json).mode) ? ++generation.current : generation.current)}>{job.pipeline === 'panorama.reconstruct' ? '복원한 월드 배치' : ['capture','anyangle'].includes(JSON.parse(job.request_json).mode) ? '수정 결과 되넣기' : '결과로 새 장면'}</Button>
            </div>)}
          </div>)}
        </section>
      </aside>
    </div>}
  </div>
}

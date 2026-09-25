import { useQuery } from '@tanstack/react-query'
import { Brush, Eraser, FlipHorizontal2, Loader2, MousePointerClick, Trash2, Undo2, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, fileUrl, onEvent, uploadFile } from './api'
import { Button } from './components/ui/button'

type Tool = 'brush' | 'eraser' | 'sam'
type Point = { x: number; y: number; positive: boolean }
type Snapshot = { paint: ImageData; sam: ImageData; points: Point[] }

const UNDO = 30

/** The mask overlay's colour, from the theme (DESIGN.md `mask-overlay`). Only alpha is exported. */
const token = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim()

/**
 * Full-screen mask painter over one source image. Two layers at the source's own resolution:
 * what the brush painted, and the object SAM picked from the clicked points (replaced by every
 * new SAM result). The mask is their union; "Use mask" uploads it as a `mask` artifact.
 */
export function MaskEditor({ source, mask, onDone, onClose }: {
  source: number
  mask?: number
  onDone: (mask: number) => void
  onClose: () => void
}) {
  const art = useQuery({
    queryKey: ['artifact', source],
    queryFn: async () => (await api.GET('/artifacts/{id}', { params: { path: { id: source } } })).data!,
  })
  const w = art.data?.width ?? 0
  const h = art.data?.height ?? 0
  const paint = useRef<HTMLCanvasElement>(null)
  const sam = useRef<HTMLCanvasElement>(null)
  const [tool, setTool] = useState<Tool>('brush')
  // Until the user picks one, the brush is 1/24 of the image's long side.
  const [picked, setSize] = useState<number | null>(null)
  const size = picked ?? Math.max(8, Math.round(Math.max(w, h) / 24))
  const [points, setPoints] = useState<Point[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [cursor, setCursor] = useState<{ x: number; y: number; scale: number } | null>(null)
  const undo = useRef<Snapshot[]>([])
  const last = useRef<{ x: number; y: number } | null>(null)
  const created = useRef(new Map<number, number>()) // job id -> artifact id, from events

  const ctx = (c: React.RefObject<HTMLCanvasElement | null>) => c.current!.getContext('2d', { willReadFrequently: true })!

  // Size the canvases once the source's size is known; draw an existing mask into the paint layer.
  useEffect(() => {
    if (!w || !h || mask === undefined) return
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => fromMask(paint, img)
    img.src = fileUrl(mask)
  }, [w, h, mask])

  // SAM results arrive as events; remember them, since one can beat the POST's response.
  useEffect(() => onEvent((e) => { if (e.type === 'artifact.created') created.current.set(e.job_id, e.id) }), [])

  /** A white-on-black mask image -> this layer, in the overlay colour. */
  function fromMask(layer: React.RefObject<HTMLCanvasElement | null>, img: HTMLImageElement) {
    const off = document.createElement('canvas')
    off.width = w
    off.height = h
    const o = off.getContext('2d')!
    o.drawImage(img, 0, 0, w, h)
    const src = o.getImageData(0, 0, w, h).data
    const c = ctx(layer)
    const out = c.createImageData(w, h)
    const [r, g, b] = rgb(token('--mask-overlay'))
    for (let i = 0; i < src.length; i += 4) {
      if (src[i] < 128) continue
      out.data[i] = r
      out.data[i + 1] = g
      out.data[i + 2] = b
      out.data[i + 3] = 255
    }
    c.putImageData(out, 0, 0)
  }

  const snapshot = useCallback(() => {
    if (!paint.current || !sam.current) return
    undo.current.push({ paint: ctx(paint).getImageData(0, 0, w, h), sam: ctx(sam).getImageData(0, 0, w, h), points })
    if (undo.current.length > UNDO) undo.current.shift()
  }, [w, h, points])

  function back() {
    const s = undo.current.pop()
    if (!s) return
    ctx(paint).putImageData(s.paint, 0, 0)
    ctx(sam).putImageData(s.sam, 0, 0)
    setPoints(s.points)
  }

  function clear() {
    snapshot()
    ctx(paint).clearRect(0, 0, w, h)
    ctx(sam).clearRect(0, 0, w, h)
    setPoints([])
  }

  /** The union of both layers as alpha, 0 or 255. */
  function union(): Uint8ClampedArray {
    const a = ctx(paint).getImageData(0, 0, w, h).data
    const b = ctx(sam).getImageData(0, 0, w, h).data
    const out = new Uint8ClampedArray(w * h)
    for (let i = 0; i < out.length; i++) out[i] = a[i * 4 + 3] > 0 || b[i * 4 + 3] > 0 ? 255 : 0
    return out
  }

  function invert() {
    snapshot()
    const m = union()
    const c = ctx(paint)
    const out = c.createImageData(w, h)
    const [r, g, b] = rgb(token('--mask-overlay'))
    for (let i = 0; i < m.length; i++) {
      if (m[i]) continue
      out.data.set([r, g, b, 255], i * 4)
    }
    c.putImageData(out, 0, 0)
    ctx(sam).clearRect(0, 0, w, h)
    setPoints([])
  }

  /** Client coordinates -> source pixels, and how many screen px one source px is. */
  function at(e: React.PointerEvent) {
    const r = paint.current!.getBoundingClientRect()
    return { x: ((e.clientX - r.left) * w) / r.width, y: ((e.clientY - r.top) * h) / r.height, scale: r.width / w }
  }

  function stroke(to: { x: number; y: number }) {
    const c = ctx(paint)
    c.globalCompositeOperation = tool === 'eraser' ? 'destination-out' : 'source-over'
    c.strokeStyle = c.fillStyle = token('--mask-overlay')
    c.lineWidth = size
    c.lineCap = c.lineJoin = 'round'
    const from = last.current ?? to
    c.beginPath()
    c.moveTo(from.x, from.y)
    c.lineTo(to.x, to.y)
    c.stroke()
    last.current = to
    if (tool === 'eraser') { // the eraser takes SAM's object away too
      const s = ctx(sam)
      s.globalCompositeOperation = 'destination-out'
      s.lineWidth = size
      s.lineCap = s.lineJoin = 'round'
      s.beginPath()
      s.moveTo(from.x, from.y)
      s.lineTo(to.x, to.y)
      s.stroke()
      s.globalCompositeOperation = 'source-over'
    }
  }

  async function click(p: Point) {
    const next = [...points, p]
    snapshot()
    setPoints(next)
    setBusy('Selecting…')
    setError(null)
    try {
      const { data, error: err } = await api.POST('/jobs', { body: { pipeline: 'sam.mask', request: { source, points: next } } })
      if (err || !data?.id) throw new Error(JSON.stringify((err as { detail?: unknown })?.detail ?? 'SAM request failed'))
      const id = await artifactOf(data.id)
      const img = new Image()
      img.crossOrigin = 'anonymous'
      await new Promise((ok, fail) => { img.onload = ok; img.onerror = fail; img.src = fileUrl(id) })
      ctx(sam).clearRect(0, 0, w, h)
      fromMask(sam, img)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(null)
    }
  }

  /** The artifact a job made: from the event buffer, else once the job is done. */
  async function artifactOf(job: number): Promise<number> {
    for (;;) {
      const id = created.current.get(job)
      if (id !== undefined) return id
      const { data } = await api.GET('/jobs/{id}', { params: { path: { id: job } } })
      if (data?.status === 'failed' || data?.status === 'cancelled') throw new Error(data.error ?? `SAM job ${data.status}`)
      await new Promise((r) => setTimeout(r, 150))
    }
  }

  async function use() {
    setBusy('Saving…')
    setError(null)
    try {
      const m = union()
      const off = document.createElement('canvas')
      off.width = w
      off.height = h
      const o = off.getContext('2d')!
      const out = o.createImageData(w, h)
      for (let i = 0; i < m.length; i++) out.data.set([m[i], m[i], m[i], 255], i * 4)
      o.putImageData(out, 0, 0)
      const blob = await new Promise<Blob>((ok) => off.toBlob((b) => ok(b!), 'image/png'))
      const r = await uploadFile(blob, 'mask.png', 'mask', source)
      onDone(r.artifact.id!)
    } catch (e) {
      setError((e as Error).message)
      setBusy(null)
    }
  }

  // Keys: [ ] brush size, B E S tools, Ctrl+Z undo, Esc closes.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      else if (e.key === '[') setSize(Math.max(2, Math.round(size / 1.25)))
      else if (e.key === ']') setSize(Math.min(1024, Math.round(size * 1.25)))
      else if (e.key === 'b') setTool('brush')
      else if (e.key === 'e') setTool('eraser')
      else if (e.key === 's') setTool('sam')
      else if (e.key === 'z' && (e.ctrlKey || e.metaKey)) back()
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  const tools: [Tool, string, typeof Brush][] = [['brush', 'Brush', Brush], ['eraser', 'Eraser', Eraser], ['sam', 'Select object', MousePointerClick]]
  return (
    <div role="dialog" aria-modal aria-label="Mask editor" className="fixed inset-0 z-50 flex flex-col bg-background">
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-2">
        <h2 className="mr-2 text-base font-semibold">Mask · #{source}</h2>
        <div role="radiogroup" aria-label="Tool" className="flex rounded-[6px] bg-muted p-0.5">
          {tools.map(([t, label, Icon]) => (
            <button
              key={t}
              type="button"
              role="radio"
              aria-checked={tool === t}
              title={`${label} (${t[0].toUpperCase()})`}
              className="flex h-7 items-center gap-1.5 rounded-[4px] px-2.5 text-sm font-medium text-muted-foreground hover:text-foreground aria-checked:bg-card aria-checked:text-foreground aria-checked:shadow-sm"
              onClick={() => setTool(t)}
            >
              <Icon className="size-4" />
              {label}
            </button>
          ))}
        </div>
        {tool === 'sam' ? (
          <span className="text-xs font-medium text-muted-foreground">Click adds the object · Alt-click excludes</span>
        ) : (
          <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            Size
            <input type="range" min={2} max={Math.max(64, Math.round(Math.max(w, h) / 4))} value={size} onChange={(e) => setSize(Number(e.target.value))} className="w-32" />
            <span className="w-10 tabular-nums">{size}px</span>
          </label>
        )}
        <Button type="button" variant="ghost" size="sm" className="text-sm" onClick={back} title="Undo (Ctrl+Z)"><Undo2 />Undo</Button>
        <Button type="button" variant="ghost" size="sm" className="text-sm" onClick={invert}><FlipHorizontal2 />Invert</Button>
        <Button type="button" variant="ghost" size="sm" className="text-sm" onClick={clear}><Trash2 />Clear</Button>
        <div className="ml-auto flex items-center gap-2">
          {busy && <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground"><Loader2 className="size-3.5 animate-spin" />{busy}</span>}
          {error && <span role="alert" className="max-w-80 truncate text-xs font-medium text-destructive" title={error}>{error}</span>}
          <Button type="button" variant="ghost" size="sm" className="text-sm" onClick={onClose}><X />Cancel</Button>
          <Button type="button" size="sm" className="text-sm" disabled={busy !== null || !w} onClick={use}>Use mask</Button>
        </div>
      </div>
      <div className="grid min-h-0 flex-1 place-items-center p-4">
        {w > 0 && (
          <div
            className="relative touch-none select-none"
            style={{ aspectRatio: `${w} / ${h}`, width: `min(100%, calc((100vh - 5.5rem) * ${w / h}))` }}
            onPointerDown={(e) => {
              const p = at(e)
              if (tool === 'sam') return void (busy || click({ x: Math.round(p.x), y: Math.round(p.y), positive: !e.altKey }))
              e.currentTarget.setPointerCapture(e.pointerId)
              snapshot()
              last.current = null
              stroke(p)
            }}
            onPointerMove={(e) => {
              const p = at(e)
              setCursor(p)
              if (e.buttons === 1 && tool !== 'sam' && last.current) stroke(p)
            }}
            onPointerUp={() => { last.current = null }}
            onPointerLeave={() => setCursor(null)}
          >
            <img src={fileUrl(source)} alt={`Image ${source}`} draggable={false} className="absolute inset-0 size-full rounded-[6px]" />
            <canvas ref={sam} width={w} height={h} className="absolute inset-0 size-full opacity-50" />
            <canvas ref={paint} width={w} height={h} className="absolute inset-0 size-full opacity-50" />
            {points.map((p, i) => (
              <span
                key={i}
                aria-hidden
                className="absolute size-3 -translate-1/2 rounded-full border-2 border-background"
                style={{ left: `${(p.x / w) * 100}%`, top: `${(p.y / h) * 100}%`, background: `var(${p.positive ? '--mask-point-add' : '--mask-point-remove'})` }}
              />
            ))}
            {cursor && tool !== 'sam' && (
              <span
                aria-hidden
                className="pointer-events-none absolute -translate-1/2 rounded-full border border-foreground/80"
                style={{ left: `${(cursor.x / w) * 100}%`, top: `${(cursor.y / h) * 100}%`, width: size * cursor.scale, height: size * cursor.scale }}
              />
            )}
          </div>
        )}
      </div>
    </div>
  )
}

/** A CSS colour -> [r, g, b], through a canvas so any syntax the theme uses works. */
function rgb(color: string): [number, number, number] {
  const c = document.createElement('canvas').getContext('2d')!
  c.fillStyle = color || '#fff'
  c.fillRect(0, 0, 1, 1)
  const [r, g, b] = c.getImageData(0, 0, 1, 1).data
  return [r, g, b]
}

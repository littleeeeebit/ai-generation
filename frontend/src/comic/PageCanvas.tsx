import type Konva from 'konva'
import { Maximize, ZoomIn, ZoomOut } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Circle, Group, Image as KonvaImage, Layer, Rect, Stage, Text, Transformer } from 'react-konva'
import { Button } from '../components/ui/button'
import { bounds, clampBox, clampPoint, H, W, type Box, type Page, type Point } from './doc'

export type Target = { kind: 'panel' | 'bubble' | 'sfx'; id: string }
/** A change the canvas made to one object, committed once at the end of a drag or a resize. */
export type Change =
  | { kind: 'panel'; id: string; box: Box }
  | { kind: 'bubble'; id: string; box?: Box; tail?: Point }
  | { kind: 'sfx'; id: string; x: number; y: number; size?: number; rotation?: number }

/** Decode an SVG string into an image; the previous one stays on screen until the next is ready.
 *  `decode()` resolves once the SVG's embedded fonts have loaded, so text is never drawn in a
 *  fallback face. */
function useSvgImage(svg: string | null) {
  const [image, setImage] = useState<HTMLImageElement | null>(null)
  useEffect(() => {
    if (!svg) return
    const url = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }))
    const img = new Image()
    let live = true
    img.src = url
    img.decode().then(() => { if (live) setImage(img) }, () => {}).finally(() => URL.revokeObjectURL(url))
    return () => { live = false }
  }, [svg])
  return image
}

const RING = '#e5e5e5'
const FAINT = 'rgba(0,0,0,0.25)' // an empty line or SFX: drawn nowhere, but still findable
const ZOOMS = [1, 1.5, 2, 3, 4]
const toBox = (n: Konva.Node): Box => ({ x: n.x() / W, y: n.y() / H, w: (n.width() * n.scaleX()) / W, h: (n.height() * n.scaleY()) / H })

/**
 * The page as the backend draws it (its canonical SVG, shown as one image), with a region over
 * each document object, in page pixels. A press selects; the selected object drags and resizes
 * (an SFX also rotates), its bubble's tail tip drags, each committed once when the gesture ends
 * and kept inside the page. The wheel zooms at the pointer and a zoomed page pans by dragging its
 * empty parts; arrow keys nudge the selection (Shift: ten times as far). The inspector has a field
 * for every one of these.
 */
export function PageCanvas({ svg, page, width, selected, badges, onSelect, onChange }: {
  svg: string | null
  page: Page
  width: number
  selected: Target | null
  badges: Record<string, string> // panel id -> a short state label drawn on its frame
  onSelect: (t: Target | null) => void
  onChange: (c: Change) => void
}) {
  const image = useSvgImage(svg)
  const fit = width / W
  const height = Math.round(H * fit)
  const [view, setView] = useState({ zoom: 1, x: 0, y: 0 })
  const scale = fit * view.zoom
  const stage = useRef<Konva.Stage>(null)
  const transformer = useRef<Konva.Transformer>(null)

  useEffect(() => {
    const node = selected && stage.current?.findOne((n: Konva.Node) => n.id() === selected.id)
    transformer.current?.nodes(node ? [node] : [])
  }, [selected, page])

  const zoomTo = (zoom: number, at = { x: width / 2, y: height / 2 }) => {
    zoom = Math.min(Math.max(zoom, 1), ZOOMS[ZOOMS.length - 1])
    if (zoom === 1) return setView({ zoom: 1, x: 0, y: 0 })
    const k = (fit * zoom) / scale // the page point under `at` stays there
    setView({ zoom, x: at.x - (at.x - view.x) * k, y: at.y - (at.y - view.y) * k })
  }

  const nudge = (dx: number, dy: number) => {
    if (selected?.kind === 'panel') {
      const p = page.panels.find((q) => q.id === selected.id)
      if (p) { const b = bounds(p.polygon); onChange({ kind: 'panel', id: p.id, box: clampBox({ ...b, x: b.x + dx, y: b.y + dy }) }) }
    } else if (selected?.kind === 'bubble') {
      const b = page.bubbles.find((q) => q.id === selected.id)
      if (b) onChange({ kind: 'bubble', id: b.id, box: clampBox({ ...b.box, x: b.box.x + dx, y: b.box.y + dy }) })
    } else if (selected?.kind === 'sfx') {
      const s = page.sfx.find((q) => q.id === selected.id)
      if (s) { const [x, y] = clampPoint([s.x + dx, s.y + dy]); onChange({ kind: 'sfx', id: s.id, x, y }) }
    }
  }

  const outline = (id: string, empty = false) =>
    selected?.id === id ? { stroke: RING, strokeWidth: 2, dash: [6, 4], strokeScaleEnabled: false }
    : empty ? { stroke: FAINT, strokeWidth: 1, dash: [4, 4], strokeScaleEnabled: false } : {}
  const pick = (t: Target) => ({
    id: t.id,
    draggable: true, // a press selects, so one gesture picks and drags
    dragDistance: 4, // a click that wobbles is not a move
    onMouseDown: () => onSelect(t),
    onTap: () => onSelect(t),
  })
  /** The box a resize ended at; the node's scale goes back to 1 (the new size comes as props). */
  const resized = (n: Konva.Node) => {
    const box = toBox(n)
    n.scale({ x: 1, y: 1 })
    return box
  }
  const last = ZOOMS[ZOOMS.length - 1]

  return (
    <div className="flex flex-col items-center gap-2">
      <div className="flex items-center gap-1 self-end">
        <Button size="icon" variant="ghost" className="size-7" aria-label="Zoom out" disabled={view.zoom <= 1}
          onClick={() => zoomTo([...ZOOMS].reverse().find((z) => z < view.zoom) ?? 1)}><ZoomOut /></Button>
        <span className="w-10 text-center text-xs font-medium text-muted-foreground tabular-nums">{Math.round(view.zoom * 100)}%</span>
        <Button size="icon" variant="ghost" className="size-7" aria-label="Zoom in" disabled={view.zoom >= last}
          onClick={() => zoomTo(ZOOMS.find((z) => z > view.zoom) ?? last)}><ZoomIn /></Button>
        <Button size="icon" variant="ghost" className="size-7" aria-label="Fit the page" disabled={view.zoom === 1} onClick={() => zoomTo(1)}><Maximize /></Button>
      </div>
      <div
        role="application"
        aria-label={`Page ${page.index + 1}, ${page.side} page. Arrow keys move the selection, Escape clears it.`}
        tabIndex={0}
        className="rounded-[6px] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        onKeyDown={(e) => {
          const d = e.shiftKey ? 0.05 : 0.005
          const move = ({ ArrowLeft: [-d, 0], ArrowRight: [d, 0], ArrowUp: [0, -d], ArrowDown: [0, d] } as Record<string, number[]>)[e.key]
          if (move && selected) {
            e.preventDefault()
            nudge(move[0], move[1])
          } else if (e.key === 'Escape') onSelect(null)
        }}
      >
        <Stage
          ref={stage}
          width={width}
          height={height}
          className="overflow-hidden rounded-[6px] bg-card"
          scaleX={scale}
          scaleY={scale}
          x={view.x}
          y={view.y}
          draggable={view.zoom > 1}
          onDragEnd={(e) => { if (e.target === e.target.getStage()) setView((v) => ({ ...v, x: e.target.x(), y: e.target.y() })) }}
          onWheel={(e) => {
            e.evt.preventDefault()
            zoomTo(view.zoom * (e.evt.deltaY < 0 ? 1.25 : 0.8), e.target.getStage()!.getPointerPosition() ?? undefined)
          }}
          onMouseDown={(e) => { if (e.target === e.target.getStage() || e.target.name() === 'art') onSelect(null) }}
        >
          <Layer>
            {image ? <KonvaImage name="art" image={image} width={W} height={H} /> : <Rect name="art" width={W} height={H} fill="#fff" />}
            {page.panels.map((p) => {
              const b = bounds(p.polygon)
              return (
                <Rect key={p.id} x={b.x * W} y={b.y * H} width={b.w * W} height={b.h * H} fill="rgba(0,0,0,0)" {...outline(p.id)}
                  {...pick({ kind: 'panel', id: p.id })}
                  onDragEnd={(e) => onChange({ kind: 'panel', id: p.id, box: clampBox(toBox(e.target)) })}
                  onTransformEnd={(e) => onChange({ kind: 'panel', id: p.id, box: clampBox(resized(e.target)) })} />
              )
            })}
            {page.panels.filter((p) => badges[p.id]).map((p) => {
              const b = bounds(p.polygon)
              const k = 1 / scale // the badge keeps its screen size at any zoom
              const w = Math.max(72, badges[p.id].length * 7 + 16) // "cancelled · stale" is wider than a word
              return (
                <Group key={`badge-${p.id}`} x={(b.x + b.w) * W - 8 * k} y={b.y * H + 8 * k} scaleX={k} scaleY={k} listening={false}>
                  <Rect x={-w} width={w} height={20} cornerRadius={4} fill="#171717" opacity={0.9} />
                  <Text x={-w} width={w} height={20} text={badges[p.id]} align="center" verticalAlign="middle" fontSize={12} fontStyle="500" fill="#fafafa" />
                </Group>
              )
            })}
            {page.bubbles.map((b) => (
              <Rect key={b.id} x={b.box.x * W} y={b.box.y * H} width={b.box.w * W} height={b.box.h * H} fill="rgba(0,0,0,0)"
                {...outline(b.id, !b.text.trim())} {...pick({ kind: 'bubble', id: b.id })}
                onDragEnd={(e) => onChange({ kind: 'bubble', id: b.id, box: clampBox(toBox(e.target)) })}
                onTransformEnd={(e) => onChange({ kind: 'bubble', id: b.id, box: clampBox(resized(e.target)) })} />
            ))}
            {page.bubbles.filter((b) => b.tail && selected?.id === b.id).map((b) => (
              <Circle key={`tail-${b.id}`} x={b.tail![0] * W} y={b.tail![1] * H} radius={7 / scale} fill={RING} stroke="#0a0a0a"
                strokeWidth={2} strokeScaleEnabled={false} draggable
                onDragEnd={(e) => onChange({ kind: 'bubble', id: b.id, tail: clampPoint([e.target.x() / W, e.target.y() / H]) })} />
            ))}
            {page.sfx.map((s) => {
              // ponytail: a box by character count, not the glyphs' own bounds; phase 3 measures them.
              const w = s.size * Math.max(1, [...s.text].length)
              return (
                <Rect key={s.id} x={s.x * W} y={s.y * H} offsetX={w / 2} offsetY={s.size / 2} width={w} height={s.size}
                  rotation={s.rotation} fill="rgba(0,0,0,0)" {...outline(s.id, !s.text.trim())} {...pick({ kind: 'sfx', id: s.id })}
                  onDragEnd={(e) => { const [x, y] = clampPoint([e.target.x() / W, e.target.y() / H]); onChange({ kind: 'sfx', id: s.id, x, y }) }}
                  onTransformEnd={(e) => {
                    const n = e.target
                    const size = Math.round(Math.min(Math.max(s.size * n.scaleY(), 24), 400))
                    const [x, y] = clampPoint([n.x() / W, n.y() / H])
                    n.scale({ x: 1, y: 1 })
                    onChange({ kind: 'sfx', id: s.id, x, y, size, rotation: Math.round(n.rotation()) })
                  }} />
              )
            })}
            <Transformer
              ref={transformer}
              rotateEnabled={selected?.kind === 'sfx'}
              keepRatio={selected?.kind === 'sfx'}
              enabledAnchors={selected?.kind === 'sfx'
                ? ['top-left', 'top-right', 'bottom-left', 'bottom-right']
                : ['top-left', 'top-center', 'top-right', 'middle-right', 'middle-left', 'bottom-left', 'bottom-center', 'bottom-right']}
              ignoreStroke
              flipEnabled={false}
              borderStroke={RING}
              anchorStroke={RING}
              anchorFill="#0a0a0a"
            />
          </Layer>
        </Stage>
      </div>
    </div>
  )
}

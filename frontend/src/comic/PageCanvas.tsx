import type Konva from 'konva'
import { Maximize, ZoomIn, ZoomOut } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Circle, Group, Image as KonvaImage, Layer, Line as KonvaLine, Rect, Stage, Text, Transformer } from 'react-konva'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'
import { bounds, clampBox, clampPoint, H, movePolygon, W, type Box, type Page, type Point } from './doc'

/** How the preview lettered a bubble or SFX, in page pixels (POST /comics/{id}/preview). */
export type Lettered = components['schemas']['Lettered']
export type Target = { kind: 'panel' | 'bubble' | 'sfx'; id: string }
/** A change the canvas made to one object, committed once at the end of a drag or a resize. */
export type Change =
  | { kind: 'panel'; id: string; polygon: Point[] }
  | { kind: 'bubble'; id: string; box?: Box; tail?: Point; rotation?: number }
  | { kind: 'sfx'; id: string; x: number; y: number; font_px?: number; rotation?: number }
  | { kind: 'anchor'; panelId: string; speaker: string; at: Point } // page pixels
  | { kind: 'region'; panelId: string; id: string; at: Point } // its new top-left, page pixels
/** One panel's occupancy as the canvas draws it (phase 19), all in page pixels: the detected faces
 *  (grown), each labelled with who it is identified as (phase 19.5; null: no one), and bodies, the
 *  protected rectangles and the speakers' anchors. */
export type Occupancy = {
  panelId: string
  faces: (Box & { label: string | null })[]
  bodies: Box[]
  regions: (Box & { id: string })[]
  anchors: { speaker: string; label: string; at: Point; confirmed: boolean }[]
}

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
const OVERFLOW = 'oklch(0.704 0.191 22.216)' // destructive: a line that fits at no size, or a flagged placement
const FACE = 'oklch(0.65 0.26 330)' // mask-overlay: what balloons stay off
const ANCHOR = 'oklch(0.8 0.18 150)' // mask-point-add: where a speaker is
const ZOOMS = [1, 1.5, 2, 3, 4]
/** A badge's text width at 12 px: Hangul and other wide glyphs take about 12 px, Latin about 7. */
const textWidth = (s: string) => [...s].reduce((n, c) => n + (c.charCodeAt(0) >= 0x1100 ? 12 : 7), 0)
/** A node placed by its centre (offset half its size): its box, in page fractions. */
const centredBox = (n: Konva.Node): Box => {
  const w = n.width() * n.scaleX()
  const h = n.height() * n.scaleY()
  return { x: (n.x() - w / 2) / W, y: (n.y() - h / 2) / H, w: w / W, h: h / H }
}

/**
 * The page as the backend draws it (its canonical SVG, shown as one image), with a region over
 * each document object, in page pixels. A press selects; the selected object drags, resizes and
 * rotates, its bubble's tail tip drags, each committed once when the gesture ends and kept inside
 * the page. A selected panel drags whole, and shows a handle on each vertex (moves that corner) and
 * in the middle of each edge (moves the edge: slant it by dragging along it). Bubble and SFX regions are where the preview lettered
 * them (a bubble grown to fit its text is picked where it is drawn); an overflowing line is ringed.
 * The wheel zooms at the pointer and a zoomed page pans by dragging its empty parts; arrow keys
 * nudge the selection (Shift: ten times as far). The inspector has a field for every one of these.
 * Phase 19: the selected panel's occupancy is drawn over it (faces in magenta, bodies dashed, its
 * protected areas and speaker anchors draggable); while `placing` names a speaker, a click on the
 * page puts that speaker's anchor there. A balloon whose placement is flagged is ringed.
 */
export function PageCanvas({ svg, page, lettered, width, selected, badges, flagged = {}, occupancy, placing, onSelect, onChange }: {
  svg: string | null
  page: Page
  lettered: Record<string, Lettered> // bubble or SFX id -> the preview's lettering
  width: number
  selected: Target | null
  badges: Record<string, string> // panel id -> a short state label drawn on its frame
  flagged?: Record<string, boolean> // bubble id -> its placement collides or overflows
  occupancy?: Occupancy
  placing?: string | null // the speaker whose anchor the next click places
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
    // A panel's handles are its own vertices and edges; the box transformer is for balloons and sounds.
    const node = selected && selected.kind !== 'panel' && stage.current?.findOne((n: Konva.Node) => n.id() === selected.id)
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
      if (p) onChange({ kind: 'panel', id: p.id, polygon: movePolygon(p.polygon, dx, dy) })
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
    : lettered[id]?.overflow || flagged[id] ? { stroke: OVERFLOW, strokeWidth: 2, strokeScaleEnabled: false }
    : empty ? { stroke: FAINT, strokeWidth: 1, dash: [4, 4], strokeScaleEnabled: false } : {}
  /** An object's region, centred for rotation: as lettered, or `box` (page fractions) until then. */
  const region = (id: string, box: Box, rotation: number) => {
    const o = lettered[id]
    const [x, y, w, h] = o ? o.box : [box.x * W, box.y * H, box.w * W, box.h * H]
    return { x: x + w / 2, y: y + h / 2, width: w, height: h, offsetX: w / 2, offsetY: h / 2, rotation: o ? o.rotation : rotation }
  }
  const lines = new Map(page.panels.flatMap((p) => p.lines.map((l) => [l.id, l] as const)))
  const pick = (t: Target) => ({
    id: t.id,
    listening: !placing, // placing an anchor: the click goes to the page under it
    draggable: true, // a press selects, so one gesture picks and drags
    dragDistance: 4, // a click that wobbles is not a move
    onMouseDown: () => onSelect(t),
    onTap: () => onSelect(t),
  })
  const last = ZOOMS[ZOOMS.length - 1]

  return (
    <div className="flex flex-col items-center gap-2">
      <div className="flex items-center gap-1 self-end">
        <Button size="icon" variant="ghost" className="size-7" aria-label="축소" title="축소" disabled={view.zoom <= 1}
          onClick={() => zoomTo([...ZOOMS].reverse().find((z) => z < view.zoom) ?? 1)}><ZoomOut /></Button>
        <span className="w-10 text-center text-xs font-medium text-muted-foreground tabular-nums">{Math.round(view.zoom * 100)}%</span>
        <Button size="icon" variant="ghost" className="size-7" aria-label="확대" title="확대" disabled={view.zoom >= last}
          onClick={() => zoomTo(ZOOMS.find((z) => z > view.zoom) ?? last)}><ZoomIn /></Button>
        <Button size="icon" variant="ghost" className="size-7" aria-label="쪽에 맞춤" title="쪽에 맞춤" disabled={view.zoom === 1} onClick={() => zoomTo(1)}><Maximize /></Button>
      </div>
      <div
        role="application"
        aria-label={`${page.index + 1}쪽, ${page.side === 'left' ? '왼쪽' : '오른쪽'} 쪽. 화살표로 고른 것을 옮기고 Esc로 선택을 풂.`}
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
          onMouseDown={(e) => {
            if (placing && occupancy) {
              const at = e.target.getStage()!.getRelativePointerPosition()
              if (at) onChange({ kind: 'anchor', panelId: occupancy.panelId, speaker: placing, at: [at.x, at.y] })
              e.cancelBubble = true
            } else if (e.target === e.target.getStage() || e.target.name() === 'art') onSelect(null)
          }}
        >
          <Layer>
            {image ? <KonvaImage name="art" image={image} width={W} height={H} /> : <Rect name="art" width={W} height={H} fill="#fff" />}
            {page.panels.map((p) => (
              <KonvaLine key={p.id} points={p.polygon.flatMap(([x, y]) => [x * W, y * H])} closed fill="rgba(0,0,0,0)" {...outline(p.id)}
                {...pick({ kind: 'panel', id: p.id })}
                onDragEnd={(e) => {
                  const n = e.target
                  const [dx, dy] = [n.x() / W, n.y() / H]
                  n.position({ x: 0, y: 0 }) // the moved frame comes back as props
                  onChange({ kind: 'panel', id: p.id, polygon: movePolygon(p.polygon, dx, dy) })
                }} />
            ))}
            {page.panels.filter((p) => badges[p.id]).map((p) => {
              const b = bounds(p.polygon)
              const k = 1 / scale // the badge keeps its screen size at any zoom
              const w = Math.max(72, textWidth(badges[p.id]) + 16)
              // bottom-left: balloons are placed from the top-right (read right to left), and a badge there covered them
              return (
                <Group key={`badge-${p.id}`} x={b.x * W + 8 * k} y={(b.y + b.h) * H - 28 * k} scaleX={k} scaleY={k} listening={false}>
                  <Rect width={w} height={20} cornerRadius={4} fill="#171717" opacity={0.9} />
                  <Text width={w} height={20} text={badges[p.id]} align="center" verticalAlign="middle" fontSize={12} fontStyle="500" fill="#fafafa" />
                </Group>
              )
            })}
            {page.bubbles.map((b) => (
              <Rect key={b.id} {...region(b.id, b.box, b.rotation)} fill="rgba(0,0,0,0)"
                {...outline(b.id, !lines.get(b.line_id)?.text.trim())} {...pick({ kind: 'bubble', id: b.id })}
                onDragEnd={(e) => onChange({ kind: 'bubble', id: b.id, box: clampBox(centredBox(e.target)) })}
                onTransformEnd={(e) => {
                  const n = e.target
                  const box = clampBox(centredBox(n))
                  n.scale({ x: 1, y: 1 })
                  onChange({ kind: 'bubble', id: b.id, box, rotation: Math.round(n.rotation()) })
                }} />
            ))}
            {page.bubbles.filter((b) => b.tail && selected?.id === b.id).map((b) => (
              <Circle key={`tail-${b.id}`} x={b.tail![0] * W} y={b.tail![1] * H} radius={7 / scale} fill={RING} stroke="#0a0a0a"
                strokeWidth={2} strokeScaleEnabled={false} draggable
                onDragEnd={(e) => onChange({ kind: 'bubble', id: b.id, tail: clampPoint([e.target.x() / W, e.target.y() / H]) })} />
            ))}
            {page.sfx.map((s) => {
              // Until the preview has measured it (an empty SFX never is): a square per character.
              const w = s.font_px * Math.max(1, [...s.text].length)
              const guess = { x: s.x - w / 2 / W, y: s.y - s.font_px / 2 / H, w: w / W, h: s.font_px / H }
              return (
                <Rect key={s.id} {...region(s.id, guess, s.rotation)} fill="rgba(0,0,0,0)" {...outline(s.id, !s.text.trim())} {...pick({ kind: 'sfx', id: s.id })}
                  onDragEnd={(e) => { const [x, y] = clampPoint([e.target.x() / W, e.target.y() / H]); onChange({ kind: 'sfx', id: s.id, x, y }) }}
                  onTransformEnd={(e) => {
                    const n = e.target
                    const font_px = Math.round(Math.min(Math.max(s.font_px * n.scaleY(), 24), 400))
                    const [x, y] = clampPoint([n.x() / W, n.y() / H])
                    n.scale({ x: 1, y: 1 })
                    onChange({ kind: 'sfx', id: s.id, x, y, font_px, rotation: Math.round(n.rotation()) })
                  }} />
              )
            })}
            {occupancy && (() => {
              const k = 1 / scale // strokes and labels keep their screen size at any zoom
              return [
                ...occupancy.bodies.map((b, i) => (
                  <Rect key={`body-${i}`} x={b.x} y={b.y} width={b.w} height={b.h} stroke={FACE} opacity={0.7} strokeWidth={1.5} dash={[6, 4]}
                    strokeScaleEnabled={false} listening={false} />
                )),
                ...occupancy.faces.map((b, i) => (
                  <Rect key={`face-${i}`} x={b.x} y={b.y} width={b.w} height={b.h} stroke={FACE} fill={FACE} opacity={0.35} strokeWidth={2}
                    strokeScaleEnabled={false} listening={false} />
                )),
                ...occupancy.faces.flatMap((b, i) => (b.label === null ? [] : [
                  <Group key={`face-label-${i}`} x={b.x} y={b.y + b.h} scaleX={k} scaleY={k} listening={false}>
                    <Rect y={2} width={Math.max(40, textWidth(b.label) + 12)} height={20} cornerRadius={4} fill={FACE} opacity={0.9} />
                    <Text y={2} width={Math.max(40, textWidth(b.label) + 12)} height={20} text={b.label} align="center" verticalAlign="middle"
                      fontSize={12} fontStyle="500" fill="#fafafa" />
                  </Group>,
                ])),
                ...occupancy.regions.map((r) => (
                  <Rect key={`region-${r.id}`} name="region" x={r.x} y={r.y} width={r.w} height={r.h} stroke={RING} fill="rgba(229,229,229,0.12)"
                    strokeWidth={2} dash={[8, 4]} strokeScaleEnabled={false} draggable={!placing} listening={!placing}
                    onDragEnd={(e) => onChange({ kind: 'region', panelId: occupancy.panelId, id: r.id, at: [e.target.x(), e.target.y()] })} />
                )),
                ...occupancy.anchors.map((a) => (
                  <Group key={`anchor-${a.speaker}`} x={a.at[0]} y={a.at[1]} draggable={!placing} listening={!placing}
                    onDragEnd={(e) => onChange({ kind: 'anchor', panelId: occupancy.panelId, speaker: a.speaker, at: [e.target.x(), e.target.y()] })}>
                    <Circle radius={8 * k} fill={a.confirmed ? ANCHOR : '#0a0a0a'} stroke={ANCHOR} strokeWidth={2} strokeScaleEnabled={false} />
                    <Group scaleX={k} scaleY={k} listening={false}>
                      <Rect x={12} y={-10} width={Math.max(40, textWidth(a.label) + 12)} height={20} cornerRadius={4} fill="#171717" opacity={0.9} />
                      <Text x={12} y={-10} width={Math.max(40, textWidth(a.label) + 12)} height={20} text={a.label} align="center" verticalAlign="middle"
                        fontSize={12} fontStyle="500" fill="#fafafa" />
                    </Group>
                  </Group>
                )),
              ]
            })()}
            {/* Above the balloons and sounds, so a handle under one can still be taken. */}
            {page.panels.filter((p) => selected?.id === p.id).flatMap((p) => {
              const k = 1 / scale // handles keep their screen size at any zoom
              const n = p.polygon.length
              const set = (i: number, v: Point, j?: number, w?: Point) =>
                onChange({ kind: 'panel', id: p.id, polygon: p.polygon.map((q, m) => (m === i ? v : m === j ? w! : q)) })
              return p.polygon.flatMap(([x, y], i) => {
                const [u, v] = p.polygon[(i + 1) % n]
                const [mx, my] = [((x + u) / 2) * W, ((y + v) / 2) * H]
                return [
                  <Rect key={`edge-${p.id}-${i}`} name={`edge-${i}`} x={mx} y={my} width={10 * k} height={10 * k} offsetX={5 * k} offsetY={5 * k}
                    fill="#0a0a0a" stroke={RING} strokeWidth={2} strokeScaleEnabled={false} draggable
                    onDragEnd={(e) => {
                      const [dx, dy] = [(e.target.x() - mx) / W, (e.target.y() - my) / H]
                      e.target.position({ x: mx, y: my })
                      set(i, clampPoint([x + dx, y + dy]), (i + 1) % n, clampPoint([u + dx, v + dy]))
                    }} />,
                  <Circle key={`vertex-${p.id}-${i}`} name={`vertex-${i}`} x={x * W} y={y * H} radius={7 * k} fill={RING} stroke="#0a0a0a"
                    strokeWidth={2} strokeScaleEnabled={false} draggable
                    onDragEnd={(e) => set(i, clampPoint([e.target.x() / W, e.target.y() / H]))} />,
                ]
              })
            })}
            <Transformer
              ref={transformer}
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

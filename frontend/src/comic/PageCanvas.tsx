import { useEffect, useState } from 'react'
import { Image as KonvaImage, Layer, Rect, Stage } from 'react-konva'
import { H, W, type Page } from './doc'

export type Target = { kind: 'panel' | 'bubble' | 'sfx'; id: string }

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

/**
 * The page as the backend draws it (its canonical SVG, shown as one image), with a hit region
 * over each document object: a click selects it and the inspector focuses its field. The
 * inspector's fields are the keyboard path to everything the canvas selects.
 */
export function PageCanvas({ svg, page, width, selected, onSelect }: {
  svg: string | null
  page: Page
  width: number
  selected: Target | null
  onSelect: (t: Target) => void
}) {
  const image = useSvgImage(svg)
  const k = width / W
  const height = Math.round(H * k)
  const ring = (id: string) => (selected?.id === id ? { stroke: '#e5e5e5', strokeWidth: 2, dash: [6, 4] } : {})
  const pick = (t: Target) => ({ onClick: () => onSelect(t), onTap: () => onSelect(t) })
  return (
    <Stage width={width} height={height} className="overflow-hidden rounded-[6px] bg-card">
      <Layer>
        {image && <KonvaImage image={image} width={width} height={height} listening={false} />}
        {page.panels.map((p) => (
          <Rect key={p.id} x={p.box.x * width} y={p.box.y * height} width={p.box.w * width} height={p.box.h * height}
            fill="rgba(0,0,0,0)" {...ring(p.id)} {...pick({ kind: 'panel', id: p.id })} />
        ))}
        {page.bubbles.filter((b) => b.text.trim()).map((b) => (
          <Rect key={b.id} x={b.box.x * width} y={b.box.y * height} width={b.box.w * width} height={b.box.h * height}
            fill="rgba(0,0,0,0)" {...ring(b.id)} {...pick({ kind: 'bubble', id: b.id })} />
        ))}
        {page.sfx.filter((s) => s.text.trim()).map((s) => {
          // ponytail: a box by character count, not the glyphs' own bounds; phase 3 measures them.
          const w = s.size * k * Math.max(1, [...s.text].length)
          const h = s.size * k
          return (
            <Rect key={s.id} x={s.x * width} y={s.y * height} offsetX={w / 2} offsetY={h / 2} width={w} height={h}
              rotation={s.rotation} fill="rgba(0,0,0,0)" {...ring(s.id)} {...pick({ kind: 'sfx', id: s.id })} />
          )
        })}
      </Layer>
    </Stage>
  )
}

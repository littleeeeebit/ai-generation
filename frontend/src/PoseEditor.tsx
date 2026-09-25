import { useQuery } from '@tanstack/react-query'
import { Loader2, RotateCcw, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, fileUrl, runJob } from './api'
import { Button } from './components/ui/button'

/** [x, y, score]; x and y are fractions of the image. */
type Pt = [number, number, number]
type Person = { body: Pt[]; face: Pt[]; hands: Pt[][] }

// The backend's drawing (engine/preprocess.py): OpenPose limbs, 1-based, and their colours.
const LIMBS = [[2, 3], [2, 6], [3, 4], [4, 5], [6, 7], [7, 8], [2, 9], [9, 10], [10, 11], [2, 12], [12, 13], [13, 14], [2, 1], [1, 15], [15, 17], [1, 16], [16, 18]]
const COLORS = [
  '#ff0000', '#ff5500', '#ffaa00', '#ffff00', '#aaff00', '#55ff00', '#00ff00', '#00ff55', '#00ffaa',
  '#00ffff', '#00aaff', '#0055ff', '#0000ff', '#5500ff', '#aa00ff', '#ff00ff', '#ff00aa', '#ff0055',
]
const SEEN = 0.3
// What a body point carries along when dragged: the nose the face, each wrist its hand
// (hands are [left, right]; body 7 is the left wrist, 4 the right).
const CARRIES: Record<number, (p: Person) => Pt[]> = { 0: (p) => p.face, 7: (p) => p.hands[0] ?? [], 4: (p) => p.hands[1] ?? [] }

/**
 * A pose map's points over its source image. Body points drag; face and hands follow their
 * anchor. "Save" sends the points to control.extract, which only redraws, and hands back the new
 * map: the drawing stays in the backend, in DWPose's exact style.
 */
export function PoseEditor({ map, onDone, onClose }: { map: number; onDone: (map: number) => void; onClose: () => void }) {
  const art = useQuery({
    queryKey: ['artifact', map],
    queryFn: async () => (await api.GET('/artifacts/{id}', { params: { path: { id: map } } })).data!,
  })
  const request = art.data ? (JSON.parse(art.data.request_json) as { source: number; keypoints?: Person[] }) : null
  const [people, setPeople] = useState<Person[] | null>(null)
  const [drag, setDrag] = useState<{ p: number; i: number } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const svg = useRef<SVGSVGElement>(null)
  const shown = people ?? request?.keypoints ?? []
  const w = art.data?.width ?? 0
  const h = art.data?.height ?? 0

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  function move(e: React.PointerEvent) {
    if (!drag || !svg.current) return
    const r = svg.current.getBoundingClientRect()
    const x = (e.clientX - r.left) / r.width
    const y = (e.clientY - r.top) / r.height
    setPeople(shown.map((person, pi) => {
      if (pi !== drag.p) return person
      const [ox, oy, s] = person.body[drag.i]
      const dx = x - ox
      const dy = y - oy
      const shift = (pts: Pt[]): Pt[] => pts.map(([px, py, ps]) => [px + dx, py + dy, ps])
      const carried = CARRIES[drag.i]?.(person)
      return {
        body: person.body.map((b, bi) => (bi === drag.i ? [x, y, s] : b)),
        face: carried === person.face ? shift(person.face) : person.face,
        hands: person.hands.map((hand) => (hand === carried ? shift(hand) : hand)),
      }
    }))
  }

  async function save() {
    if (!request) return
    setBusy(true)
    setError(null)
    try {
      onDone(await runJob('control.extract', { source: request.source, type: 'pose', keypoints: shown }))
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  const dot = (x: number, y: number, r: number, fill: string, key: string) => (
    <circle key={key} cx={x * w} cy={y * h} r={r} fill={fill} vectorEffect="non-scaling-stroke" />
  )
  const unit = Math.max(w, h) / 200 // handle size in image pixels
  return (
    <div role="dialog" aria-modal aria-label="Pose editor" className="fixed inset-0 z-50 flex flex-col bg-background">
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-2">
        <h2 className="mr-2 text-base font-semibold">Pose · #{map}</h2>
        <span className="text-xs font-medium text-muted-foreground">Drag a joint · face and hands follow the nose and wrists</span>
        <Button type="button" variant="ghost" size="sm" className="text-sm" disabled={!people} onClick={() => setPeople(null)}><RotateCcw />Reset</Button>
        <div className="ml-auto flex items-center gap-2">
          {busy && <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground"><Loader2 className="size-3.5 animate-spin" />Drawing…</span>}
          {error && <span role="alert" className="max-w-80 truncate text-xs font-medium text-destructive" title={error}>{error}</span>}
          <Button type="button" variant="ghost" size="sm" className="text-sm" onClick={onClose}><X />Cancel</Button>
          <Button type="button" size="sm" className="text-sm" disabled={busy || !people} onClick={save}>Save pose</Button>
        </div>
      </div>
      <div className="grid min-h-0 flex-1 place-items-center p-4">
        {request && w > 0 && (
          <div className="relative touch-none select-none" style={{ aspectRatio: `${w} / ${h}`, width: `min(100%, calc((100vh - 5.5rem) * ${w / h}))` }}>
            <img src={fileUrl(request.source)} alt={`Image ${request.source}`} draggable={false} className="absolute inset-0 size-full rounded-[6px] opacity-60" />
            <svg
              ref={svg}
              viewBox={`0 0 ${w} ${h}`}
              preserveAspectRatio="none"
              className="absolute inset-0 size-full"
              onPointerMove={move}
              onPointerUp={() => setDrag(null)}
              onPointerLeave={() => setDrag(null)}
            >
              {shown.map((person, pi) => (
                <g key={pi}>
                  {LIMBS.map(([a, b], li) => {
                    const [ax, ay, as] = person.body[a - 1]
                    const [bx, by, bs] = person.body[b - 1]
                    if (as < SEEN || bs < SEEN) return null
                    return <line key={li} x1={ax * w} y1={ay * h} x2={bx * w} y2={by * h} stroke={COLORS[li]} strokeWidth={unit} strokeOpacity={0.8} />
                  })}
                  {person.face.filter((p) => p[2] >= SEEN).map((p, i) => dot(p[0], p[1], unit * 0.4, 'white', `f${i}`))}
                  {person.hands.flat().filter((p) => p[2] >= SEEN).map((p, i) => dot(p[0], p[1], unit * 0.5, '#0000ff', `h${i}`))}
                  {person.body.map(([x, y, s], i) => s < SEEN ? null : (
                    <circle
                      key={i}
                      role="button"
                      aria-label={`Joint ${i} of person ${pi + 1}`}
                      cx={x * w}
                      cy={y * h}
                      r={unit * 1.6}
                      fill={COLORS[i]}
                      stroke="white"
                      strokeWidth={unit * 0.4}
                      className="cursor-grab active:cursor-grabbing"
                      onPointerDown={(e) => { e.currentTarget.ownerSVGElement?.setPointerCapture(e.pointerId); setDrag({ p: pi, i }) }}
                    />
                  ))}
                </g>
              ))}
            </svg>
          </div>
        )}
      </div>
    </div>
  )
}

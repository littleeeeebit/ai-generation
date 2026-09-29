import { useQuery } from '@tanstack/react-query'
import { Loader2, Plus, RotateCcw, Trash2, X } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, fileUrl, runJob } from './api'
import { Button } from './components/ui/button'
import { Input } from './components/ui/input'
import { COLORS, JOINT_NAMES, LIMBS, SEEN, toMap, type Person, type Pt } from './openpose'

// What a body point carries along when dragged: the nose the face, each wrist its hand
// (hands are [left, right]; body 7 is the left wrist, 4 the right).
const CARRIES: Record<number, (p: Person) => Pt[]> = { 0: (p) => p.face, 7: (p) => p.hands[0] ?? [], 4: (p) => p.hands[1] ?? [] }

type Drag = { p: number; i: number } | { p: number; corner: 0 | 1 }
const pct = (v: number) => Math.round(v * 1000) / 10

/**
 * A pose's points over its image. Body points drag; face and hands follow their anchor. With
 * `inspector`, a side list holds each joint's position (%) and a Visible switch, people can be
 * added and removed, and a click on the image places the selected joint (the next one is then
 * selected): the keyboard route to everything the canvas does. With `boxes`, each person also has
 * a body box whose corners drag. `side`: more fields atop the joint list (a library entry's tags).
 * A joint is visible at score SEEN or above, as the backend draws.
 */
export function PoseEditor(props: {
  image: number
  width: number
  height: number
  initial: Person[]
  title: string
  note?: string
  saveLabel: string
  inspector?: boolean
  boxes?: boolean
  side?: ReactNode
  onSave: (people: Person[]) => Promise<void>
  onClose: () => void
}) {
  const { image, width: w, height: h, initial, title, note, saveLabel, inspector, boxes, side, onSave, onClose } = props
  const [people, setPeople] = useState<Person[] | null>(null)
  const [drag, setDrag] = useState<Drag | null>(null)
  const [sel, setSel] = useState<{ p: number; i: number }>({ p: 0, i: 0 })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const svg = useRef<SVGSVGElement>(null)
  const shown = people ?? initial

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const at = (e: React.PointerEvent) => {
    const r = svg.current!.getBoundingClientRect()
    return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height] as const
  }
  const edit = (p: number, fn: (person: Person) => Person) => setPeople(shown.map((person, pi) => (pi === p ? fn(person) : person)))

  function moveJoint(p: number, i: number, x: number, y: number, score?: number) {
    edit(p, (person) => {
      const [ox, oy, s] = person.body[i]
      const shift = (pts: Pt[]): Pt[] => pts.map(([px, py, ps]) => [px + x - ox, py + y - oy, ps])
      const carried = s >= SEEN ? CARRIES[i]?.(person) : undefined // a hidden joint's position means nothing
      return {
        ...person,
        body: person.body.map((b, bi) => (bi === i ? [x, y, score ?? s] : b)),
        face: carried === person.face ? shift(person.face) : person.face,
        hands: person.hands.map((hand) => (hand === carried ? shift(hand) : hand)),
      }
    })
  }

  function move(e: React.PointerEvent) {
    if (!drag || !svg.current) return
    const [x, y] = at(e)
    if ('corner' in drag) {
      edit(drag.p, (person) => {
        const b = [...(person.box ?? [0, 0, 1, 1])] as [number, number, number, number]
        const c = (v: number) => Math.min(1, Math.max(0, v))
        if (drag.corner === 0) { b[0] = c(Math.min(x, b[2] - 0.01)); b[1] = c(Math.min(y, b[3] - 0.01)) }
        else { b[2] = c(Math.max(x, b[0] + 0.01)); b[3] = c(Math.max(y, b[1] + 0.01)) }
        return { ...person, box: b }
      })
    } else moveJoint(drag.p, drag.i, x, y)
  }

  /** A click on the image, not on a handle: place the selected joint there, visible, and select the next. */
  function place(e: React.PointerEvent) {
    if (!inspector || !svg.current || !shown[sel.p]) return
    const [x, y] = at(e)
    moveJoint(sel.p, sel.i, x, y, 1)
    setSel({ p: sel.p, i: (sel.i + 1) % 18 })
  }

  function addPerson() {
    const ids = new Set(shown.map((p) => p.id))
    let n = shown.length + 1
    while (ids.has(`p${n}`)) n += 1
    const person: Person = { id: `p${n}`, body: Array.from({ length: 18 }, () => [0.5, 0.5, 0] as Pt), face: [], hands: [] }
    if (boxes) person.box = [0.3, 0.2, 0.7, 0.8]
    setPeople([...shown, person])
    setSel({ p: shown.length, i: 0 })
  }

  function fitBox(p: number) {
    edit(p, (person) => {
      const v = person.body.filter((b) => b[2] >= SEEN)
      if (!v.length) return person
      const xs = v.map((b) => b[0])
      const ys = v.map((b) => b[1])
      const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
      const mx = (x1 - x0) * 0.15 + 0.01
      const my = (y1 - y0) * 0.1 + 0.01
      const c = (n: number) => Math.min(1, Math.max(0, n))
      return { ...person, box: [c(x0 - mx), c(y0 - my * 1.5), c(x1 + mx), c(y1 + my)] }
    })
  }

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await onSave(shown)
    } catch (e) {
      setError((e as Error).message)
    }
    setBusy(false)
  }

  const dot = (x: number, y: number, r: number, fill: string, key: string) => (
    <circle key={key} cx={x * w} cy={y * h} r={r} fill={fill} vectorEffect="non-scaling-stroke" />
  )
  const unit = Math.max(w, h) / 200 // handle size in image pixels
  const person = shown[sel.p]
  return (
    <div role="dialog" aria-modal aria-label={title} className="fixed inset-0 z-50 flex flex-col bg-background">
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-2">
        <h2 className="mr-2 text-base font-semibold">{title}</h2>
        <span className="text-xs font-medium text-muted-foreground">
          {inspector ? 'Drag a joint, or pick one in the list and click where it goes' : 'Drag a joint · face and hands follow the nose and wrists'}
        </span>
        <Button type="button" variant="ghost" size="sm" className="text-sm" disabled={!people} onClick={() => setPeople(null)}><RotateCcw />Reset</Button>
        <div className="ml-auto flex items-center gap-2">
          {busy && <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground"><Loader2 className="size-3.5 animate-spin" />Saving…</span>}
          {error && <span role="alert" className="max-w-96 truncate text-xs font-medium text-destructive" title={error}>{error}</span>}
          <Button type="button" variant="ghost" size="sm" className="text-sm" onClick={onClose}><X />Cancel</Button>
          <Button type="button" size="sm" className="text-sm" disabled={busy || (!people && !inspector)} onClick={() => void save()}>{saveLabel}</Button>
        </div>
      </div>
      {note && <p className="border-b px-4 py-1.5 text-xs text-muted-foreground break-words">{note}</p>}
      {/* narrow: one scrolling column, the image at its size and the joints under it; wide: side by side */}
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
        <div className="grid flex-1 place-items-center p-4 lg:min-h-0">
          {w > 0 && (
            <div className="relative touch-none select-none" style={{ aspectRatio: `${w} / ${h}`, width: `min(100%, calc((100vh - 7rem) * ${w / h}))` }}>
              <img src={fileUrl(image)} alt={`Image ${image}`} draggable={false} className="absolute inset-0 size-full rounded-[6px] opacity-60" />
              <svg
                ref={svg}
                viewBox={`0 0 ${w} ${h}`}
                preserveAspectRatio="none"
                className={`absolute inset-0 size-full ${inspector ? 'cursor-crosshair' : ''}`}
                onPointerDown={(e) => { if (e.target === e.currentTarget) place(e) }}
                onPointerMove={move}
                onPointerUp={() => setDrag(null)}
                onPointerLeave={() => setDrag(null)}
              >
                {shown.map((pp, pi) => (
                  <g key={pi} opacity={inspector && pi !== sel.p ? 0.55 : 1}>
                    {boxes && pp.box && (
                      <>
                        <rect x={pp.box[0] * w} y={pp.box[1] * h} width={(pp.box[2] - pp.box[0]) * w} height={(pp.box[3] - pp.box[1]) * h}
                          fill="none" stroke="white" strokeWidth={unit * 0.4} strokeDasharray={`${unit * 2} ${unit}`} pointerEvents="none" />
                        {([0, 1] as const).map((corner) => (
                          <rect key={corner} role="button" aria-label={`Box ${corner ? 'bottom right' : 'top left'} of person ${pp.id ?? pi + 1}`}
                            x={pp.box![corner ? 2 : 0] * w - unit * 1.5} y={pp.box![corner ? 3 : 1] * h - unit * 1.5} width={unit * 3} height={unit * 3}
                            fill="white" className="cursor-nwse-resize"
                            onPointerDown={(e) => { e.currentTarget.ownerSVGElement?.setPointerCapture(e.pointerId); setSel({ p: pi, i: sel.i }); setDrag({ p: pi, corner }) }} />
                        ))}
                      </>
                    )}
                    {LIMBS.map(([a, b], li) => {
                      const [ax, ay, as] = pp.body[a - 1]
                      const [bx, by, bs] = pp.body[b - 1]
                      if (as < SEEN || bs < SEEN) return null
                      return <line key={li} x1={ax * w} y1={ay * h} x2={bx * w} y2={by * h} stroke={COLORS[li]} strokeWidth={unit} strokeOpacity={0.8} pointerEvents="none" />
                    })}
                    {pp.face.filter((p) => p[2] >= SEEN).map((p, i) => dot(p[0], p[1], unit * 0.4, 'white', `f${i}`))}
                    {pp.hands.flat().filter((p) => p[2] >= SEEN).map((p, i) => dot(p[0], p[1], unit * 0.5, '#0000ff', `h${i}`))}
                    {pp.body.map(([x, y, s], i) => s < SEEN ? null : (
                      <circle
                        key={i}
                        role="button"
                        aria-label={`${JOINT_NAMES[i]} of person ${pp.id ?? pi + 1}`}
                        cx={x * w}
                        cy={y * h}
                        r={unit * 1.6}
                        fill={COLORS[i]}
                        stroke={inspector && pi === sel.p && i === sel.i ? 'black' : 'white'}
                        strokeWidth={unit * 0.4}
                        className="cursor-grab active:cursor-grabbing"
                        onPointerDown={(e) => { e.currentTarget.ownerSVGElement?.setPointerCapture(e.pointerId); setSel({ p: pi, i }); setDrag({ p: pi, i }) }}
                      />
                    ))}
                  </g>
                ))}
              </svg>
            </div>
          )}
        </div>
        {inspector && (
          <aside aria-label="Joints" className="flex w-full shrink-0 flex-col gap-2 overflow-y-auto border-t p-3 lg:w-80 lg:border-t-0 lg:border-l">
            {side}
            <div className="flex flex-wrap items-center gap-1">
              {shown.map((pp, pi) => (
                <button key={pi} type="button" aria-pressed={pi === sel.p}
                  className="h-7 rounded-[6px] border px-2 text-xs font-medium tabular-nums aria-pressed:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                  onClick={() => setSel({ p: pi, i: 0 })}>
                  {pp.id ?? `Person ${pi + 1}`}
                </button>
              ))}
              <Button type="button" variant="ghost" size="sm" className="text-sm" onClick={addPerson}><Plus />Person</Button>
            </div>
            {!person ? (
              <p className="text-xs text-muted-foreground">No person yet. Add one, then place its joints.</p>
            ) : (
              <>
                <div className="flex items-center gap-2">
                  <span className="text-xs font-medium text-muted-foreground tabular-nums">
                    {person.body.filter((b) => b[2] >= SEEN).length} of 18 joints visible
                  </span>
                  <Button type="button" variant="ghost" size="sm" className="ml-auto text-sm" aria-label={`Remove ${person.id ?? 'this person'}`}
                    onClick={() => { setPeople(shown.filter((_, pi) => pi !== sel.p)); setSel({ p: Math.max(0, sel.p - 1), i: 0 }) }}>
                    <Trash2 />Remove
                  </Button>
                </div>
                {boxes && person.box && (
                  <fieldset className="flex flex-col gap-1">
                    <legend className="text-xs font-medium text-muted-foreground">Body box (%)</legend>
                    <div className="grid grid-cols-4 gap-1">
                      {(['Left', 'Top', 'Right', 'Bottom'] as const).map((label, k) => (
                        <label key={label} className="flex flex-col gap-0.5">
                          <span className="text-xs text-muted-foreground">{label}</span>
                          <Input type="number" step={0.1} min={0} max={100} value={pct(person.box![k])} className="h-7 px-1.5 text-xs tabular-nums"
                            onChange={(e) => edit(sel.p, (pp) => ({ ...pp, box: pp.box!.map((v, j) => (j === k ? Math.min(1, Math.max(0, Number(e.target.value) / 100)) : v)) as Person['box'] }))} />
                        </label>
                      ))}
                    </div>
                    <Button type="button" variant="ghost" size="sm" className="w-fit text-sm" onClick={() => fitBox(sel.p)}>Fit box to the visible joints</Button>
                  </fieldset>
                )}
                <ul className="flex flex-col">
                  {person.body.map(([x, y, s], i) => {
                    const on = s >= SEEN
                    return (
                      <li key={i} className={`grid grid-cols-[1fr_60px_60px_auto] items-center gap-1 rounded-[6px] px-1 ${i === sel.i ? 'bg-muted' : ''}`}>
                        <button type="button" aria-pressed={i === sel.i} className="flex h-7 items-center gap-1.5 text-left text-xs focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                          onClick={() => setSel({ p: sel.p, i })}>
                          <span className="size-2 shrink-0 rounded-full" style={{ background: COLORS[i] }} />
                          {JOINT_NAMES[i]}
                        </button>
                        {(['X', 'Y'] as const).map((axis, k) => (
                          <Input key={axis} type="number" step={0.1} aria-label={`${JOINT_NAMES[i]} ${axis} (%)`} disabled={!on}
                            value={on ? pct(k ? y : x) : ''} className="h-7 px-1.5 text-xs tabular-nums"
                            onChange={(e) => moveJoint(sel.p, i, k ? x : Number(e.target.value) / 100, k ? Number(e.target.value) / 100 : y)} />
                        ))}
                        <label className="flex h-7 items-center gap-1 text-xs text-muted-foreground">
                          <input type="checkbox" checked={on} className="accent-foreground" aria-label={`${JOINT_NAMES[i]} visible`}
                            onChange={() => edit(sel.p, (pp) => ({ ...pp, body: pp.body.map((b, bi) => (bi === i ? [b[0], b[1], on ? 0 : 1] : b)) }))} />
                          Visible
                        </label>
                      </li>
                    )
                  })}
                </ul>
              </>
            )}
          </aside>
        )}
      </div>
    </div>
  )
}

/**
 * A pose map's points over its source image (the studio's control editor). "Save" sends the
 * points to control.extract, which only redraws, and hands back the new map: the drawing stays in
 * the backend, in DWPose's exact style. `note`: shown under the toolbar (a fresh extraction's).
 */
export function PoseMapEditor({ map, note, onDone, onClose }: { map: number; note?: string; onDone: (map: number) => void; onClose: () => void }) {
  const art = useQuery({
    queryKey: ['artifact', map],
    queryFn: async () => (await api.GET('/artifacts/{id}', { params: { path: { id: map } } })).data!,
  })
  const request = art.data ? (JSON.parse(art.data.request_json) as { source: number; keypoints?: Person[] }) : null
  if (!request || !art.data) return null
  return (
    <PoseEditor
      image={request.source}
      width={art.data.width}
      height={art.data.height}
      initial={request.keypoints ?? []}
      title={`Pose · #${map}`}
      note={note}
      saveLabel="Save pose"
      inspector // the joint list brings back what the extractor hid and adds people it missed
      onSave={async (people) => onDone(await runJob('control.extract', { source: request.source, type: 'pose', keypoints: toMap(people) }))}
      onClose={onClose}
    />
  )
}

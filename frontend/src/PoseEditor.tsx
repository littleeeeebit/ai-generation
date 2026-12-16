import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, fileUrl, runJob } from './api'
import './ui/pose.css'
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
  const joint = person?.body[sel.i]
  const jointX = joint && joint[2] >= SEEN ? pct(joint[0]) : 0
  const jointY = joint && joint[2] >= SEEN ? pct(joint[1]) : 0
  return (
    <div role="dialog" aria-label={title} className="pose-overlay">
      <div className="pose-editor">
        <section className="drawing" aria-label="포즈 그림">
          <div className="document">
            <h1>{title}</h1>
            <button type="button" className="ghost cancel" onClick={onClose}>취소</button>
          </div>
          <div className="stage">
            {w > 0 && (
              <div className="board">
                <div className="ruler ruler-x" aria-hidden="true">
                  {[0, 25, 50, 75, 100].map((v) => <span key={v} style={{ left: `${v}%` }}>{v}</span>)}
                  <b style={{ left: `${jointX}%` }}>{Math.round(jointX)}</b>
                </div>
                <div className="ruler ruler-y" aria-hidden="true">
                  {[0, 25, 50, 75, 100].map((v) => <span key={v} style={{ top: `${v}%` }}>{v}</span>)}
                  <b style={{ top: `${jointY}%` }}>{Math.round(jointY)}</b>
                </div>
                <img id="reference" src={fileUrl(image)} alt={`그림 ${image}`} draggable={false} />
                <i className="corner tl" aria-hidden="true" /><i className="corner tr" aria-hidden="true" />
                <i className="corner bl" aria-hidden="true" /><i className="corner br" aria-hidden="true" />
                <svg
                  id="pose"
                  ref={svg}
                  viewBox={`0 0 ${w} ${h}`}
                  preserveAspectRatio="none"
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
                            <rect key={corner} role="button" aria-label={`${pp.id ?? `사람 ${pi + 1}`}의 상자 ${corner ? '오른쪽 아래' : '왼쪽 위'}`}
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
                        return <line key={li} x1={ax * w} y1={ay * h} x2={bx * w} y2={by * h} stroke={COLORS[li]} strokeOpacity={0.94} pointerEvents="none" />
                      })}
                      {pp.face.filter((p) => p[2] >= SEEN).map((p, i) => dot(p[0], p[1], unit * 0.4, 'white', `f${i}`))}
                      {pp.hands.flat().filter((p) => p[2] >= SEEN).map((p, i) => dot(p[0], p[1], unit * 0.5, '#0000ff', `h${i}`))}
                      {pp.body.map(([x, y, s], i) => s < SEEN ? null : (
                        <g key={i} className="point">
                          <circle
                            className="hit"
                            role="button"
                            tabIndex={0}
                            aria-label={`${pp.id ?? `사람 ${pi + 1}`}의 ${JOINT_NAMES[i]}`}
                            cx={x * w}
                            cy={y * h}
                            r={unit * 2.6}
                            onPointerDown={(e) => { e.currentTarget.ownerSVGElement?.setPointerCapture(e.pointerId); setSel({ p: pi, i }); setDrag({ p: pi, i }) }}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSel({ p: pi, i }) }
                            }}
                          />
                          <circle
                            className="handle"
                            cx={x * w}
                            cy={y * h}
                            r={unit * 1.6}
                            fill={COLORS[i]}
                            stroke={inspector && pi === sel.p && i === sel.i ? 'black' : '#fafafa'}
                            strokeWidth={unit * 0.4}
                            pointerEvents="none"
                          />
                        </g>
                      ))}
                    </g>
                  ))}
                </svg>
              </div>
            )}
          </div>
          <div className="canvas-tools">
            <div className="readout" aria-live="polite">
              {person && joint && (
                <>
                  <strong><i className="dot" style={{ '--point': COLORS[sel.i] } as React.CSSProperties} /><span className="current-name">{JOINT_NAMES[sel.i]}</span></strong>
                  <span className="mono">X <output>{jointX}%</output></span>
                  <span className="mono">Y <output>{jointY}%</output></span>
                </>
              )}
            </div>
            <span className="help-button ghost">
              관절 끌기<span className="long-help"> · {inspector ? '목록에서 고르고 그림을 클릭해 놓기' : '얼굴과 손은 코와 손목을 따라감'}</span>
            </span>
            <button type="button" className="reset ghost" disabled={!people} onClick={() => setPeople(null)}>처음으로</button>
          </div>
        </section>
        {inspector && (
          <aside className="inspector" aria-label="관절">
            <div className="person-bar">
              {shown.map((pp, pi) => (
                <button key={pi} type="button" aria-pressed={pi === sel.p} onClick={() => setSel({ p: pi, i: 0 })}>
                  {pp.id ?? `사람 ${pi + 1}`}
                </button>
              ))}
              <button type="button" className="ghost" onClick={addPerson}>사람</button>
              {person && (
                <button
                  type="button"
                  className="ghost remove"
                  aria-label={`${person.id ?? '이 사람'} 빼기`}
                  onClick={() => { setPeople(shown.filter((_, pi) => pi !== sel.p)); setSel({ p: Math.max(0, sel.p - 1), i: 0 }) }}
                >
                  이 사람 빼기
                </button>
              )}
              {person && (
                <span className="count">관절 18개 중 <strong>{person.body.filter((b) => b[2] >= SEEN).length}개</strong> 보임</span>
              )}
            </div>
            {side}
            <div className="table-head" aria-hidden="true"><span>관절</span><span>X (%)</span><span>Y (%)</span><span>보임</span></div>
            <div id="joint-table">
              {!person ? (
                <p className="empty">사람이 없습니다.</p>
              ) : (
                <>
                  {boxes && person.box && (
                    <fieldset className="box-field">
                      <legend>몸 상자 (%)</legend>
                      <div className="box-grid">
                        {(['왼쪽', '위', '오른쪽', '아래'] as const).map((label, k) => (
                          <label key={label}>
                            <span>{label}</span>
                            <input type="number" step={0.1} min={0} max={100} value={pct(person.box![k])}
                              onChange={(e) => edit(sel.p, (pp) => ({ ...pp, box: pp.box!.map((v, j) => (j === k ? Math.min(1, Math.max(0, Number(e.target.value) / 100)) : v)) as Person['box'] }))} />
                          </label>
                        ))}
                      </div>
                      <button type="button" className="ghost" onClick={() => fitBox(sel.p)}>보이는 관절에 맞추기</button>
                    </fieldset>
                  )}
                  {person.body.map(([x, y, s], i) => {
                    const on = s >= SEEN
                    return (
                      <div key={i} className={`joint-row${i === sel.i ? ' selected' : ''}${on ? '' : ' off'}`} style={{ '--point': COLORS[i] } as React.CSSProperties}>
                        <button type="button" className="name" aria-pressed={i === sel.i} onClick={() => setSel({ p: sel.p, i })}>
                          <span className="dot" aria-hidden="true" />{JOINT_NAMES[i]}
                        </button>
                        {(['X', 'Y'] as const).map((axis, k) => (
                          <input key={axis} type="number" step={0.1} aria-label={`${JOINT_NAMES[i]} ${axis} (%)`} disabled={!on}
                            value={on ? pct(k ? y : x) : ''}
                            onChange={(e) => moveJoint(sel.p, i, k ? x : Number(e.target.value) / 100, k ? Number(e.target.value) / 100 : y)} />
                        ))}
                        <label className="check">
                          <input type="checkbox" checked={on} aria-label={`${JOINT_NAMES[i]} 보임`}
                            onChange={() => edit(sel.p, (pp) => ({ ...pp, body: pp.body.map((b, bi) => (bi === i ? [b[0], b[1], on ? 0 : 1] : b)) }))} />
                        </label>
                      </div>
                    )
                  })}
                </>
              )}
            </div>
            <div className="commit">
              {note && <p className="version-note">{note}</p>}
              {busy && <p role="status" className="note">저장 중…</p>}
              {error && <p role="alert" className="invalid" title={error}>{error}</p>}
              <button type="button" className="primary save" disabled={busy || (!people && !inspector)} onClick={() => void save()}>{saveLabel}</button>
            </div>
          </aside>
        )}
        {!inspector && (
          <div className="pose-save">
            {busy && <p role="status" className="note">저장 중…</p>}
            {error && <p role="alert" className="invalid" title={error}>{error}</p>}
            <button type="button" className="primary save" disabled={busy || (!people && !inspector)} onClick={() => void save()}>{saveLabel}</button>
          </div>
        )}
      </div>
    </div>
  )
}

/**
 * A pose map's points over its source image (the studio's control editor). "Save" sends the
 * points to control.extract, which only redraws, and hands back the new map: the drawing stays in
 * the backend, in DWPose's exact style.
 */
export function PoseMapEditor({ map, onDone, onClose }: { map: number; onDone: (map: number) => void; onClose: () => void }) {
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
      title={`포즈 · #${map}`}
      saveLabel="포즈 저장"
      inspector // the joint list brings back what the extractor hid and adds people it missed
      onSave={async (people) => onDone(await runJob('control.extract', { source: request.source, type: 'pose', keypoints: toMap(people) }))}
      onClose={onClose}
    />
  )
}

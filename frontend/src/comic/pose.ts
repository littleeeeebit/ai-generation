import type { components } from '../api/schema'
import { SEEN, type Person, type Pt } from '../openpose.ts'

/** The pose benchmark screen's conversions (phase 15), apart from it for node --test. */
export type GT = components['schemas']['GTPerson']
export type Pred = { box: [number, number, number, number]; body: Pt[] }
export type Scored = { id: string; pred: number | null; visible: number; correct: number; usable: boolean }
export type Eval = { persons: Scored[]; false: number[]; false_joints: number }
/** GET /comic-pose-benchmarks/{bid}/runs/{rid}: one sample of a run. */
export type RunSample = { people: Pred[]; given: Pred[]; seconds: number; eval: Eval; eval_given: Eval }

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))

export const toPerson = (g: GT): Person => ({ id: g.id, box: g.box, body: g.joints.map(([x, y, v]) => [x, y, v ? 1 : 0]), face: [], hands: [] })

/** What the backend accepts: visible joints inside the image, hidden ones within -1..2. */
export const toGT = (p: Person): GT => ({
  id: p.id!,
  box: p.box!,
  joints: p.body.map(([x, y, s]) => (s >= SEEN ? [clamp(x, 0, 1), clamp(y, 0, 1), true] : [clamp(x, -1, 2), clamp(y, -1, 2), false])),
})

/** A prediction as an editable pose map: the joints at the run's threshold or above shown, the rest hidden. */
export const toEditable = (people: Pred[], t: number): Person[] =>
  people.map((p) => ({ body: p.body.map(([x, y, s]): Pt => [x, y, s >= t ? 1 : 0]), face: [], hands: [] }))

export { toMap } from '../openpose.ts'

/** A test image fails when a person's pose is not usable or a false person is drawn. */
export const failed = (s: RunSample) => s.eval.persons.some((p) => !p.usable) || s.eval.false.length > 0

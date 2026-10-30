/** [x, y, score]; x and y are fractions of the image. */
export type Pt = [number, number, number]
/** A pose person; `box` (x0, y0, x1, y1, fractions) and `id` only where the editor annotates. */
export type Person = { body: Pt[]; face: Pt[]; hands: Pt[][]; box?: [number, number, number, number]; id?: string }

// The backend's drawing (engine/preprocess.py): OpenPose limbs, 1-based, and their colours.
export const LIMBS = [[2, 3], [2, 6], [3, 4], [4, 5], [6, 7], [7, 8], [2, 9], [9, 10], [10, 11], [2, 12], [12, 13], [13, 14], [2, 1], [1, 15], [15, 17], [1, 16], [16, 18]]
export const COLORS = [
  '#ff0000', '#ff5500', '#ffaa00', '#ffff00', '#aaff00', '#55ff00', '#00ff00', '#00ff55', '#00ffaa',
  '#00ffff', '#00aaff', '#0055ff', '#0000ff', '#5500ff', '#aa00ff', '#ff00ff', '#ff00aa', '#ff0055',
]
export const JOINT_NAMES = [
  '코', '목', '오른쪽 어깨', '오른쪽 팔꿈치', '오른쪽 손목', '왼쪽 어깨', '왼쪽 팔꿈치', '왼쪽 손목', '오른쪽 엉덩이',
  '오른쪽 무릎', '오른쪽 발목', '왼쪽 엉덩이', '왼쪽 무릎', '왼쪽 발목', '오른쪽 눈', '왼쪽 눈', '오른쪽 귀', '왼쪽 귀',
]
/** A joint is visible at this score or above, as the backend draws. */
export const SEEN = 0.3

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))

/** control.extract's keypoints: body, face and hands only (its Person forbids id and box), points within -1..2. */
export const toMap = (people: Person[]) =>
  people.map(({ body, face, hands }) => {
    const c = (pts: Pt[]) => pts.map(([x, y, s]): Pt => [clamp(x, -1, 2), clamp(y, -1, 2), s])
    return { body: c(body), face: c(face), hands: hands.map(c) }
  })

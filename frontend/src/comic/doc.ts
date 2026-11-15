/** The episode document as the backend stores it (studio/comic/models.py). Coordinates are
 * fractions of the page; the page is W × H output pixels. */
import type { LoraRef } from '../api'

export const W = 1702
export const H = 2400
export const MAX_PAGES = 16
export const MAX_PANELS = 8
export const MAX_SFX = 8
export const MIN_SIDE = 0.02 // of the page, a frame's narrowest side
/** An episode run's stages (runner.STAGES), as the run control names them. */
export const RUN_STAGES: Record<string, string> = {
  beats: '이야기 흐름', pages: '쪽 나누기', panels: '컷 대본', layout: '레이아웃', render: '그리기', colour: '장면 색 맞춤',
  unify: '톤 통일', upscale: '업스케일', bubbles: '말풍선 배치', balloon_art: '말풍선 그림', lettering: '글자 넣기', export: '내보내기',
}

export const EMOTIONS = ['normal', 'shout', 'thought', 'whisper', 'narration'] as const
export type Emotion = (typeof EMOTIONS)[number]
/** The bundled fonts (assets/comic/fonts/manifest.json), by id. */
export const FONTS = { 'noto-sans-kr': 'Noto Sans KR', 'black-han-sans': 'Black Han Sans', gaegu: 'Gaegu', 'gowun-dodum': 'Gowun Dodum' } as const
export type FontId = keyof typeof FONTS
/** Each emotion's font, as lettering.EMOTION_FONT; a bubble's style override replaces it. */
export const EMOTION_FONT: Record<Emotion, FontId> = {
  normal: 'noto-sans-kr', narration: 'noto-sans-kr', shout: 'black-han-sans', thought: 'gaegu', whisper: 'gowun-dodum',
}

export type Point = [number, number]
export type Box = { x: number; y: number; w: number; h: number }
/** What is said. A panel owns its lines, in reading order. */
export type Line = { id: string; speaker_ref?: string | null; emotion: Emotion; text: string }
/** Where and how a line is drawn; `rotation` in degrees about the box centre. `position_locked`
 *  (phase 19): placed by hand, so Place balloons keeps its box and tail until Reset placement. */
export type Bubble = {
  id: string; line_id: string; mode: 'vector' | 'generated'; box: Box; tail: Point | null; rotation: number; style_overrides: { font_id: FontId | null }
  generated?: {
    source_id: number; mask_id: number; art_id: number; roi: number[]
    size?: [number, number] | null
    crop: { rect: number[]; scale: number[]; crop_id: number; inpaint_id: number }
    interior_polygon: Point[]; interior: number[] | null; confidence: number; seed: number
    detection: 'accepted' | 'manual' | 'fallback_vector'; reason: string | null
    interior_detection?: 'accepted' | 'manual' | null
    hash: string; prompt: string; seconds: number | null; peak_mib: number | null
  } | null
  position_locked?: boolean
}
/** Where a speaker is in a panel's art (phase 19): `point` a fraction of the art; `single_face` is
 *  proposed from the panel's only face until confirmed; `staging` (phase 19.5) from the face identified
 *  as the speaker while the art follows the scene's staging; `manual` is the user's. */
export type SpeakerAnchor = { speaker_ref: string; point: Point; source: 'manual' | 'single_face' | 'staging'; confirmed: boolean }
/** A rectangle of the panel's art (fractions of it) balloons stay off (phase 19). */
export type Region = Box & { id: string }
export const MAX_REGIONS = 8
/** A sound's loudness: its rung on the size ladder (lettering.sfx_px). */
export type SfxSize = 'small' | 'medium' | 'large'
export const SFX_SIZES: Record<SfxSize, string> = { small: '작게', medium: '보통', large: '크게' }
/** `size`, `anchor` (who makes it, a cast ref; null the panel's action) and `rotation_hint` come
 *  from the panel script; placement sets x, y, font_px and rotation from them unless
 *  `position_locked` (placed by hand). */
export type Sfx = {
  id: string; text: string; x: number; y: number; rotation: number; font_id: FontId; font_px: number
  fill: string; stroke: string; stroke_px: number; behind_bubbles: boolean
  size?: SfxSize; anchor?: string | null; rotation_hint?: number | null; position_locked?: boolean
}
export type Crop = { mode: 'cover' | 'contain'; focal: Point }
export const SIDES = ['top', 'right', 'bottom', 'left'] as const
export type Side = (typeof SIDES)[number]
export const MIN_VERTICES = 3
export const MAX_VERTICES = 8
/** `polygon`: 3–8 vertices, clockwise on the page, never crossing itself (a new frame is a
 * rectangle, corners clockwise from the top left); `border` its stroke only; `bleed_edges` the page
 * sides one of its edges lies on, drawn without the stroke. `order` is the reading order; `leads`
 * are character sheet ids (at most MAX_LEADS), `scene_id` one of the episode's scenes; `shot`,
 * `angle` and `extras` (the episode's extras) come from an accepted panel script. `continues_from`
 * (phase 14) names an earlier panel whose kept image this one is redrawn from, at
 * `continuation_strength`, its crop centred on `continuation_focus` (a fraction of the source) or,
 * null, placed around the source's faces. `pose` and `controls` (phase 16): the library pose a
 * render takes and the depth or line maps picked for it (MAX_CONTROLS in all, the pose included).
 * `anchors` and `protected` (phase 19): where each speaker is, and what balloons stay off.
 * `staging_kept` (phase 19.5): the image whose reversed staging the user kept as drawn.
 * `image_id`, `seed`, `render_size` and `mirror` are the server's: a render, an import or the mirror
 * stage sets them (a mirror flips the anchors, areas and focal points with it, in the same write). */
export type Panel = {
  id: string; order: number; polygon: Point[]; border: { enabled: boolean; width: number }; bleed_edges: Side[]
  crop: Crop; prompt: string; lines: Line[]
  edge_intent?: 'unclassified' | 'raster' | 'scene'; edge_source?: number | null
  leads: number[]; scene_id: string | null; shot: string | null; angle: string | null; extras: string[]
  colour_mode: ColourMode | null // set only by the user; null follows the episode
  continues_from: string | null; continuation_strength: number; continuation_focus: Point | null
  pose?: PanelPose; controls?: PanelControl[] // absent on a panel made here: the server's defaults
  anchors?: SpeakerAnchor[]; protected?: Region[]; staging_kept?: number | null
  image_id: number | null; seed: number | null; render_size: [number, number] | null; mirror?: boolean
  prose?: string // the accepted script's prose; absent, the server keeps what it holds (service.TEXT_HELD)
  outfits?: Record<string, string> // cast ref -> complete wardrobe; absent keeps saved tags
}
/** `auto` takes the library's best fit at render time, `pinned` the entry at `pose_revision`, `off`
 * none. strength/start/end drive the pose control; `fit` places the pose in the render size. */
export type PanelPose = {
  mode: 'auto' | 'pinned' | 'off'; pose_id: string | null; pose_revision: number | null
  strength: number; start: number; end: number; fit: 'contain' | 'cover'
}
export const DEFAULT_POSE: PanelPose = { mode: 'auto', pose_id: null, pose_revision: null, strength: 0.7, start: 0, end: 0.8, fit: 'contain' }
export type PanelControl = { type: 'depth' | 'any'; map: number; strength: number; start: number; end: number }
/** `layout_id`: the library template the frames were last set from (they may be edited since). */
export type Page = { id: string; index: number; side: 'left' | 'right'; panels: Panel[]; bubbles: Bubble[]; sfx: Sfx[]; layout_id?: string | null }
/** Where and when panels happen: a location sheet and the scene's own tags. `staging` (phase 19.5):
 *  who stands where, right to left (cast refs); empty, the speaking order (staged). `setting`: the
 *  scene's place in prose; absent, the server keeps what it holds (service.TEXT_HELD). */
export type Scene = { id: string; location_id: number | null; lighting_tags: string; time_tags: string; staging?: string[]; setting?: string }

/** A scene's effective staging, right to left (staging.of): its own list of people its panels draw,
 *  else who speaks, in the order they first do (reading order), then the leads who never speak. */
export function staged(scene: Scene, panels: Panel[]): string[] {
  const drawn = [...new Set(panels.flatMap(cast))]
  if (scene.staging?.length) return scene.staging.filter((r) => drawn.includes(r))
  const spoken = [...new Set(panels.flatMap((p) => speakers(p).filter((r) => cast(p).includes(r))))]
  return [...spoken, ...drawn.filter((r) => r.startsWith('lead:') && !spoken.includes(r))]
}

/** Drop staging and outfit entries for people a cast edit no longer draws. */
export function prune<D extends Doc>(d: D): D {
  const drawn = (sid: string) => new Set(d.pages.flatMap((pg) => pg.panels.filter((p) => p.scene_id === sid).flatMap(cast)))
  const orphaned = (p: Panel) => Object.keys(p.outfits ?? {}).some(r => !cast(p).includes(r))
  if (!d.scenes.some((s) => s.staging?.some((r) => !drawn(s.id).has(r))) && !d.pages.some(pg => pg.panels.some(orphaned))) return d
  return { ...d, scenes: d.scenes.map((s) => (s.staging?.length ? { ...s, staging: s.staging.filter((r) => drawn(s.id).has(r)) } : s)),
    pages: d.pages.map(pg => ({ ...pg, panels: pg.panels.map(p => orphaned(p)
      ? { ...p, outfits: Object.fromEntries(Object.entries(p.outfits!).filter(([r]) => cast(p).includes(r))) } : p) })) }
}
/** The episode's lettering limits (checked on save). */
export type ColourMode = 'colour' | 'monochrome'
/** The episode's lettering limits and render defaults (models.EpisodeSettings). */
export type Settings = {
  max_chars: number; bubbles_per_panel: number; colour_mode: ColourMode
  style_tags: string
  style_loras: Required<LoraRef>[]
  male_baseline: string // each gender's cast candidates and redraws only, never a panel
  female_baseline: string
  expand?: { provider: 'gemini' | 'deepseek' | 'local'; model?: string | null } | null
  candidates: number // phase 13: images a render makes, 1 unscored (default 2)
  detail_faces: boolean // phase 14: the kept candidate's faces redrawn (default on)
  detail_strength: number // its denoise, 0.05–1 (default 0.4)
  colour_match: boolean // phase 17: scenes' panels matched to their reference (default on)
  scene_colour: Record<string, SceneColour> // scene id -> its colour settings; absent: the defaults
  unify: UnifySettings // phase 18: the unifying pass (default on)
  upscale: UpscaleSettings // phase 21: per-panel SeedVR2 (default off)
  renderer: Renderer // MOSS 3: what panels render on (default anima)
  cfg_end: number // speed 2: the fraction of an Anima render's steps CFG runs on (0.5–1; 1 for an older episode)
}
/** The panel renderer: Anima, or MOSS Base with CharRef, which skips Anima's pose, face detail,
 *  continuation and unifying pass (service.ANIMA_ONLY), per panel or (MOSS 4, `moss_page`) a whole
 *  page at once from its layout. */
export type Renderer = 'anima' | 'moss' | 'moss_page' | 'hybrid'
/** Per-panel SeedVR2 (models.UpscaleSettings): the episode's default, each panel's override and the
 *  panels shown as their source. */
export type UpscaleSettings = { enabled: boolean; panels: Record<string, boolean>; original: string[] }

/** Which panels Upscale runs (the saved views: `required` and not done) and which wait on an error
 *  (a stale colour match or pass); a failed one runs again. `ids` in reading order. */
export function upscaleTargets(ids: string[], views: Record<string, { required: boolean; status?: string | null; waits: string | null }>):
  { wanted: string[]; waiting: string[] } {
  const needed = ids.filter((pid) => views[pid]?.required && views[pid].status !== 'done')
  const waits = (pid: string) => !!views[pid].waits
  return { wanted: needed.filter((pid) => !waits(pid)), waiting: needed.filter(waits) }
}
/** The pages an opened episode has placed under older placement rules (bubbles.VERSION) to place
 *  again, and the key it is sent under. None while none is outdated, while a placement runs (its
 *  end re-reads the episode and this asks again), or when these same pages were already sent
 *  (`sent`), so a run that failed is not sent again in a loop. */
export function outdatedPlacement(episode: { id: string; bubbles: Record<string, { outdated?: boolean }>; bubbles_run?: { status: string } | null },
  sent: ReadonlySet<string>): { key: string; pages: string[] } | null {
  const pages = Object.entries(episode.bubbles).filter(([, v]) => v.outdated).map(([pid]) => pid)
  const key = `${episode.id}:${pages.join(',')}`
  return !pages.length || episode.bubbles_run?.status === 'running' || sent.has(key) ? null : { key, pages }
}

/** The unifying pass (models.UnifySettings): a light i2i per scene panel, strength 0.2–0.35;
 *  `original`: panels shown as before the pass. */
export type UnifySettings = { enabled: boolean; strength: number; steps: number; retain_pose: boolean; original: string[] }
/** A scene's colour match (models.SceneColour): the reference (null: the first accepted panel), the
 *  blend, and the panels left as rendered. */
export type SceneColour = { reference_panel_id: string | null; strength: number; excluded: string[] }
export const DEFAULT_SCENE_COLOUR: SceneColour = { reference_panel_id: null, strength: 0.5, excluded: [] }
/** The panel's own colour mode when the user set one, else the episode's (prompts.colour_mode). */
export const colourMode = (p: Panel, settings?: Settings): ColourMode => p.colour_mode ?? settings?.colour_mode ?? 'colour'
export type Doc = { title: string; revision: number; settings: Settings; pages: Page[]; scenes: Scene[] }
export const MAX_LEADS = 3
/** Why an episode with no character cannot run: script.NO_LEAD, word for word (a backend test checks). */
export const NO_LEAD = '인물을 하나 이상 고름: 인물 시트가 없으면 컷마다 같은 사람으로 그릴 수 없음'
export const SHOTS = { close_up: '클로즈업', bust: '가슴 위', cowboy: '허벅지 위', full_body: '전신', wide: '원경' } as const
export type Shot = keyof typeof SHOTS
/** A pose library entry as a picker lists it: shot, people and action tags. */
export const entryLabel = (e: { shot: string; head_count: number; action_tags: string[] }) =>
  `${SHOTS[e.shot as Shot]} · ${e.head_count}명${e.action_tags.length ? ` · ${e.action_tags.join(', ')}` : ''}`
/** A row of the panel script's craft report (script.craft_report), as one Korean line: what it
 *  checks, what was measured, and its tone. A failing row the script is refused for is `refused`;
 *  any other failing row is a `notice`, which never blocks. */
export type CraftRow = { rule: string; status: 'pass' | 'fail' | 'na'; value: number | string[] | null; limit: number | number[] | string[] | null; refuses: boolean }
export type CraftTone = 'pass' | 'refused' | 'notice' | 'na'
const shotsKo = (v: unknown) => (Array.isArray(v) ? v.map((s) => SHOTS[s as Shot] ?? s).join(', ') : '')
const CRAFT: Record<string, [string, (r: CraftRow) => string, string]> = { // label, measured value, why na
  panels: ['컷 수', (r) => `${r.value}개 (4–6개가 보통)`, ''],
  shots: ['샷 변화', (r) => `같은 샷·앵글 최대 ${r.value}연속 (2까지)`, '컷 없음'],
  opens_wide: ['장면 첫 컷', (r) => `${shotsKo(r.value)} (원경이나 전신)`, '이 쪽에서 시작하는 장면 없음'],
  dominant: ['주인공 컷', (r) => `가장 높은 강조가 가운데값보다 ${r.value} 높음 (${r.limit} 이상)`, '컷이 3개 미만이라 크고 작은 컷의 위계를 만들 수 없음'],
  close_ups: ['대사 있는 클로즈업 연달아', (r) => `${r.value}번 (0번)`, '컷 없음'],
  sfx: ['효과음', (r) => `${r.value}/${r.limit}개`, ''],
  lines: ['컷당 대사', (r) => `최대 ${r.value}/${r.limit}줄`, ''],
  tiers: ['단 사이 틈 일직선', (r) => `어긋난 몫 ${r.value} (0)`, '레이아웃 전'],
  order: ['틀 순서', (r) => (r.value === 0 ? '읽히는 순서와 같음' : '읽히는 순서와 다름'), '레이아웃 전'],
  dominant_area: ['가장 큰 틀', (r) => (r.value === 0 ? '다음 틀의 1.5배 이상' : `두드러지지 않음 (${r.value}, 0이 통과)`), '레이아웃 전'],
}
export function craftLine(r: CraftRow): { label: string; text: string; tone: CraftTone } {
  const [label, value, na] = CRAFT[r.rule] ?? [r.rule, () => String(r.value), '']
  const tone: CraftTone = r.status === 'na' ? 'na' : r.status === 'pass' ? 'pass' : r.refuses ? 'refused' : 'notice'
  return { label, text: r.status === 'na' ? na : value(r), tone }
}
export const ANGLES: Record<string, string> = { eye_level: '눈높이', above: '위에서', below: '아래에서', dutch: '기울임' }
/** One change script.settle_craft made to a repaired panel script (PanelsScript.settled). */
export type CraftChange = { page: number; panel: number; field: string; before: string | number | null; after: string | number | null; rule: string }
const DIGIT_RO = ['으로', '로', '로', '으로', '로', '로', '으로', '로', '로', '로'] // 영 일 이 삼 사 오 육 칠 팔 구
/** 으로 or 로 after `word`, by how its last syllable (or digit) is read: 로 after a vowel or ㄹ. */
const ro = (word: string) => {
  const c = word.charCodeAt(word.length - 1)
  if (c >= 0x30 && c <= 0x39) return DIGIT_RO[c - 0x30]
  const tail = c >= 0xac00 && c <= 0xd7a3 ? (c - 0xac00) % 28 : 0
  return tail === 0 || tail === 8 ? '로' : '으로'
}
const SETTLE_WHY: Record<string, string> = {
  opens_wide: '장면의 첫 컷은 장소가 보이도록',
  shots: '같은 구도와 앵글이 세 컷 연달아 나오지 않도록',
  close_ups: '말하는 클로즈업이 연달아 나오지 않도록',
  dominant: '한 쪽에 두드러지는 컷이 하나 있도록',
  continuation: '이어 그릴 앞 컷과 구도나 앵글이 달라져서',
}
/** A settled change as one Korean line, e.g. 3쪽 2컷: 구도를 클로즈업에서 가슴 위로 바꿨습니다 (…). */
export function settledLine(c: CraftChange): string {
  const word = (v: string | number | null) =>
    typeof v === 'number' ? String(Math.round(v * 100) / 100) : c.field === 'shot' ? SHOTS[v as Shot] ?? String(v) : ANGLES[String(v)] ?? String(v)
  const swap = (what: string, quote = '') => {
    const [b, a] = [word(c.before), word(c.after)]
    return `${what} ${quote}${b}${quote}에서 ${quote}${a}${quote}${ro(a)} 바꿨습니다`
  }
  const what = c.field === 'continues_from' ? '앞 컷에서 이어 그리기를 풀었습니다'
    : c.field === 'shot' ? swap('구도를') : c.field === 'angle' ? swap('앵글을', "'") : swap('강조를')
  return `${c.page}쪽 ${c.panel}컷: ${what} (${SETTLE_WHY[c.rule] ?? c.rule})`
}
export const MAX_SCENES = 32

/** JSON with sorted keys: objects the client makes and the server's dumps compare equal. */
function canonical(v: unknown): string {
  if (Array.isArray(v)) return `[${v.map(canonical).join(',')}]`
  if (v && typeof v === 'object') {
    const entries = Object.entries(v).filter(([, x]) => x !== undefined).sort(([a], [b]) => (a < b ? -1 : 1))
    return `{${entries.map(([k, x]) => `${JSON.stringify(k)}:${canonical(x)}`).join(',')}}`
  }
  return JSON.stringify(v)
}

/** What a client may change, as one comparable string. */
function editable(d: Snapshot): string {
  return canonical({
    title: d.title,
    settings: d.settings,
    scenes: d.scenes,
    pages: d.pages.map((p) => ({ ...p, bubbles: p.bubbles.map(({ generated: _g, ...rest }) => rest), panels: p.panels.map(({ image_id: _i, seed: _s, render_size: _r, mirror: _m, ...rest }) => rest) })),
  })
}

export const dirty = (base: Doc, draft: Doc) => editable(base) !== editable(draft)

/** Repair controls read the same validated artwork as the current preview; cached draft art is for undo. */
export function previewBalloon(bubble: Bubble, key: string,
  preview: { key: string; balloon_art?: Record<string, Bubble['generated']> } | null): Bubble {
  return { ...bubble, generated: preview?.key === key ? preview.balloon_art?.[bubble.id] ?? null : null }
}

/**
 * Move a local draft (edited from `base`) onto a newer `server` document. When the server changed
 * only what it owns (a render or import set a panel's image), the draft keeps its edits on the new
 * revision with the server's images; when something a client edits changed too (another window
 * saved, a page split accepted), null: the caller reports the conflict instead of overwriting it.
 * A draft with no edits of its own has nothing to lose: it is the server's document.
 */
export function rebase<D extends Doc>(base: Doc, draft: D, server: D): D | null {
  if (editable(draft) === editable(base)) return server
  return editable(server) === editable(base) ? withOwned(draft, server) : null
}

/**
 * A save's or an import's response (`server`) landing while the form kept changing: edits made
 * after `sent` went out stay on top of the new revision; with none, the server's document.
 */
export function land<D extends Doc>(sent: Doc, current: D, server: D): D {
  return editable(current) === editable(sent) ? server : rebase(server, current, server)!
}

/** Characters a line counts against its limit: NFC code points, line breaks aside. */
export const lineLength = (text: string) => [...text.normalize('NFC').replace(/\n/g, '')].length

// --- geometry ---------------------------------------------------------------------------------

/** 4 decimals (a quarter of an output pixel): a corner computed as x + w never lands a hair past 1. */
const r4 = (v: number) => Math.round(v * 1e4) / 1e4
const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi)

export function bounds(polygon: Point[]): Box {
  const xs = polygon.map((p) => p[0])
  const ys = polygon.map((p) => p[1])
  const x = Math.min(...xs)
  const y = Math.min(...ys)
  return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y }
}

export function rectangle({ x, y, w, h }: Box): Point[] {
  const [x0, y0, x1, y1] = [r4(x), r4(y), r4(x + w), r4(y + h)]
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
}

/** A box moved and sized back inside the trim rectangle: size first, then position. */
export function clampBox(b: Box, min = MIN_SIDE): Box {
  const w = r4(clamp(b.w, min, 1))
  const h = r4(clamp(b.h, min, 1))
  return { x: r4(clamp(b.x, 0, 1 - w)), y: r4(clamp(b.y, 0, 1 - h)), w, h }
}

export const clampPoint = ([x, y]: Point): Point => [r4(clamp(x, 0, 1)), r4(clamp(y, 0, 1))]

/** Twice the signed area; positive when the vertices run clockwise on the page (y down). */
const area2 = (ps: Point[]) => ps.reduce((s, [x, y], i) => { const [u, v] = ps[(i + 1) % ps.length]; return s + x * v - u * y }, 0)

/** Whether edge a–b lies on a page side (models.on_side). */
const onSide = ([ax, ay]: Point, [bx, by]: Point, side: Side) =>
  side === 'top' ? ay === 0 && by === 0 : side === 'bottom' ? ay === 1 && by === 1 : side === 'left' ? ax === 0 && bx === 0 : ax === 1 && bx === 1
const edgesOf = (ps: Point[]) => ps.map((p, i) => [p, ps[(i + 1) % ps.length]] as const)

/** A panel with a new frame: vertices at 4 decimals inside the page and clockwise, and only the
 *  bleed sides it still has an edge on (so a moved frame stops bleeding where it left the edge). */
export function withFrame(p: Panel, polygon: Point[]): Panel {
  let ps = polygon.map(clampPoint)
  if (area2(ps) < 0) ps = ps.reverse()
  return { ...p, polygon: ps, bleed_edges: p.bleed_edges.filter((s) => edgesOf(ps).some(([a, b]) => onSide(a, b, s))) }
}

/** A frame moved by (dx, dy) as one piece, stopped at the page's edges. */
export function movePolygon(polygon: Point[], dx: number, dy: number): Point[] {
  const b = bounds(polygon)
  const mx = clamp(dx, -b.x, 1 - b.x - b.w)
  const my = clamp(dy, -b.y, 1 - b.y - b.h)
  return polygon.map(([x, y]) => clampPoint([x + mx, y + my]))
}

/** A frame scaled from its bounding box into `box` (the inspector's X, Y, width and height). */
export function fitPolygon(polygon: Point[], box: Box): Point[] {
  const b = bounds(polygon)
  return polygon.map(([x, y]) => clampPoint([box.x + ((x - b.x) / b.w) * box.w, box.y + ((y - b.y) / b.h) * box.h]))
}

/** A vertex added in the middle of the edge that starts at vertex `i`. */
export const insertVertex = (polygon: Point[], i: number): Point[] => {
  const [[ax, ay], [bx, by]] = [polygon[i], polygon[(i + 1) % polygon.length]]
  return [...polygon.slice(0, i + 1), clampPoint([(ax + bx) / 2, (ay + by) / 2]), ...polygon.slice(i + 1)]
}

/**
 * Bleed to a page side: the edge whose middle is nearest that side is put on it (both its vertices
 * move there), and the side joins the panel's bleed sides. Off: only the flag goes; the frame stays.
 */
export function setBleed(p: Panel, side: Side, on: boolean): Panel {
  if (!on) return { ...p, bleed_edges: p.bleed_edges.filter((s) => s !== side) }
  const axis = side === 'top' || side === 'bottom' ? 1 : 0
  const to = side === 'top' || side === 'left' ? 0 : 1
  const n = p.polygon.length
  let best = 0
  p.polygon.forEach((a, i) => {
    const d = (q: Point, r: Point) => Math.abs((q[axis] + r[axis]) / 2 - to)
    if (d(a, p.polygon[(i + 1) % n]) < d(p.polygon[best], p.polygon[(best + 1) % n])) best = i
  })
  const polygon = p.polygon.map((v, i) => (i === best || i === (best + 1) % n ? (axis ? [v[0], to] : [to, v[1]]) as Point : v))
  const next = withFrame(p, polygon)
  return { ...next, bleed_edges: SIDES.filter((s) => s === side || next.bleed_edges.includes(s)) }
}

export const inOrder = (panels: Panel[]) => [...panels].sort((a, b) => a.order - b.order)

/** Where an image of `size` is drawn in the panel's frame, in page pixels (render.placement): scaled
 *  to cover or fit it, the focal point as near the frame's centre as the fit allows. */
export function artRect(p: Panel, size: readonly [number, number]): Box {
  const f = bounds(p.polygon)
  const [x, y, w, h] = [f.x * W, f.y * H, f.w * W, f.h * H]
  const s = (p.crop.mode === 'cover' ? Math.max : Math.min)(w / size[0], h / size[1])
  const [dw, dh] = [size[0] * s, size[1] * s]
  const axis = (start: number, span: number, drawn: number, focal: number) =>
    drawn <= span ? start + (span - drawn) * focal : start + Math.min(Math.max(span / 2 - focal * drawn, span - drawn), 0)
  return { x: axis(x, w, dw, p.crop.focal[0]), y: axis(y, h, dh, p.crop.focal[1]), w: dw, h: dh }
}
/** A point of the art (fractions of it) on the page, in pixels, and back (clamped to the art). */
export const onArt = ([u, v]: Point, a: Box): Point => [a.x + u * a.w, a.y + v * a.h]
export const ofArt = ([x, y]: Point, a: Box): Point => clampPoint([(x - a.x) / a.w, (y - a.y) / a.h])
/** Whoever speaks in the panel's written lines (narration aside), each once, in line order (bubbles.speakers). */
export const speakers = (p: Panel) =>
  [...new Set(p.lines.filter((l) => l.emotion !== 'narration' && l.speaker_ref && l.text.trim()).map((l) => l.speaker_ref!))]
/** Who the panel draws, as a line's speaker_ref names them (models.Panel.cast). */
export const cast = (p: Panel) => [...p.leads.map((i) => `lead:${i}`), ...p.extras.map((e) => `extra:${e}`)]

// The page's gutters (models.GUTTER / TIER_GUTTER): 34 px between panels in a tier, twice that in
// pixels between tiers.
export const GUTTER = 0.02 // of the page's width
export const TIER_GUTTER = 0.0284 // of the page's height

/** `n` frames as equal rows, read right to left and top to bottom: the frames in reading order.
 * One or two panels get a row each; from three, two cells a row, the last alone when `n` is odd. */
export function grid(n: number): Box[] {
  const [left, top, width, height, gutter] = [0.06, 0.05, 0.88, 0.9, GUTTER]
  const perRow = n <= 2 ? 1 : 2
  const rows = Math.ceil(n / perRow)
  const rowH = (height - TIER_GUTTER * (rows - 1)) / rows
  const out: Box[] = []
  for (let r = 0; r < rows; r++) {
    const cells = r === rows - 1 && n % perRow === 1 && perRow === 2 ? 1 : perRow
    const cellW = (width - gutter * (cells - 1)) / cells
    for (let c = 0; c < cells; c++) {
      out.push({ x: r4(left + width - (c + 1) * cellW - c * gutter), y: r4(top + r * (rowH + TIER_GUTTER)), w: r4(cellW), h: r4(rowH) })
    }
  }
  return out
}

const uuid = () => crypto.randomUUID()

const bubbleFor = (line: Line, box: Box): Bubble =>
  ({ id: uuid(), line_id: line.id, mode: 'vector', box, tail: null, rotation: 0, style_overrides: { font_id: null } })
export const newSfx = (): Sfx => ({
  id: uuid(), text: '', x: 0.3, y: 0.82, rotation: -12, font_id: 'black-han-sans', font_px: 120,
  fill: '#ffffff', stroke: '#000000', stroke_px: 17, behind_bubbles: false,
  size: 'medium', anchor: null, rotation_hint: null, position_locked: false,
})

/** A new page as the backend makes one (models.blank_page): one frame with an empty line, its
 *  bubble at the top right (read first), and an SFX. */
export function blankPage(index: number): Page {
  const line: Line = { id: uuid(), emotion: 'normal', text: '' }
  return {
    id: uuid(),
    index,
    side: index % 2 === 0 ? 'left' : 'right',
    panels: [{ ...blankPanel(uuid(), 0), polygon: rectangle({ x: 0.06, y: 0.05, w: 0.88, h: 0.9 }), lines: [line] }],
    bubbles: [bubbleFor(line, { x: 0.58, y: 0.08, w: 0.3, h: 0.14 })],
    sfx: [newSfx()],
  }
}

// --- lines ---------------------------------------------------------------------------------------

/** Line id -> the panel that owns it and the line. */
export function owners(page: Page): Map<string, { panel: Panel; line: Line }> {
  return new Map(page.panels.flatMap((panel) => panel.lines.map((line) => [line.id, { panel, line }] as const)))
}

/** A new empty line, read last in its panel, with a balloon in the panel's top right, each
 *  further one lower. Returns the page and the new bubble's id. */
export function addLine(page: Page, panelId: string): [Page, string] {
  const panel = page.panels.find((p) => p.id === panelId)!
  const f = bounds(panel.polygon)
  const w = Math.min(0.3, f.w * 0.9)
  const h = Math.min(0.14, f.h * 0.5)
  const line: Line = { id: uuid(), emotion: 'normal', text: '' }
  const n = panel.lines.length
  // Stacked down the panel's right side, never past its edges (a narrow panel has no room to inset).
  const x = Math.max(f.x, f.x + f.w - w - 0.02)
  const y = Math.max(f.y, Math.min(f.y + 0.02 + n * (h + 0.01), f.y + f.h - h - 0.01))
  const bubble = bubbleFor(line, clampBox({ x, y, w, h }))
  return [{
    ...page,
    panels: page.panels.map((p) => (p.id === panelId ? { ...p, lines: [...p.lines, line] } : p)),
    bubbles: [...page.bubbles, bubble],
  }, bubble.id]
}

/** A line and the bubbles drawing it, gone. */
export function removeLine(page: Page, lineId: string): Page {
  return {
    ...page,
    panels: page.panels.map((p) => ({ ...p, lines: p.lines.filter((l) => l.id !== lineId) })),
    bubbles: page.bubbles.filter((b) => b.line_id !== lineId),
  }
}

/** A line moved to another panel, read last there; its balloon stays where it is. */
export function moveLine(page: Page, lineId: string, panelId: string): Page {
  const line = owners(page).get(lineId)?.line
  if (!line) return page
  return {
    ...page,
    panels: page.panels.map((p) => ({
      ...p, lines: p.id === panelId ? [...p.lines.filter((l) => l.id !== lineId), line] : p.lines.filter((l) => l.id !== lineId),
    })),
  }
}

/** One line's fields changed. */
export const editLine = (page: Page, lineId: string, patch: Partial<Line>): Page => ({
  ...page,
  panels: page.panels.map((p) => ({ ...p, lines: p.lines.map((l) => (l.id === lineId ? { ...l, ...patch } : l)) })),
})

/** A scene gone, its colour settings with it, and every panel that was in it now in none. */
export const removeScene = <D extends Doc>(d: D, id: string): D => ({
  ...d,
  settings: { ...d.settings, scene_colour: Object.fromEntries(Object.entries(d.settings.scene_colour ?? {}).filter(([k]) => k !== id)) },
  scenes: d.scenes.filter((s) => s.id !== id),
  pages: d.pages.map((p) => ({ ...p, panels: p.panels.map((q) => (q.scene_id === id ? { ...q, scene_id: null } : q)) })),
})

/** Reading order after pages were added, moved or deleted: the first page is a left page. */
export const renumber = (pages: Page[]): Page[] =>
  pages.map((p, i) => ({ ...p, index: i, side: i % 2 === 0 ? 'left' : 'right' }))

/** A panel as the backend's defaults make one (models.Panel), with no frame yet. */
function blankPanel(id: string, order: number): Panel {
  return {
    id, order, polygon: [], border: { enabled: true, width: 6 }, bleed_edges: [], edge_intent: 'unclassified', edge_source: null,
    crop: { mode: 'cover', focal: [0.5, 0.5] }, prompt: '',
    lines: [], leads: [], scene_id: null, shot: null, angle: null, extras: [], colour_mode: null, continues_from: null, continuation_strength: 0.45, continuation_focus: null,
    image_id: null, seed: null, render_size: null, mirror: false,
  }
}

/** The pages without a continuation to a panel they no longer hold (a deleted panel or page). */
export function unlink(pages: Page[]): Page[] {
  const ids = new Set(pages.flatMap((p) => p.panels.map((q) => q.id)))
  const gone = (q: Panel) => q.continues_from != null && !ids.has(q.continues_from)
  if (!pages.some((p) => p.panels.some(gone))) return pages
  return pages.map((p) => (p.panels.some(gone) ? { ...p, panels: p.panels.map((q) => (gone(q) ? { ...q, continues_from: null } : q)) } : p))
}

/** Add a panel: the page becomes the equal-row grid with the new panel read last. */
export function addPanel(page: Page, id = uuid()): Page {
  const panels = [...inOrder(page.panels), blankPanel(id, page.panels.length)]
  const cells = grid(panels.length)
  return { ...page, panels: panels.map((p, i) => withFrame({ ...p, order: i }, rectangle(cells[i]))) }
}

/** Remove a panel; the others keep their frames and close up their reading order. Its lines go
 * with it, and their balloons; written ones never do (linesToRemoveFirst blocks the delete). */
export function removePanel(page: Page, id: string): Page {
  const gone = new Set(page.panels.find((p) => p.id === id)?.lines.map((l) => l.id))
  const panels = inOrder(page.panels.filter((p) => p.id !== id)).map((p, i) => ({ ...p, order: i }))
  return { ...page, panels, bubbles: page.bubbles.filter((b) => !gone.has(b.line_id)) }
}

/** Frames in reading order, as a library template gives them (GET /comic-layouts). */
export type LayoutFrames = { id: string; panels: { order: number; polygon: Point[] }[] }

/** Anything changed in a panel since addPanel made it, frame (its border and bleed too) and place
 *  aside: a line (written or not, so its balloon too), prompt, crop, render, scene, cast, camera
 *  or colour mode. */
const holdsWork = (p: Panel) => {
  const frame = { id: '', order: 0, polygon: [], border: null, bleed_edges: [] }
  return canonical({ ...p, ...frame }) !== canonical({ ...blankPanel('', 0), ...frame })
}

/** Panels holding work that a layout with `count` frames leaves no frame for (0: it fits). */
export const panelsBeyond = (page: Page, count: number) => inOrder(page.panels).slice(count).filter(holdsWork).length

/**
 * The page on a library layout: its panels take the frames in reading order (story order is the
 * page's, never the layout's). Frames beyond the panels become empty panels; panels beyond the
 * frames go, only as addPanel made them (the caller checks panelsBeyond first). A balloon and its
 * tail keep their place relative to their panel's frame, and their size.
 */
export function applyLayout(page: Page, layout: LayoutFrames): Page {
  const frames = [...layout.panels].sort((a, b) => a.order - b.order)
  const was = new Map(page.panels.map((p) => [p.id, bounds(p.polygon)])) // before addPanel re-grids
  let next = page
  while (next.panels.length < frames.length) next = addPanel(next)
  for (const p of inOrder(next.panels).slice(frames.length)) next = removePanel(next, p.id)
  const panels = inOrder(next.panels)
  const moved = new Map<string, [Box, Box]>() // line id -> the owner's frame before and after
  panels.forEach((p, i) => p.lines.forEach((l) => moved.set(l.id, [was.get(p.id)!, bounds(frames[i].polygon)])))
  const map = ([x, y]: Point, [a, b]: [Box, Box]): Point =>
    clampPoint([b.x + ((x - a.x) / a.w) * b.w, b.y + ((y - a.y) / a.h) * b.h])
  return {
    ...next,
    layout_id: layout.id,
    panels: panels.map((p, i) => withFrame({ ...p, order: i, bleed_edges: [] }, frames[i].polygon.map(([x, y]) => [x, y] as Point))),
    bubbles: next.bubbles.map((b) => {
      const m = moved.get(b.line_id)
      if (!m) return b
      const [x, y] = map([b.box.x + b.box.w / 2, b.box.y + b.box.h / 2], m)
      const f = m[1] // inside the new frame where the balloon fits in it
      const inside = (v: number, lo: number, span: number, size: number) => (size <= span ? clamp(v, lo, lo + span - size) : v)
      const box = { ...b.box, x: inside(x - b.box.w / 2, f.x, f.w, b.box.w), y: inside(y - b.box.h / 2, f.y, f.h, b.box.h) }
      return { ...b, box: clampBox(box), tail: b.tail && map(b.tail, m) }
    }),
  }
}

/** Written lines to delete or move before a panel can go (0: it can). */
export const linesToRemoveFirst = (panel: Panel) => panel.lines.filter((l) => l.text.trim()).length

/** Swap a panel's reading order with its neighbour's (`by` -1: read earlier). */
export function reorderPanel(page: Page, id: string, by: -1 | 1): Page {
  const panels = inOrder(page.panels)
  const i = panels.findIndex((p) => p.id === id)
  const j = i + by
  if (i < 0 || j < 0 || j >= panels.length) return page
  ;[panels[i], panels[j]] = [panels[j], panels[i]]
  return { ...page, panels: panels.map((p, k) => ({ ...p, order: k })) }
}

// --- undo ----------------------------------------------------------------------------------------

export const HISTORY = 50
/** What undo restores: the parts of the document a client edits. */
export type Snapshot = Pick<Doc, 'title' | 'settings' | 'pages' | 'scenes'>
export type History = { past: Snapshot[]; future: Snapshot[]; key: string | null; at: number }
export const emptyHistory: History = { past: [], future: [], key: null, at: 0 }

/**
 * Record the state before an edit. Edits with the same `key` within a second are one command
 * (typing into one field); a drag commits once at its end, so it is one command anyway.
 */
export function remember(h: History, before: Snapshot, key: string | null, now: number): History {
  if (key !== null && key === h.key && now - h.at < 1000) return { ...h, at: now }
  return { past: [...h.past, before].slice(-HISTORY), future: [], key, at: now }
}

/** Undo (`from` past) or redo (`from` future): the snapshot to show and the new history. */
export function step(h: History, current: Snapshot, from: 'past' | 'future'): [History, Snapshot] | null {
  const stack = h[from]
  if (!stack.length) return null
  const to = stack[stack.length - 1]
  const other = from === 'past' ? 'future' : 'past'
  return [{ ...h, [from]: stack.slice(0, -1), [other]: [...h[other], current], key: null }, to]
}

/** The backend's _flip_x: rounded so that twice is exactly the identity. */
const flipX = (x: number) => Math.round((1 - x) * 1e6) / 1e6

/**
 * A snapshot shown again keeps the images the server set since: they are not the client's to undo.
 * A panel whose mirror changed since has what is stored as a fraction of its art flipped to match,
 * as the server's mirror stage does (service._flip): its anchors, protected areas and crop focal
 * point, and the focus of every panel continuing from it.
 */
export function withOwned<D extends Doc>(snapshot: Snapshot, current: D): D {
  const artwork = new Map(current.pages.flatMap((p) => p.bubbles).map((b) => [b.id, b.generated]))
  const owned = new Map(current.pages.flatMap((p) => p.panels).map((p) => [p.id, p]))
  const flipped = new Set(snapshot.pages.flatMap((page) => page.panels)
    .filter((p) => owned.has(p.id) && !!p.mirror !== !!owned.get(p.id)!.mirror).map((p) => p.id))
  const flip = (p: Panel): Panel => ({
    ...p,
    anchors: p.anchors?.map((a) => ({ ...a, point: [flipX(a.point[0]), a.point[1]] })),
    protected: p.protected?.map((r) => ({ ...r, x: Math.max(0, flipX(r.x + r.w)) })),
    crop: { ...p.crop, focal: [flipX(p.crop.focal[0]), p.crop.focal[1]] },
  })
  return {
    ...current,
    title: snapshot.title,
    settings: snapshot.settings,
    scenes: snapshot.scenes,
    pages: snapshot.pages.map((page) => ({
      ...page,
      bubbles: page.bubbles.map((b) => ({ ...b, generated: artwork.get(b.id) ?? null })),
      panels: page.panels.map((p) => {
        const s = owned.get(p.id)
        let q = flipped.has(p.id) ? flip(p) : p
        if (q.continues_from && flipped.has(q.continues_from) && q.continuation_focus)
          q = { ...q, continuation_focus: [flipX(q.continuation_focus[0]), q.continuation_focus[1]] }
        return s ? { ...q, image_id: s.image_id, seed: s.seed, render_size: s.render_size, mirror: s.mirror } : q
      }),
    })),
  }
}

// --- stage state ---------------------------------------------------------------------------------

/** The server's view of a panel's current run (EpisodeDoc.panels), as far as the editor reads it. */
export type StageView = {
  status: string; run_status: string; input_hash: string; image_hash: string | null; image_stale: boolean; cancelling: boolean
  source_stale?: boolean // the panel it continues from is to be detailed again: stale whatever the draft hashes
}
export type PanelState = { status: string; imageStale: boolean }

/** What a panel's render depends on in the draft: its prompt, its frame (the size t2i makes), its
 *  leads and its scene as `scenes` has it, its colour mode and the episode's expansion as
 *  `settings` has them with its style, renderer and CFG end, and the panel it continues from with the strength. The backend hashes
 *  these with the episode's sheet copies (and the source panel's image); this only says whether
 *  they changed. */
export const renderInputs = (p: Panel, scenes: Scene[] = [], settings?: Settings, order: string[] = [], page?: Page) => {
  if (settings?.renderer === 'hybrid' && page) return JSON.stringify([
    inOrder(page.panels).map(q => {
      const scene = scenes.find(s => s.id === q.scene_id)
      return [q.id, q.prompt, q.polygon, q.leads, q.extras, q.shot, q.angle,
        q.outfits ?? {}, q.prose ?? '', colourMode(q, settings), scene && [scene.location_id, scene.lighting_tags, scene.time_tags]]
    }),
    settings.style_tags, settings.style_loras,
  ])
  return renderOf(p, scenes.map((s) => ({ ...s, staging: undefined })), settings, order)
}
const renderOf = (p: Panel, scenes: Scene[], settings: Settings | undefined, order: string[]) =>
  JSON.stringify([p.prompt, p.polygon, p.leads, scenes.find((s) => s.id === p.scene_id) ?? null, p.shot, p.angle, p.extras,
    colourMode(p, settings), settings?.expand ?? null, p.continues_from ?? null, p.continuation_strength ?? 0.45, p.continuation_focus ?? null,
    p.pose ?? DEFAULT_POSE, p.controls ?? [], order, settings?.renderer ?? 'anima', settings?.style_tags ?? '', settings?.style_loras ?? [],
    // speed 2: an Anima panel's CFG end (service.input_hash); 1 for an episode without it, none for MOSS
    (settings?.renderer ?? 'anima') !== 'anima' ? null : (settings?.cfg_end ?? 1)])

/** The people a panel's render hint (phase 19.5, service.render_hint) puts on their sides, right to
 *  left: the staged people it draws, when two or more; else none. `panels`: the episode's, in
 *  reading order (the derived staging follows who speaks first). */
export function hinted(p: Panel, scenes: Scene[], panels: Panel[]): string[] {
  const scene = scenes.find((s) => s.id === p.scene_id)
  const order = scene ? staged(scene, panels.filter((q) => q.scene_id === scene.id)).filter((r) => cast(p).includes(r)) : []
  return order.length > 1 ? order : []
}

/**
 * The hash to read a panel's stage against. The preview's, when it was made from exactly these
 * inputs; none when the panel is as saved (the server's view holds); otherwise '' — changed and
 * not yet hashed (the preview is pending or failed), which no run matches, so an edited panel is
 * never shown current before the backend has hashed what it now is. `scenes` and `savedScenes`,
 * `settings` and `savedSettings`, `order` and `savedOrder` (hinted) are the draft's and the saved document's.
 */
export function draftHash(
  panel: Panel, saved: Panel | undefined, preview: { inputs: Record<string, string>; hashes: Record<string, string> } | undefined,
  scenes: Scene[] = [], savedScenes: Scene[] = [], settings?: Settings, savedSettings?: Settings, order: string[] = [], savedOrder: string[] = [],
  page?: Page, savedPage?: Page,
): string | undefined {
  const now = renderInputs(panel, scenes, settings, order, page)
  if (preview && preview.inputs[panel.id] === now) return preview.hashes[panel.id]
  return saved && renderInputs(saved, savedScenes, savedSettings, savedOrder, savedPage) === now ? undefined : ''
}

/**
 * A panel's state as the editor shows it. `draftHash` is the draft panel's input hash from the
 * preview (the backend's own hash, never recomputed here; see draftHash): with it an unsaved edit
 * already shows what it makes stale, and undoing the edit shows it current again. Without it,
 * the saved state.
 */
export function panelState(s: StageView, draftHash?: string): PanelState {
  if (draftHash === undefined) return { status: s.cancelling ? 'cancelling' : s.status, imageStale: s.image_stale }
  const settled = s.run_status === 'review' || s.run_status === 'accepted'
  return {
    status: s.cancelling ? 'cancelling' : settled ? (draftHash === s.input_hash && !s.source_stale ? s.run_status : 'stale') : s.status,
    imageStale: s.image_hash !== null && s.image_hash !== draftHash,
  }
}

/** Seconds as "40 s" or "1 min 12 s". */
export const seconds = (s: number) => {
  const r = Math.round(s)
  return r < 60 ? `${r} s` : `${Math.floor(r / 60)} min${r % 60 ? ` ${r % 60} s` : ''}`
}

/** `seconds` in the screens' Korean: "40초", "1분 12초". */
export const 초 = (s: number) => {
  const r = Math.round(s)
  return r < 60 ? `${r}초` : `${Math.floor(r / 60)}분${r % 60 ? ` ${r % 60}초` : ''}`
}

/** One candidate's measured render time in the episode (EpisodeDoc.render_estimate). */
export type Estimate = { low: number; high: number; samples: number }

/** What `n` candidates (or passes: `noun`, singular and plural) should take, as a range from the
 *  episode's measured times; null before any. */
export function estimateText(n: number, e: Estimate | null | undefined, noun = ['render', 'renders']): string | null {
  if (!e) return null
  const [lo, hi] = [e.low * n, e.high * n]
  return `about ${seconds(lo)}${Math.round(hi) > Math.round(lo) ? `–${seconds(hi)}` : ''} (from ${e.samples} ${noun[e.samples === 1 ? 0 : 1]})`
}

/** `estimateText` in the screens' Korean: "약 40초–1분 40초 (3회 측정)". */
export function estimateKo(n: number, e: Estimate | null | undefined): string | null {
  if (!e) return null
  const [lo, hi] = [e.low * n, e.high * n]
  return `약 ${초(lo)}${Math.round(hi) > Math.round(lo) ? `–${초(hi)}` : ''} (${e.samples}회 측정)`
}

// --- conflicts -----------------------------------------------------------------------------------

export type Difference = { label: string; mine: string; theirs: string }

/** The words a conflict's labels are made of; the screens pass KO. */
const EN = {
  style_tags: 'Style tags', style_loras: 'Style LoRAs', male_baseline: 'Male baseline prompt', female_baseline: 'Female baseline prompt',
  title: 'Title', max_chars: 'Characters per line', bubbles_per_panel: 'Lines per panel', renderer: 'Renderer', colour_mode: 'Colour mode',
  expand: 'Expansion', candidates: 'Candidates per render', colour_match: 'Colour matching', unify: 'Unifying pass', upscale: 'Panel upscale',
  scene: (n: number) => `Scene ${n}`, sceneColour: 'colour match', page: (n: number) => `Page ${n}`, position: 'position', layout: 'layout',
  panel: (n: number) => `panel ${n}`, line: (n: number) => `line ${n}`, sound: (n: number) => `sound ${n}`, balloon: 'balloon', none: 'none',
  speakers: 'speakers', protected: 'protected areas', kept: 'kept as drawn', speaker: 'speaker', locked: 'placed by hand', missing: '(not there)',
  field: (f: string) => ({ polygon: 'frame', bleed_edges: 'bleed', scene_id: 'scene', colour_mode: 'colour mode', style_overrides: 'style' } as Record<string, string>)[f] ?? f,
}
export const KO: typeof EN = {
  style_tags: '화풍 태그', style_loras: '화풍 LoRA', male_baseline: '남 기본 프롬프트', female_baseline: '여 기본 프롬프트',
  title: '제목', max_chars: '대사 한 줄 글자 수', bubbles_per_panel: '컷당 대사 수', renderer: '렌더러', colour_mode: '색 모드',
  expand: '프롬프트 확장', candidates: '그리기당 후보 수', colour_match: '장면 색 맞춤', unify: '톤 통일', upscale: '컷 업스케일',
  scene: (n) => `장면 ${n}`, sceneColour: '색 맞춤', page: (n) => `${n}쪽`, position: '위치', layout: '레이아웃',
  panel: (n) => `${n}컷`, line: (n) => `대사 ${n}`, sound: (n) => `효과음 ${n}`, balloon: '말풍선', none: '없음',
  speakers: '화자', protected: '보호 영역', kept: '그린 대로 둠', speaker: '화자', locked: '손으로 놓음', missing: '(없음)',
  field: (f) => ({
    order: '순서', polygon: '틀', border: '테두리', bleed_edges: '블리드', crop: '자르기', prompt: '프롬프트', leads: '주요 인물', scene_id: '장면',
    colour_mode: '색 모드', text: '글', emotion: '감정', box: '상자', tail: '꼬리', rotation: '회전', style_overrides: '스타일',
    font_id: '글꼴', font_px: '글자 크기', fill: '채움', stroke: '외곽선', stroke_px: '외곽선 두께', behind_bubbles: '말풍선 뒤',
    size: '크기', anchor: '내는 사람',
  } as Record<string, string>)[f] ?? f,
}

function entries(d: Snapshot, w: typeof EN): Map<string, [string, string]> {
  const out = new Map<string, [string, string]>([['title', [w.title, d.title]]])
  const show = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v))
  out.set('settings:max_chars', [w.max_chars, show(d.settings.max_chars)])
  out.set('settings:bubbles_per_panel', [w.bubbles_per_panel, show(d.settings.bubbles_per_panel)])
  out.set('settings:renderer', [w.renderer, show(d.settings.renderer ?? 'anima')])
  out.set('settings:style_tags', [w.style_tags, d.settings.style_tags ?? ''])
  out.set('settings:style_loras', [w.style_loras, show(d.settings.style_loras ?? [])])
  out.set('settings:male_baseline', [w.male_baseline, d.settings.male_baseline ?? ''])
  out.set('settings:female_baseline', [w.female_baseline, d.settings.female_baseline ?? ''])
  out.set('settings:colour_mode', [w.colour_mode, show(d.settings.colour_mode)])
  out.set('settings:expand', [w.expand, show(d.settings.expand ?? 'off')])
  out.set('settings:candidates', [w.candidates, show(d.settings.candidates)])
  out.set('settings:colour_match', [w.colour_match, show(d.settings.colour_match)])
  out.set('settings:unify', [w.unify, show(d.settings.unify)])
  out.set('settings:upscale', [w.upscale, show(d.settings.upscale)])
  d.scenes.forEach((s, i) => {
    out.set(`scene:${s.id}`, [w.scene(i + 1), show({ ...s, id: undefined })])
    out.set(`scene:${s.id}:colour`, [`${w.scene(i + 1)} · ${w.sceneColour}`, show(d.settings.scene_colour?.[s.id] ?? DEFAULT_SCENE_COLOUR)])
  })
  d.pages.forEach((page, i) => {
    const at = w.page(i + 1)
    out.set(`page:${page.id}`, [`${at} · ${w.position}`, w.page(i + 1).toLowerCase()])
    out.set(`page:${page.id}:layout`, [`${at} · ${w.layout}`, page.layout_id ?? w.none])
    const lines = owners(page)
    for (const p of page.panels) {
      for (const f of ['order', 'polygon', 'border', 'bleed_edges', 'edge_intent', 'edge_source', 'crop', 'prompt', 'leads', 'scene_id', 'colour_mode'] as const) {
        out.set(`panel:${p.id}:${f}`, [`${at} · ${w.panel(p.order + 1)} · ${w.field(f)}`, show(p[f])])
      }
      out.set(`panel:${p.id}:anchors`, [`${at} · ${w.panel(p.order + 1)} · ${w.speakers}`, show(p.anchors ?? [])])
      out.set(`panel:${p.id}:protected`, [`${at} · ${w.panel(p.order + 1)} · ${w.protected}`, show(p.protected ?? [])])
      out.set(`panel:${p.id}:staging_kept`, [`${at} · ${w.panel(p.order + 1)} · ${w.kept}`, show(p.staging_kept ?? null)])
      p.lines.forEach((l, n) => {
        const label = `${at} · ${w.panel(p.order + 1)} · ${w.line(n + 1)}`
        out.set(`line:${l.id}:panel`, [`${label} · ${w.position}`, `${w.panel(p.order + 1)}, ${w.line(n + 1)}`])
        for (const f of ['text', 'emotion'] as const) out.set(`line:${l.id}:${f}`, [`${label} · ${w.field(f)}`, show(l[f])])
        out.set(`line:${l.id}:speaker`, [`${label} · ${w.speaker}`, l.speaker_ref ?? w.none])
      })
    }
    for (const b of page.bubbles) {
      const o = lines.get(b.line_id)
      const label = o ? `${at} · ${w.panel(o.panel.order + 1)} · ${w.line(o.panel.lines.indexOf(o.line) + 1)}` : `${at} · ${w.balloon}`
      for (const f of ['box', 'tail', 'rotation', 'style_overrides'] as const) {
        out.set(`bubble:${b.id}:${f}`, [`${label} · ${w.field(f)}`, show(b[f])])
      }
      out.set(`bubble:${b.id}:locked`, [`${label} · ${w.locked}`, show(!!b.position_locked)])
    }
    page.sfx.forEach((s, n) => {
      for (const f of ['text', 'x', 'y', 'rotation', 'font_id', 'font_px', 'fill', 'stroke', 'stroke_px', 'behind_bubbles'] as const) {
        out.set(`sfx:${s.id}:${f}`, [`${at} · ${w.sound(n + 1)} · ${w.field(f)}`, show(s[f])])
      }
      for (const f of ['size', 'anchor'] as const) out.set(`sfx:${s.id}:${f}`, [`${at} · ${w.sound(n + 1)} · ${w.field(f)}`, show(s[f] ?? null)])
      out.set(`sfx:${s.id}:locked`, [`${at} · ${w.sound(n + 1)} · ${w.locked}`, show(!!s.position_locked)])
    })
  })
  return out
}

/** What differs between a local draft and the server's document, field by field. */
export function differences(mine: Snapshot, theirs: Snapshot, words: typeof EN = EN): Difference[] {
  const a = entries(mine, words)
  const b = entries(theirs, words)
  const out: Difference[] = []
  for (const key of new Set([...a.keys(), ...b.keys()])) {
    const [x, y] = [a.get(key), b.get(key)]
    if (x?.[1] !== y?.[1]) out.push({ label: (x ?? y)![0], mine: x ? x[1] : words.missing, theirs: y ? y[1] : words.missing })
  }
  return out
}

// --- the layout Choice's providers (phases 11–12)

export type Provider = 'jev' | 'mica'
export const PROVIDER_NAME: Record<Provider, string> = { jev: 'Jev', mica: 'Mica' }

/** What Mica's helper measured for a run: load time, its share of the card at the peak, release. */
export function runtimeText(m: Record<string, unknown> | null | undefined): string | null {
  if (!m) return null
  const n = (k: string) => (typeof m[k] === 'number' ? (m[k] as number) : null)
  if (m.fits === false) return `들어가지 않음: 약 ${n('estimate_mib')?.toLocaleString()} MiB 필요, ${((n('total_mib') ?? 0) - (n('baseline_mib') ?? 0)).toLocaleString()} MiB 남음`
  const peak = n('peak_mib') !== null && n('baseline_mib') !== null ? (n('peak_mib')! - n('baseline_mib')!) : null
  return [
    n('load_seconds') !== null ? `${n('load_seconds')!.toFixed(1)}초에 로드` : '로드 안 됨',
    peak !== null ? `최대 ${peak.toLocaleString()} MiB` : null,
    m.released === true ? 'GPU 반납됨' : m.released === false ? 'GPU 반납 확인 안 됨' : null,
  ].filter(Boolean).join(' · ')
}

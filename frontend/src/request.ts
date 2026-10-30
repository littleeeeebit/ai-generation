import type { ExpandValue, RequestSchema, SchemaProp } from './api'

/**
 * Form values as JSON values. Number inputs hold strings while typing; '' (or no value) means
 * "leave it to the backend" (its default, or a drawn seed).
 */
export type Values = Record<string, unknown>

/** A nullable field's non-null branch merged up, so the form reads its type and bounds. */
export const flat = (p: SchemaProp | undefined): SchemaProp =>
  p?.anyOf ? { ...p.anyOf.find((b) => b.type !== 'null'), ...p, anyOf: undefined } : (p ?? {})

// The Korean name of a request field, for the knobs and the drawer's parameter list. A field not
// listed shows its key.
const LABEL: Record<string, string> = {
  prompt: '프롬프트', negative_prompt: '네거티브 프롬프트', ratios: '비율', ratio: '비율', megapixels: '메가픽셀',
  detail_faces: '얼굴 다듬기', characters: '캐릭터', loras: 'LoRA', controls: '컨트롤', steps: '스텝', cfg: 'CFG',
  cfg_end: 'CFG 끝', cfg_high: 'CFG 높음', sampler: '샘플러', scheduler: '스케줄러', shift: '시프트', seed: '시드',
  batch: '장수', engine: '엔진', variant: '모델', uncond_skip_layer: '건너뛸 층', reference: '참조 그림',
  reference_strength: '참조 강도', source: '원본', strength: '강도', mask: '마스크', lllite_strength: 'LLLite 강도',
  grow: '마스크 넓히기', feather: '경계 흐림', crop_factor: '자르기 배율', max_faces: '최대 얼굴 수',
  face_prompt: '얼굴 프롬프트', none_ok: '얼굴 없어도 됨', points: '점', type: '종류', extractor: '추출기',
  detect_hands: '손 감지', detect_face: '얼굴 감지', keypoints: '키포인트', scale: '배율', max_resolution: '최대 해상도',
  batch_size: '배치 크기', temporal_overlap: '시간 겹침', color_correction: '색 보정', last: '마지막 프레임',
  frames: '프레임', fps: 'FPS', boundary: '경계', motion_amplitude: '움직임 크기', hold: '프레임 유지',
  mode: '유지 방식', fps_out: '출력 FPS', threshold: '문턱값', image: '그림', video: '영상', upscale: '업스케일',
  seconds: '초', turbo: '터보', turbo_strength: '터보 강도', video_shift: '영상 시프트', audio_shift: '소리 시프트',
  mute: '소리 없음', references: '참조', filename: '파일 이름',
}
export const fieldLabel = (k: string) => LABEL[k] ?? k

// Enum values that are words rather than names (samplers and schedulers keep theirs).
const OPTION: Record<string, Record<string, string>> = {
  hold: { none: '없음', twos: '2프레임씩', threes: '3프레임씩', auto: '자동' },
}
export const optionLabel = (k: string, v: string) => OPTION[k]?.[v] ?? v

export function initialValues(schema: RequestSchema): Values {
  return Object.fromEntries(Object.entries(schema.properties).map(([k, p]) => [k, p.default ?? '']))
}

// What every Anima pipeline means the same way. Switching modes keeps these and resets the rest:
// megapixels, for one, is a budget in t2i and "keep the source's size" (null) in i2i.
const SHARED = [
  'prompt', 'negative_prompt', 'loras', 'steps', 'cfg', 'cfg_end', 'sampler', 'scheduler', 'shift', 'seed',
  'batch', 'expand', 'source', 'mask', 'controls', 'characters',
]

/** t2i's image size for a W:H ratio at a pixel budget (t2i_anima.size): sides a multiple of 16. */
export function ratioSize(ratio: string, megapixels: number): { w: number; h: number } {
  const [rw, rh] = ratio.split(':').map(Number)
  const px = megapixels * 1024 ** 2
  return { w: Math.round(Math.sqrt((px * rw) / rh) / 16) * 16, h: Math.round(Math.sqrt((px * rh) / rw) / 16) * 16 }
}

/** Only the schema's own fields: one H3 form feeds four pipelines, each refusing the others'. */
export const pick = (schema: RequestSchema, values: Values): Values =>
  Object.fromEntries(Object.entries(values).filter(([k]) => k in schema.properties))

/** H3's frame count for a length: the next 17n + 5 at 24 fps (pipelines/h3.frames). */
export const h3Frames = (seconds: number) => Math.ceil((seconds * 24 - 5) / 17) * 17 + 5

// Measured on this machine (phase 9, RTX 3080 10 GB, kitchen INT8, 4 steps), k = the latent size
// relative to 0.4 MP × 5 s (124 frames): encoder streamed from disk plus setup 72 s whatever k;
// a step 11 s at k = 1 and 42 s at 0.4 MP × 14 s (k = 2.78), so linear layers plus attention's k²;
// video decode 20 s per k; audio 2 s per k. Jobs: 139 s and 296 s.
const H3_AT = { mp: 0.4, frames: 124, fixed: 72, step: 8.7, attention: 2.3, video: 20, audio: 2 }

/** The backend's MAX_LATENT (pipelines/h3.py): the largest size the 10 GB card samples. */
export const H3_MAX_SIZE = 3.0

/** pipelines/h3.latent_size: the sequence relative to 0.4 MP × 5 s; a reference is one more latent frame. */
export function h3Size(values: Values): number {
  const mp = Number(values.megapixels) || 0.4
  const refs = Array.isArray(values.references) ? values.references.length : 0
  return (mp / H3_AT.mp) * (h3Frames(Number(values.seconds) || 5) / 4 + refs) / (H3_AT.frames / 4)
}

/** A job's minutes before submit, H3 already loaded. */
export function h3Minutes(values: Values): number {
  const steps = Number(values.steps) || 4
  const k = h3Size(values)
  const step = k * H3_AT.step + k * k * H3_AT.attention
  const s = H3_AT.fixed + steps * step + k * (H3_AT.video + (values.mute === true ? 0 : H3_AT.audio))
  return Math.round(s / 6) / 10
}

// Between models (Anima and MOSS) only what means the same to both: their sampling knobs and
// negatives differ, so each keeps its own defaults.
const ACROSS = ['prompt', 'seed', 'batch', 'characters', 'ratios']

/** The pipelines that run Anima's sampler. */
export const ANIMA = new Set(['t2i.anima', 'i2i.anima', 'inpaint.anima', 'detail.face'])

/** A stored request with its effective settings: an Anima request stored before speed 2 has no
 *  `cfg_end` and ran CFG on every step (anima_base._legacy_cfg_end), so its own value is 1, not the
 *  form's default. */
export const ownRequest = (pipeline: string, request: Values): Values =>
  ANIMA.has(pipeline) && !('cfg_end' in request) ? { ...request, cfg_end: 1 } : request

/** detail.face's bar for redrawing artifact `source`'s faces: the image's own settings, so its faces
 *  are redrawn as it was drawn (an upload has none: the backend tags it for a prompt). */
export function detailValues(schema: RequestSchema, pipeline: string, request: Values, source: number): Values {
  const req = ownRequest(pipeline, request)
  const own = pipeline === 'upload' ? {} : Object.fromEntries(
    ['prompt', 'negative_prompt', 'loras', 'cfg', 'cfg_end', 'sampler', 'scheduler', 'shift', 'seed', 'controls']
      .filter((k) => k in req).map((k) => [k, req[k]]),
  )
  return { ...initialValues(schema), ...own, source }
}

/** The model family of an image pipeline: MOSS's, or Anima's for every other. */
export const familyOf = (pipeline: string) => (pipeline.endsWith('.moss') ? 'moss' : 'anima')

/** The bar's values for another pipeline's schema: shared fields carried, the rest defaults;
 *  `across`: the other pipeline is another family's. */
export function retarget(schema: RequestSchema, values: Values, across = false): Values {
  const kept = (across ? ACROSS : SHARED).filter((k) => k in schema.properties && k in values).map((k) => [k, values[k]])
  return { ...initialValues(schema), ...Object.fromEntries(kept) }
}

/** The bar's values on a switch from pipeline `from` to `to`: within one pipeline (MOSS Base ↔
 *  SFT, whose `variant` the caller sets) every value stays; otherwise `retarget`. */
export const switchValues = (schema: RequestSchema, from: string, to: string, values: Values): Values =>
  from === to ? values : retarget(schema, values, familyOf(to) !== familyOf(from))

/**
 * Values -> request body. Numeric schema fields are parsed from their input text; every other
 * value goes as it is, including keys the schema does not list (a copied phase 1 width/height):
 * the backend accepts or refuses those, so the frontend needs no rule per field. Blank and null
 * values are left to the backend's default, except a null the schema allows: a copied MOSS
 * skip layer of null means "skip no block", not the default 22. `expand`: sent only while the
 * expansion box holds an idea, and only to a schema that has it (MOSS has not); the prompt box's
 * tags then go as they are, the locked tags the LLM writes after.
 */
/**
 * One request for `batch` N as N requests of one each, queued as N jobs (user, 2026-09-26: a
 * queue, not a batch), so each has its own place in the queue, progress and cancel. The seed
 * steps by one per image as the backend's batch did; without a seed each job draws its own.
 */
export function split(req: Record<string, unknown>): Record<string, unknown>[] {
  const n = typeof req.batch === 'number' && req.batch > 1 ? req.batch : 1
  if (n === 1) return [req]
  return Array.from({ length: n }, (_, b) => ({
    ...req,
    batch: 1,
    ...(typeof req.seed === 'number' ? { seed: (req.seed + b) % 2 ** 32 } : {}),
  }))
}

export function toRequest(schema: RequestSchema, values: Values): Record<string, unknown> {
  const req: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(values)) {
    if (v === null && schema.properties[k]?.anyOf?.some((b) => b.type === 'null')) req[k] = null
    if (v === undefined || v === null || (typeof v === 'string' && v.trim() === '')) continue
    if (k === 'expand') {
      const { idea, provider, model } = v as ExpandValue
      if (idea.trim() !== '' && k in schema.properties) req[k] = model ? { idea, provider, model } : { idea, provider }
      continue
    }
    const type = flat(schema.properties[k]).type
    if (typeof v === 'string' && type === 'integer') req[k] = parseInt(v, 10)
    else if (typeof v === 'string' && type === 'number') req[k] = parseFloat(v)
    else req[k] = v
  }
  return req
}

/** The Text to video bar's own fields: t2i's (but `batch`: the recipe draws one image) and the
 *  upscale switch. The video's fields are the Animate bar's, shared with that mode. */
export function t2vSchema(t2i: RequestSchema): RequestSchema {
  const { batch: _, ...image } = t2i.properties
  return { properties: { ...image, upscale: { type: 'boolean', default: false, title: 'Upscale when done' } } }
}

/** The t2v recipe's request: the image as a t2i request, the video as an i2v one without its
 *  frames (the recipe's image is the first), and the hold run as the recipe's last step. The
 *  image's characters are the video's too: tags for the motion prompt, their video LoRAs. */
export function t2vRequest(t2i: RequestSchema, i2v: RequestSchema, image: Values, video: Values): Record<string, unknown> {
  const { upscale, ...rest } = image
  const { source: _s, last: _l, hold, ...motion } = video
  if ('characters' in i2v.properties) motion.characters = rest.characters ?? []
  return {
    image: toRequest(t2i, rest),
    video: toRequest(i2v, motion),
    upscale: upscale === true,
    hold: typeof hold === 'string' && hold !== '' ? hold : 'none',
  }
}

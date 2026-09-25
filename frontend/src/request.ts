import type { ExpandValue, RequestSchema, SchemaProp } from './api'

/**
 * Form values as JSON values. Number inputs hold strings while typing; '' (or no value) means
 * "leave it to the backend" (its default, or a drawn seed).
 */
export type Values = Record<string, unknown>

/** A nullable field's non-null branch merged up, so the form reads its type and bounds. */
export const flat = (p: SchemaProp | undefined): SchemaProp =>
  p?.anyOf ? { ...p.anyOf.find((b) => b.type !== 'null'), ...p, anyOf: undefined } : (p ?? {})

export function initialValues(schema: RequestSchema): Values {
  return Object.fromEntries(Object.entries(schema.properties).map(([k, p]) => [k, p.default ?? '']))
}

// What every Anima pipeline means the same way. Switching modes keeps these and resets the rest:
// megapixels, for one, is a budget in t2i and "keep the source's size" (null) in i2i.
const SHARED = [
  'prompt', 'negative_prompt', 'loras', 'steps', 'cfg', 'sampler', 'scheduler', 'shift', 'seed',
  'batch', 'expand', 'source', 'mask', 'controls',
]

/** t2i's image size for a W:H ratio at a pixel budget (t2i_anima.size): sides a multiple of 16. */
export function ratioSize(ratio: string, megapixels: number): { w: number; h: number } {
  const [rw, rh] = ratio.split(':').map(Number)
  const px = megapixels * 1024 ** 2
  return { w: Math.round(Math.sqrt((px * rw) / rh) / 16) * 16, h: Math.round(Math.sqrt((px * rh) / rw) / 16) * 16 }
}

/** The bar's values for another pipeline's schema: shared fields carried, the rest defaults. */
export function retarget(schema: RequestSchema, values: Values): Values {
  const kept = SHARED.filter((k) => k in schema.properties && k in values).map((k) => [k, values[k]])
  return { ...initialValues(schema), ...Object.fromEntries(kept) }
}

/**
 * Values -> request body. Numeric schema fields are parsed from their input text; every other
 * value goes as it is, including keys the schema does not list (a copied phase 1 width/height):
 * the backend accepts or refuses those, so the frontend needs no rule per field. The one
 * exception is `expand`: its switch keeps the idea while off, so it is sent only while on.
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
    if (v === undefined || v === null || (typeof v === 'string' && v.trim() === '')) continue
    if (k === 'expand') {
      const { on, model, ...rest } = v as ExpandValue
      if (on) req[k] = model ? { ...rest, model } : rest
      continue
    }
    const type = flat(schema.properties[k]).type
    if (typeof v === 'string' && type === 'integer') req[k] = parseInt(v, 10)
    else if (typeof v === 'string' && type === 'number') req[k] = parseFloat(v)
    else req[k] = v
  }
  return req
}

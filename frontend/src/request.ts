import type { ExpandValue, RequestSchema } from './api'

/**
 * Form values as JSON values. Number inputs hold strings while typing; '' (or no value) means
 * "leave it to the backend" (its default, or a drawn seed).
 */
export type Values = Record<string, unknown>

export function initialValues(schema: RequestSchema): Values {
  return Object.fromEntries(Object.entries(schema.properties).map(([k, p]) => [k, p.default ?? '']))
}

/**
 * Values -> request body. Numeric schema fields are parsed from their input text; every other
 * value goes as it is, including keys the schema does not list (a copied phase 1 width/height):
 * the backend accepts or refuses those, so the frontend needs no rule per field. The one
 * exception is `expand`: its switch keeps the idea while off, so it is sent only while on.
 */
export function toRequest(schema: RequestSchema, values: Values): Record<string, unknown> {
  const req: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(values)) {
    if (v === undefined || v === null || (typeof v === 'string' && v.trim() === '')) continue
    if (k === 'expand') {
      const { on, model, ...rest } = v as ExpandValue
      if (on) req[k] = model ? { ...rest, model } : rest
      continue
    }
    const type = schema.properties[k]?.type
    if (typeof v === 'string' && type === 'integer') req[k] = parseInt(v, 10)
    else if (typeof v === 'string' && type === 'number') req[k] = parseFloat(v)
    else req[k] = v
  }
  return req
}

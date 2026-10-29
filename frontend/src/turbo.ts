/** Anima's Turbo mode in the image window (speed plan 1): the official Turbo LoRA with the steps
 *  and CFG its card gives. On is a value of the request itself, the LoRA among `loras`, so a
 *  copied image's parameters come back in the mode they were made in. */
export const TURBO_MODEL = 'anima-turbo-lora' // the models screen's name for the file
export const TURBO_LORA = 'anima-turbo-lora-v0.2.safetensors'
export const TURBO = { steps: 10, cfg: 1 }

type Values = Record<string, unknown>
type Ref = { name: string }

const refs = (v: Values) => (v.loras as Ref[] | undefined) ?? []

export const isTurbo = (v: Values) => refs(v).some((r) => r.name === TURBO_LORA)

/** The form's defaults, and how many LoRAs a request takes (`MAX_LORAS`). */
export type Form = { steps: unknown; cfg: unknown; maxLoras: number }

/** Whether Turbo can be on: it is, or its LoRA still fits beside the ones chosen. */
export const turboFits = (v: Values, maxLoras: number) =>
  isTurbo(v) || refs(v).length < maxLoras

/** Turbo on: the LoRA first at strength 1, and its steps and CFG; unchanged when it does not fit.
 *  Off: the LoRA out, and steps and CFG back to the form's defaults. */
export function setTurbo(v: Values, on: boolean, form: Form): Values {
  const others = refs(v).filter((r) => r.name !== TURBO_LORA)
  if (on && others.length >= form.maxLoras) return v
  return on
    ? { ...v, ...TURBO, loras: [{ name: TURBO_LORA, strength_model: 1, strength_te: 1 }, ...others] }
    : { ...v, steps: form.steps, cfg: form.cfg, loras: others }
}

/** A new LoRA list for the form. The Turbo LoRA arriving or leaving (a chip added or removed)
 *  turns Turbo on or off as its button does, so its steps and CFG never outlive it, nor it them. */
export function setLoras(v: Values, loras: Ref[], form: Form): Values {
  const next = { ...v, loras }
  return isTurbo(next) === isTurbo(v) ? next : setTurbo(next, isTurbo(next), form)
}

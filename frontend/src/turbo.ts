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

/** Turbo on: the LoRA first at strength 1, and its steps and CFG. Off: the LoRA out, and steps
 *  and CFG back to the form's `defaults`. */
export function setTurbo(v: Values, on: boolean, defaults: { steps: unknown; cfg: unknown }): Values {
  const others = refs(v).filter((r) => r.name !== TURBO_LORA)
  return on
    ? { ...v, ...TURBO, loras: [{ name: TURBO_LORA, strength_model: 1, strength_te: 1 }, ...others] }
    : { ...v, steps: defaults.steps, cfg: defaults.cfg, loras: others }
}

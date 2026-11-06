import type { RequestSchema, SchemaProp } from './api'
import { Input } from './components/ui/input'
import { Label } from './components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './components/ui/select'
import { fieldLabel, flat, optionLabel, type Values } from './request'

// Input step per numeric field; the rest step by 1 (integers) or 0.5 (numbers). Wan's frames
// step by 4 from 17, so every value is 4n + 1.
const STEP: Record<string, number> = {
  megapixels: 0.05, strength: 0.05, cfg_end: 0.05, crop_factor: 0.25, frames: 4, motion_amplitude: 0.05, boundary: 0.01,
}

/** One labelled knob per schema field in `keys`, in the schema's order: a select for an enum, a
 *  number field for the rest. */
export function Knobs({ schema, values, keys, onChange }: {
  schema: RequestSchema
  values: Values
  keys: (k: string) => boolean
  onChange: (k: string, v: unknown) => void
}) {
  return Object.entries(schema.properties)
    .filter(([k]) => keys(k))
    .map(([k, raw]) => [k, flat(raw)] as const)
    .map(([k, p]) => (
      <Field key={k} label={fieldLabel(k)}>
        {p.enum ? (
          <Select value={String(values[k] ?? p.default ?? '')} onValueChange={(v) => onChange(k, v)}>
            <SelectTrigger aria-label={fieldLabel(k)} className="w-40"><SelectValue /></SelectTrigger>
            <SelectContent>
              {p.enum.map((o) => <SelectItem key={o} value={o}>{optionLabel(k, o)}</SelectItem>)}
            </SelectContent>
          </Select>
        ) : (
          <NumberInput name={k} prop={p} value={String(values[k] ?? '')} onChange={(v) => onChange(k, v)} />
        )}
      </Field>
    ))
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <Label className="text-xs font-medium text-muted-foreground">{label}</Label>
      {children}
    </div>
  )
}

function NumberInput({ name, prop, value, onChange }: { name: string; prop: SchemaProp; value: string; onChange: (v: string) => void }) {
  const max = prop.maximum ?? (prop.exclusiveMaximum !== undefined ? prop.exclusiveMaximum - 1 : undefined)
  const wide = max !== undefined && max > 9999
  return (
    <Input
      aria-label={fieldLabel(name)}
      type="number"
      inputMode="numeric"
      min={prop.minimum}
      max={max}
      step={prop.multipleOf ?? STEP[name] ?? (prop.type === 'number' ? 0.5 : 1)}
      // No default: the backend draws one (seed). A null default: the source decides (megapixels).
      placeholder={prop.default === undefined ? '무작위' : prop.default === null ? '원본' : undefined}
      value={value}
      className={`tabular-nums ${wide ? 'w-28' : 'w-20'}`} // never wider than 112px (DESIGN.md)
      onChange={(e) => onChange(e.target.value)}
    />
  )
}

import { SlidersHorizontal, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { EXPAND_OFF, type ExpandValue, type RequestSchema, type WanLoraRef } from './api'
import { Button } from './components/ui/button'
import { Textarea } from './components/ui/textarea'
import { ExpandControls } from './ExpandControls'
import { Knobs } from './Knobs'
import { WanLoraChips } from './LoraChips'
import type { Values } from './request'

// Laid out by hand: the frames are the bar's chips (Animate) or the recipe's own image (Text to
// video); origin is shown in the drawer, never edited.
const PLACED = new Set(['prompt', 'negative_prompt', 'loras', 'expand', 'origin', 'source', 'last'])
// The distilled model's sampling and the motion tuning (phase 8 A/B): right as they are for
// nearly every clip, so they wait behind "Advanced" with the negative prompt, and the everyday
// row stays one line.
const ADVANCED = new Set(['steps', 'cfg', 'cfg_high', 'sampler', 'scheduler', 'shift', 'boundary', 'motion_amplitude'])

/** The i2v form: what moves (written, or an idea the LLM writes it from), Wan LoRA pairs, and
 *  the clip's knobs. `children` ends the knob row (the bar's Generate). */
export function AnimatePanel({ schema, values, onChange, onSubmit, recipe = false, children }: {
  schema: RequestSchema
  values: Values
  onChange: (v: Values) => void
  onSubmit: () => void
  recipe?: boolean // inside Text to video, under the image's fields
  children?: React.ReactNode
}) {
  const [advanced, setAdvanced] = useState(false)
  const set = (k: string, v: unknown) => onChange({ ...values, [k]: v })
  const expand = typeof values.expand === 'object' && values.expand !== null ? (values.expand as ExpandValue) : EXPAND_OFF
  return (
    <div className="space-y-3">
      {recipe && <h3 className="border-t pt-3 text-xs font-medium text-muted-foreground">Video</h3>}
      <Textarea
        aria-label="Motion prompt"
        autoFocus={!recipe}
        rows={2}
        value={String(values.prompt ?? '')}
        placeholder={
          expand.on ? 'Kept before what the LLM writes (optional)'
            : 'What moves: she turns to the camera, her hair swaying; the camera slowly pushes in'
        }
        className="max-h-48 min-h-14 resize-none text-sm"
        onChange={(e) => set('prompt', e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); onSubmit() } }}
      />
      {expand.on && (
        <ExpandControls
          value={expand}
          placeholder="Motion idea, in any language: she spins her umbrella and laughs"
          onChange={(v) => set('expand', v)}
          onSubmit={onSubmit}
        />
      )}
      <WanLoraChips value={(values.loras as WanLoraRef[] | undefined) ?? []} onChange={(v) => set('loras', v)} />
      <div className="flex flex-wrap items-end gap-3">
        <Knobs schema={schema} values={values} keys={(k) => !PLACED.has(k) && !ADVANCED.has(k)} onChange={set} />
        <Button
          type="button"
          variant={expand.on ? 'secondary' : 'ghost'}
          size="sm"
          className="text-sm"
          aria-pressed={expand.on}
          title="An LLM writes the motion prompt from your idea and the first frame"
          onClick={() => set('expand', { ...expand, on: !expand.on })}
        >
          <Sparkles />
          Expand
        </Button>
        <Button
          type="button"
          variant={advanced ? 'secondary' : 'ghost'}
          size="sm"
          className="text-sm"
          aria-expanded={advanced}
          onClick={() => setAdvanced((a) => !a)}
        >
          <SlidersHorizontal />
          Advanced
        </Button>
        {children}
      </div>
      {advanced && (<>
        <div className="flex flex-wrap items-end gap-3">
          <Knobs schema={schema} values={values} keys={(k) => ADVANCED.has(k)} onChange={set} />
        </div>
        {/* Wan's own default negative, rarely touched, so it waits here too. */}
        <Textarea
          aria-label={recipe ? 'Video negative prompt' : 'Negative prompt'}
          rows={2}
          value={String(values.negative_prompt ?? '')}
          className="max-h-32 min-h-12 resize-none text-sm"
          onChange={(e) => set('negative_prompt', e.target.value)}
        />
      </>)}
    </div>
  )
}

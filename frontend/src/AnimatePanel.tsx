import { SlidersHorizontal, Sparkles, VolumeX, Zap } from 'lucide-react'
import { useState } from 'react'
import { VIDEO_EXPAND_OFF, type ExpandValue, type H3LoraRef, type RequestSchema, type WanLoraRef } from './api'
import { Button } from './components/ui/button'
import { Textarea } from './components/ui/textarea'
import { ExpandControls } from './ExpandControls'
import { Knobs } from './Knobs'
import { CharacterChips } from './CharacterChips'
import { H3LoraChips, WanLoraChips } from './LoraChips'
import { RatioPicker } from './RatioPicker'
import { H3_MAX_SIZE, h3Minutes, h3Size, type Values } from './request'

// Laid out by hand: the frames are the bar's chips (Animate) or the recipe's own image (Text to
// video); origin is shown in the drawer, never edited.
const PLACED = new Set([
  'prompt', 'negative_prompt', 'loras', 'expand', 'origin', 'source', 'last', 'ratio', 'references', 'turbo', 'mute',
  'characters', 'cast',
])
// The distilled model's sampling and the motion tuning (phase 8 A/B): right as they are for
// nearly every clip, so they wait behind "Advanced" with the negative prompt, and the everyday
// row stays one line. H3's turbo LoRA strength and shifts likewise.
const ADVANCED = new Set([
  'steps', 'cfg', 'cfg_high', 'sampler', 'scheduler', 'shift', 'boundary', 'motion_amplitude',
  'turbo_strength', 'video_shift', 'audio_shift',
])

/** The video form, Wan's or H3's (by the schema): what moves and, for H3, what is heard (written,
 *  or an idea the LLM writes it from), the LoRAs, and the clip's knobs. `children` ends the knob
 *  row (the bar's Generate). */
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
  const expand = typeof values.expand === 'object' && values.expand !== null ? (values.expand as ExpandValue) : VIDEO_EXPAND_OFF
  const h3 = 'seconds' in schema.properties
  const minutes = h3 ? h3Minutes(values) : null
  const tooBig = h3 && h3Size(values) > H3_MAX_SIZE
  const toggle = (k: string, label: string, title: string, Icon: typeof Zap, patch: (on: boolean) => Values = () => ({})) => (
    <Button
      type="button"
      variant={values[k] === true ? 'secondary' : 'ghost'}
      size="sm"
      className="text-sm"
      aria-pressed={values[k] === true}
      title={title}
      onClick={() => onChange({ ...values, [k]: values[k] !== true, ...patch(values[k] !== true) })}
    >
      <Icon />
      {label}
    </Button>
  )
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
            : h3 ? 'What happens and is heard; speech in double quotes: she smiles and says "See you tomorrow"'
              : 'What moves: she turns to the camera, her hair swaying; the camera slowly pushes in'
        }
        className="max-h-48 min-h-14 resize-none text-sm"
        onChange={(e) => set('prompt', e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); onSubmit() } }}
      />
      {expand.on && (
        <ExpandControls
          value={expand}
          placeholder={h3 ? 'Idea, in any language; speech in double quotes, kept as written: she waves and says "See you tomorrow"'
            : 'Motion idea, in any language: she spins her umbrella and laughs'}
          onChange={(v) => set('expand', v)}
          onSubmit={onSubmit}
        />
      )}
      {/* In Text to video the image's characters are the clip's too (request.t2vRequest). */}
      {!recipe && 'characters' in schema.properties && (
        <CharacterChips value={(values.characters as number[] | undefined) ?? []} onChange={(v) => set('characters', v)} />
      )}
      {h3 ? (
        <H3LoraChips value={(values.loras as H3LoraRef[] | undefined) ?? []} onChange={(v) => set('loras', v)} />
      ) : (
        <WanLoraChips value={(values.loras as WanLoraRef[] | undefined) ?? []} onChange={(v) => set('loras', v)} />
      )}
      {'ratio' in schema.properties && (
        <RatioPicker single ratios={[String(values.ratio || '16:9')]} legacy={undefined} megapixels={values.megapixels} onChange={(r) => set('ratio', r[0])} />
      )}
      <div className="flex flex-wrap items-end gap-3">
        <Knobs schema={schema} values={values} keys={(k) => !PLACED.has(k) && !ADVANCED.has(k)} onChange={set} />
        {h3 && toggle('turbo', 'Turbo', 'The turbo LoRA at 4 steps; off runs 20 steps (Steps under Advanced)', Zap, (on) => ({ steps: on ? 4 : 20 }))}
        {h3 && toggle('mute', 'Mute', 'No sound: the clip has no audio stream', VolumeX)}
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
        {tooBig ? (
          <span className="ml-auto self-center text-xs font-medium text-destructive" title={`Up to ${H3_MAX_SIZE}× the 0.4 MP × 5 s clip fits the 10 GB card (phase 9); the backend refuses more`}>
            Too big for 10 GB: lower Megapixels or Seconds
          </span>
        ) : minutes !== null && (
          <span className="ml-auto self-center text-xs font-medium text-muted-foreground tabular-nums" title="Measured on this machine (phase 9); the first job also loads H3 (~2–3 min)">
            ≈ {minutes} min
          </span>
        )}
        {children}
      </div>
      {advanced && (<>
        <div className="flex flex-wrap items-end gap-3">
          <Knobs schema={schema} values={values} keys={(k) => ADVANCED.has(k)} onChange={set} />
        </div>
        {/* Wan's own default negative, rarely touched, so it waits here too. H3 has none. */}
        {'negative_prompt' in schema.properties && <Textarea
          aria-label={recipe ? 'Video negative prompt' : 'Negative prompt'}
          rows={2}
          value={String(values.negative_prompt ?? '')}
          className="max-h-32 min-h-12 resize-none text-sm"
          onChange={(e) => set('negative_prompt', e.target.value)}
        />}
      </>)}
    </div>
  )
}

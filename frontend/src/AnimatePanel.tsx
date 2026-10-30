import { SlidersHorizontal, VolumeX, Zap } from 'lucide-react'
import { useState } from 'react'
import { VIDEO_EXPAND_EMPTY, type ExpandValue, type H3LoraRef, type RequestSchema, type WanLoraRef } from './api'
import { Button } from './components/ui/button'
import { Textarea } from './components/ui/textarea'
import { Expansion } from './ExpandControls'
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
  const expand = typeof values.expand === 'object' && values.expand !== null ? (values.expand as ExpandValue) : VIDEO_EXPAND_EMPTY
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
      {recipe && <h3 className="border-t pt-3 text-xs font-medium text-muted-foreground">영상</h3>}
      <Textarea
        aria-label="움직임 프롬프트"
        autoFocus={!recipe}
        rows={2}
        value={String(values.prompt ?? '')}
        placeholder={
          expand.idea.trim() ? 'LLM이 쓴 글 앞에 그대로 둘 문장 (선택)'
            : h3 ? '일어나고 들리는 일, 대사는 큰따옴표로: 그녀가 웃으며 "내일 봐"라고 말한다'
              : '움직이는 것: 그녀가 카메라 쪽으로 돌아서고 머리카락이 흔들린다; 카메라가 천천히 다가간다'
        }
        className="max-h-48 min-h-14 resize-none text-sm"
        onChange={(e) => set('prompt', e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); onSubmit() } }}
      />
      {/* The LLM writes the motion prompt from this idea and the first frame. */}
      <Expansion
        value={expand}
        placeholder={h3 ? '확장할 아이디어, 어떤 언어로든 (선택); 큰따옴표 안 대사는 그대로: 그녀가 손을 흔들며 "내일 봐"라고 말한다'
          : '확장할 움직임 아이디어, 어떤 언어로든 (선택): 그녀가 우산을 돌리며 웃는다'}
        onChange={(v) => set('expand', v)}
        onSubmit={onSubmit}
      />
      <div className="flex flex-wrap items-center gap-2">
        {/* In Text to video the image's characters are the clip's too (request.t2vRequest). */}
        {!recipe && 'characters' in schema.properties && (
          <CharacterChips value={(values.characters as number[] | undefined) ?? []} onChange={(v) => set('characters', v)} />
        )}
        {h3 ? (
          <H3LoraChips value={(values.loras as H3LoraRef[] | undefined) ?? []} onChange={(v) => set('loras', v)} />
        ) : (
          <WanLoraChips value={(values.loras as WanLoraRef[] | undefined) ?? []} onChange={(v) => set('loras', v)} />
        )}
      </div>
      {'ratio' in schema.properties && (
        <RatioPicker single ratios={[String(values.ratio || '16:9')]} legacy={undefined} megapixels={values.megapixels} onChange={(r) => set('ratio', r[0])} />
      )}
      <div className="flex flex-wrap items-end gap-3">
        <Knobs schema={schema} values={values} keys={(k) => !PLACED.has(k) && !ADVANCED.has(k)} onChange={set} />
        {h3 && toggle('turbo', '터보', '터보 LoRA로 4스텝; 끄면 20스텝 (스텝은 고급에)', Zap, (on) => ({ steps: on ? 4 : 20 }))}
        {h3 && toggle('mute', '소리 없음', '소리 없이: 영상에 오디오가 없다', VolumeX)}
        <Button
          type="button"
          variant={advanced ? 'secondary' : 'ghost'}
          size="sm"
          className="text-sm"
          aria-expanded={advanced}
          onClick={() => setAdvanced((a) => !a)}
        >
          <SlidersHorizontal />
          고급
        </Button>
        {tooBig ? (
          <span className="ml-auto self-center text-xs font-medium text-destructive" title={`0.4MP × 5초 영상의 ${H3_MAX_SIZE}배까지 10GB 카드에 들어간다 (phase 9); 그 이상은 백엔드가 거절`}>
            10GB에 너무 큼: 메가픽셀이나 초를 줄이세요
          </span>
        ) : minutes !== null && (
          <span className="ml-auto self-center text-xs font-medium text-muted-foreground tabular-nums" title="이 컴퓨터에서 잰 값 (phase 9); 첫 작업은 H3 불러오기가 더해진다 (2~3분)">
            ≈ {minutes}분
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
          aria-label={recipe ? '영상 네거티브 프롬프트' : '네거티브 프롬프트'}
          rows={2}
          value={String(values.negative_prompt ?? '')}
          className="max-h-32 min-h-12 resize-none text-sm"
          onChange={(e) => set('negative_prompt', e.target.value)}
        />}
      </>)}
    </div>
  )
}

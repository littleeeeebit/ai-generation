import { useQuery } from '@tanstack/react-query'
import { llmQuery, type ExpandValue, type Provider } from './api'
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from './components/ui/select'
import { Textarea } from './components/ui/textarea'

// What leaves the machine, said where the choice is made. A Korean idea goes to the translator (a
// setting) first, whichever provider expands it.
export const HOSTED: Record<string, string> = { gemini: 'Gemini', deepseek: 'DeepSeek' }
const NAMES: Record<Provider, string> = { deepseek: 'DeepSeek', gemini: 'Gemini', local: '로컬' }
const sends = (translator = 'gemini'): Record<Provider, string> => {
  const ko = `한국어 아이디어는 ${HOSTED[translator] ?? translator}가 먼저 번역`
  return {
    deepseek: `아이디어를 DeepSeek(중국)로 보냄 · ${ko}`,
    gemini: `아이디어를 Google로 보냄 · ${ko}`,
    local: `이 컴퓨터에서 · ${ko}`,
  }
}
const DEFAULT = 'default' // Radix Select has no empty value; this one means "the provider's default"
/** "hf.co/HauhauCS/Gemma-4-E4B-…:Q4_K_M" -> "Gemma-4-E4B-…:Q4_K_M" */
const modelLabel = (m: string) => m.split('/').at(-1)!
// ponytail: matches Expander.status()'s three English reasons (the comic runner reuses them); an
// unmatched one shows as the backend wrote it.
const reasonText = (r: string) =>
  r.replace(/^(\w+) is not set$/, '$1 없음: 설정에서 입력')
    .replace(/^none installed; run `(.+)`$/, '설치된 모델 없음: $1')
    .replace(/^Ollama is not reachable at (.+)$/, 'Ollama 연결 안 됨: $1')

/** The expansion box under the prompt box: an idea in any language, and on the same row the one
 *  control saying which LLM writes from it. Text here is what turns expansion on. */
export function Expansion({ value, onChange, onSubmit, placeholder }: {
  value: ExpandValue
  onChange: (v: ExpandValue) => void
  onSubmit: () => void
  placeholder: string
}) {
  return (
    // The panel is 400px: the box takes the width and the model select sits under it.
    <div className="flex flex-col gap-2">
      <Textarea
        aria-label="확장 아이디어"
        rows={3}
        value={value.idea}
        placeholder={placeholder}
        className="max-h-60 min-h-16 resize-y text-sm"
        onChange={(e) => onChange({ ...value, idea: e.target.value })}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); onSubmit() } }}
      />
      <LlmChoice value={value} onChange={(v) => onChange({ ...value, ...v })} />
    </div>
  )
}

/** The provider and its model as one select. Each provider's group heads with what leaves the
 *  machine; a provider that is not ready is disabled with its reason, which also shows under the
 *  select while it is chosen. The list is re-read on open, so starting Ollama needs no reload. */
function LlmChoice({ value, onChange }: {
  value: { provider: Provider; model?: string | null }
  onChange: (v: { provider: Provider; model: string | null }) => void
}) {
  const { data: llm, refetch } = useQuery(llmQuery)
  const say = sends(llm?.local.translates_with ?? undefined)
  const current = llm?.[value.provider]
  return (
    <div className="flex max-w-full flex-col items-start gap-1">
      <Select
        value={`${value.provider}|${value.model ?? DEFAULT}`}
        onOpenChange={(open) => open && refetch()}
        onValueChange={(v) => {
          const [provider, model] = v.split('|')
          onChange({ provider: provider as Provider, model: model === DEFAULT ? null : model })
        }}
      >
        <SelectTrigger aria-label="확장 모델" title={say[value.provider]} className="max-w-64">
          <SelectValue>{NAMES[value.provider]}{value.model ? ` · ${modelLabel(value.model)}` : ''}</SelectValue>
        </SelectTrigger>
        <SelectContent position="popper" align="start" className="max-w-[calc(100vw-2rem)]">
          {(Object.keys(NAMES) as Provider[]).map((p) => {
            const off = llm !== undefined && !llm[p].ready
            // The default model is its own item ("기본"), not listed again; a restored model that is
            // no longer listed still shows as the value.
            const chosen = value.provider === p && value.model ? [value.model] : []
            const models = [...new Set([...(llm?.[p].models ?? []).filter((m) => m !== llm?.[p].default_model), ...chosen])]
            return (
              <SelectGroup key={p}>
                <SelectLabel className="whitespace-normal">{NAMES[p]} · {say[p]}{off && ` · ${reasonText(llm[p].reason ?? '')}`}</SelectLabel>
                <SelectItem value={`${p}|${DEFAULT}`} disabled={off}>
                  {NAMES[p]} · 기본{llm ? ` (${modelLabel(llm[p].default_model)})` : ''}
                </SelectItem>
                {models.map((m) => <SelectItem key={m} value={`${p}|${m}`} disabled={off} title={m}>{NAMES[p]} · {modelLabel(m)}</SelectItem>)}
              </SelectGroup>
            )
          })}
        </SelectContent>
      </Select>
      {current && !current.ready && <p role="status" className="text-xs font-medium text-destructive">{reasonText(current.reason ?? '')}</p>}
    </div>
  )
}

/** Which LLM writes: the provider (labelled with what leaves the machine) and its model. A provider
 *  that is not ready is disabled with its reason, which also shows beside the selects while chosen. */
export function LlmPicker({ value, onChange, labels, label, className = 'w-80', modelClassName = 'w-64' }: {
  value: { provider: Provider; model?: string | null }
  onChange: (v: { provider: Provider; model: string | null }) => void
  labels: Record<Provider, string>
  label: string
  className?: string
  modelClassName?: string
}) {
  const { data: llm, refetch } = useQuery(llmQuery)
  const current = llm?.[value.provider]
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Select
        value={value.provider}
        onOpenChange={(open) => open && refetch()} // Ollama may have started since
        onValueChange={(v) => onChange({ provider: v as Provider, model: null })}
      >
        <SelectTrigger aria-label={label} className={className}><SelectValue /></SelectTrigger>
        <SelectContent>
          {(Object.keys(labels) as Provider[]).map((p) => (
            <SelectItem key={p} value={p} disabled={llm !== undefined && !llm[p].ready}>
              {labels[p]}
              {llm && !llm[p].ready && <span className="text-xs text-muted-foreground">{llm[p].reason}</span>}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Select value={value.model ?? DEFAULT} onValueChange={(v) => onChange({ provider: value.provider, model: v === DEFAULT ? null : v })}>
        <SelectTrigger aria-label="Model" className={modelClassName}><SelectValue /></SelectTrigger>
        <SelectContent>
          <SelectItem value={DEFAULT}>Default{current ? ` (${modelLabel(current.default_model)})` : ''}</SelectItem>
          {/* A restored model that is no longer listed still shows as the value. */}
          {[...new Set([...(current?.models ?? []), ...(value.model ? [value.model] : [])])].map((m) => (
            <SelectItem key={m} value={m} title={m}>{modelLabel(m)}</SelectItem>
          ))}
        </SelectContent>
      </Select>
      {current && !current.ready && (
        <p role="status" className="text-xs font-medium text-destructive">{current.reason}</p>
      )}
    </div>
  )
}

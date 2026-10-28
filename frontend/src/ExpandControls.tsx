import { useQuery } from '@tanstack/react-query'
import { llmQuery, type ExpandValue, type Provider } from './api'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './components/ui/select'
import { Textarea } from './components/ui/textarea'

// What leaves the machine, said where the choice is made. The local model's translator is a setting.
export const HOSTED: Record<string, string> = { gemini: 'Gemini', deepseek: 'DeepSeek' }
const providers = (translator = 'gemini'): Record<Provider, string> => ({
  gemini: 'Gemini (sends the idea to Google)',
  deepseek: 'DeepSeek (sends the idea to DeepSeek, China)',
  local: `Local (Korean ideas are translated by ${HOSTED[translator] ?? translator})`,
})
const DEFAULT = 'default' // Radix Select has no empty value; this one means "the provider's default"
/** "hf.co/HauhauCS/Gemma-4-E4B-…:Q4_K_M" -> "Gemma-4-E4B-…:Q4_K_M" */
const modelLabel = (m: string) => m.split('/').at(-1)!

/** Shown under the prompt while Expand is on: the idea, then which LLM writes the variants. */
export function ExpandControls({ value, onChange, onSubmit, placeholder = 'Idea, in any language: a girl reading under a streetlight in the rain' }: {
  value: ExpandValue
  onChange: (v: ExpandValue) => void
  onSubmit: () => void
  placeholder?: string
}) {
  const set = (patch: Partial<ExpandValue>) => onChange({ ...value, ...patch })
  const translator = useQuery(llmQuery).data?.local.translates_with ?? undefined
  return (
    <div className="space-y-3">
      <Textarea
        aria-label="Idea"
        rows={2}
        value={value.idea}
        placeholder={placeholder}
        className="max-h-48 min-h-14 resize-none text-sm"
        onChange={(e) => set({ idea: e.target.value })}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); onSubmit() } }}
      />
      <LlmPicker value={value} onChange={set} labels={providers(translator)} label="Expand with" />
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

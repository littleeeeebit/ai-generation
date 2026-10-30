import { useQuery } from '@tanstack/react-query'
import { Loader2, PenLine, X } from 'lucide-react'
import { api, CONTROL_STRENGTH, fileUrl, MAX_CONTROLS, type Control } from './api'
import { Strength } from './LoraChips'

const LABEL: Record<Control['type'], string> = { pose: '포즈', depth: '깊이', any: '선' }

/**
 * The request's composition controls: one chip each, with its map, strength and the part of the
 * schedule it acts on. A pose or a sketch opens its editor from the thumbnail. Maps come from an
 * image's drawer (extract) or from "Sketch".
 */
export function ControlChips(props: {
  value: Control[]
  busy: string | null // an extraction on its way into the list
  error: string | null
  onChange: (controls: Control[]) => void
  onEdit: (i: number, kind: 'pose' | 'sketch') => void
  onSketch?: () => void // none: no Sketch button
}) {
  const { value, busy, error, onChange, onEdit, onSketch } = props
  const set = (i: number, patch: Partial<Control>) => onChange(value.map((c, j) => (j === i ? { ...c, ...patch } : c)))
  return (
    <ul className="flex flex-wrap items-center gap-2" aria-label="컨트롤">
      {value.map((c, i) => (
        <li key={`${c.map}-${i}`} className="flex h-7 items-center gap-1 rounded-[6px] border pl-1 text-xs font-medium">
          <MapThumb control={c} onEdit={(kind) => onEdit(i, kind)} />
          <span className="pr-1">{LABEL[c.type]}</span>
          <Strength label={`${LABEL[c.type]} 강도`} short="강도" min={0} max={2} value={c.strength ?? CONTROL_STRENGTH[c.type]} onChange={(v) => set(i, { strength: v })} />
          <Strength label={`${LABEL[c.type]} 시작`} short="시작" min={0} max={1} value={c.start ?? 0} onChange={(v) => set(i, { start: v })} />
          <Strength label={`${LABEL[c.type]} 끝`} short="끝" min={0} max={1} value={c.end ?? 1} onChange={(v) => set(i, { end: v })} />
          <button
            type="button"
            aria-label={`${LABEL[c.type]} 컨트롤 빼기`}
            className="grid h-7 w-7 place-items-center text-muted-foreground hover:text-foreground"
            onClick={() => onChange(value.filter((_, j) => j !== i))}
          >
            <X className="size-3.5" />
          </button>
        </li>
      ))}
      {busy && (
        <li className="flex h-7 items-center gap-1.5 px-1 text-xs font-medium text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin" />{busy}
        </li>
      )}
      {onSketch && value.length < MAX_CONTROLS && (
        <li>
          <button
            type="button"
            className="flex h-7 items-center gap-1 rounded-[6px] border border-dashed px-2 text-xs font-medium text-muted-foreground hover:text-foreground"
            title="선 컨트롤에 쓸 선을 그린다"
            onClick={onSketch}
          >
            <PenLine className="size-3.5" />
            스케치
          </button>
        </li>
      )}
      {error && <li role="alert" className="text-xs font-medium text-destructive">{error}</li>}
    </ul>
  )
}

/** The map's thumbnail; a button when the map can be edited (a pose's points, a sketch). */
function MapThumb({ control, onEdit }: { control: Control; onEdit: (kind: 'pose' | 'sketch') => void }) {
  const { data } = useQuery({
    queryKey: ['artifact', control.map],
    queryFn: async () => (await api.GET('/artifacts/{id}', { params: { path: { id: control.map } } })).data!,
  })
  const type = data ? (JSON.parse(data.request_json) as { type?: string }).type : undefined
  const kind = type === 'pose' ? 'pose' : type === 'sketch' ? 'sketch' : null
  const img = <img src={fileUrl(control.map)} alt="" className="size-5 rounded-[3px] bg-muted object-cover" />
  if (!kind) return img
  return (
    <button type="button" title={kind === 'pose' ? '포즈 고치기' : '스케치 고치기'} className="rounded-[3px] hover:ring-2 hover:ring-ring" onClick={() => onEdit(kind)}>
      {img}
    </button>
  )
}

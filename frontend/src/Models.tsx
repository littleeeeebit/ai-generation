import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, Copy } from 'lucide-react'
import { useState } from 'react'
import { api, errorText, modelsQuery, type ModelInfo } from './api'
import { Button } from './components/ui/button'

const FAMILIES: [string, string][] = [
  ['image', '그림'], ['control', '제어'], ['video', '영상'], ['upscale', '업스케일'], ['llm', '프롬프트 확장'],
]
const RESIDENCY: Record<string, string> = { gpu: 'GPU에 올라감', ram: 'RAM에 있음', disk: '안 올라감' }
/** What a pipeline is called where the user starts it; several pipelines share one name. */
const USE: Record<string, string> = {
  'panorama.edit': '파노라마 수정',
  't2i.anima': '텍스트→그림', 't2i.moss': '텍스트→그림 (MOSS)', 'i2i.anima': '다시 그리기', 'inpaint.anima': '부분 다시 그리기',
  'detail.face': '얼굴 다듬기', 't2v.anima_wan': '텍스트→영상', 'i2v.wan22': '움직이기', 'comic.render': '만화',
  't2v.anima_h3': '텍스트→영상 (H3)', 't2va.h3': '텍스트→영상 (H3)', 'ref2va.h3': '텍스트→영상 (H3)', 'i2va.h3': '움직이기 (H3)',
  'fl2va.h3': '움직이기 (H3)', 'upscale.seedvr2': '업스케일', 'sam.mask': '클릭 마스크', 'tags.backfill': '태그 달기',
}
const uses = (pipelines: string[]) => [...new Set(pipelines.map((p) => USE[p] ?? p))].join(', ')

const gb = (bytes: number) => (bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1024 ** 2))} MB`)

/** Every model the program uses: present or not, where, how big, and what is loaded now. */
export function Models() {
  const { data: models = [] } = useQuery({ ...modelsQuery, refetchInterval: 5000 })
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  async function unload(name: string) {
    setError(null)
    const { error: err } = await api.POST('/models/{name}/unload', { params: { path: { name } } })
    if (err) setError(`${name}: ${errorText((err as { detail?: unknown }).detail)}`)
    qc.invalidateQueries({ queryKey: modelsQuery.queryKey })
  }
  return (
    <div className="h-full overflow-y-auto px-4 pb-8">
      <div className="space-y-6">
        {error && <p role="alert" className="text-xs font-medium text-destructive">{error}</p>}
        {FAMILIES.map(([family, label]) => {
          // What is done here most is unloading, then fetching: loaded models first, then missing ones.
          const rank = (m: ModelInfo) => (m.residency === 'gpu' || m.residency === 'ram' ? 0 : m.present ? 2 : 1)
          const rows = models.filter((m) => m.family === family).sort((a, b) => rank(a) - rank(b))
          return rows.length > 0 && (
            <section key={family} className="space-y-2">
              <h2 className="text-xs font-medium text-muted-foreground">{label}</h2>
              <ul className="grid items-start gap-2 xl:grid-cols-2">
                {rows.map((m) => <Row key={m.name} model={m} onUnload={() => void unload(m.resident!)} />)}
              </ul>
            </section>
          )
        })}
      </div>
    </div>
  )
}

function Row({ model: m, onUnload }: { model: ModelInfo; onUnload: () => void }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    await navigator.clipboard.writeText(m.fetch!)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }
  const loaded = m.residency === 'gpu' || m.residency === 'ram'
  return (
    <li className="space-y-2 rounded-[10px] border bg-card p-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span
          aria-hidden
          className={`size-2 shrink-0 rounded-full ${m.present ? (loaded ? 'bg-primary' : 'bg-muted-foreground') : 'bg-destructive'}`}
        />
        <h3 className="min-w-0 text-sm font-medium break-words">{m.title}</h3>
        <span className="text-xs font-medium text-muted-foreground tabular-nums">
          {m.present ? (m.size > 0 ? gb(m.size) : '설치됨') : '없음'}
        </span>
        {m.location === 'ollama' && <span className="rounded-[4px] bg-muted px-1.5 py-0.5 text-xs font-medium">Ollama</span>}
        {m.residency && <span className="text-xs font-medium text-muted-foreground">{RESIDENCY[m.residency]}</span>}
        <span className="ml-auto flex gap-2">
          {loaded && <Button size="sm" variant="secondary" onClick={onUnload}>내리기</Button>}
        </span>
      </div>
      {m.pipelines.length > 0 && (
        <p className="text-xs font-medium text-muted-foreground">필요한 곳: {uses(m.pipelines)}</p>
      )}
      {m.fetch && (
        <div className="flex items-center gap-2">
          <code className="min-w-0 flex-1 rounded-[6px] bg-muted px-2 py-1.5 font-mono text-xs break-all">{m.fetch}</code>
          <Button size="sm" variant="secondary" aria-label={`${m.title} 받는 명령 복사`} onClick={() => void copy()}>
            <Copy className="size-3.5" />
            {copied ? '복사됨' : '복사'}
          </Button>
        </div>
      )}
      {!m.present && !m.fetch && m.location !== 'ollama' && (
        <p className="text-xs font-medium text-muted-foreground">받는 명령 없음</p>
      )}
      {m.files.length > 0 && (
        <details className="group">
          <summary className="flex cursor-pointer list-none items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground">
            <ChevronRight className="size-3.5 group-open:rotate-90" />
            파일 {m.files.length}개
          </summary>
          <ul className="mt-1 space-y-0.5">
            {m.files.map((f) => (
              <li key={f.path} className="flex gap-3 text-xs">
                <span className={`min-w-0 flex-1 font-mono break-all ${f.present ? '' : 'text-destructive'}`}>{f.path}</span>
                <span className="shrink-0 font-medium text-muted-foreground tabular-nums">{f.present ? gb(f.size) : '없음'}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </li>
  )
}

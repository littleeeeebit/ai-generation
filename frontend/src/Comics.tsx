import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { api, errorText } from './api'
import type { components } from './api/schema'
import { MAX_PAGES } from './comic/doc'
import { EpisodeEditor } from './comic/EpisodeEditor'
import { ImportEpisode } from './comic/ExportPanel'
import { LayoutPicker, type Filters } from './comic/LayoutPicker'
import { Locations } from './comic/Locations'
import { PoseLibrary } from './comic/PoseLibrary'
import { Button } from './components/ui/button'
import { Input } from './components/ui/input'

type Summary = components['schemas']['EpisodeSummary']

const episodesQuery = { queryKey: ['comics'], queryFn: async () => (await api.GET('/comics')).data! }
const detail = (e: unknown) => errorText((e as { detail?: unknown } | undefined)?.detail)

/** Episodes, newest first, one opening in the editor, and a layered package imported as a new one
 * (phase 22); or the inputs a creator curates: the location sheets their scenes use, the layout
 * library and the pose library (phase 16). The layout chooser comparison and the pose benchmark
 * are developer-mode screens. */
export function Comics() {
  const { data: episodes = [], isSuccess } = useQuery(episodesQuery)
  const qc = useQueryClient()
  const [open, setOpen] = useState<string | null>(null)
  const [imported, setImported] = useState<{ id: string; warnings: string[] } | null>(null)
  const [tab, setTab] = useState<'episodes' | 'locations' | 'layouts' | 'poses'>('episodes')
  const [filters, setFilters] = useState<Filters>({ count: null, shape: null, order: null })
  if (open) return <EpisodeEditor key={open} id={open} onBack={() => setOpen(null)} />
  // The tab row stays put; each tab scrolls on its own, so the locations editor can dock beside its list.
  return (
    <div className="flex h-full flex-col gap-3">
      <div role="group" aria-label="만화" className="mx-4 flex w-fit max-w-full shrink-0 flex-wrap rounded-[6px] bg-muted p-0.5">
        {(['episodes', 'locations', 'layouts', 'poses'] as const).map((t) => (
          <button key={t} type="button" aria-pressed={tab === t}
            className="h-6 rounded-[4px] px-2.5 text-xs whitespace-nowrap font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => setTab(t)}>
            {{ episodes: '에피소드', locations: '장소', layouts: '레이아웃', poses: '포즈 라이브러리' }[t]}
          </button>
        ))}
      </div>
      {tab === 'locations' ? <Locations /> : <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 pb-8">
      {tab === 'poses' ? <PoseLibrary /> : tab === 'layouts' ? <LayoutPicker filters={filters} onFilters={setFilters} /> : <>
      {/* The everyday action first, at the left; importing a package is rare, so it sits at the far right. */}
      <div className="flex flex-wrap items-end gap-x-6 gap-y-2">
        <NewEpisode onCreated={setOpen} />
        <div className="ml-auto">
          <ImportEpisode onImported={(episodeId, warnings) => {
            void qc.invalidateQueries({ queryKey: episodesQuery.queryKey })
            setImported({ id: episodeId, warnings })
          }} />
        </div>
      </div>
      {imported && (
        <div role="status" className="space-y-1 rounded-[6px] border p-2 text-xs font-medium">
          <p>새 에피소드로 가져옴</p>
          {imported.warnings.length > 0 && <ul className="list-disc space-y-0.5 pl-4 text-muted-foreground">{imported.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
          <div className="flex gap-2">
            <Button size="sm" className="text-sm" onClick={() => { setImported(null); setOpen(imported.id) }}>열기</Button>
            <Button size="sm" variant="ghost" className="text-sm" onClick={() => setImported(null)}>닫기</Button>
          </div>
        </div>
      )}
      {isSuccess && episodes.length === 0 ? (
        <p className="pt-24 text-center text-sm text-muted-foreground">에피소드 없음</p>
      ) : (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-3">
          {episodes.map((e: Summary) => (
            <EpisodeCard key={e.id} episode={e} onOpen={() => setOpen(e.id)} />
          ))}
        </ul>
      )}
      </>}
      </div>}
    </div>
  )
}

function EpisodeCard({ episode: e, onOpen }: { episode: Summary; onOpen: () => void }) {
  const qc = useQueryClient()
  const removal = useMutation({
    mutationFn: async () => {
      await qc.cancelQueries({ queryKey: episodesQuery.queryKey })
      const { error } = await api.DELETE('/comics/{id}', { params: { path: { id: e.id } } })
      if (error) throw new Error(detail(error))
    },
    onSuccess: () => {
      qc.setQueryData<Summary[]>(episodesQuery.queryKey, (held) => held?.filter((ep) => ep.id !== e.id))
      void qc.invalidateQueries({ queryKey: episodesQuery.queryKey })
    },
  })
  return (
    <li className="flex flex-col rounded-[10px] border bg-card">
      <button
        type="button"
        className="flex flex-1 flex-col gap-1 rounded-[10px] p-3 text-left hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        onClick={onOpen}
      >
        <span className="text-sm break-words">{e.title}</span>
        <span className="text-xs font-medium text-muted-foreground tabular-nums">
          {e.page_count}쪽 · {new Date(e.updated_at).toLocaleString()}
        </span>
      </button>
      {/* Rare and destructive: small, at the card's end, behind a confirmation. */}
      <div className="flex flex-col items-end px-3 pb-2">
        <Button size="sm" variant="ghost" className="text-sm text-muted-foreground hover:text-destructive" aria-label={`${e.title} 삭제`} disabled={removal.isPending}
          onClick={() => {
            if (window.confirm(`“${e.title}” 에피소드를 삭제할까요?\n삭제한 에피소드는 되돌릴 수 없습니다.`)) removal.mutate()
          }}><Trash2 />{removal.isPending ? '삭제 중…' : '삭제'}</Button>
        {removal.error && <p role="alert" className="mt-1 self-stretch text-xs font-medium text-destructive">{removal.error.message}</p>}
      </div>
    </li>
  )
}

function NewEpisode({ onCreated }: { onCreated: (id: string) => void }) {
  const qc = useQueryClient()
  const [title, setTitle] = useState('')
  const [pages, setPages] = useState(4)
  const [error, setError] = useState<string | null>(null)
  async function create() {
    setError(null)
    const { data, error: e } = await api.POST('/comics', { body: { title, page_count: pages } })
    if (e || !data) return setError(detail(e))
    qc.invalidateQueries({ queryKey: episodesQuery.queryKey })
    onCreated(data.id)
  }
  return (
    <form noValidate className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); void create() }}>
      <label className="flex min-w-48 flex-1 flex-col gap-1.5 sm:max-w-80">
        <span className="text-xs font-medium text-muted-foreground">제목</span>
        <Input value={title} className="h-8 text-sm" placeholder="새 에피소드" onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label className="flex w-24 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">쪽 수 (1–{MAX_PAGES})</span>
        <Input type="number" min={1} max={MAX_PAGES} value={pages} className="h-8 text-sm tabular-nums" onChange={(e) => setPages(Number(e.target.value))} />
      </label>
      <Button type="submit" size="sm" className="text-sm" disabled={!title.trim()}><Plus />새 에피소드</Button>
      {error && <p role="alert" className="w-full text-xs font-medium text-destructive">{error}</p>}
    </form>
  )
}


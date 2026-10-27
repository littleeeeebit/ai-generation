import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { api, errorText } from './api'
import type { components } from './api/schema'
import { MAX_PAGES } from './comic/doc'
import { ChoiceCompare } from './comic/ChoiceCompare'
import { EpisodeEditor } from './comic/EpisodeEditor'
import { ImportEpisode } from './comic/ExportPanel'
import { LayoutPicker, type Filters } from './comic/LayoutPicker'
import { Locations } from './comic/Locations'
import { PoseBenchmark } from './comic/PoseBenchmark'
import { PoseLibrary } from './comic/PoseLibrary'
import { Button } from './components/ui/button'
import { Input } from './components/ui/input'

type Summary = components['schemas']['EpisodeSummary']

const episodesQuery = { queryKey: ['comics'], queryFn: async () => (await api.GET('/comics')).data! }
const detail = (e: unknown) => errorText((e as { detail?: unknown } | undefined)?.detail)

/** Episodes, newest first, one opening in the editor, and a layered package imported as a new one
 * (phase 22); or the location sheets their scenes use, the
 * layout library, the layout chooser comparison (phase 12), the pose library (phase 16) and the pose
 * benchmark (phase 15). */
export function Comics() {
  const { data: episodes = [], isSuccess } = useQuery(episodesQuery)
  const qc = useQueryClient()
  const [open, setOpen] = useState<string | null>(null)
  const [imported, setImported] = useState<{ id: string; warnings: string[] } | null>(null)
  const [tab, setTab] = useState<'episodes' | 'locations' | 'layouts' | 'chooser' | 'poses' | 'pose'>('episodes')
  const [filters, setFilters] = useState<Filters>({ count: null, shape: null, order: null })
  if (open) return <EpisodeEditor key={open} id={open} onBack={() => setOpen(null)} />
  return (
    <div className="h-full space-y-3 overflow-y-auto px-4 pb-8">
      <div role="group" aria-label="Comics" className="flex w-fit max-w-full flex-wrap rounded-[6px] bg-muted p-0.5">
        {(['episodes', 'locations', 'layouts', 'chooser', 'poses', 'pose'] as const).map((t) => (
          <button key={t} type="button" aria-pressed={tab === t}
            className="h-6 rounded-[4px] px-2.5 text-xs whitespace-nowrap font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => setTab(t)}>
            {{ episodes: 'Episodes', locations: 'Locations', layouts: 'Layouts', chooser: 'Layout chooser', poses: 'Pose library', pose: 'Pose benchmark' }[t]}
          </button>
        ))}
      </div>
      {tab === 'pose' ? <PoseBenchmark /> : tab === 'poses' ? <PoseLibrary /> :tab === 'chooser' ? <ChoiceCompare /> : tab === 'layouts' ? <LayoutPicker filters={filters} onFilters={setFilters} /> : tab === 'locations' ? <Locations /> : <>
      <div className="flex flex-wrap items-end gap-x-6 gap-y-2">
        <NewEpisode onCreated={setOpen} />
        <ImportEpisode onImported={(episodeId, warnings) => {
          void qc.invalidateQueries({ queryKey: episodesQuery.queryKey })
          setImported({ id: episodeId, warnings })
        }} />
      </div>
      {imported && (
        <div role="status" className="space-y-1 rounded-[6px] border p-2 text-xs font-medium">
          <p>Imported as a new episode.{imported.warnings.length > 0 && ' Worth knowing:'}</p>
          {imported.warnings.length > 0 && <ul className="list-disc space-y-0.5 pl-4 text-muted-foreground">{imported.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
          <div className="flex gap-2">
            <Button size="sm" className="text-sm" onClick={() => { setImported(null); setOpen(imported.id) }}>Open it</Button>
            <Button size="sm" variant="ghost" className="text-sm" onClick={() => setImported(null)}>Dismiss</Button>
          </div>
        </div>
      )}
      {isSuccess && episodes.length === 0 ? (
        <p className="pt-24 text-center text-sm text-muted-foreground">No episodes yet. Name one above and create it.</p>
      ) : (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-3">
          {episodes.map((e: Summary) => (
            <li key={e.id}>
              <button
                type="button"
                className="flex size-full flex-col gap-1 rounded-[10px] border bg-card p-3 text-left hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setOpen(e.id)}
              >
                <span className="text-sm break-words">{e.title}</span>
                <span className="text-xs font-medium text-muted-foreground tabular-nums">
                  {e.page_count} page{e.page_count === 1 ? '' : 's'} · {new Date(e.updated_at).toLocaleString()}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      </>}
    </div>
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
        <span className="text-xs font-medium text-muted-foreground">Title</span>
        <Input value={title} className="h-8 text-sm" placeholder="A new episode" onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label className="flex w-24 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Pages (1–{MAX_PAGES})</span>
        <Input type="number" min={1} max={MAX_PAGES} value={pages} className="h-8 text-sm tabular-nums" onChange={(e) => setPages(Number(e.target.value))} />
      </label>
      <Button type="submit" size="sm" className="text-sm" disabled={!title.trim()}><Plus />New episode</Button>
      {error && <p role="alert" className="w-full text-xs font-medium text-destructive">{error}</p>}
    </form>
  )
}


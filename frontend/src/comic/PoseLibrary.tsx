import { useQuery, useQueryClient } from '@tanstack/react-query'
import { PenLine, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, awaitJob, errorText, posesQuery, posterUrl } from '../api'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { COLORS, LIMBS, SEEN, toMap, type Person, type Pt } from '../openpose'
import { PoseEditor } from '../PoseEditor'
import { entryLabel, SHOTS, type Shot } from './doc'

export type Entry = components['schemas']['PoseEntryOut']
export type Tags = components['schemas']['Tags']
/** What a render of a panel takes from the library now (poses.plan), as the preview sends it:
 *  `keypoints` each person's body, fitted to the render size. A render's snapshot holds the same
 *  without the points, with the map it drew (`control_artifact_id`). */
export type Plan = {
  mode: 'auto' | 'pinned' | 'off'; status: 'applied' | 'no_match' | 'off' | 'error'; reason: string
  entry_id: string | null; revision: number | null; shot?: Shot; head_count?: number
  keypoints?: { body: Pt[] }[]; control_artifact_id: number | null
}

const MAX_PEOPLE = 8 // poses.MAX_PEOPLE
const SELECT = 'h-8 w-full min-w-0 rounded-lg border border-input bg-background px-2.5 text-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none'
const detail = (e: unknown) => errorText((e as { detail?: unknown } | undefined)?.detail)

/** Stick figures (each person's body) in a w × h box, drawn as the backend draws a pose map. */
export function Skeleton({ people, w, h, className }: { people: { body: Pt[] }[]; w: number; h: number; className?: string }) {
  const unit = Math.max(w, h) / 120
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className={className} aria-hidden>
      {people.map((p, pi) => (
        <g key={pi}>
          {LIMBS.map(([a, b], li) => {
            const [ax, ay, as] = p.body[a - 1]
            const [bx, by, bs] = p.body[b - 1]
            return as < SEEN || bs < SEEN ? null
              : <line key={li} x1={ax * w} y1={ay * h} x2={bx * w} y2={by * h} stroke={COLORS[li]} strokeWidth={unit} strokeOpacity={0.8} />
          })}
          {p.body.map(([x, y, s], i) => s < SEEN ? null : <circle key={i} cx={x * w} cy={y * h} r={unit * 0.9} fill={COLORS[i]} />)}
        </g>
      ))}
    </svg>
  )
}

/** A pose's tags: its shot, how many people it shows, and the action tags a panel's prompt is matched on. */
export function TagFields({ value, onChange }: { value: Tags; onChange: (t: Tags) => void }) {
  const [text, setText] = useState(value.action_tags.join(', '))
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">Tags a panel is matched on</legend>
      <div className="grid grid-cols-[1fr_96px] gap-2">
        <label className="flex min-w-0 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Shot</span>
          <select className={SELECT} value={value.shot} onChange={(e) => onChange({ ...value, shot: e.target.value as Shot })}>
            {Object.entries(SHOTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="flex min-w-0 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">People</span>
          <select className={SELECT} value={value.head_count} onChange={(e) => onChange({ ...value, head_count: Number(e.target.value) })}>
            {Array.from({ length: MAX_PEOPLE }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
          </select>
        </label>
      </div>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Action tags, comma separated (up to 16)</span>
        <Input value={text} className="h-8 text-sm" placeholder="standing, arms up, looking back"
          onChange={(e) => {
            setText(e.target.value)
            onChange({ ...value, action_tags: e.target.value.split(',').map((t) => t.trim()).filter(Boolean).slice(0, 16) })
          }} />
      </label>
    </fieldset>
  )
}

/**
 * Save pose, from a panel's rendered image: the benchmark's extractor runs as comic.pose_capture,
 * then its points always open for a check (assisted mode) with the tags the panel suggests. An
 * extraction that found no one opens empty, to place a person by hand; nothing is saved until Save.
 */
export function PoseCapture({ episodeId, panelId, source, onClose }: { episodeId: string; panelId: string; source: number; onClose: () => void }) {
  const qc = useQueryClient()
  const [found, setFound] = useState<{ map: number; people: Person[]; w: number; h: number; extractor: string } | null>(null)
  const [tags, setTags] = useState<Tags>({ shot: 'full_body', action_tags: [], head_count: 1 })
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    void (async () => {
      try {
        let out: components['schemas']['PoseExtractOut'] | undefined
        const map = await awaitJob(async () => {
          const { data, error: e } = await api.POST('/comic-poses/extract', { body: { episode_id: episodeId, source_artifact_id: source, panel_id: panelId } })
          if (e || !data) throw new Error(detail(e))
          out = data
          return data.job_id
        })
        const art = (await api.GET('/artifacts/{id}', { params: { path: { id: map } } })).data!
        const people = ((JSON.parse(art.request_json) as { keypoints?: Person[] }).keypoints ?? [])
        if (!live) return
        if (out!.suggested) setTags(out!.suggested)
        setFound({ map, people, w: art.width, h: art.height, extractor: `${out!.extractor.id} (${out!.extractor.mode})` })
      } catch (e) {
        if (live) setError((e as Error).message)
      }
    })()
    return () => { live = false }
  }, [episodeId, panelId, source])

  if (!found) {
    return (
      <div role="dialog" aria-modal aria-label="Save pose" className="fixed inset-0 z-50 grid place-items-center bg-background/80">
        <div className="flex max-w-96 flex-col gap-2 rounded-[10px] border bg-card p-4">
          <p className={`text-sm ${error ? 'font-medium text-destructive' : ''}`} role={error ? 'alert' : 'status'}>
            {error ? `Could not read the pose: ${error}` : `Reading the pose in image #${source}…`}
          </p>
          <Button size="sm" variant="ghost" className="self-end text-sm" onClick={onClose}>{error ? 'Close' : 'Cancel'}</Button>
        </div>
      </div>
    )
  }
  return (
    <PoseEditor
      image={source}
      width={found.w}
      height={found.h}
      initial={found.people}
      title={`Save pose · image #${source}`}
      note={found.people.length
        ? `Read by ${found.extractor}: check every joint, correct what is off, confirm the tags, then save it to the library.`
        : `${found.extractor} found no one here: add a person and place its joints, or cancel.`}
      saveLabel="Save to library"
      inspector
      side={<TagFields value={tags} onChange={setTags} />}
      onSave={async (people) => {
        const { error: e } = await api.POST('/comic-poses/capture', {
          body: { episode_id: episodeId, source_artifact_id: source, extraction_id: found.map, keypoints: toMap(people), tags },
        })
        if (e) throw new Error(detail(e))
        await qc.invalidateQueries({ queryKey: posesQuery.queryKey })
        onClose()
      }}
      onClose={onClose}
    />
  )
}

/**
 * The pose library (phase 16): every pose saved from a rendered panel, with the tags a render
 * matches it on. An entry's joints and tags are corrected as a new revision; deleting one leaves
 * its maps, and every render that used them, as they are.
 */
export function PoseLibrary() {
  const [shot, setShot] = useState<Shot | ''>('')
  const [count, setCount] = useState(0)
  const list = useQuery({
    queryKey: [...posesQuery.queryKey, shot, count],
    queryFn: async () => (await api.GET('/comic-poses', { params: { query: { shot: shot || undefined, head_count: count || undefined } } })).data as Entry[],
  })
  return (
    <section aria-label="Pose library" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex w-40 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Shot</span>
          <select className={SELECT} value={shot} onChange={(e) => setShot(e.target.value as Shot | '')}>
            <option value="">Any shot</option>
            {Object.entries(SHOTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="flex w-32 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">People</span>
          <select className={SELECT} value={count} onChange={(e) => setCount(Number(e.target.value))}>
            <option value={0}>Any number</option>
            {Array.from({ length: MAX_PEOPLE }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
          </select>
        </label>
        <p className="pb-2 text-xs text-muted-foreground">Save a pose from a rendered panel in an episode: its Pose section has Save pose.</p>
      </div>
      {list.isError && <p role="alert" className="text-xs font-medium text-destructive">Could not load the pose library.</p>}
      {list.data && list.data.length === 0 && (
        <p className="pt-16 text-center text-sm text-muted-foreground">{shot || count ? 'No pose has these tags.' : 'The library is empty.'}</p>
      )}
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] items-start gap-3">
        {list.data?.map((e) => <EntryCard key={e.id} entry={e} />)}
      </ul>
    </section>
  )
}

function EntryCard({ entry: e }: { entry: Entry }) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState<'joints' | 'tags' | null>(null)
  const [tags, setTags] = useState<Tags>({ shot: e.shot as Shot, action_tags: e.action_tags, head_count: e.head_count })
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // The revision an open editor or delete question started from: a refetch that brings a newer
  // one must make the save a 409, not overwrite it.
  const [base, setBase] = useState(e.revision)
  const open = (what: 'joints' | 'tags') => { setBase(e.revision); setEditing(what) }
  const people = e.keypoints as unknown as Person[]
  async function put(body: { keypoints?: ReturnType<typeof toMap>; tags?: Tags }) {
    const { error: err } = await api.PUT('/comic-poses/{pid}', { params: { path: { pid: e.id } }, body: { expected_revision: base, ...body } })
    if (err) throw new Error(detail(err))
    await qc.invalidateQueries({ queryKey: posesQuery.queryKey })
  }
  async function remove() {
    const { error: err } = await api.DELETE('/comic-poses/{pid}', { params: { path: { pid: e.id }, query: { expected_revision: base } } })
    if (err) return setError(detail(err))
    await qc.invalidateQueries({ queryKey: posesQuery.queryKey })
  }
  return (
    <li className="flex flex-col gap-2 rounded-[10px] border bg-card p-2">
      <div className="relative overflow-hidden rounded-[6px] bg-muted" style={{ aspectRatio: `${e.width} / ${e.height}` }}>
        <img src={posterUrl(e.source_artifact_id)} alt={`Image ${e.source_artifact_id}, the pose's source`} className="absolute inset-0 size-full object-cover opacity-60" />
        <Skeleton people={people} w={e.width} h={e.height} className="absolute inset-0 size-full" />
      </div>
      <span className="text-sm break-words">{entryLabel(e)}</span>
      <span className="text-xs font-medium text-muted-foreground tabular-nums">
        {e.id.slice(0, 8)} · revision {e.revision}{e.corrected ? ' · corrected' : ''} · from #{e.source_artifact_id} · map #{e.control_artifact_id}
      </span>
      {editing === 'tags' ? (
        <form noValidate className="flex flex-col gap-2" onSubmit={(ev) => {
          ev.preventDefault()
          setError(null)
          put({ tags }).then(() => setEditing(null), (err: Error) => setError(err.message))
        }}>
          <TagFields value={tags} onChange={setTags} />
          <div className="flex gap-2">
            <Button type="submit" size="sm" className="text-sm">Save tags</Button>
            <Button type="button" size="sm" variant="ghost" className="text-sm" onClick={() => setEditing(null)}>Cancel</Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap gap-1">
          <Button size="sm" variant="ghost" className="text-sm" onClick={() => open('joints')}><PenLine />Joints</Button>
          <Button size="sm" variant="ghost" className="text-sm"
            onClick={() => { setTags({ shot: e.shot as Shot, action_tags: e.action_tags, head_count: e.head_count }); open('tags') }}>Tags</Button>
          {deleting ? (
            <>
              <Button size="sm" variant="destructive" className="text-sm" onClick={() => void remove()}>Delete it</Button>
              <Button size="sm" variant="ghost" className="text-sm" onClick={() => setDeleting(false)}>Keep</Button>
            </>
          ) : <Button size="sm" variant="ghost" className="ml-auto text-sm" aria-label={`Delete pose ${e.id.slice(0, 8)}`} onClick={() => { setBase(e.revision); setDeleting(true) }}><Trash2 /></Button>}
        </div>
      )}
      {deleting && <p className="text-xs text-muted-foreground">Panels pinned to it will ask for another. Renders that used it keep their maps.</p>}
      {error && <p role="alert" className="text-xs font-medium text-destructive break-words">{error}</p>}
      {editing === 'joints' && (
        <PoseEditor
          image={e.source_artifact_id}
          width={e.width}
          height={e.height}
          initial={people}
          title={`Pose ${e.id.slice(0, 8)} · revision ${base}`}
          note="Saved as a new revision with a new map. Panels pinned to this revision ask to be pinned again."
          saveLabel="Save revision"
          inspector
          onSave={async (ps) => { await put({ keypoints: toMap(ps) }); setEditing(null) }}
          onClose={() => setEditing(null)}
        />
      )}
    </li>
  )
}

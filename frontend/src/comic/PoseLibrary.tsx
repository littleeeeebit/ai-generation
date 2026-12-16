import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, awaitJob, errorText, fileUrl, posesQuery, posterUrl } from '../api'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { Icon } from '../ui/icons'
import '../ui/pose-library.css'
import type { components } from '../api/schema'
import { COLORS, LIMBS, SEEN, toMap, type Person, type Pt } from '../openpose'
import { PoseEditor } from '../PoseEditor'
import { SHOTS, type Shot } from './doc'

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
      <legend className="pb-1.5 text-xs font-medium text-muted-foreground">컷과 맞춰 볼 태그</legend>
      <div className="grid grid-cols-[1fr_96px] gap-2">
        <label className="flex min-w-0 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">샷</span>
          <select className={SELECT} value={value.shot} onChange={(e) => onChange({ ...value, shot: e.target.value as Shot })}>
            {Object.entries(SHOTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="flex min-w-0 flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">인원</span>
          <select className={SELECT} value={value.head_count} onChange={(e) => onChange({ ...value, head_count: Number(e.target.value) })}>
            {Array.from({ length: MAX_PEOPLE }, (_, i) => <option key={i} value={i + 1}>{i + 1}명</option>)}
          </select>
        </label>
      </div>
      <label className="flex min-w-0 flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">동작 태그, 쉼표로 구분 (16개까지)</span>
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
      <div role="dialog" aria-modal aria-label="포즈 저장" className="fixed inset-0 z-50 grid place-items-center bg-background/80">
        <div className="flex max-w-96 flex-col gap-2 rounded-[10px] border bg-card p-4">
          <p className={`text-sm ${error ? 'font-medium text-destructive' : ''}`} role={error ? 'alert' : 'status'}>
            {error ? `포즈를 못 읽음: ${error}` : `그림 #${source}에서 포즈 읽는 중`}
          </p>
          <Button size="sm" variant="ghost" className="self-end text-sm" onClick={onClose}>{error ? '닫기' : '취소'}</Button>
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
      title={`포즈 저장 · 그림 #${source}`}
      note={found.people.length
        ? `${found.extractor}가 읽음: 관절과 태그를 확인하고 저장`
        : `${found.extractor}가 사람을 못 찾음: 사람을 추가해 관절을 놓거나 취소`}
      saveLabel="라이브러리에 저장"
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
    <section aria-label="포즈 라이브러리" className="pose-library">
      <div className="page-head">
        <div className="title">
          <h1 id="page-title">포즈 라이브러리</h1>
          <output className="total" aria-label="포즈 수" aria-live="polite">{list.data?.length ?? ''}</output>
        </div>
        <div className="filters">
          <label className="field">
            <span>샷</span>
            <span className="select">
              <select aria-label="샷" value={shot} onChange={(e) => setShot(e.target.value as Shot | '')}>
                <option value="">모든 샷</option>
                {Object.entries(SHOTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
              <Icon name="chevron" />
            </span>
          </label>
          <label className="field">
            <span>인원</span>
            <span className="select">
              <select aria-label="인원" value={count} onChange={(e) => setCount(Number(e.target.value))}>
                <option value={0}>모두</option>
                {Array.from({ length: MAX_PEOPLE }, (_, i) => <option key={i} value={i + 1}>{i + 1}명</option>)}
              </select>
              <Icon name="chevron" />
            </span>
          </label>
        </div>
      </div>
      {list.isError && <p role="alert" className="invalid">포즈 라이브러리를 못 불러옴</p>}
      {list.data && list.data.length > 0 && (
        <ul className="results" id="results">
          {list.data.map((e) => <EntryCard key={e.id} entry={e} />)}
        </ul>
      )}
      {list.data && list.data.length === 0 && (
        <div id="empty" className="empty" role="status">
          <Icon name="pose" />
          <p>{shot || count ? '이 태그의 포즈 없음' : '포즈 없음 · 그린 컷의 세부 설정에서 포즈 저장'}</p>
          {(shot || count) && (
            <button type="button" onClick={() => { setShot(''); setCount(0) }}><Icon name="close" />필터 초기화</button>
          )}
        </div>
      )}
    </section>
  )
}

function EntryCard({ entry: e }: { entry: Entry }) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState<'joints' | 'tags' | null>(null)
  const [tags, setTags] = useState<Tags>({ shot: e.shot as Shot, action_tags: e.action_tags, head_count: e.head_count })
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [overlay, setOverlay] = useState(true)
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
  const short = e.id.slice(0, 8)
  return (
    <li className="entry card" id="entry">
      <div className="plates">
        <figure className="plate">
          <figcaption className="plate-head">
            <span className="plate-name"><Icon name="image" />원본</span>
            <label className="check"><input type="checkbox" checked={overlay} onChange={(ev) => setOverlay(ev.target.checked)} />관절 표시</label>
          </figcaption>
          <div className="frame" id="source-frame">
            <img src={posterUrl(e.source_artifact_id)} alt={`포즈의 원본 그림 #${e.source_artifact_id}`} />
            {overlay && <Skeleton people={people} w={e.width} h={e.height} className="pose-overlay-svg" />}
          </div>
        </figure>
        <figure className="plate">
          <figcaption className="plate-head">
            <span className="plate-name"><Icon name="pose" />맵</span>
          </figcaption>
          <div className="frame map-frame" role="img" aria-label="포즈 맵">
            <img src={fileUrl(e.control_artifact_id)} alt="" />
          </div>
        </figure>
      </div>
      <div className="caption">
        <div className="spec">
          <span><Icon name="image" /><b>{SHOTS[e.shot as Shot]}</b></span><i />
          <span><Icon name="person" /><b>{e.head_count}명</b></span>
        </div>
        <h2 lang="en">{e.action_tags.join(', ') || '동작 태그 없음'}</h2>
        <div className="actions">
          <button className="primary" aria-haspopup="dialog" onClick={() => open('joints')}><Icon name="edit" />관절</button>
          <button aria-haspopup="dialog" onClick={() => { setTags({ shot: e.shot as Shot, action_tags: e.action_tags, head_count: e.head_count }); open('tags') }}>
            <Icon name="tag" />태그
          </button>
        </div>
        <details className="history">
          <summary aria-label="포즈 상세 정보" title="포즈 상세 정보">
            <span className="revision"><Icon name="clock" /><span>{e.revision}판</span></span>
            <span className="details-word">상세 정보</span>
            <Icon name="chevron" />
          </summary>
          <dl>
            <dt>포즈</dt><dd className="mono">{short}</dd>
            <dt>버전</dt><dd><span>{e.revision}판</span>{e.corrected ? ' · 고침' : ''}</dd>
            <dt>원본</dt><dd className="mono">#{e.source_artifact_id}</dd>
            <dt>맵</dt><dd className="mono">#{e.control_artifact_id}</dd>
          </dl>
          {deleting ? (
            <>
              <button className="danger" onClick={() => void remove()}>삭제</button>
              <button className="ghost" onClick={() => setDeleting(false)}>두기</button>
              <p className="note">고정해 둔 컷은 다른 포즈를 골라야 함. 이미 그린 컷의 맵은 남음.</p>
            </>
          ) : (
            <button className="ghost danger" aria-label={`포즈 ${short} 삭제`} title={`포즈 ${short} 삭제`} aria-haspopup="dialog" onClick={() => { setBase(e.revision); setDeleting(true) }}>
              <Icon name="trash" />삭제
            </button>
          )}
        </details>
      </div>
      {editing === 'tags' && (
        <form className="tag-form" noValidate onSubmit={(ev) => {
          ev.preventDefault()
          setError(null)
          put({ tags }).then(() => setEditing(null), (err: Error) => setError(err.message))
        }}>
          <TagFields value={tags} onChange={setTags} />
          <div className="row">
            <button type="submit" className="primary">태그 저장</button>
            <button type="button" className="ghost" onClick={() => setEditing(null)}>취소</button>
          </div>
        </form>
      )}
      {error && <p role="alert" className="invalid">{error}</p>}
      {editing === 'joints' && (
        <PoseEditor
          image={e.source_artifact_id}
          width={e.width}
          height={e.height}
          initial={people}
          title={`포즈 ${short} · ${base}판`}
          note="새 판과 새 맵으로 저장됨. 이 판에 고정한 컷은 다시 고정해야 함."
          saveLabel="새 판 저장"
          inspector
          onSave={async (ps) => { await put({ keypoints: toMap(ps) }); setEditing(null) }}
          onClose={() => setEditing(null)}
        />
      )}
    </li>
  )
}

import { Download, FileUp, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, baseUrl, errorText } from '../api'
import type { components } from '../api/schema'
import { Button } from '../components/ui/button'
import { downloadFiles, FORMAT_LABEL, FORMATS, runExport, size, type Format } from './exports'

type Entry = components['schemas']['ExportEntry']
type Preflight = components['schemas']['PreflightOut']

/** The editor's export section (phase 22): pick a format and the pages, see what blocks the export
 * or needs a say (and, for a layered package, about how large it is), export, cancel, download;
 * the episode's exports below, stale once a page they hold changed. `save` saves the draft and
 * gives the revision exported (null: it did not save). */
export function ExportPanel({ id, pageId, pageIndex, pages, exports, revision, disabled, save, onExported }: {
  id: string
  pageId: string
  pageIndex: number
  pages: { id: string }[]
  exports: Entry[]
  revision: number
  disabled: boolean
  save: () => Promise<number | null>
  onExported: () => Promise<void>
}) {
  const [format, setFormat] = useState<Format>('png')
  const [scope, setScope] = useState<'page' | 'all'>('page')
  // The preflight and the override belong to one choice of format, pages and revision (`key`):
  // another choice reads as not checked yet, and asks again.
  const [checked, setChecked] = useState<{ key: string; pre: Preflight } | null>(null)
  const [overridden, setOverridden] = useState<string | null>(null)
  const [running, setRunning] = useState<string | null>(null) // the export being written
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<{ text: string; error: boolean } | null>(null)
  const one = format !== 'layered' && scope === 'page' ? pageId : null
  const ids = one ? [one] : undefined
  const key = `${id}:${format}:${one ?? 'all'}:${revision}`
  const pre = checked?.key === key ? checked.pre : null
  const override = overridden === key

  useEffect(() => { // what the stored episode would export
    let current = true
    void api.POST('/comics/{id}/exports/preflight', { params: { path: { id } }, body: { format, page_ids: one ? [one] : undefined } })
      .then(({ data }) => { if (current && data) setChecked({ key: `${id}:${format}:${one ?? 'all'}:${revision}`, pre: data }) })
    return () => { current = false }
  }, [id, format, one, revision])

  const start = async () => {
    setBusy(true)
    setNote(null)
    try {
      const rev = await save()
      if (rev === null) return
      const st = await runExport(id, { expected_revision: rev, request_id: crypto.randomUUID(), format, page_ids: ids, override_attention: override }, setRunning)
      await downloadFiles(st)
      setNote({ text: `Exported ${FORMAT_LABEL[format]} · ${st.page_ids.length} page${st.page_ids.length === 1 ? '' : 's'} · ${size(st.bytes ?? 0)}${st.overrides.length ? ` · ${st.overrides.length} flag${st.overrides.length === 1 ? '' : 's'} recorded` : ''}`, error: false })
    } catch (e) {
      setNote({ text: (e as Error).message, error: true })
    } finally {
      setRunning(null)
      setBusy(false)
      await onExported()
    }
  }

  const cancel = async () => {
    if (running) await api.POST('/comics/{id}/exports/{export_id}/cancel', { params: { path: { id, export_id: running } } })
  }

  const blocked = !pre || pre.blocking.length > 0 || (pre.attention.length > 0 && !override)
  const pageNo = (pid: string) => pages.findIndex((p) => p.id === pid) + 1
  return (
    <section aria-label="Export" className="flex flex-col gap-2 border-t pt-3">
      <span className="text-xs font-medium text-muted-foreground">Export</span>
      <div role="group" aria-label="Export format" className="flex w-fit rounded-[6px] bg-muted p-0.5">
        {FORMATS.map((f) => (
          <button key={f.id} type="button" aria-pressed={format === f.id} title={f.what}
            className="h-6 rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground aria-pressed:bg-card aria-pressed:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            onClick={() => setFormat(f.id)}>{f.label}</button>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">{FORMATS.find((f) => f.id === format)!.what}</p>
      {format === 'layered' ? (
        <p className="text-xs font-medium text-muted-foreground">Every page{pre?.estimate_bytes != null && ` · about ${size(pre.estimate_bytes)}`}</p>
      ) : (
        <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          Pages
          <select aria-label="Pages to export" value={scope} onChange={(e) => setScope(e.target.value as 'page' | 'all')}
            className="h-7 rounded-lg border border-input bg-background px-2 text-xs focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
            <option value="page">This page ({pageIndex + 1})</option>
            <option value="all">All {pages.length} pages</option>
          </select>
        </label>
      )}
      {pre?.blocking.map((b) => <p key={b} role="alert" className="text-xs font-medium text-destructive">{b}</p>)}
      {pre && pre.attention.length > 0 && (
        <div className="space-y-1 rounded-[6px] border border-amber-500/50 p-2 text-xs font-medium">
          <ul aria-label="Needs attention" className="space-y-0.5 text-amber-700 dark:text-amber-400">
            {pre.attention.map((a) => <li key={a}>{a}</li>)}
          </ul>
          <label className="flex items-center gap-1.5 text-muted-foreground">
            <input type="checkbox" checked={override} onChange={(e) => setOverridden(e.target.checked ? key : null)} />
            Export anyway (recorded in the export's manifest)
          </label>
        </div>
      )}
      <div className="flex items-center gap-2">
        <Button size="sm" variant="secondary" className="text-sm" disabled={disabled || busy || blocked} onClick={() => void start()}>
          <Download />Export {FORMAT_LABEL[format]}
        </Button>
        {running && <>
          <span role="status" className="text-xs font-medium text-muted-foreground">Writing…</span>
          <Button size="sm" variant="ghost" className="text-sm" onClick={() => void cancel()}><X />Cancel</Button>
        </>}
      </div>
      {note && <p role={note.error ? 'alert' : 'status'} className={`text-xs font-medium ${note.error ? 'text-destructive' : 'text-muted-foreground'}`}>{note.text}</p>}
      {exports.length > 0 && (
        <ul aria-label="Exports" className="space-y-1 text-xs font-medium">
          {[...exports].reverse().map((x) => {
            const nums = x.page_ids.map(pageNo)
            const which = nums.includes(0) ? 'a deleted page' : nums.length === 1 ? `page ${nums[0]}` : `pages ${nums.join(', ')}`
            return (
              <li key={x.id} className="flex flex-wrap items-center gap-2">
                {x.status === 'ready'
                  ? <ExportLinks id={id} entry={x} label={`${FORMAT_LABEL[x.format] ?? x.format} · ${which}`} />
                  : <span className="text-muted-foreground">{FORMAT_LABEL[x.format] ?? x.format} · {which} · {x.status}{x.error ? `: ${x.error}` : ''}</span>}
                <span className="text-muted-foreground tabular-nums">{new Date(x.created_at).toLocaleTimeString()}{x.bytes != null && ` · ${size(x.bytes)}`}</span>
                {x.stale && <span className="rounded-[4px] bg-muted px-1.5 text-muted-foreground">stale</span>}
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

/** A ready export's download links: one, or one per page for several pages' PNGs. */
function ExportLinks({ id, entry, label }: { id: string; entry: Entry; label: string }) {
  const base = `${baseUrl}/comics/${id}/exports/${entry.id}/download`
  const many = entry.format === 'png' && entry.page_ids.length > 1
  if (!many) return <a className="text-muted-foreground underline hover:text-foreground" href={base}>{label}</a>
  return (
    <span className="text-muted-foreground">
      {label}:{' '}
      {entry.page_ids.map((_, k) => <a key={k} className="underline hover:text-foreground" href={`${base}?file=${k}`}>{k > 0 && ' '}p{k + 1}</a>)}
    </span>
  )
}

/** Import a layered package (an export) as a new episode; `onImported` gets its id and what to know. */
export function ImportEpisode({ onImported }: { onImported: (episodeId: string, warnings: string[]) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const send = async (file: File) => {
    setBusy(true)
    setError(null)
    try {
      const form = new FormData()
      form.append('file', file, file.name)
      const r = await fetch(`${baseUrl}/comics/import`, { method: 'POST', body: form })
      const body = await r.json()
      if (!r.ok) return setError(errorText(body.detail))
      onImported(body.episode_id, body.warnings)
    } finally {
      setBusy(false)
      if (input.current) input.current.value = ''
    }
  }
  return (
    <div className="flex flex-col gap-1">
      <input ref={input} type="file" accept=".zip,application/zip" aria-label="Layered package to import" className="hidden"
        onChange={(e) => { const f = e.target.files?.[0]; if (f) void send(f) }} />
      <Button type="button" size="sm" variant="secondary" className="text-sm" disabled={busy} onClick={() => input.current?.click()}>
        <FileUp />{busy ? 'Importing…' : 'Import layered package'}
      </Button>
      {error && <p role="alert" className="text-xs font-medium text-destructive">{error}</p>}
    </div>
  )
}

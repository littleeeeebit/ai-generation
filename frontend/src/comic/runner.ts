import { useEffect, useState } from 'react'
import { api, baseUrl, errorText } from '../api'
import type { components } from '../api/schema'
import type { Episode } from './EpisodeEditor'
import { FORMATS, type Format } from './exports'
import { castLeads } from './cast'

type BeatsInput = components['schemas']['BeatsInput']
type Preflight = components['schemas']['RunPreflightOut']
export type Gate = 'beats' | 'pages' | 'panels' | 'layout' | 'render' | 'bubbles'
/** The gates the page itself asks at (EpisodeEditor's inline asks); the script gates ask in 세부 설정 › 대본. */
export const PAGE_GATES: string[] = ['layout', 'render', 'bubbles']

/** The Beats form as it stands: the user's draft, else the latest beats run's input, else empty.
 *  The editor's situation region edits its situation and leads; 세부 설정 › 대본 the rest. */
export const beatsForm = (episode: Episode, draft: BeatsInput | null): BeatsInput => {
  const form = draft ?? episode.script.beats_run?.input ?? {
    situation: '', page_count: episode.pages.length, lead_ids: [], location_ids: [], provider: 'gemini', model: null,
  }
  const ids = castLeads(episode.cast, form.lead_ids)
  return ids.length === (form.lead_ids?.length ?? 0) && ids.every((id, i) => id === form.lead_ids?.[i]) ? form : { ...form, lead_ids: ids }
}

const POLL_MS = 1500 // ponytail: a running run is re-read on a timer; a run event on the socket if this shows

/** Run to end (phase 23) as the editor holds it: the mode and formats 세부 설정 sets, the preflight
 *  for the episode as it stands, and start, continue, cancel, reopen and reset. `beatsDraft`: the
 *  situation as typed, sent (else the last beats run's input) when it holds one; `save` saves the
 *  page draft first and gives the revision to start against. */
export function useRunner({ episode, beatsDraft, save, onServer, onReload, onSent, readinessVersion = 0, dependencyBlocked = false }: {
  episode: Episode
  beatsDraft: BeatsInput | null
  save: () => Promise<number | null>
  onServer: (e: Episode) => void
  onReload: () => Promise<void>
  onSent: (input: BeatsInput) => void
  readinessVersion?: number
  dependencyBlocked?: boolean
}) {
  const id = episode.id
  const run = episode.run
  // Run to end is the default; 세부 설정 › 실행 can make a run pause at every gate instead.
  const [mode, setMode] = useState<'review' | 'to_end'>('to_end')
  const [formats, setFormats] = useState<Format[]>(FORMATS.map((f) => f.id))
  const [pre, setPre] = useState<{ key: string; data: Preflight } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const input = beatsForm(episode, beatsDraft)
  const sent = input?.situation.trim() ? input : null
  const key = JSON.stringify([id, episode.revision, formats, sent, readinessVersion, baseUrl])
  const client = api

  useEffect(() => { // what a run would do now, re-read as the episode, the formats or the situation change
    // read back from the key: `sent` is a new object on every poll of a running run
    const [, , f, s] = JSON.parse(key) as [string, number, Format[], BeatsInput | null]
    let current = true
    const t = setTimeout(() => {
      void client.POST('/comics/{id}/run-to-end/preflight', { params: { path: { id } }, body: { formats: f, input: s } })
        .then(({ data }) => { if (current && api === client) setPre(data ? { key, data } : null) })
        .catch(() => { if (current && api === client) setPre(null) })
    }, 300)
    return () => { current = false; clearTimeout(t) }
  }, [id, key, client])

  const running = run?.status === 'running'
  useEffect(() => {
    if (!running) return
    const t = setInterval(() => void onReload(), POLL_MS)
    return () => clearInterval(t)
  }, [running, onReload])

  const act = async (fn: () => Promise<{ error?: unknown; data?: unknown }>) => {
    setBusy(true)
    setError(null)
    try {
      const { error: e, data } = await fn()
      if (e) setError(errorText((e as { detail?: unknown }).detail))
      else if (data && typeof data === 'object' && 'pages' in data) onServer(data as Episode)
      await onReload()
    } finally {
      setBusy(false)
    }
  }

  const start = () => act(async () => {
    const rev = await save()
    if (rev === null) return {}
    const r = await api.POST('/comics/{id}/run-to-end', {
      params: { path: { id } },
      body: { expected_revision: rev, request_id: crypto.randomUUID(), mode, target: 'export', formats, input: sent },
    })
    if (!r.error && sent) onSent(sent)
    return r
  })
  const resume = () => act(async () => {
    const rev = await save()
    if (rev === null || !run) return {}
    return api.POST('/comics/{id}/runs/{run_id}/resume', { params: { path: { id, run_id: run.id } }, body: { expected_revision: rev } })
  })
  const cancel = () => act(() => api.POST('/comics/{id}/runs/{run_id}/cancel', { params: { path: { id, run_id: run!.id } } }))
  const reopen = (stage: Gate) => act(() => api.POST('/comics/{id}/runs/{run_id}/stages/{stage}/reopen', {
    params: { path: { id, run_id: run!.id, stage } }, body: { expected_revision: episode.revision },
  }))
  const reset = (stage: string) => act(() => api.POST('/comics/{id}/runs/{run_id}/stages/{stage}/reset', {
    params: { path: { id, run_id: run!.id, stage } }, body: { expected_revision: episode.revision },
  }))

  const shown = !dependencyBlocked && pre?.key === key ? pre.data : null
  return { episode, run, mode, setMode, formats, setFormats, pre: shown, dependencyBlocked, situation: !!sent, busy, error, start, resume, cancel, reopen, reset }
}
export type Runner = ReturnType<typeof useRunner>

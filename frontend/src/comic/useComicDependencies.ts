import { useCallback, useEffect, useRef, useState } from 'react'
import { api, baseUrl, errorText } from '../api'
import type { components } from '../api/schema'

type Readiness = components['schemas']['ComicDependencies']

/** This episode and captured client own each request. A newer recheck retires every older reply;
 * server writes may finish independently, but retired screens cannot adopt their results. */
export function useDependencies(episodeId: string, enabled: boolean) {
  const client = api
  const url = baseUrl
  const owner = useRef({ generation: 0 })
  const [result, setResult] = useState<{ key: string; data: Readiness } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  const [version, setVersion] = useState(0)
  const key = JSON.stringify([episodeId, url, enabled])
  const data = result?.key === key ? result.data : null
  const refresh = useCallback(async (installInstance?: string) => {
    const ticket = ++owner.current.generation
    const current = () => owner.current.generation === ticket && api === client && baseUrl === url
    setChecking(true)
    setError(null)
    setResult(null)
    try {
      const r = installInstance
        ? await client.POST('/comic-dependencies/charref/install', { body: { instance_id: installInstance } })
        : await client.GET('/comic-dependencies')
      if (!current()) return
      if (!r.data) throw new Error(errorText((r.error as { detail?: unknown })?.detail))
      setResult({ key, data: r.data })
      setVersion((v) => v + 1)
    } catch (e) {
      if (current()) { setResult(null); setError(String(e)); setVersion((v) => v + 1) }
    } finally {
      if (current()) setChecking(false)
    }
  }, [key, client, url])

  useEffect(() => {
    const scope = owner.current
    const ticket = scope.generation
    void Promise.resolve().then(() => { if (enabled && scope.generation === ticket) void refresh() })
    return () => { scope.generation++ }
  }, [enabled, refresh])
  const installing = data?.installation.status === 'downloading' || data?.installation.status === 'validating'
  useEffect(() => {
    if (!installing) return
    const timer = setTimeout(() => void refresh(), 750)
    return () => clearTimeout(timer)
  }, [installing, data, refresh])
  return { data, error, checking, refresh, version, blocked: enabled && (!data?.ready || checking) }
}

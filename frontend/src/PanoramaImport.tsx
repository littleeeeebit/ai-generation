import { useEffect, useRef, useState } from 'react'
import { Button } from './components/ui/button'
import { uploadFile } from './api'

const field = 'h-8 rounded-md border bg-background px-2 text-sm'

export function PanoramaImport({ host, disabled, beginImport }: { host: string; disabled: boolean; beginImport: () => (id: string) => void }) {
  const [state, setState] = useState<Record<string, unknown> | null>(null)
  const [keys, setKeys] = useState<string[]>([])
  const [bindings, setBindings] = useState<Record<string, number>>({})
  const [geometry, setGeometry] = useState<Record<string, string>>({})
  const [depth, setDepth] = useState<Record<string, string[]>>({})
  const [background, setBackground] = useState<number | null>(null)
  const [coverage, setCoverage] = useState(360)
  const [width, setWidth] = useState(2048)
  const [megapixels, setMegapixels] = useState(1)
  const [title, setTitle] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const epoch = useRef(0)
  useEffect(() => () => { epoch.current++ }, [])

  async function upload(file: File, key: string | null) {
    const ticket = epoch.current
    setBusy(true); setError('')
    try {
      const body = new FormData(); body.append('file', file)
      const isGeometry = state?.version === 2 && key !== null && /\.(glb|gltf|obj|stl|ply|splat|ksplat|spz|npz)$/i.test(file.name)
      const video = state?.version === 2 && /\.(mp4|mov|webm)$/i.test(file.name)
      const response = video ? null : await fetch(`${host}/panoramas/${isGeometry ? 'world-assets' : 'assets'}`, { method: 'POST', body })
      const art = response ? await response.json() : (await uploadFile(file,file.name,'video')).artifact
      if (response && !response.ok) throw new Error(art.detail)
      if (ticket !== epoch.current) return
      if (key === null) setBackground(art.id)
      else {
        setBindings((old) => { const next = { ...old }; if (isGeometry) delete next[key]; else next[key] = art.id; return next })
        setGeometry((old) => { const next = { ...old }; if (isGeometry) next[key] = art.geometry; else delete next[key]; return next })
        setDepth(old => ({...old, [key]:art.depth_frames ?? []}))
      }
    } catch (e) { if (ticket === epoch.current) setError(String(e)) }
    finally { if (ticket === epoch.current) setBusy(false) }
  }

  const picker = (key: string | null) => <label className="flex flex-wrap items-center gap-2 text-sm wrap-anywhere">
    {key === null ? '배경 이미지' : key}
    <input aria-label={key === null ? '레거시 배경 이미지' : `레거시 소재 ${key}`} type="file" accept={state?.version === 2 ? '.png,.jpeg,.jpg,.webp,.mp4,.mov,.webm'+(key===null?'':',.glb,.gltf,.obj,.stl,.ply,.splat,.ksplat,.spz,.npz') : 'image/png,image/jpeg,image/webp'} disabled={busy || disabled}
      className="max-w-full text-xs" onChange={(e) => { const file = e.target.files?.[0]; if (file) void upload(file, key); e.target.value = '' }} />
    {(key === null ? background : bindings[key] || geometry[key]) && <span>연결됨</span>}
  </label>

  return <details className="rounded-md border p-3 space-y-3">
    <summary className="cursor-pointer text-sm">레거시 state_json 가져오기</summary>
    <input type="file" aria-label="레거시 상태 파일" accept="application/json,.json" disabled={busy || disabled} className="max-w-full text-sm"
      onChange={async (e) => {
        const file = e.target.files?.[0]; e.target.value = ''
        if (!file) return
        const ticket = ++epoch.current
        setBusy(true); setError(''); setState(null); setBindings({}); setGeometry({}); setDepth({}); setBackground(null)
        try {
          if (file.size > 8_388_608) throw new Error('상태 파일은 8 MiB 이하여야 합니다')
          const parsed = JSON.parse(await file.text())
          if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object' || ![1,2].includes(parsed.version ?? 1)) throw new Error('버전 1 또는 2 상태 파일을 선택하세요')
          if (!Array.isArray(parsed.stickers ?? [])) throw new Error('스티커 목록이 올바르지 않습니다')
          const assets = parsed.version === 2 ? (parsed.stickers ?? []).map((s: {id: string}) => s.id) : [...new Set<string>((parsed.stickers ?? []).map((s: { asset_id?: string; source_kind?: string; slot_key?: string }) =>
            s.source_kind === 'external_image' ? `sticker_image_${String(s.slot_key || '').trim() || '1'}` : String(s.asset_id ?? '')))]
          if (parsed.kind === 'pano_sticker_state') assets.push('sticker_image')
          for (const key of ['paint', 'mask']) if (parsed.painting_layer?.[key]) assets.push(`painting:${key}`)
          for (const group of parsed.painting_layer?.groups ?? []) if (group.image) assets.push(`painting:group:${group.actionGroupId}`)
          if (ticket !== epoch.current) return
          setState(parsed); setKeys(assets); setTitle(file.name.replace(/\.json$/i, '').slice(0, 100))
          setCoverage(Number(parsed.coverage) === 180 ? 180 : 360)
          setWidth(Number.isInteger(parsed.output_preset) ? parsed.output_preset : 2048)
        } catch (e) { if (ticket === epoch.current) setError(String(e)) }
        finally { if (ticket === epoch.current) setBusy(false) }
      }} />
    {state && <div className="space-y-3">
      {picker(null)}{state.version === 2 && <div>월드 입력 (선택){picker('scene')}</div>}{keys.map((key) => <div key={key}>{picker(key)}</div>)}
      <div className="flex flex-wrap gap-3">
        <label className="text-xs grid gap-1">이름<input aria-label="가져올 장면 이름" className={field} value={title} maxLength={100} disabled={busy} onChange={(e) => setTitle(e.target.value)} /></label>
        <label className="text-xs grid gap-1">범위<select aria-label="가져올 범위" className={field} value={coverage} disabled={busy} onChange={(e) => setCoverage(Number(e.target.value))}><option value={360}>360°</option><option value={180}>180°</option></select></label>
        <label className="text-xs grid gap-1">너비<input aria-label="가져올 너비" type="number" className={`${field} w-24`} min={32} max={8192} step={2} value={width} disabled={busy} onChange={(e) => setWidth(e.target.valueAsNumber)} /></label>
        <label className="text-xs grid gap-1">캡처 MP<input aria-label="가져올 캡처 MP" type="number" className={`${field} w-24`} min={.001} max={8} step={.1} value={megapixels} disabled={busy} onChange={(e) => setMegapixels(e.target.valueAsNumber)} /></label>
      </div>
      <Button size="sm" disabled={busy || disabled || !title || keys.some((key) => !bindings[key] && !geometry[key])} onClick={async () => {
        const ticket = epoch.current
        const onImported = beginImport()
        setBusy(true); setError('')
        try {
          const response = await fetch(`${host}/panoramas/import`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ state, bindings, geometry_bindings: geometry, depth_bindings: depth, background, coverage, width, megapixels, title }) })
          const result = await response.json()
          if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : JSON.stringify(result.detail))
          if (ticket === epoch.current) { setState(null); onImported(result.id) }
        } catch (e) { if (ticket === epoch.current) setError(String(e)) }
        finally { if (ticket === epoch.current) setBusy(false) }
      }}>상태 가져오기</Button>
    </div>}
    {error && <p role="alert" className="text-sm text-destructive wrap-anywhere">{error}</p>}
  </details>
}

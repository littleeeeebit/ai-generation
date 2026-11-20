import { useState } from 'react'
import type { components } from './api/schema'
import { Button } from './components/ui/button'

type Scene = Required<components['schemas']['studio__panorama__Scene']>
type Key = components['schemas']['Keyframe']
type Track = components['schemas']['Track']
type Timeline = components['schemas']['Timeline']
const labels: Record<string, string> = { position: '위치', rotation: '회전', fov: '화각', curve: '렌즈 곡률',
  direction: '방향', roll: '기울기', size: '크기', opacity: '불투명도', scale: '배율', lens: '렌즈' }
const control = 'h-8 rounded-md border bg-background px-2 text-sm'
const rotation = (yaw: number, pitch: number, roll: number) => ({ yaw_deg: yaw, pitch_deg: pitch, roll_deg: roll })

export function PanoramaTimeline({ scene, change, seek, playing, play, render, busy }: {
  scene: Scene; change: (t: Timeline) => void; seek: (frame: number) => void; playing: boolean
  play: () => void; render: () => void; busy: boolean
}) {
  const t = scene.timeline
  const [owner, setOwner] = useState('camera')
  const [lane, setLane] = useState('')
  const [ease, setEase] = useState('auto')
  const [rateError, setRateError] = useState('')
  const sky = scene.stickers.find(s => 'sky:' + s.id === owner)
  const world = scene.world.find(s => 'world:' + s.id === owner)
  const target = sky || world || owner === 'background' ? owner : 'camera'
  const camera = sky?.camera ?? scene.camera
  const vals: Record<string, Key['value']> = target === 'background' ? {} : sky ? {
    direction: {yaw_deg: camera.yaw, pitch_deg: camera.pitch}, roll: camera.roll,
    size: {hFOV_deg: camera.hfov, vFOV_deg: camera.vfov ?? 360 / Math.PI * Math.atan(Math.tan(camera.hfov * Math.PI / 360) * camera.height / camera.width)},
    curve: camera.curve, opacity: sky.opacity,
  } : world ? {
    position: world.position, rotation: rotation(...world.rotation), scale: world.scale, opacity: world.opacity,
    ...(world.lens ? {lens: {hFOV_deg: world.lens.hfov, curve: world.lens.curve}} : {}),
  } : {position: camera.position, rotation: rotation(camera.yaw, camera.pitch, camera.roll), fov: camera.hfov, curve: camera.curve}
  const name = lane in vals ? lane : Object.keys(vals)[0]
  const track = t.tracks?.[target] ?? {}
  const clip = track.clip ?? {start: 0, trim: 0, duration: null}
  const local = t.frame - clip.start + clip.trim
  const keys = track.lanes?.[name] ?? []
  const current = keys.find(k => k.frame === local)
  const update = (patch: Track) => change({...t, tracks: {...t.tracks, [target]: {...track, ...patch}}})
  const setKeys = (next: Key[]) => update({lanes: {...track.lanes, [name]: next.sort((a,b) => a.frame-b.frame)}})
  function changeRate(fps: number) {
    const scale = (n: number) => Math.round(n * fps / t.fps)
    const length = Math.max(1, scale(t.length))
    const tracks: NonNullable<Timeline['tracks']> = {}
    for (const [id, old] of Object.entries(t.tracks ?? {})) {
      const c = old.clip
      const lanes: NonNullable<Track['lanes']> = {}
      for (const [key, frames] of Object.entries(old.lanes ?? {})) {
        const rebased = frames.map(k => ({...k, frame:scale(k.frame)}))
        if (new Set(rebased.map(k => k.frame)).size !== frames.length) {
          setRateError('이 속도에서는 두 키가 같은 프레임에 놓입니다. 키 위치를 먼저 조정하세요.')
          return
        }
        lanes[key] = rebased
      }
      tracks[id] = {lanes, clip:c && {start:scale(c.start),trim:scale(c.trim),duration:c.duration == null ? null : Math.max(1,scale(c.duration))}}
    }
    setRateError(''); change({fps,length,frame:Math.min(length-1,scale(t.frame)),tracks})
  }
  const input = (title: string, value: number, onValue: (n: number) => void, min: number, max: number, step=1) =>
    <label className="grid gap-1 text-xs">{title}<input className={control+' w-24'} type="number" value={value} min={min} max={max} step={step}
      onChange={e => { const n=e.target.valueAsNumber; if (Number.isFinite(n) && n>=min && n<=max && (step!==1 || Number.isInteger(n))) onValue(n) }} /></label>
  return <fieldset className="space-y-3 rounded-md border p-3" disabled={busy}>
    <legend className="px-1 text-sm font-medium">타임라인</legend>
    {rateError && <p role="alert" className="text-xs text-destructive">{rateError}</p>}
    <div className="flex flex-wrap items-end gap-3">
      {input('프레임 속도', t.fps, changeRate, 1, 1000, .001)}
      {input('길이 · 프레임', t.length, length => change({...t, length, frame: Math.min(t.frame, length-1)}), 1, 10000000)}
      {input('현재 프레임', t.frame, seek, 0, t.length-1)}
      <span className="text-xs tabular-nums">{(t.frame/t.fps).toFixed(3)} / {(t.length/t.fps).toFixed(3)}초</span>
      <Button size="sm" variant="outline" disabled={t.length<2} onClick={play}>{playing ? '일시 정지' : '재생'}</Button>
      <Button size="sm" onClick={render}>동영상 내보내기</Button>
    </div>
    <input aria-label="타임라인 탐색" type="range" min={0} max={t.length-1} value={t.frame} className="w-full" onChange={e => seek(Number(e.target.value))} />
    <div className="flex flex-wrap gap-2">
      <select className={control} aria-label="트랙" value={target} onChange={e => setOwner(e.target.value)}>
        <option value="camera">카메라</option>{scene.background && <option value="background">배경</option>}
        {scene.stickers.map((s,i) => <option key={s.id} value={'sky:'+s.id}>스카이 스티커 {i+1}</option>)}
        {scene.world.map((s,i) => <option key={s.id} value={'world:'+s.id}>월드 개체 {i+1}</option>)}
      </select>
      {name && <><select className={control} aria-label="키프레임 속성" value={name} onChange={e => setLane(e.target.value)}>
        {Object.keys(vals).map(k => <option key={k} value={k}>{labels[k]}</option>)}</select>
        <select className={control} aria-label="보간" value={ease} onChange={e => setEase(e.target.value)}>
          <option value="auto">자동 곡선</option><option value="linear">선형</option><option value="ease">가속 · 감속</option><option value="hold">유지</option>
        </select>
        <Button size="sm" variant="outline" onClick={() => {
          const easing: Key['easing'] = ease === 'hold' || ease === 'auto' ? ease : ease === 'linear' ? [0,0,1,1] : [.42,0,.58,1]
          setKeys([...keys.filter(k => k !== current), {frame:local, value:vals[name], easing}])
        }}>현재 설정으로 키 저장</Button>
        <Button size="sm" variant="outline" disabled={!current} onClick={() => setKeys(keys.filter(k => k!==current))}>키 삭제</Button></>}
    </div>
    {keys.length>0 && <div className="flex flex-wrap gap-1" aria-label="저장한 키프레임">{keys.map(k => {
      const frame=k.frame+clip.start-clip.trim
      return <button key={k.frame} className={control} disabled={frame<0 || frame>=t.length} onClick={() => seek(frame)}>{frame}</button>
    })}</div>}
    {current && input('키 위치', t.frame, frame => {
      const dest = frame - clip.start + clip.trim
      if (keys.some(k => k.frame === dest)) return
      const moved = keys.map(k => k === current ? {...k,frame:dest} : k).sort((a,b)=>a.frame-b.frame)
      change({...t,frame,tracks:{...t.tracks,[target]:{...track,lanes:{...track.lanes,[name]:moved}}}})
    },0,t.length-1)}
    {target!=='camera' && <div className="flex flex-wrap gap-3">
      {input('배치 시작', clip.start, start=>update({clip:{...clip,start}}), -10000000, 10000000)}
      {input('소스 시작', clip.trim, trim=>update({clip:{...clip,trim}}), 0, 10000000)}
      {input('클립 길이 · 0 자동', clip.duration??0, n=>update({clip:{...clip,duration:n||null}}), 0, 10000000)}
    </div>}
  </fieldset>
}

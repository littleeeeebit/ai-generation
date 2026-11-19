import { useEffect, useRef, useState } from 'react'

export type PreviewFrame = { image: string; index: number; length: number; yaw: number; pitch: number }

export function PanoramaPreview({ channel }: { channel: string }) {
  const port = useRef<BroadcastChannel | null>(null)
  const [frame, setFrame] = useState<PreviewFrame | null>(null)
  useEffect(() => {
    document.title = '파노라마 미리보기'
    const receiver = new BroadcastChannel(channel)
    receiver.onmessage = event => {
      if (event.data === 'close') { window.close(); setFrame(null) }
      else setFrame(event.data)
    }
    port.current = receiver
    receiver.postMessage('ready')
    const closed = () => receiver.postMessage('closed')
    window.addEventListener('pagehide', closed)
    return () => { window.removeEventListener('pagehide', closed); receiver.close(); port.current = null }
  }, [channel])
  if (!frame) return <p role="status">장면을 기다리는 중…</p>
  const slider = (label: string, key: 'index'|'yaw'|'pitch', min: number, max: number) =>
    <label className="flex items-center gap-2 text-sm">{label}<input type="range" min={min} max={max} value={frame[key]}
      onChange={e => port.current?.postMessage({key,value:Number(e.target.value)})} />{frame[key]}</label>
  return <main className="flex h-screen flex-col justify-center gap-2 bg-background p-3">
    <img src={frame.image} alt="카메라 미리보기" className="min-h-0 w-full flex-1 object-contain" />
    <div className="flex flex-wrap gap-4">{slider('미리보기 프레임','index',0,frame.length-1)}
      {slider('좌우','yaw',-180,180)}{slider('상하','pitch',-90,90)}</div>
  </main>
}

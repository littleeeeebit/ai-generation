import { useEffect, useRef, useState } from 'react'
import './ui/preview.css'

export type PreviewFrame = { image: string; index: number; length: number; yaw: number; pitch: number }

const ICON = {
  frame: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4m-4 6h4m10-6h4m-4 6h4"/>',
  yaw: '<path d="M3 12h18M7.5 7.5 3 12l4.5 4.5M16.5 7.5 21 12l-4.5 4.5M12 4v3m0 10v3"/>',
  pitch: '<path d="M12 3v18M7.5 7.5 12 3l4.5 4.5M7.5 16.5 12 21l4.5-4.5M4 12h3m10 0h3"/>',
}

/** The separate preview window a panorama editor opens: the camera view with three rails for the
 *  frame index and the view's horizontal and vertical direction. */
export function PanoramaPreview({ channel }: { channel: string }) {
  const port = useRef<BroadcastChannel | null>(null)
  const [frame, setFrame] = useState<PreviewFrame | null>(null)
  useEffect(() => {
    document.documentElement.dataset.screen = 'panorama-preview'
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
  if (!frame) return <p className="waiting" role="status">장면을 기다리는 중…</p>
  const rail = (label: string, key: 'index' | 'yaw' | 'pitch', min: number, max: number, suffix = '') => {
    const value = frame[key]
    const position = ((value - min) / (max - min)) * 100
    const origin = key === 'index' ? 0 : 50
    const text = `${String(value).replace('-', '−')}${suffix}`
    return (
      <label className={`channel${key === 'index' ? ' frame' : ''}`} htmlFor={key}>
        <span className="caption">
          <svg viewBox="0 0 24 24" aria-hidden="true" dangerouslySetInnerHTML={{ __html: ICON[key] }} />
          {label}
          <output id={`${key}-value`} htmlFor={key} aria-hidden="true">{text}</output>
        </span>
        <span className="rail" style={{ '--from': `${Math.min(origin, position)}%`, '--to': `${Math.max(origin, position)}%` } as React.CSSProperties}>
          <span className="track" aria-hidden="true" />
          <input
            type="range"
            id={key}
            name={key}
            aria-label={label}
            min={min}
            max={max}
            step="1"
            value={value}
            aria-valuetext={text}
            onChange={e => port.current?.postMessage({ key, value: Number(e.target.value) })}
          />
        </span>
      </label>
    )
  }
  return (
    <main className="preview" data-ui-shell="main">
      <div className="viewfinder">
        <img src={frame.image} alt="카메라 미리보기" />
      </div>
      <section className="console" aria-label="파노라마 미리보기">
        {rail('미리보기 프레임', 'index', 0, Math.max(0, frame.length - 1))}
        {rail('좌우', 'yaw', -180, 180, '°')}
        {rail('상하', 'pitch', -90, 90, '°')}
      </section>
    </main>
  )
}

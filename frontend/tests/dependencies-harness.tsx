import { StrictMode, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { connect } from '../src/api'
import { Dependencies } from '../src/comic/Dependencies'
import { useDependencies } from '../src/comic/useComicDependencies'
import { useRunner } from '../src/comic/runner'
import type { Episode } from '../src/comic/EpisodeEditor'
import '../src/index.css'

export function mount() {
  connect('http://127.0.0.1:8765')
  function Harness() {
    const [episode, setEpisode] = useState('first')
    const [, render] = useState(0)
    const state = useDependencies(episode, true)
    const runner = useRunner({ episode: { id: episode, revision: 1, pages: [{}], script: {}, run: null } as Episode,
      beatsDraft: null, save: async () => 1, onServer: () => {}, onReload: async () => {}, onSent: () => {},
      readinessVersion: state.version, dependencyBlocked: state.blocked })
    return <main className="p-4">
      <button onClick={() => setEpisode('second')}>Change episode</button>
      <button onClick={() => { connect('http://127.0.0.1:8766'); render((v) => v + 1) }}>Change backend</button>
      <button disabled={state.blocked}>Generate</button>
      <button disabled={!runner.pre || runner.pre.blocking.length > 0}>Run</button>
      <Dependencies state={state} />
    </main>
  }
  createRoot(document.getElementById('root')!).render(<StrictMode><Harness /></StrictMode>)
}

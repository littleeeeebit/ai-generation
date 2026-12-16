import type { useDependencies } from './useComicDependencies'
import { Button } from '../components/ui/button'
import { Icon } from '../ui/icons'
import '../ui/dependencies.css'

/** The comic model readiness strip: what is missing, the two ways to fix it, and the diagnosis
 *  fold that names every path. */
export function Dependencies({ state }: { state: ReturnType<typeof useDependencies> }) {
  const { data, checking, error, refresh } = state
  const install = data?.installation
  const active = install?.status === 'downloading' || install?.status === 'validating'
  const charref = data?.dependencies.find((d) => d.name === 'moss-charref')
  const missing = data?.dependencies.filter((d) => !d.ready) ?? []
  return (
    <section aria-label="만화 모델 준비" className="comic-deps">
      <div className="notice">
        <Icon name={data?.ready ? 'check' : 'alert'} />
        <strong>{data?.ready ? '만화 모델 준비됨' : '새 후보 그리기만 막힘'}</strong>
        <small className="note pc-only">
          {checking ? '확인 중…' : data?.ready ? '만화 모델 준비' : '만화 모델 준비 · 확인 필요'}
        </small>
      </div>
      <div className="recover">
        {charref && !charref.ready && (
          <Button size="sm" variant="secondary" disabled={checking || active} onClick={() => void refresh(data!.instance_id)}>
            {install?.status === 'failed' ? 'CharRef 설치 재시도' : 'CharRef 설치'}
          </Button>
        )}
        <Button size="sm" variant="ghost" disabled={checking || active} onClick={() => void refresh()}>모델 다시 확인</Button>
      </div>
      {active && (
        <div role="status" className="download">
          <span>
            {install.status === 'validating' ? 'CharRef 파일 검증 중…' : `CharRef 다운로드 · ${(install.downloaded / 1048576).toFixed(1)} MB${install.total ? ` / ${(install.total / 1048576).toFixed(1)} MB` : ''}`}
          </span>
          <progress aria-label="CharRef 다운로드" max={install.total ?? 1} value={install.total ? install.downloaded : undefined} />
        </div>
      )}
      {(error || (install?.error && !charref?.ready)) && (
        <p role="alert" className="invalid">{error ?? install?.error}</p>
      )}
      {data && (
        <details className="diagnose">
          <summary>모델 진단 상세</summary>
          <p>모델 폴더: {data.models_directory}</p>
          {missing.map((d) => (
            <p key={d.name} className="missing">{d.name} · 없거나 올바르지 않음 · 설치 위치: {d.destination}</p>
          ))}
        </details>
      )}
    </section>
  )
}

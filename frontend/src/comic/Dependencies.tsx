import type { useDependencies } from './useComicDependencies'
import { Button } from '../components/ui/button'

export function Dependencies({ state }: { state: ReturnType<typeof useDependencies> }) {
  const { data, checking, error, refresh } = state
  const install = data?.installation
  const active = install?.status === 'downloading' || install?.status === 'validating'
  const charref = data?.dependencies.find((d) => d.name === 'moss-charref')
  return <section aria-label="만화 모델 준비" className="flex min-w-0 flex-col gap-2 rounded-[10px] border bg-card p-3 text-sm">
    <h2 className="text-sm font-medium">만화 모델 준비 · {checking ? '확인 중…' : data?.ready ? '준비됨' : '확인 필요'}</h2>
    <p className="text-xs text-muted-foreground">모델을 준비한 뒤 새 후보를 그릴 수 있습니다. 기존 후보 선택과 시트 저장은 계속할 수 있습니다.</p>
    {data && <p className="break-all text-xs text-muted-foreground">모델 폴더: {data.models_directory}</p>}
    {data?.dependencies.filter((d) => !d.ready).map((d) => <p key={d.name} className="break-all text-xs text-destructive">{d.name} · 없거나 올바르지 않음<br />설치 위치: {d.destination}</p>)}
    {active && <div role="status" className="flex flex-col gap-1 text-xs tabular-nums">
      <span>{install.status === 'validating' ? 'CharRef 파일 검증 중…' : `CharRef 다운로드 · ${(install.downloaded / 1048576).toFixed(1)} MB${install.total ? ` / ${(install.total / 1048576).toFixed(1)} MB` : ''}`}</span>
      <progress aria-label="CharRef 다운로드" className="w-full" max={install.total ?? 1} value={install.total ? install.downloaded : undefined} />
    </div>}
    {(error || (install?.error && !charref?.ready)) && <p role="alert" className="break-words text-xs text-destructive">{error ?? install?.error}</p>}
    <div className="flex flex-wrap gap-2">
      {charref && !charref.ready && <Button size="sm" variant="secondary" disabled={checking || active} onClick={() => void refresh(data!.instance_id)}>{install?.status === 'failed' ? 'CharRef 설치 재시도' : 'CharRef 설치'}</Button>}
      <Button size="sm" variant="ghost" disabled={checking || active} onClick={() => void refresh()}>모델 다시 확인</Button>
    </div>
  </section>
}

import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, fileUrl, loraLabel, lorasQuery, onEvent, patchLora, type Artifact, type LoraRef, type Origin } from './api'
import { Button } from './components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from './components/ui/sheet'

const PAGE = 60
const ROW_H = 240 // px, target row height of the justified grid

export function Gallery({ onCopy }: { onCopy: (params: Record<string, unknown>) => void }) {
  const qc = useQueryClient()
  const q = useInfiniteQuery({
    queryKey: ['artifacts'],
    queryFn: async ({ pageParam }) =>
      (await api.GET('/artifacts', { params: { query: { cursor: pageParam ?? undefined, limit: PAGE } } })).data!,
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next_cursor,
  })
  const [selected, setSelected] = useState<Artifact | null>(null)
  const sentinel = useRef<HTMLDivElement>(null)

  // Any job's artifact refreshes the gallery, whoever submitted it; so does a socket (re)open,
  // since artifacts created while it was down sent their event into nothing.
  useEffect(
    () =>
      onEvent((e) => {
        if (e.type !== 'artifact.created' && e.type !== 'resync') return
        qc.invalidateQueries({ queryKey: ['artifacts'] })
        qc.invalidateQueries({ queryKey: lorasQuery.queryKey }) // a new image can become a LoRA's preview
      }),
    [qc],
  )

  const { hasNextPage, isFetchingNextPage, fetchNextPage } = q
  useEffect(() => {
    const el = sentinel.current
    if (!el) return
    const io = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting && hasNextPage && !isFetchingNextPage) fetchNextPage()
    }, { rootMargin: '600px' })
    io.observe(el)
    return () => io.disconnect()
  }, [hasNextPage, isFetchingNextPage, fetchNextPage])

  const items = q.data?.pages.flatMap((p) => p.items) ?? []
  return (
    <div className="h-full overflow-y-auto px-4 pb-64">
      {q.isSuccess && items.length === 0 ? (
        <p className="pt-24 text-center text-sm text-muted-foreground">No images yet. Write a prompt below.</p>
      ) : (
        // Justified rows: each tile grows by its aspect, so a row fills the width at about ROW_H
        // and every image keeps its shape. The trailing filler stops a short last row stretching.
        <ul className="flex flex-wrap gap-2">
          {items.map((a) => (
            <li key={a.id} style={{ flexGrow: a.width / a.height, flexBasis: (a.width / a.height) * ROW_H }}>
              <button
                type="button"
                aria-label={`Open image ${a.id}`}
                style={{ aspectRatio: `${a.width} / ${a.height}` }}
                className="block w-full overflow-hidden rounded-[6px] bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setSelected(a)}
              >
                <img src={fileUrl(a.id!)} alt="" loading="lazy" className="size-full object-cover" />
              </button>
            </li>
          ))}
          <li aria-hidden className="grow-[10]" />
        </ul>
      )}
      <div ref={sentinel} />
      <Sheet open={selected !== null} onOpenChange={(open) => !open && setSelected(null)}>
        <SheetContent className="w-[420px] gap-0 overflow-y-auto sm:max-w-[420px]">
          {selected && <Detail artifact={selected} onCopy={(params) => { onCopy(params); setSelected(null) }} />}
        </SheetContent>
      </Sheet>
    </div>
  )
}

function Detail({ artifact, onCopy }: { artifact: Artifact; onCopy: (params: Record<string, unknown>) => void }) {
  const request = JSON.parse(artifact.request_json) as Record<string, unknown>
  const loras = (request.loras as LoraRef[] | undefined) ?? []
  const origin = request.origin as Origin | null | undefined
  // Shown in their own sections, or (expand) always null on a stored image.
  const params = Object.entries(request).filter(([k]) => !['loras', 'origin', 'expand'].includes(k))
  // The locked tags and the idea back in the bar, so Generate writes new variants.
  const expandAgain = (o: Origin) => {
    const { origin: _, ...rest } = request
    onCopy({ ...rest, prompt: o.locked, expand: { on: true, idea: o.idea, provider: o.provider, model: o.model } })
  }
  const qc = useQueryClient()
  const { data: known = [] } = useQuery(lorasQuery)
  const setPreview = async (name: string) => {
    await patchLora(name, { preview_artifact_id: artifact.id! })
    qc.invalidateQueries({ queryKey: lorasQuery.queryKey })
  }
  return (
    <>
      <SheetHeader>
        <SheetTitle className="text-base font-semibold">Image #{artifact.id}</SheetTitle>
        <SheetDescription className="text-xs font-medium tabular-nums">
          {artifact.pipeline} · {artifact.width} × {artifact.height}
        </SheetDescription>
      </SheetHeader>
      <div className="space-y-4 px-4 pb-4">
        <a className="block" href={fileUrl(artifact.id!)} target="_blank" rel="noreferrer">
          <img src={fileUrl(artifact.id!)} alt={`Image ${artifact.id}`} className="w-full rounded-[6px] bg-muted" />
        </a>
        <Button className="w-full" onClick={() => onCopy(request)}>Copy parameters to generate bar</Button>
        {origin && (
          <section className="space-y-2">
            <h3 className="text-xs font-medium text-muted-foreground">Expanded from</h3>
            <p className="text-sm break-words">{origin.idea}</p>
            {origin.idea_en && <p className="text-sm break-words text-muted-foreground">{origin.idea_en}</p>}
            <p className="text-xs font-medium text-muted-foreground tabular-nums">
              {origin.provider} · {origin.model} · variant {origin.variant + 1}
            </p>
            {origin.fixed.length > 0 && (
              <p className="text-sm break-words">
                <span className="text-xs font-medium text-muted-foreground">Fixed </span>
                {origin.fixed.map(([from, to]) => `${from} → ${to}`).join(', ')}
              </p>
            )}
            {origin.dropped.length > 0 && (
              <p className="text-sm break-words">
                <span className="text-xs font-medium text-muted-foreground">Dropped </span>
                {origin.dropped.map(([tag, reason]) => `${tag} (${reason})`).join(', ')}
              </p>
            )}
            <Button variant="secondary" className="w-full" onClick={() => expandAgain(origin)}>Expand again</Button>
          </section>
        )}
        {loras.length > 0 && (
          <section className="space-y-2">
            <h3 className="text-xs font-medium text-muted-foreground">LoRAs</h3>
            <ul className="space-y-1">
              {loras.map((l) => {
                const pinned = known.find((k) => k.name === l.name)?.preview_artifact_id === artifact.id
                return (
                  <li key={l.name} className="flex items-center gap-2 text-sm">
                    <span className="min-w-0 truncate" title={l.name}>{loraLabel(l.name)}</span>
                    <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                      M {l.strength_model ?? 1} · TE {l.strength_te ?? 1}
                    </span>
                    <Button variant="ghost" size="sm" className="ml-auto shrink-0 text-sm" disabled={pinned} onClick={() => setPreview(l.name)}>
                      {pinned ? 'Preview' : 'Set as preview'}
                    </Button>
                  </li>
                )
              })}
            </ul>
          </section>
        )}
        <dl className="space-y-3">
          {params.map(([k, v]) => (
            <div key={k} className="space-y-0.5">
              <dt className="text-xs font-medium text-muted-foreground">{k}</dt>
              <dd className="text-sm break-words tabular-nums">{typeof v === 'object' && v !== null ? (Array.isArray(v) ? v.join(', ') : JSON.stringify(v)) : String(v)}</dd>
            </div>
          ))}
        </dl>
      </div>
    </>
  )
}

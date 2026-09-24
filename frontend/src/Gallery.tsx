import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, fileUrl, onEvent, type Artifact } from './api'
import { Button } from './components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from './components/ui/sheet'

const PAGE = 60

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
        if (e.type === 'artifact.created' || e.type === 'resync') qc.invalidateQueries({ queryKey: ['artifacts'] })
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
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-2">
          {items.map((a) => (
            <li key={a.id}>
              <button
                type="button"
                aria-label={`Open image ${a.id}`}
                className="block aspect-square w-full overflow-hidden rounded-[6px] bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                onClick={() => setSelected(a)}
              >
                <img src={fileUrl(a.id!)} alt="" loading="lazy" className="size-full object-cover" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div ref={sentinel} />
      <Sheet open={selected !== null} onOpenChange={(open) => !open && setSelected(null)}>
        <SheetContent className="w-[420px] gap-0 overflow-y-auto sm:max-w-[420px]">
          {selected && <Detail artifact={selected} onCopy={() => { onCopy(JSON.parse(selected.request_json)); setSelected(null) }} />}
        </SheetContent>
      </Sheet>
    </div>
  )
}

function Detail({ artifact, onCopy }: { artifact: Artifact; onCopy: () => void }) {
  const params = Object.entries(JSON.parse(artifact.request_json) as Record<string, unknown>)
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
        <Button className="w-full" onClick={onCopy}>Copy parameters to generate bar</Button>
        <dl className="space-y-3">
          {params.map(([k, v]) => (
            <div key={k} className="space-y-0.5">
              <dt className="text-xs font-medium text-muted-foreground">{k}</dt>
              <dd className="text-sm break-words tabular-nums">{String(v)}</dd>
            </div>
          ))}
        </dl>
      </div>
    </>
  )
}

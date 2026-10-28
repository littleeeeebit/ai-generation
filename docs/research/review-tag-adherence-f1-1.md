# Review research — F1, cycle 1

Draft research before the fix of review round 2 of PR #50, written 2026-10-29. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

An expanded image's adherence is computed as a side effect of storing its tags (Store.set_tags). The open drawer must show adherence as soon as the server has it, without being reopened. The round 2 finding is that it does not when the drawer's own GET /artifacts/{id}/tags request tags the image on demand. That request stores adherence but sends no signal, and the artifact query loaded earlier keeps adherence: null.

Trigger: repeat, rounds 1, 2.

- [P1] [P1] frontend/src/Gallery.tsx:85 — Refresh adherence after on-demand tagging too

## Failed fixes

- Round 1 fix (9125fd2): the drawer now reads its artifact through useQuery(['artifacts','one',id]) instead of the object captured by setSelected, and the job-terminal job.updated event refreshes ['artifacts'] and ['artifact-tags']. That holds for the two job paths (queue.py:223 _store_tags, tag_backfill.py:47), which are followed by job.updated. It does not cover the third writer, the API's tag() helper (app.py:300-304), used by GET /artifacts/{id}/tags and /appearance. That helper publishes nothing, so the refresh was tied to who triggered the tagging (a job), not to the write that produces adherence.

## Sources

### S1 — TanStack Query v5 — Invalidations from Mutations

- URL: https://tanstack.com/query/v5/docs/react/guides/invalidations-from-mutations
- Retrieved: 2026-10-29
- Locator: opening paragraph and postTodo example
- Fragment: Usually when a mutation in your app succeeds, it's VERY likely that there are related queries in your application that need to be invalidated and possibly refetched to account for the new changes from your mutation. ... When a successful `postTodo` mutation happens, we likely want all `todos` queries to get invalidated
- Applicability: The on-demand tag request is a write to server state (tags + adherence) that the artifact query depends on, so that query must be invalidated when the write happens.
- Counterevidence: The guide covers mutations triggered by the client. Here the write is hidden inside a GET, so the client can't hook a mutation's success handler and needs a server event or a hook in queryFn.
- Validation: After the fix, the drawer's artifact query refetches once on-demand tagging commits, and adherence appears without reopening.

### S2 — TanStack Query — Query Invalidation guide

- URL: https://tanstack.com/query/latest/docs/framework/lit/guides/query-invalidation
- Retrieved: 2026-10-29
- Locator: invalidateQueries behaviour
- Fragment: invalidateQueries marks matching queries stale (overriding staleTime) and refetches those currently rendered; keys match by prefix unless exact: true.
- Applicability: Gallery's existing invalidateQueries({queryKey:['artifacts']}) matches by prefix, so it already reaches ['artifacts','one',id]. Only the trigger is missing.
- Counterevidence: Summary from search results, not a verbatim quote.
- Validation: The new event handler reuses the same prefix invalidation.

### S3 — backend/studio/api/app.py

- URL: backend/studio/api/app.py
- Retrieved: 2026-10-29
- Locator: lines 282, 300-304, 393-412
- Fragment: async def tag(store, art_id, image): found_tags = await asyncio.to_thread(tagger.tag, image); store.set_tags(art_id, found_tags, tagger.vocabulary()); return found_tags — used by GET /artifacts/{id}/tags ('an image or video never tagged is tagged now') and /appearance; no hub.publish.
- Applicability: The writer that sends no event; the place to publish from.
- Counterevidence: none given
- Validation: A test checks that a tagged event is published after on-demand tagging.

### S4 — backend/studio/jobs/store.py and queue.py

- URL: backend/studio/jobs/store.py
- Retrieved: 2026-10-29
- Locator: store.py:448-463; queue.py:220-225; pipelines/tag_backfill.py:47
- Fragment: set_tags replaces tags and, when the artifact's origin has 'requested' and a vocabulary is passed, writes art.adherence. Callers: queue._store_tags (before the job is reported done), tag_backfill, app.tag.
- Applicability: Shows adherence comes from one write with three callers, two of which are followed by job.updated.
- Counterevidence: none given
- Validation: Grep after the fix: every set_tags caller is followed by an event.

### S5 — frontend/src/Gallery.tsx

- URL: frontend/src/Gallery.tsx
- Retrieved: 2026-10-29
- Locator: lines 82-107, 340-346
- Fragment: artifact query ['artifacts','one',selected?.id]; onEvent refreshes on artifact.created, resync, or a terminal job.updated; Tags queries ['artifact-tags', id] via GET /artifacts/{id}/tags.
- Applicability: The client misses the on-demand write because no event covers it.
- Counterevidence: none given
- Validation: The handler gains the new event type; the live check shows adherence appearing.

## Claims

- C1 (source; S1): A server-side write that affects cached queries must trigger their invalidation and refetch.
- C2 (interpretation; S2, S5): The existing prefix invalidation of ['artifacts'] already reaches the drawer's artifact query; only the trigger is missing for on-demand tagging.
- C3 (source; S3, S4): Adherence is written only by Store.set_tags, which has three callers; only the two job paths are followed by an event.
- C4 (interpretation; S3, S5): Round 1's fix tied the refresh to job events, so it could not cover on-demand tagging through the tags endpoint; this is why F1 came back.
- C5 (interpretation; S1, S3, S5): Publishing an artifact.tagged event from app.py's tag() helper and refreshing ['artifacts'] and ['artifact-tags'] on it fixes the drawer, the gallery tag search and /appearance in one place.

## Core theory

TanStack Query treats server-side changes as invalidation events: when an operation changes server state, related queries are very likely affected and must be invalidated and refetched to reflect it. The docs phrase this for mutations; here the write happens inside a GET (tag on demand), so the client sees no mutation and needs another signal.

## Applicability

frontend/src/Gallery.tsx:85-107: the artifact query refreshes only on artifact.created, resync or a job's terminal job.updated. frontend/src/Gallery.tsx:340-346: the Tags query calls GET /artifacts/{id}/tags, which, for an untagged image, runs tag() (backend/studio/api/app.py:300-304, 393-406) → Store.set_tags (backend/studio/jobs/store.py:448-463), writing adherence with no hub.publish. The hub is in create_app's closure (app.py:282), so tag() can publish. The same gap leaves the gallery's tag-search results stale and affects /appearance (app.py:408-412).

## Hypothesis

The refresh is triggered by job events, but adherence is produced by set_tags, and one of its three callers (app.py tag(), reached from the drawer's own Tags request) runs outside any job and sends no event. The artifact query that resolved before that request finished is never refreshed.

## Counterevidence

- If the artifact query happened to resolve after on-demand tagging committed, adherence would show. The bug depends on timing, so a quick manual check can pass by luck.
- If the queue's tagger never fails, path 3 runs only for artifacts that predate tagging or whose tagging failed. This narrows how often it happens, not whether the invariant holds.

## Alternatives

- Client-only: in Tags' queryFn, refresh ['artifacts','one',artifact.id] after the response. Smaller diff, but it misses the gallery tag-search staleness, the /appearance caller and other open tabs, and it refetches on every drawer open. A fallback, not the first choice.
- Return adherence in the /tags response and patch the artifact query cache with setQueryData. Changes the API shape for one consumer. Not first.
- Hold the artifact query until the tags query settles. Couples two queries in the UI, still fixes only the drawer, and delays the drawer's other fields. Not first.
- Publish from Store.set_tags itself. The store has no hub, and the job paths already have job.updated. Wiring the hub into Store is more change than publishing from app.py's tag() helper.

## Experiment

Backend: with a fake tagger, call GET /artifacts/{id}/tags on an untagged artifact whose request_json has origin.requested, subscribe to the hub, and check that a tagged event for that id is published after adherence is stored (store.get(Artifact,id).adherence is not None when the event arrives). Frontend/live (through the app, over CDP): delay the on-demand tagger, open the drawer, let /artifacts/{id} return adherence null, release tagging, and confirm the adherence and missed-tag sections appear without reopening. Re-run the round 1 queued-job scenario to confirm it still passes.

## Result

Observed 2026-10-29. Before the fix (9125fd2), I cleared image #3's tag rows and adherence in the scratch db and opened its drawer over CDP. On-demand tagging (CPU) stored adherence 13.5 s later, and the still-open drawer had no Adherence line 3 s after that. Fix: app.py's tag() publishes `artifact.tagged` after set_tags, and the gallery refreshes ['artifacts'] on it (api.ts ServerEvent, Gallery.tsx). The /appearance endpoint goes through the same tag(), so it is covered too (one more caller of the same rule). After the fix, the same run stored adherence 14.0 s after opening, and 3 s later the open drawer showed "Adherence 19 / 30 requested tags found · 3 outside the tagger's vocabulary" and its Missed line. The round 1 queued-job race (race.py) still shows adherence after the job ends. Test: tests/test_screens.py::test_an_image_tagged_on_demand_announces_its_stored_adherence (the event arrives with adherence already stored). The commit carries this page.

## Unresolved limits

No other callers that reach set_tags without an event were checked beyond the grep (queue, backfill, app.tag). Comic code paths that tag faces call the tagger but were not seen calling set_tags. The TanStack guidance is about mutations; applying it to a GET that writes is an interpretation. Not reproduced live here, since I cannot run anything.

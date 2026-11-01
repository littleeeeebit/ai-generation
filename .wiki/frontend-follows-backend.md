---
scope: project
severity: contract
triggers: ["(?i)schema\\.d\\.ts|gen:api|openapi|타입|types?\\b|response_model|Request|요청|응답|endpoint|엔드포인트|API|doc\\.ts|STAGES|단계 이름|MAX_PANELS|MAX_PAGES"]
slots: []
sources: [frontend/package.json#L12, frontend/src/comic/doc.ts#L1-L17]
links: ["live-check-launch"]
---

# A backend model or mirrored constant changes, and the frontend's copy changes in the same commit

Rule. After changing a Pydantic request or response model or a route in `backend/studio/api/`,
regenerate `frontend/src/api/schema.d.ts` with `npm run gen:api` against a backend running on 8765
(`frontend/package.json:12`) and commit it with the backend change. After changing a backend
constant that the frontend mirrors by hand, change its copy too: page size and limits
(`frontend/src/comic/doc.ts:3-8` against `backend/studio/comic/lettering.py:36` and
`backend/studio/comic/models.py`), run stages (`frontend/src/comic/doc.ts:10-13` against
`backend/studio/comic/runner.py:69`), fonts (`frontend/src/comic/doc.ts:17` against
`assets/comic/fonts/manifest.json`). Then run `npm run build` so `tsc` reads the new types.

Why. The frontend imports no backend code; its only knowledge of the API is the committed
`schema.d.ts`, generated from `/openapi.json`, and the typed client is built over it
(`frontend/src/api.ts:1-2`). Nothing regenerates it automatically, and the backend's tests never
look at it. The generate bar's knobs are the exception: they are drawn at run time from
`GET /pipelines` (`backend/studio/api/app.py:357`), so a new request field appears without a
frontend change, but its type in `schema.d.ts` still has to follow.

What goes wrong. A stale `schema.d.ts` compiles against fields that no longer exist, or hides new
ones, and the screen sends requests the backend rejects with 422 or reads `undefined`. A drifted
mirrored constant lets the editor build pages the backend refuses, or labels a run stage that
never arrives.

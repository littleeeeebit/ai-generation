---
scope: project
severity: preference
triggers: []
slots: []
sources: []
links: []
---

# frontend/ — the React + Vite UI and its Tauri desktop shell

## What it is for

The only user interface: a gallery-centred image and video screen, secondary screens (comics,
characters, LoRAs, models, settings) and the comic episode editor, all in Korean. It runs in a
browser during development and inside a Tauri 2 window for normal use. Design rules are in the
root `DESIGN.md`.

## Entry points

- `frontend/src/main.tsx`: shows "Starting the backend…", resolves the backend URL, opens the client
  and the event socket, then renders `App` inside a React Query provider.
- `frontend/src/api.ts:199-208` (`resolveBaseUrl`): in Tauri it asks the shell through the
  `backend_url` command; in a browser it uses `VITE_API_URL` or `http://127.0.0.1:8765`.
  `frontend/src/api.ts:248-260` (`connect`) creates the one typed client and the `/events`
  WebSocket, which reconnects every second and sends a `resync` on open.
- `frontend/src/App.tsx`: header views from `frontend/src/views.ts:3-4` (normal views, and the
  developer views shown only with the 개발자 switch), chosen at `frontend/src/App.tsx:103-108`.
- `frontend/src-tauri/src/lib.rs`: the shell. `spawn_backend` runs
  `python -m studio.server --exit-on-stdin-eof` (`frontend/src-tauri/src/lib.rs:116-124`) with the
  conda env's python (`frontend/src-tauri/src/lib.rs:19`, overridable through `backend.json` in the
  app config dir at `:96-104`), waits for `STUDIO_READY` (`:158`) and respawns on exit code 75
  (`:24`). The webview's only command is `backend_url` (`:76`, `:180`).

## Layout

| Path | Role |
| --- | --- |
| `src/App.tsx`, `GenerateBar.tsx`, `Gallery.tsx`, `Knobs.tsx`, `RatioPicker.tsx`, chips | Main screen: prompt and expansion boxes, knobs, gallery, detail drawer |
| `src/MaskEditor.tsx`, `PoseEditor.tsx`, `AnimatePanel.tsx` | Full-screen mask and pose editors, video form |
| `src/Settings.tsx`, `Models.tsx`, `Loras.tsx`, `Characters.tsx`, `Comics.tsx` | Secondary screens |
| `src/comic/` | Episode editor (`EpisodeEditor.tsx`, `PageCanvas.tsx` on react-konva, `ScriptEditor.tsx`, `RunPanel.tsx`, `ExportPanel.tsx`, pickers) and pure helpers (`doc.ts`, `split.ts`, `pose.ts`, `runner.ts`) |
| `src/api/schema.d.ts` | Types generated from the backend's OpenAPI |
| `src/components/ui/` | shadcn/ui primitives |
| `src-tauri/` | Rust shell, `tauri.conf.json`, capabilities, icons |

## Dependencies

- On the backend only through HTTP and `/events`; no backend code is imported. Types come from
  `npm run gen:api` against a running backend on 8765 (`frontend/package.json:12`).
- The generate bar's knobs are drawn from each pipeline's request schema (`GET /pipelines`,
  `backend/studio/api/app.py:357`), so a new request field appears without frontend work.
- The backend's CORS allowlist names the dev server and the Tauri origin
  (`backend/studio/api/app.py:75`), which is why Vite is pinned to port 5173 with `strictPort`
  (`frontend/vite.config.ts:11`); Tauri's `devUrl` points there (`frontend/src-tauri/tauri.conf.json:8`).

## Build, run, test

`npm run dev` (Vite), `npm run tauri dev` (shell plus Vite plus a backend it spawns), `npm run build`
(`tsc -b && vite build`), `npm run lint` (oxlint), `npm test` (`node --test` over
`src/**/*.test.ts`), all in `frontend/package.json:6-14`. Tests are plain Node test files beside
the module they test; Node strips the types itself (`frontend/src/views.test.ts:1`), which is why
imports name `.ts` files and the tsconfig sets `allowImportingTsExtensions` and
`erasableSyntaxOnly` (`frontend/tsconfig.app.json:13`, `:25`).

## What trips a newcomer

- In a browser the backend must already be running on 8765 (`frontend/src/api.ts:207`); in Tauri it
  gets a random port (the shell passes no `--port`, `backend/studio/server.py:90`), so do not
  hard-code 8765 anywhere else.
- `src/api/schema.d.ts` is committed and goes stale silently: after a backend model change,
  regenerate it with a backend running.
- Backend constants are mirrored by hand: page size and limits in `frontend/src/comic/doc.ts:3-8`
  (backend `backend/studio/comic/lettering.py:36`), run stage names in `frontend/src/comic/doc.ts:10-13`
  (backend `backend/studio/comic/runner.py:69`), fonts in `frontend/src/comic/doc.ts:17`.
- UI state that should survive a backend restart lives in `sessionStorage` under `draft.*`
  (`frontend/src/App.tsx:25`, `:33`); a settings change reloads the page onto the new backend
  (`frontend/src/api.ts:212-217`).
- Korean labels are written directly in components, with no string table (`DESIGN.md`, Layout).
- The Rust shell must not spawn the backend through Tauri's `sidecar`; it cannot run a conda
  `python.exe` (`frontend/src-tauri/src/lib.rs:3-5`). `src-tauri/target` is excluded from Vite's
  watcher because locked files crash it on Windows (`frontend/vite.config.ts:10-11`).
- After a live check, a Vite `node.exe` can outlive the task and keep port 5173 busy.
- User-reachable changes are checked by driving the running app (see `drive-the-frontend`).

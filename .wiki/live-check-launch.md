---
scope: project
severity: contract
triggers: ["(?i)띄우|띄워|실행해|켜|서버|server|backend|백엔드|frontend|프론트|vite|npm run dev|tauri|5173|8765|port|포트|live check|라이브|확인해|브라우저|browser|chrome"]
slots: []
sources: [docs/plans/comic/14-continuity.md#L102, docs/plans/moss/3-comic-renderer.md#L112, frontend/vite.config.ts#L9-L11]
links: ["drive-the-frontend", "privacy-boundary", "gate-command"]
---

# Live checks: backend on 8765 over a scratch data dir, Vite on 5173, both killed by PID after

Rule. For a live check start the backend as `python -m studio.server --port 8765` in the conda
env with `STUDIO_DATA_DIR` set to an absolute scratch folder under `artifacts/` (models reached by
a directory junction to the repo's `models/`), usually with `STUDIO_COMPILE=0`; start the frontend
with `npm run dev` in `frontend/`, which serves on 5173 and nowhere else. The browser frontend
looks for the backend at `http://127.0.0.1:8765` (`frontend/src/api.ts:207`), so use exactly that
port. When the check ends, stop the backend and the Vite `node.exe` by PID, in PowerShell: find
the listeners with `Get-NetTCPConnection -LocalPort 8765,5173 -State Listen`, confirm each
`OwningProcess` is the process this session started with
`Get-CimInstance Win32_Process -Filter "ProcessId=<pid>"` (its `CommandLine`), then
`taskkill /PID <pid> /F`. Single slashes: the doubled `//PID` form is a Git Bash workaround that
`taskkill.exe` rejects when PowerShell or cmd pass it unchanged. Stopping the background shell is
not enough. Never point a check at the repository's own `studio.db` and `outputs/`: that is the user's
gallery.

Why. Every comic and MOSS live check ran this way (`docs/plans/comic/14-continuity.md:102`,
`docs/plans/comic/12-mica-comparison.md:109`), and their records end with the node.exe on 5173
killed by PID (`docs/plans/moss/1-engine.md:94`, `docs/plans/moss/3-comic-renderer.md:112`)
because stopping `npm run dev` on this Windows machine leaves Vite listening. Vite is pinned with
`strictPort` because 5173 is on the backend's CORS allowlist and is Tauri's `devUrl`
(`frontend/vite.config.ts:9-11`, `backend/studio/api/app.py:75`). The data directory decides
where `studio.db`, outputs and models live (`backend/studio/settings.py:212-217`), and it must be
absolute.

What goes wrong. A Vite left over from the last check holds 5173, so the next `npm run dev` exits
on the port and the new code is never served; a backend on another port is unreachable from the
browser; a check without a scratch data dir writes test images into the user's gallery. In the
Tauri app the backend gets a random port (`backend/studio/server.py:90`), so do not rely on 8765
there.

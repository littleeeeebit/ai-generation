# Comic editor settings column: two tiers

Checked on 2026-11-06 against the task branch. The backend ran as `python -m studio.server
--port 8765` in the `ai-generation` conda environment, with `STUDIO_COMPILE=0` and
`STUDIO_DATA_DIR` set to the absolute scratch folder `artifacts/comic-settings-two-tier/data`.
That folder holds a copy of the agent-made 10-page episode from `artifacts/oneclick/data`, with
directory junctions to the repository's `models/` and `vendor/`. Vite served `frontend/` on 5173.

A visible Chrome window was driven over CDP with Playwright, using page input only. The window
was resized through `Browser.setWindowBounds`, so the page laid out at a real inner width of
1440, 1920 or 900 px; no viewport was emulated.

## Openers at 1440 px

A run state for each opener was injected by patching only `run` and `attention` in the episode
GET response. Every other request went to the scratch backend. The refresh review was the
backend's own `refresh-sheets` request with `apply: false`.

1. On load there was no `세부 설정` summary. The column was 440 px wide and scrolled on its
   own (`overflow-y: auto`). The 고른 것 tab was selected, and 고급 was closed.
2. Script gate, paused at beats: clicking `대본 열기` selected the 대본 tab and showed the script
   editor.
3. Layout gate: clicking `다른 레이아웃` selected the 이 쪽 tab. The `1쪽 레이아웃` picker opened
   with `레이아웃 고르기` pressed.
4. A stop naming page 1, panel 1, with the 대본 tab selected first: clicking `보기` selected the
   panel and the 고른 것 tab. The tab showed `1컷 프롬프트` and no frame fields.
5. Opening 고급 showed the sections 실행, 에피소드, 장면과 시트, 내보내기 and `고른 컷 · 1컷`.
   That last section held `틀 (쪽의 %)`, the corners, mirror and upscale. The episode's
   attention note was visible under 실행.
6. Clicking `시트 새로 고침` showed the refresh review in 장면과 시트, with 고급 open. The column
   scrolled to its end because that section sits near the bottom.

Document and scroll widths matched at 1440 px. No page error occurred.

## Widths

At 1440 and 1920 px, choosing a panel from the 이 쪽 object list selected the 고른 것 tab.
Document and scroll widths matched at both sizes. At 900 px, below `lg`, the column's top was
below the bottom of the pages section and its overflow was `visible`. It stacked under the pages
and scrolled with the editor. Document and scroll widths were both 900 px.

## Screenshots

The inspected screenshots are committed under `comic-settings-two-tier/`:

| Before | After |
|---|---|
| `before-1440.png`, `before-1440-open.png` | `after-1440.png` |
| `before-1920.png`, `before-1920-open.png` | `after-1920.png` |
| | `after-opener-script-1440.png`, `after-opener-layout-1440.png`, `after-opener-stop-1440.png` |
| | `after-advanced-frame-1440.png`, `after-refresh-review-1440.png`, `after-900-stacked.png` |

The driver scripts remain under the ignored `artifacts/comic-settings-two-tier/` folder.

## Limits

- The pose strength, start, end, depth and line controls named in the spec no longer exist in
  the editor. The hybrid workflow retired them, so there was nothing to move.
- No control opens the episode's attention notes. They are read in 고급 › 실행.
- Run states were injected, not produced by a real run. A real run would have called script
  providers and the GPU.

## Review repair: tab changes after scrolling into 고급

Review found that switching tabs, or selecting an object, while the column was scrolled deep into
고급 left the new tab's controls above the visible part. Every tab change now goes through one
function: a click, the arrow keys, and a selection from the page, the object list, a stop's `보기`
or the refresh review's jump. If the tab's first control starts above what is visible, the
function scrolls the column back to it. The openers keep their own scroll to a tab or a 고급
section. Below `lg`, a selection made on the page leaves the editor where it is.

`frontend/tests/settings-column.test.mjs` serves a one-page fixture episode
(`frontend/tests/fixtures/episode-settings.json`) and mocks every API response. It states the rule
as a property: after scrolling the column to its end with 고급 open, each way of changing tabs
must leave the active tab's controls starting in view. The table has six ways: a click on each of
the three tabs, the arrow key, an object-list row, and a frame on the page canvas. Each case first
asserts that the column really starts deep in 고급. A second case checks the exception below `lg`.

Against the previous editor, the first case failed on its first row: a click on the 대본 tab left
the tab's controls hidden. With the repair, both cases pass.

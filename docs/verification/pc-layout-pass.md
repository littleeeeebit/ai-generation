# PC layout pass

Checked on 2026-11-06 against the task branch. The backend ran as `python -m studio.server
--port 8765` in the `ai-generation` conda environment, with `STUDIO_COMPILE=0` and
`STUDIO_DATA_DIR` set to the absolute scratch folder `artifacts/pc-layout-pass/app`. That folder
holds a copy of the agent-made 10-page episode, its pictures and two characters, plus synthetic
LoRA files. Vite served `frontend/` on 5173.

A visible Chrome window was driven over CDP with Playwright, using page input only. The window
was always maximized on a 1920 × 1080 screen. Narrower widths came from
`--force-device-scale-factor`: 1 gives 1920 px, 1.3328 gives 1440, 1.4975 gives 1280 and 1.95
gives 980. No viewport was emulated and the window was never resized.

The images are in `pc-layout-pass/`, named `before-<screen>-<width>.png` and
`after-<screen>-<width>.png`.

## What moved, and why

| Screen | What moved | Why |
| --- | --- | --- |
| gallery | The floating generate bar became a fixed 400 px panel at the right window edge. Its order is mode, engine, prompt, expansion, chips, ratios, knobs, then the 네거티브 / 얼굴 다듬기 / 터보 toggles, and 생성 sits in a footer under the job chips. The gallery fills the rest. | The bar covered the bottom third of the gallery, which is the content. The person asked for the panel on the right. |
| gallery-drawer | The detail drawer docks between the gallery and the panel instead of covering the gallery with a dimmed sheet. Its actions are now labelled groups of small buttons (다시 그리기 · 추출 · 영상) instead of a stack of equal full-width buttons. | The gallery stays visible and clickable while a picture is open, and each action can be found by its kind. |
| comics | The tabs stay fixed while the list scrolls. 레이어 묶음 가져오기 moved to the far right, away from 새 에피소드. An episode's 삭제 is a muted ghost button. | Creating an episode is the frequent action and stays top-left. Import and delete are rare. |
| comics-locations | The editor is a docked right panel with a two-column form from 1280 px, not a dimmed sheet. Card tags show in full. | No floating sheets, columns from 1280 px, nothing truncated. |
| comics-layouts, comics-poses | Only the fixed tab row changed; the grids were already full width. | The tab row is shared with the other tabs. |
| editor | The left column uses the full width from 1440 px instead of a centred 768 px column. The 남 / 여 기본 프롬프트 sit side by side as wrapping text, and the model-readiness card lost its two explanatory sentences. | Width in columns, and no explanatory sentences. |
| editor-cast | The slot cards sit two across. Candidates are one row of 2:3 thumbnails about 190 px tall, so seeds no longer wrap. Name and 후보 수 share one line, and the tag groups sit beside the chosen picture. | Comparing two leads side by side; the candidates were 170 px tall with seeds broken over two lines. |
| characters | 새 캐릭터 is first at the top-left. Card tags show in full instead of two clamped lines. | Frequent action first, nothing truncated. |
| characters-editor | The editor is a docked 720 px panel with a two-column form: name, tags and memo on the left; references and LoRAs on the right. The reference hint moved into the button's title. | No floating sheets, columns, no explanatory sentences. |
| loras | Training tags show in full. A disabled 쓰기 says why in a short phrase (H3 모드 전용), not a sentence. | Nothing truncated, no explanatory sentences. |
| models | Two columns of bordered cards from 1280 px, no 960 px cap. Each family lists loaded models first, then missing, then present. | Unloading is what people come here for; the width was unused. |
| settings | Two columns from 1280 px. Number inputs are 112 px. Secrets, paths, files, URLs and ports moved under a closed `설치할 때 한 번 · n` fold, and the restart bar is a short phrase. | Tuned settings come first; once-per-install ones stay out of the way. |

## Measurements

At 1280 px (`cols.mjs`), every screen had `scrollWidth − clientWidth = 0`. The largest grid
column counts were:

| Screen | Columns |
| --- | --- |
| characters | 5 |
| characters editor | 2 |
| LoRA | 4 |
| models | 2 |
| settings | 2, with the fold open too |
| gallery | 4 |

The widest number input was 112 px on Settings and on the gallery panel, and 96 px on Comics.

At 1280 px (`modes.mjs`), the generate panel stayed at x 880–1280, 399 px wide, in 텍스트→영상,
다시 그리기 and 움직이기. The grid kept x 16–849. The document never scrolled sideways, and
`← 텍스트→그림` brought back 텍스트→그림.

At 1440 and 1920 px, every one of the 13 screens had no horizontal page overflow and no page
errors.

At 980 px, stacked (`narrow-*-980.png`), every screen had no horizontal overflow:

- The generate panel stacks above the gallery.
- The drawer and the character editor cover the screen with ✕ and Esc.
- Cast cards are one column, with the tags still beside the picture.

## Review round 1: full-screen focus and late saves

`frontend/tests/side-panel.test.mjs` drives the production side panel, the Characters screen and
the Locations screen against synthetic API responses. It uses headless windows 980 and 1920 px
wide; headless Chrome ignores a device scale factor for page width.

- Below 1024 px, three cases are tested: a bare panel, the character editor and the location
  editor. In each, focus moves into the panel on open, and 12 Tab plus 12 Shift+Tab presses never
  leave it. Esc returns focus to the opener.
- At 1920 px the docked panel neither takes nor holds focus.
- The late-save case is tested for both characters and locations. A slow save of sheet A answers
  after sheet B has been opened and edited, and B's editor stays open with the unsaved edit. B's
  own save still closes it.

On the code before the fix, five of the six tests failed. The docked test passed there too, as it
should. In the running app at 979 px (visible Chrome, scale 1.95), Enter on the first gallery
tile opened its drawer. Fifteen Tab presses all stayed in the drawer, and Esc put focus back on
`그림 72 열기`.

## Review round 2: crossing the 1024 px breakpoint while open

`side-panel.test.mjs` now resizes the real headless window over CDP
(`Browser.setWindowBounds`) while a panel is open. It covers the bare panel, the character
editor and the location editor.

- Opened docked at 1920 px with focus put back on a background control, the window narrowed to
  980 px. Focus moved into the panel.
- Enter then reached nothing behind the panel: the open sheet stayed the same.
- Focus sent to a background control came back into the panel.
- Esc returned focus to the control that held it when the panel came to cover the screen.
- Opened full screen at 980 px and widened to 1920 px, Esc still returned focus to the opener.

On the previous `SidePanel.tsx`, the three narrowing cases failed and the other nine tests
passed. No live check was run for this case: a window resize mid-check would break the rule that
live checks run full screen.

## Tests

- `npx tsc -b`: no errors.
- `npm run lint`: exit 0; the warnings were already on main.
- `npm test`: 85 pass.
- `npm run test:browser`: 25 pass, including the 12 side-panel tests.

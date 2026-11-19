---
name: studio
colors:  # dark only; shadcn neutral tokens in frontend/src/index.css (.dark)
  background: '#0a0a0a'
  card: '#171717'
  foreground: '#fafafa'
  muted-foreground: '#a1a1a1'
  primary: '#e5e5e5'
  primary-foreground: '#171717'
  border: 'rgb(255 255 255 / 10%)'
  destructive: 'oklch(0.704 0.191 22.216)'
  progress-fill: 'primary at 25%'
  mask-overlay: 'oklch(0.65 0.26 330)'  # magenta, drawn at 50% over the image (user, 2026-09-25)
  mask-point-add: 'oklch(0.8 0.18 150)'  # SAM include, green
  mask-point-remove: 'oklch(0.7 0.2 25)'  # SAM exclude, red
typography:
  family: '"Geist Variable", sans-serif  # bundled via @fontsource, works offline'
  levels:
    title: { size: 16px, line: 24px, weight: 600 }
    body: { size: 14px, line: 20px, weight: 400 }
    control: { size: 14px, line: 20px, weight: 500 }
    label: { size: 12px, line: 16px, weight: 500 }
    note: { size: 12px, line: 16px, weight: 400 }
  numbers: tabular-nums
spacing:
  unit: 4px
  gutter: 16px
  bar-padding: 12px
  grid-gap: 8px
rounded:
  control: 6px
  surface: 10px
  thumb: 6px
layout-rules:  # every screen, PC window first (pc-layout-pass, 2026-11-06)
  sentences: 'no explanatory sentences in the UI; a how-to goes in a title attribute, an empty state or a disabled reason is one short phrase; the one exception is a settings row''s backend help, since an env name says nothing alone'
  one-control: 'one control per function, never two ways to the same action on one screen'
  defaults: 'no toggle whose only job is to switch a default on; the default is simply in effect'
  numbers: 'number inputs at most 112px wide, tabular-nums; never full width'
  truncation: 'nothing truncated or line-clamped: names, tags and statuses wrap (wrap-anywhere for file names)'
  columns: 'forms and cards in two or more columns from 1280px; one column stacked below 1024px'
  frequent-first: 'the most used action first, at the top-left of its screen'
  once-per-install: 'settings set once per install sit under a closed fold with their count'
  no-floating: 'no floating sheets or bars over content: side panels dock beside it from 1024px, and cover the screen below it with a close button and Esc'
  overflow: 'no horizontal page scroll at 1280px'
components:
  gallery-grid: { layout: 'square tiles, auto-fill columns of at least 200px', gap: 8px, crop: 'centre (object-cover); the drawer shows the whole' }
  generate-panel: { position: 'fixed column at the right window edge (user, 2026-11-06), 400px, full height under the header', scroll: 'fields scroll inside; job chips, errors and 생성 stay in a footer', order: 'mode · engine · source chips · prompt · expansion · character/LoRA/sketch chips · ratios · knobs · 네거티브 / 얼굴 다듬기 / 터보 toggles · 생성', narrow: 'stacked above the gallery below 1024px' }
  side-panel: { position: 'docked right column from 1024px, beside the content and never over it; full screen below 1024px', focus: 'docked: left where it was; full screen (on open, or when the window narrows under an open panel): modal, focus moves in, Tab stays inside, focus sent behind it comes back; on close at any width focus returns to the opener (or to what held it when the panel came to cover it)', close: 'x button and Esc', header: 'sticky title + one line of facts', saves: 'a late save answer closes only the editor that sent it' }
  detail-drawer: { side: 'right, docked between the gallery and the generate panel', width: 420px, actions: 'top row 이 설정 불러오기 · 참조로 쓰기 · 컨트롤로 쓰기; then labelled groups 다시 그리기 · 추출 · 영상 of sm buttons that wrap' }
  job-chip: { height: 28px }
  ratio-chip: { height: 28px, selected: primary fill }
  lora-chip: { height: 28px, strengths: inline number inputs }
  lora-card: { min-column: 240px, preview-aspect: '4:5' }
  expansion-box: { place: 'directly under the prompt box', rows: 3, resize: vertical, picker: 'one select under the box, max 256px, left-aligned' }
  mode-switch: { height: 28px, segment-height: 24px, selected: card fill on muted track, modes: 'text modes only: 텍스트→그림 · 텍스트→영상' }
  back-to-text: { variant: 'ghost sm', label: '← 텍스트→그림', place: 'first in the first row, in an image mode only' }
  source-chip: { height: 28px, thumb: 20px, clear: 'none: the way out is the back control' }
  upload-badge: { position: 'top-left 6px', fill: 'background at 80%' }
  mask-editor: { layout: full screen, toolbar: top, canvas: 'source resolution, fit to window' }
  animate-panel: { knob-row: 'wraps in the 400px panel, 112px fields', advanced: 'second row + negative prompt' }
  wan-lora-chip: { height: 28px, strengths: 'H and L, only for the experts a file exists for' }
  job-group: { chip-height: 28px, thumb: 20px, label: 'step #id ← #parent' }
  tag-search: { max-width: 720px, height: 36px, chips: '24px, excluded in destructive at 15%', suggestions: 'dictionary, by post count' }
  tag-chip: { height: 28px, label: 'tag + score', action: 'search for it' }
  settings-row: { grid: 'two columns from 1280px', stack: 'name above its control, control at most 560px, numbers 112px', fold: '설치할 때 한 번 · n: secrets, paths, files, URLs and ports', name: 'mono label, wraps (never truncated)', secret: 'write-only, shows set / not set', restart: 'a bar only while a change waits', help: 'Korean, served by the backend' }
  model-row: { card: 'bordered card, two columns from 1280px', order: 'loaded first (unloading is the frequent action), then missing, then present', status-dot: 'primary loaded, muted present, destructive missing', badge: 'Ollama' }
  character-card: { min-column: 200px, thumb: 'square, first reference', preview: 'all tags, wrapping', new: '새 캐릭터 first, top-left', editor: 'side-panel 480px, 720px with a two-column form from 1280px', counts: 'Anima n · Wan n · H3 n · n refs' }
  character-chip: { height: 28px, thumb: 20px, name-max: 160px, deleted: destructive, picker: '320px popover, search name and tags' }
  comic-editor: { columns: 'pages 160px · canvas 1fr · settings column 440px, stacked below 1024px', canvas: 'fit to column and window height less 120px', left-column: '768px centred below 1440px, full width from 1440px' }
  comic-cast-grid: { columns: 'slot cards two across from 1440px', head: 'name and 후보 수 (112px) on one line, then 후보 뽑기 · 삭제', candidates: 'one row, 128px wide 2:3 thumbs (about 190px tall), scrolls sideways past the row', chosen: 'picture beside its tag groups from 640px', baselines: '남 / 여 기본 프롬프트 side by side from 1440px, wrapping text' }
  comic-page-item: { thumb: '28 × 40px, the first panel''s art', label: 'n · left/right' }
  comic-stage-row: { height: 28px, fill: 'progress at primary 25%, as the job chip', cancel: 'x at the right end' }
  comic-toolbar: { position: 'sticky at the inspector top, background fill', buttons: '28px: Save, Export PNG, Undo, Redo', status: 'saved · rev n / unsaved' }
  comic-canvas-badge: { size: 'at least 72 × 20px, wider for two words, screen size at any zoom', fill: 'card at 90%', text: 'label, foreground', place: 'frame top-right, 8px in' }
  comic-object-list: { row-height: 28px, label: 'n · prompt or text, one line', state: 'label at the right end', add: '+ icon button per group' }
  comic-conflict: { border: destructive, diff: 'label, yours · theirs per field', actions: 'Keep mine (secondary) · Load theirs (ghost)' }
  comic-zoom: { steps: '100 150 200 300 400 %', buttons: '28px icons above the canvas, right-aligned' }
  comic-emotion-switch: { height: 28px, segment-height: 24px, selected: 'card fill on muted track, as mode-switch', words: 'Normal Shout Thought Whisper Narration' }
  comic-field: { height: 32px, radius: 10px, padding-x: 10px, label-gap: 6px, pairs: 'two columns in the 320px inspector', applies: 'inputs, native selects, colour inputs' }
  comic-generated-balloon: { place: 'line inspector, before dialogue', mode: '32px native select, Vector default', actions: '28px Generate / Retry / Draw interior / Use vector / Cancel', repair: 'raw artwork in a page preview, magenta polygon, page-percent keyboard coordinates', status: 'note level, wrapping, progress tabular' }
  comic-fit-status: { level: label, text: 'Fits at N px · balloon grown to fit / overflow sentence in destructive', place: 'under the line text, 16px always reserved' }
  comic-overflow-ring: { stroke: 'destructive, 2px at screen size', on: 'a balloon whose line fits at no size, unless selected' }
  location-card: { min-column: 200px, thumb: '4:3, first reference', preview: 'all tags, wrapping', editor: 'side-panel as the character editor', counts: 'Anima n · n refs' }
  comic-scene-list: { row-height: 28px, label: 'n · location (copy name first)', add: '+ icon button', place: 'left column, under Episode limits' }
  comic-sheet-list: { row-height: 28px, state: 'changed / deleted at the right end, label', action: 'Refresh sheets… (sm button, full width)' }
  comic-renders-with: { border: 'border, 6px radius, 8px padding', text: 'resolved prompt, note level, 4 lines', loras: 'name ×strength', error: 'destructive, disables Render' }
  comic-refresh-review: { place: 'inspector, replaces the selection', changes: 'kind name · tags or LoRAs changed / name only', affected: '28px jump buttons, Page n · panel n', actions: 'Refresh · N panels stale (primary) · Cancel (ghost)' }
  comic-view-switch: { place: 'left column under ← Comics', words: 'Pages · Script', look: 'as mode-switch' }
  comic-script-form: { width: '400px, stacked below 1024px', order: 'situation · pages · leads · locations · provider/model · Generate · stage row' }
  comic-location-toggle: { height: 28px, radius: 6px, on: 'primary border, foreground text, aria-pressed' }
  comic-beat-card: { radius: 10px, padding: 12px, fill: card, text: 'number (label) · summary (body) · hint · purpose (label) · cast (note)' }
  comic-beats-json: { font: 'mono 12px', rows: 24, actions: 'Save beats · Revert · status, above the text with their errors' }
  comic-stage-switch: { height: 28px, words: 'Beats · Page split · Panels, each with its status from 640px up', look: 'as mode-switch, one row, never wraps' }
  comic-panel-card: { radius: 10px, padding: 12px, fill: card, gap: '8px, 16px between pages', text: 'Panel n (body medium) · camera, scene, emphasis (label) · cast · tags (note)', edits: 'line text 32px with n/limit, sounds 32 × 112px' }
  comic-render-defaults: { place: 'left column, fieldset "Renders" under Episode limits', mode: 'Colour · Monochrome, 28px, full column width, as mode-switch', overrides: 'n panels keep their own mode (note)', expand: 'Expand prompts, sm button, secondary + aria-pressed when on, then provider and model selects at full width' }
  comic-panel-mode: { place: 'panel inspector, under the scene', field: 'comic-field select: As the episode (X) · Colour · Monochrome', label: 'Colour mode · this panel only, when overridden', badge: 'canvas badge and page list append mono / colour for an override' }
  comic-layout-filters: { look: 'mode-switch groups with a label above: Panels Any 1–8 · Largest panel Any Wide Square Tall · Reading order Any, Right to left, To review', segment-height: 24px }
  comic-layout-card: { radius: 10px, padding: 6px, thumb: 'B5, drawn from geometry: muted page, card frames, foreground stroke, reading order numbers in muted', text: 'description (note) · id, row, half, seen n× (label)', grid: 'min 136px in the Layouts tab, 3 columns in the inspector with the rows pattern only', blocked: 'disabled, reason in destructive note' }
  comic-layout-picker: { place: 'inspector, replacing the object list; the ▦ icon in the page group toggles it (secondary + aria-pressed while open)', page-line: 'Layout id · frames edited / not in the library, label, under the page group' }
  comic-balloons: { place: 'left column, fieldset "Balloons" under Renders', action: 'Place balloons, sm secondary, saves first; × cancels while detecting', status: 'label, wraps; destructive while a balloon collides or overflows' }
  comic-speakers: { place: 'panel inspector, fieldset "Speakers" last', rows: 'name (label, foreground) · anchored / proposed / no anchor (note) · 28px icons Confirm, Place (secondary + aria-pressed while placing), Remove', fields: 'X, Y % of the art in comic-field pairs', areas: 'Protected areas + · Area n with trash, X Y Width Height' }
  comic-placement: { place: 'line inspector, under Panel and Font', line: 'Placed automatically / Placed by hand + Reset placement (ghost sm)', flags: 'collision, overflow in destructive with role alert; unknown speaker, uncertain in foreground', why: 'details "Why here · cost n", note level, tabular' }
  comic-occupancy-overlay: { faces: 'mask-overlay fill at 35%, 2px stroke', bodies: 'mask-overlay dashed 6 4 at 70%', protected: 'ring dashed, draggable', anchors: 'mask-point-add dot 8px (hollow while proposed) with a card-fill name label', placing: 'hint under the canvas: Click where X is in the art. Cancel', identified: 'a face the tagger named gets a card-fill name label under it' }
  comic-staging: { place: 'scene inspector, under Time of day tags', row: 'Stands right → left (label); 28px outlined name chips laid right to left with ⇄ ghost icons between; ←/→ on a chip moves it', note: 'Set here / In speaking order… · Reset to speaking order (ghost sm, only while set)' }
  comic-mirror: { place: 'panel inspector, after Speakers, only with art', look: 'as the unifying pass: 48px thumb · note · Before|After (only with a current copy) · Mirror checkbox' }
---

# Studio design

## Purpose

```
Who:      the solo creator at this PC, prompting Anima with tags plus a sentence
To do:    turn a prompt into images and pick out the ones that worked
Success:  the new image lands at the top of the gallery, with its parameters one click away
```

The images are the content; everything else is chrome and should recede. That single sentence
decides most of what follows.

## Layout

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ studio  갤러리 만화 캐릭터 LoRA 모델 설정            준비됨 · RTX 3080   [개발자] │
├──────────────────────────────────┬──────────────────────┬────────────────────────────┤
│ [tag search …]                   │ 그림 #72          ✕ │ [텍스트→그림|텍스트→영상]   │
│                                  │ t2i.moss · 896 × 928 │ [Anima|MOSS Base|MOSS SFT] │
│  gallery grid, newest first,     │ ┌──────────────────┐ │ prompt: tags …             │
│  infinite scroll; fills all      │ │ image or video,  │ │ expansion: an idea …       │
│  the width the panels leave      │ │ whole            │ │ [DeepSeek ▾]               │
│                                  │ └──────────────────┘ │ [+ 캐릭터] [+ LoRA] [✎]     │
│  ▢ ▢ ▢ ▢ ▢                       │ [이 설정 불러오기]    │ 1:1 4:5 … 21:9 ⤮ ~1.0 MP   │
│  ▢ ▢ ▢ ▢ ▢                       │ 다시 그리기          │ knobs, 112px each, wrap    │
│                                  │  [다시][부분][얼굴]   │ [네거티브][얼굴 다듬기][터보]│
│                                  │ 추출 [포즈][깊이][선] │ ─────────────────────────  │
│                                  │ 영상 [움직이기] …     │ [#12 그림 ▓▓░ 60% ✕]       │
│                                  │ parameters, tags     │ [          생성          ] │
└──────────────────────────────────┴──────────────────────┴────────────────────────────┘
   gallery 1fr                        drawer 420px            generate panel 400px
                                      (only while open)       (always)
```

Below 1024px the generate panel stacks above the gallery and the page scrolls as one; the drawer
covers the screen with ✕ and Esc.

- The UI is Korean, written directly in the components (no string table): one reader, one
  language. Tags, model, sampler and file names stay as they are; so do backend error texts.
- The app opens in 텍스트→그림, and so does a reload: an image mode left in the session draft
  (an Inpaint, say) is not restored, because its source is a moment's choice in the drawer.
- Reading order: the prompt is where the hand goes, so it gets the widest field and first focus;
  numeric knobs sit on one line under it because they change rarely.
- Progressive disclosure: the negative prompt is collapsed (it has a good default). The knobs
  (steps, CFG, sampler, scheduler, shift, seed, batch) stay visible because they are small and
  read at a glance; they are drawn from the pipeline's request schema, so their order is the
  schema's and new fields appear without frontend work.
- Leftover whitespace (design pass step 5): with few images the gallery's empty area stays empty.
  An empty gallery says one short phrase.
- The generate panel is a fixed 400px column at the right window edge (user, 2026-11-06; it
  replaced a bar that floated over the grid's bottom third). The gallery, which is the content,
  is never covered. Its fields scroll inside the panel; the job chips and 생성 sit in a footer
  that never scrolls away.
- Job chips sit directly above 생성: they are the consequence of pressing it, so they appear
  where the eye already is. No chips when nothing is queued or running.
- The drawer docks between the gallery and the panel, narrowing the grid instead of covering it,
  and closes with Esc or the close button. The gallery keeps its scroll position.

## Layout rules: a PC window

Every screen is laid out for a maximized PC window first (1280–1920px) and stacks into one column
below 1024px. The rules are in the front matter under `layout-rules`; the screens they shape:

```
Comics list                                Characters / Locations
┌─────────────────────────────────────┐    ┌───────────────────────────┬────────────────────────┐
│ [에피소드|장소|레이아웃|포즈]          │    │ [+ 새 캐릭터]              │ 도윤                 ✕ │
│ [title][+ 새 에피소드]    [가져오기]  │    │ ▢ 도윤   ▢ 서아   ▢ …     │ 이름     │ 참고 그림 1/9 │
│ ┌─────────┐ ┌─────────┐ ┌─────────┐ │    │ tags wrap in full          │ 태그     │ ▢ ▢ [+]       │
│ │ title   │ │ title   │ │ title   │ │    │                            │ 메모     │ LoRA          │
│ │ n쪽 …  🗑│ │ …      🗑│ │ …      🗑│ │    │                            │ (two columns from 1280)│
│ └─────────┘ └─────────┘ └─────────┘ │    └───────────────────────────┴────────────────────────┘
└─────────────────────────────────────┘

Episode editor, cast (from 1440px)          Settings                   Models
┌─────────────────────┬─────────────────────┐  ┌──────────┬──────────┐  ┌──────────┬──────────┐
│ 남·이름 [도윤] 후보 [3] │ 여·이름 [서아] 후보 [3] │  │ name     │ name     │  │ ● loaded │ ● loaded │
│ [후보 뽑기] [삭제]      │ [후보 뽑기] [삭제]      │  │ [control]│ [ 112 ]  │  │ ● missing│ ○ present│
│ ▯ ▯ ▯  (one row)     │ ▯ ▯ ▯                │  ├──────────┴──────────┤  └──────────┴──────────┘
│ ▣ chosen │ 머리 …     │ ▣ chosen │ 머리 …     │  │ ▸ 설치할 때 한 번 · 9  │
│          │ 눈 · 옷 …  │          │ 눈 · 옷 …  │  └─────────────────────┘
└─────────────────────┴─────────────────────┘
```

- The delete on an episode card is a muted ghost 🗑 삭제 at its right end: it is rare and
  destructive, so it does not compete with opening the episode.
- Once-per-install settings are secrets, paths, files, URLs and ports. They sit under one closed
  fold so the tuned settings come first.
- Models list what is loaded first: freeing VRAM is the thing people come to this screen for.

## Typography

Five levels, one meaning each, measured in the browser (design pass step 3). Geist is bundled
with the app, so nothing is fetched at runtime inside Tauri.

| Level | Use | Never used for |
| --- | --- | --- |
| title 16/24 600 | Drawer heading, app name | Values |
| body 14/20 400 | Prompt text, input and select values, parameter values | Labels |
| control 14/20 500 | Button labels | Content |
| label 12/16 500, muted colour | Field labels, parameter keys, chip text, status line | Content the user typed |
| note 12/16 400 | Empty states, reasons, secondary content shown small (a resolved prompt) | Labels, controls |

The note level was in use (empty picker lists, "No images yet.", an LLM's not-ready reason)
before it was written down; comic phase 4 recorded it rather than adding a fifth size.

Numbers (steps, cfg, seed, progress) use `tabular-nums` so they do not jitter while updating.

Phase 2 adds no level (measured: the gallery and LoRA views together use exactly these four).
A LoRA's name on its card and in the drawer is content, so body; ratio chips, LoRA chips, tag
suggestions, the family badge, rank/alpha and training tags are labels; "Use" and "Set as
preview" are controls (shadcn's `sm` button is 12.8px, so it gets `text-sm`).

## Grid

Equal squares: `grid-template-columns: repeat(auto-fill, minmax(200px, 1fr))` with an 8px gap,
each tile `aspect-square` with its image or video poster centre-cropped (`object-cover`). Rows
align at every window width and a wide or tall image never pushes its row out; the whole
composition is one click away in the drawer, which shows the image or plays the video uncropped.
This replaces phase 2's justified rows, whose heights and tile edges shifted with the images
in them. Reading order
stays newest first, left to right, and infinite scroll still appends. Virtualisation waits
until it is measured to be needed.

## Generate bar, phase 2

```
│ prompt ...                                                     │
│ [yuni  M 1  TE 1 ✕] [seven  M 0.8 TE 1 ✕] [+ LoRA]             │
│ + ayatsuno yuni  + looking at viewer  + unicorn girl …         │
│ 1:1 4:5 5:4 3:4 4:3 2:3 3:2 9:16 16:9 21:9 [W:H] ⤮ Random ~1.0 MP │
│ megapixels steps cfg sampler scheduler shift seed batch  [Gen] │
```

- LoRA chips sit above the ratio row: a LoRA is chosen together with the prompt, and its tag
  suggestions (trigger words first, then training tags) append to the prompt on click. Tags
  already in the prompt are not suggested again.
- Ratios are chips, not a select: one click picks; "Random" turns the chips into a multi-select
  pool the backend draws from per image. The budget reads "~1.0 MP", never a computed size — the
  size math is the backend's, and the actual size is on every artifact.
- `megapixels` is an ordinary schema knob (step 0.05).

## Generate bar: prompt and expansion boxes

```
│ 1girl, red umbrella, …                       (프롬프트: tags, locked)  │
│ 확장할 아이디어, 어떤 언어로든 (선택): …          [DeepSeek ▾]        │
│                                    DEEPSEEK_API_KEY 없음: 설정에서 입력 │
│ …chips, ratio row, knobs…                     네거티브 ▸  [생성]      │
```

(Phase 3 had an "Expand" toggle beside Negative that showed the idea box and two selects. The
second box now says the same thing by holding text, so the toggle is gone.)

- Two boxes, always shown: the prompt box takes tags, and the expansion box directly under it
  takes an idea in any language. Text in the expansion box is what turns expansion on; there is
  no switch. The order matches how the prompt is assembled: the prompt box's tags go first,
  locked, then what the LLM writes from the idea. With an idea present the prompt's placeholder
  reads "고정 태그 (선택)".
- Request: an empty expansion box sends no `expand`; a filled one sends `expand: {idea,
  provider, model}` with the prompt box as `prompt` (the locked tags, empty allowed). A schema
  without `expand` (MOSS) never gets one. Generate needs either box to hold text.
- The provider and its model are one select at the end of the expansion row (`확장 모델`), its
  trigger naming the provider and, when not the default, the model. Each provider is a group
  headed by what leaves the machine ("아이디어를 Google로 보냄"); its first item is its default
  model, then the others. A provider that is not ready is disabled with its reason, and the
  reason also shows in destructive text under the select while it is chosen (the backend's
  three reasons are rendered in Korean). The list is re-read each time it opens, so starting
  Ollama needs no reload. When the bar is narrow the select wraps under the box, right-aligned.
- Animate and 텍스트→영상's video part have the same expansion box under the motion prompt.

Detail drawer: "확장한 아이디어" follows the load button: the idea (body), its English
translation (body, muted) when one ran, `provider · model · 변형 n` (label), fixed and
repaired tags as `from → to`, dropped tags with their reason and rare tags with their post
count, each introduced by a label. "다시 확장" puts the locked tags and the idea back into the
bar. The parameter list leaves out `origin` and `expand`, because a stored image always has
`expand: null` and its prompt is already the assembled one, and an upload's `filename` and
`kind`, which the header already shows.

## Generate bar: text modes and image modes

```
text mode   │ [텍스트→그림|텍스트→영상]  [Anima|MOSS Base|MOSS SFT]            │
image mode  │ [← 텍스트→그림]  부분 다시 그리기  [▣ #276]  [✎ 마스크 그리기]       │
```

- The mode row holds only the two modes that start from text. The four that start from an image
  (다시 그리기, 부분 다시 그리기, 얼굴 다듬기, 움직이기) are entered only by the drawer's
  buttons of the same names, since they can do nothing without one.
- In an image mode the first row reads: one ghost button back to 텍스트→그림, the mode's name
  (label), then the source chip (`#id`, or `첫 프레임 #id` in 움직이기) without a clear button.
  Leaving is the back button; another source is another image's drawer button.
- The bar's chips (characters, LoRAs, controls and the sketch button) share one wrapping row.
- When a model the mode needs is missing, Generate is disabled and a link beside it reads
  "{model} 없음: 모델 화면".
- The bar and its job chips fill a column from the header's bottom edge to the window's, and
  the bar scrolls inside it: at 400px wide the old height cap (window less 7rem) let the bar
  cover the header's status line.

## LoRA screen

"Gallery / LoRAs" in the header switch the main area (view state, no router). Cards in a grid
(min 240px): preview (pinned image, else the newest image that used the LoRA, else a
placeholder), name, a badge (`2.9B`, `기본 → 변환`, `Wan · 높은/낮은 노이즈` or `H3`), rank/alpha,
TE, a favourite star, a trigger-word field (saved on blur or Enter) and the top training tags.
"쓰기" adds a chip and returns to the gallery; when the bar's mode cannot take the file, the reason
shows above the disabled button. Files that cannot be used (SDXL, unsupported variants; Wan until phase
8) sit in a collapsed section, dimmed, each with its reason. The detail drawer lists an image's LoRAs with
"Set as preview".

## Phase 5: redrawing an image

```
Who:      the solo creator at this PC, holding an image (generated or their own)
To do:    redraw it whole (i2i) or repaint one area (inpaint)
Success:  the redrawn image lands at the top of the gallery, its drawer saying "from #id"
```

Generate bar, first row (as built in phase 5; the mode row and the source chip are now as in
"Generate bar: text modes and image modes"):

```
│ [Text|Image|Inpaint]  [▣ from #41 ✕]  [▣ mask #42 ✕ | ✎ Draw mask]  │
│ prompt ...                                                          │
│ …knobs: megapixels strength (lllite strength grow feather) steps …  │
```

- The mode switch comes first because it decides what the prompt box does. It is a segmented
  control (radiogroup), not tabs: the bar stays one form and only its fields change. Switching
  keeps what every Anima pipeline means the same way (prompt, LoRAs, sampling, seed, source)
  and resets the rest to the new pipeline's defaults.
- Source and mask are chips with a 20px thumbnail, never number fields. With no source the row
  says where one comes from (the drawer), and Generate stays disabled until source (and mask)
  are set. The mask chip reopens the editor.
- The knobs are still the schema's: i2i and inpaint put their own fields (megapixels, strength,
  LLLite strength, grow, feather) first, right after the prompts. Megapixels left blank reads
  "source": the source's own size.

Gallery: drop a file anywhere on it or paste one; a dashed outline shows the drop target and a
label line above the grid says "Uploading n…" or the refusal. Uploads carry an "upload" badge
(label level) on their tile. The tagger's prompt fills the bar only when the bar's prompt is
empty.

Detail drawer: "Made from" lists the parents as chips (`from #id`, `mask #id`) that open that
artifact in the drawer, so a chain is walked by clicking. Below the copy button (hidden for
uploads, which have no parameters) sit two secondary buttons, "Redraw (i2i)" and "Inpaint";
Inpaint opens the mask editor straight away, since a mask is what it needs next.

Mask editor: full screen over everything, one toolbar on top. Brush / Eraser / Select object
(SAM) is a segmented control like the mode switch; then brush size (a slider, `[` `]`), Undo,
Invert, Clear; Cancel and "Use mask" at the right end. The image fits the window; the mask is
painted on a canvas at the source's resolution and shown at 50% in `mask-overlay`. In SAM mode
a click adds a point that includes, Alt-click one that excludes, drawn as dots in
`mask-point-add` / `mask-point-remove`; each click re-runs SAM with all points and replaces the
SAM layer. The mask sent is the union of the painted and SAM layers. No new type level: the
editor's heading is title, tool labels are control, hints and status are label (measured: the
bar, drawer and editor each use exactly the four levels).

Measured in the browser (design pass step 2): no same-role padding or gap disagrees, and at
400px wide the bar in inpaint mode wraps without a horizontal scrollbar. Leftover whitespace:
beside a portrait or square image the editor has empty side margins on a wide screen. Nothing
belongs there; the toolbar already holds every control, so they stay empty.

## Phase 6: controls and faces

```
Who:      the solo creator, with a picture whose pose, depth or lines they want to reuse
To do:    steer a generation with it; sharpen small faces in a result
Success:  the new image follows the map, and its drawer lists the maps among "Made from"
```

Generate bar, under the LoRA chips:

```
│ [▣ Pose  S 1.5 from 0 to 1 ✕] [▣ Depth …] [⟳ Extracting depth…] [✎ Sketch] │
│ … knobs …   Negative  Expand  Faces                       [Generate]        │
```

- A control is a chip like a LoRA: a 20px thumbnail of the map, the type (Pose, Depth, Lines),
  then strength and the schedule window as small number fields. At most three; the dashed
  "Sketch" chip is the only way to add one from the bar, since pose and depth need an image and
  come from its drawer. The thumbnail of a pose or a sketch is a button that opens its editor.
- An extraction runs while the drawer is already closed; its progress and its error sit in the
  chip row, where the result will appear.
- "Faces" (얼굴 다듬기) is a switch beside Negative, on t2i and i2i: each image gets a second one with its faces
  redrawn. The fourth mode, "Faces", is the same step on an existing image: the drawer's
  "Detail faces" fills it with the image's own prompt, LoRAs and seed, and a face prompt field
  appears under the prompt. A blank prompt is allowed there (the backend tags the image).

Detail drawer: the action grid grows to six secondary buttons (Redraw, Inpaint, Detail faces,
Extract pose, Extract depth, Extract lines). A control map opened from "Made from" is titled
"Control map" and offers only "Use as control". Parents name their role: `pose #id`, `mask #id`.

Pose editor: full screen like the mask editor; the source at 60% under an SVG of the pose in
DWPose's own limb colours. Body joints are the only handles; face and hand points follow the
nose and wrists. Reset and "Save pose"; saving has the backend redraw the map, so the editor
never has to match DWPose's drawing. (Comic phase 15: the extractor is RTMW, and the editor
gains the joint list and opens by itself after Extract pose.)

Sketch: the mask editor in a second mode: white paper, black ink, brush and eraser only, the
source (when there is one) at 25% to trace over, not saved. Without a source the paper is the
size t2i will make.

## Phase 8: video

```
Who:      the solo creator, holding a still they like, or only a prompt
To do:    make it move (i2v), or go from a prompt straight to a clip (t2v)
Success:  the clip lands at the top of the gallery, its held version beside it, and the drawer
          walks the chain from prompt to image to clip
```

Generate bar, two more modes: `[Text|Image|Inpaint|Faces|Animate|Text to video]` (as built in
phase 8; the mode row now holds only 텍스트→그림 and 텍스트→영상, Animate is entered from the
drawer, the last-frame hint is gone and the expansion box replaced the Expand toggle).

```
Animate
│ [first #41 ✕]  [last #43 ✕ | Last frame (optional): "Use as last frame" in an image's drawer] │
│ what moves …  (Expand on: kept before what the LLM writes; the idea box and selects below)   │
│ [synthetic-motion_high/low  H 1  L 1 ✕] [+ LoRA]                                             │
│ megapixels frames fps hold seed    ✦ Expand  ⚙ Advanced                        [Generate]   │
│ (Advanced) steps cfg cfg-high sampler scheduler shift boundary motion-amplitude              │
│ (Advanced) negative prompt                                                                   │
Text to video
│ …the Text mode's fields, batch aside…            Negative  Expand  Faces  ⤢ Upscale ×2     │
│ ── Video ──                                                                                  │
│ …the Animate form, without the frame chips…                                   [Generate]   │
```

- Animate is a mode like Faces: the drawer's "Animate" sets the first frame and switches the bar.
  The last frame is picked the same way ("Use as last frame", enabled only while Animate has a
  first frame), so every image the bar names comes from the gallery by one route.
- The Animate form and the Anima form are two states in the app, not one: `cfg`, `loras`,
  `prompt` and the negative mean different things to Wan, so nothing is carried across, and
  switching back finds each form as it was left. Text to video's video part *is* the Animate
  form, so a motion written in one is there in the other.
- Advanced holds what is right for nearly every clip: the distilled model's 4-step sampling, the
  motion tuning from the A/B, and Wan's own negative prompt. That keeps the everyday row
  (megapixels, frames, fps, hold, seed) on one line at 960px (measured; with the negative's
  toggle outside it Generate wrapped). Frames step by 4 from 17, so the field only offers 4n + 1.
- Wan LoRA chips: a pair (`x_high` + `x_low`) is one chip named `x_high/low`, with an H and an L
  strength; a file for one expert has only its own; a file for both has both. The picker lists a
  pair once, badged `pair`, `high only`, `low only` or `both`. The Anima picker lists only Anima
  files. On the LoRA screen a Wan card is badged `Wan · 높은 노이즈` / `Wan · 낮은 노이즈`, and the
  card says above "쓰기" why it is disabled when the bar's mode cannot take that family.
- "Upscale ×2" is a switch beside Faces, as Faces is: a second result, the first kept.
- Animate has no ratio picker (user, 2026-09-26): the clip is the first frame's own ratio, the
  image shrunk to the megapixel budget. Text to video's ratio chips are the image's; the clip
  follows the image.
- The bar is capped at the window's height less the job chips and scrolls inside: Text to video
  is ~720px tall, and in a 467px window its top (the prompt) was above the window, unreachable.

Detail drawer: an image gets "Animate" and "Use as last frame" as the first pair of the action
grid (eight buttons, even again). A video gets "Hold frames" with its mode (on twos, on threes,
auto), built like the upscale row, and "Copy parameters" when it came from Animate. "Made from"
names a clip's parents `first #id` and `last #id`. A job with more than one artifact (a t2v
recipe, or a clip and its held child) lists them all under "Job #n", in the order they were
made, each as `step #id ← #parent`, the open one marked; a click opens that step. The
"Expanded from" block shows a video's origin without variant and tag fixes, which it does not
have.

Measured in the browser (design pass step 2): same-role toggles all 28px with a 4px gap; the
mode switch's segments 24px at 400px wide once each label stays on one line (it wrapped "Text to
video" into two lines before); at 400px neither video mode scrolls sideways. Typography (step 3):
no new level; the "Video" section heading is label, like every other section heading in the
bar. Colour (step 4): no new hue; the user's monochrome holds, since a clip is content exactly
as an image is. Leftover whitespace (step 5): with Text to video the bar is tall, and the gallery
above it has nothing to put beside it; it stays empty.

## Phase 11: characters

```
Who:      the solo creator, with an image of a character they want to see again
To do:    save that character once and put them into any image or clip with one chip
Success:  the new result shows the same look, and its drawer names the character under "Characters"
```

Header: `Gallery · Characters · LoRAs · Models · Settings`. The header and its nav wrap (they ran
past 400px once a fifth view joined).

Characters screen:

```
│                                                                           [+ 새 캐릭터] │
│ ┌────────┐ ┌────────┐                                                                   │
│ │ first  │ │   ☺    │   cards, min 200px, first reference as a square thumbnail          │
│ │ ref    │ │        │                                                                   │
│ Yuki     │ Aoi      │   name (body)                                                     │
│ red scarf, blue eyes…   tags, two lines (label)                                         │
│ Anima LoRA 1 · 참고 그림 2    counts above zero only; then the first warning, wrapped    │
```

- A card opens the editor in a right sheet, 480px (an Anima chip with its two strengths is ~370px
  wide): name, tags (textarea), references
  (thumbnails numbered in order; drag or ArrowLeft/ArrowRight to reorder, ✕ to remove, "+" picks
  from the newest 48 gallery images), then the LoRA chips per family (Anima, Wan, H3 — the bar's
  own chips; an Anima LoRA's tag suggestions go into the sheet's tags), a note, and 저장 / 삭제.
  An edit takes effect when a job starts, so it reaches every waiting job and never a finished
  result; the screen carries no sentence saying so.
- Warnings (a LoRA file removed, a reference deleted) show on the card and in the editor; the
  sheet still loads.

Generate bar and animate panel: character chips sit first in the chip rows, before the LoRAs,
because a character brings LoRAs with them. A chip is a 20px reference thumbnail and the name; a
deleted character's chip turns destructive. "+ Character" opens a searchable list (name and
tags). With a character on, the prompt may be blank; its placeholder says the prompt holds tags
before the characters' own. H3 Ref2VA's Generate needs references or a character. Text to video
carries the image's chips to the clip, so they are shown once, on the image part.

Detail drawer: "Make character" (a full-width ghost button under the action grid, secondary
while open) unfolds a small form in place: name, the tags the tagger's appearance filter kept
(editable), the image's Anima LoRAs as checkboxes, "Save character". The image becomes the first
reference. A result made with characters lists them under "Characters" (chips like the bar's),
above LoRAs; `characters` and `cast` stay out of the parameter list.

Measured in the browser (design pass step 2): no same-role padding or gap disagrees; at 400px the
Gallery with chips, the Characters grid and the editor stay inside the width (the editor sheet is
shadcn's `w-3/4` capped at 384px, so 300px there). Every button fired (reference picker, reorder by
key and drag, save while a job was queued). Typography (step 3): no new level — the name is body,
the tag preview and counts are label like the LoRA card's training tags, the editor heading is
title; the editor alone uses exactly the four. Colour (step 4): no new hue; a character's thumbnail
is content, as an image is. Leftover whitespace (step 5): with one or two characters the grid is
mostly empty; nothing belongs there, it stays empty.

## Comic phase 1: a manual episode

```
Who:      the solo creator at this PC, with a scene in mind for a short episode
To do:    lay out a manual episode page by page: prompt and render a panel, letter one line and one SFX, export
Success:  the exported page PNG shows the art, the Korean line and the SFX exactly as the canvas did
```

Header: `Gallery · Comics · Characters · LoRAs · Models · Settings` (Comics beside Gallery: the
episode's images live here, never in the gallery).

```
│ Title [A new episode]  Pages (1–16) [4]  [+ New episode]                                  │
│ [Café scratch episode / 4 pages · date] [삭제]   cards, min 200px                         │
Editor
│ ← Comics      ┌──────────── page canvas ────────────┐   [Save] [Export PNG]  saved · rev 5  │
│ [title]       │ the backend's SVG of the draft page │   note line (always reserved)        │
│ Pages, read   │ as one image; a click on a panel,   │   Panel prompt  [textarea]           │
│ right to left │ bubble or SFX selects it and        │   [Render] [Image file]              │
│ ▣ 1 · left    │ focuses its field                   │   [Rendering 45%              ✕]     │
│ ▣ 2 · right   │                                     │   Line (Enter breaks the line) 19/40 │
│ …             └─────────────────────────────────────┘   Sound effect · Size · Rotation     │
```

- Each episode card has a separate `삭제` control. Its confirmation names the episode title and
  warns that deletion cannot be undone; cancelling sends no request. Confirming calls
  `DELETE /comics/{id}` and removes the card without a reload after success. While that request
  is pending its delete control is disabled. A `409` response keeps the card and displays the
  backend's Korean refusal below its delete control. The backend refuses deletion while any
  stage run, run-to-end orchestration or export has status `running`; the list mirrors that gate.
  A panel mirror or image-import request also blocks deletion before its first wait and until it
  finishes or fails, including the interval before any run record exists. Overlapping requests
  each keep that protection until they end; unrelated episodes remain deletable.
  Deletion removes the episode and its exports. Images its jobs made remain hidden from the
  gallery; cleaning them up is outside phase 1. There is no undo and deletion never cancels a run.
- The canvas is the backend's canonical SVG (the export's source), so what it shows is what the
  PNG will be; the inspector's fields are the keyboard path to everything the canvas selects.
- Render and Image file save a dirty draft first: the backend renders what is stored. A render or
  import that lands while the draft is dirty joins it (only server-owned fields changed); an edit
  from another window instead shows "changed elsewhere" with Reload, never a silent overwrite.
- The note line under the buttons keeps its 16px even when empty: a note coming or going moved
  the Render button under the pointer in the live run.
- Phase 1 has one panel, one line and one SFX per page; controls for layouts, candidates and
  lettering styles arrive with their phases, not as disabled placeholders.

Measured in the browser (design pass step 2): same-role field labels all have a 6px gap (the SFX
number labels had 4px; fixed); at 400px the editor stacks, the page list wraps and nothing scrolls
sideways (canvas 353px). Every button fired: New episode, the page list, Render, Cancel (job
cancelled at 13 %), Image file (a synthetic PNG became the panel's art), Save, Export PNG, the
canvas selection and ← Comics. Typography (step 3): no new level; the episode title on a card is
body, counts and field labels are label, buttons are control; the lettering on the canvas is
content. Colour (step 4): no new hue; the page art is content, as an image is. Leftover
whitespace (step 5): on a wide screen the canvas column has empty sides; nothing belongs there.

## Comic phase 2: page editing and stage state

```
Who:      the same creator, now with several panels on a page and renders that take a minute
To do:    arrange panels, lines and sounds on the page, and render, rerun and accept panels
Success:  every panel shows whether its art is current, and no edit is lost to a late render or another window
```

```
│ ← Comics   [−] 100% [+] [⤢]                    │ [Save] [Export PNG] ↶ ↷  saved · rev 22 │
│ [title]   ┌───────── page canvas ─────────┐    │ (conflict box, only on a 409)            │
│ Pages     │ ┌──────────────────[accepted]┐│    │ Panels, in reading order            [+]  │
│ ▣ 1 · left│ │ panel 1          (balloon) ││    │   1 · 1girl, short brown… accepted       │
│ ▣ 2 · rt  │ └────────────────────────────┘│    │   2 · 1boy, barista, …    failed         │
│ + ↑ ↓ 🗑  │ ┌────────────────────[failed]┐│    │ Lines [+]   Sounds [+]                   │
│           │ │ panel 2                    ││    │ Panel 2 prompt [textarea]                │
│           │ └────────────────────────────┘│    │ [Render again] [Image file] [Accept]     │
│           └───────────────────────────────┘    │ stage row / error · thumbnails · order   │
│                                                │ Frame % · Crop fit/focus · Delete panel  │
```

- The object list is the keyboard path: Enter on a row selects it on the canvas; the canvas
  (a focusable `application`) moves the selection with the arrows, Shift for ten times as far,
  and Escape clears it. Ctrl+Z / Ctrl+Shift+Z undo outside text fields.
- A stage badge sits on each frame's top-right corner at screen size, whatever the zoom; the same
  word stands at the right end of the panel's row in the object list. Words: rendering,
  cancelling, to review, accepted, stale, failed, cancelled; a failed or cancelled rerun over an
  image the frame has outgrown adds "· stale". Badges read the draft (the preview's hashes), so an
  unsaved edit shows what it makes stale before Save.
- Accept is the last button in its row, so its disappearing after a click moves nothing under
  the pointer (the live run showed the shift when it stood before Image file).
- The toolbar is sticky: with a long inspector, Save and Undo stay one click away.
- Delete panel takes empty lines past three per remaining panel with it; when written lines are
  still too many it is disabled, with a label-level note under it saying how many to delete
  first (user, 2026-09-27: never drop written dialogue silently).
- A 409 never discards the draft: the box lists each differing field with yours and theirs;
  Load theirs keeps the draft behind a "Restore it" line.

Measured in the browser (design pass step 2): same-role elements agree on padding, height and
radius; Undo and Redo were 32px beside 28px buttons (fixed to 28px). At 400px (a same-origin
iframe; the window would not resize) the editor stacks, the page list wraps, the toolbar stays
sticky and nothing scrolls sideways. Every button fired: page add/move/delete, zoom in/out/fit,
the three + buttons, Render / Render again, Accept, Cancel, Save, Export PNG, Undo, Redo,
Earlier/Later, the crop toggle, tail, delete panel/line, Keep mine, Load theirs, Restore it.
Typography (step 3): no new level; three in use, control 14/500, body 14/400 for entered values,
label 12/500 (muted, foreground when selected, destructive for an error). Colour (step 4, chosen
by the user 2026-09-27): graphite only. Badges are card at 90% with foreground text (17:1), the
word carries the state, and the failed run's error line is the one destructive text. Rejected:
destructive red on failed, cancelled and stale badges (6.9:1 with dark text; trouble jumps out,
but a hue sits on the art) and a hue per state (amber stale 11:1, red failed; recognisable
without reading, but two hues over the art, and amber melts into warm, sunlit panels).
Leftover whitespace (step 5): as phase 1.

## Comic phase 3: lettering

```
Who:      the same creator, lettering a page in Korean
To do:    write each panel's lines with an emotion, place their balloons and the sound effects
Success:  every line reads in its balloon, and one that cannot fit is flagged before it ships
```

```
│ Episode limits      │  canvas: balloons per     │ Lines, by panel                 [+]  │
│ Characters per line │  emotion, drawn by the    │   1.1 · 어서 오세요! …                │
│ [40]                │  backend; a red ring on   │   1.2 · 잠깐! 거기 서!        shout   │
│ Lines per panel [3] │  a line that fits at no   │   2.1 · 조용히 해, …        whisper   │
│                     │  size                     │ Line (Enter breaks the line)  20/40  │
│                     │                           │ [textarea]                           │
│                     │                           │ Fits at 38 px · balloon grown to fit │
│                     │                           │ [Normal|Shout|Thought|Whisper|Narr.] │
│                     │                           │ Panel [▾]        Font [▾ (emotion)]  │
│                     │                           │ X · Y · Width · Height · Rotation    │
│                     │                           │ ☐ Tail   ↺ Reset style   🗑 Delete   │
```

- Lines belong to panels, so the list groups them as `panel.line`; the + adds to the selected
  panel (or the first with room) and its label says which, or that every panel is full.
- The fit status is always in the layout, like the toolbar note: a line going from fitting to
  overflowing never moves the emotion buttons under the pointer.
- The font select's first option is the emotion's own font, labelled `<font> (emotion)`, so the
  default is visible without a separate "reset" state; Reset style returns to it.
- Limits are episode settings, checked on save with the page, panel and line in the message; the
  counter under the textarea turns destructive past the limit while typing, nothing else blocks.

Measured in the browser (design pass step 2): native selects and colour inputs had a 6px radius
and 8px padding beside 10px/10px inputs in the same rows; aligned to the input (10px, 10px, input
border). All fields 32px high, 6px from their labels; emotion segments 24px on a 28px track, as
the Fit switch. At 400px (a same-origin iframe) the editor stacks, the inspector's two-column
rows hold (149px fields at 1702-wide pages), nothing scrolls sideways (canvas 353px). Every new
control fired: the five emotions, Panel (moved a line), Font, box and rotation fields, the tail,
Reset style, Delete line, the SFX text, font, size, rotation, both colours, outline, Behind the
balloons, the per-panel +, and canvas drag, resize and rotate of balloons and SFX. Typography
(step 3): no new level; the lettering is content. Colour (step 4): one hue added on the canvas,
destructive for the overflow ring only: it marks an error that blocks export, as the failed run's
error line does in the inspector, and a 2px stroke does not tint the art. Leftover whitespace
(step 5): as phase 1.

## Comic phase 4: locations and scenes

```
Who:      the same creator, setting several panels in one place with the same cast
To do:    keep a location and its characters looking the same from panel to panel
Success:  each panel shows the tags and LoRAs it will render with, and a sheet edit reaches
          old panels only through a refresh that names them
```

Comics header: `Episodes · Locations`, a mode-switch. Locations mirrors Characters:

```
│ A scene set at a location renders with its tags and LoRAs. …        [+ New location] │
│ ┌──────────┐ ┌──────────┐   cards, min 200px, first reference 4:3 (a place is wide)  │
│ │ first ref│ │    ⌖     │                                                          │
│ Scratch café  Scratch park   name (body)                                            │
│ cafe, indoors, wooden …      tags, two lines (label)                                │
│ Anima 1 · 1 ref              missing: a removed LoRA or deleted reference           │
```

The editor is the character sheet's without the Wan and H3 rows: name, tags, references (for
the creator only; the label says so), Anima LoRAs, note, Save / Delete. Its help sentence says
when an edit takes effect: an episode keeps a copy, and an edit reaches it only through Refresh.

Episode editor:

```
│ Episode limits         │ canvas │ Scene (selected in Scenes)          │
│ Scenes            [+]  │        │ Location [▾ Scratch café]           │
│   1 · Scratch café     │        │ [ref thumbs] the render gets: cafe… │
│ Sheets, as the episode │        │ Lighting [window light]  Time [..]  │
│ keeps them             │        │ 2 panels · Delete scene             │
│   Scratch Aoi  changed │        ├─────────────────────────────────────┤
│   Scratch café deleted │        │ Panel: Scene [▾]  Leads [chips] [+] │
│ [Refresh sheets…]      │        │ ┌ Renders with ───────────────────┐ │
│                        │        │ │ prompt, leads, location, light… │ │
│                        │        │ │ aoi_style ×1 · cafe_light ×1    │ │
│                        │        │ └─────────────────────────────────┘ │
```

- Scenes and sheets sit in the left column with Episode limits: they belong to the episode, not
  to a page. A scene row is labelled with its location's copy name, so a deleted or renamed
  sheet never shows a different place; a gone location is an option of its own, "A deleted
  location (#id)".
- "Renders with" is always shown for a panel with art to make: what the backend resolved, in
  layer order, and the LoRAs with strengths. A resolve error (an unbound sheet, more than 8 LoRAs)
  takes its place in destructive and disables Render, so a bad request is visible before it runs.
- Refresh is two steps. "Refresh sheets…" saves, then opens the review in the inspector: each
  changed sheet (`tags or LoRAs changed` or `name only`), each warning, and the panels that will
  go stale as jump buttons; "Refresh · N panels stale" applies. Nothing refreshes on open.

Measured in the browser (design pass step 2): scene and panel rows 28px at 6px radius and 12/500,
as the object list; the + buttons 28px at 10px; fields 32px at 10px radius; every new field has a
label. At 400px (a same-origin iframe) the Locations grid, its editor sheet (300px, as the
character sheet), the episode editor, the scene and panel inspectors and the refresh review all
stay inside the width (`scrollWidth` 400). Every new control fired: New location, card → editor,
Save, Delete, the Scenes +, scene select, Location, Lighting, Time, Delete scene, panel Scene,
Leads, Refresh sheets…, the jump buttons, Refresh, Cancel. Typography (step 3): the note level
(12/400), already in use, is written down; nothing else is new. Colour (step 4): no new hue; the
sheet states are words in the label level, and only a resolve error is destructive. Leftover
whitespace (step 5): with one location the grid is mostly empty; it stays empty.

## Comic phase 5: script beats

```
Who:      the solo creator with a situation in mind and character sheets already made
To do:    turn a situation into story beats, fix them, and accept them
Success:  the beat list reads "accepted", ready for the page split
```

```
│ ← Comics       │ Situation                 80/2000 │ [List|JSON] To review: …         [Accept] │
│ [Pages|Script] │ [textarea]                        │ ┌ 1  summary (body)                    ┐ │
│ title          │ Pages (1–16) [4]                  │ │    scene hint · purpose (label)       │ │
│                │ Leads (up to 8) [chips] [+]       │ │    Scratch Sua · Scratch Minho (note) │ │
│                │ Locations [toggle] [toggle]       │ └───────────────────────────────────────┘ │
│                │ [Gemini (sends … to Google) ▾]    │ ┌ 2  …                                  ┐ │
│                │ [Default (model) ▾]               │                                           │
│                │ [✦ Generate beats] [Write by hand]│ JSON: [Save beats] [Revert] unsaved       │
│                │ [Writing beats…              ✕]   │       path errors, then the text          │
│                │ Retry / stale actions             │                                           │
│                │ Replaced beats                    │                                           │
│                │ Written by hand · 1 beat · 14:13  [Open]                                      │
```

- The script is a second view of the episode, not another screen: `Pages · Script` sits where the
  hand already is, under ← Comics, and an unsaved page draft waits in Pages (the left column says
  so). Both views stay mounted and the switch only hides one, so a typed situation or JSON draft
  survives it; Ctrl+Z undoes page edits only while Pages is shown.
- Replaced beats (newest first, up to 10) sit under the run row as 28px rows: what they were
  (written by hand, a generated draft, accepted), how many beats, when; Open puts them in the JSON
  editor and Save restores them.
- The form reads in the order the call is built: what happens, how long, who, where, which model.
  The provider labels say what leaves the machine; the local one no longer mentions translation,
  because a script call never translates.
- The list is for reading, the JSON for editing; a beat's cast shows the episode's copy names.
- Errors stand beside what raised them: form errors under Generate, JSON errors under Save beats.
  Save sits above the 24-row text so a long document never pushes it or its errors out of view.
  A failed run's full reason wraps under the 28px row, which keeps its one-line status; a local
  model still holding the GPU wraps there too, muted, since the beats themselves stand.
- Accept is the last item of the status line, as in the panel inspector, so it leaving moves
  nothing under the pointer.

Measured in the browser (design pass step 2): fields 32px at 10px radius with 6px label gaps,
chips and buttons 28px, beat cards 10px radius and 12px padding; at 1920px and in a 400px
same-origin iframe (`scrollWidth` 400 in both views) nothing scrolls sideways and the columns
stack. Every new control fired: Pages / Script, + Character (twice), the location toggle, the
provider and model selects, Generate beats, Generate again, cancel ✕, Retry, List / JSON, Save
beats (with an error and without), Revert, Write by hand, Accept, and a replaced row's Open (review
round 1: rows 353px wide in the 400px iframe, `scrollWidth` 400). Typography (step 3): no new level; the summary is body, hints and purpose are
label, the cast line is note, the JSON is mono at the note size. Colour (step 4): no new hue;
destructive only for errors and a failed run's reason. Leftover whitespace (step 5): beside a
short beat list the column is empty; nothing belongs there.

## Comic phase 6: page split

```
Who:      the solo creator with accepted beats
To do:    place the beats on the pages, fix the pacing, and accept the split
Success:  the split reads "accepted" and Pages holds one framed page per split page
```

```
│ ← Comics       │ [Beats · accepted|Page split · review]│ [List|JSON] To review: …   [Accept]  │
│ [Pages|Script] │ Pages (1–16) [3]                  │ Accepting re-frames pages 1, 2, 3, …  │
│ title          │ …a 3-page split leaves out page 4 │ [Save page split] [Revert] saved · rev │
│                │ [Gemini (sends … to Google) ▾]    │ ┌ Page 1  left · page turn after  Panels [3] ┐
│                │ [Default (model) ▾]               │ │ [summary textarea]                        │
│                │ [✦ Generate page split] [Write by hand] │ [1][2][3][4][5][6]  beat chips     │
│                │ Written by … in 2.8 s             │ │ 1 beat summary (carried over from page 1) │
│                │ Replaced page splits  … [Open]    │ │ Emphasis: …   Turn hook: …                │
│                │ Pages a split removed … [Put back]│ └───────────────────────────────────────────┘
```

- The script now has two stages, switched like `Pages · Script`: `Beats · status` and
  `Page split · status`. Both stay mounted, so a draft in one survives the switch.
- The split is edited in the list, not only in JSON, because what is edited is an assignment:
  each card has the panel count (32px number, 64px wide), the summary (a 2-row textarea) and a
  row of 28px beat chips, pressed when the beat is on the page. Pressing a beat that ends the
  page before marks it carried over; the card lists the beats' summaries under the chips with
  "(carried over from page N)". Emphasis and the turn hook are read-only lines, edited in JSON.
- The side label says what the reader does: "left · page turn after" on a turn page, "right",
  "· last page". Page 1 is left; the order is read right to left.
- Save and Revert sit above the cards whenever a split exists, not only once edited, so the first
  edit moves nothing under the pointer.
- Accept states its consequence: "Accepting re-frames pages 1, 2, 3, which hold no work yet.
  Pages with work stay as they are." When it removes a page that holds work, the button itself
  reads "Accept, removing page 4" and sends that page; the removed page goes to "Pages a split
  removed" with Put back. The page-count field warns before any run: "The episode has 4 pages:
  accepting a 3-page split leaves out page 4. A page with work goes only when you confirm it."
- Write by hand opens JSON with every beat already placed in order across the chosen page count
  and the episode's page ids, so a hand split starts valid.
- Errors are the server's field paths (`pages.3.beat_ids: …`, `beat 6 is on no page`) under
  Save, and Accept is hidden while any stand.

Measured in the browser: cards 10px radius, 12px padding, 12px apart; beat chips 28px square at
6px radius; fields 32px at 10px radius. In a 400px same-origin iframe the columns stack and
`scrollWidth` is 396 (the iframe's width) in both List and JSON; the JSON textarea is 349px. Every new control fired:
the stage switch, page count, provider, Generate page split / again, Write by hand, the panel
count, the summary, the beat chips (assigning and carrying over), List / JSON, Save page split
(with errors and without), Revert, Accept, Accept removing a page, a replaced split's Open and
Put back. Typography: no new level; "Page N" is body medium, the side label and hints are label,
beat lines note. Colour: no new hue; the pressed chip is primary, errors destructive.

## Comic phase 7: panel script

```
Who:      the solo creator with an accepted page split
To do:    get every panel's camera, cast, tags, lines and sounds, fix them, and write them into the pages
Success:  the panel script reads "accepted" and each panel in Pages holds its prompt, cast and lines
```

```
│ ← Comics       │ [Beats · …|Page split · …|Panels · review] │ [List|JSON] To review: …  [Accept] │
│ [Pages|Script] │ 15 panels over 4 pages, written in one call │ Accepting writes pages 1, 2, 3, 4: … │
│ title          │ Lines: at most 40 characters and 3 per panel│ [Save panel script] [Revert] saved   │
│                │ [Gemini (sends … to Google) ▾]    │ ┌ Scenes ─────────┐ ┌ Extras ─────────┐  │
│                │ [Default (model) ▾]               │ │ Scene 1 · cafe… │ │ 카페 점원 · tags │  │
│                │ [✦ Generate panels] [Write by hand] │ Page 1 · left · page turn after         │
│                │ Written by … in 9.1 s             │ ┌ Panel 1  bust · eye level · scene 1 ┐ │
│                │ Budget: 1,894 prompt + 10,863 …   │ │ Scratch Sua                          │ │
│                │ Replaced panel scripts  … [Open]  │ │ action · composition · visual tags   │ │
│                │                                   │ │ Scratch Sua · thought        11/25   │ │
│                │                                   │ │ [언제 오는 거야…                    ] │ │
│                │                                   │ │ Sounds [딸랑]                        │ │
```

- The stage switch has three stages now. Each label stays on one line; below 640px it shows the
  stage names alone (the header of each stage states its status, and the button's accessible
  name keeps it), so at 400px it is one 28px row, 190px wide.
- The form says what one call covers ("15 panels over 4 pages") and which limits the script is
  held to, with where they are changed (Pages → Episode limits). After a run, the budget line
  gives the worst case the request was checked against and what the answer actually took.
- The list starts with the two catalogs side by side (one column below 640px): scenes with
  their location and light, and the episode's extras with their fixed tags. Then each page in
  reading order, labelled as in the split, and its panels as cards.
- A card reads, it does not ask: the camera, scene and emphasis on the title row; "Continues
  from page 1, panel 2" when linked; the cast by sheet or extra name; the three tag fields as one
  muted note. What is edited in place is what a writer rewrites most: each line's Korean text
  (with its count against the limit, destructive over it) and each sound's text (12 characters
  at most). Speaker, emotion, camera, cast and links are edited in JSON.
- The Accept note stays while the draft is edited, so the first card edit moves nothing under
  the pointer. It names every page written and says what happens to art: "a render whose prompt
  changes reads stale, a line edit alone keeps it."
- Errors are the server's field paths (`panels.1.continues_from: …`); a rule over the whole
  document ("an extra is defined twice: …") has no path and shows as its sentence alone.

Measured in the browser: cards 10px radius, 12px padding; line inputs 32px. In a 400px
same-origin iframe `scrollWidth` is 400 (its width) in List and JSON, the JSON textarea 353px.
Every new control fired: the Panels stage button, Generate panels / again, Write by hand, List /
JSON, a line's text, a sound's text, Save panel script (with errors and without), Revert,
Accept, and a replaced script's Open. Typography: no new level; "Panel n" is body medium, the
camera row label, tags and cast note. Colour: no new hue; an over-limit count and errors are
destructive.

## Comic phase 8: monochrome

```
Who:      the solo creator lettering a black-and-white episode
To do:    switch the episode (or one panel) to monochrome and see what the prompt loses
Success:  renders and exports come out grey, and the inspector says which tags were taken out
```

```
│ Renders             │ Colour mode [As the episode (Monochrome) ▾]        │
│ [Colour|Monochrome] │ ┌ Renders with ──────────────────────────────────┐ │
│ 1 panel keeps its   │ │ monochrome, greyscale, screentone, 1girl, …    │ │
│ own mode            │ │ Monochrome removes long blue hair · red eyes · │ │
│ [✦ Expand prompts]  │ │ An LLM expands these as it renders, and its    │ │
│ [Gemini (sends …) ▾]│ │ colour tags go too                             │ │
│ [Default (…) ▾]     │ ┌ Last render sent, expanded ────────────────────┐ │
│                     │ │ … · Monochrome removed blue eyes · black hair  │ │
```

- The mode is an episode default in the left column, beside the other episode settings; a panel
  overrides it in its inspector. An override is always visible: the select's label gains
  "· this panel only", the canvas badge and page list add "mono" or "colour", and the left
  column counts the panels keeping their own mode.
- "Renders with" shows the prompt that will be sent, then what monochrome removed from it, so
  a missing tag is explained where the prompt is read. After an expanded render, the snapshot's
  prompt and its removed tags show in a second box: the LLM's words are filtered too.
- Expansion is off by default and says what leaves the machine, as elsewhere ("Gemini (sends
  each panel's tags to Google)").
- A weight whose parentheses do not balance is an error in "Renders with" that disables Render,
  never a silent colour prompt.
- A monochrome panel's thumbnail is shown greyscale, as its export will be.

Measured in the browser: at 1280 and 1024px the Renders fieldset is 145px wide; the switch fills
it (Colour 52px, Monochrome 89px, no overflow) and both selects are 145 × 32px. In a 400px
same-origin iframe the fieldset is 353px and the page `scrollWidth` is 400. Every new control
fired: Colour / Monochrome, Expand prompts on and off, provider and model, the panel's Colour
mode select, Save, Render and Export PNG. Typography: no new level; the override count and
removed tags are note. Colour: no new hue.

## Comic phase 9: layout library

```
Who:      the solo creator laying out a comic page
To do:    find a page template with the right panel count and put it on the page
Success:  the page's frames take the template's geometry, saved, with its provenance visible
```

```
Comics: [Episodes|Locations|Layouts]
│ 37,472 page layouts from 40,931 of 65,430 MangaZero pages (rev f76afc5, MIT). Frame boxes only… │
│ ▸ Pages left out: 24,499                                                                      │
│ Panels [Any|1|…|8]   Largest panel [Any|Wide|Square|Tall]   Reading order [Any|Right to left|To review] │
│ 7,197 layouts, 48 shown                                                                       │
│ ┌────┐ ┌────┐ ┌────┐   thumbnail · description (note) · id · row n · half h · seen n× (label) │
│ [Show 48 more]                                                                                │
Editor, page group: [+][↑][↓][🗑][▦]  →  inspector: "Layouts for page 1  ✕", one note, the filters
(Panels preset to the page's count), 3 columns of cards; the page column reads "Layout mz-…".
```

- A layout is chosen while looking at the page, so the picker opens in the inspector, not on
  another screen; it replaces the object list (the task is the whole page, not one object) and
  stays open across pages, since laying out page after page is one task.
- Applying keeps story order: panels take the frames in reading order, extra frames become empty
  panels, and a layout that would drop a panel holding content (a written line, prompt, render,
  scene, cast or camera) is disabled with the count as its reason.
  Undo takes an application back; nothing is saved until Save.
- The Layouts tab states what the geometry is and is not (frame boxes, this page's margins, no
  bleed or slanted borders) and folds the import report away under "Pages left out".
- Templates are listed one structure at a time (frames per row, largest panel), most seen
  first: the first 48 show 48 different structures rather than one stack's near copies.

Measured in the browser (design pass step 2): segments 24px on the 28px track, as mode-switch;
the three filter groups fit the 305px inspector; same-role elements agree (the two differing keys
are different roles: icon vs text button, page row vs card). In a 400px same-origin iframe
`scrollWidth` is 400 in the tab (2 card columns, 171px) and the editor (inspector 353px, cards
112px), and no element passes the right edge. Every new control fired: the Layouts tab, each filter
value, Pages left out, Show 48 more, ▦ open and close, the ✕, a card applying a layout, a card
disabled by a written line (and, after review, by a panel holding only a prompt), Undo of an
application, Save and reopen. Typography (step 3): no new level; descriptions are note, ids, counts and the page line label. Colour (step 4): no new hue; the
thumbnails are drawn in the existing tokens (muted page, card frames, foreground stroke).
Leftover whitespace (step 5): with a narrow filter the grid is short; nothing belongs there.

## Comic phase 11: Jev's layout choice

```
Who:      the solo creator laying out a comic page
To do:    have Jev pick one of the page's suggested layouts, check it against the others, accept or pick by hand
Success:  the page carries a layout whose provenance reads "chosen by Jev (Lxx)" or "picked by hand"
```

```
Inspector: Layouts for page 1  ✕
│ Suggested for this page                                   │
│ ┌ Jev · jev-latest · hosted                    To review ┐ │
│ │ [thumb] NONE · no library layout fits: the generated one│ │
│ │         Jev's confidence in its pick 21%              │ │
│ │         jev-1.13.0 · 0.3 s · 2292 tokens in           │ │
│ │ [Accept] [Ask again] Ask for every page  Accept all 2 answered pages │
│ └───────────────────────────────────────────────────────┘ │
│ Best 12 of 7,003 library layouts with 4 panels…           │
│ ┌────┐ ┌────┐ ┌────┐  the card Jev picked: outlined, "Jev's pick" │
Page column: "Layout gen-… · generated · chosen by Jev (NONE)" | "… · picked by hand"
```

- The choice sits on top of the cards it chose from, not in its own panel, so the answer is
  always read beside the alternatives; the picked card is outlined in the grid too.
- Probability is labelled as Jev's confidence in its pick, never as a score or quality. The
  cards keep their own rank score from phase 10, which is a different number.
- Accept is one step: it applies the frames (undoable), saves and accepts. A separate apply
  step would only add a state in which the page and the answer disagree.
- A hand pick needs no gesture of its own: picking a card and saving reads as manual, and the
  card says Jev's answer stays on record.
- Without a key the card says where to set it and what still works; Ask is disabled, not hidden.

Measured in the browser (design pass step 2): the card's buttons are 28 px, like the other
inspector buttons, and its text is 12 px, like the card notes. It fits the 305 px inspector with
nothing past its edge. In a 400 px same-origin iframe, `scrollWidth` is 400, the card is 353 px,
and no element passes the right edge. Every new control fired: Ask Jev, Ask again, Ask for every
page, Accept, Accept all 2 answered pages, a hand pick and Save; Cancel was covered by a test,
since Jev answers in a third of a second. Typography (step 3): no new level; the answer's label
is the foreground note, the rest muted notes. Colour (step 4): no new hue; the picked card uses
the foreground border. Leftover whitespace (step 5): none added.

## Comic phase 12: Mica and the layout chooser comparison

```
Who:      the solo creator deciding whether the local Mica may choose layouts instead of Jev
To do:    run both on the same 200 frozen pages, judge where they disagree without knowing who is who
Success:  the report reads "Mica adopted" or "Jev retained", with the agreement and the judgments behind it
```

```
Comics: [Episodes] [Locations] [Layouts] [Layout chooser]
│ Layout runs ask Jev unless a page names the other. …                     │
│ Mica · model · rev · Q5_K_M · runs locally, alone on the GPU             │
│ [Compare on the v1 corpus (200 pages)]  Both are asked every page, …     │
│ Comparisons: date · status · "54 of 200 agree"   (one row each)          │
│ Needs your review   corpus v1 · 200 pages · adopt at 85% · report 860aa8e1│
│ [agreement] [failed answers] [Jev latency] [Mica latency] [Mica on GPU]  │
│ [Adopt Mica] Jev stays the default. · why not, one line per reason      │
│ Where they disagree · 0 of 146 judged                                    │
│ ┌ c001 · 4 panels · against · left page ┐ ┌ … ┐ ┌ … ┐                    │
│ │ turn hook, emphasis, one line/panel   │                                 │
│ │ [A preview] [B preview]  A · NONE  B · L01                              │
│ │ A is better | B is better | Equal | Neither fits                        │
Layout card (inspector): Ask [Jev | Mica] · hosted / local · "· default"
```

- The comparison is its own tab, not a dialog: it is a long, resumable review of 146 cards, and
  the report must stay reachable after a reload.
- A and B are drawn per page from the comparison id, so a reload never swaps them; the providers
  and error texts stay hidden until every card is judged, and a failed side shows only "No answer".
- Every judgment is saved on click; there is no submit step to lose.
- Adopt Mica is always shown, disabled with its reasons listed, so the rule (85% agreement, fits,
  released, same runtime, all judged) is read where the decision is made.
- The Mica tile shows the memory it took above the pre-launch baseline and whether the card was
  released, because exclusive GPU use is the risk the user takes on.
- In the layout card, the provider is a two-way switch next to Ask, defaulting to the current
  chooser; the default is marked, and "local" / "hosted" says where the page intent goes.

Measured in the browser (design pass step 2): the consistency script reports only content widths
and different roles (tab vs segmented button, stat tile vs card). Stat tiles are 180 px minimum in
an auto-fill grid; cards are 3 columns at 960 px. In a 400 px same-origin iframe, `scrollWidth` is
400, tiles and cards stack in one 333 px column, and no element passes the right edge. Every new
control fired: the provider switch, Ask Mica, Cancel while Mica loads, Accept of Mica's answer,
Compare, Cancel of a running comparison (reads "Failed · cancelled"), and switching between
comparison rows. All four judgment buttons were pressed on the real report, by the agent at the
user's request; the 146th reveals the providers and settles it to "Jev retained". Adopt stayed
disabled (54 of 200), its reasons worded ("Jev was retained on this comparison"). While the tab is hidden, polling pauses (TanStack Query's default) and
catches up on return. Typography (step 3): no new level; stat values are the 14 px medium
value, labels and notes the 12 px notes, the report status the 16 px section heading. Colour (step 4): no new hue; A/B previews
use the phase 10 thumbnails. Leftover whitespace (step 5): none added.

## Comic phase 13: panel candidates

```
Who:      the solo creator rendering a panel and wanting the better of a few takes
To do:    see every candidate with its provisional score and seed, keep any one
Success:  the kept image is the panel's, the others stay in the group, and the reason is on screen
```

```
Episode settings → Renders: … Candidates per render [2]
  "The highest provisional score is kept; you can keep another."   (1: "One image per render, not scored.")
Panel inspector:
│ [Render again]  2 candidates per render · about 1 min 17 s–1 min 49 s (from 2 renders) │
│ Candidates   scores are provisional                                                   │
│ ┌ image ────────┐ ┌ image ────────┐                                                   │
│ │ 1 · 0.989     │ │ 2 · 0.994     │                                                   │
│ │ seed 38967…76 │ │ seed 38967…77 │                                                   │
│ │ [Keep]        │ │ ✓ Kept · highest score                                            │
│ [Resume: render 2 more]  1 of 3 rendered; all are scored once the rest are rendered   │
│ This run took 1 min 35 s: rendering 1 min 33 s, scoring 1.8 s on the CPU              │
```

- The contact sheet replaces the single panel image once a render has candidates; the kept one
  has the foreground border and says why it is kept (highest score, your choice, the only one).
- Scores carry three decimals: the provisional scorer saturates near 0.99, and two decimals showed
  0.989 and 0.994 as the same number.
- "no score" appears only on a finished run whose scoring failed; while a run renders or is
  interrupted, a card shows only its index and seed.
- Keep is disabled while a run is going, or when the group was made for an earlier version of the
  panel; that case says so under the sheet.
- With the scorer missing and more than one candidate set, Render is disabled and both the setting
  and the panel say why and name the fetch command; the Models screen is named, not linked,
  because leaving the editor would drop its unsaved draft.
- The render status reads "Rendering · 1 of 3 candidates 52%" and then "Scoring 3 candidates on the
  CPU", so the CPU phase is not mistaken for a stall.

Measured in the browser (design pass step 2): the picker is 305 px wide in the inspector, two
cards a row. In a 400 px same-origin iframe, `scrollWidth` is 381 of 396, cards are 163 px, and the
timing line wraps. Every new control fired: Candidates per render (1, 3, back to 2), Render again,
Cancel after the first candidate, Resume, Keep, Accept, Export PNG, and the disabled Render with
the scorer's manifest moved aside. Typography (step 3): no new level; index and score are the
12 px medium note, seed and timing the 12 px muted note. Colour (step 4): no new hue; the kept card
uses the foreground border and a mono panel's candidates are grayscale like the canvas. Leftover
whitespace (step 5): none added.

## Comic phase 14: face detail and continuity

```
Who:      the solo creator keeping a character's face and a scene's look from panel to panel
To do:    link a panel to the one before it, see what it was drawn from, compare raw and detailed
Success:  the kept image is the detailed one, the link is checked before any GPU work, and a
          change upstream shows downstream as stale
```

```
Episode settings → Renders: … [Detail faces] (toggle)  Face detail strength [0.4]
  "The kept image's faces are redrawn; a panel with none keeps its image."  (off: "Kept images are used as rendered.")
Panel inspector:
│ Continues from [Page 1, panel 1 · 1girl, school …  v]  Strength [0.45] │
│ Crop of the source, when its shape differs                             │
│ [Around its faces | Centre on a point]   (point: Source X (%) [50]  Source Y (%) [50]) │
│ Renders with … 1232 × 848 px                                           │
│   Redrawn from image #2 at 0.45; if its shape differs, cropped around its faces │  (or the source error, red)
│ [thumb] Last render drawn from #2, cropped around its faces to 1232 × 848 px (#15) at 0.45 │
│ [Render again] …                                                           │
│ Kept image                                    [Face detail | Raw]          │
│ ┌ image ───────────────────────────────┐                                   │
│ #9 · faces detailed in 39 s        (no face found, so the raw image is used / face detail was off) │
│ [Detail again]   only when the detail is not the setting now (off: [Use the raw image]) │
```

- "Continues from" lists only panels read earlier with the same scene, shot and angle (the
  server's rule), plus the current link whatever it is, so a link made invalid by a later edit
  still shows and the source error explains it. Deleting the linked panel clears the link.
- A link the server cannot use now (source not rendered, rendering, changed, another shot) is the
  red line in "Renders with", and Render is disabled with it: never a quiet render from the prompt.
- "Crop of the source" appears only on a linked panel. It defaults to Around its faces, which
  keeps the source's head whole. Centre on a point is the override for a subject the face detector
  misses; its two fields are percentages of the source, like the frame's Focus fields. The
  last-source row says how the crop was placed: around its faces, on your point, or at the centre
  (no face found).
- The raw/detailed toggle is the same segmented control as Colour mode and Fit. It appears only
  when there is a detailed image; the caption names the artifact id shown.
- A detail made at another setting is red with its fix ("Detail again" or "Use the raw image"),
  and Accept is disabled until then. A run made stale by its source shows only its render state:
  its status names the old and new source ids ("Drawn from #3; its source is now #1").
- The status row reads "Rendering · 1 of 2 candidates 42%", "Scoring 2 candidates on the CPU",
  then "Detailing faces"; a Keep that has to detail reads "Detailing faces" from the start.

Measured in the browser (design pass step 2): in the 1920 px editor the inspector is 305 px and
the continuation select and strength share a row (201 + 96 px; 234 + 96 px at 400). In a 400 px same-origin
iframe `scrollWidth` is 385 of 400 and nothing passes the right edge; the kept-image section,
"Renders with" and the last-source row are 338 px; "Crop of the source" is 232 px with its two
fields at 165 px each, and still `scrollWidth` 385. Every new control fired: Continues from,
Strength, Around its faces, Centre on a point, Source X/Y, Detail faces, Face detail strength, Face detail / Raw, Detail again, Use the raw image,
Keep on the predecessor, Accept, Render again. Typography (step 3): no new level; ids and timings
are the 12 px medium note, notices the 12 px muted note, the stale detail the 12 px destructive
note. Colour (step 4): no new hue. Leftover whitespace (step 5): none added. The left settings
column is 2 px wider than its 145 px box because of the earlier "Expand prompts" button, not a
phase 14 control.

## Comic phase 15: pose benchmark

```
Who:      the solo creator deciding which pose extractor the comic's pose library may trust
To do:    draw and annotate 120 fixed images, freeze them, measure every extractor on them
Success:  the report names the extractor and its mode (automatic, assisted or unqualified), with
          the numbers behind it, and a missed pose can be corrected into a pose map
```

```
Comics: [Episodes] [Locations] [Layouts] [Layout chooser] [Pose benchmark]   (wraps at 400 px)
│ Pose benchmark · v1   frozen <date> · corpus 925a09dc · annotations 94b356ac          │
│ 120 of 120 drawn · 120 annotated (170 persons) · 10 of 10 review images checked       │
│ [Draw the N missing images] Drawing · 34% [Cancel]  [Freeze]  what freezing does       │  (collecting only)
│ · blockers, one line each                                                              │
│ Images [All 120 v]  Open an image to mark each visible person … White lines are the annotation. │
│ ┌ thumb + white skeleton ┐ ┌ … ┐   id · n persons · split   ☐ Checked by eye (review only) │
│ Extractors                                                                             │
│ ☐ DWPose … ready   ☐ RTMW … ready   ☐ ViTPose … ready   ☐ bizarre … excluded · reason   │
│ [Measure 4 selected]  Measuring · 40% [Cancel]  what a run does                         │
│ RTMW … · automatic   rule v1 · report <hash>                                            │
│ reason sentence                                                                        │
│ [Usable poses] [Persons found] [Joints within 10%] [Latency] [Peak memory]             │
│ table: extractor · status · threshold · … · fits · [Failures]   (scrolls sideways)     │
│ Usable poses by kind of shot: one row per bucket, one column per measured extractor    │
│ ▸ Pins and hashes                                                                      │
│ <extractor> · N test images with a miss  [Close]                                        │
│ ┌ thumb: white annotation + OpenPose-coloured prediction ┐  id · 1/2 usable · 1 false   │
Pose editor (annotation): toolbar · prompt as the note · canvas | Joints aside: people, +Person,
  Remove, body box (%), Fit box, 18 rows: name · X % · Y % · Visible
```

- One benchmark per corpus is shown, the newest; it is a long, resumable job (an hour and a half of
  drawing, then hand annotation), so it is a tab, not a dialog.
- Annotation reuses the pose map editor with two props: `inspector` adds the joint list (the
  keyboard route: pick a joint, type its position, or click the image to place it and move to the
  next) and `boxes` adds the body box with draggable corners. A joint's Visible switch is the
  annotation's visibility flag; a hidden joint is not drawn.
- Freeze is always shown while collecting, disabled with its blockers listed under it, so the
  rule (every image drawn and annotated, the fixed review sample checked) is read where it is used.
  After freezing, the image cards stop opening and show their split.
- Colours carry one meaning each: white is always the annotation (thumbnails, boxes), the OpenPose
  limb colours are always a prediction, drawn only at the extractor's calibrated threshold.
- A correction opens the prediction in the same editor and saves a new pose map through
  control.extract; the frozen annotation never changes, and the note under the toolbar says so.
- Below `lg` the editor body is one scrolling column: the image at its own size, the joint list
  under it. Side by side, the image is sized to the viewport height, which a stacked list would
  have squeezed to nothing.
- RTMW is the studio's pose extractor since this phase, in assisted mode: Extract pose opens the
  editor on the new map with the joint list, and the note under the toolbar says RTMW gets about
  two in three anime poses right and that Cancel keeps it as extracted. Opening a pose chip later
  shows the same editor without the note. Measured on the studio editor (#125): 1920 px shows the
  joint aside beside the image with no role differences; the 400 px iframe is one column with
  `scrollWidth` 400; +Person, Remove, a Visible switch, joint picking, Reset, Cancel and Save pose
  each fired.

Measured in the browser (design pass step 2): at 1920 px the joint aside is 320 px and its X/Y
fields 60 px (58 px inner; at 52 px "31.1" overflowed the number field's spinner room, now none
does), the image beside it 1262 × 841 with no body scroll. In a 400 px same-origin iframe
`scrollWidth` is 385 of 400; the two report tables scroll inside 338 px boxes (880 and 369 px
wide); the failure cards are 163 px, two to a row; the editor stacks with the image at 338 × 455
and the joints under it (the body scrolls 590 of 1120 px), where before the fix the image area
was 32 px and the picture overlapped the list. The consistency check leaves two intended
differences: the Failures panel's `border-t pt-3` separator and the table's Failures button at
12 px, the row-action size EpisodeEditor and ScriptEditor use. Every control fired: Start, Draw
the missing images, the image filter (All, Not annotated, Review sample, each bucket), an image
card, Save annotation, Checked by eye, Freeze, each extractor box, Measure and its Cancel
(`DELETE /jobs/7`; the row kept its measurement), Failures, a failure card, Cancel and Save as
pose map in the editor, Close, Pins and hashes. Draw's Cancel is the same handler as Measure's
and was not pressed: nothing was left to draw. Typography (step 3): five
levels, as before: 16 px semibold for the headlines (the benchmark, the verdict; phase 12's
verdict is the same level), 14 px medium for section headings and stat values (phase 12's stat
tile), 14 px regular for extractor labels and the reason, 12 px medium for labels, buttons and
table headers, 12 px regular for notes. Colour (step 4): no new hue; white is the annotation,
the OpenPose limb colours the prediction. Leftover whitespace (step 5): the report's numbers
already have their tiles and tables; nothing added.

## Comic phase 16: pose library

```
Who:      the solo creator keeping bodies consistent across panels without drawing poses by hand
To do:    save a rendered panel's pose, let later panels take it, pin or turn it off per panel
Success:  what a render will take shows before rendering, with why; a wrong pose is one click
          from Off; nothing in the library ever changes a render already made
```

```
Comics: [Episodes] [Locations] [Layouts] [Layout chooser] [Pose library] [Pose benchmark]
Pose library: Shot [Any shot v]  People [Any number v]  "Save a pose from a rendered panel …"
│ ┌ source, dimmed, with the OpenPose skeleton ┐  full body · 1 person · standing, arms up │
│ 904310b3 · revision 1 · corrected · from #1 · map #4   [Joints] [Tags]           [🗑]   │
│   (🗑 → [Delete it] [Keep]  "Panels pinned to it will ask for another. …")              │
Panel inspector, after Continues from:
│ Pose from the library                                                                   │
│ [Auto | Pinned | Off]                                                                   │
│ Pinned pose [740258c1 · full body · 1 person · walking … v]  [Pin revision 3]           │
│ Strength [0.7]  From [0]  To [0.8]                                                      │
│ [Whole pose, centred | Fill the render]                                                 │
│ ┌ skeleton at the render's shape ┐ Auto: 2 of its 3 action tags (…); shot full body (exact) │
│ [map] Last render (map #5): Auto: …                                                     │
│ Depth and lines of its image (3 controls with the pose)                                 │
│ [▪ Depth S 1 from 0 to 1 ×] [▪ Lines …]                                                  │
│ [Depth] [Lines]                                              [Save pose]                │
Save pose: the pose editor, "Read by rtmw (assisted): check every joint …", with a
  "Tags a panel is matched on" block (Shot, People, Action tags) atop the joint list
```

- The skeleton preview is black like a pose map and drawn at the render's aspect, so contain's
  side bars show: a portrait pose in a landscape panel is a narrow figure in the middle.
- The reason line has three weights: muted for an applied pose or Off, 12 px medium for a
  no-match (it is a notice the render goes on without a pose), destructive for a pose error or too
  many controls, which also disables Render. The error text names the fix.
- Pinned is disabled while the library is empty. Choosing it pins the entry Auto shows, else the
  first. A changed entry offers "Pin revision N" beside the picker. A deleted one stays in the
  picker as "(deleted)" so the reason makes sense.
- Save pose is a secondary button at the row's end; it is disabled on an imported image, and its
  title says why. Depth and Lines are ghost buttons, disabled with three maps picked.
- Deleting a library entry takes a second click on the card itself (Delete it / Keep), not a
  browser dialog.

Measured in the browser (design pass step 2): at 1568 px the inspector is 305 px with
`scrollWidth` 305 (it was 414 before "Needs attention" got `break-words`: an unbroken file path in
a recovered-job line). In a 400 px same-origin iframe the library is 400 of 400 with a 353 px
card; the episode editor is 385 of 400 as before, the Pose fieldset 338 px with nothing past its
edge and a 56 × 80 skeleton for an 864 × 1232 render; the Save pose dialog is 385 of 385, its tags
aside 370 px (Shot 242 + People 96, Action tags 346). Every new control fired: the tab, both
filters, Joints (Save revision), Tags (Save tags), delete (Delete it), Save pose and Save to
library, Auto, Pinned, the pinned picker, Pin revision, Off, Strength, Depth, Lines, a chip's ×,
Render with each mode, From and To (From 0.5 above To 0.3 lifts To to 0.5), Fill the render (the
preview's transform turns `cover`: scale 1.019, offset −11.6 px for 848 × 1232 into 864 × 1232). Typography (step 3): no new level; the entry
label is 14 px regular, ids and revisions the 12 px medium note, reasons the 12 px note. Colour
(step 4): no new hue; the skeleton's limb colours mean a pose, as in phase 15. Leftover
whitespace (step 5): library cards now align to the top of their row instead of stretching.

## Comic phase 17: scene colour matching

```
Who:      the solo creator whose panels of one scene came out in different light
To do:    pick the scene's reference, set how far the others move toward it, compare, skip one
Success:  the page shows a match only while it is current; the art it came from is one toggle away
```

```
Episode settings → Renders: … [Scene colours] (toggle)
  "A scene's panels take its reference's colours; set it in the scene."
  (off: "Pages show and export the art as rendered."; monochrome: "Monochrome panels are never matched.")
Scene inspector, under the panel count:
│ Colour match                                                       │
│ Reference [Auto: the first accepted panel v]                       │
│ Matched to Page 1, panel 1 (#1), the first accepted panel          │  (or "Can't match: …", red)
│ Strength (0: as rendered) [0.5]                                    │
│ [thumb] Page 1, panel 1 · reference / as rendered          [ ] Skip │
│ [thumb] Page 1, panel 2 / matched · #5 at 0.5  [Before|After] [ ] Skip │
│ Page 1, panel 2 differs from the reference by more than drift, …    │  (only past colour.GAP)
│ [Match colours] (×) Every panel is current                          │
Canvas and object list: the badge gains "colour stale" or "colour to match"
```

- The settings live in the draft like the scene's tags, so undo covers them; Match colours saves
  first. The reference line reads the saved episode and says so while edits are unsaved.
- Before/After is the same segmented control as Face detail/Raw, on each matched panel's row,
  After first. A stale match is never drawn on the page: the canvas shows the art until it is
  matched again, and the row says "stale: match again".
- Skip is a checkbox with a title naming why one would use it; monochrome rows have none.
- The fieldset is disabled, not hidden, while Scene colours is off, so the choice stays
  visible where it is made.
- The toggle read "Match scene colours" until phase 18; at 176 px it overflowed the 145 px
  aside, so it is "Scene colours", as wide as "Unifying pass".
- A current match whose panels' mean colours are further apart than `colour.GAP` (the view's
  `far`) gets a note of plain foreground text under the rows (the app has no warning colour). It
  names both causes and their fixes: different light (one lighting and time of day for the scene,
  then a new render), or the shot, a close-up against a wide one, or light meant to differ (Skip).
  The match is still shown; it is the person's call. At 400 px it wraps to five lines.

## Comic phase 18: the unifying pass

```
Who:      the solo creator whose scene still reads as panels drawn apart after the colour match
To do:    run one light redraw per panel, compare before and after, keep the original where it lost
Success:  the page shows a pass only while it is current; the art before it is one checkbox away
```

```
Episode settings → Renders, under Scene colours:
  [Unifying pass] (toggle, on by default)
  "Each scene panel is redrawn lightly from its matched art, so a scene reads as one light.
   Every panel costs a GPU pass."   (off: "Pages show the art before the pass; passes already made are kept.")
  Pass strength (0.2–0.35) [0.25]
  [ ] Keep poses in the pass
  Page 1, panel 2 waits: its scene colour match is not current: …   (only while one waits)
  [Unify] (×)
  "2 panels to unify · about 51 s–1 min 6 s"   (or "Unifying 1 of 2: Page 1, panel 1 from #2 · 55%",
   "Cancelled after 1 of 2; Unify passes the rest", "Every scene panel is unified.")
Panel inspector, after the panel's own fields:
│ Unifying pass                                                      │
│ [thumb] Unified · #5 from #2 in 51 s                               │  (or "Stale: unify again. …")
│ [Before|After] [ ] Use original                  [Unify this panel]│  (the button only while stale)
Canvas and object list: the badge gains "pass stale" or "to unify"
```

- The settings live in the draft, so undo covers them; Unify saves first. A strength or pose
  change not yet saved makes the run cover every panel it may pass, and says "at the new
  settings".
- Before/After is the same segmented control as the colour rows, After first, and only on a
  current pass. The thumbnail is 48 px wide: enough to see a pass went wrong, not to judge a
  face. That is the contact sheet's job.
- Use original is per panel and kept in the draft: the page shows and exports the art before
  the pass, and the pass stays stored. It is disabled while the pass is off.
- The status line wraps rather than truncating; the aside is 145 px and the estimate is the part
  a person reads before pressing Unify.

## Comic phase 19: balloon placement and speakers

```
Who:      the solo creator whose lines are written and whose panels have art
To do:    place every balloon off faces in reading order, say who each tail points at, fix what is flagged
Success:  every tail points at its own speaker, no balloon covers a face, and the status says nothing to fix
```

```
Episode settings → under Renders:
  Balloons
  "Placed off faces, right to left then down; balloons you moved stay put."
  [Place balloons] (×)
  "Placed as the page is now · 1 to fix · 2 without a speaker · 1 panel uncertain"
   (or "Edited since placed: place again to check", "Detecting 1 of 2 panels · 40%", "Not placed yet.")
Panel inspector, last:
│ Speakers                                                           │
│ 2 faces, 2 bodies found for 2 people                               │  (or ". Uncertain: …", foreground)
│ Scratch Mina                        anchored  [⌖] [×]              │
│ X (% of the art) [29.1]   Y (% of the art) [23.5]                  │
│ Scratch Hana               proposed: the only face  [✓] [⌖] [×]    │
│ Protected areas                                               [+]  │
│ Area 1                                                     [trash] │
│ X [78]  Y [4]  Width [22]  Height [26]                             │
Line inspector, under Panel and Font:
│ Speaker (the tail points at their anchor) [Scratch Mina v]         │
│ Placed by hand: Place balloons keeps it      [Reset placement]     │
│ Covers a face, another balloon, or reads out of order: move it     │  (destructive)
│ ▸ Why here · cost 14.92                                            │
Canvas: faces filled magenta, bodies dashed, protected areas dashed white, anchors as green
dots with the speaker's name; while placing, "Click where X is in the art. Cancel" under it.
```

- The overlays reuse the two hues the user already chose for the mask editor: magenta for what
  must not be covered, green for a point the user set. A proposed anchor is a hollow green ring
  until confirmed, so "the app guessed" and "you said" never look alike.
- Dragging a balloon, or editing its box, rotation or tail, locks it: the line says so and Reset
  placement is the one way back. Place balloons keeps a locked box and redraws its tail at the
  speaker unless its tip was moved by hand.
- Flags that block a clean page (collision, overflow) are destructive with role alert; the
  others (no speaker, uncertain detection) are notices in foreground. The status line in the
  aside counts both kinds, so the page's state reads without selecting each line.
- The cost explanation is closed by default: it is for finding out why a balloon went somewhere,
  not product copy. It names the terms in words (face, body, balloons, tail, reading start).
- The speaker select says "No one named: no tail" rather than an empty option.
- At 400 px the Speakers and Balloons blocks are 334 px wide with nothing overflowing. Found in
  this pass and fixed: the Corners fields' screen-reader labels are absolutely positioned and
  took `<main>` as their containing block, so a selected panel made the whole document 2319 px
  tall and the page jumped when a control scrolled into view. The inspector is now `relative`.

## Comic phase 19.5: speaker staging

```
Who:      the solo creator whose two-person panels came out with the speakers on either side
To do:    say who stands right, see which panels were drawn the other way, mirror or keep them
Success:  a panel drawn as staged gets its tails with no anchor placed by hand
```

```
Scene inspector, under Time of day tags:
  Stands right → left
  [Hana] ⇄ [Mina]                      (laid right to left: the first stands right)
  "In speaking order: the first to speak stands right. Renders of two or more of them say it, so a
   change here makes those stale; balloons check it."   (or "Set here. …" [Reset to speaking order])
Panel inspector → Renders with, under the prompt:
  "Ends with the scene's staging: The girl with short black hair stands on the right; …"
   (or "No render hint: no hair tag left in monochrome tells Mina and Hana apart.")
Panel inspector → Speakers, under the detection line:
  "Staged against the scene: Mina stands left and Hana right, but the scene stages Mina right."
  [Mirror panel] [Render again] [Keep as drawn]
   (or "Staged as the scene: Hana, Mina, right to left.", "Staging not verified: …",
    "Kept as drawn: …" [Don't keep as drawn])
  Scratch Mina                     proposed: staging  [✓] [⌖] [×]
Panel inspector, after Speakers:
│ Mirror                                                             │
│ [thumb] The page shows the panel mirrored. Text, scars, parted     │
│         hair and handedness flip with the panel.                   │
│ [Before|After] [x] Mirror                                          │
Balloons status: "… · 1 panel staged against the scene · 1 panel with staging not verified"
Canvas and object list: the badge gains "staging"
```

- The chips run right to left because the page does: the order on screen is the order on the
  page, so "first speaker stands right" needs no translation. The ⇄ between two chips swaps
  them; a chip's arrow keys move it one place and keep the focus on it.
- Both flags are notices in foreground text, never destructive: a reversed panel still reads,
  it only needs its tails set by hand. The fixes sit under the notice, cheapest first: a mirror
  is CPU work under a second, a render is a GPU minute, keeping it is free.
- Mirror is a checkbox, not a button, since it is a state the panel stays in; turning it off
  shows the art as drawn at once and keeps the copy for Before/After.
- The hint gets its own line under the prompt because the prompt is clamped to four lines and
  the hint is its last words: the one part a person checks for is the part the clamp would hide.
- Found in the live check and fixed: before detection, the Speakers section said "not detected"
  twice (the detection line and phase 19's uncertain note, with a doubled full stop); it says it
  once now, and the staging line waits for the detection.

## Comic phase 23: Run to end

```
Who:      the solo creator who has a situation and a cast, and wants an episode in every format
To do:    run every stage in order, stop where their judgement is needed, fix what failed, resume
Success:  the exports download, and every stop said where to go and what to do there
```

The three views below are replaced by the run-first editor. See "Comic editor: run first"
further down.

```
Episode views: [Pages | Script | Run]   aside, in Pages and Script: "Paused for review at Layouts"
                                         (or "Running: Renders", "Run stopped: needs a fix") → Run
Run, left (400 px):
  Mode  [Review each gate | Run to end]
  "Pauses at the beats, page split, panels, layouts, renders and balloons: edit what is there,
   then Continue."   (or "Accepts each review as it comes. Creative choices stay as the stages
   make them; nothing is mirrored or redrawn on its own.")
  Exports  [x] PNG [x] PDF [x] CBZ [x] Layered
  ┌ Before it runs ─────────────────────────────────────────────┐
  │ GEMINI_API_KEY is not set: …                     (destructive, one line per blocking reason)
  │ 4 pages · 12–24 panels · 2 candidates each · 24 to render    │
  │ Face detail on · scene colours on · unifying pass on · upscale off · colour · script by Gemini
  │ About 43 min 35 s–105 min 21 s                               │
  │ ▸ By stage                                                   │
  │ layouts: Jev (Mica not adopted)                              │  (notices, foreground)
  └──────────────────────────────────────────────────────────────┘
  [▷ Run with review]  (or "Run to end"; disabled while blocked or a run is active)
Run, right (≤ 720 px):
  Paused for review at Layouts   Review · PNG, PDF, CBZ, Layered · estimated … · took 14 s · 5 jobs
                                                                     [▷ Continue] [⊘ Cancel]
  "Review it where it is edited, then Continue: what is in review there is accepted as it
   stands. Open Layouts"
  ┌ Beats          done                4 s     [Reopen review] [Reset to previous] [↗] ┐
  │ Layouts        to review           2 s                                         [↗] │
  │ Renders        stopped · 1쪽에서 멈췄습니다. '다시 시도'를 … (…)  [↻ Retry]     [↗] │
  │ Scene colours  waiting                                                             │
  └ …                                                                                  ┘
  To look at (the run did not stop for these)
  Balloons: Page 1, panel 1, line 1: its balloon has no tail …
```

- The Run view is a third view of the episode, not a dialog: a run takes an hour, and the
  user moves between it and the stages it pauses at. Open (and the ↗ on each gate row) goes to
  the view where that stage is edited: the script step, or the pages.
- Continue is the one primary action while paused; its label says it carries on, and the line
  under it says what Continue does to what is in review there (accepts it as it stands). Resume
  replaces it after a stop, a cancel or a restart; Retry on the failed row does the same thing,
  where the eye is.
- Reset to previous puts back what the stage replaced: a script document's earlier version, the
  frames this run's layouts replaced, each panel's previous render. A script stage shows it only
  when it kept an earlier version; on layouts and renders the server either puts it back or says
  in the error line why there is nothing to go back to.
- Blocking reasons are destructive with role alert; notices are foreground, never amber: the run
  went past them and they are for later, as the phase 19 status line treats them.
- The estimate is a range by stage and says its basis: before the panel script a page counts as
  3–6 panels, and the episode's own timings replace the measured priors once it has them.
- Starting a run saves the page draft first, as Unify and Export do, so the run never works
  from something other than what the user sees.
- The view tabs fit the 160 px aside at `px-2`; at `px-2.5` the third tab was clipped (found in
  the live check).
- A stage row that had nothing to do says why in its note ("1 panel already as sharp as drawn",
  "4 monochrome panels left as drawn"): a bare "done" next to a setting the user turned on reads
  as if the run ignored it (found in the live check).

## Comic editor: run first

```
Who:      a creator opening an episode for the first time, with a situation and a cast
To do:    write the situation, pick the cast, press 끝까지 실행, and fix single panels on the page
Success:  a first page exports without opening anything else; frequent edits are one tab away,
          everything else one fold away
```

This layout replaces the editor sketches in the phase sections above. Those sections still
describe what each control does, but the controls now sit in the settings column: three tabs for
frequent work and one 고급 fold for the rest (user, 2026-11-06). The phase 23
views `Pages | Script | Run` and the episode-wide `Detail faces`, `Scene colours`, `Unifying
pass` and `Keep poses in the pass` switches are gone.

```
│ ← 만화  비 오는 날의 재회                                        │ [고른 것 | 이 쪽 | 대본]    │
│ 상황                                                 109/2000   │  (sticky; always open     │
│ [situation textarea]                                            │   from lg, 440 px,        │
│ (하나 ×) (미나 ×) (+ 캐릭터)                                     │   scrolls on its own)     │
│ ┌ [▷ 끝까지 실행]  4쪽 · 컷 8개 · 약 1분 7초–4분 13초 ─────────┐ │  1컷 프롬프트             │
│ │ (running) 그리기 · 4/12단계 ▬▬▬▬▬──────          [⊘ 취소] │ │  [prompt textarea]        │
│ │ (done) 끝남 · 2분 16초  PNG: 1쪽 2쪽 … PDF CBZ 레이어      │ │  장면 [select]            │
│ └────────────────────────────────────────────────────────────┘ │  주요 인물 (하나 ×) (+)   │
│ [▣ 1쪽] [▣ 2쪽] …                       ↶ ↷ [저장] 저장됨 · 148판 │  색 모드 [select]         │
│ (inline ask while a run waits on this page)                     │  그릴 때 쓰는 것 …        │
│ [−] 100% [+] [⤢]                                                │  …                        │
│ ┌──────────── page canvas ────────────┐                         │                           │
│ └─────────────────────────────────────┘                         │ [⚙ 고급 ⌄] (closed)       │
│ ┌ 1컷 확정        [↻ 다시 그리기] [후보 고르기] [말풍선 고치기] ┐ │  실행 · 에피소드 · 장면과 │
│                                                                 │  시트 · 내보내기 · 고른 컷 │
```

- **Three regions, top to bottom:**
  - The situation, with its character chips. It edits the same beats input that
    the 대본 tab edits.
  - The one 끝까지 실행 control: start, the preflight's counts and estimate, the stage and step
    count with a bar while running, and the export links when the run is done.
  - The pages: the page tabs with thumbnails, undo, redo, save and the revision, then the
    canvas.

  On a wide screen the settings column sits on the right: 440 px, always open, scrolling on its
  own, with no summary to click. Below `lg` it stacks under the pages.
- **The run defaults to `to_end`.** 고급 › 실행 can switch it to `단계마다 검토`. That
  section also holds the export formats, the preflight defaults and notices, and each stage's
  `다시 검토` and `이전으로`.
- **A run waiting at a page gate asks on the page, above the canvas, with one 계속:**
  - Layout: a thumbnail of the chosen frames, the chooser and its confidence, `[이대로 계속]`
    and `[다른 레이아웃]`. The second button selects the 이 쪽 tab and opens the layout picker.
  - Render: a candidate picker for each panel in review on this page, and buttons to the other
    pages with panels to pick.
  - Balloons: one line, then 계속.

  - A candidate whose panel was edited since it was drawn can't be kept from the page, as in
    the panel bar (found in review).
  - 계속 at the render step stays disabled while a panel has no kept candidate, and the line
    beside it gives the count.
  - A run that stopped at renders asks the same way: `to_end` can't accept a group of
    candidates none of which could be scored, and the stop names no panel. The run control
    then shows `아래 쪽에서 후보를 고른 뒤 계속` instead of its own `다시 시도` (found in
    review).

  A script gate (beats, page split, panels) shows `대본 열기` beside 계속 in the run control,
  and that button selects the 대본 tab. A stop names its page or panel, and `보기` selects it; a
  panel also selects the 고른 것 tab.
- **Selecting a panel shows a bar fixed to the bottom of the page column:**
  - the panel number and its state;
  - `다시 그리기`, which shows the candidate estimate in its title;
  - `후보 고르기`, which opens the candidate picker in the bar;
  - `말풍선 고치기`, which opens each line's text, emotion and overflow warning, plus
    `말풍선 다시 놓기`;
  - `확정` while the panel is in review.

  The bar scrolls inside itself up to 60 % of the viewport height.
- **Canvas badges sit at each frame's bottom-left, and a finished panel has none.**
  - Balloons are placed from the top-right because the page reads right to left. A badge in
    the top-right corner, as in phase 2, covered them: `확정` on every finished panel, and
    `배치 확인` in the first-time run.
- **The settings column has two tiers, placed by how often a control is used** (user,
  2026-11-06). Seven equal folds hid the prompt behind the same click as polygon numbers.

  | Tier | Place | Contents |
  |---|---|---|
  | Tabs | 고른 것 | the selected panel's prompt, scene, cast chips, colour mode and continuation, its render record, crop, border and bleed, speakers; or the selected line or SFX |
  | Tabs | 이 쪽 | the page group, the layout line and picker, balloons, the page's object list |
  | Tabs | 대본 | the script editor |
  | 고급 | 실행 | the run's details and the episode's attention notes |
  | 고급 | 에피소드 | title, style tags (after the panel prompt, before camera and leads), Anima style LoRAs (generate-bar chips; episode strengths win over sheets; skipped on MOSS), colour mode, 컷 업스케일, limits |
  | 고급 | 장면과 시트 | scenes, location sheets with `시트 새로 고침`, the refresh review |
  | 고급 | 내보내기 | the export panel |
  | 고급 | 고른 컷 · n컷 | the selected panel's frame X, Y, width and height and its corners, mirror, own pass and per-panel upscale |

  - The tabs are a mode-switch, sticky at the column's top. 고른 것 is the default, and
    selecting an object on the page or in the object list selects it.
  - Every tab change brings the column back to the tab's first control if it starts above
    what is visible. This covers a click, the arrow keys and a selection. Otherwise a switch
    made deep in 고급 left the new tab hidden above (found in review). Below `lg`, a selection
    made on the page does not pull the editor down to the column.
  - 고급 is one fold at the column's bottom, closed by default. Its sections are headings, not
    folds of their own.
  - The pose strength, start, end, depth and line controls no longer exist; the hybrid
    workflow retired them, so nothing moved for them.

  A control that needs one of these selects its tab or opens 고급 at its section: `다른
  레이아웃`, a script gate, a stop's target, and the refresh review. Only the column scrolls.
  `scrollIntoView` also moved the app's header (found in the live check). The episode's
  attention notes have no opener; they are read in 고급 › 실행.
- **The removed switches** (user, 2026-10-31): Detail faces, Scene colours, Unifying pass and
  Keep poses in the pass. Each existed only to turn a phase default off, so episodes now run
  with the defaults.
  - An older episode saved with one of them off shows a single line in 고급 › 에피소드,
    for example `얼굴 보정 꺼짐 (이 에피소드) [켜기]`, which puts the default back.
  - The per-panel opt-outs stay: `원래 그림 쓰기` for the pass, `빼기` in scene colours and
    the pose `끔` segment.
  - `컷 업스케일` stays because it turns on a feature that is off by default.
- **Every comics screen reads in Korean:** the list, 장소, 레이아웃, 포즈 라이브러리 and the
  editor.
  - Left in English on purpose: text the backend sends. That covers preflight notices, run
    attention messages, pose reasons, layout hint notes, layout library descriptions and the
    scorer message. The backend was out of this change, as in developer mode.
  - Amended (user, 2026-11-08): the stop text of a render that stops the run is Korean
    (`runner.hybrid_stop`). It is the one backend text that tells the person which button to
    press, and the old English sentence was wrong after the frame redraw and the narrow-frame
    guard. Short sentences, one fact each, the button name first. It says what `다시 시도`
    and `다시 그리기` each do for this failure. One case: a people check failed with redraws
    left. Another: a frame's redraws are spent (`hybrid.FRAME_REDRAWS`), so 다시 시도 only
    rechecks the saved page. The last: Draw is refused (`hybrid_service.cramped`) until
    another layout is chosen in 이 쪽 › 레이아웃 고르기. The failure's own reason follows in
    parentheses, still English; the 2026-10-31 choice was about scope, not preference.
  - Also left in English: model and provider names, and prompt tags.
- **Reviewed against the five slop criteria:**
  - The `view` switch, the separate Export PNG button and the render and accept buttons
    repeated in the panel inspector are gone. Each did what another control already does.
  - The explanatory sentences under balloons, upscale, the unifying pass, locations, the pose
    library and the layout picker are gone.
  - Object list rows still truncate, with the full text in their title. They are an index, and
    고른 것 shows the whole text.

## Comic: cast stage

Who: a creator starting an episode without character sheets. To do: make and finish its cast
before writing the situation. Success: each finished slot is a character sheet bound as a lead.
This replaces the bare character chips in the run-first sketch above. Existing episodes without
cast slots retain their selected sheets. The PR #63 no-lead checks remain in the backend.

```text
← Comics · episode title
MOSS models · missing dependency / destination  [Install CharRef] [Recheck]
Cast                 Male [1]  Female [1]    Up to 8 total
Male baseline prompt   [solo, full body, standing, looking at viewer, white background, …]
Female baseline prompt [solo, full body, standing, looking at viewer, white background, …]
┌ Male · Name [____________]  Candidates [1–8] [Generate candidates] [Remove]
│ [candidate / seed] [candidate / seed] …
│ [chosen portrait]   Hair   [tags]
│                     Eyes   [tags]
│                     Outfit [tags]
│                     Body / other [tags]
│                     [Redraw with same seed]  0/4  [Save as sheet]
└ Sheet #id · bound as lead (after saving)
┌ Female · …
Situation [textarea]
[Run to end]
Page tabs · canvas · existing editor controls
```

The count row creates episode-owned slots, with one candidate by default. At most eight slots
and eight candidates per generation; GPU work uses the existing serial queue. The episode's
renderer draws every portrait: Anima receives its style tags and style LoRAs, while both MOSS
renderers use MOSS Base with style tags. MOSS style LoRAs are skipped as elsewhere in the editor.

Under the count row, two full-width 32 px inputs (label level above, body text, 500 characters)
hold the episode's baseline prompts: 남 기본 프롬프트 and 여 기본 프롬프트
(`EpisodeSettings.male_baseline` and `female_baseline`). Both default to `models.REFERENCE`,
`solo, full body, standing, looking at viewer, white background, simple background`, and an
episode saved before them reads that default. They are draft settings saved with the episode, as
the style tags are, and are disabled while the beats are accepted or a run is active.
`cast_stage.image_request` joins style tags, the gender tag (`1boy, male focus` or `1girl`), that
gender's baseline, then the appearance tags, for every candidate and same-seed redraw. Panels,
face correction and the hybrid page path never read them. The negative prompt stays the model
default and is not shown here.

Either MOSS renderer shows dependency recovery above the cast, using the existing card, button
and typography tokens. The card names missing models and the running backend's resolved
destination. Install is explicit, with byte progress, failure and retry; Recheck also handles
external installation or removal. New candidates, redraws and Run to end stay disabled until
readiness is confirmed. Existing candidate selection, sheet saving and document edits remain
available. Dependency blockers and slot-selection/sheet-save blockers stay separate.

Picking reads the existing appearance route. All tags stay editable in four groups; unclassified
tags stay in body/other. A group edit requires a same-seed redraw before sheet saving. The queue
tags the new picture, and the editor reads its appearance again, including after reload. Four
redraw attempts are allowed per slot across picks and new candidate batches; failed attempts count.

Saving calls `POST /characters`, uses the chosen picture as reference 1, and creates the sheet
and slot binding in one transaction. A retry returns the saved sheet; leaving the editor cannot
interrupt the binding. Duplicate-name errors appear at the name field. Saved slots are read-only except
for removal; removal keeps the sheet in Characters. Cast changes stop when beats are accepted
or an episode run is active. The beats form takes lead IDs in slot order, and unfinished slots
show their own blocking message before the no-lead check.

Reuse the existing dark neutral palette, 14/20 controls, 12/16 labels and notes, 8 px within
groups, 16 px between slots, 12 px card padding and 10 px card radii. Candidate buttons wrap;
the chosen portrait and groups stack on narrow screens. All inputs have labels, selection uses
`aria-pressed`, errors use `role=alert`, and asynchronous progress uses `role=status`.

Requests belong to the local episode captured when the panel mounts. Metadata writes are
serialized and revision-checked. A screen generation token discards late results and prevents
dependent writes after retirement; already accepted queue jobs keep their ordinary assets.

Looks is deliberately absent. After two labelled same-seed comparison grids, the person chose
to remove it: ordinary and attractive did not separate reliably. The comparison record is in
[cast-stage verification](docs/verification/cast-stage.md).

## Developer mode

```
Who:      the developer measuring a model choice, not the creator making images or comics
To do:    run the pose benchmark or the Jev/Mica layout comparison without them sitting among the working screens
Success:  normal mode never shows either screen, and developer mode shows nothing else
```

```
Normal:    studio  갤러리 · 만화 · 캐릭터 · LoRA · 모델 · 설정            status   [개발자]
Developer: studio  포즈 벤치마크 · 레이아웃 비교                          status   [개발자 ■]
```

- One switch at the right end of the header (`role="switch"`, filled while on) swaps the nav for
  the other list. The two lists are constants in `src/views.ts`; they are the whole mechanism,
  with no runtime check of which screen belongs where. A test asserts they share no entry.
- Each mode keeps its own last screen, and the mode, like the view, is kept in session storage, so
  a reload stays where it was and switching back lands on the normal screen that was left.
- The Comics tab row drops Layout chooser and Pose benchmark (phase 12 and 15 sketches above show
  them there): `Episodes · Locations · Layouts · Pose library`. The two screens are unchanged
  otherwise and fill the main area with the Comics shell's padding.
- Both screens read in Korean. Reviewed against the five slop criteria (scattered information,
  truncation, two buttons for one function, explanatory prose, a toggle that should be a
  default): the explanatory sentences shrink to facts ("약 3분", "보정 20 / 시험 100으로 나누고
  주석을 잠금"); the panel lines and sample captions wrap instead of truncating; table cells stay
  on one line (Korean broke mid-word) and the table scrolls; the fetch command and an exclusion
  reason are each said once; every extractor that can run starts ticked.
- Left in English on purpose: text the backend sends (bucket labels, the selection reason,
  blockers, why Mica cannot be adopted, exclusion reasons), since the benchmark and comparison
  endpoints were out of this change; model and extractor names; prompt tags in the panel lines.

## Panorama still editor

The Panorama route uses the existing graphite palette and controls. New scene, selection, save,
copy, linked copy and history sit above the editor. From 1280 px the camera and unfolded previews
sit beside a 352 px inspector; narrower windows stack them. Number inputs remain 112 px wide.
The previews keep their image aspect ratios and never stretch into the inspector.

The unfolded view handles painting, masks and erase; the camera view handles look-around.
Captures remain selectable after reopening. Native generation jobs show their result and one
reinsertion action, tied to the capture that submitted them. Linked copies display their source;
camera framing stays local while unchanged scene objects follow that source. Missing models lead
to the existing Models screen. Tooltips carry instructions; the visible controls use short labels.

## Colour

Chosen by the user (2026-09-24): monochrome graphite. The images are the only colour on screen;
the primary action is off-white rather than a hue, so nothing in the chrome competes with a
generated image. Measured contrast: foreground on background 19:1, muted labels on card 6.9:1,
button text on primary 14:1. The job chip's progress fill is primary at 25% so it reads against
the card without becoming a second accent.

Phase 5 adds the one hue the chrome has, and only inside the mask editor (user, 2026-09-25):
magenta for the painted area, at 50% over the image. Anime images almost never contain it, so
the mask reads as "not the picture" over white clothes, sky and skin alike. Rejected: cyan
(calmer, but melts into blue skies and hair) and white (keeps the monochrome, but vanishes on
light backgrounds). SAM's dots are green (include) and red (exclude), each ringed in the
background colour so they hold on any image.

Rejected: graphite with an indigo accent (makes Generate and progress pop, but adds a hue next
to every image) and warm dark with amber (cosier, but a tinted background skews judging cool
images).

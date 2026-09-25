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
typography:
  family: '"Geist Variable", sans-serif  # bundled via @fontsource, works offline'
  levels:
    title: { size: 16px, line: 24px, weight: 600 }
    body: { size: 14px, line: 20px, weight: 400 }
    control: { size: 14px, line: 20px, weight: 500 }
    label: { size: 12px, line: 16px, weight: 500 }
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
components:
  gallery-grid: { layout: justified rows, row-height: 240px, aspect: natural }
  generate-bar: { position: bottom, max-width: 960px }
  detail-drawer: { side: right, width: 420px }
  job-chip: { height: 28px }
  ratio-chip: { height: 28px, selected: primary fill }
  lora-chip: { height: 28px, strengths: inline number inputs }
  lora-card: { min-column: 240px, preview-aspect: '4:5' }
  expand-toggle: { variant: 'ghost, secondary when on', aria-pressed: true }
  expand-selects: { provider-width: 320px, model-width: 256px }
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
┌──────────────────────────────────────────────────────────┬──────────────┐
│ studio                         ● ready · sage · RTX 3080  │              │
├──────────────────────────────────────────────────────────┤  detail      │
│                                                          │  drawer      │
│   gallery grid, newest first, infinite scroll            │  (on click)  │
│                                                          │              │
│             [job chip ▓▓▓░ 60% ✕] [job chip queued ✕]    │  image       │
│   ┌──────────────────────────────────────────────────┐   │  parameters  │
│   │ prompt ...                                        │   │  copy to bar │
│   │ size ▾  steps  cfg  seed  batch  negative ▸ [Gen] │   │              │
│   └──────────────────────────────────────────────────┘   │              │
└──────────────────────────────────────────────────────────┴──────────────┘
```

- Reading order: the prompt is where the hand goes, so it gets the widest field and first focus;
  numeric knobs sit on one line under it because they change rarely.
- Progressive disclosure: the negative prompt is collapsed (it has a good default). The knobs
  (steps, CFG, sampler, scheduler, shift, seed, batch) stay visible because they are small and
  read at a glance; they are drawn from the pipeline's request schema, so their order is the
  schema's and new fields appear without frontend work.
- Leftover whitespace (design pass step 5): above the bar with few images there is nothing worth
  putting; it stays empty. An empty gallery says one line and points at the prompt.
- The generate bar floats over the grid's bottom edge with a max width; the grid scrolls under it
  and gets bottom padding equal to the bar height so the last row is reachable.
- Job chips sit directly above the bar: they are the consequence of pressing generate, so they
  appear where the eye already is. No chips when nothing is queued or running.
- The drawer overlays from the right and closes with Esc or the close button. The gallery keeps
  its scroll position.

## Typography

Four levels, one meaning each, measured in the browser (design pass step 3). Geist is bundled
with the app, so nothing is fetched at runtime inside Tauri.

| Level | Use | Never used for |
| --- | --- | --- |
| title 16/24 600 | Drawer heading, app name | Values |
| body 14/20 400 | Prompt text, input and select values, parameter values | Labels |
| control 14/20 500 | Button labels | Content |
| label 12/16 500, muted colour | Field labels, parameter keys, chip text, status line | Content the user typed |

Numbers (steps, cfg, seed, progress) use `tabular-nums` so they do not jitter while updating.

Phase 2 adds no level (measured: the gallery and LoRA views together use exactly these four).
A LoRA's name on its card and in the drawer is content, so body; ratio chips, LoRA chips, tag
suggestions, the family badge, rank/alpha and training tags are labels; "Use" and "Set as
preview" are controls (shadcn's `sm` button is 12.8px, so it gets `text-sm`).

## Grid

Justified rows (phase 2): each tile's `flex-grow` is its `w/h` and its `flex-basis` is
`w/h · 240px`, so every row fills the width at about 240px high and each image keeps its own
shape. A trailing filler with `flex-grow: 10` keeps a short last row from stretching. Reading
order stays newest first, left to right, and infinite scroll still appends. This replaces the
TanStack Virtual masonry phase 1 anticipated: CSS keeps reading order and needs no library.
Virtualisation waits until it is measured to be needed.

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

## Generate bar, phase 3 (Expand)

```
│ locked tags (optional): masterpiece, score_7, @artist, …        │
│ idea, in any language …                                         │
│ [Gemini (sends the idea to Google) ▾] [Default (…) ▾]           │
│ …LoRA chips, ratio row, knobs…        Negative ▸  ✦ Expand [Gen] │
```

- "Expand" is a toggle button next to "Negative": both are ways of changing what the prompt
  box means, and neither is a number, so they sit apart from the knobs. On, it takes the
  secondary fill and `aria-pressed`.
- While on, the prompt's placeholder says it holds the locked tags, and the idea box and the
  two selects appear directly under it. That is where the hand already is, and the order matches
  how the prompt is assembled: locked tags first, then what the LLM writes from the idea.
- The provider labels say what leaves the machine. A provider that is not ready is disabled in
  the list with its reason, and the reason also shows in destructive text next to the selects
  while it is chosen. The provider list is re-read each time it opens, so starting Ollama needs
  no reload.
- Off keeps the idea, provider and model in the bar; only an enabled Expand is sent.
- Generate needs the idea while Expand is on, and the prompt while it is off.

Detail drawer: "Expanded from" follows the copy button: the idea (body), its English
translation (body, muted) when one ran, `provider · model · variant n` (label), fixed tags as
`from → to` and dropped tags with their reason, each introduced by a label. "Expand again"
(secondary, below "Copy parameters") puts the locked tags and the idea back into the bar. The
parameter list leaves out `origin` and `expand`, because a stored image always has
`expand: null` and its prompt is already the assembled one. No new type level.

## LoRA screen

"Gallery / LoRAs" in the header switch the main area (view state, no router). Cards in a grid
(min 240px): preview (pinned image, else the newest image that used the LoRA, else a
placeholder), name, a badge (`2.9B` or `base → remapped`), rank/alpha, TE, a favourite star,
a trigger-word field (saved on blur or Enter) and the top training tags. "Use" adds a chip and
returns to the gallery. Files that cannot be used (Wan, SDXL, unsupported variants) sit in a
collapsed section, dimmed, each with its reason. The detail drawer lists an image's LoRAs with
"Set as preview".

## Colour

Chosen by the user (2026-09-24): monochrome graphite. The images are the only colour on screen;
the primary action is off-white rather than a hue, so nothing in the chrome competes with a
generated image. Measured contrast: foreground on background 19:1, muted labels on card 6.9:1,
button text on primary 14:1. The job chip's progress fill is primary at 25% so it reads against
the card without becoming a second accent.

Rejected: graphite with an indigo accent (makes Generate and progress pop, but adds a hue next
to every image) and warm dark with amber (cosier, but a tinted background skews judging cool
images).

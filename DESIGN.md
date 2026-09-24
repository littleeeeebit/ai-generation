---
name: studio
colors: {}  # decided in design-pass step 4
typography:
  family: 'system-ui, "Segoe UI", sans-serif'
  levels:
    title: { size: 16px, line: 24px, weight: 600 }
    body: { size: 14px, line: 20px, weight: 400 }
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
  gallery-grid: { min-column: 220px, aspect: natural }
  generate-bar: { position: bottom, max-width: 960px }
  detail-drawer: { side: right, width: 420px }
  job-chip: { height: 28px }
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
- Progressive disclosure: the negative prompt is collapsed (it has a good default). Steps, CFG,
  seed and batch stay visible because they are small and read at a glance.
- The generate bar floats over the grid's bottom edge with a max width; the grid scrolls under it
  and gets bottom padding equal to the bar height so the last row is reachable.
- Job chips sit directly above the bar: they are the consequence of pressing generate, so they
  appear where the eye already is. No chips when nothing is queued or running.
- The drawer overlays from the right and closes with Esc or the close button. The gallery keeps
  its scroll position.

## Typography

Three levels, one meaning each. System font: the app runs offline inside Tauri, so no web fonts.

| Level | Use | Never used for |
| --- | --- | --- |
| title 16/24 600 | Drawer heading, app name | Values |
| body 14/20 400 | Prompt text, input values, parameter values | Labels |
| label 12/16 500, muted colour | Field labels, parameter keys, chip text, status line | Content the user typed |

Numbers (steps, cfg, seed, progress) use `tabular-nums` so they do not jitter while updating.

## Colour

Not decided yet: step 4 of the design pass.

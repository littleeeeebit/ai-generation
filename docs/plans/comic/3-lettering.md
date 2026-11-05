# Phase 3 — Korean lettering, emotion shapes and SFX

Goal: produce readable Korean dialogue and SFX with emotion-driven vector shapes and matching preview/export typography.

Prerequisite: [Phase 2](2-editor-state.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Korean horizontal eojeol wrapping; default 40 characters/bubble and 3 bubbles/panel; editable SVG; OFL fonts; normal, shout, thought, whisper and narration styles; vector SFX.

## Verified facts (2026-09-27)

- [Google Fonts OFL sources](https://github.com/google/fonts/tree/main/ofl) include Noto Sans KR, Black Han Sans, Gaegu and Gowun Dodum. Pin exact font files and OFL texts during implementation.
- [resvg_py](https://pypi.org/project/resvg_py/) renders SVG on the backend. Its [API](https://resvg-py.readthedocs.io/en/latest/api.html) accepts explicit `font_files` and `skip_system_fonts`. Sharing fonts does not alone prove matching line layout; phase checks measure it.

## Scope

In: Text measurement, eojeol wrapping, font fit, style mapping, shape interiors, editable bubble/SFX controls and canonical SVG generation.

Out: Automatic panel placement until phase 19; generated balloon outlines until phase 20.

## Repository changes

```text
backend/studio/comic/lettering.py    layout, shapes and SVG fragments
backend/studio/comic/render.py       canonical SVG composition
backend/studio/comic/models.py       line/style/limit schemas
backend/studio/api/comic.py          lettering preview response
frontend/src/comic/EpisodeEditor.tsx text/style inspector
frontend/src/comic/PageCanvas.tsx    SVG refresh and hit regions
assets/comic/fonts/                  four fonts, notices and manifest
backend/tests/test_comic_lettering.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Fix the font and emotion mapping

Use Noto Sans KR for normal/narration, Black Han Sans for shout/SFX, Gaegu for thought and Gowun Dodum for whisper. Pin a fixed weight/instance and identical bytes on both sides. Pass the exact files to resvg with `skip_system_fonts=True` and `text_rendering="geometric_precision"`; do not depend on CSS font embedding being understood by the backend. Browser SVGs embed those font bytes and wait for readiness. Normal uses ellipse+tail, shout a deterministic jagged outline, thought cloud+small circles, whisper dashed ellipse, narration a rounded rectangle without tail. Store style overrides separately from the emotion default.

### 2. Lay out Korean safely

Normalize text to NFC and count Unicode code points after normalization, including spaces and punctuation. Default limits are 40 and 3; settings permit 1–200 characters and 1–8 bubbles. Preserve explicit newlines. Greedy wrapping splits at whitespace eojeol boundaries; an unbreakable long eojeol shrinks with the font and reports overflow at the minimum instead of silently splitting Hangul syllables or clipping. Measure with the bundled font using installed Pillow, verify RAQM capability, and emit explicit line positions. Fit by binary search, default 38 output-pixel font size, minimum 24, with proportional preview scaling.

### 3. Use the actual interior

Rasterize only temporary geometry masks for distance transforms; keep authored lettering as SVG. Compute the largest valid text rectangle around the distance-transform maximum, with a padding inset of 8% of the shorter bubble dimension. Exclude tails from the interior. Auto-grow within a panel where possible; unresolved overflow is an editable validation error. Use the same layout response for preview and export. Wait for font load; avoid independent Konva.Text wrapping.

### 4. Complete SFX and editing

SFX has text, font, position, rotation, size, fill, stroke and z-order. Limit text length and SVG attributes, reject URLs and markup, and escape all text. Provide editable line text, emotion, font override, bubble size and rotation with reset-to-default. Export keeps text and explicit tspans in SVG; rasterize only when producing PNG/PDF/CBZ.

## Request, response and stored shapes

```text
Line {id, speaker_ref?, emotion:normal|shout|thought|whisper|narration, text}
Bubble {id, line_id, mode:vector, box:[x,y,w,h], tail?, style_overrides:{...}}
Sfx {id, text, box, rotation, font_id, font_px, fill, stroke, stroke_px}
POST /comics/{id}/lettering-preview
  {expected_revision, page_id, draft_lines?, draft_bubbles?}
→ {svg, objects:[{id, interior, line_boxes, font_px, overflow}], font_manifest_hash}
```

Preview is read-only and debounced; save validates the whole document. Do not log dialogue.

## Checks

### Automated

Check mixed Hangul/Latin/punctuation, NFC composition, explicit newlines, 40/41 character boundaries, long eojeol, multiline thought/shout shapes and XML injection. Assert all line boxes lie inside the computed interior or have an explicit overflow error. Use synthetic golden geometry, not machine-dependent full-image snapshots.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Edit one scratch page with all five emotions and one rotated outlined SFX. Drag/resize bubbles, enter a long Korean eojeol, fix the reported overflow, reload and export. Compare text line count and bounds at 2400-pixel output scale; tolerate at most one pixel rounding, no clipping or missing Hangul glyphs.

## Exit criteria

Korean wrapping, emotion defaults and manual overrides survive saves. Preview and backend output agree within the stated tolerance. Overflow is visible and cannot silently ship.

## Risks

Pillow/browser/resvg shaping may differ. Explicit lines, fixed fonts and measured placement are mandatory; if tolerance fails, correct canonical positioning before shipping rather than maintaining separate layout algorithms.

## Outcome (2026-09-27)

### As built

| Item | What it is |
| --- | --- |
| Fonts | `assets/comic/fonts/manifest.json` pins four OFL-1.1 files by source repository, commit, path and SHA-256, each with its own licence text (`OFL-<Family>.txt`, also hashed): Noto Sans KR Regular (notofonts/noto-cjk@165c01b), Black Han Sans, Gaegu and Gowun Dodum Regular (google/fonts@23e54b5). Noto Sans KR Bold is gone: no style uses it. `lettering.manifest_hash()` is returned with every preview |
| Schema | `schema_version` 3. A panel owns its `lines` (`{id, speaker_ref?, emotion, text}`, at most 8); a bubble draws one line (`line_id`, `mode: vector`, `box`, `tail?`, `rotation`, `style_overrides: {font_id}`), and lines and bubbles on a page are one to one (a line no bubble draws is refused: the export would leave it out). An SFX is `{text ≤ 12, one line, x, y (its centre), rotation, font_id, font_px 24–400, fill, stroke (#rrggbb), stroke_px 0–60, behind_bubbles}`. Episode `settings {max_chars 40 (1–200), bubbles_per_panel 3 (1–8)}`. Phase 2 episodes are upgraded at startup: each old bubble becomes a normal line of the panel holding its centre (the first panel with room when that one is full); breaks past the tenth are folded (`_v3_text`: blank parts dropped, the rest joined by spaces, at most 79 characters) and the episode's `max_chars` rises to its longest upgraded line; an SFX break becomes a space; SFX `size` becomes `font_px` with a proportional outline. An upgraded episode is always valid and savable |
| Counting | `models.length`: code points after NFC, spaces and punctuation included, explicit breaks not counted. Checked on save (422 naming page, panel and line), never while typing |
| Measuring | fontTools advances from the pinned files, not Pillow/RAQM: every character gets an explicit x in its own `<tspan>`, so no shaper decides a position and the browser and resvg draw the same glyph places. Characters a style's font lacks (Black Han Sans and Gaegu have no `…`) fall back to Noto Sans KR in their own run; a character no font has is saved but refused at export (`lettering.undrawn`) |
| Drawn size | Fonts draw a syllable at different sizes for one px size. `Font.size` is the geometric mean of the ink boxes of `SIZE_SAMPLE` (the most frequent Korean syllables), in em: Noto Sans KR 0.82, Gowun Dodum 0.80, Black Han Sans 0.74, Gaegu 0.59. `text_px(panel, font_id)` scales the range by the fallback's size over the font's (never below 1), so every emotion reaches one drawn floor. Live, a thought in Gaegu at the 24 px floor read as speech at 17 px |
| Wrapping and fit | Greedy at whitespace eojeol boundaries, explicit breaks kept, Hangul never split. Integer binary search from 38 px down to 24 (times the panel's scale and the font's drawn-size factor); when nothing fits, the box is scaled up (binary search, 12 steps) within its panel's bounds and its own box; when that fails too, the line is drawn at 24 px on its own lines, visibly past the balloon, and flagged `overflow` |
| Interior | The body outline (tail excluded) is filled into a mask of at most 512 px on its long side, padded by one empty sample so an edge-touching shape still has an edge; `cv2.distanceTransform`, then the largest rectangle containing its maximum, inset by 8 % of the shorter side |
| Shapes | normal: ellipse, tail as a wedge of the outline to the tip; shout: a deterministic spiked outline; thought: a scalloped cloud, the tail as three shrinking circles; whisper: the ellipse dashed (`14 10`); narration: rounded rectangle, never a tail. A tip inside the balloon draws no tail |
| SVG | `render.page_svg` draws panels, then the SFX marked `behind_bubbles`, the bubbles, the other SFX in list order. Fonts are subset per page with fontTools into `@font-face` data URIs for the browser; resvg gets the full files (`font_files`, `skip_system_fonts`, `geometric_precision`). All text and attributes are escaped; colours are validated `#rrggbb` |
| Preview | The existing `POST /comics/{id}/preview {page}` (not a separate `/lettering-preview`) now also returns `objects: [{id, kind, box, rotation, interior, line_boxes, font_id, font_px, overflow, grown}]` and `font_manifest_hash`; the SVG is drawn from the same layouts. Export refuses a page with an overflowing line or a character no font draws (the unfinished message says which and how to fix it); saving it is allowed |
| Frontend | Object list: lines grouped by panel (`p.n · text`, the emotion or `overflow` at the right end); an add button per panel with room. Line inspector: text with count/limit, fit status (`Fits at N px · balloon grown to fit` or the overflow alert), emotion segments, panel (moves the line), font override with the emotion's font as default, box, rotation, tail (none for narration), Reset style, Delete line. SFX inspector: text, font, X/Y/size/rotation, fill and outline colours, outline px, Behind the balloons. Canvas hit regions follow the preview's boxes and rotation; bubbles and SFX drag, resize and rotate; an overflowing balloon has a destructive ring. Episode limits sit under the page list |

Style overrides hold the font only: the plan names no other override, and shape follows emotion.
Z-order is list order plus `behind_bubbles`, not a free index.

### Measured in the app

Scratch data dir under the session scratchpad, backend on 8766, Vite on 5173, a synthetic panel
image imported per panel; every line and sound typed by the agent.

| Item | Value |
| --- | --- |
| Preview (layout, shapes, interiors, font subsets, SVG), 5 lines + 1 SFX | 145–157 ms per call, 6 calls |
| Export PNG, 1702 × 2400 | 1.7–1.9 s per page, 3 calls |
| Browser SVG vs exported PNG, ink bounds per line box at output scale | 8 lines in both; worst difference 1 px (three lines off by 1, five exact), rotated normal balloon (14°) and SFX (−20°) included |

Flow in Chrome: five lines on a two-panel page, one per emotion (normal, shout, thought with its
tail, whisper, narration): each drew its shape and font at 38 px. The sound `쾅!` at −20° with a
yellow fill and red outline, then resized on the canvas (120 → 280 px). The normal balloon
dragged (X 58 → 43.9 %, Y 8 → 11.4 %) and rotated 14° by its handle; the text turned with it. A
39-character eojeol in the shout balloon fit at 24 px by growing the balloon; at 69 characters
(limit raised to 80) it overflowed: red ring, `overflow` in the list, "Does not fit even at 24 px
… Export is blocked" in the inspector. Save with the limit back at 40 was refused ("page 1,
panel 1: line 2 has 69 characters; the limit is 40"); at 80 it saved, and Export PNG was
refused with the overflow message. Shortened to `으아아악! 거기 서!`: saved (rev 6), exported.
After a reload the lines, emotions, rotations, the SFX colours and the limit were as saved. The
export, looked at crop by crop: every Hangul glyph drawn, nothing clipped.

Found and fixed during the run: the save/export note under the toolbar was squeezed to one line
over the next heading when its text wrapped (a `min-h-4` flex child of the scrolling inspector
shrank); it no longer shrinks. A line added to a full panel was placed below the panel; it now
stops at the panel's bottom edge.

Tests: backend 371 passed (`test_comic.py` 37, `test_comic_lettering.py` 20: NFC counting, 40/41
limits and the settings bounds, emoji refused (at export since review round 3), mixed-script and long-eojeol wrapping, fallback
runs, line boxes inside the interior for every emotion, the ellipse interior against its axes/√2,
shapes and tails, shrink → grow → overflow, overflow blocking export, rotation, SFX attribute
validation, markup escaping, behind-bubbles order, and the export's ink inside its line boxes
±2 px for every emotion); frontend 37 passed.

### Review (PR #23, four rounds)

- Round 1: a valid phase 2 bubble with more than ten breaks, or an SFX with a break, stopped
  startup in `recover` (the v3 validators refuse both). Breaks past the tenth became spaces.
- Round 2: that let `가` + 210 breaks become 201 characters, still stopping startup. `_v3_text`
  drops the blank parts past the tenth break and joins the rest (at most 79). Also: `addLine` put
  a balloon left of a panel narrower than balloon plus inset; the inset stops at the panel edge.
- Round 3: an upgraded line past the default 40 refused every later save; by the user's choice
  the upgrade raises the episode's `max_chars` to its longest line. A line no bubble drew passed
  validation and was left out of the export; lines and bubbles are now one to one.
- The three upgrade findings were one family: an upgraded episode must be valid and savable.
  Every save rule was checked against phase 2; the glyph check (phase 2 had none) would have
  refused saves of an upgraded line with an emoji, so it moved to the export gate before the
  next round.
- Round 4: no new findings.

Final: backend 372 passed, frontend 37 passed. Live, on a scratch data dir with seeded schema-2
episodes: the backend started with each case; `가` + 210 breaks opened as `가` and nine breaks;
40 one-character lines upgraded to a limit of 69 and saved; a line without a bubble got 422; a
line with 😀 saved and its export was refused naming the character.

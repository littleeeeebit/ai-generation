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

# Phase 8 — Monochrome prompt resolution

Goal: make monochrome a complete prompt-resolution option that removes colour tags after all prompt sources and expansion have been merged.

Prerequisite: [Phase 7](7-script-panels.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Colour default; monochrome adds `monochrome, greyscale, screentone` and removes every colour tag by dictionary match from prompts, expansions and sheets; monochrome skips scene colour matching.

## Verified facts (2026-09-27)

- [cast.py](../../../backend/studio/pipelines/cast.py) can inject character tags and [engine/llm.py](../../../backend/studio/engine/llm.py) can expand prompts. Filtering only the typed panel prompt misses both.
- [Anima prompt implementation](../../../backend/studio/pipelines/anima_base.py) uses the studio’s weighted prompt syntax. Filtering must preserve its valid structure.

## Scope

In: Versioned colour dictionary, syntax-aware tag filtering, all comic prompt paths, mode switching and deterministic grayscale output safeguard.

Out: A learned colour classifier, automatic recolouring of old colour renders without explicit rerun.

## Repository changes

```text
backend/studio/comic/prompts.py      final monochrome resolver
backend/studio/comic/colour_words.json versioned dictionary
backend/studio/comic/models.py       mode and resolver version
backend/studio/comic/render.py       grayscale output safeguard
frontend/src/comic/EpisodeEditor.tsx colour mode and removed-tag preview
backend/tests/test_comic_prompts.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Define dictionary semantics

Match normalized complete colour words and explicit compounds in parsed tag leaves, case-insensitively, never arbitrary substrings. Include basic colours, gray/grey variants, light/dark compounds, multicolored/colorful and hair/eye/clothing colour constructions. Keep the dictionary inspectable and versioned. `blue hair` is removed as a whole tag; unrelated words containing `red` are retained. Structural wrappers with no leaves are removed cleanly.

### 2. Filter at the final boundary

Resolve sheets/scene/extra tags, complete expansion once, then filter the final positive prompt and face/detail/unify/generated-balloon positive snippets before any Anima submission. Preserve weights/schedules for retained tags using the existing parser or a narrow parser-aware traversal. Add the three fixed mono tags once and set `expand: null` on the concrete request. Do not leave nonempty character IDs that re-add colours. Record removed tags, dictionary version and resolved prompt. Negative prompts may retain prohibitions against colour; they are not positive colour directives.

### 3. Make mode changes explicit

Mode is an episode default with panel override only if the user explicitly edits that setting; a mixed episode must label overrides. Switching mode invalidates affected render/post/export stages. Original sheet text and Korean dialogue remain unchanged. Post-processing skips LAB matching in mono and applies deterministic grayscale conversion to final panel pixels after any generative pass so coloured residuals do not escape into exports.

### 4. Explain the actual resolved input

Show a compact removed-tags list and final prompt preview in the inspector. Let the user edit tags or switch mode; do not silently fall back to colour if a parser fails. Invalid weighted syntax gets the existing validation error.

## Request, response and stored shapes

```text
EpisodeSettings {colour_mode:"colour"|"monochrome", ...}
ResolvedPrompt {positive, negative, expand:null, characters:[],
  mono:{enabled, dictionary_version, removed_tags:[]}}
```

Use the normal episode PATCH and render-run endpoints; no separate monochrome service or model is needed.

## Checks

### Automated

One parametrized resolver check covers plain/weighted/scheduled tags, multiword colour tags, substring false positives, Unicode normalization, expansion, lead/location/extra tags and every later prompt-purpose enum. Assert Korean lines and source sheets remain identical. Pixel checks verify equal RGB channels after the output safeguard.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. In a scratch episode give a lead blue-hair tags and a location red-light tags, enable expansion, switch to monochrome and inspect the resolved input. Render and export, verify no positive colour tags remain and final pixels are grayscale. Switch back to colour, confirm only affected renders become stale, and rerender one panel.

## Exit criteria

Monochrome consistently handles all positive prompt layers, preserves user source data and produces monochrome panel pixels. Future comic prompt paths must use this resolver.

## Risks

A dictionary cannot understand every implied colour concept. The user explicitly selected dictionary matching; document its exact coverage and rely on the final grayscale safeguard rather than claiming semantic completeness. Avoid damaging weighted prompt syntax.

## Outcome (2026-09-27)

### As built

| Item | What it is |
| --- | --- |
| Dictionary | `comic/colour_words.json`, `version` 1: 70 single words (basic colours, grey/gray, metals and gems used as colours, blonde/brunette/redhead, the -ish forms, colorful/multicolored/rainbow/pastel, heterochromia) and 10 phrases ("two tone", "gradient hair", "spot color", …). A tag leaf is split into NFKC-casefolded letter runs; it names a colour when one run is a word or a phrase's runs follow in order. `blue hair`, `light blue eyes`, `two-tone hair` and `redhead` go whole; `bored`, `shredded`, `greyhound`, `redo` stay. `monochrome` and `greyscale` are not in it |
| Resolver | `prompts.finalise(positive, mode, purpose) -> Final {positive, mode, purpose, removed}`. Colour returns the prompt unchanged. Monochrome walks the top-level pieces (`,`, or `.` before a space or the end, so a caption's sentences are pieces), recurses into `(body)` / `(body:w)` groups keeping each weight, drops a group left empty, drops and records a colour leaf, keeps escapes (`\(`), then puts `monochrome, greyscale, screentone` first, each once. `Purpose` is `render · face · unify · balloon`; only `render` exists today. Unbalanced parentheses raise `prompts.Syntax`, which the render path returns as the panel's validation error, in monochrome only |
| Mode | `EpisodeSettings.colour_mode` (default `colour`), `Panel.colour_mode` (`null` follows the episode; only the user sets it); `prompts.colour_mode(p, es)` picks. `input_hash` adds the dictionary version for a monochrome panel and the expansion settings when on, so every existing colour hash is unchanged and a switch stales exactly the panels whose mode changed. `page_hash` adds the monochrome panel ids, so a switch stales that page's export |
| Final boundary | `service.resolved` joins leads, scene, extras and panel prompt as before, then finalises. `start_render` sends the result with `characters: []` and `expand: null`; the snapshot (`SNAPSHOT_VERSION` 2) records `colour_mode`, `mono {enabled, dictionary_version, purpose, removed_tags}`, `characters`, `expand` and `expanded` |
| Expansion | Chosen by the user during this phase: `EpisodeSettings.expand {provider, model}` (off by default, the model checked against the provider's allowlist). `comic.render` expands once with the resolved tags locked and the panel's own prompt as the idea (`anima_base.expand`, the t2i path's function moved out of the class), finalises the result again, sends t2i with `expand: null`, and `service.record_expansion` writes the sent prompt and the added removed tags to the snapshot and the step's request hash |
| Pixels | `render.greyscale(png)` converts to L (LA with alpha); `page_svg(…, grey=ids)` applies it to each monochrome panel's art before the page is drawn, for the page SVG, the preview and the PNG export. The stored render is left as generated |
| Sources | Sheets, scenes, extras, the panel's prompt and Korean lines are never written; the filter works on the resolved copy only. Negative prompts are not filtered |
| API | `EpisodeSettings` via the normal save; the preview takes optional draft `settings` and returns per panel `colour_mode`, `removed_tags` and `expand` |
| Frontend | Left column "Renders": Colour / Monochrome switch, the override count, "Expand prompts" with provider and model. Panel inspector: "Colour mode" (As the episode (X) / Colour / Monochrome, "· this panel only" when set), "Monochrome removes …", the expansion note, "Last render sent, expanded" from the snapshot; override badges "mono" / "colour"; a monochrome thumbnail is greyscale. `doc.ts` sends the mode and expansion in render inputs and the conflict diff |

### Measured in the app

Scratch data dir under the session scratchpad (only the Anima weights and the tag dictionary
linked in), backend on 8765, Vite on 5173, driven over CDP. Character "Scratch Hana" (`1girl,
hana, long blue hair, red eyes, white shirt, black skirt`), location "Scratch alley" (`alley,
night, red neon light, puddles, colorful signs`), scene 1 lighting `red light, (rim
lighting:1.1)`, time `night`; episode "Scratch mono alley", page 1's panel prompt `1girl,
standing, looking back, (smile, blue eyes:1.2), cowboy shot`, page 2's `1boy, sitting, park
bench, reading book, yellow scarf, autumn leaves`. Every tag written by the agent.

| Step | Result |
| --- | --- |
| Colour preview | "Renders with" the full prompt, blue and red tags included |
| Episode → Monochrome, Expand prompts on (Gemini, default model) | "Monochrome removes blue eyes · long blue hair · red eyes · white shirt · black skirt · red neon light · colorful signs · red light"; `(smile:1.2)` and `(rim lighting:1.1)` kept their weights |
| Render page 1 (job 1) | 65 s queue to image, including the first model load and the Gemini call; 1.0 MP, 30 steps, cfg 4.5, euler / sgm_uniform. The expansion's own `blue eyes`, `black hair` and the caption sentence "A young girl with blue eyes and dark hair …" were removed; the sent prompt starts `monochrome, greyscale, screentone, 1girl, …` and names no colour. Raw render: channel spread up to 19 (mean 1.67); after the safeguard 0 |
| Export page 1 | 1702 × 2400 PNG, maximum channel spread 0 |
| Page 2 panel → Monochrome override, render (job 2) | 32 s; `yellow scarf` removed; label "Colour mode · this panel only" |
| Episode → Colour, save (rev 10) | page 1 stale and its export stale; page 2 kept "to review · mono"; the left column "1 panel keeps its own mode" |
| Render page 1 again (job 3) | 34 s, colour, the full prompt; back in review |
| Export both | page 1 maximum spread 255 (3,183,484 coloured pixels); page 2 spread 0 |

Found and fixed during the run: the left column's fieldset took its min-content width and the
provider select pushed it wider than 160px (`min-w-0`, selects at full width); the Colour /
Monochrome switch was 155px in the 145px column at 1024 and 1280px (it now fills the column).

Tests: `test_comic_prompts.py` 11 new, 27 cases (the parametrized resolver: plain, weighted,
nested, bracket text, compounds, false positives, Unicode, escapes, captions, mono tags once;
every purpose; unbalanced syntax; the dictionary; a monochrome render with unchanged sheets, panel
prompt and Korean line; extras; a mode switch staling only its panels and the export; the draft
preview; greyscale determinism; exported grey pixels; an expanded render filtered after
expansion). `doc.test.ts` 1 new. Gate: backend 441 passed, frontend `npm test` 41 passed, `tsc
-b` clean, oxlint no new warnings.

### Deliberate cuts

- `black` and `white` are colour words, so `white shirt`, `black skirt` and `black hair` go in
  monochrome, and so does `white background`. The plan's dictionary matching has no exception
  list; a tag the user wants kept can be reworded (`dark skirt`) or its panel set to colour.
- The studio has no schedule syntax (`[a:b:0.5]` is plain text to Anima), so brackets are
  matched as text: `[blue hair]` is removed with its brackets.
- Scene colour matching (LAB) does not exist until phase 17; monochrome skipping it lands there.
  Likewise the face, unify and balloon passes (phases 14, 18, 20) must call `finalise` with their
  purpose; the greyscale safeguard runs when the page is drawn, after any of them.
- Old colour renders are not recoloured; a switch marks them stale for an explicit rerender.
- A new page cannot be previewed before it is saved (existing behaviour, not this phase's).

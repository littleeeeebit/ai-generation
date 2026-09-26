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

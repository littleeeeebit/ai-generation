# Phase 7 — Page split to panel script

Goal: complete the third script call with renderable panels, stable extras, Korean dialogue, SFX and valid continuation links.

Prerequisite: [Phase 6](6-script-pages.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Three calls: beats → page split → panels; lines written with script; Korean dialogue; default 40 characters/bubble, 3 bubbles/panel, schema rejects/regenerates; extras fixed within episode; scene lighting; continuation only same scene/shot/angle.

## Verified facts (2026-09-27)

- [anima_base.py](../../../backend/studio/pipelines/anima_base.py) and [cast.py](../../../backend/studio/pipelines/cast.py) enforce the existing cast/render limits.
- [control_extract.py](../../../backend/studio/pipelines/control_extract.py) uses explicit pose data, not a natural-language shot recognizer. Script fields must become deterministic tags and selectors in later phases.

## Scope

In: Complete panel schema, scene and extra catalogs, bounded whole-episode response, third gate and manual JSON correction.

Out: Automatic layouts/render orchestration; more than three leads in one panel; model-generated freeform tools.

## Repository changes

```text
backend/studio/comic/script.py       Panels schema, semantic validation
backend/studio/comic/prompts.py      closed shot/angle tag mapping
backend/studio/recipes/comic.py      comic.panels
frontend/src/comic/ScriptEditor.tsx  panels/lines/extras inspector
backend/tests/test_comic_script.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Define references and closed fields

Use catalogs of scenes and extras, with stable IDs and fixed extra appearance tags. Each panel names a scene, ordered cast refs, shot size, angle, action, composition, English visual tags, Korean lines and SFX. Closed shot sizes are close_up, bust, cowboy, full_body, wide; angles eye_level, above, below, dutch. Map them to maintained Danbooru snippets in one dictionary. Separate camera angle from size. Up to three lead sheets may appear per panel; extras are descriptive tags, not extra character-sheet slots.

### 2. Validate the entire story

Require each page’s target panel count, unique IDs, known speakers present in the panel, bounded text, finite SFX styling hints and complete scene references. Count NFC code points using phase 3. A `continues_from` target must occur earlier in reading order, be the same scene/shot/angle and exist; reject cycles, future refs and cross-scene links. Extras’ tags are defined once, with no per-panel conflicting identity override.

### 3. Keep this one logical generation call

Send the full accepted split and bounded context once, with one schema-repair retry. Estimate prompt and worst-case output tokens before dispatch using configured provider limits; reject requests that cannot fit with a message to reduce panel counts or select a capable provider. Never truncate a script or silently turn the three-call design into per-page calls. Maximum 16×8 panels is a schema ceiling, not a promise every local model can generate that response. Preserve response budget metadata for measurement.

### 4. Expose the final script gate

Display scene/extra catalogs, panel cards, lines, SFX and continuation links. JSON edits run both structural and cross-reference validation. Accept creates or updates manual page/panel documents using stable IDs and marks affected downstream work stale. Dialogue edits alone follow the narrow lettering invalidation path.

## Request, response and stored shapes

```text
PanelScript {id, page_id, order, scene_id, cast_refs:["lead:1","extra:e1"],
  shot, angle, action_tags, composition, visual_tags, emphasis:0..1,
  continues_from:null|panel_id,
  lines:[{id,speaker_ref?,emotion,text}], sfx:[{id,text,rotation_hint?}]}
Script {beats, page_split, scenes:[{id,location_id?,lighting_tags,time_tags}],
  extras:[{id,name,tags}], panels:[PanelScript]}
POST /comics/{id}/runs {expected_revision,request_id,stage:"panels"}
```

Schema references are model keys mapped to server UUIDs after validation. Existing line limit settings are snapshotted into the call.

## Checks

### Automated

Test 41-character and fourth-bubble rejection/defaults, editable limits, unknown/off-panel speaker, continuation cycles/future refs, same-scene mismatch, repeated extra identity and response-budget rejection before transport. Verify all three script calls retain Korean text and retain the prior accepted script after two invalid responses.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Generate panels for the scratch 4-page split, inspect the scene and extras catalogs, edit a Korean line and SFX, then Accept. Enter a cross-scene continuation link and verify it cannot save. Change limits and regenerate to see them enforced. Render one manually selected panel to prove the script produces a concrete existing Anima request.

## Exit criteria

The three-stage script path finishes an editable, validated episode with no unresolved references. All render and lettering inputs are explicit; oversize requests fail before spending model work.

## Risks

A long local response can exceed output limits even with sufficient context. Preflight and explicit failure are required. Valid schemas do not guarantee compelling dialogue; the gate allows revision without rerendering unaffected images.

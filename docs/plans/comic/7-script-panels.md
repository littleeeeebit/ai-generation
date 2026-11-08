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

## Outcome (2026-09-27)

### As built

| Item | What it is |
| --- | --- |
| Closed fields | `models.Shot` (close_up, bust, cowboy, full_body, wide) and `models.Angle` (eye_level, above, below, dutch); `prompts.SHOTS` / `prompts.ANGLES` are the one tag dictionary (`upper body`, `cowboy shot`, `from above`, `dutch angle`; eye level adds nothing). A page panel gains `shot`, `angle` and `extras` (up to 3); `prompts.resolve` joins camera, leads, extras, location, then the scene's light and time |
| Catalogs | `models.Extra {id, name (Korean, one line), tags}` on `Script.extras`, at most 12, a name or id defined once (casefolded). Scenes are the phase-4 `Scene` |
| Panel schema | `PanelScript {id, page_id, order 0–7, scene_id, cast_refs (lead:<sheet id> / extra:<id>, at most 3 of each, unique), shot, angle, action_tags, composition, visual_tags, emphasis 0–1, continues_from, lines (phase-3 Line), sfx (at most 2, text ≤ 12, rotation_hint ±45)}`; `PanelsScript {version 1, scenes (1–32), extras, panels (1–128), source_snapshot_hash}` on `Script.panels`, every id unique |
| Whole-script check | `script.check_panels(doc, split, limits, leads)`: pages of the split, known scenes, cast held by the episode, the episode's line limits (NFC code points, lines per panel), speakers in the panel's cast, each page's exact panel count ordered 1 to N, at most 8 sounds a page, and `continues_from` naming an earlier panel of the same scene, shot and angle (so no cycle or future link). Reasons are field paths |
| Model call | `script.generate_panels`, the third use of the one-repair runner. `panel_messages` sends every page (side, turn, panel count, beats, summary, emphasis, hook), the beats, characters `c1…`, the episode's extras `x1…`, locations `l1…` and the line limits. `build_panels` maps keys to UUIDs: page panels, lines and sounds keep their ids by position, scene i keeps the episode's scene i id, a listed extra keeps its id and tags, a new one gets a new id |
| Budget | `script.budget(snap, provider, local_context)`: prompt tokens counted from the real messages, the answer at worst from every field's bound (one token per non-ASCII character, three ASCII characters per token). Gemini holds 1,048,576 in and 65,536 out; a local model `STUDIO_LOCAL_CONTEXT` (default 32768, sent as Ollama `num_ctx`). Over it: 422 before any job is queued, naming the panel count and the way out; the figures ride on the run (`budget`) |
| `comic.panels` | `ComicPanels(ComicBeats)`: the same queued JSON-only job, local offload and `free_gpu`, stage `panels`, the budget in the job's meta |
| Stage state | `script.panels {run_id, accepted {hash, revision, pages}, replaced}`; `PREV` chains panels to the split as the split is chained to the beats, so a split edit sends the panels back to review |
| Accept | `service.panels_plan` writes each script panel into the frame with its id: the three tag fields as the prompt, leads and extras from the cast, scene, camera, lines (a new line gets a balloon at the panel's top right, a dropped line loses its balloon). The page's sounds become the script's: a kept id keeps its place and style with the new text, a new one is placed in its panel. Scenes and extras are written by id; then the phase-3 lettering check and `bind` run on the result. A render whose resolved prompt changes reads stale; a line edit alone leaves it current |
| API | `POST /comics/{id}/runs` `stage: panels, input {provider, model}` (422 without an accepted split or over budget); `PUT /comics/{id}/panel-script` (422 with field paths); `POST /comics/{id}/stages/panels/accept`. `EpisodeDoc.script` gains `panels`, `panels_hash`, `panels_status`, `panels_edited`, `panels_run`, `panels_replaced`, `panels_errors`, `panels_plan` |
| Frontend | `ScriptEditor.tsx`: a third stage, `PanelsStage` on the shared `useStage`, with the budget line, replaced scripts, Write by hand (`handPanels`: the split's panels on the episode's frames, one scene) and `PanelCards` (scene and extra catalogs, page sections, cards with camera, cast, tags, continuation, line and sound inputs) or JSON. `doc.ts` carries `shot`, `angle`, `extras` and sends them in render inputs |

### Measured in the app

Scratch data dir under the session scratchpad, backend on 8765, Vite on 5173. Sheets "Scratch
Sua", "Scratch Minho" and "Scratch cafe"; episodes "Scratch rain panels" (4 pages) and "Scratch
hand panels" (1 page); every situation, line and hand edit written by the agent.

| Run | Result |
| --- | --- |
| Gemini `gemini-3.5-flash-lite`, split 3/4/4/4, limits 40 / 3 | 15 panels in 17.2 s over 2 calls (the first answer gave an unknown shot, repaired); in 1,487 + 1,534, out 2,802 + 3,048 tokens against a budget of 1,827 prompt + 12,888 answer at worst. 1 scene, no extras, 15 lines (longest 21), 6 sounds |
| The same, limits 25 / 1 | 8.8 s, one call; budget 1,866 + 10,863; every panel at most 1 line, longest 18 |
| The same, after the name fix below | 9.1 s, one call; answer 2,883 tokens; lines at most 15 characters; no name in any English field |
| Render of page 1, panel 1 (bust, eye level, Sua, scene 1) | `t2i.anima` 848×1232, 30 steps, cfg 4.5, euler / sgm_uniform: 65 s queue to image, 17 s of it the first model load; the image matches the tags (short brown hair, chin on hand, rainy café window) |

Flow in Chrome: Script → Panels → Generate panels; the catalogs read "Scene 1 · Scratch cafe ·
window light, soft lighting, gloomy · rain, afternoon" and "Extras: None". Page 1 panel 1's line
became "비가 그칠 생각을 안 하네… 민호는 언제 와?" and its sound "쏴아아"; Save (rev 10; the
generated draft went to Replaced panel scripts), Accept (rev 11): page 1's panels held their
prompts, camera, leads and scene, 15 lines with 15 balloons, the page's sounds the script's. In
JSON a second scene on page 1 panel 2 with `continues_from` panel 1 was refused: "panels.1.
continues_from: page 1, panel 1 has another scene, shot or angle; …"; Revert. Pages → Episode
limits 12 was refused on save (a line already there has 25 characters, the phase-3 check), 25 / 1
saved (rev 12); the form then read "at most 25 characters and 1 per panel", and Generate again
held to it. Accept, Pages → panel 1 → Render gave the image above. In JSON an extra "카페 점원"
("1girl, ponytail, apron, white shirt") added to panel 2's cast, first twice: refused, "an extra
is defined twice: each has one id, one name and one set of tags"; once: saved, shown in the
catalog and the card's cast, accepted, and panel 2's "Renders with" read "cowboy shot, 1boy, …,
1girl, ponytail, apron, white shirt, cafe, …". A replaced draft's Open loaded it as unsaved
JSON, Accept hidden; Revert. "Scratch hand panels": beats, split (2 panels) and panels all
written by hand; Write by hand gave one scene and both panels on the page's frames; a Korean
thought line added, saved, accepted: Pages showed the balloon in panel 1. 400px same-origin
iframe: `scrollWidth` 400 = its width in List and JSON.

Found and fixed during the run:
- The Accept note disappeared on the first card edit and shifted the cards under the pointer; it
  now stays while the draft is edited.
- Gemini wrote the characters' names into `composition` ("sua sitting on the right side"), which
  Anima reads as noise and which says nothing about who is who. A rule in the system prompt alone
  did not stop it; repeated beside the character list ("the English fields call them by what they
  are, the girl or the boy, never by name"), the next run had none.
- Write by hand stayed enabled during a run in all three stages; it is disabled with the rest.
- An error without a field path (a rule over the whole document) was labelled `beats:` in every
  stage, a phase-5 leftover; it now shows as its sentence.
- At 400px the three-stage switch wrapped each label onto two lines inside its 28px track; the
  labels no longer wrap, and below 640px they drop the status.

Not a bug: the Pages canvas stayed white for a while after switching views. Chrome throttles the
automated background tab (100 ms timers ran once a second), and the canvas paints on the next
frame; the preview request itself took 25 ms.

Tests: `test_comic_script.py` 26 (7 new: the closed fields, limits at 40 / 41 characters and 3 /
4 lines with edited limits, unknown and off-panel speakers, a panel count off its page, future,
cyclic and cross-scene continuations, an extra defined twice or over a listed key; the budget refused
before anything is sent, for Gemini's output and a local context; a generated script accepted and
written into the pages with resolved prompt tags, a render kept by a line edit and made stale by
an angle edit, and a split edit sending the panels back to review; hand edits checked whole with
field paths and a limit change caught, then enforced on regeneration with the repair naming it;
two invalid answers keeping the accepted script; an oversized local request refused with no
`/api/chat`; a local call asking for `num_ctx` 32768). Korean is asserted in all three calls.
Backend 414 passed; frontend `tsc -b` clean, `npm test` 40 passed, oxlint has no finding in the
touched files. Ruff: the touched files pass.

Review round 1 (PR #27):
- `panels_plan` refused a page only when a script panel's frame was missing, so a frame added in
  Pages, or two frames swapped, after generation left an accepted page that no longer read as its
  script. It now writes a page only when its frames, in reading order, are the script's panels.
  Live: on "Scratch hand panels" a third frame added and saved; Panels read "page 1 has 3 frames
  that do not read as its 2 script panels; …", and after a line edit (rev 9) "It cannot be
  accepted as it stands" with Accept hidden. A test covers a swap and an added frame, and fails
  with the old check.
- The budget counts a scene per panel, but an answer could list up to 32 scenes whatever the
  panel count. `build_panels` now refuses a scene no panel is in, so an answer never holds more
  scenes than the budget counts; hand edits may still keep spare scenes, as Pages may.

Review round 2:
- The budget counted the first call's prompt, but a repair call adds the refusal reasons, and
  `check_panels` can give one per panel. A repair now sends at most 8 reasons of 240 characters
  (`script.repair`, shared by all three calls, "and more of the same kind" after them), and the
  budget's prompt is the repair call's: the messages and the longest repair, about 1,850 tokens
  more. Live: the 2-panel hand episode generated again in 3.0 s, "Budget: 3,107 prompt + 3,632
  answer tokens at worst".
- `lead:01` and `lead:1` were two cast refs for one sheet: saved and checked as different, then
  refused only at Accept as a lead named twice. A lead ref is now `lead:` and an id without a
  leading zero. Live: the JSON with both was refused at `panels.0.cast_refs.1`.
- Both findings were the budget's, so before round 3 the rest of it was followed too: the draft's
  keys had no bound, and the per-panel and per-field frames (80 and 20 tokens) were guesses. Keys
  and closed fields in the draft are now at most 12 characters, and each frame is measured from a
  draft object with its keys, closed fields and numbers at their longest, indented as deep as it
  sits (panel 171, line 39, sound 29, scene 42, extra 26 tokens). A test builds the largest valid
  answer for 2 × 2 panels (every field at its bound, 12 free extras, indented): 5,762 tokens; the
  budget gives 5,898, where the old constants gave 5,056. Live: the 15-panel episode generated
  again in 7.6 s, first answer valid, "Budget: 3,877 prompt + 13,013 answer tokens at worst".
Each fix, taken out, fails its test.

Review round 3: the English fields accepted Hangul, which costs a token a character where the
budget prices English at a third of one. Chosen by the user (2026-09-27) over pricing all text as
Hangul, which would have pushed the default 4-page script past a 32k local context: in a model
answer, the tag fields, composition, keys and closed fields are plain ASCII, as Danbooru tags are;
anything else is refused and repaired ("English only (ASCII): Korean belongs in names, lines and
sounds"), and the prompt says so. Hand edits in JSON are not restricted. A test puts one Hangul
character into a tag field, a scene's time, an extra's tags and a key of the largest valid answer;
each is refused, and nothing is refused with the check taken out. Live: the 15-panel episode
generated again in 8.3 s, one call, nothing refused, no non-ASCII in any English field. The last
free text followed, a line's: its explicit breaks (up to 10) are not counted characters, so the
line frame is now measured with them (39 → 46 tokens); the largest-answer test runs at 8 lines a
panel with 10 breaks each, where the old frame falls short (7,478 against 7,528; now 7,702).

Review round 4: a break may come as CRLF (`Line` turns it into LF before counting), four JSON
characters rather than two. The line frame is measured with CRLF breaks (46 → 53 tokens) and the
largest-answer test writes them: 7,742 tokens against a budget of 7,926; priced as LF, 7,702.

Review round 5: no new findings, merge allowed. Gate: backend 415 passed, frontend `npm test` 40
passed, `tsc -b` clean.

### Deliberate cuts

- On an accepted page the sounds are the script's: a sound added in Pages and not in the script
  goes on the next accept. The Accept note says the sounds are written.
- Scene and extra ids are kept by position (scene i keeps scene i's id) and by listed key, not
  matched by content; a regenerated script that lists its scenes in another order gives scene 1's
  id to what is now its first scene, and the renders of the panels there read stale.
- A page whose frames no longer match the split's panel count is not written; the plan names the
  problem and asks for frames to be added or removed in Pages first.
- A new balloon goes to the panel's top right, as a line added by hand does; placement is phase 19.
- Speaker, emotion, camera, cast, scene and continuation are edited in JSON; the cards edit the
  line and sound texts.
- Lowering the limits under the lines already on the pages is refused by Pages (phase 3), so a
  tighter limit needs the long lines shortened first.
- The budget bounds an answer's content, not its formatting: it assumes JSON indented by at most
  2 spaces a level, numbers of at most 20 characters, Hangul written precomposed (NFC, as a
  line's length counts it) and no string escapes other than a line break's (`\uXXXX` for a
  character a model can write plainly is not priced), and its token rate (a Hangul character
  a token, three ASCII characters a token) is an aggregate estimate, not a tokenizer; a real
  tokenizer spends more on digits and less on English words.
- A model answer's English fields and keys are ASCII only, so an accented tag ("pokémon") is
  written "pokemon"; hand edits are not restricted.
- No local-model panel run was made: the VRAM of `num_ctx` 32768 was measured for this default
  (6.05 GiB Gemma-4-E4B, 8.49 GiB Qwen3.5-9B, 1.1 GiB desktop), and the context reaching Ollama is
  under test.

## Settled craft changes (2026-11-08)

When the repaired answer still breaks a craft rule, `script.settle_craft` changes the panel script
itself instead of refusing it. It returns the settled script and a list of `models.CraftChange`.
Each change holds `panel_id`, `page` and `panel` (1-based, reading order), `field` (`shot`,
`angle`, `emphasis`, `continues_from`), `before`, `after` and `rule` (`opens_wide`, `shots`,
`close_ups`, `dominant`, or `continuation` for a dropped link). A field changed more than once
records its first and last value and the rule behind the last; a field that ends where it began
records nothing. `build_panels(..., settle=True)` stores the list as `PanelsScript.settled`. A
script that needed no repair stores `[]`.

No check and no run stage reads the record, so a changed shot stays editable and Run to end never
stops on one. `doc.settledLine` words each change as one Korean line, such as
`3쪽 2컷: 구도를 클로즈업에서 가슴 위로 바꿨습니다 (말하는 클로즈업이 연달아 나오지 않도록)`, using the
shot and angle names the panel cards use. The lines appear in the script stage (컷 대본, as
`SettledNotices` above the craft report) and in the run panel's 살펴볼 것 list under 컷 대본.

Stored, the record leaves every panel script document: the episode's script, each panel run's
result and each kept script. It is held in the stage state's `sfx.settled` by document name, as
prose and settings are, because the phase 19.5 reader forbids the field. It is given back on read,
and a document the old reader writes without it keeps what was held. A document hashes the same
whether it comes from a run's stored result or from the loaded script (`service.raw_hash`), with
the later-added fields dropped while empty. So a generation that needed no repair, or has no
staging, is still recognised as generated. Its first hand edit then keeps it in the 바뀌기 전
list as generated.

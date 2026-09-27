# Phase 5 — Situation to story beats

Goal: enter a situation and chosen leads, generate editable story beats, and accept them before any page or image work runs.

Prerequisite: [Phase 4](4-locations.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Situation plus character sheets as input; Gemini default, selectable allowlisted local models; three calls beginning with beats; each call has a review gate; default 4 pages, maximum 16.

## Verified facts (2026-09-27)

- [engine/llm.py](../../../backend/studio/engine/llm.py) has Gemini structured parsing and Ollama schema parsing, plus local GPU unload. Its image-prompt translation path must not rewrite Korean dialogue.
- [settings.py](../../../backend/studio/settings.py) defines Gemini and uncensored local allowlists. Reuse those configured IDs; do not introduce an unverified model list.

## Scope

In: Typed comic generation through existing transports, situation/cast form, first structured call, retry/error policy and beats gate.

Out: Page split until phase 6; panel dialogue until phase 7; additional text-generation providers.

## Repository changes

```text
backend/studio/engine/llm.py         reusable typed generation method
backend/studio/comic/script.py       Beats schema and prompt
backend/studio/recipes/comic.py      comic.beats job
backend/studio/comic/service.py      script run/gate persistence
frontend/src/comic/ScriptEditor.tsx  situation and beats editor
backend/tests/test_comic_script.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Extract the shared typed transport

Expose a small `generate_structured(messages, model, schema)` method using the existing Gemini/Ollama implementations, including existing timeout/cancel handling. Keep expansion and translation callers behaviourally unchanged. Comic messages explicitly request Korean narrative text and English image tags only where the schema asks for tags. Do not pass comic input through image-idea translation.

### 2. Define bounded beats

Input is situation (1–2000 code points), selected lead IDs (episode can contain more than three, later capped per panel), optional locations, page count and line limits. Capture display names and descriptive sheet tags in the run snapshot. Generate 5–15 beats with stable server-assigned IDs, summary, scene hint and dramatic purpose. Do not require a model to invent trustworthy UUIDs. Reject empty/duplicate model keys and unknown cast references.

### 3. Run and gate

Register `comic.beats` using the normal queue so local generation cannot overlap Anima. JSON-only jobs persist the validated result through `ctx.with_store` and return `[]`; they must not fabricate image Artifacts. Offload the image engine before Ollama, unload local LLM on exit including errors. Successful response enters review. Accept advances eligibility for page split. One schema-repair retry includes concise validation errors; exhausted retries leave the prior accepted script intact. Transport failures have an explicit Retry action and no silent provider switch. Record provider/model and usage without logging prompts.

### 4. Make JSON editing first class

Show a readable beat list and a JSON editor with field-path errors. Manual creation remains possible without a model key. Editing accepted beats invalidates page split and descendants. Changing only the title does not.

## Request, response and stored shapes

```json
POST /comics/{id}/runs
{"expected_revision":7,"request_id":"uuid","stage":"beats","input":{"situation":"비 오는 카페에서 두 친구가 만난다.","page_count":4,"lead_ids":[1,2],"provider":"gemini","model":"configured-allowed-id"}}
```

`Beats {version:1, beats:[{id, summary, scene_hint, purpose, cast_refs:[]}], source_snapshot_hash}`. The model schema uses short keys; the server maps them to UUIDs before storage. Run response uses the shared `{run_id,job_id,revision}` envelope.

## Checks

### Automated

Stub both transports and test schema enforcement, Korean text preservation, retry count, unknown lead, provider error and failed-job cleanup. Existing image translation tests must still pass. Assert no automatic Gemini fallback from an explicitly local run.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Click Comics → Script, enter an agent-written situation, choose scratch leads and Gemini, Generate beats, edit one beat and Accept. Repeat using an installed allowlisted local model only after the memory estimate; verify the GPU is released before a manual panel render. If a provider is unavailable, exercise the UI error with a stub and record the real live-provider check as outstanding, not passed.

## Exit criteria

The first of the three script calls works with a review gate, editable JSON, bounded repair and stable storage. The manual workflow remains usable when providers are unavailable.

## Risks

Local model schemas vary in reliability. Preserve failed validation messages without replacing accepted work. A source-level adapter review does not verify credentials, provider availability or local memory use.

## Outcome (2026-09-27)

### As built

| Item | What it is |
| --- | --- |
| Typed transport | `Expander.generate_structured(messages, provider, model, schema)` returns `(parsed or None, usage)`; `expand` and `video_prompt` call it and behave as before. Usage is `{provider, model, seconds, tokens_in, tokens_out}`, logged without prompts. Nothing in it translates |
| Beats schema | `models.Beat {id, summary, scene_hint, purpose, cast_refs}` and `Beats {version: 1, beats (1–15), source_snapshot_hash}` on `Script.beats`. Generation asks for 5–15; a hand-written document may hold fewer |
| Model schema | `script.Draft`: loose strings with short keys the model makes up (`b1`…) and lead keys the prompt gives (`c1`…). `script.build` refuses a wrong count, an empty or repeated key, an unknown lead key and anything `Beats` refuses, all reasons at once; it then assigns UUIDs and maps lead keys to sheet ids |
| Input and snapshot | `script.BeatsInput {situation (1–2000 NFC code points), page_count, lead_ids (up to 8), location_ids (up to 8), provider, model (allowlist)}`. The named sheets are bound into the episode's copies first; the snapshot holds names and tags from those copies plus the line limits, and its digest is the run's input hash |
| `comic.beats` | A queued JSON-only job in `recipes/comic.py`. Local: Anima is offloaded before the call and `free_gpu` runs on every exit. One repair message lists the refused reasons; each call's usage and `refused` reasons are kept on the run. A provider error or a second refusal fails the run through `service.fail_run`; the stored beats stay. No provider switch |
| Stage state | `script.beats {run_id, accepted {hash, revision}, replaced}`. `replaced` keeps, newest first and up to 10, every document a generation overwrote and every generated draft overwritten by hand, with its source (`written`, `generated`, `accepted`) and time; a document kept twice moves to the front. A result replaces the beats only while its run is current, its snapshot still hashes the same and nobody changed the beats since it started; otherwise the run is `stale` with its `result` kept. One beats run at a time (422 while one runs) |
| API | `POST /comics/{id}/runs` with `stage: beats, input`; `PUT /comics/{id}/beats` (422 carries field paths such as `beats.0.summary`); `POST /comics/{id}/stages/beats/accept` with the `beats_hash` read. `EpisodeDoc.script`: beats, `beats_hash`, `beats_status` (`empty` / `review` / `accepted`), `beats_edited`, the latest run, `beats_replaced` |
| Frontend | Episode editor `Pages · Script` switch; both views stay mounted, so unsaved text in either survives it, and Ctrl+Z undoes page edits only in Pages. Replaced beats listed under the run row, each with Open. `ScriptEditor.tsx`: situation with a code-point counter, pages, leads (up to 8), location toggles, provider and model (`LlmPicker`, extracted from `ExpandControls`), Generate, a stage row with cancel, Retry, the refused reasons of a repaired run, and a stale run's "Open that result in JSON". Beats as a list or as JSON with Save, Revert and path errors beside Save; Accept at the right of the status line |

Page split eligibility is `beats_status == "accepted"`. Any change to accepted beats, by hand or by
a new generation, returns them to review; a title-only save changes nothing.

### Measured in the app

Scratch data dir under the session scratchpad with only `anima-2.9b-diffusers` linked into its
`models/` (never `loras/`), backend on 8765, Vite on 5173. Sheets "Scratch Sua", "Scratch Minho"
and "Scratch cafe", and every situation, written by the agent.

| Run | Result |
| --- | --- |
| Gemini `gemini-3.5-flash-lite`, 2 leads + 1 location, 4 pages | 5 beats in Korean, 4.5 s over 2 calls (the first answer refused and repaired), 401 + 431 tokens in |
| Local Gemma-4-E4B Q4_K_M (5.9 GiB file) | 10 beats, 38.1 s, 1 call, 1,699 tokens out; peak VRAM 5.87 GiB, back to the 1.2 GiB desktop baseline when the job ended, Ollama `/api/ps` empty |
| Panel render right after the local run | 61 s including the first Anima load; the image matches its prompt; the manual workflow is unchanged |
| Local cancel, then Retry | Cancelled after 10 s (before the model call); Retry wrote 9 beats in 16.6 s, peak 6.08 GiB |
| Gemini with an invalid key (backend restarted with a scratch key) | Run failed with the HTTP 400 text shown in full, Retry offered, the accepted beats untouched, no local call |

Flow in Chrome: Comics → episode → Script; typed the situation, added both leads, toggled the
location, Generate beats → review. JSON: a blank summary gave `beats.0.summary: must not be
blank` beside Save; a real edit saved; Accept → accepted. Generate again with Local → "Changed
since accepted"; Pages → panel prompt → Render; back to Script, cancel ✕, Retry, Accept. A second
episode with no model: Write by hand, Revert, Save, the list showing lead names from the cast ids,
Accept.

Found and fixed during the run:
- Errors showed above a 24-row JSON editor, out of view from Save: Save and its errors now sit
  above the text.
- A failed run's reason was cut to the 28px row: the row says "Failed" and the full reason wraps
  under it.
- A repaired run kept no trace of why: each call's `refused` reasons are now stored and shown.
- The model label was a truncated repository path, "Edited since accepted" was wrong after a
  regeneration, and the transport said "gemini expansion failed" for a script call; all reworded.
- Generate again silently dropped hand-edited beats. The run now keeps what it replaced; live,
  Retry over the hand-written episode wrote 5 beats in 4.1 s, the two hand-written beats opened
  from the run, and Save brought them back, reading accepted again (the same document).

Review round 1 (PR #25):
- Kept on each run, replaced beats were reachable only through the latest run: hand-written →
  generated → generated (or any failed or cancelled run between) lost the hand-written ones. They
  now live in the stage's `replaced` list (the user chose a short history over one slot or a
  confirmation). Live: hand-written → Gemini → cancel → Gemini listed the draft and the
  hand-written beat; Open and Save restored it, and the draft it overwrote joined the list.
- Switching Script → Pages → Script unmounted the script editor and dropped a typed situation or
  JSON draft; both views now stay mounted. Live: the situation, a JSON draft and an unsaved page
  edit all survived the switch, and Ctrl+Z in Script left the page edit alone.

Review round 2: kept mounted, the situation form no longer re-read a newer run (one started from
another tab while Pages was shown). The form now holds a draft only once typed in and otherwise
shows the latest run's input. Live: a run posted by another client while the episode sat on Pages
showed its situation and 3 pages on switching to Script; a typed draft still survived the switch.

Review round 3: a successful submit dropped the draft unconditionally, losing an edit typed while
the request was pending and a draft typed before Retry (which sends the last run's input). The
draft is now dropped only while it is the object that was sent. Live: A sent, B typed during the
POST: the run held A, the field kept B; after a cancel, draft D typed then Retry: D stayed.

Review round 4: Save beats had the same flaw with the JSON text; it now clears the text only while
it is what was sent. Live: A saved, B typed during the PUT: A stored, B shown as unsaved; saving B
then read "saved · rev 19". Generate and Save are the only responses that clear a draft.

Review round 5: Ctrl+Enter in the situation (and Enter in the pages field, through the form's
submit) called Generate without the button's guard; a double press sent two requests, and the
second's 409 showed as a failure of a run that had started. All three now pass one
`canGenerate`. Live (keydowns dispatched in the page with a task between them, since the
browser tool's key input stopped reaching the tab): two presses during the POST sent one
request; a press while a local run was writing sent none; with the guard removed the same
presses sent two and showed the 409. The cancelled local run released the GPU (Ollama empty,
1.2 GiB).

After round 6 (merge allowed), the round 1 point left open was closed too, at the user's call:
a local model still holding the GPU when a beats run ends was only logged. The run now keeps it
as `warning` (`service.warn_run`, written from the recipe's `finally`, so on success, failure and
cancel alike); the beats stand and the Script view says "GPU not released yet: …". The gate's
message no longer says "after expansion" for a script call. Live: the real Ollama cannot be made
to refuse an unload on demand (re-loading the model in a loop leaves a gap that `/api/ps`
catches), so a scratch stand-in Ollama that always lists the model was used. The run went to
review with its 5 beats, and the warning showed in full after the 15 s timeout. Against the real
Ollama, a local run (10 beats, 26 s) showed no warning and left Ollama empty at 1.3 GiB.

Tests: `test_comic_script.py` 11 (rules and key mapping, Korean kept with one untranslated call,
one repair then the prior beats intact, bad input, provider error without fallback, local error
releasing the GPU, cancel, repeated request and late result, manual edit / accept / title and
the replaced beats kept across a failed run, the replaced cap, old scripts loading). After review
round 7 (no findings, merge allowed): backend 400 passed, frontend 38 passed.

### Deliberate cuts

- Beats are edited as JSON, not with per-field inputs in the list; the plan asks for a readable
  list and a JSON editor.
- A successful generation replaces the beats without a confirmation; Accept is the gate. What it
  replaced goes to the replaced list, and Open then Save restores it.
- A hand save over the user's own beats keeps nothing, so editing never pushes older documents
  out of the ten.
- Extras are not written yet; phase 7 writes them with the panel script.

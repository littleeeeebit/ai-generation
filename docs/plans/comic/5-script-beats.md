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

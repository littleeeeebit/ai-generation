# Phase 11 — Hosted layout Choice

Goal: choose a layout with hosted Jev using the deterministic shortlist and a typed Choice, while keeping manual and generated fallback paths.

Prerequisite: [Phase 10](10-layout-geometry.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Filter then typed Choice; compare Jev and Mica on identical questions later; `none fit` invokes deterministic generation; no model call for bubble shape.

## Verified facts (2026-09-27)

- [TypeSafe API reference](https://docs.typesafe.ai/api.md) documents `POST /v1/systemone`, `state`, named `questions`, choice criteria and answers with probabilities; documented choices are capped at 255.
- The repository already pins `typesafe-sdk` 0.7.1 in [requirements.txt](../../../requirements.txt). Reuse it. Hosted model aliases may change; record returned concrete model IDs.

## Scope

In: One layout question builder, Jev adapter, key configuration through existing settings, result provenance and a layout review gate.

Out: Mica runtime until phase 12; semantic judging of dialogue or bubble shapes; automatic hidden fallback between local and hosted providers.

## Repository changes

```text
backend/studio/comic/choice.py       question builder and Jev adapter
backend/studio/recipes/comic.py      comic.layout
backend/studio/settings.py           TypeSafe key/settings plumbing
backend/studio/api/app.py            existing settings schema integration
frontend/src/Settings.tsx            masked key control
frontend/src/comic/LayoutPicker.tsx  choose/review/provider status
backend/tests/test_comic_choice.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Freeze the comparable question format

Send geometry descriptions and compact page intent: shot/action, dialogue lengths, emphasis and turn hook. Include no image, full character sheet, personal note or unnecessary dialogue. Assign choices L01..L12 plus NONE, with exact layout IDs in a sidecar mapping. Stable JSON serialization and a question-version hash are shared by both adapters. Limit context to a size compatible with phase 12’s 4096-token default; if too large, reduce descriptive verbosity deterministically before sending either provider.

### 2. Call the existing SDK

Use the documented shape with one named `layout` Choice. Store requested alias, returned model ID, choice, probabilities, confidence, latency and question hash. Validate that the chosen label belongs to the sent criteria and all probabilities are finite. NONE chooses phase 10 fallback. Timeout/429/transport errors are visible retryable failures; retry only bounded transient errors, never manufacture an answer.

### 3. Gate the result

Queue `comic.layout` for a page or selected pages and attach results under revision/input-hash checks. Show the chosen geometry alongside alternatives, provenance and confidence without presenting probability as quality. Accept page layouts individually or all completed pages. A manual override is stored as manual, not a model answer. Key configuration uses the existing masked settings write path; never echo/read `.env` in development checks.

## Request, response and stored shapes

```json
{"model":"jev-latest","state":{"page_intent":{},"layout_descriptions":{}},"questions":{"layout":{"type":"choice","instructions":"Choose the best page layout; NONE if unsuitable.","criteria":{"L01":"...","NONE":"No candidate fits"}}}}
```

Expected response: `{model, answers:{layout:{type:"choice",choice,probabilities,confidence}},usage}`. Store `LayoutChoice {provider,question_version,question_hash,choice,layout_id,model,metrics}`; never persist the API key.

## Checks

### Automated

Use recorded synthetic response shapes to test NONE, unknown choice, missing answer, malformed probabilities, timeout, absent key and stale page response. Assert one builder produces stable identical state/criteria across adapters. Verify no image paths, full sheets or keys enter persisted questions.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. In the scratch app enter the provider key through Settings without recording it, request a layout for an agent-written page, inspect candidates and accept. Pick another candidate manually and verify provenance changes. Exercise missing-key UI using a clean scratch configuration. If no usable key is available, record the hosted call as unverified and keep manual selection working.

## Exit criteria

Jev can select and gate a layout through the frontend with inspectable provenance; all failures preserve manual/fallback usability. The exact comparison question format is ready for Mica.

## Risks

Provider alias drift can invalidate comparisons; phase 12 caches the concrete returned model version. Hosted calls send only the explicitly selected page intent, and no silent network fallback is allowed.

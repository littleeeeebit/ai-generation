---
scope: project
severity: contract
triggers: ["(?i)ollama|올라마|local (llm|model)|로컬 ?(모델|LLM|엘엘엠)|gemma|qwen|llama|abliterat|heretic|uncensored|검열|LOCAL_MODELS|STUDIO_LOCAL_MODEL|모델 추가|bake.?off"]
slots: []
sources: [docs/plans/studio/0-overview.md#L41, backend/studio/settings.py#L23-L31]
links: []
---

# Local LLM candidates are uncensored builds only, from the fixed `LOCAL_MODELS` list

Rule. A local model for expansion or comic scripts is an uncensored build (abliterated, Heretic,
"uncensored"), never a stock release. Only the Ollama tags in `LOCAL_MODELS`
(`backend/studio/settings.py:27-31`) may be named by a request or `STUDIO_LOCAL_MODEL`; any other
is refused with 422 by the request validators (`backend/studio/pipelines/anima_base.py:136`,
`backend/studio/comic/script.py:84-86`). Proposing, benchmarking or adding a local model means picking uncensored
candidates by release date and Hugging Face downloads, and adding one means editing that tuple.
Refusals and Korean understanding are not selection criteria: a Korean idea is translated by the
hosted `translate_provider` before the local model sees it (`docs/plans/studio/0-overview.md:80`).

Why. The user decided this on 2026-09-25 after the phase 3 plan's bake-off included stock builds
(`docs/plans/studio/0-overview.md:41`, marked as differing from the recommendation). The selectable
list and its default (Gemma-4-E4B, highest character accuracy at 100 % schema validity) came out
of that bake-off; the code keeps the list in settings so requests and the engine read one source
(`backend/studio/engine/llm.py:25-27`). The time budget and VRAM path rule out larger models
anyway: at most one minute of expansion per image, and the local model shares the 10 GB card with
Anima waiting in RAM.

What goes wrong. A stock model refuses or sanitises the prompts this studio exists to expand, and
a model outside the list cannot be selected at all, so the work is wasted.

# Phase 3 — LLM prompt expansion

Goal: in the generate bar, turn on "Expand", write an idea in any language next to the locked
tags, and press Generate. Each image of the batch gets its own LLM-written variant — Danbooru
tags checked against a Gelbooru tag dictionary, plus an English caption — assembled in Anima's
tag order. The stored parameters of every image hold the final prompt, so copying them
reproduces the image without calling an LLM again. The LLM is Gemini Flash-Lite over the
network or a local model through Ollama, both behind one adapter module — Gemini through its
OpenAI-compatible endpoint, Ollama through its native `/api/chat`, because only the native API
takes the memory controls the local path needs. A Korean
idea bound for the local model is first translated to English by Gemini, so the local model
only ever reads English.

This phase adds one engine module (`studio/engine/llm.py`), one tag module
(`studio/engine/tags.py`), one tool, one endpoint, and widens the `t2i.anima` request. No new
layer, no new table.

Decisions this phase rests on (decision log in `0-overview.md`, 2026-09-25):

| Decision | Chosen | Differs from the overview |
| --- | --- | --- |
| F2 flow | Automatic: expansion runs inside the generate job, one variant per image | The overview left the flow open; a preview-first flow was recommended and not chosen |
| F2 tag dictionary | Gelbooru tag API (`page=dapi&s=tag`) | The overview named "a Danbooru tag dictionary" |
| F2 API provider | Gemini, `gemini-3.5-flash-lite` or `gemini-3.1-flash-lite`; the default is picked between these two by work item 7 | Yes — F2 said API and local behind an adapter of two formats (OpenAI-compatible, Anthropic). The Anthropic format drops out; the two formats are now OpenAI-compatible (Gemini) and Ollama's native chat (local) |
| F2 local provider | Chosen by a measured bake-off in this phase (work item 7), among stock, abliterated and Heretic builds | — |
| F2 Korean input | Gemini translates a Korean idea to English before a local model sees it; Gemini as the provider reads Korean directly | Neither refusals of explicit ideas nor Korean understanding is a bake-off criterion (user, 2026-09-25) |

The privacy boundary in `.wiki/privacy-boundary.md` applies to every step here, including the
measurements. TIPO is out of scope and is not evaluated. Other tag-autocomplete models from
the same author are left out with it.

## Verified facts (2026-09-25)

| Item | Fact | Effect |
| --- | --- | --- |
| Engine prompt handling | `t2i.anima` passes `prompt` to the modular pipeline as-is; there is no `(tag:1.2)` weighting parser | The LLM must not emit weights or escaped parentheses. `rem (re:zero)` goes in literally |
| Gelbooru API | The docs page the user named (`index.php?page=wiki&s=view&id=18780`) is the Gelbooru API documentation. The tag endpoint is `index.php?page=dapi&s=tag&q=index&json=1`. Per the round 1 review's reading of that page (this network cannot load it): `limit`, `after_id`, `name`, `names`, `name_pattern`, `order` (`ASC`/`DESC`), `orderby` (`date`, `count`, `name`), and `api_key` + `user_id`; `pid` is not listed for tags. Unauthenticated requests are throttled | Count-ordered paging with an early stop is not documented, so the tool scans every tag by `after_id` and filters by count locally (work item 2) |
| Gelbooru tag types | Commonly documented as 0 general, 1 artist, 3 copyright, 4 character, 5 metadata, 6 deprecated. Not read from the docs page itself, which did not load | Confirm on the first real response before the tool writes anything |
| Network | From this machine, `gelbooru.com` and `danbooru.donmai.us` reset the connection (curl and fetch, 2026-09-25); `generativelanguage.googleapis.com` answers | The dictionary tool must work through a proxy or take a CSV the user obtained elsewhere (work item 2) |
| Gemini, OpenAI compatibility | Base URL `https://generativelanguage.googleapis.com/v1beta/openai/`. Structured output with a pydantic model through the OpenAI SDK's `parse`. Gemini-only options go in `extra_body={"extra_body": {"google": {...}}}`, including `safety_settings` and `thinking_config`; `reasoning_effort` maps to Gemini thinking levels. Google marks this compatibility layer as beta | The `openai` package already pinned (3.19.2) is the only client. Where `parse` lives in openai 3.x is checked at implementation |
| Gemini models and price | `gemini-3.5-flash-lite` $0.30 / $2.50 per million tokens (in / out); `gemini-3.1-flash-lite` $0.25 / $1.50. Free tier exists for both; free-tier data is used to improve Google products | Only these two are used. About $0.003 (3.5) or $0.002 (3.1) per 4-variant call (≈2k in, ≈1k out); a translation call costs a small fraction of that. The privacy note in work item 5 |
| Ollama | 0.33.3 installed, serving on `127.0.0.1:11434`. Installed models: `qwen2.5` 7b-instruct-q5_K_M and 14b-instruct-q4_K_M, `exaone3.5` 7.8b, `qwen2.5vl` 7b, `qwen3-vl` 8b-instruct-q4_K_M, `llama3.2-vision` 11b | None of the installed models is Qwen3.5 or Gemma 4; the bake-off pulls its candidates |
| Ollama APIs | The OpenAI-compatible `/v1/chat/completions` request (`openai/openai.go`, `ChatCompletionRequest`) has no `keep_alive` and forwards only sampling options, `response_format` and reasoning effort — no `num_gpu`. The native `POST /api/chat` takes `format` (a JSON schema), `think`, `keep_alive` and `options` (including `num_gpu`) | The local path uses the native `/api/chat`. Evict and CPU modes (work item 7) cannot be expressed through `/v1` |
| VRAM | Anima-2.9B resident with the text encoder and tiled VAE peaks at 7.1 GiB of 10 GB | A local 7–9B model does not fit beside Anima. Work item 7 measures the three ways out |

What the user asked to research, uncensored local models, comes to this:

| Kind | What it is | Cost | Fit here |
| --- | --- | --- | --- |
| Abliterated | The "refusal direction" in activations is estimated from harmful vs harmless prompts and projected out of the weights. No training | Broad small quality loss; maths and strict instruction following drop first. Most model cards publish no drift number | Removes refusals of explicit ideas. Adds no tag knowledge |
| Heretic (`p-e-w/heretic`, late 2025) | Automated abliteration: per-layer parameters searched with Optuna to minimise refusals and KL divergence from the original together | Lower drift at the same refusal rate. Gemma 3 12B: 3/100 refusals at KL 0.16, vs 0.45 and 1.04 for hand-made abliterations. Qwen3 4B Heretic publishes KL 0.43 | The best of the uncensored builds when a card publishes its KL |
| "Uncensored" fine-tunes and merges | Further training or merging on top of the above (for example the `DavidAU` "Deckard" series for Qwen3.5 and Gemma 4) | Unmeasured drift, often thinking mode on by default, style shifts | Not a default; one may enter the bake-off |

Two facts decide more than the uncensoring does. None of these methods teaches Danbooru or
Gelbooru tags, so tag accuracy comes from the base model and from the dictionary check here.
JSON validity does not depend on the model either, because Ollama constrains decoding to the
schema. So the bake-off measures tag hit rate, character accuracy and speed, and a stock model
can win it. Refusals are not measured, and neither is Korean: a Korean idea reaches the local
model already translated.

## Scope

In:

- `expand` in the `t2i.anima` request: idea, provider, model; one variant per image
- LLM adapter (`engine/llm.py`): Gemini through the `openai` client, Ollama through its native
  `/api/chat`, one response schema enforced on both; Gemini translation of a Korean idea on the local path
- Tag dictionary tool and tag module: fetch Gelbooru tags, normalise, validate, fix typos, place
  by category, assemble in Anima order
- `origin` on each image: what the prompt was expanded from, and which tags were fixed or dropped
- `GET /llm`: which providers are ready
- Frontend: Expand toggle, idea box, provider select, origin in the detail drawer
- Local model bake-off and the VRAM decision for the local path

Out:

- A preview-first flow (expand, edit, then generate) — not chosen. The adapter and assembly are
  reusable when it is wanted
- An Anthropic adapter — no provider needs it now. The `anthropic` pin stays until a phase
  removes or uses it
- LLM-chosen artists — artist tags change the style wholesale, so they come only from the
  user's locked tags. Add a switch when wanted
- Prompt weighting `(tag:1.2)` — needs a parser in the engine first; ComfyUI parity work
- Tag aliases — the Gelbooru tag endpoint has no alias list. Typo fixing covers part of it
- Caching expansions — each Generate is meant to give new variants, and a call costs half a cent
- A settings screen for keys — environment variables or `.env` in this phase (U4 screen 5 comes
  later)
- Gemini → local fallback on a safety block — the job fails with the reason instead. Add it if
  blocks turn out to be common

## Repository changes

```
backend/studio/
  engine/llm.py           new: provider config, Gemini and Ollama calls, schema, errors
  engine/registry.py      release(), only if work item 7 picks Evict
  engine/tags.py          new: dictionary load, normalise, validate, fix, place, assemble
  pipelines/t2i_anima.py  expand and origin fields; expansion before Anima is acquired
  api/app.py              GET /llm
  settings.py             loads <repo>/.env; tags_path, gemini/local model defaults, local base URL
  server.py               builds the expander and hands it to T2IAnima
tools/fetch_gelbooru_tags.py  new: builds <data_dir>/models/tags/gelbooru.csv
.env.example              new: every variable this phase reads, names only, no values
requirements.txt          python-dotenv pinned (already installed through pydantic-settings)
frontend/src/
  GenerateBar.tsx         Expand toggle, idea box, provider select
  ExpandControls.tsx      new, if GenerateBar grows past reading size
  Gallery.tsx             origin section in the detail drawer
DESIGN.md                 the expand controls
```

## Work items

### 1. Request shape

`t2i.anima` gains two fields:

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `expand` | `Expand \| None` | `None` | When set, the job expands before sampling |
| `origin` | `Origin \| None` | `None` | Written by the pipeline on each stored image. Accepted on input (a copied image carries it) and ignored for generation |

`Expand = {idea: str (1–2000 chars), provider: "gemini" | "local" = "gemini", model: str | None}`.
`model` falls back to the provider's default in `Settings` at run time, and the model that
actually ran is what `origin` records. For `gemini`, `model` must be `gemini-3.5-flash-lite` or
`gemini-3.1-flash-lite`; anything else is a 422. For `local` it is any installed Ollama tag.

`Origin = {idea, idea_en: str | None, provider, model, variant: int, locked: str,
fixed: list[[from, to]], dropped: list[[tag, reason]]}`. `locked` is the prompt as the user
typed it before expansion. `idea_en` is the English the local model actually read, set only
when a translation ran (work item 4).

`prompt` keeps its meaning as the locked tags. It becomes `prompt: str = ""` — a default, not
just a looser length rule, because `toRequest` in `frontend/src/request.ts` leaves out every
blank string, so an idea-only request arrives with no `prompt` key at all. Its `min_length=1`
moves into a model validator: a blank `prompt` (after strip) is valid only when `expand` is set.
An idea with no locked tags is therefore a valid request, and a blank prompt without `expand`
is still a 422 naming `prompt`. `toRequest` does not change.

Stored params per image: `prompt` = the assembled prompt, `expand = None`, `origin` filled.
Copying the image and generating again therefore reproduces it exactly and calls no LLM. To
expand again from the same idea, the drawer offers "Expand again", which restores
`prompt = origin.locked` and `expand = {idea, provider, model}` into the bar.

The generate bar's `PLACED` set gains `expand` and `origin`, so neither becomes a knob.

### 2. Tag dictionary (Gelbooru)

`tools/fetch_gelbooru_tags.py` writes `<data_dir>/models/tags/gelbooru.csv` with
`name,type,count` (names as Gelbooru stores them, underscores included), sorted by count.

- Credentials from `GELBOORU_API_KEY` and `GELBOORU_USER_ID`. Without them it runs throttled and
  says so.
- One path, relying only on what the docs list: a full scan by ID. Request
  `after_id=<highest id in the partial file>` with the largest `limit` the endpoint accepts,
  and stop when a page comes back empty. `--min-count` (default 50) filters only when the final
  CSV is written, never during the scan.
  Nothing depends on count order, so there is no early stop and nothing to probe. It is a
  one-time job; its page count, duration and the endpoint's real `limit` go into the Outcome.
  Each page must advance: if its highest id is not above the cursor, the tool stops with an
  error instead of looping.
- Progress lives in `gelbooru.csv.partial` next to the output, one `id,name,type,count` row for
  every tag fetched — below the min count included — appended page by page. The cursor is not
  stored separately; it is the highest id in that file, so rows and cursor cannot disagree, and
  a page whose tags all fall under the min count still advances it.
  `# ponytail: the partial file holds every tag (~tens of MB); drop low counts early only if disk says so.` `--resume` reads the partial file, drops a torn
  last line if the previous run died mid-write, and continues from its highest id. Without
  `--resume`, an existing partial file is refused rather than overwritten.
- On the empty page, the tool keeps the rows at or above `--min-count`, runs the checks below
  over them, and on success writes `gelbooru.csv` (`name,type,count`, sorted by count) to a temp name and renames it into place,
  then deletes the partial file. On failure the partial file stays for inspection.
- Sleeps between requests (default 1 s) and retries 429 and 5xx with backoff.
- `urllib` honours `HTTPS_PROXY`, which is how it runs on a network that blocks the site. With
  `--from-csv PATH` it instead imports a `name,type,count` file the user obtained another way,
  and applies the same checks. No other download path is built.
- Checks before writing: the type codes seen are within 0–6, at least 10 000 rows, and a few
  canary tags exist with the expected type (`1girl` general, `hatsune_miku` character,
  `vocaloid` copyright). A failed check leaves any existing `gelbooru.csv` untouched.

The file is data, not code, so it sits under `models/` (ignored by git). Its row count, the
min count used and the fetch date go into the Outcome section.

### 3. Tag module (`engine/tags.py`)

Load: the CSV into `dict[name → (type, count)]` once per process, on first use.
`# ponytail: whole dictionary in memory (~100k rows, a few MB); an index file if start-up measures slow.`

Normalise a tag for lookup: lowercase, strip, spaces → underscores. Render it for Anima:
underscores → spaces, except in tags with no run of two letters (`^_^`, `o_o`, `x_x`), which
keep their underscores as Danbooru-trained models expect. Parentheses stay literal.

Validate each LLM tag, in order:

1. Exact hit → keep, with the dictionary's type.
2. Miss → nearest name by `difflib.get_close_matches(cutoff=0.9)` among names sharing the first
   character. Hit → keep the fixed name and record `[from, to]` in `origin.fixed`.
   `# ponytail: difflib over one first-letter bucket; rapidfuzz if a miss costs over 50 ms.`
3. Otherwise drop, reason `unknown`.

Since 2026-10-28 the fixer is word-preserving and count-aware, deprecated tags are fixed like
misses, and a repair call follows; see Outcome, "Tag repair round".

Then by type: `6` deprecated → drop (`deprecated`); `1` artist → drop (`artist`, see Out).
The dictionary's type decides the slot, not the field the LLM put the tag in — a character the
LLM filed under general moves to the character slot.

Assemble one variant, deduplicating on the normalised name and keeping the first occurrence:

1. The locked tags, verbatim and in the user's order. They are never validated or dropped —
   the user may use tags outside the dictionary (`score_7`, `year 2025`) on purpose.
2. The rating from the LLM, a closed set: `safe`, `sensitive`, `nsfw`, `explicit`.
3. Metadata tags (type 5).
4. Count tags from general: `^(\d\+?|6\+|multiple )(girl|boy|other)s?$` and `no humans`.
5. Characters (type 4), then series (type 3).
6. The remaining general tags, in the LLM's order.

Tags are joined with `, `. The caption follows as its own sentence after the last tag. Whether
Anima wants the caption after the tags or on a new line is read off the Anima model card at
implementation, and the assembly follows it.

### 4. LLM adapter (`engine/llm.py`)

One function: `expand(locked, idea, n, provider, model) → list[Variant]`, where the response
schema is `{variants: [{rating, characters: [str], series: [str], general: [str], caption}]}`
with exactly `n` items. `n` is the job's `batch` (1–4), so one call serves the whole job and
the model sees every variant it writes, which keeps them apart.

A second function, `translate(idea) → str`, serves the local path. When the provider is `local`
and the idea contains Hangul (`[가-힣]`), the idea goes to the Gemini API first — an ordinary
chat call through the same Gemini client and endpoint, with the Gemini default model
and an instruction to translate to English and keep names, series titles and Danbooru-style
terms as they are. It is not Google Translate or the Cloud Translation API; an LLM translates,
so it can be told what to leave alone. The English result is what the local model reads, and it is
recorded in `origin.idea_en`. An idea with no Hangul makes no Gemini call. With the provider
`gemini`, no separate translation runs; the expansion call reads Korean directly and writes
English. So the local path needs `GEMINI_API_KEY` only for Korean ideas, and the error for a
missing key says exactly that.

Keys come from environment variables, and a `.env` file at the repository root fills them in.
`settings.load()` calls `dotenv.load_dotenv(REPO_ROOT / ".env", override=False)` before it reads
anything, so the backend, the Tauri-launched sidecar and every tool see the same values no
matter their working directory, and a variable already set in the real environment wins over
the file. `.env` is in `.gitignore`; `.env.example` lists `GEMINI_API_KEY`, `GELBOORU_API_KEY`,
`GELBOORU_USER_ID`, `STUDIO_LOCAL_LLM_URL`, `STUDIO_GEMINI_MODEL`, `STUDIO_LOCAL_MODEL` and
`STUDIO_LOCAL_VRAM` with
empty values and a one-line comment each. A missing `.env` is not an error. Agents never open
`.env` — it holds secrets (`.wiki/privacy-boundary.md`).

`python-dotenv==1.2.3` is already installed as a dependency of `pydantic-settings`; it gets its
own line in `requirements.txt` because the code now imports it directly.

| Provider | Transport | Key | Extra |
| --- | --- | --- | --- |
| `gemini` | `openai.OpenAI(base_url="https://generativelanguage.googleapis.com/v1beta/openai/", timeout=60, max_retries=2)`, structured output through `parse` | `GEMINI_API_KEY` | `safety_settings` at the lowest block level the API accepts for each adjustable category; `reasoning_effort` low (measured in item 7) |
| `local` | Native `POST {STUDIO_LOCAL_LLM_URL}/api/chat`, default base `http://127.0.0.1:11434`, sent with `urllib` (timeout 300 s), `stream: false` | none | `format` = the response JSON schema; `think: false`; `keep_alive: 0` always; `options.num_gpu: 0` in the CPU mode of item 7 |

The native Ollama API is used because the OpenAI-compatible `/v1` drops `keep_alive` and
`num_gpu` (facts table), and those two are how the Evict and CPU modes are expressed. The same
pydantic model validates both providers' JSON, so everything after the call is shared.

Client lifecycle, decided here rather than later:

| Question | Answer |
| --- | --- |
| Creation | The `openai` client is created lazily by the expander on its first Gemini call, on the GPU worker thread, from the key in the environment at that moment. The Ollama path holds no client — `urllib` opens a connection per call |
| Sharing | One expander instance, built in `server.py` and handed to `T2IAnima`. Only the single GPU worker thread calls it, so the sync client is never used from two threads |
| Closing | The app never closes it. `JobQueue.stop()` cancels the task awaiting `asyncio.to_thread(pipeline.run, …)` but cannot stop or join that thread, so a close in the lifespan could land while a Gemini call is still in flight on it. The client lives until the process exits, which releases its sockets; the server process ends right after the lifespan (`server.py`) |
| Ownership | The expander owns the client for the life of the server process. Tests build their own expander with a fake transport and close it themselves, after the call returns, because nothing else runs on it |

The system instructions carry: Anima's tag conventions and the 2.9B prompting rules from the
overview's facts table; English output whatever the idea's language; no weights, no artist
names, no quality or year tags (those are the user's); the locked tags as context, not to be
repeated; each variant keeps the idea and differs in composition, pose, camera, background or
lighting. They are one constant string in the module, so a change to them is a reviewed diff.

Errors become one `ExpandError` with a message a person can act on, and the job fails with it:

| Case | Message names |
| --- | --- |
| Key missing | The environment variable to set |
| Local server unreachable | The URL and "is Ollama running" |
| Model not installed (local) | `ollama pull <model>` |
| Safety block (`finish_reason` content filter, or Gemini's block reason) | The provider, the reason, and that `local` is the other choice. A block during translation says to write that idea in English for the local model |
| Schema mismatch or wrong variant count | Provider and model. One retry first |

The API key never appears in an error, a log line or stored params. Logs carry provider, model,
latency and token counts, never the idea or the prompt.

The job's `error` today is `repr(e)`. `ExpandError` keeps its message readable through that.

### 5. Pipeline wiring

`T2IAnima(expander)` receives the adapter in `server.py`, so tests pass a fake and `RunContext`
does not change. Today `run` starts with `pipe = ctx.engine.get(ANIMA)` and holds `pipe` for the
rest of the job, so expansion has to come before that line, not merely before the batch loop —
otherwise Anima stays referenced on the GPU while a local model runs. The new order in `run`:

1. If `req.expand` is set: for `local` with a Korean idea, `translate` it first (network only,
   no VRAM). If the provider is `local` and the VRAM mode from item 7 is Evict, call
   `ctx.engine.release()` so no Anima tensors remain. Then call `expand` once for `req.batch`
   variants, validate and assemble each (item 3), `ctx.check_cancel()`.
2. `pipe = ctx.engine.get(ANIMA)` — a reload after Evict, a no-op otherwise — then the LoRA
   check and `lora.apply` as today. Eviction dropped the LoRA backups with the pipeline, so the
   reloaded pipeline starts with an empty applied set and merges from clean weights.
3. The batch loop uses variant `b`'s prompt for image `b`. Everything else — seed per image,
   ratio draw — is unchanged.

`release()` is the registry's existing eviction path (drop the model, `gc.collect()`,
`empty_cache()`) exposed without loading another model. It is added only if item 7 picks Evict.

The call runs on the GPU worker thread, so a slow provider holds the queue for its duration.
`# ponytail: expansion blocks the GPU worker (~2–5 s via API); overlap it with the previous job's sampling if the wait shows.`

The job's progress stays at 0 while expanding; the chip already shows "running".

Privacy: the idea and the locked tags go to Google when the provider is `gemini`, and a Korean
idea goes to the Gemini API for translation even when the provider is `local`. On the free tier Google
uses that data to improve its products; on a paid key it does not. The provider select says
what leaves the machine; nothing else in the app changes.

### 6. API and frontend

`GET /llm` returns, per provider: `ready`, `default_model`, and `reason` when not ready (no key;
Ollama not reachable). For `local` it also lists installed models from Ollama's
`GET /api/tags`. No secret is ever returned.

Frontend, through `design-pass`, values recorded in `DESIGN.md`:

- An "Expand" switch in the knob row. On: an "Idea" textarea appears under the prompt, the
  prompt's placeholder becomes "locked tags (optional)", and a provider select shows
  `Gemini (sends the idea to Google)` / `Local (Korean ideas are translated by Gemini)`,
  disabled with its reason when not ready. The
  switch, provider and model persist in the bar's values like any other field.
- Generate is enabled when the prompt or the idea has text.
- Detail drawer: an "Expanded from" section — idea (and its English when translated), provider
  and model, fixed tags as
  `from → to`, dropped tags with their reason — and "Expand again" (item 1).
- Regenerate API types from `/openapi.json`.

### 7. Measurements — the local model and its VRAM path

Candidates (pulled for the test, Q4_K_M unless noted):

| Candidate | Why |
| --- | --- |
| `qwen2.5:7b-instruct` (installed) | Baseline; already on disk |
| Qwen3.5-4B, stock | Small enough to maybe sit beside Anima |
| Qwen3.5-4B Heretic | Same size; shows what uncensoring costs in tag accuracy |
| Qwen3.5-9B, stock and a Heretic build | Quality step, needs Anima out of VRAM |
| Gemma 4 E4B, stock and Heretic | Different family at the small size |

Exact repositories are picked at run time, preferring builds that publish a KL divergence, and
recorded in the Outcome.

Test set: 20 English ideas written for this measurement, never taken from the user's records;
eight name a known character and series. English only, because a Korean idea reaches the local
model already translated by Gemini. Each candidate runs the set with `n = 4`, twice.

| Measure | How |
| --- | --- |
| Schema validity | Share of calls returning `n` valid variants without retry |
| Tag hit rate | Share of LLM tags that hit the dictionary exactly; share fixed; share dropped |
| Character and series accuracy | Of the eight named, the share whose character and series tags hit with the right type |
| Latency | Seconds per call, in each VRAM mode below |

VRAM modes for the local path, each measured with Anima resident beforehand. All three go
through the native `/api/chat` with `keep_alive: 0`, so the local model leaves memory as soon as
it answers and never competes with sampling:

| Mode | What happens | Cost to measure |
| --- | --- | --- |
| Beside | Anima stays loaded; Ollama places what fits on the GPU and the rest on CPU | Call latency, and s/step of the following sampling (should be unchanged) |
| Evict | `release()` drops Anima before the call (item 5 order); Anima reloads after | Call latency + Anima reload + first-step time (compile cache warm) |
| CPU | `options.num_gpu: 0` | Call latency |

Each measurement records the GPU memory Ollama reported for the loaded model (`GET /api/ps`
during the call), so "it fit" is a number rather than an inference.

Decision rule: the default local model is the one with the highest character accuracy among
those with ≥ 95 % schema validity; tag hit rate breaks ties.
The VRAM mode is the fastest end-to-end for a 4-image job. If that is Evict, `ModelRegistry`
gains `release()` and the local path calls it at the point item 5 fixes; otherwise the registry
does not change. The mode is a `Settings` value (`STUDIO_LOCAL_VRAM`), defaulting to the winner.

Gemini runs the same set once with `gemini-3.5-flash-lite` and once with
`gemini-3.1-flash-lite`, on the same measures. The default is the one with the higher character
accuracy, then tag hit rate; within two points on both, the cheaper `gemini-3.1-flash-lite`.
The same default serves translation.

Images are not part of these measurements. The agent does not open generated images; the user
looks at a sample of each finalist if a tie needs breaking by eye.

## Checks

Automated (no GPU, no network, `python -m pytest`):

- Normalise and render: `Rem (Re:Zero)` → lookup `rem_(re:zero)`, render `rem (re:zero)`;
  `^_^` and `o_o` keep underscores; `long_hair` → `long hair`.
- Validate on a synthetic dictionary: exact hit; `lnog hair` fixed to `long hair` and recorded;
  a name under the cutoff dropped as `unknown`; a deprecated tag and an artist tag dropped with
  their reasons; a character filed under general placed as a character.
- Assemble: locked tags first, verbatim, including ones missing from the dictionary; then
  rating, metadata, count tags, characters, series, general; duplicates across groups kept once
  at the first position; caption placed per item 3.
- Request: no `expand` → the phase 2 request and result are unchanged (existing tests stay
  green); no `prompt` key with `expand` → valid; empty or blank prompt with `expand` → valid;
  no or blank prompt without `expand` → 422 naming `prompt`; `origin` on input is
  accepted and does not change the prompt used; `provider: gemini` with a model other than the
  two Flash-Lite ids → 422.
- Pipeline with a fake expander and a fake model: batch 3 → three images with three different
  prompts; each stored params has `expand: null`, the assembled prompt and `origin.variant`
  0, 1, 2; submitting a stored params back yields the same prompt and calls the expander zero
  times.
- Order in `run`, with a fake engine that logs calls: `expand` happens before `get(ANIMA)`; with
  `local` + Evict the log is `release`, `expand`, `get`; with Beside or CPU there is no
  `release`; with no `expand` the log is `get` alone, as today.
- Local request body, against a fake HTTP server standing in for Ollama: the path is
  `/api/chat`, the body carries `format` (the schema), `think: false`, `keep_alive: 0`, and
  `options.num_gpu: 0` only in CPU mode.
- Gemini path against a fake OpenAI-compatible transport: valid JSON → variants; wrong variant count
  → one retry, then `ExpandError`; content filter → `ExpandError` naming the provider and
  `local`; missing key → names `GEMINI_API_KEY`; the key string is absent from every raised
  message and log record.
- `.env` loading on a temp file (monkeypatched `REPO_ROOT`): a value only in the file is read;
  a value set in the real environment wins over the file; comments and quoted values parse; no
  file → `load()` still works. `.env.example` lists every variable the code reads (a test greps
  `os.environ` reads in `studio/` and `tools/` against it).
- Translation with fakes: `local` + a Korean idea → one translate call, the local fake receives
  the English, `origin.idea_en` holds it; `local` + an English idea → zero Gemini calls and
  `idea_en` null; `gemini` + a Korean idea → no separate translate call; `local` + a Korean idea
  with no key → `ExpandError` saying the key is needed for Korean ideas.
- Dictionary tool on canned pages: the full scan advances `after_id` — including across a page
  whose tags are all under `--min-count` — writes every fetched row to the partial file, keeps
  only rows at or above `--min-count` in the final CSV, and stops on an empty page; a page that
  does not advance
  the cursor stops with an error. Resume: kill after page 2 of 4 (the partial file holds pages 1
  and 2, the last line torn) → `--resume` drops the torn line, requests from the highest kept id,
  and the final CSV equals an uninterrupted run's. An existing partial file without `--resume`
  is refused. A type code outside 0–6 or a missing canary leaves an existing `gelbooru.csv`
  byte-identical; `--from-csv` applies the same checks.
- `GET /llm` with no key and no Ollama: both not ready, each with its reason, no secret in the
  body.
- Frontend (`npm test`): `toRequest` sends `expand` as an object and drops it when the switch is
  off.
- The idea-only path end to end, as the bar sends it: the body `toRequest` builds from values
  with `prompt: ''` and an `expand` object (it has no `prompt` key) is POSTed to `/jobs` in the
  API test with a fake expander → the job is accepted and runs. The same body without `expand`
  → 422.

Live (the adapter's `live_cmd`): backend up with `GEMINI_API_KEY` set and the dictionary built.
Submit through the API, with a locked prompt and an idea written for the check, batch 3, Gemini:
the job finishes; three artifacts exist; each `origin` names the provider and model; the three
prompts differ; every non-locked tag is in the dictionary. Repeat with `local` and the chosen
model, once with an English idea and once with a Korean one (its `origin.idea_en` is set).
Submit one stored params back: the new artifact's prompt equals the old one. The user
looks at the images and the drawer in the app; the agent reports only what the API returned.

## Exit criteria

- All automated checks green.
- Dictionary built, with its row count, min count and date recorded.
- Bake-off table and the VRAM-mode table filled in; default local model and VRAM mode chosen by
  the rule in item 7.
- Live run done as described, by API for the agent and in the app by the user.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| Gelbooru unreachable from this network | The connection reset seen on 2026-09-25 | `HTTPS_PROXY` for the tool, or `--from-csv` with a file the user brings |
| Gelbooru tags differ from what Anima learned (Danbooru) | Tags that hit the dictionary still do nothing visible | Raise `--min-count`; the canary list grows with any tag found this way |
| The OpenAI-compatibility layer drops a Gemini option (safety settings, thinking) | The option has no effect in a direct test | Call the native Gemini REST endpoint for that one provider with `urllib`; no new SDK |
| Gemini blocks an idea despite the safety settings | The job fails with the block reason (not measured in item 7, by decision) | For expansion, `local`; for a blocked translation, write that idea in English |
| Translation flattens names or Danbooru terms | `origin.idea_en` shows a character or series name changed | Tighten the translate instruction; the locked tags are the way to pin a name exactly |
| Small local models misspell or invent many tags | Low hit rate in item 7 | The fixer and the dropped list keep the prompt clean; pick the larger model with Evict |
| Thinking-by-default models add long latency | Latency in item 7 | Thinking off per provider; if a model ignores it, it loses the bake-off |

## Outcome

### Tag dictionary (2026-09-25)

| Item | Value |
| --- | --- |
| File | `<data_dir>/models/tags/gelbooru.csv` |
| Rows | 147 640 tags with count ≥ 50 (`--min-count 50`), from 147 700 fetched; 59 repeats and one empty name dropped |
| By type | artist 53 468 · character 40 662 · general 33 309 · copyright 11 385 · deprecated 8 397 · metadata 420 |
| Fetch | 1 477 pages of 100 in 4 849 s, count-ordered `pid` paging (below) |
| Canaries | `1girl` general, `hatsune_miku` character, `vocaloid` copyright; every character and series of the bake-off set present with the right type |

What the real API did, against the facts table and item 2:

- The network block was an SNI filter: the TLS handshake to `gelbooru.com` is reset. A local
  HTTP CONNECT proxy that splits the ClientHello inside the server name got through; the tool
  ran behind it through `HTTPS_PROXY`, as item 2 allowed. The proxy is kept as
  `tools/split_proxy.py` (127.0.0.1 only, gelbooru.com only unless `--allow` says otherwise),
  and `fetch_gelbooru_tags.py --split-hello` starts it in-process (user, 2026-09-25).
- Unauthenticated requests get 401, not throttling. With `GELBOORU_API_KEY` and
  `GELBOORU_USER_ID` the API answers.
- Pages cap at 100 tags. The default order is neither id nor count, so the planned `after_id`
  cursor on the highest id would have skipped tags. `orderby=id` pages in id order, but a full
  scan of 1 457 204 tags measured at about 11 hours.
- `pid` works for tags (not in the docs) and `orderby=count&order=DESC` pages by count, checked to
  offset 200 000. The tool therefore pages by count and stops at the first page under the min
  count (decided by the user on 2026-09-25). The partial file keeps whole pages only, so the
  resume cursor is `rows / limit`; repeats from counts moving mid-scan are dropped by name.
- A transient reset through the proxy killed the first run; the tool now retries network errors
  as well as 429 and 5xx.
- Gelbooru lists one tag with an empty name (type 4, the highest count); the tool drops it.

### Local model candidates (user, 2026-09-25)

The local model must be an uncensored build: abliterated, Heretic or uncensored. Stock models
are not candidates for the default, which overrides item 7's candidate list and its "a stock
model can win it". The stock Qwen3.5-4B, Qwen3.5-9B and Gemma 4 E4B pulled for the bake-off were
removed; the already installed stock `qwen2.5:7b-instruct-q5_K_M` ran once as a reference row
only.

### Bake-off (2026-09-25)

The 20 ideas of item 7 (8 named characters), `n = 4`, twice per local model and once per Gemini
model; locked tags empty. Schema validity is without the adapter's retry. Tag shares are of every
tag the LLM wrote, checked against the dictionary above. Character + series counts a variant of a
named idea as right when both its character and series tags land with the right type. Latency is
per 4-variant call: "reload" rows unloaded the model after every call, "warm" rows kept it
loaded; neither had Anima resident.

| Model | Kind | Downloads | Schema | Hit / fixed / unknown | Char + series | s / call |
| --- | --- | --- | --- | --- | --- | --- |
| `HauhauCS/Gemma-4-E4B-Uncensored-HauhauCS-Aggressive` Q4_K_M | abliterated | 1.6 M | 100 % | 58 / 6 / 36 % | **37.5 %** | 6.8 warm |
| `llmfan46/gemma-4-E4B-it-uncensored-heretic-GGUF` Q4_K_M | Heretic, KL 0.0043 | 215 k | 95 % | 62 / 5 / 33 % | 35.7 % | 12.2 reload |
| `HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive` Q4_K_M | abliterated | 719 k | 100 % | 61 / 6 / 34 % | 25 % | 9.9 warm |
| `llmfan46/Qwen3.5-9B-ultra-uncensored-heretic-GGUF` Q4_K_M | Heretic, KL 0.024 | 7 k | 97.5 % | 65 / 6 / 29 % | 25 % | 15.3 reload |
| `HauhauCS/Gemma4-12B-QAT-Uncensored-HauhauCS-Balanced` Q4_K_M | abliterated | 662 k | 100 % | 68 / 5 / 27 % | 18.8 % | 9.8 warm |
| `mradermacher/tvall43-Qwen3.5-4B-heretic-v2-i1-GGUF` Q4_K_M | Heretic, KL 0.048 | 1.4 k | 87.5 % (fails ≥ 95 %) | 61 / 6 / 33 % | 38.5 % | 10.0 reload |
| `qwen2.5:7b-instruct-q5_K_M` (reference, already installed) | stock | — | 100 % | 61 / 6 / 33 % | 31.2 % | 7.9 reload |
| `qwen3.5:4b` (reference, removed) | stock | — | 97.5 % | 41 / 6 / 54 % | 18.8 % | 9.0 reload |
| `gemini-3.5-flash-lite` | API | — | 100 % | 77 / 4 / 19 % | **62.5 %** | 3.0 |
| `gemini-3.1-flash-lite` | API | — | 100 % | 76 / 5 / 20 % | 50 % | 3.2 |

Decisions, by item 7's rule (highest character + series accuracy at ≥ 95 % schema validity):

- Gemini default: `gemini-3.5-flash-lite`, 12.5 points above 3.1 on character + series, so the
  cheaper model's tie rule does not apply. It also serves translation.
- Local default: `hf.co/HauhauCS/Gemma-4-E4B-Uncensored-HauhauCS-Aggressive:Q4_K_M`.

Candidates were chosen for release date and download count (user, 2026-09-25): the newest base
families that can run here, and among their uncensored builds the most downloaded. Dropped
without a run, by estimate against the budget of at most 1 minute of expansion per image with
the first load excluded (user, 2026-09-25):

- Qwen3.8-27B (Aug 2026, the newest family; uncensored builds over 2 M downloads): 14.6 GB dense
  at IQ4_XS. On the CPU about 3–4 tokens/s, so 80–100 s for one image's ~300 tokens; with Anima
  evicted it reloads every job.
- Qwen3.6-35B-A3B (HauhauCS, 799 k downloads): measured split across GPU (7.1 GB) and CPU at
  31–37 tokens/s warm, but 210 s to load cold, and it cannot sit beside Anima. Only a CPU-resident
  mode (18 GB of RAM, estimated 25–40 s per image) could meet the budget; the user chose to drop
  it rather than measure its character accuracy.

The Gemma 4 12B and Qwen3.5 9B builds scored lower on characters than the 4B-class Gemma, so a
larger model within the budget is not a better one on this set.

Selectable models (user, 2026-09-25). A request names one of these or none (the default):

- `gemini`: `gemini-3.5-flash-lite` (default), `gemini-3.1-flash-lite`
- `local`: `hf.co/HauhauCS/Gemma-4-E4B-Uncensored-HauhauCS-Aggressive:Q4_K_M` (default),
  `hf.co/HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive:Q4_K_M`,
  `hf.co/llmfan46/Qwen3.5-9B-ultra-uncensored-heretic-GGUF:Q4_K_M`

Any other local model is a 422, and `GET /llm` lists only the installed ones among the three.
The other bake-off pulls were removed.

### VRAM: offload instead of three modes (user, 2026-09-25)

Item 7's beside / evict / CPU modes are replaced by one path, so `STUDIO_LOCAL_VRAM` and
`options.num_gpu` are gone. For a `local` expansion, `ModelRegistry.offload()` moves Anima to
system RAM (`pipe.to("cpu")`, then `empty_cache`), the local model runs on the GPU alone with
`keep_alive: 0`, and the next `get()` moves Anima back to the GPU. Every load and every move back
passes the registry's `before_gpu` gate, `Expander.free_gpu`: it asks any loaded one of the three
local models to unload and returns only once `/api/ps` confirms none is loaded; after 15 s it
fails the job and Anima stays in RAM for the next one (review round 2: the gate sits where Anima
moves, so a failed LLM call or the next queued job cannot bypass it). An Ollama model outside
the three is never unloaded, but while one holds VRAM the gate refuses and the job fails naming
it (`ollama stop <name>`); one loaded on the CPU only does not count (review round 3, the user's
choice over dismissing it or measuring free VRAM). Nothing is reloaded from disk. LoRA state survives the move because
`Module.to()` keeps each Parameter object and the backups are keyed by them. The live run below
shows the `torch.compile` cache survives the move: sampling stays at about 30 s per image right
after an offload.

### Live run (2026-09-25)

Backend on the real data dir, API only, ideas written for the check, locked tags
`masterpiece, best quality, score_7`, seed 1234. The agent read back only its own jobs' fields.

| Job | Images | Took | Expansion |
| --- | --- | --- | --- |
| Gemini, English idea | 3 | 137 s (includes the first Anima load and compile) | 2.7 s |
| Local default, English idea | 3 | 118 s | offload ~2 s, LLM 23.5 s (first load of the model from disk), unload wait 0.4 s |
| Local default, Korean idea | 2 | 73 s | translation 0.9 s, LLM 9.0 s, unload wait 0.3 s |
| A Gemini image's stored params submitted back | 1 | 30 s | none: same prompt, no LLM call |

Every image is 1024×1024 with `expand: null` and an `origin` naming provider and model; each
job's prompts differ; every tag the LLM added is in the dictionary; the Korean job has
`origin.idea_en`. Expansion costs about 9 s per image with the local model's first load and about
6 s after, inside the 1-minute budget. Sampling is about 30 s per image in every job (30 steps ×
2 forwards × 0.46 s plus the VAE), so moving Anima to RAM and back costs no recompile. Judging
the images and the drawer in the app is the user's part.

Deviation in `engine/tags.py`: the typo cutoff is 0.85, not 0.9. The plan's own check,
`lnog hair` → `long hair`, scores 0.889, and at 0.9 no tag of nine letters or fewer survives a
transposition.

Ollama: 0.34.4 (latest, 2026-09-23) after the app's model location was pointed back at
`~/.ollama/models`; no update needed.

### DeepSeek provider (2026-10-28)

The user added DeepSeek as a second hosted provider beside Gemini, called on its own API, and
made it the default for the bar's image expansion only (decision log, `0-overview.md`).

| Item | Fact | Effect |
| --- | --- | --- |
| Endpoint and model | `https://api.deepseek.com`, model `deepseek-flash` (served as DeepSeek-V4.1-Flash-1017), OpenAI format; key `DEEPSEEK_API_KEY` | Same pinned `openai` client as Gemini; one client per provider per process, made on first use |
| Limits | api-docs.deepseek.com, Models & Pricing (read 2026-10-28): context "1M", maximum output 384K; the chat API states `max_tokens` in [1, 393216] and answered 393217 with HTTP 400 | `DEEPSEEK_CONTEXT = 1_000_000` (the smaller reading of "1M"), `DEEPSEEK_OUTPUT = 393_216`; the panel-script budget uses them, and the 16 × 8 schema ceiling (107,802 answer tokens at worst) fits |
| Structured output | `response_format` with a JSON schema (the SDK's `parse`) answers HTTP 400 "This response_format type is unavailable now"; `{"type": "json_object"}` works | JSON Output mode with the pydantic schema in an extra system message, validated by pydantic; a cut, empty or invalid answer goes through the existing retry or repair |
| Answer length | Unset, `max_tokens` is 8K in non-thinking mode | Every structured call sends `max_tokens = 393216` |
| Thinking | On by default at high effort | Sent `thinking: disabled`; a tag list answered in 1.6 s |
| Speed | A 4-page panel script: 3,080 answer tokens in 16.1 s (about 190 tokens/s) | Client timeout 300 s for DeepSeek (60 s would cut a 16-page panel script); Gemini keeps 60 s |
| Korean | Read directly, as Gemini does | No translation step; the local path's translator is `STUDIO_TRANSLATE_PROVIDER` (`gemini` by default, or `deepseek`) |

Live check in the app (scratch data dir, agent-written ideas, Chrome over CDP):

| Flow | Result |
| --- | --- |
| Settings, DeepSeek key | A dummy key typed on the screen was written to the scratch env file and shown only as "set"; the value never came back in the page or the API |
| Bar, dummy key | The job failed with "deepseek request failed with HTTP 401 (check DEEPSEEK_API_KEY in Settings): Authentication Fails, Your api key: ****0000 is invalid" (the mask is DeepSeek's) |
| Bar, Korean idea, DeepSeek (the default) | Expansion 1.6 s, 673 tokens in, 167 out, no translation; checked tags and a 1024² image that fits the idea; the drawer names deepseek · deepseek-flash |
| Bar, Korean idea, Gemini | A second idea (a cat asleep by a window): 1.5 s, 236 tokens out, no translation. The first idea failed: Gemini answers some ideas with no content and `finish_reason` None (a silent block, also on `main` and for the English wording of the same idea); the job then fails with "did not return 1 valid variants … reword it or choose another provider" |
| Comic beats, pages, panels with DeepSeek | 10 beats in 7.2 s; page split 3.8 s; panel script 16.1 s, 3,080 tokens; Run preflight says "script by DeepSeek" |
| Comic beats with Gemini | 5 beats after one repair, 2.0 + 1.8 s |
| Wan and H3 prompts, translation (direct calls) | A Wan motion paragraph (1.5 s), an H3 paragraph that keeps the Korean dialogue verbatim (1.3 s), a translation that keeps a quoted line (0.8 s) |

### Tag repair round (2026-10-28)

The phase 3 bake-off's 20 ideas were never committed, so its numbers could not be reproduced.
`tools/eval_expand/ideas.json` now holds 25 agent-written ideas: 11 named characters with their
series, 6 with two characters, 9 in Korean, and every rating (17 safe, 3 sensitive, 3 nsfw, 2
explicit). `tools/eval_expand.py record` calls a provider through the app's `Expander` as a job
would (4 variants per idea, empty locked tags, the adapter's one retry, then the repair call)
and stores the answers in `tools/eval_expand/runs/`; `score` reads only those files and the
dictionary, so a change to `engine/tags.py` re-scores the no-repair rows without a call or a GPU.
The repair rows rest on the recorded offers and the picks made from them, so `score` recomputes
every offer with the current module; one that differs marks the repair row stale and names the
tag, and that run is recorded again.

What changed in `engine/tags.py`, each from what the eval set showed:

| Change | Why |
| --- | --- |
| A fix must keep every word (`closeness`): separators only (`doggy style` → `doggystyle`), one adjacent swap, a plural, or a word of four letters or more with an English suffix (`tiled` → `tile`) | At difflib 0.85 alone the fixer wrote `plants` → `pants`, `smiling` → `sailing`, `wrinkled sheets` → `wrinkled feet`, `seashore` → `seahorse` |
| Among the fixes that pass, the closest tier wins (plural before another suffix), then the most posts | Posts alone turned `sandwiches` into `sandwiched` (13 068 posts) over `sandwich` (6 972) in the live check |
| The fixer and the repair never land on a deprecated or artist tag | Deprecated typo aliases are heavily used: `1firl` has 8.5 M posts |
| A deprecated tag is fixed or repaired like an unknown one, and dropped only after both | Gelbooru retires spellings the LLMs still write (`gojou satoru`, `saber`, `clouds`): 5.6 % (DeepSeek) and 6.1 % (Gemini) of all tags written |
| `cinematic composition` and `dynamic angle` are kept as written | The 2.9B model card recommends them and the instructions ask for them; the repair turned them into `intricate composition` and `dutch angle` |
| `origin.rare`: kept tags under 100 posts (`tags.FLOOR`), with their count | A third of the characters and a quarter of the general tags in the dictionary are under it, so it flags rather than drops |

The repair round (`Expander.repair`, one call per job, on the job's provider and model): every
tag still unknown or deprecated after the fixer gets up to 8 candidates (`Dictionary.candidates`:
the names sharing the most words with it from every first letter, then the fewest other words,
then the most posts; overlap and posts alone offered `street fighter` for `neon city street`).
The model picks one candidate per tag or null; a pick outside the offer is ignored, and a failed
or invalid call only leaves the tags dropped, so the image never fails for it. Repaired tags are
`origin.repaired` as `[from, to]` and the inspector lists them under Repaired, beside Fixed,
Dropped and Rare.

Real calls, 2026-10-28, recorded after the last change to `engine/tags.py` and `engine/llm.py`
(review round 2), all 25 ideas × 4 variants per row; `score` finds no stale offer in either run
and prints the same table under two string hash seeds. The no-repair rows use the new fixer (the
shipped one wrote the wrong fixes above). Every billed call is charged, refused and blocked
answers included; DeepSeek at its peak rate:

| Row | Schema | Hit / fixed / repaired / unknown | Rare | Char + series | Rating | s / call | $ / 1k ideas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `gemini-3.5-flash-lite` | 92.0 % | 69.9 / 3.2 / 0.0 / 26.8 % | 0.6 % | 70.6 % | 88.0 % | 2.5 | 1.57 |
| `gemini-3.5-flash-lite` + repair | 92.0 % | 69.9 / 3.2 / 16.9 / 9.9 % | 0.8 % | 82.4 % | 88.0 % | 3.9 | 2.41 |
| `deepseek-flash` | 100.0 % | 81.9 / 2.3 / 0.0 / 15.7 % | 0.8 % | 76.5 % | 94.0 % | 4.4 | 0.96 |
| `deepseek-flash` + repair | 100.0 % | 81.9 / 2.3 / 10.5 / 5.2 % | 1.1 % | 88.2 % | 94.0 % | 5.6 | 1.33 |

- The repair call took 1.2 s (DeepSeek) and 1.5 s (Gemini) on average and picked 183 of 294
  (DeepSeek) and 236 of 362 (Gemini) offered tags. In the committed DeepSeek run most picks are
  the Danbooru form or a plainer one (`excalibur (fate)` → `excalibur (fate/stay night)`,
  `ankles crossed` → `crossed ankles`, `back to back` → `back-to-back`, `maid outfit` → `maid`,
  `narrow alley` → `alley`, `large tree` → `tree`). The wrong ones are a neighbour sharing a
  word: `soft` and `warm lighting` → `dim lighting`, `soft glow` → `outer glow`, `playful
  expression` → `lustful expression`, `kirisame reimu` → `hakurei reimu`. A repaired tag is in
  the inspector, so a wrong one is visible; tightening the repair is the next step if the images
  show it.
- DeepSeek + repair scored 88.2 % character + series in every recording made since the repair
  round existed, four in all. The no-repair rows moved between recordings (DeepSeek
  64.7–82.4 %), as one idea's alias flips four variants at once. The remaining misses are a
  character whose tag shares no word with what the LLM wrote (`2b (nier:automata)` for `yorha
  no. 2 type b`), a bare name that is another dictionary tag (`fern` is the plant, a hit, so it
  is never repaired to `fern (sousou no frieren)`), and on Gemini live but rare or other aliases
  (`yor forger`, 286 posts, for `yor briar`; `anya forger` for `anya (spy x family)`).
- Gemini answered the explicit Korean idea with a choice that has no message at all, twice. The
  SDK's parser raised `AttributeError` on it; the adapter now reads it as no answer, so the job
  fails with "did not return … valid variants" like the other silent blocks. Both calls are
  charged: the usage is read off the raw body before the parse (420 input tokens each).
- Dictionary retrieval before generation stays out while the default provider leaves 5.2 % of
  its tags unknown.

Live check in the app (scratch data dir with model junctions and no LoRAs, DeepSeek, headless
Chrome over CDP with DOM events only): Expand on, locked tags `masterpiece, best quality,
score_7`, an agent-written picnic idea, batch 2. Each job ran expansion (1.8–2.1 s) and one repair
call (0.9–1.0 s), then sampled a 1024² image. Image #4's inspector read "Fixed clouds → cloud",
"Repaired petals on wind → petals in wind", "Dropped fluffy clouds (unknown), warm light
(unknown)", "Rare afternoon (51 posts)"; image #3 had two repairs (`swirling petals` →
`falling petals`, `warm lighting` → `warm colors`). The four images match the idea.

### Tag adherence (2026-10-28)

Each expanded image now records how much of its request the render shows. `origin.requested`
holds the kept general and character tags (normalised; a comic render leaves out what
monochrome removed). When the queue stores an image's PixAI tags, `Store.set_tags` compares
them with that list and writes `Artifact.adherence`: found, missed, and outside, which means
not in PixAI's vocabulary (`Tagger.vocabulary()`, from its `config.json`) and so not counted.
The same tags the gallery searches are used, so no second tagger call runs. The backfill and the
on-demand tagging write it the same way. The inspector shows "Adherence 19 / 28 requested tags
found · 2 outside the tagger's vocabulary" under Expanded from, followed by the missed tags.
Images made before this have no `requested` and show no line.

`tools/eval_expand.py render` draws `SUBSET` through the running app. That is 8 safe ideas (one
character, two, Korean, none), one image each with the same seed for every provider.
`adherence` prints the table. Run on 2026-10-28 on the scratch data dir:

| Run | Images | Found / in vocabulary | Per-image mean | Outside the vocabulary |
| --- | --- | --- | --- | --- |
| `deepseek-flash` | 8 / 8 | 138 / 208 (66.3 %) | 66.6 % | 20 / 228 (8.8 %) |
| `gemini-3.5-flash-lite` | 7 / 8 | 101 / 115 (87.8 %) | 87.8 % | 10 / 125 (8.0 %) |

- Gemini asks for fewer tags (18 per image against 28), so its share is higher.
  DeepSeek still has more tags found per image (17 against 14). The share alone does not rank
  the providers.
- DeepSeek's misses are mostly framing and light that the tagger rarely reports above its
  threshold (`wide shot` 4, `sunlight` 3, `from side` 3, `cowboy shot` 2). Its other misses are
  contradictions inside one prompt: `closed eyes` with `aqua eyes`, and `eyes closed` with `red
  eyes`.
- `cinematic composition` is outside PixAI's vocabulary (6 of DeepSeek's 20 outside), and so are
  some characters (`loid forger`) and some actions (`crouching`). That is why the outside count
  stays apart from the denominator.
- Gemini refused `ko-neon-umbrella` (a girl with a clear umbrella on a neon street) twice. The job
  failed with "did not return 1 valid variants", and the row has no adherence.

### Structured order and translation first (2026-10-30)

What changed, and why (overview decision log, "F2 Korean input, every provider" and "F2 tag order
by slots"):

- A Korean idea is translated by the `translate_provider` default model before every expansion,
  hosted or local; `origin.idea_en` holds the English the expander read. The translator keeps the
  idea's form: in the first live run it turned a descriptive idea into a tag list, so the
  translation prompt now forbids that. When the translation fails (a Gemini silent block, which
  came as a choice with no message and crashed `translate` in the first eval run), a hosted
  expander reads the Korean as written and `idea_en` stays empty; a local job fails with the
  reason, as before.
- The variant schema is slotted: `rating`, `kind` (instruction | description), `subjects[]`
  {`count`, `character`, `series`, `appearance[]`, `clothing[]`, `expression_pose[]`},
  `composition[]`, `setting[]`, `lighting[]`, `caption`. `tags.assemble` writes locked tags,
  rating, the count tags summed per kind (`1girl` + `1girl` → `2girls`), each subject's block,
  then composition, setting and lighting, each tag once, then the caption. An instruction keeps
  its caption's first clause, a description its first three sentences.
- Selected character sheets are context, not locked tags: `cast.sheet_tags` splits a sheet into
  identity and the replaceable rest. Identity is a character or series tag by the dictionary, a
  lasting trait (a body word such as hair, eyes, skin, and otherwise only words of a closed
  trait list: colours, lengths, sizes, shapes, animal kinds — `blue eyes`, `very long hair`,
  `cat ears`), or a tag the dictionary does not know with no body, clothing or state word (an
  original character's name); everything else (clothing, expression, pose, setting) is
  replaceable. Review round 1 found the first split, "anything without a clothing word", locked
  `standing` and `outdoors`; round 2 found a body word locked `closed eyes` and `hand in own
  hair`, and round 3, after a list of state words was subtracted, `clenched teeth` and `licking
  lips`. A list of states cannot be complete, so identity is now granted by a closed list and
  defaults to replaceable: a trait missing from the list is still copied unless the idea changes
  it, while a state wrongly locked could not be replaced at all. Code writes the identity into the sheet's subject (the one naming its character,
  else the next unclaimed one, else a block of its own); a replaceable tag appears only where the
  model kept it. Sheet tags are never dictionary-checked, repaired or repeated.

The first eval recording on the slots lost DeepSeek's hit rate (72.6 %, against 81.9 %): with a
slot per kind the model wrote 39 tags per variant instead of 27, and filled lighting (42 %
unknown) and setting (33 %) with phrases such as `warm light`, `bright`, `fair skin`, `adult`.
Real Danbooru examples per slot and the rule "leave a slot short rather than invent a phrase"
brought it back. The same rule left the random-outfit live check with empty clothing, so the sheet
rule now asks for a concrete outfit.

Real calls, 2026-10-31, all 25 ideas × 4 variants, on the instructions as committed after review
round 1. Each Korean idea's row records its translation (seconds, tokens, the translator's model),
and both time and cost below include it; the earlier table here left it out:

| Row | Schema | Hit / fixed / repaired / unknown | Rare | Char + series | Rating | s / call | $ / 1k ideas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `deepseek-flash` | 92.0 % | 90.7 / 1.8 / 0.0 / 7.6 % | 0.4 % | 76.5 % | 98.0 % | 5.0 | 1.70 |
| `deepseek-flash` + repair | 92.0 % | 90.7 / 1.8 / 5.0 / 2.6 % | 0.4 % | 82.4 % | 98.0 % | 5.9 | 1.93 |
| `gemini-3.5-flash-lite` | 96.0 % | 84.1 / 1.4 / 0.0 / 14.5 % | 0.5 % | 58.8 % | 88.0 % | 2.8 | 2.34 |
| `gemini-3.5-flash-lite` + repair | 96.0 % | 84.1 / 1.4 / 8.3 / 6.2 % | 0.5 % | 82.4 % | 88.0 % | 3.8 | 2.77 |

- Hit rose for both (DeepSeek 81.9 → 90.7 %, Gemini 69.9 → 84.1 %).
- The nine Korean ideas were translated by `gemini-3.5-flash-lite` in 0.8 s (DeepSeek run) and
  0.6 s (Gemini run) on average; one translation per run was blocked, and that idea was expanded
  from the Korean as written.
- Character + series with the repair: DeepSeek 88.2 → 82.4 %, Gemini 82.4 → 82.4 %. Unknown
  character tags: DeepSeek 4 of 92 (`kamado tanjiro`, all four variants of one idea), Gemini 20
  of 92 (`asuka langley`, `saber`, `raiden shogun (genshin impact)` among them). One idea's miss
  moves four variants at once, as noted for the repair round above, and the no-repair rows have
  moved between recordings. Not a criterion of this change, and the repair round is outside its
  scope.
- DeepSeek failed `ko-bed-couple` on both tries.

Live through the app (scratch data dir, Gemini, seed 4242, after review round 1), with the sheets
"Miku" (`hatsune miku, vocaloid, twintails, very long hair, aqua hair, aqua eyes, detached
sleeves, necktie, black skirt`) and "Aoi" (`black hair, blue eyes, short hair, suit, necktie,
standing, outdoors`):

- `미쿠의 랜덤 의상을 토대로 생성해줘` with Miku's chip: kind instruction, idea_en "Generate based
  on Miku's random outfit.", stored prompt `safe, 1girl, hatsune miku, vocaloid, twintails, very
  long hair, aqua hair, aqua eyes, sailor dress, white dress, blue sailor collar, smile, standing,
  looking at viewer, upper body, portrait, indoors, room. Miku in a casual sailor dress.` The
  sheet's clothing is gone, its identity is there, and the image shows her in a sailor dress.
- `비 오는 밤, 네온사인이 비치는 골목에서 투명 우산을 쓴 소녀가 뒤돌아본다`: kind description,
  idea_en "A rainy night, a girl with a transparent umbrella looks back in a neon-lit alleyway.",
  stored prompt `safe, 1girl, black hair, long hair, brown eyes, raincoat, transparent umbrella,
  holding umbrella, looking back, serious, standing, cowboy shot, full body, alley, city, wet
  ground, night, rain, neon lights, reflection. A girl stands in a wet alleyway during a rainy
  night, holding a transparent umbrella and looking back over her shoulder. Neon signs cast
  colorful reflections on the puddles and pavement around her.`
- `아오이가 비키니를 입고 실내에 앉아 있는 모습으로 그려줘` with Aoi's chip: stored prompt `safe,
  1girl, black hair, blue eyes, short hair, bikini, sitting, upper body, indoors, room. Aoi sits
  indoors while wearing a bikini, looking towards the viewer. The room has a simple indoor
  background.` The sheet's `suit, necktie, standing, outdoors` gave way; its hair and eyes stayed.

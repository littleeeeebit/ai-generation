# Phase 24 — The same lead in every Anima panel (SnapRef reference + identity check)

Goal: a lead stays the same person across Anima panels. A character sheet gets a white-background
reference render; the SnapRef reference adapter, ported into the Anima pipeline, reads that
reference in every panel the lead is in; and a tagger identity check picks among the candidates
before the aesthetic score does.

Prerequisite: [Phase 23](23-automation.md) (run to end; its rainy-café situation and leads 하나 and
미나 are the measurement case). [MOSS 3](../moss/3-comic-renderer.md) set the rule for which lead's
reference a panel uses (`service.picture_lead`); this phase applies that rule to Anima.

## Decisions this phase rests on

| Decision | Chosen | Rejected |
| --- | --- | --- |
| How Anima gets a reference | Port SnapRef v1a's K/V-cache adapter and feed it a white-background sheet render. The tagger identity check still chooses the candidate | A face detailer seeded from the reference on its own; training a LoRA per character |
| Which checkpoint | Measure 2.9B transfer first; base v1.0 is the fallback | Assuming the block map is enough |

Why: Anima had no way to condition on a reference picture. SnapRef is trained for Anima, needs no
per-character training, and works by the same mechanism the repository already ported for MOSS
CharRef. The check stays because an adapter can drift on outfits and small details, and because
transfer to 2.9B is unproven. SnapRef was trained on base v1.0 (28 blocks). The comic renders on 2.9B
through a block map, which leaves 12 blocks without reference training, so the grid decides.

## Verified facts (2026-11-02)

From the weights' header (`models/controlnet/snapref-v1a/snapref_v1a.safetensors`, catalogue pin
`0ppxnhximxr/snapref-v1a@1771ed53…`, matching the repository's `SHA256SUMS`) and the upstream node
(`github.com/0ppxnhximxr/snapref`, `comfyui_nodes/snapref/__init__.py` and `deploy/remap_anima29.py`, read at
`bb2e2f36`):

- Format: metadata key `anima_ref_kv` = `{"format": "anima_ref_kv/1", "base": "anima-base-v1.0.safetensors",
  "ref_t": 10, "modes": ["cs", "char"], "step": 10000, "version": "v1a"}`. Tensor keys are
  `anima_ref_kv.<stream>.blocks.<0..27>.<module>.{lora_down,lora_up,alpha}`, plus `anima_ref_kv.mode_embed` [2, 2048].
- Streams: `ref` is rank 128 / alpha 128 on `self_attn.{q,k,v,output}_proj`, `mlp.layer1`,
  `mlp.layer2`, `cross_attn.q_proj` and `cross_attn.output_proj` (8 modules × 28 blocks). `tgt` is
  rank 64 / alpha 64 on `self_attn.{q,k,v,output}_proj` only (4 × 28).
- The reference runs once per sampling run through its own stream: sigma 0, its RoPE frame at
  t = `ref_t` (10), centred on the target's latent grid, and the mode embedding added to the
  timestep embedding. Every block's self-attention K/V is kept after the QK norm and RoPE. Under fp16 compute the
  residual stream is fp32 ("fp16 overflows → NaN K/V → black image"); bf16 keeps its own.
- Target: the `tgt` stream is on in every target forward. A forward that reads the reference
  prepends the reference K/V in self-attention. `strength` is a log-scale bias on the reference keys'
  logits (0 = as trained), applied without a mask: the target and reference groups are attended
  separately and merged by log-sum-exp.
- `ref_in_uncond` defaults to off: only the conditional branch reads the reference, so CFG pushes toward it.
- Ref guidance: both CFG branches read the reference, plus one extra unconditional call without it.
  After CFG, `(rg − 1)(uncond_ref − uncond_noref)` is added in x0 space, then the APG correction
  drops the update's component parallel to the conditional prediction. That is one extra model
  call per step.
- Two characters: the node's own doc says to "stitch two references side by side into one image and say
  who is left / right in the prompt".
- 2.9B: `remap_anima29.py` inserts blocks at `[2, 5, 8, 11, 14, 17, 21, 24, 27, 30, 33, 36]` and moves
  the 28 base blocks to the rest. Inserted blocks get no LoRA. This is the same list as our
  `anima-2.9b/block_map.json` (written by `tools/convert_anima29b.py`).
- Licence: code Apache-2.0; weights under the CircleStone Labs Non-Commercial License v1.2, the
  same terms as the LLLites (`NOTICE.txt`: a derivative of Anima base v1.0). Outputs are not
  restricted (§2e). No commercial-licence review here.
- Upstream also has v1b and v2a previews. Its README still names v1a the recommended release, so
  the pin stays on v1a.

## Scope

In: the white-background reference render on the character sheet; `engine/snapref.py` and its
install/apply/clear in the Anima pipeline; the comic's per-panel reference (one or two stitched
leads); the identity check, its retry and the inspector; the grid, VRAM and live checks.

Out: per-character LoRA training; MOSS/CharRef changes; commercial-licence review beyond recording
the terms above.

## Repository changes

```text
backend/studio/engine/snapref.py        the port: load + verify, block placement, encode, read, ref guidance
backend/studio/engine/catalogue.py      snapref-v1a pinned entry with SHA256SUMS (tools/fetch_models.py)
backend/studio/pipelines/anima_base.py  SnapRef request; apply/clear around sampling; cache/tail off under ref guidance
backend/studio/pipelines/t2i_anima.py   `snapref` on t2i.anima
backend/studio/recipes/character.py     character.reference: the sheet's white-background reference
backend/studio/api/app.py               POST /characters/{id}/reference
backend/studio/comic/identity.py        identity tags from the sheet, check, threshold
backend/studio/comic/service.py         picture_leads/pictures/snapref_images; identity record; retry plan
backend/studio/recipes/comic.py         the identity check before scoring and its one retry
frontend/src/Characters.tsx             '참고 그림 만들기'
frontend/src/comic/CandidatePicker.tsx  each candidate's agreement and what it missed
tools/identity_grid.py                  the measurement grid through the app
```

## Work items

### 1. The sheet's reference

'참고 그림 만들기' on the character sheet submits `character.reference`. That job renders the
sheet's tags and Anima LoRAs on t2i.anima with `white background, simple background, full body,
standing, looking at viewer` at 2:3, 1 MP. It stores the image as the sheet's first reference; any
earlier references move down, and one past the cap drops off. An Anima panel then picks its leads
the way a MOSS panel does (`service.picture_lead`: first staged lead, right to left).

### 2. The port

`engine/snapref.py` loads the pinned file, checks it against SHA256SUMS once per (path, size, mtime),
and splits the `ref` and `tgt` streams. It places 28-block modules on 2.9B through `lora.load_block_map`.
`install` (at model load, after the LLLites, before the step cache and compile) wraps every block
linear and gives every `attn1` a processor that stays inert until `apply`. `apply` VAE-encodes the
reference, shrunk to `megapixels`, and runs it once through the blocks with the `ref` stream on, at
t = 0, RoPE frame `ref_t` and the mode embedding, recording each block's K/V. It then switches the
`tgt` stream on. The target's self-attention prepends the recorded K/V under the log-scale strength
bias. `ref_in_uncond` is off by default. Ref guidance makes one extra unconditional call per step,
corrected by APG. While it is on, the step cache and the CFG tail truncation are off, and the
job's timing notes say so. `clear` puts everything back.

### 3. Two leads

A panel's first two staged leads have their references stitched side by side, in staging order: the
one staged right goes in the right half. The phase 19.5 hint sentence already names left and right in
the prompt. A lead without a reference is drawn from tags, and a notice says so.

### 4. Identity check

Each candidate's PixAI tags are matched against its leads' identity tags with `tagger.adherence`.
Those tags are the sheet tags the dictionary files as general that name hair colour, length or
style, eye colour, or an outfit noun, limited to what the final prompt still asks for. Candidates
under `THRESHOLD` are dropped before aesthetic scoring. If no candidate agrees, the panel renders
once more at SnapRef strength + 1: as many candidates again as the group has (indices `count` to
`2*count-1`, below `MAX_INDEX` = 16), once per group, so a resumed run never retries again. A
dropped candidate is never selected automatically: when none agrees even after the retry, the run
waits in review with no selection and a score error saying so, and the user keeps one by hand,
a dropped one included. The candidate picker shows each candidate's agreement and the tags it
missed.

Storage stays readable, recoverable and rewritable by the PR base (962d721). Its `PanelCandidate`
forbids unknown fields, it knows fewer statuses and `selected_by` values, and its recovery looks up
every pending step's candidate in the stored group. The split happens where every episode row is
written (`service._candidate_storage`, called from `_sfx_storage`) and is undone where the stage
state is read (`service._candidate_give`, from `state`), as the sound fields are. The base sees each
group as it was before its identity check: its own `count` candidates, their steps, and a selection
among them, with a dropped candidate stored as `rendered` or `scored`. Held under the stage-state
key `identity_checks`:

- `checks`: each rendered candidate's check, retry strength and drop, keyed by its image
  (`raw_artifact_id`). A group the base carries into a new run (its keep with face detail on, its
  resume) keeps them, and an entry whose image is gone is ignored.
- `runs`: per run, the retry candidates (index `count` and up), their steps, and a selection among
  them. A run the base wrote from a carried group (`resumed_from`, same base seed) takes the retry
  candidates of the run it came from.

After a rollback the base picks as it did before plan 24 (a single candidate is chosen without a
check). This version never selects automatically before the check: a single candidate whose job
failed before its requested check ran (`checks_identity` on the run) is not settled by recovery but
left failed, and its resume checks it before choosing.

### 5. The grid

`tools/identity_grid.py` runs through the app. It draws each lead's reference by the sheet route,
then renders four fixed panels from the phase-23 situation (하나 alone, 미나 alone, both twice) at
two fixed seeds under three conditions: tags only, SnapRef on 2.9B, and SnapRef with ref guidance
6. It records two identity agreements per panel, plus seconds per candidate and peak VRAM:

- sheet agreement: the comic's own check. The prompt asks for these tags too, so tags only is
  expected near its ceiling here.
- reference agreement: the share of the identity tags (same categories: hair, eyes, outfit) the
  tagger reads on the leads' references that the render shows. This catches things the sheet never
  named, such as 미나's pink cardigan and black pantyhose. It is what SnapRef is for.

**Margin, set before the first agreement was computed:** SnapRef on 2.9B passes if its mean
reference agreement is at least 0.10 above tags only, and its mean sheet agreement is no more than
0.05 below. If it does not pass, SnapRef on base v1.0 is measured the same way, and the renderer
takes whichever condition passes.

### 6. VRAM

Peak under 10 GB on the 3080 with a 1 MP reference. When the K/V cache plus `WORKING_GIB` would not
fit in free VRAM, `ref_megapixels` falls to 0.5 and a timing note records it.

## Checks

### Automated

`backend/tests/test_snapref.py` covers:

- the SHA256SUMS check, and placement through the block map;
- explicit RoPE positions equal to the model's grid;
- the log-sum-exp merge equal to softmax over the biased reference keys;
- recording once and reading per pass (cond only, `in_uncond`, ref guidance);
- the mode embedding;
- the 0.5 MP fallback note, the K/V size, stitch, shrink and APG.

`backend/tests/test_comic_identity.py` covers identity tags by category, drop before scoring, the
one retry at strength + 1 for groups of 1, 5 and 8, no automatic selection when none agrees (with
and without a retry) and a dropped candidate kept by hand, a resumed run that never retries again,
recovery that never chooses a single candidate whose check did not run, and the PR-base application
(a 962d721 checkout run as a subprocess on the same data dir) reading, editing, recovering a group
interrupted in its retry, keeping a candidate with face detail on, and resuming. After each of
these, this version still reads every check, drop and retry candidate. Also covered: stitched
order, the no-reference notice, and the sheet's reference route. `backend/tests/test_fetch_models.py` covers the SHA256SUMS check
of a pinned entry.

### Live in the app

On a scratch data dir, through the browser: draw both leads' references with '참고 그림 만들기'.
Then run the phase-23 situation to the end on Anima, open the panel inspector's agreement, and
export. The exported pages and the references go together in one grid image. Afterwards, kill the
node.exe on 5173 by PID.

## Outcome (2026-11-02)

### Grid (`tools/identity_grid.py`, 2.9B, 1 MP, seeds 20261102/20261103, threshold 0.6)

![References, then each panel and seed under tags only, SnapRef, SnapRef + ref guidance 6](assets/phase24/identity-grid.jpg)

| Condition | Mean sheet agreement | Mean reference agreement | Sheet ≥ 0.6 | s / candidate (median) | Job peak VRAM | Passes |
| --- | --- | --- | --- | --- | --- | --- |
| Tags only | 0.988 | 0.427 | 8/8 | 10.3 | 4.95 GiB | — |
| SnapRef, 2.9B | 1.000 | 0.534 (+0.107) | 8/8 | 14.8 | 6.52 GiB | yes |
| SnapRef + ref guidance 6 | 0.963 | 0.526 (+0.099) | 8/8 | 42.1 | 6.55 GiB | no |

Reference agreement per panel (tags only → SnapRef):

| Panel | Tags only | SnapRef |
| --- | --- | --- |
| hana-window | 0.54 | 0.71 |
| mina-umbrella | 0.41 | 0.48 |
| offer | 0.50 | 0.59 |
| laugh | 0.26 | 0.37 |

All four panels gain. Shoes, socks and legs are out of frame in cowboy and upper-body shots, yet they count as missed under every condition. That keeps every reference share low, but evenly across conditions.

- As expected, sheet agreement sits at its ceiling for tags only, because the prompt asks for those same tags. It cannot measure what SnapRef adds; reference agreement can.
- By eye the difference is larger than +0.107 says. Under tags only, 미나's cardigan comes out beige, grey or brown from cell to cell, and 하나 loses the vest and armband. Under SnapRef, the pink cardigan, the navy vest, the armband and the pleated skirt carry into every panel.
- The first SnapRef render took 46 s. That was compile warm-up for the new attention path; warm renders take 14.6–16.5 s.

### Decisions made from it

| Decision | Chosen | Why |
| --- | --- | --- |
| Checkpoint | SnapRef on 2.9B through the block map; base v1.0 not measured | 2.9B passed the margin set before the run, so the fallback condition never arose |
| Ref guidance | Off by default (`guidance: None`) | It missed the margin (+0.099) at 2.8× the seconds, and with it on the step cache and CFG tail are off |
| Identity check tagging | On the GPU lent between renders (`lend_if_cheap`) | Live, the check ran the tagger on the CPU at 25–34 s a panel, more than the two renders (25 s). With the GPU lent it took 3 s |

### Live check in the app

The app ran on a scratch data dir (`artifacts/identity24/data`), with Vite on 5173 and a visible Chrome driven over CDP using DOM events.

- Character sheets: '참고 그림 만들기' on 하나 and on 미나.
  - First attempt: the job finished in 22.5 s, but the button stayed on "그리는 중…" and the open editor never showed the new picture. TanStack's `refetchInterval` pauses while the window is hidden. Fixed by waiting with the existing `awaitJob` helper.
  - Retried on 미나: "그리는 중…", then the new picture first among the references (1/9 → 2/9), 12 s.
  - Each sheet's first reference is now the new picture (#27, #28).
- Comic: "비 오는 날의 재회" with the phase-23 situation, 하나 and 미나, location 비 오는 카페, Anima, colour, 2 pages, then 끝까지 실행.
  - The panel script stopped once: Gemini wrote two talking close-ups in a row and the craft check refused it after one repair. That is the LLM's output under the existing check; the run's 다시 시도 went on.
  - Run to end finished: 9 panels in 17 min 31 s, with PNG, PDF, CBZ and layered exports.
  - Every panel drew from references. The 1-lead panels used 하나's picture. The 2-lead panels recorded `pictures` as [미나, 하나], right to left as staged, and stitched them 하나 left and 미나 right.
  - Every candidate passed the 0.6 threshold (agreement 0.7–1.0, misses mostly `bob_cut`), so no drop or retry happened live. The automated tests cover those paths.
- Panel inspector (후보 고르기, page 1 panel 4): each candidate shows "인물 일치 90% · 없음: bob_cut" and the group timing "인물 확인 25초".
- After the GPU-lending fix and a backend restart, 다시 그리기 on that panel showed "인물 확인 3초". Then 끝까지 실행 re-ran colour, unify, bubbles and the exports in 51 s.

![The two references beside the exported pages, read right to left](assets/phase24/live-run.jpg)

Judged by eye on the exported pages:

- 하나 is the same person in every panel: bob cut, navy blazer, red ribbon.
- 미나 keeps her reference's beige cardigan in every panel but one. In the re-rendered page 1 panel 4 she wears a grey uniform jacket.
- 미나 also wears 하나's red ribbon in most two-lead panels; her reference has none.

Both are bleed between the halves of a stitched reference. The identity check cannot see them: it reads each lead's sheet tags, not who wears which tag. That candidate scored 100%.

### Time and memory

| What | Seconds |
| --- | --- |
| Sheet reference (t2i, 2:3, 1 MP) | 10.6–22.5 (80 s cold, first load) |
| Panel candidate, SnapRef, warm | 10.7–14.1 (live), 14.8 median (grid) |
| Reference encode, a job | 2.8 |
| Identity check, a panel of 2, tagger on the CPU (before the fix) | 25.1–33.9 |
| The same, GPU lent (after) | 3 |

Peak VRAM for the whole card, sampled every second with `nvidia-smi` (desktop included, baseline 1,185 MiB):

- grid: 8,715 MiB;
- live run: 8,616 MiB.

The 10,240 MiB card was never full. The job's own allocated peak was 6.55 GiB with a 1 MP reference (tags only: 4.95 GiB). The K/V-fit check never lowered a reference to 0.5 MP in the 16 SnapRef renders of the grid or the 20 of the live run, so no fallback note appeared. That path is covered by `test_a_cache_that_would_not_fit_drops_to_half_a_megapixel_with_a_note`.

### Left for later

- Bleed between two stitched leads: an outfit or ribbon crossing to the other person. Upstream's v2a previews list stronger `mode char` and multi-reference work. A check per lead (tagging each person's crop) would also catch it. Neither is in this phase.

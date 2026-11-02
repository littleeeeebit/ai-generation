# Cast stage verification

## Looks calibration checkpoint

The episode-style prerequisite is merged in #70 (`cabb250`). No cast slot or looks field has
been implemented at this checkpoint. The proposed looks tags require the person's judgment
before wiring them into slots; the task's other completion conditions remain pending.

Run `node tools/cast_looks_grid.mjs` from the repository root with the normal scratch backend on
8765 and Vite on 5173. It drives the visible browser's existing image form, fills the prompt,
ratio, seed and CFG end, clicks Generate six times, and reads each completed job and image.
Assertions check the submitted seed, prompt, batch, empty LoRAs and disabled expansion. No paid
provider is called. `node --check tools/cast_looks_grid.mjs` also passes. The initial grid below
was produced by the tool at `67a0125`; the current tool reproduces the revised comparison.

The run on 2026-11-02 used `artifacts/cast-stage/data`, with model directory junctions excluding
LoRAs. That folder is empty. The backend uses `STUDIO_COMPILE=0`; every render is sequential.
Outputs under `artifacts/cast-stage/results/` are intentionally outside Git:

- `looks-grid.png`: two rows by three columns, with all prompt tags and settings written in.
- `looks.html`: the same source grid with embedded original images.
- `looks.json`: exact prompts, seeds, job/artifact IDs, dimensions and timing records.
- `{male,female}-{plain,ordinary,attractive}.png`: the six original app outputs.

All six outputs are 832 × 1248 (2:3, 1 MP), Anima engine 2, 30 steps, CFG 4.5, CFG end 1,
seed 20261102. No LoRA, face detail, reference or expansion is applied.

Shared tags: `solo, adult, portrait, upper body, front view, looking at viewer, standing,
neutral expression, white background, simple background, black hair, short hair, brown eyes,
white shirt`. Male adds `1boy, male focus, mature male`; female adds `1girl, mature female`.

| Proposed level | Additional tags | Male artifact | Female artifact |
| --- | --- | --- | --- |
| plain | `small eyes, thick eyebrows, flat nose, round face` | 2 | 5 |
| ordinary | `average face` | 3 | 6 |
| attractive | `beautiful, detailed eyes, symmetrical face` | 4 | 7 |

Visual inspection: the columns differ, but apparent age and shading also change, especially in
the female row. This does not establish a reliable attractiveness control or the person's
approval. Human confirmation is pending. One preliminary render (artifact 1) used the same
male/plain prompt; the first runner polled for `succeeded` rather than the queue's `done` status.
The runner was corrected and the complete six-image run above then passed its assertions.

The grid establishes only the looks comparison on Anima. It does not establish cast persistence,
candidate editing, MOSS behavior, character creation, or run-to-end acceptance.

## Revised comparison and settled redraw limit

The person requested revised tags and selected a cumulative limit of four appearance redraws
per slot, counted across candidate picks. That limit is a requirement for the implementation;
the revised looks tags still require a separate visual judgment.

The revised tool completed six more renders through the same running scratch app. The outputs
are in `artifacts/cast-stage/results/looks-v2/`, with the same filenames as the first comparison.
The source HTML embeds the six original images and writes the exact prompt tags beside them.

The common prompt is `anime screencap, cel shading, flat color, solo, young adult, age 25,
portrait, upper body, front view, looking at viewer, standing, neutral expression, white
background, simple background, black hair, short hair, brown eyes, white shirt`.
Male adds `1boy, male focus`; female adds `1girl`. The previous mature tags are removed.

| Proposed level | Additional tags | Male artifact | Female artifact |
| --- | --- | --- | --- |
| plain | `small eyes, thick eyebrows` | 8 | 11 |
| ordinary | none | 9 | 12 |
| attractive | `bishounen` (male), `bishoujo` (female) | 10 | 13 |

Every job completed at 832 × 1248, seed 20261102, 1 MP, 30 steps, CFG 4.5, CFG end 1.
The first render took 31.027 s including model loading; the remaining five took 16.415–16.864 s.
Peak allocated VRAM was 6.01–6.05 GiB. A readback assertion over jobs 8–13 verified that every
request field except the prompt was identical, including disabled expansion, empty LoRAs,
no face detail and no reference. Result: `PASS: six completed jobs have identical settings,
with only their prompt tags changed`.

Visual inspection: the style is more consistent, but ordinary and attractive remain nearly
identical, especially for the female pair. This is insufficient to claim three reliable looks
levels. The person has not confirmed this revised tag set. Cast implementation and its
acceptance checks remain pending; no repository gate or final verification has been run.

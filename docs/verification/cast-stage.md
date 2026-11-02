# Cast stage verification

## Looks calibration checkpoint

The episode-style prerequisite is merged in #70 (`cabb250`). No cast slot or looks field has
been implemented at this checkpoint. The proposed looks tags require the person's judgment
before wiring them into slots; the task's other completion conditions remain pending.

Run `node tools/cast_looks_grid.mjs` from the repository root with the normal scratch backend on
8765 and Vite on 5173. It drives the visible browser's existing image form, fills the prompt,
ratio, seed and CFG end, clicks Generate six times, and reads each completed job and image.
Assertions check the submitted seed, prompt, batch, empty LoRAs and disabled expansion. No paid
provider is called. `node --check tools/cast_looks_grid.mjs` also passes.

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

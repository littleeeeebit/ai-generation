# Unified comic rendering — MOSS composition and Anima reference correction

## Adopted requirement

The person accepted the three-page hybrid's visual direction and requires the normal comic
generator to use that workflow for everyone. The earlier trial's per-page crop rectangles,
SAM clicks and balloon coordinates are evidence only. They must not become production
lookups, and a successful trial does not establish automatic parity.

The person selected pausing uncertain pages for users. During development, an uncertain
result must be investigated from the actual requests, detections and outputs, followed by
a shared workflow repair and regression check. Page-specific overrides cannot substitute
for solving a reproducible failure. No paid providers, private records or ComfyUI are used.

## One production path

Character portraits use Anima, Danbooru appearance tags and portrait ratios. The creator
still selects candidates and saves sheets. Every comic render then uses a whole-page
natural-language MOSS composition, detected frames and people, validated person masks,
reference-guided Anima inpainting, and vector Korean dialogue on the corrected art.
All newly queued generation and rerender entry points use this path. Remove the comic
renderer selector; do not introduce a fourth selectable mode. Existing images and saved
documents remain readable without deleting or migrating the person's data. Standalone
image generation remains independently selectable.

The shared recipe derives prompts, crops, masks, reference assignment, head protection,
speaker anchors and balloon placement from the episode and actual generated art. Preserve
raw pages, masks, correction outputs and failures as managed artifacts with provenance.
Only validated final outputs reach panel selection, lettering and export. Pixel changes
are bounded by correction masks; any orientation/layout transform is recorded separately.
The artist tag and style strengths enter each appropriate Anima request and the page hash.

Use the existing queue, catalogue, request validation, detectors, SAM, tagger, SnapRef,
inpainting and lettering rather than a separate experiment service. Release competing GPU
models between stages. The baseline is the measured 1024 × 1440 MOSS page with approximately
0.8 MP correction crops on RTX 3080 10 GB, serialized work and persistent step recovery.
Cancellation, restart, stale inputs and a failed dependency must preserve completed work.

## Uncertainty and acceptance

Missing or ambiguous frames/people, contradictory reference assignments, invalid or
overlapping masks, unsafe text cleanup, and invalid final lettering must produce an exact
review reason and resumable work. Never silently use the earlier renderer, assign a person
by an unverified index, accept an unsafe mask, or export a known blocked page as finished.
Use the existing inspector for corrections; bind decisions to the actual artifact/input
hash so late results and edits cannot overwrite newer work.

Verification uses synthetic temporary stores for contracts and regressions, then actual
normal editor actions against isolated stores with real GPU generation. Exercise the
approved story plus unfamiliar layouts/cast, without experiment-coordinate imports.
Inspect the automatic outputs and fix shared failures encountered during development.
Check new-user defaults, character saving, manual render and Run to end agreement,
review/resume, dependency removal, interruption, final speaker/head protection, and
PNG/PDF/CBZ delivery. Regenerate API types for contract changes, audit affected tests after
the code is final, and commit the production implementation and focused evidence. Final
repository verification remains server-owned.

## Editor purpose

Who: the creator generating or correcting an episode.
To do: run one hybrid workflow and resolve a clearly identified uncertain result.
Success: durable corrected pages, safely placed dialogue and ready exports, with provenance
and any remaining review work visible in the existing editor.

Reuse `DESIGN.md`'s existing layout, controls, neutral palette, typography and focus styles.
Show dependency readiness, page stage/progress and specific review actions in the current
render/inspector areas. Do not add another dashboard, palette or renderer choice.

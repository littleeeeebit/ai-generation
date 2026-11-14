# Registered comic boundary verification

The `comic-boundary-editor` browser flow covers the border and margin change. The existing
dialogue flow cannot establish this coverage: its assertions concern saved wording and lettering.

The new flow reuses the isolated committed bootstrap, reviewed-tree inventory, frontend build,
owned subprocesses and receipt writer in `tools/verify_dialogue_local.py`. Its command selects
`--boundaries` before running that committed entry. Both the parent and backend check the same
requested commit before importing the boundary fixture by its measured file path. The isolation,
environment allowlist, artifact location and cleanup contract in
`dialogue-local-contract.md` also applies here.

The fixture registers the production hybrid recipe, scaffold, crop and composite pipelines with
a deterministic image engine. Synthetic catalogue files exist only in the disposable store;
they are never loaded as model weights. Hosted text calls fail immediately. There are no paid
calls, downloads, real gallery reads or GPU generation.

Three scratch episodes cover normal composition, a failed person check that causes one frame
redraw, and three rejected page compositions followed by assembled fallback. The browser opens
each episode, selects a panel, presses Draw, waits for the production job, reloads the saved
page, inspects the rendered canvas and downloads a PNG using the editor's export control.
Each page uses its own requested margins rather than a fixed trim.
The composition page is borderless, the frame-redraw page has a top bleed, and the assembled
page mixes a right bleed, a borderless panel and a bordered panel.

The measured assertions check exact saved frame coordinates, borders and reading order after
lettering, clean final crop pixels, production engine-call counts and the unchanged four-frame
redraw limit. The downloaded 1702 by 2400 PNG must equal the preview SVG rendered to pixels.
The download must also equal clean fixture artwork rendered with the saved border and bleed
settings. Ink bounds are measured against that intended render with a one-pixel tolerance;
borderless contain-fit artwork may leave whitespace inside its exact clip. `measurements.json`
retains requested/result coordinates, resolution, tolerance, expected/observed ink bounds,
edge styles and per-route call records. Browser screenshots,
SVGs, PNGs, HTTP observations and actions remain in the attempt directory.

This synthetic regression flow does not judge generated illustration quality, heads, clothing
or natural scene detail. The focused image tests and the three real pages already accepted by
the user remain the evidence for those properties, recorded in `comic-boundaries.md`.

Registration changes the manifest digest. The application must approve the new command and
expand the local test scope from disposable dialogue fixtures to disposable dialogue and comic
boundary fixtures before server-owned verification can execute it. Registration is not a passing
final verification result and does not authorize another owner, retry, review or publication.

## Development validation

The focused harness run was
`C:/Users/dasdk/anaconda3/envs/ai-generation/python.exe -I artifacts/comic-borders/boundary-registration-dev-4.py`.
It passed all four boundary assertions through the running editor and stopped both owned servers.
Its scratch results are in `artifacts/comic-borders/boundary-registration-dev-4/`; this was a
development check on the worktree, with no registered evidence receipt or final-verification claim.
All three exported pages were also inspected visually: the outlines were continuous, the outer
margins were clear, and no source divider survived. White bands inside the first two frames came
from the existing uniform contain fit and were not trimmed away.

The three-row fallback fixture has straight tier gutters and an unambiguous top-to-bottom path.
It is a geometry stress fixture with nearly equal panels, not a narrative page with the dominant
panel recommended by `docs/knowledge/manga-craft.md`. It makes no claim about narrative rhythm.

## Review round 1 repair

F1 identified that treating borderless and bleed settings as a cleanup exemption retained
the generator's rectangular raster outline. The export regression failed before repair.
The property now tested across seven edge-style combinations is that confirmed raster
scaffolding never supplies an intentional border; only the requested vector outline does.
Unframed scene detail and protected-person refusal are covered by the same style table.

There is one production caller of the shared cleanup. Four other related sites were checked:
the outlined scaffold, the composition prompt requesting outer frames, whole-rectangle frame
redraw replacement, and the canonical renderer's borderless/bleed stroke omission. No additional
production change was needed at those sites. Their raster guides can remain detectable while
the final crop removes proven outlines, and the renderer preserves intentional edge styles.
Shaped frames, contain fitting, generation stages and retry limits remain unchanged.

The test cleanup replaced the two old cases that incorrectly required generated outlines to
survive borderless/bleed cleanup with the final-export property. The shaped-frame preservation
case remains. The registered browser fixture now exercises these styles through all three
production routes; its development result is reported with the repair's current build identity,
separately from server-owned verification and the earlier accepted real illustration pages.

## Review round 2 repair

F2 exposed a gap between recognizing a hand or foot fragment and protecting its pixels during
cleanup. Fragments intentionally skip identity segmentation and correction. Their recorded boxes
now join the page-space protection mask after fresh and recovered segmentation converge. Bounds
round outward to whole pixels and are clipped to their detected frame; no new model call is added.

The property in `test_recognized_fragments_are_preserved_or_pause_before_final_crops` covers four
sides, border/padding/interior contact, and fresh/recovered runs. A confirmed-border intersection
pauses before final cuts. Antialias-only contact preserves every colored fragment pixel, and the
transformed fragment box remains inside the retained crop. Recovered cases also use fractional
bounds and a nonzero frame origin, and forbid a new drawing or body detection.

There is one common protection insertion for both segmentation branches. Besides final border
cleanup, unwanted-text cleanup consumes the augmented mask. The other two fragment consumers,
identity counting and lettering/tail placement, retain their existing semantics: a fragment is
counted as a person but is not promoted to a protected head. No segmentation or correction stage,
retry limit, layout feature or saved original changes.

The repair's development browser check uses synthetic engine output and body detections on an
owned scratch store. It operates the editor to observe the review pause at a border and export
the padding-contact case, then compares retained colored pixels and the downloaded page with
the canonical renderer. Its source/build identities and observations are reported inline for the
current commit, separately from the server's verification owner and earlier real-page acceptance.

The test cleanup retained the existing mask and coordinate-transform tests: they guard different
regressions from the new production-path combination. No obsolete tests, duplicates, stale skips
or stale expected failures were removed.

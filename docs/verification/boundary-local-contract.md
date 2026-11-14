# Registered comic boundary verification

The `comic-boundary-editor` browser flow covers the border and margin change. The existing
dialogue flow cannot establish this coverage: its assertions concern saved wording and lettering.

## Current perimeter intent contract: F1 and F3

The person approved explicit marking in review round 5. The implementation is in `333dabd`,
with its UI and blank-panel follow-ups through `465ef0b`. `content_box` no longer uses an
exterior white gutter to authorize removal of a rectangular perimeter. The round-1 and
round-4 accounts below and in `comic-boundaries.md` describe historical repairs; the current
contract in this section supersedes their earlier classification heuristics.

### F1: generated raster frames without exterior gutters

A current-image `raster` marking permits cleanup for full-canvas artwork, including disabled
vector borders and bleed on all four edges. It does not require exterior pixels. The property
`test_marked_raster_exports_use_only_requested_vector_borders` covers ten edge styles with
and without gutters and checks both clean source pixels and the final PNG against the intended
vector render. With no valid marking, an ambiguous destructive crop pauses before cuts and
cannot silently attach or export the unclean generated frame as a completed panel.

### F3: legitimate perimeter scene detail with exterior gutters

A current-image `scene` marking preserves every crop pixel regardless of white, colored or
absent exterior pixels. The property `test_marked_scene_edges_keep_every_pixel_regardless_of_exterior`
covers ten edge styles, four insets and all three exterior conditions, including aligned
requested/detected boundaries in the ordinary non-bleed case. The property
`test_ambiguous_unclassified_or_stale_markings_pause_before_cropping` checks the safe pause
for missing markings and markings of a different image across the exterior/edge-style table.
Neither gutters nor the absence of a person protection mask establish semantic intent.

The saved `edge_source` must match the inspected composite. The production recipe passes that
identity to the one shared final-crop caller. Changing only intent preserves the generation
hash so saved-stage processing reuses the existing drawing and segmentation; changing the
image invalidates the marking. Two other outline consumers were audited separately: padding
synthesis restores the source pixels, and shaped/legacy redraw replaces the interior while
retaining the original perimeter. They do not use the removed exterior-gutter authorization.

The seven-page synthetic editor comparison and its precise code identities, measurements,
failure history and verification limits are recorded in the round-5 section of
`comic-boundaries.md`. Those browser checks remain applicable to documentation-only changes;
they are development evidence, not server-owned final verification or renewed user acceptance.

The repeated round-5 findings were rechecked on `465ef0b` with:

```text
C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_boundaries.py -k 'marked_raster_exports or marked_scene_edges or ambiguous_unclassified' --tb=short -q
230 passed, 31 deselected in 34.40s
```

This is 20 raster-export cases, 120 scene-preservation cases and 90 pause/refusal cases.
The test cleanup audit retained these three properties: their outcomes are distinct, and no
obsolete tests, duplicates, skips or expected failures were introduced by this documentation
clarification. No rendering, schema, fixture or browser code changed in this recheck.

## Registered flow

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
If ambiguous perimeter artwork pauses the job, the browser opens the correction image,
saves an image-bound marking and uses saved-stage processing before reopening and exporting.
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

## Review round 1 repair (historical)

The current explicit-marking contract above supersedes this earlier classification approach.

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

## Review round 6: changed markings require fresh crops

F4 reproduced an accepted image whose current perimeter decision differed from its applied
marking. Generic stale-image attention was overridable and the runner's generation hash stayed
current. The property is now: changing an applied marking in either direction blocks every new
export, including attention overrides and ready-cache reuse, until saved-stage processing applies
that marking. Previously frozen historical exports remain stored.

`hybrid_service.edge_problem` supplies the blocking reason to preflight and the common
`export.begin` boundary. That boundary has two production callers: the export API and Run to End.
Separately, the runner's render planner schedules retained-stage recovery for the mismatch, and
its review collector excludes those stale crops from automatic acceptance. Generation hashes,
generation stages and retry limits remain unchanged.

`test_perimeter_reclassification_cannot_export_until_saved_crops_are_reprocessed` covers both
directions across four formats, both attention-override values and both cache states. It failed
in both directions before repair. It also verifies source reuse, corrected pixels and successful
export after reprocessing. `test_run_to_end_reprocesses_accepted_perimeter_changes_without_generation`
covers both directions through the complete runner: accepted artwork is reprocessed, accepted
again and exported without another drawing or reference correction.

## Review round 7: rollback-compatible perimeter storage

F5 reproduced forbidden perimeter fields in the frozen schema-3 startup reader and the frozen
version-1 layered importer. The storage property is that every current and retained page document
remains readable by its declared schema, while current readers recover source-bound perimeter
markings without losing an older reader's edits.

The shared page projection holds nondefault markings in `stage_state_json.perimeter`, a version-1
extension indexed by panel ID. Current page reads and removed-page restoration hydrate the
markings. The three durable producers using this projection are episode creation, ordinary page
writes and layered import; startup also uses it as a normalization probe. Existing inline branch
documents normalize once on current startup, before a later rollback. This preserves page content
and artwork references and never rewrites image files. Default/reset markings need no extension;
entries absent from both current and retained pages are pruned. Conflicting saves remain atomic.

Separately, layered version 1 exports finished crops without the two perimeter fields. A marking
classifies the retained hybrid composite, which that package does not carry as a resumable source.
Both importers retain the finished artwork and reading order; the current importer defaults its
markings to unclassified. This avoids transporting a misleading source ID or extending version 1
page documents. No document version, generation stage, layout, retry limit or API model changes.

The property tables cover all three marking states against the actual frozen startup reader and
version-1 importer. They also cover base edits and removed-page restoration, current/retained
inline normalization, reset/pruning, stale-save refusal and current layered round trips. Existing
generated-balloon rollback cases remain because they protect a separate extension in the same
projection. No tests or stale skips/expected failures were removed in the cleanup audit.

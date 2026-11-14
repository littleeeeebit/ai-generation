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

The measured assertions check exact saved frame coordinates, borders and reading order after
lettering, clean final crop pixels, production engine-call counts and the unchanged four-frame
redraw limit. The downloaded 1702 by 2400 PNG must equal the preview SVG rendered to pixels.
Its outer ink bounds must match the requested frames within half the centered border stroke
plus one pixel of antialiasing. `measurements.json` retains requested/result coordinates,
resolution, tolerance, observed ink bounds and per-route call records. Browser screenshots,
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

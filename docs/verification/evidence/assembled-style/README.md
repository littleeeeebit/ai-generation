# Assembled-style execution packet

These files retain the implementation owner's actual executions on the local Windows host for
[the frames-drawn-alone evidence](../../assembled-style.md). They are owner records, not
server-certified results. Every record is a copy of, or a projection from, what the app stored
in the agent-owned scratch store `artifacts/assembled-style/live` (git-ignored) or logged on its
backend; nothing in them was generated for this packet. [`drivers/packet.py`](drivers/packet.py)
is the script that built them, and [the manifest](manifest.json) hashes every file.

## Where each result came from

| File | Contents |
| --- | --- |
| [routes.json](routes.json) | Per job: fixture, page, created and finished times (UTC), the backend log it ran under, job and run status, the route actually taken (`composed`, or `assembled` when the saved analysis records the fallback), every refused whole-page composition with its review, and per frame the scripted shot, cast count, frame size and every attempt with its artifact id, seed, drawn size, the exact request prompt and negative prompt, detected faces and review |
| [measurements.json](measurements.json) | Nearest-face share of the frame height for 19 accepted frames drawn alone: the plain cover cut, the cut before review F1 and the current cut, each computed by `hybrid.cover` from the saved drawing size and detected faces |
| [backends.json](backends.json) | Each backend log's first and last line (local time, UTC+9) and the committed code it served |
| [api-requests.txt](api-requests.txt) | Every `POST`, `PATCH`, `PUT` and `DELETE` on `/comics` the editor and drivers made, as uvicorn logged them |
| [images/](images) | The three exported pages, job 18's saved assembled page, job 24's two accepted frames drawn alone on an assembled page, and the comparison sheets the person reviewed |
| [editor/](editor) | Editor screenshots taken by the drivers in the visible, maximized Chrome (classification, the staging block and "export anyway", export, queued page) |
| [drivers/](drivers) | The seed scripts that created the two agent-authored episodes through the API, the Playwright drivers that pressed Draw, Retry, Cancel and Export in the editor, their receipts, and the episode fixtures |
| [tests/](tests) | Focused test output for the changed hybrid behaviour at the reviewed head, with its identity |

## Routes

| Job | Fixture | Route | Backend | Outcome |
| --- | --- | --- | --- | --- |
| 16 | episode, page 1 | composed | backend2 | done, exported (`images/job16-composed-export.png`) |
| 18 | episode, page 3 | assembled after 3 refused compositions | backend2 | done (`images/job18-assembled-page.png`) |
| 20 | episode, page 2 | assembled after 3 refused compositions | backend4 | bounded stop after four frame redraws |
| 21 → 23 | episode, page 3 | composed, frames redrawn | backend4 | 21 stopped for unclassified perimeter artwork; after Perimeter artwork was chosen, 23 done, exported (`images/job23-redraw-export.png`) |
| 22 | episode-b, page 1 | composed | backend4 | cancelled from the editor during a frame redraw |
| 24, 25 | episode-b, page 1 | assembled after 3 refused compositions | backend4 | frames 1 and 2 accepted; frame 3 stopped after four refused redraws; Retry 25 replayed it |
| 26, 27 | episode-b, page 1 | composed after 2 refused compositions | backend5 | 26 stopped for unclassified perimeter artwork; 27 done |
| 28 | episode-b, page 1 | composed after 2 refused compositions, four frames redrawn | backend6 | done, exported (`images/job28-redraw-export.png`) |

All providers were empty in these runs (0 paid calls). Generation ran on the local MOSS and
Anima engines of this host.

## Reuse mapping to the reviewed head

The live jobs ran before review F1. Between their code and the reviewed head, `backend/studio`
changed only in two places, and no prompt, style line or negative prompt changed after `2dd122b`
(`git diff 2dd122b <head> -- backend/studio`):

- `858fb89`, `hybrid.inner_border` checks a frame drawn alone against its whole drawing. Job 28
  ran it; jobs 20 to 27 ran the earlier check, which refused the 8 drawings listed in the
  evidence. Their refusals are not reused as current behaviour.
- `ff8bde9`, `hybrid.cover` keeps each figure's body extent for its shot (review F1). Only the
  final cut of a drawing to its frame changes. The drawings, prompts, faces and checks the jobs
  ran are unchanged, so `measurements.json` recomputes the current cut from the saved drawing
  sizes and faces with the committed function rather than claiming a fresh run. Exported pages
  in `images/` show the cut the jobs made, which is the `face_share_cut_before_f1` column.

Jobs 16 and 18 ran on backend2, whose code is 540b48d with possibly uncommitted parts of
`20932e3` (its start falls between the two commits). Job 16 is a composed page, whose prompt this
task did not change. Job 18's assembled frames used the intermediate wording that `2dd122b`
replaced; it is kept as the finished assembled export the person compared, not as final-code
output.

The person's acceptance of the style (2026-11-16) and of this evidence in place of a finished
final-code assembled export were given on these images, before review F1. The F1 cut lowers the
measured two-person bust share from about 0.29 to 0.25 and the close-up from 0.47 to 0.41.

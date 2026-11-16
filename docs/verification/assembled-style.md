# Frames drawn alone: line-art style and shot size

This task makes a frame drawn alone (a frame redraw, or every frame of an assembled page) match
a composed page's drawing style and its scripted shot. It keeps the assembled fallback, the model
stack, every stage and every limit (`FRAME_REDRAWS = 4`, `PAGE_REDRAWS = 2`), and adds no model
call. The rule and its reasons are in `docs/plans/moss/5-hybrid.md`, "A frame drawn alone".

## Traced causes

| Difference | Trace | Change |
| --- | --- | --- |
| Painterly, hazy art | A composed page is drawn from the lead's sheet picture ("Same character and art style as Picture 1") and the ink-framed scaffold. A frame drawn alone has neither (the sheet picture was removed because MOSS pasted it in as a second person), and its prompt said only "anime illustration". MOSS drew film-background paintings with blurred backgrounds. | `hybrid.FRAME_STYLE` names manga line art in the frame's colour mode; `hybrid.FRAME_STYLE_NEGATIVE` adds painterly, photographic and blurred-background terms. The page prompt is unchanged. |
| People too small for the shot | Over 186 composed frames in agent-made scratch runs, the nearest face measured a median 0.51, 0.33, 0.24 and 0.15 of the frame height for close-up, bust, cowboy and full-body shots. Frames drawn alone measured bust 0.25 and cowboy 0.14 to 0.16. | `hybrid.cover` takes the shot's share and body reach (`hybrid.shot_size`) and the faces already detected on the drawing, and scales the cut up toward the faces until the nearest face reaches the share, never past the drawing's pixels, never losing a face, and (review F1, 2026-11-16) never cutting into a figure's body extent for the shot (`hybrid.SHOT_REACH`, face heights below the face top). Full body keeps the proportion check's 8, so a figure keeps its feet (review F1). Close-up, bust and cowboy keep what a frame at their own share holds below the headroom (1.4, 2.4, 3.4; `bb5dd4f`, chosen by the person after the first reach, taken from `pagelayout.BODY` at 1.68 / 3.16 / 5.26, held live busts at 0.22 to 0.25). |
| Softness | A frame is drawn at an SDXL bucket of about 1 MP and scaled to the frame; a very wide strip keeps a band of the drawing (a 6.6:1 strip keeps 36 % of 1536 × 640). | Not changed; the bucket and the cover cut are the existing stages. |

Rejected on the way, live: asking for the head share in words (MOSS kept faces at 0.19 for a
0.33 bust and filled solo close-ups with bystanders and a second Mira), and the words "page" and
"panels" in the style line (a solo close-up came back with inset panels). Neither the flat-grey
scaffold nor a full-body frame reference was reintroduced.

## Live comparison

Agent-made scratch data in `artifacts/assembled-style/live` (git-ignored), driven through the
editor in a visible, maximized Chrome: Draw, Perimeter artwork, saved-stage processing, Retry,
Cancel and PNG export. Providers were empty: **0 paid calls**. The inspectable records (each
job's route, refused compositions, frame sizes, every drawn-alone request prompt and detected
faces, the backend log and code each job ran on, the logged editor requests, the exports, the
editor screenshots, the drivers and the measurements below) are committed in
[the assembled-style packet](evidence/assembled-style/README.md).

| Job | Page | Route | Outcome |
| --- | --- | --- | --- |
| 16 | A, page 1 | Composed, no frame drawn alone | Exported (`page-1-export.png`) |
| 23 (from 21) | A, page 3 | Composed, frames 2 and 3 redrawn on the final code | Exported with "export anyway" (`redraw-page3-job23-export.png`) |
| 18 | A, page 3 | Assembled after three refused compositions, intermediate wording | Exported (shown in `diag/assembled-before-after.png`) |
| 20 | A, page 2 | Assembled, final code | Bounded stop: the solo close-up was refused four times for an extra person; the fixture's shared setting named both people |
| 24, 25 | B, page 1 | Assembled, final code | Frames 1 and 2 accepted; frame 3 stopped after four refused redraws (a duplicate Mira, a pillar read as an inner border, an extra head). Retry 25 replayed the same seeded drawings |
| 26, 27, 28 | B, page 1 | Three more approved Draws: each composed on its third attempt, drawing its own layout | Not assembled. Job 27's frame 2 was refused three times for a mullion read as an inner border (see below). Job 28, on the fixed check, passed its four frame redraws first time; exported (`episode-b-page-1-export.png`) |

No final-code assembled page finished within the approved draws: one fresh Draw in six of
page B assembled (job 24), and it stopped at the unchanged redraw limit. The person accepted the
evidence above in place of a finished assembled export (2026-11-16): job 24's assembled frames
drawn alone on the final style code, job 18's finished assembled export, job 28's frames drawn
alone, and the runner regression for the transition into assembly.

Inner-border refusals of frames drawn alone (`hybrid.inner_border`) were all false in the
scratch runs: 8 distinct drawings, all in strips 5 to 6.6 wide to tall, where the cut keeps a
band in which a mullion or door edge runs unbroken, though it stops at a sill or ledge in the
drawing. Inner borders went from 1 refusal in about 25 drawn-alone attempts before this change to
7 in about 30 after it. The check now requires the line to cross the whole drawing of a frame
drawn alone; composed frames keep the check on their cut. None of the 8 is refused by it, and two
pictures divided edge to edge still are (unit test).

`diag/comparison.png` puts the exports and the final-code frames drawn alone side by side;
`diag/linework-crops.png` compares native pixels. Frames drawn alone now have clean black ink
lines, flat cel shading and line-art backgrounds like the composed page, where the old
assembled page had painted, hazy backgrounds. The person accepted the result as shown
(2026-11-16).

Shot size on the final-code frames drawn alone (nearest face share of the frame height):

| Frame | Shot | Before the cut change | Live cut | First F1 reach (`ff8bde9`) | Current rule (`bb5dd4f`) | Target |
| --- | --- | --- | --- | --- | --- | --- |
| Job 23 frame 2 | bust, two people | 0.21 | 0.29 | 0.25 | 0.29 | 0.33 (the faces span the frame) |
| Job 23 frame 3 | close-up, two people | 0.29 | 0.29 | 0.29 | 0.29 | 0.50 (zooming further cuts a face) |
| Job 24 frame 2 | bust in a 5.2:1 strip | 0.58 | 0.58 | 0.58 | 0.58 | 0.33 (the strip's cover cut already enlarges it) |
| Job 26 frame 2 | bust, two people | 0.22 | 0.28 | 0.22 | 0.28 | 0.33 |
| Job 28 frame 3 | close-up, two people | 0.28 | 0.47 | 0.41 | 0.46 | 0.50 |

"Live cut" is the cut these scratch runs made (bounded by the face boxes alone). The two later
columns are recomputed by `hybrid.cover` from the same saved drawing sizes and detected faces
(`measurements.json` in the packet). They are not app output; the app output on the current rule
is in the next section.

## Current-code check (review round 2)

Review round 2 asked for real artwork through the current cut, correction and export. A resume of
a finished page reuses its saved cut (jobs 29 and 30 made no artifact), so the person approved
fresh Draws, all local with 0 paid calls. The checker (`drivers/fresh_check.py`) compares each
job's saved `comic.page_cut` with `hybrid.cover` under the commit that job's backend served, and
writes expected and observed values in [`fresh/receipt.json`](evidence/assembled-style/fresh/receipt.json):
49 of 50 checks pass; the failure is job 33's real stop.

| Job | Code | Page | Route | Frames drawn alone (face share, app cut) | Outcome |
| --- | --- | --- | --- | --- | --- |
| 31 | `74041da` | B, page 1 | Assembled after three refused compositions | 4 of 4: strips kept the plain cover (bust 0.57, close-up 1.64), large bust 0.14, limited by the drawing's own pixels | Exported (`fresh/job31-export.png`); every cut is identical under `bb5dd4f` |
| 32 → 33 | `74041da` | A, page 3 | Composed, four frames redrawn | Bust 0.23 and 0.22 (first F1 reach) | Correction ran; stopped at the identity check (panel 3); backend 8 was stopped by the agent host's 2-hour limit and job 33 recovered the run from its saved stage |
| 34 | `bb5dd4f` | A, page 3 | Composed after two refused compositions | Wide frame only | Stopped for unclassified perimeter artwork; the changed rule did not run |
| 35 → 36 | `bb5dd4f` | B, page 1 | Composed, frames 1, 3 and 4 redrawn | Close-up strip 1.01 (plain cover); **bust 0.333, the target** | Panel 2 marked Raster frame in the editor, job 36 finished from the saved stage; exported (`fresh/job36-export.png`) |

[`fresh/comparison-acceptance.png`](evidence/assembled-style/fresh/comparison-acceptance.png) puts
the composed baseline, job 31's assembled export and job 36's export side by side, with job 36's
bust and job 33's bust under both reaches. The person accepted the frames drawn alone on
`bb5dd4f` as shown (2026-11-16), with the remaining differences below.

## Remaining differences

- Frames drawn alone use thinner, busier linework and more background detail than the composed
  page's bold, simple shapes, and slightly more saturated colours.
- A full-body face reaches at most 0.12 of the frame (target 0.14) so that the figure keeps its
  feet (review F1).
- A two-person close-up cannot reach the close-up share without losing a face; a very wide strip
  over-magnifies any drawing, since the cut fills the frame (job 31's close-up strip).
- MOSS sometimes draws the figures of a frame drawn alone small; the cut never enlarges past the
  drawing's own pixels (job 31's large bust frame: 0.14 for 0.33).
- Job 31's close-up strip shows Mira twice; the people checks accepted it.
- MOSS still adds duplicate or extra people to some frames drawn alone; the
  existing checks refuse them and the page stops after four redraws, as before this change
  (refusal counts per scratch run: `artifacts/assembled-style/tools/refusals.py`, untracked). A Retry from the saved stage replays the
  same seeded drawings; only a new Draw draws new ones.
- Separate composed-route issue, not changed here: a composition that ignores the scripted layout
  passes when its frame count matches (job 21 drew a 1 / 2 / 1 page for four full-width strips),
  and each picture is then fitted into its strip with white space beside it (job 36's export
  shows it on all four frames). It needs its own task.
- The existing checks stopped pages after correction: the identity check (job 33) and
  unclassified perimeter artwork (jobs 34 and 35).
- MOSS still ignores left/right staging (page 3 panel 1 blocked export until "export anyway").

## Checks

```
conda run -n ai-generation python -m pytest tests/test_comic_hybrid.py -q                # 152 passed (bb5dd4f)
conda run -n ai-generation python -m pytest tests/test_comic_runner.py -q -k "current_outfits or frame_redraw or failed_frame or assembled or cancel_after_saved or people_failures or partial_segmentation"   # 20 passed
```

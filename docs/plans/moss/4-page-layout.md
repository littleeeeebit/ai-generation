# MOSS 4 — a whole page rendered once by MOSS from a JSON layout

Goal: an episode can choose the renderer `moss_page`. Each page is rendered once by MOSS Base +
CharRef from a JSON layout derived by one similarity transform from the accepted layout and the
panel script, started from a scaffold of its frames, upscaled back to the page contract, cut into
its frames, and lettered with vector balloons and Korean placed on the cut panels as on any
renderer. (Revised 2026-11-01 after the live run: the model-drawn balloons were dropped; see
Verified facts and Outcome.)

Out of this plan: MOSS drawing the Korean dialogue (dialogue stays vector); replacing the per-panel
MOSS or Anima renderers or changing the default (Anima); more than one CharRef reference (Picture 1
only); changes to how Mica or Jev choose layouts.

Decisions this plan rests on (the spec `moss-page-layout-renderer`, 2026-11-01):

| Decision | Chosen | Rejected |
| --- | --- | --- |
| What MOSS draws | A wired third renderer: the page's art and its SFX as MOSS text items; the balloons and dialogue are vector (revised after the live run: MOSS's own balloons missed their boxes and held garbled text) | A developer-switch benchmark only; MOSS lettering the dialogue too; model-drawn empty balloons lettered inside (tried, 0 of 7 found at their boxes) |
| Coordinates | One similarity transform T between page space and the MOSS canvas: panel polygons, balloon boxes and lettering keep page coordinates; only the render leaves and re-enters through T and T⁻¹ | Rendering at the page size (4 MP, over the cap); per-stage conversions |
| Frames | The render starts from a scaffold of the page's frames (`init`, strength 0.9) | From noise with the frames only in the prompt (tried: the grid drifted) |
| Sound places | Chosen before the render by the phase-19 energy on synthetic occupancy from assigned head boxes; balloons are placed after, on the real cuts, by the bubble stage | Balloon boxes chosen before the render and verified after with a re-render (built, then dropped with the model-drawn balloons) |
| Colour match | Skipped on `moss_page`: the cuts of one render already share its palette | Running phase 17 on the cuts (it moved page 1's navy panel to purple) |

## Verified facts (2026-11-01)

| Item | Fact | Effect |
| --- | --- | --- |
| Layout prompt | MOSS-Image Base takes a JSON layout as its prompt: `summary` (`caption`, optional `meta`, `canvas` ∈ single / multi_panel / collage, `palette`) and a flat `items` list, each with `label` ∈ object / character / text, `caption`, `bbox` and, for text, `text`; `bbox_coord_space: "abs_centralized"`, `bbox_format: "yxyx"`. It may be combined with natural language (USERGUIDE.md "Layout Prompts (Experimental)", OpenMOSS/MOSS-Image main) | The page prompt is that JSON; CharRef's `Same character and art style as Picture 1.` leads it, added once by t2i.moss as for every reference render |
| Box conversion | The official prompt-enhancer compiler (`skills/moss-image-prompt-enhancer/scripts/compile_prompt.py`) takes abs xyxy pixel boxes, floors left/top and ceils right/bottom (after rounding to 9 decimals), then subtracts `width // 2` and `height // 2`, and writes `[y0, x0, y1, x1]`; it rejects a box outside the canvas or empty after rounding | `pagelayout.compile` does exactly this |
| Canvas | Dimensions must be multiples of 16; the image is generated at the layout's dimensions (the prompt itself carries none) | The canvas is a t2i.moss ratio and megapixels that give those exact pixels (`t2i_moss.size("1024:1440", 1.40625)` is 1024 × 1440) |
| Page contract | Pages are 1702 × 2400 (`lettering.W, H`); exports draw every panel's image into its frame's bounding box through its crop (`render.placement`) | A cut of exactly the frame's box keeps the art where the model drew it |
| SeedVR2 | `upscale.seedvr2` scales the short side by 1.5–4 within `max_resolution`; it offloads the engine and runs as a subprocess | 1024 × 1440 at 1/s = 5/3 is 1707 × 2400; the cut step resizes to the exact size whatever SeedVR2 rounds to |
| Phase 19 | `bubbles.place` chooses balloon boxes and SFX positions from detection records (faces and bodies as fractions of the art) and speaker anchors | Synthetic records built from the assigned head and body boxes feed the same energy before the render to place the sounds; the bubble stage places the balloons on the real detection of the cuts |
| Phase 20 | A Generated bubble with a detected interior is lettered text-only inside it (`lettering.bubble`); `fallback_vector` draws the vector shape; `detect_interior` finds closed light interiors in a ROI | Unchanged on `moss_page`: a balloon the user sets to Generated is painted on the cut as on any renderer |
| Time and memory | MOSS Base + CharRef at 832 × 1216: 119–133 s warm, 158–168 s cold per image, 8880 MiB card peak (MOSS 2, MOSS 3) | 1.4 MP at 50 steps is about 1.4 × that; the prior is replaced by the measured page time |
| Frame overflow | Phase 19 lets up to 20% of a balloon's box lie outside its frame (`bubbles.OUTSIDE`, manga-craft §6) | A sound drawn past its frame is cut off with the frame's box, so the page layout places sounds with at most 3% outside (`pagelayout.OUTSIDE`, the outline's width); `bubbles.place` takes it as a parameter |
| Frames from noise | The first live run (from noise, the layout prompt only) put no page's panels on the layout: page 1's top row came out about twice as tall as its frames, and page 2 had 5–6 panels for a 4-panel layout. Cutting by T⁻¹ of the frames sliced across the drawn panels | The page starts from a scaffold of its own frames (`comic.page_scaffold`: white gutters, each panel mid-grey inside a black outline) through a new `init` / `strength` on t2i.moss |
| Init strength | At shift 5 the sigmas stay high: the last 80% of 50 steps start at σ 0.95, 90% at 0.978, 95% at 0.992. Page 1 at the same seed: 0.8 kept the frames and the flat grey (no drawing), 0.9 kept all four frames and drew them, and at 0.95 the top row ran past its frames again | `PAGE_RENDER["strength"] = 0.9`: 45 of 50 steps run |
| Drawn balloons | From noise MOSS lettered text inside many "empty speech balloon" items (garbled Korean such as 은르인 에이자~), drew some as plain rectangles and left some out. From the scaffold, `detect_interior` found 0 of 7 drawn balloons at their boxes (about 140 × 110 page px): MOSS drew bigger clouds beside them or none, and those stayed on the page empty | The layout asks for no balloons (the summary says so, the negative prompt names them); every line is a vector balloon placed by phase 19 on the real cut |
| Sub-panels | From the scaffold at 0.9 MOSS kept the outer frames but split large frames into panels of their own (a strip across page 1 panel 4; page 2 panel 4 as an umbrella row over two faces) | Each frame's caption says one single scene filling the frame with no inner borders, the summary says exactly N panels, the negative prompt names split and inner panels |
| Colour match | Phase 17 matched each cut to its scene's reference: page 1 panel 4 went from navy to purple, panel 2 from yellow to orange | Skipped on `moss_page` (`PAGE_SKIPS`), recorded per panel |
| Weights on this machine | The repository's `models/` holds MOSS Base; `models/loras` has no CharRef and `models/upscale/seedvr2` is empty | The live run fetches CharRef into the scratch data dir only (`tools/fetch_models.py moss-charref`); pages are resized instead of upscaled, and the notice says so |

## Work items

1. Geometry (`comic/pagelayout.py`). `CAP = (1024, 1440)`. `Transform`: `s = min(capW/1702,
   capH/2400)`, the canvas the multiples of 16 just enclosing the scaled page
   (`ceil16(1702 s) × ceil16(2400 s)`, never over the cap since the cap is a multiple of 16), the
   page centred in it; `to_canvas`, `to_page` (its inverse), boxes both ways. `compile(draft)`:
   the official conversion above, refusing a box outside the canvas. `cut(box)`: a page box in the
   page image brought back to `canvas / s` (2400 tall), where `comic.page_cut` cuts it.
2. Items (`pagelayout.build`). Per panel in reading order: an `object` "panel frame" at its
   polygon's box, its caption the panel's prompt, camera, location and scene tags. Per staged
   person (the scene's staging, `staging.of`, filtered to the panel's cast): a right-to-left
   column of the panel; head box from the shot (`HEAD`: top and height as fractions of the
   panel's height, documented in the module), body box under it; leads are `character` items
   captioned with their sheet's tags, extras with theirs. Synthetic detection records from those
   boxes, anchors at the heads, every sound unlocked and no balloons: `bubbles.place` gives each
   sound's centre, size and turn, at most `OUTSIDE` (3%) of its box outside its frame. Each written
   SFX is a `text` item at its turned footprint, its caption bold Korean sound lettering. Each
   frame's caption says one single scene fills it with no inner borders (`FRAME_CAPTION`).
   `summary`: meta manga, `canvas: multi_panel`, the caption naming exactly the panel count, the
   reading order, no speech balloons or dialogue text, and the colour mode (monochrome:
   black-and-white with screentone; colour words stripped from the item captions as phase 8 does).
   The negative prompt names balloons, dialogue text and split or inner panels (`NEGATIVE`). The
   draft and its compiled prompt are pure functions of the frames, the cast and the sheets: the
   balloons, the dialogue and stored SFX positions are ignored, so writing the result back stales nothing.
3. Setting and hash (`models.py`, `service.py`). `renderer: anima | moss | moss_page`, held in the
   stage state when not anima. `moss(es)` covers both MOSS renderers (every Anima-only skip),
   `paged(es)` the page one. A panel's input hash on `moss_page` is its page's compiled prompt,
   canvas, settings and Picture 1's lead (cached per page input).
4. Render (`service.start_page_render`, `recipes/comic.py` `comic.page_render`, `comic.page_cut`).
   One job per page: `comic.page_scaffold` draws the page's frames (T of each polygon) on the
   canvas; t2i.moss starts from it (`init`, `strength` 0.9: the sampler runs the last 90% of the
   schedule from the scaffold noised to that sigma) with the compiled layout and Picture 1 = the first
   staged lead of the page's first panel with a lead (its first reference when it has one);
   `upscale.seedvr2` to 2400 tall, or, without SeedVR2's weights, a resize, recorded as a notice;
   `comic.page_cut` resizes to the exact `canvas / s` and cuts each frame's box (T⁻¹ of the
   polygon's box) as its own image. Each panel gets a render run (one candidate, `single`) that
   settles as a MOSS run does, so colour (left as drawn, below), unify (skipped), upscale,
   bubbles, lettering and exports take the cut images unchanged. The page run records the layout,
   the prompt, the canvas, the upscale used and the timings. `start_render` of a panel on
   `moss_page` renders its page.
5. Colour. A `moss_page` panel's colour plan is `identity` (left as rendered, no pixels saved):
   `PAGE_SKIPS["colour"]` is recorded in its snapshot's skips with the reason.
6. Balloons and lettering. On completion each sound takes its layout place, locked, and the vector
   SFX of a panel whose current render is a page cut are not lettered (`service.showing`): the
   model drew them. The balloons are untouched: the bubble stage detects faces and bodies on the
   cuts and places every vector balloon there (phase 19), and a balloon set to Generated is painted
   by phase 20, as on any renderer.
7. Runner (`comic/runner.py`). The render stage renders page by page; preflight needs t2i.moss,
   comic.page_render, comic.page_scaffold, comic.page_cut and CharRef; the estimate uses a page
   prior (`PRIOR["moss_page"]`, from the live run) and this episode's own page times once it has
   them; skips are listed per panel as on `moss`, colour matching among them.
8. Editor. The renderer switch gains "MOSS 페이지"; its note says each page is drawn at once to its
   frames with its sound effects, the balloons and dialogue laid over it, and what is skipped.

## Checks

- Backend, no GPU: `test_comic_pagelayout.py` — T⁻¹∘T within one page pixel on random points
  and boxes, the cut within a pixel, compiled boxes inside ±W/2, ±H/2 and enclosing T of the page
  box, a hand-computed conversion; item roles, columns right to left, head heights by shot, no
  balloon items, the sound inside its frame, the summary (exact panel count, no balloons) in colour
  and monochrome; the prompt ignores balloons, dialogue and stored sound places and follows the frames.
  `test_comic_moss_page.py`: a page render's request (t2i.moss at 1024 × 1440, Picture 1, the
  compiled layout and the negative, strength 0.9 from the scaffold, grey in each frame and white in
  the gutters), the cut sizes and each panel's run and skips, the resize notice without SeedVR2, the
  sound written back locked and not lettered, the balloons left vector, nothing staled, the
  editor's estimate the page's time; the colour match leaving the cuts as drawn; a sound dropped
  only over an image a page render cut (a later failed or cancelled render of either renderer leaves
  the shown image's rule); a frame reshaped within its box staling the page (the scaffold draws the
  polygon, the layout only its box); a page with a panel that cannot resolve queuing no job.
  `test_moss.py`: an init runs the last `strength` of the schedule from the init noised to that
  sigma. `test_comic_runner.py`: a run to end on `moss_page` (preflight counts pages and uses the
  page prior; one render per page from its scaffold; every stage done or skipped; the exports ready).
- Frontend: `npm test`, `npm run build`. On `moss_page` a draw is one unscored candidate, so a
  missing scorer does not disable 다시 그리기 (checked in the app with the scorer moved away).
- Last focused run, after review round 1 (2026-11-01): `pytest test_comic_moss_page.py
  test_comic_pagelayout.py test_moss.py test_comic_moss.py test_comic_runner.py -k "moss or page or
  canvas or compiled or head or monochrome or layout or init"` 38 passed; the new tests failed on the
  code before the repair (3 failed) and pass after it; the runner, MOSS, page and bubble files 101
  passed; on the final code (with the page estimate) the runner, MOSS, page, layout and sampler
  files 58 passed; `npm test` 81 passed, `npm run build` built.
- Live, through the app on a scratch data dir: the phase-23 situation (비 오는 날의 재회, two leads
  with white-background references, 2 pages, 4–5 panels each) run to end on `moss_page`; recorded:
  seconds per page, peak VRAM, garbled Korean SFX out of total, balloons the placement gate stopped
  on, identity by eye against the references; the pages beside the same script rendered per panel on Anima in one
  grid image; the node.exe on 5173 killed by PID after.

## Outcome

Live run, 2026-11-01, through the app (backend on a scratch data dir, Vite, a visible Chrome over
CDP) on the RTX 3080 10 GB. Episode 비 오는 날의 재회: two leads, 하나 (silver braid, white hoodie)
and 준 (spiky red hair, navy suit), each from one white-background Anima reference; the script by
the hosted provider; 2 pages of 4 panels each. SeedVR2's weights are not on this machine, so each
page was resized to 1707 × 2400 and said so.

Three runs, each change following what the one before showed:

| Run | What it did | What it showed |
| --- | --- | --- |
| 1. From noise, model-drawn balloons | 450 s and 403 s per page; both pages drawn twice (a balloon box over a detected face); card peak 8694 MiB | The frames were not held: page 1's top row twice as tall, page 2 with 5–6 panels for 4. Cuts sliced across drawn panels. Balloons lettered with garbled Korean or missing. The run stopped at the placement gate |
| 2. Scaffold at 0.9, balloons whitened | 251 s and 374 s (page 2 re-drawn once); ended in 10 min 58 s with every export | Frames held. 0 of 7 drawn balloons found at their boxes, so all fell back to vector, and MOSS's own balloons stayed empty beside them. Large frames split into sub-panels on both pages. The colour match turned page 1's navy panel purple |
| 3. Final: scaffold at 0.9, no model balloons, colour match skipped, the sub-panel prompt | Ended in 8 min 10 s with PNG, PDF, CBZ and layered exports; the bubble stage accepted with no gate stop | Below |

Final run, measured:

- Seconds per page: 254 s for page 1 (cold: 42 s of it the model load) and 195 s for page 2
  (warm); 45 of 50 steps each, about 3.9 s a step at 1024 × 1440 with CharRef. No re-renders
  (none by design now). `PRIOR["moss_page"]` is (200, 320).
- Peak VRAM: 6.5 GiB allocated by the job; 8512 MiB on the card during both renders (the
  desktop's 1.25 GB included), inside the 10 GB card.
- Korean SFX: 2 of 4 legible (쿵, 스윽), 2 garbled (주륵주륵 drawn as 주주, 사락 as 사릏), and two
  unrequested marks on page 2 (대?, 사). As the decision expected, short SFX are re-rollable, not
  reliable.
- Balloons the placement gate stopped on: none. Every line is a vector balloon placed on the cuts'
  real detection. The Anima comparison run on the same script stopped at the same gate (page 1,
  panel 3), a phase-19 limit unrelated to this renderer.
- Frames: all held on both pages. Sub-panels: gone on page 1, and still on page 2, whose bottom
  frame came out as two rows.
- Identity by eye against the references: 준 holds on every panel (red spiky hair, green eyes,
  navy suit, black tie); 하나 holds hair and eyes (silver, purple) and loses some of the outfit (a
  lavender top on page 2, the braid only sometimes). Within a page both are more alike panel to
  panel than on Anima, which draws each panel apart (one Anima panel gave 준 a different face and
  a dark umbrella).
- Beside the same script rendered per panel on Anima (one grid image: the raw MOSS pages, the
  moss_page exports, the Anima pages): Anima's panels are sharper and follow each panel's prompt
  more closely; the moss_page pages read as one drawing with one palette.
- Time against Anima, measured on the same episode, script and layout, same card, each run started
  cold, read from the runs' stored stage times:

  | | `moss_page` (final run) | Anima, per panel |
  | --- | --- | --- |
  | What one draw is | a page: 45 of 50 steps at 1024 × 1440 with CharRef, resized (no SeedVR2) | a panel: 2 candidates, face detail, scored |
  | Render stage, 8 panels | 454.5 s: two page jobs of 254.5 s (42 s of it the model load) and 194.7 s; job peak 6.5 GiB | 626.2 s: eight panel jobs of 54–89 s (591 s together, 29 s of the first the model load; one candidate 11–14 s warm); job peak 6.3 GiB |
  | Colour, unify | 0.4 s (colour left as drawn), unify skipped | 28.3 s, 242.6 s |
  | To the balloon stage | 455 s | 897 s |
  | Balloon stage | 16.3 s, accepted | 13.3 s, then stopped at the placement gate (page 1, panel 3) |
  | End to end | 8 min 14 s with every export | stopped after 15 min 15 s; the stop waits for a person and is not counted |

  The time at the gate is not in any figure: the run stops there and its clock stops with it. The
  earlier note (Anima 25–43 min) was the runner's estimate before any Anima render; the measured
  render stage is 10½ min.

What it means: `moss_page` is usable as an option, with its limits in its note and here. The page
render holds the layout's frames only from a scaffold. MOSS cannot be trusted with balloons, and
it splits a large frame on about half the pages. SFX come out right about half the time.

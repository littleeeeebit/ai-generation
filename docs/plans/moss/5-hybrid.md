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

## Detection and correction rules found by the one-click loop

The 10-page loop in `docs/verification/hybrid-production.md` turned these failures into
shared rules. None of them looks up a page, frame or coordinate.

- Composition starts from `comic.page_scaffold` of the requested frames at `PAGE_RENDER`
  strength. Cast references are full-body standing pictures with no age word, so MOSS
  does not redraw frames as portraits.
- Pages: a composition whose frames cannot be read (MOSS drew a requested top strip and the
  row below it as one panel: three frames for four) is drawn again from the same scaffold with
  the next seed, at most `PAGE_REDRAWS` (2) times, each drawing its own resumable step. The
  failed drawings are listed in the analysis as `redrawn`. When none of them can be read, the
  scaffold is the page (`assembled`), and every frame is drawn into it as a failed frame is
  redrawn: from text at its SDXL bucket, checked and corrected as before. Live, a
  page of four full-width rows 289, 250, 191 and 484 px high was drawn three times with its rows
  evened out or merged.
- Frames: when fewer frames are found than requested, a frame is split along a thin,
  straight ink line. Ink must be clear on both sides, and the line must lie within
  `BORDER_SNAP` of a requested frame edge. Both parts must be at least `MIN_FRAME`.
- Strips: MOSS sometimes draws a thin empty strip panel against a frame. When a frame's outer
  `STRIP_BAND` (10%) runs from the edge through its border, at least a gutter's width of blank
  rows (`BLANK_ROW` white), then a second full line before the art, the frame starts at that
  line. A white sky beside the border has no second line and stays. Replayed over the 31 saved
  compositions, it moves only the one frame it was found on.
- People: a near figure with no face, no reliable head landmarks and no reliable torso
  landmark is a fragment, such as hands or feet. It is left as drawn and counted out of
  assignment. It anchors the tail of the one unidentified speaker and counts as one of the
  people the panel shows. In placement it is a body, not a head: a balloon may cover it at
  `WEIGHTS["body"]`, as manga letters over a hands close-up (`fragments` in its detection,
  `bubbles.occupancy`). Live (fifth run, page 1), a hands close-up's fragment box held three
  quarters of its frame. Protected as a head, it left no clean position, and lettering
  stopped on `collision`.
- Close-ups: a body box under `BODY_SCORE` but at least `FACE_BODY` still counts when it
  alone would hold a detected face that no confident body holds. In a close-up the body
  lies below the frame, so its box scores weakly while the face does not.
- Seeds: the torso comes from reliable shoulders, or from the hips only when there are
  no shoulders. A landmark within `EDGE` of its crop's edge is not used: it lies past
  what the frame shows. A figure is seeded from its head alone when it has a head and
  either a reliable torso landmark lies at the edge (within `EDGE` of its body box, which
  stops where the frame does) or its body reaches the crop's bottom.
  A far figure with no landmarks is seeded from its body box's centre. A faceless figure's
  head seed is the mean of its reliable head landmarks; one is enough, since a figure
  seen from behind shows one ear at most.
  A figure whose face meets the frame's bottom is cut off there too, whatever its body box
  says: live, a close-up's weak body box stopped 40 px above the chin at the frame's edge.
  Seeds are judged on what the frame shows (`hybrid.crop_box`, bounded by the frame) when the
  drawing is validated and again when it is corrected, never on the correction crop grown to its
  SDXL shape, which may run past the frame. Live, a bust meeting the frame's bottom passed
  validation and was then refused on a crop grown 30 px below the frame.
- Masks: of SAM's candidates, the largest one is taken that holds every positive
  point, no negative point, and stays within `MASK_COVER`. Only components holding a
  positive point are kept. Where two people's masks overlap, each
  contested pixel stays with the mask it lies deeper inside. Each mask that gives pixels up is
  rewritten and must still hold its own seed points.
- Close-ups: a frame whose shot is `close_up` must show at least one of its scripted people,
  not all of them (`least_people`): its face fills the frame. Whoever it shows is identified
  among the whole cast with the same evidence margin. A line spoken by a lead it does not show
  has no tail anchor and is an off-panel voice: no tail and no question (`bubbles.UNSEEN_SHOTS`,
  `tailless` "unseen" in its explanation). Lettering's people count asks the same one person of
  it. A close-up showing fewer than two of them has no left-to-right order, so its staging is
  `not_staged`, not `unverified` (`staging.check`). Live (fifth run, page 3), a close-up of both players' fists was one fragment and nobody was
  identified. Her thought there stopped lettering on `unknown_speaker` and "0 faces found for 2
  people".
- Tails: a balloon's position needs room for its tail (it lies at least `TAIL_GAP` + 2·`MIN_TAIL`
  from its speaker's face) before any other preference; the search steps down a size before it
  sets a balloon against the head. Live, a long thought of a small far figure was set against her
  head at the largest size and lettering stopped on the missing tail.
  When no size has such a position, a balloon within `BESIDE` (`TAIL_GAP` + 2·`MIN_TAIL`) of
  its speaker's head is theirs without a tail, provided the panel shows only that person: one
  face, at most one body and no fragment (`bubbles.beside`, `tailless` "beside" in its explanation).
  Lettering accepts it. Live (fifth run, page 1), a thought over a close-up girl's hair, her
  head filling a narrow frame, had 23 clean positions at its size, all within that distance.
- Balloon shape: when the usual text block (`ASPECT`, 1.8 wide to tall) is clean nowhere at any
  size, the search runs again for a block `WIDE` (4.0) times as wide as tall. A collision is
  flagged only after that. Live (fifth run, page 4), a long thought in a narrow 437×512 bust
  frame was 394×328 px at its floor and overlapped her head everywhere. The wide shape put it
  at 426×138 under her chin, clean and with a tail. Replayed over pages 1, 3 and 4, every other
  balloon kept its box.
- Lettering: a balloon's lines are as many as greedy wrapping makes, broken as evenly as they
  go (`lettering._even`), so no short eojeol stands alone ("할 / 수"). A sound nobody makes
  (rain, wind) avoids bodies as a balloon does (`bubbles.AMBIENT_WEIGHTS`); a sound its maker
  makes may still lie on a body. A sound whose centre lies in no frame belongs to the nearest
  frame (`bubbles.home`), so placement moves it in; only a locked sound stays where the user put
  it. Live (fifth run, page 10), a sound set at accept time in the requested layout's blank band
  stayed in the gutter between the frames as drawn.
- Head protection: a face the pose outlines (at least `FACE_SEEN` of its 68 face landmarks
  reliable inside the face box) is protected brows to jaw, not by the face box. A close-up's
  face box holds its bangs and braids and can fill the frame; manga letters it over the hair.
- Correction: the prompt carries the facial-expression tags (`EXPRESSIONS`) the tagger
  found on the composed person and that its identity does not name. The acting survives
  the reference this way.
- Assignment: a cast-stage lead's identity carries its slot's count tag. A person
  tagged only with the other count tag loses `MARGIN` (2) of its evidence for that
  character, the same margin one character needs over another: one shared tag never
  makes a girl the boy, but his own hair, eyes and clothes do when a soft style drew him
  girlish.
- Inner borders: a frame crossed by an unbroken ink line (`INNER_BORDER` of its width or
  height, outside its outer 10%) with detected people centred on both sides was drawn as
  two pictures, and fails like a wrong people count. A shelf's edge beside the people does not.
  A frame drawn alone is divided only when the line also crosses its whole drawing (2026-11-16):
  cut into a strip 5 to 6.6 wide to tall, it keeps a band in which a window mullion or door edge
  runs unbroken though it stops at the sill or ledge; all 8 such refused drawings in the scratch runs
  were that, and the line-art backgrounds of frames drawn alone made them more frequent.
- Redraws carry no reference picture. The page's is one full-body standing picture of its first
  lead; in a frame redraw MOSS pasted it beside his close-up as a second him (3 of 4 redraws), and
  a frame without him would have had him too. Identity comes from the cast lines and the
  correction's SnapRef reference, as on every other frame.
- A redraw starts from a saved drawing whose people passed, at `REDRAW_STRENGTH` (0.9); with none
  it is drawn from text at its bucket, never from the frame's scaffold. With no reference, a 0.9
  redraw from the scaffold's flat grey came back flat grey (live: 4 of 4 on one frame), and the
  scaffold holds nothing the bucket and the cut do not already give.
- A frame whose bottom edge cuts a face above its eyes fails like a wrong people count
  (`hybrid.cut_heads`): a face box at the bottom edge showing less than `FACE_SHOWN` (0.6) of its
  width in height. Uncut face boxes measured a median 1.01 tall to wide (10th percentile 0.88);
  the cut-off ones 0.17 to 0.48. Live, a one-person close-up showed only the top of the boy's
  hair and passed as him. A head cut by the top edge (a hand shot showing the chin above the
  book, as scripted), a side edge or both top and bottom (an eye strip) passes. Replayed over the
  58 saved attempts of the third run, it refuses only that frame among those that passed.
- Redraws: a frame whose people pass the count and seed checks but fail segmentation or
  identification (a person shown only as an eye at the frame's corner, masked as that eye
  and tagged with the wrong count tag) is redrawn as well, at most `FRAME_REDRAWS` (4)
  times; the person raised it from 2 after a hard frame failed three drawings. An attempt that
  failed this way (`failed: cast`) never becomes a later redraw's starting drawing.
- Prose length (fifth run): before an answer is judged, each prose under `PROSE[0]` is lengthened
  by sentences the model writes to append (`script.lengthen`), at most `PROSE_PASSES` (3) calls,
  each asking only for the proses still short and how far short each is. The result is cut at
  `PROSE[1]` on a sentence end (`trim_prose`), and `build_panels` judges it as before. Asked for
  500 to 700 characters, Gemini left 38 or 39 of 39 panels short in each of 13 replayed first
  answers (medians 129 to 359). The whole-answer repair then left up to 32 short or ran past
  `PROSE_CEILING`, and the fourth run's own request, replayed, failed the same way. Stating the
  length in words or sentences, or as the range's middle, did not lengthen the first answer, and
  asking for the proses rewritten whole stopped at about 450. Appending reached `PROSE` in two
  calls in 3 of 3 replays.
- Spoken Korean (fifth run, the person's verdict): the panel script's lines read as
  translationese (번역체) and were cringeworthy, though none stopped the run. After the panels
  are written, one more call (`script.speak`) sends every line and narration with its page
  summary, shot, speaker and emotion under the Korean instructions `script.SPOKEN`. The
  instructions ask for colloquial short speech, one register per character, plain narration, and
  the story, speaker and order unchanged. A rewrite replaces a line only when its key is known,
  its text is not blank, it stays within the episode's `max_chars`, and it is a valid `Line`
  (at most `MAX_BREAKS` breaks, no control character), so the stored script always reads back.
  A refused answer leaves
  the lines as written and is recorded in the usage entry (`spoken`, `rewritten`, `refused`).
  Replayed on the fifth run's 47 lines, a first wording ("구어체로 짧게") cut lines' meaning and
  their question and exclamation marks, kept one line's 존댓말 to a classmate and left the closing
  narration a question. `SPOKEN` therefore also asks to keep every line's meaning, peers to speak
  반말 to each other, punctuation as spoken, and narration as plain statements; the third replay
  rewrote 28 of 47 lines with none of those slips.
- Proportions (fifth run, the person's verdict): the male lead was drawn suddenly about ten heads
  tall in one frame, though nothing stopped. A person whose face and a reliable ankle the frame
  shows is measured from the face box's top to the lowest reliable ankle or foot landmark, in
  face-box heights (`hybrid.heads_tall`). Over `HEADS_MAX` (8.0) the frame is redrawn like a frame
  whose people are not the cast (`failed: cast`, at most `FRAME_REDRAWS`). Over the fifth run's
  standing figures the leads measured 6.1 to 7.5 and the lanky frame 8.5; a seated, cut or
  foreshortened figure only measures shorter. The prose no longer asks "how tall each is beside
  the other", which made the gap the subject ("towering a full head above the short girl"): it
  gives heights only as the tags do, never one person towering over the other (`script.HEIGHTS`,
  in the panel instructions and the lengthening call).

## Prompt, negative and drawing size (2026-11-05)

The person reviewed the first watchable 10-page run ("우산 하나") and found it read as slop:
broken panels, clothes that kept changing, backgrounds that kept changing, no continuity
between scenes, a height difference that held too steadily, and no perspective. They set these
rules. The official MOSS-Image user guide and model card (OpenMOSS `USERGUIDE.md`) were checked
first.

- Negative: the guide's tested negative tags `worst quality, bad anatomy, watermark, jpeg
  artifact` (`pagelayout.BASELINE`), without its `nsfw`, by the person's review. They lead
  every comic MOSS negative. The page adds the terms that fixed live failures (no balloons or
  text, no @handle signature, no panel inside a panel). A frame redraw adds no collage, split
  views or extra people. Repeats are dropped (`pagelayout.negative`).
- Panel prompt: Danbooru tags first, then prose. The tags are the people counted (`1girl,
  1boy`, `2girls`, from each lead's cast slot and each extra's own count tag;
  `hybrid.people_tags`), then the panel's own tags as the editor shows them: its prompt as
  written or edited, the camera, the location, lighting and time (and `monochrome` in that mode).
  The prose is the scene's `setting`, the panel's `prose`, then the staging sentence the Anima
  path already ends with (`staging.hint`: "The boy with short black hair stands on the right;
  ..."), so the drawing keeps each person's side for the whole scene. The panel script is told
  to write each person on the side the scene's staging gives them. The guide gives no length
  rule; the person set 500 to 700 characters (`models.PROSE`). The panel script writes both:
  a scene's `setting` (at most `models.SETTING` characters) describes the place once, and every
  panel of the scene repeats it, so the background holds. A panel's `prose` gives the camera
  and depth, where each person stands, their pose and expression, each outfit with its colours
  (the sheet's colours, or one chosen and kept for every panel) and the people's relative
  heights. A shorter prose or an empty setting goes back to the model with the reason. The
  repaired answer is judged as it is stored, its overlong prose cut to `PROSE[1]`: a prose under
  `PROSE[0]` or an empty setting refuses it too, so an automatic script never stores panels with
  short or missing descriptions. Live, a repair once left two of 40 panels at 476 and 494
  characters; such an answer now stops the script stage, and its retry asks the model again. A panel scripted before prose, or by hand in the editor,
  is drawn from its tags as before, and its page's input hash is unchanged.
- The page's input hash derives a scene's staging from every page of the episode
  (`hybrid_service.input_hash` takes the pages): a scene spanning pages whose first speaker
  differs on a later page would otherwise hash another staging for the page's status than its
  Draw recorded, and read a finished page as changed.
- Drawing size: the guide recommends 1 to 2 MP at any aspect ratio. The page composition
  stays 1024×1440 (1.4 MP): it is the page's own shape to 0.3%. Frame redraws and person
  corrections are drawn at the SDXL size nearest their shape (`hybrid.BUCKETS`: 1024², 1152×896,
  1216×832, 1344×768, 1536×640 and their tall forms) and cut to it, never stretched. Measured
  on the run: 28 frame redraws were stretched by a median 2.9% and up to 32.6%, mostly drawn at
  0.26 MP, 13 of them wider than 3:1; 93 corrections ran up to 6.7:1. A redraw from a saved drawing starts from its
  frame centred in the bucket with the edges repeated (`hybrid.pad`) and is cut back
  (`hybrid.cover`). A person's crop grows to the nearest bucket shape inside its frame, or the
  page where the frame cannot hold it (`hybrid.bucket_box`).
- A person whose segmentation mask covers at least `MASK_REACH` (0.1) of a crop side lying inside
  the frame is cropped again out to that frame edge and segmented once more (`hybrid.reach`).
  Live, a close-up's body box stopped 124 px above the frame's bottom while the sweater ran on,
  and the correction's blue ended in a straight seam at the crop's edge.
- A redraw replaces only the inside of its frame's ink outline (`hybrid.outline`); the outline stays
  on the page. Live, the redraw was drawn edge to edge and pasted over the whole frame box, and
  every redrawn frame of a page lost its border.
- A redraw's margins repeat the inside of its frame's ink outline, not the outline (`hybrid.pad`):
  outer lines at least `SHARED_BORDER` ink within `STRIP_BAND` of the edge, with `SOFT_ROWS`
  anti-aliased lines each side, are skipped. Live, a scaffold frame's 6 px border repeated into
  105 px black bars, and MOSS drew them as pillars beside the picture.
- A redraw is cut back where its faces are (`hybrid.cover`): the cut starts centred and moves
  along the cut side just enough to hold every face found on the whole drawing. A face longer
  than a too-short cut keeps its top, brows and eyes, as manga's eye strip does. Live, a
  close-up drawn at 1536×640 for a frame 4.8 wide to tall was cut through the eyes, and its
  first drawing failed the people check on the chin and shirt the centre kept.
- A frame drawn alone (a redraw, or every frame of an assembled page) names the page's line-art
  style and is sized for its scripted shot (2026-11-15). Traced on the saved runs: a composed page
  is drawn from the lead's sheet picture ("Same character and art style as Picture 1") and the
  ink-framed scaffold; a frame drawn alone has neither, and its prompt said only "anime
  illustration", so MOSS drew film-background paintings with hazy, painted backgrounds. The sheet
  picture stays off (it was pasted in as a second person). The frame prompt now asks for manga
  line art in its colour mode (`hybrid.FRAME_STYLE`: clean black ink line art, bold outlines, flat
  cel shading, the background in the same line art), and its negative adds painterly,
  photorealistic and blurred-background terms (`hybrid.FRAME_STYLE_NEGATIVE`). Worded "the panels
  of a manga page", a solo close-up came back with inset panels, so the words page and panel stay
  out. Over 186 composed frames, the nearest person's face box measured a median 0.51, 0.33, 0.24
  and 0.15 of the frame's height for close-up, bust, cowboy and full-body shots; frames drawn
  alone measured bust 0.25 and cowboy 0.14 to 0.16, a quarter to a third smaller than scripted.
  The cut keeps the shot (`hybrid.cover` with `hybrid.shot_size`): a drawing whose tallest face is
  under the shot's share by more than `ZOOM_FROM` is scaled up toward its faces until it reaches
  it, never past the drawing's own pixels and never losing a face, with `HEADROOM` face heights
  above the highest face for its hair, and never so far that a figure loses the body its shot
  shows: below each face's top the cut keeps `SHOT_REACH` of that face's heights (2026-11-16,
  review): a full-body figure as tall as the proportion check accepts (`HEADS_MAX`, 8), the other
  shots what a frame at their own share holds below the headroom (close-up 1.4, bust 2.4, cowboy
  3.4). The face share alone had cut the feet off a full-body figure 7.5 face heights tall, which
  then passed the people checks without its ankles. A first reach taken from the scaffold's body
  shares (`pagelayout.BODY`: bust 3.16) held busts drawn alone at faces 0.22 to 0.25 against
  composed pages' 0.33 (live, jobs 31 to 33), so the person chose that close-up, bust and cowboy
  figures reach their share whenever the drawing has the pixels, every figure of a two-shot keeping
  its shot; a full-body face reaches at most 0.12 of the frame (0.14) so that its feet stay. Uniform
  scaling keeps perspective and height differences;
  wide shots and unscripted cameras are cut as before. The head share was first asked for in
  words, with "anyone farther back is smaller by distance": MOSS kept its small figures (faces
  0.19 for 0.33) and filled solo close-ups with bystanders and a second Mira, so the words went.
  No call, drawing size or limit changed.
- Sheet outfit colours: a garment the tagger finds with none of its colours over the threshold
  (a two-tone hoodie at 0.88, black hoodie at 0.08) keeps the tagger's likeliest colour of it
  (`cast.uncoloured`, `cast.appearance`), so every drawing is told the same colour. Live, frames
  of one page drew the boy's colourless `hoodie` black and blue.
- Prose and setting are held in the stage state for the phase 19.5 base, like the sounds'
  placement fields (`service.TEXT_HELD`).

Residuals the loop records and does not fix: MOSS ignores left/right staging. Frame redraws
drift in clothing colour, lighting and hair (the painterly look of frames drawn from text is
addressed above; see `docs/verification/assembled-style.md` for what remains). Relative height is not always kept, some backgrounds are
blurred, and the script stage writes narration as a question to the reader. Each run's list
is in `docs/verification/hybrid-production.md`.

## Editor purpose

Who: the creator generating or correcting an episode.
To do: run one hybrid workflow and resolve a clearly identified uncertain result.
Success: durable corrected pages, safely placed dialogue and ready exports, with provenance
and any remaining review work visible in the existing editor.

Reuse `DESIGN.md`'s existing layout, controls, neutral palette, typography and focus styles.
Show dependency readiness, page stage/progress and specific review actions in the current
render/inspector areas. Do not add another dashboard, palette or renderer choice.

# Phase 11 — character sheets

Goal: a character is saved once — name, the tags that define their look, the LoRAs that carry
them, and a few reference images — and then used with one chip in any generation: images, Wan and
H3 videos, and H3's reference mode. It is the last piece the comic phase needs from the studio
(C1 option A, widened), and it is useful without the comic.

This phase adds one table, one screen, CRUD endpoints, and a `characters` field that every image
and video request understands. No new pipeline, no engine change.

Decisions this phase rests on (decision log in `0-overview.md`, 2026-09-25):

| Decision | Chosen |
| --- | --- |
| C1 character sheet | Fixed tags + LoRAs with strengths + reference images, one chip in the generate bar; references also feed H3 Ref2VA |
| Character LoRA training (C1-B) | Not before the comic |
| Planning horizon | This is the last phase before the comic (phase 12, not planned yet) |

Privacy boundary: tests use synthetic characters. The live check creates a character from an
agent-generated image and agent-written tags.

## Verified facts (2026-09-25)

| Item | Fact | Effect |
| --- | --- | --- |
| Locked tags | Phase 3: the locked tags lead the prompt verbatim and are never checked or dropped by the expansion | A character's tags join the locked tags, so an expanded prompt keeps them |
| Reproduction | Phases 1–4: stored params reproduce an image without outside state (the expansion stores its result and `expand: null`) | Characters resolve into the prompt and LoRAs at run time; the stored params hold the result, and a copy never depends on the sheet as it is later |
| LoRA families | Phase 2 `anima`, phase 8 `wan` pairs, phase 9 `h3` | A sheet holds LoRAs per family; each pipeline takes its own family |
| H3 references | Phase 9 `ref2va.h3`: 1–9 ordered image Artifacts | A character's references slot into that list |

## Scope

In:

- `character` table and `/characters` CRUD
- `characters: list[int]` (at most 3) on every Anima image request, `i2v.wan22`, and every `*.h3`
  request; resolved at run time into prompt, LoRAs and references
- "Make a character from this image" in the drawer, prefilled by the WD tagger
- Characters screen; chips in the generate bar and in the animate panel

Out:

- Character LoRA training (C1-B) — after the comic, when needed
- Per-character seed policy (C1 option A mentions it): seeds stay per request; revisit in the comic
  phase, where panels need it
- Outfit variants per character: one sheet per outfit is the way for now

## Repository changes

```
backend/studio/
  jobs/store.py              Character table
  api/app.py                 /characters (GET, POST, PATCH, DELETE)
  pipelines/cast.py          new: resolve(characters, family) -> tags, loras, references
  pipelines/anima_base.py    characters field, resolved before expansion
  pipelines/i2v_wan22.py     characters field (tags into the motion prompt's subject, wan LoRAs)
  pipelines/h3.py            characters field (tags, h3 LoRAs, references for ref2va)
frontend/src/
  Characters.tsx             new screen
  CharacterChips.tsx         new: chips for the bar and the animate panel
  Gallery.tsx                "Make character" in the drawer
DESIGN.md                    character card and chip
```

## Work items

### 1. Table and endpoints

`character(id, name unique, tags text, loras JSON, references JSON, note text, created_at,
updated_at)`.

- `tags`: a comma-separated tag string in the user's own syntax (weights allowed, phase 4).
- `loras`: `{"anima": [LoraRef…], "wan": [WanLoraRef…], "h3": [H3LoraRef…]}`, validated by the same
  rules and `loras_dir` context as requests. A file removed later makes the sheet show a warning,
  not fail to load.
- `references`: up to 9 image Artifact ids, ordered; validated through the `artifacts` context.

`GET /characters`, `POST /characters`, `PATCH /characters/{id}`, `DELETE /characters/{id}`
(deleting a sheet never touches Artifacts).

### 2. Resolution at run time (`pipelines/cast.py`)

`resolve(ids, family) -> Cast(tags, loras, references, names)`, called at the start of `run`, not
at validation, so a job queued before an edit uses the sheet as it is when the job starts. The
validator only checks that the ids exist.

| Request kind | Tags | LoRAs | References |
| --- | --- | --- | --- |
| Anima image (t2i, i2i, inpaint, detailer) | Joined after the user's locked tags, before the expansion | `anima` LoRAs appended; a name already in the request keeps the request's strengths | — |
| `i2v.wan22` | Given to the motion-prompt writer as the subject; appended to a typed prompt | `wan` pairs appended | — |
| `*.h3` | As Wan | `h3` LoRAs appended | `ref2va.h3`: the characters' references first, in chip order, then the request's own; at most 9 in total, or 422 at run |

The LoRA cap per request (8 Anima, 4 Wan, 4 H3) still holds after merging; exceeding it fails the
job with a message naming the characters.

Stored params: the resolved prompt, LoRAs and references, `characters: []`, and `cast: [{id,
name}]` as a label (like phase 3's `origin`), so a copy reproduces the image with no sheet involved.

### 3. From an image to a sheet

Drawer → "Make character": name field; tags prefilled from the image's WD tags (phase 10), keeping
the character tag and the appearance tags (hair, eyes, skin, body, clothing, accessories — Gelbooru
general tags whose names match those groups, by a fixed word list) and leaving out pose, background,
composition and rating; the image as the first reference; the image's Anima LoRAs offered as
checkboxes.

### 4. Screens

Follow `design-pass`; record in `DESIGN.md`.

- "Characters" in the header next to Gallery and LoRAs: a card per character with the first
  reference, name, tag preview, LoRA counts per family; opening one edits every field; references
  are picked from the gallery and reordered by drag.
- Chips: the generate bar and the animate panel show selected characters as chips (reference
  thumbnail + name), added from a searchable list. The drawer of a result shows its `cast`.

## Checks

Automated (no GPU):

- CRUD round trip; duplicate name → 409; a reference that is a mask → 422; 10 references → 422.
- Resolution on synthetic sheets: tags land after the locked tags and before expansion; LoRA
  merge keeps the request's strength on a duplicate; family filter gives Wan pairs to Wan only;
  ref2va order is characters' references first.
- Stored params: `characters` empty, `cast` set, prompt and LoRAs resolved; POSTing them back
  reproduces with no character table rows present.
- An edit between submit and run: the job uses the edited sheet (resolution at run).
- Over the LoRA cap after merging → the job fails naming the characters.

Live: generate an image from an agent-written prompt, make a character from it, generate three new
images with the chip on (one with expansion), animate one with Wan and one with H3 I2VA, and run
H3 Ref2VA with the character. The user judges the consistency.

## Exit criteria

- All automated checks green.
- The live run done.

## Risks

| Risk | Signal | Fallback |
| --- | --- | --- |
| Tag-only sheets drift (C1-A is "weak" by the overview's own table) | The user sees different faces across images | Expected; the comic phase adds the detailer and pose (C1-D) per panel, and C1-B training is the next step if still weak |
| Appearance-tag word list keeps the wrong tags | Pose tags in a new sheet | The user edits the prefilled tags; the list is a starting point |

## Outcome

Done 2026-09-26. Automated: 314 backend tests pass (15 new in `tests/test_characters.py`, one
more in `test_video_h3.py`), 19 frontend tests pass, `tsc` clean, no new lint warnings.

What was built:

- `character` table (`jobs/store.py`), `GET/POST/PATCH/DELETE /characters` with 409 on a
  duplicate name and 422 for a mask reference or more than 9 references. `GET /characters`
  revalidates each sheet and returns `warnings` (a LoRA file removed, a reference deleted)
  instead of failing.
- `pipelines/cast.py`: `WithCharacters` (the `characters` and `cast` fields plus the family),
  `apply()` (the merge) and `appearance()` (the WD-tag filter). Anima requests, `i2v.wan22` and
  every `*.h3` request inherit it.
- Drawer "Make character", the Characters screen with its editor, and chips in the generate bar
  and the animate panel; recorded in `DESIGN.md` ("Phase 11: characters").

Deviations from the plan:

| Plan | Built | Why |
| --- | --- | --- |
| `resolve()` called at the start of each pipeline's `run` | `JobQueue._validate` resolves before validating, for the job and for every recipe step | One place covers every pipeline and recipe; the pipeline sees an ordinary request, so none of them changed beyond the field |
| `cast: [{id, name}]` | `cast: [{id, name, tags}]` | The Wan/H3 prompt writer reads the tags as its subject from the resolved request; also shows what the sheet was when the job ran |
| Tags prefilled from the image's WD tags | A new `GET /artifacts/{id}/appearance` applies the word list on the backend | The list lives next to the tagger's categories and is tested there |
| — | A prompt may be blank when a chosen character has tags (a Wan/H3 clip without Expand then takes them as its prompt); Ref2VA may have no own references when a character brings them | A chip alone is a complete request |
| — | Text to video: the image's chips go to the clip too, shown once | A t2v recipe is one subject |
| The LoRA cap after merging fails the job; > 9 references a 422 at run | Submit resolves the sheets as the run will and validates that: a cap, a blank prompt the sheets leave blank, a removed LoRA file or a deleted reference is a 422 naming the characters. A job fails at run only when a sheet changed after submit | Review rounds 1–4: every check made only at run let an accepted job fail before generating |

Live run (scratch data dir, empty LoRA folder, so no LoRAs on the sheet; prompts written by the
agent):

- #1 t2i → "Make character" → Yuki. The appearance filter kept hair, eyes and clothing tags and
  dropped `upper body`, `looking at viewer` and the background.
- #2, #3 t2i with the chip; #4 with Expand (Gemini): the locked tags, then Yuki's, then the LLM's
  text. Stored params: `characters: []`, `cast` Yuki, the resolved prompt.
- #5 Wan I2V from #2 with a typed motion: Yuki's tags appended.
- #6 H3 I2VA from #3 with Expand and a blank prompt: the writer's output describes "short grey
  hair, blue eyes, and a bright red scarf", taken from the subject.
- #7 H3 Ref2VA with only the chip: the sheet was edited to references [1, 3] while the job was
  queued, and the job used [1, 3].
- The seven results show the same character (silver hair, blue eyes, red scarf, black coat). The
  user judges consistency.

Word list fixes found live: `upper`, `lower`, `cowboy`, `shot` and `parted` joined `DROP`
(`upper body` and `parted lips` had slipped through).

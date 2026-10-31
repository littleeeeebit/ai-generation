# Review research — F1, cycle 2

Draft research before the fix of review round 3 of PR #59, written 2026-10-31. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

cast.sheet_tags splits a character sheet's tags into identity (`who`), which anima_base.blocks inserts unconditionally and tags.assemble keeps through `own`, and the rest, which an expanded idea may replace. Invariant: only who the character is (character/series name, an unknown original-character name, lasting body traits such as hair colour or eye colour) may be locked; clothing, expression, action, pose, framing and setting must stay replaceable. At 3891368, sheet_tags("blue eyes, clenched teeth, licking lips", lambda _: tags.GENERAL) still puts all three tags in `who`: teeth and lips are BODY words, and neither tag has a CLOTHING or DROP word. An idea asking for a different expression therefore keeps the old one.

Trigger: repeat, rounds 2, 3.

- [P1] [P1] backend/studio/pipelines/cast.py:167 — Expressions and actions without a DROP word still become locked identity

## Failed fixes

- Round 1 fix (8e51cf9): identity changed from 'no CLOTHING word' to '(a BODY word or unknown) and no CLOTHING word'. That fixed standalone pose and setting tags (standing, outdoors), which contain no body word. It did nothing for tags where a body noun is joined to a state or action word (closed eyes, hand in own hair), because the test still looks only at the noun. Its regression used only the reported tags (suit, standing, outdoors).
- Round 2 fix (3891368): added appearance()'s DROP denylist (closed, open, hand, parted, ...) to sheet_tags' identity test. That fixed exactly the words on the list. It still identifies a state by listing its modifier word, and the set of state modifiers that go with body nouns has no end (clenched, licking, biting, wet, messy, glowing, wagging, sparkling, empty, ...). Its regression again used only words already on DROP, so it passes while the class stays broken. The cycle-1 research page named these leftover cases (clenched teeth, licking lips, wet hair, messy hair) and treated them as a known limit instead of a sign that the approach was wrong.

## Sources

### S1 — Tag Group:Face Tags Wiki (Danbooru)

- URL: https://danbooru.donmai.us/wiki_pages/tag_group:face_tags
- Retrieved: 2026-10-31
- Locator: Emotions section (via web search summary; direct fetch returned HTTP 403)
- Fragment: Clenched teeth is listed under the face tag group's Emotions section, next to tags like angry and annoyed. Its definition describes teeth pressed tightly together, and gritted_teeth and gritting_teeth are aliased to it. The face tag group wiki and the tag-group listing differ slightly: the Danbooru version includes sexual and emote sections, while the Safebooru mirror lists drawing-style mouth tags instead.
- Applicability: clenched teeth is an expression (emotion), not a lasting trait, though it contains the BODY word 'teeth'; sheet_tags at cast.py:166-167 locks it.
- Counterevidence: Read through a search summary, not the page itself; Danbooru groups describe tag organisation, not what a generator must lock.
- Validation: The unit check puts clenched teeth in `rest` while blue eyes stays in `who`.

### S2 — Lips Wiki (Danbooru)

- URL: https://danbooru.donmai.us/wiki_pages/lips
- Retrieved: 2026-10-31
- Locator: related lip tags (via web search summary)
- Fragment: Licking lips appears in the lips wiki as a lip action alongside parted lips and pursed lips. It isn't a face-group emotion, though the face group's emote list includes :p, ;p, and :q. Licking_lips implies tongue_out.
- Applicability: licking lips is an action on a body part, the same kind as parted lips, which DROP already excludes. It shows the class is defined by the modifier, and the modifiers have no end.
- Counterevidence: Search-summary reading; no full page text.
- Validation: The unit check puts licking lips in `rest`.

### S3 — Input Validation Cheat Sheet (OWASP)

- URL: https://cheatsheetseries.owasp.org/cheatsheets/Input_Validation_Cheat_Sheet.html
- Retrieved: 2026-10-31
- Locator: Allowlist vs Denylist; Common Pitfalls: 'Denylisting or "cleaning" input'
- Fragment: "Define what the application accepts and reject values outside those rules." "Do not try to recognize every malicious string." "Blocking apostrophes, for example, rejects legitimate names without making a database query safe." Exception/condition: "For free-form comments, an allowlist can permit broad Unicode text while limiting its length; it need not restrict users to letters and digits."
- Applicability: By analogy: the identity test should accept only what is defined as a lasting trait and send everything else to the replaceable side, instead of listing every state word. OWASP's context is security input validation, not tag classification.
- Counterevidence: A security guideline about hostile input; here the input isn't hostile, and the claim rests on the asymmetric cost of mistakes, not on an attacker. The page itself does not call denylists bypassable.
- Validation: The property test with an invented modifier ('zzq eyes') lands in `rest`, which no denylist design passes.

### S4 — cast.py: BODY/CLOTHING/DROP and sheet_tags

- URL: backend/studio/pipelines/cast.py
- Retrieved: 2026-10-31
- Locator: lines 38-47 (BODY, CLOTHING, DROP), 156-168 (sheet_tags), 25 (ponytail note)
- Fragment: body = bool(words & BODY) or k is None; (who if k in (CHARACTER, tags.COPYRIGHT) or (body and not words & (CLOTHING | DROP)) else rest).append(t). BODY includes teeth, lips; DROP = closed open half-closed one looking holding hand hands grabbing adjusting pulling lifting touching tucking playing covering blowing wind upper lower cowboy shot parted. '# ponytail: a fixed word list, a starting point the user edits; a tag-group table if it misfires.'
- Applicability: The default is identity whenever a body word is present, minus two denylists; clenched and licking are on neither.
- Counterevidence: none
- Validation: The changed predicate in this function is what the unit tests exercise.

### S5 — llm.py expansion INSTRUCTIONS on sheet tags

- URL: backend/studio/engine/llm.py
- Retrieved: 2026-10-31
- Locator: lines 96-103
- Fragment: Its identity tags (character, series, hair, eyes, body) are fixed and written by code: do not repeat them and never contradict them. Its replaceable tags (clothing, pose, setting) are kept, each copied into its slot, unless the idea asks for something else.
- Applicability: Shows the safe direction: a trait wrongly placed in `rest` is still copied by default, so making the default replaceable costs only reliability for edge-case traits, not correctness for expressions.
- Counterevidence: 'Kept' depends on the LLM following the instruction; a dropped edge-case trait is possible.
- Validation: The pipeline test shows a replaceable sheet tag survives an idea that doesn't change it (existing suit/school uniform cases).

### S6 — anima_base.blocks / expand

- URL: backend/studio/pipelines/anima_base.py
- Retrieved: 2026-10-31
- Locator: lines 268-272 (blocks), 287-288 and 306-307 (expand)
- Fragment: slot[2][:0] = [t for t, k in zip(who, kinds) if k not in (tags.CHARACTER, tags.COPYRIGHT)]; own = [t for who, wear in sheets for t in who + wear]; tags.assemble(..., own=own)
- Applicability: Why a misclassified `who` tag reaches the prompt even when the provider replaces it correctly: the mistake cannot be undone downstream.
- Counterevidence: none
- Validation: The pipeline test reads the final prompt.

### S7 — Review research — F1, cycle 1

- URL: docs/research/review-expand-structured-order-f1-1.md
- Retrieved: 2026-10-31
- Locator: Counterevidence, line 103; Unresolved limits, line 128
- Fragment: Body-word state tags with no DROP word still leak into identity after the fix: wet hair, messy hair, clenched teeth, licking lips, tail wagging ... The word-list approach has a ceiling.
- Applicability: The earlier cycle foresaw exactly the round-3 cases but chose to extend the denylist anyway; that is why the fix did not hold.
- Counterevidence: none
- Validation: The new regression uses tags from this list plus invented modifiers.

## Claims

- C1 (source; S4, S6): sheet_tags classifies a tag as identity when it has a BODY word (or is unknown) and no CLOTHING or DROP word, and blocks/assemble then insert and keep identity unconditionally, so clenched teeth and licking lips are locked.
- C2 (source; S1, S2): Danbooru files clenched teeth as an emotion and licking lips as a lip action, so a body noun in a tag does not make it a lasting trait.
- C3 (source; S3): Accepting only what is defined and rejecting everything else is preferred to trying to recognise every bad case.
- C4 (interpretation; S3, S4, S5): The fixes failed because each added a denylist to an open-world default; since a trait wrongly marked replaceable is still copied by the expander while a state wrongly marked identity can't be undone, identity should be a closed test (all words in BODY plus a trait-modifier vocabulary), with everything else replaceable.
- C5 (interpretation; S7, S4): Cycle 1 already listed the round-3 cases as leftovers, and both regressions used only words the code already listed, so the tests could not catch the class.

## Core theory

Allowlisting over denylisting: define what is accepted and reject everything outside it, rather than trying to recognise every bad case (OWASP: 'Define what the application accepts and reject values outside those rules. Do not try to recognize every malicious string.'). Danbooru's own tag organisation shows that a body-part noun does not make a tag a trait: clenched teeth sits in the face tags group's Emotions section next to angry and annoyed, and licking lips is listed with parted lips and pursed lips as a lip action, while eye colour and eye state are filed in separate sections of the eyes group.

## Applicability

backend/studio/pipelines/cast.py:156-168. Replace `body = bool(words & BODY) or k is None` / `not words & (CLOTHING | DROP)` with a closed test: a general tag is identity iff words <= BODY | TRAIT and words & BODY, where TRAIT is a small set of lasting-trait modifiers (hair, eye and skin colours incl. aqua, blonde, silver, multicolored, two-tone, gradient, streaked; lengths: very, long, short, medium, absurdly; sizes: large, small, huge, flat; shapes: pointy; animal kinds: animal, cat, fox, dog, wolf, rabbit). Character and copyright tags stay identity. An unknown tag (kind None) is identity only if it has no BODY word (a name like 'aoi \(oc\)'). An unknown tag with a BODY word goes through the same closed test. DROP is then unnecessary in sheet_tags; appearance() can keep its own for the tagger path. The cost of the safe direction is acceptable: backend/studio/engine/llm.py:98-103 tells the expander to copy replaceable tags unless the idea asks for something else, while anima_base.py:268-272 inserts `who` unconditionally and anima_base.py:288/306 keeps it via `own`.

## Hypothesis

The identity test is open-world. It starts from 'has a body word, so identity' and subtracts denylists (CLOTHING, then DROP), so every expression or action tag whose modifier the lists don't anticipate defaults to locked. Body nouns are shared by lasting traits and momentary states, and the modifier decides which. Denylisting modifiers can never be complete, so each fix closes only the examples a review named. The two kinds of mistake also cost different amounts. A trait wrongly marked replaceable is still copied by the expander, because the instructions keep replaceable tags unless the idea changes them. A state wrongly marked identity is inserted unconditionally and cannot be undone. The default should therefore be replaceable, with identity granted only to tags made entirely of words from a closed trait vocabulary.

## Counterevidence

- Real traits whose tag has a non-trait word become replaceable: hair over one eye, mole under eye, hair between eyes, heart-shaped pupils. They are still copied by default, but an LLM may drop them on an unrelated idea. That changes them from guaranteed to likely.
- The trait vocabulary is itself a word list and can be incomplete (a rare colour such as 'lavender hair' or 'teal eyes'). But a missing word fails safe (replaceable, copied) instead of locking a state.
- Some modifiers are ambiguous between trait and state ('dark' in dark skin vs. dark eyes? 'glowing eyes' can be a trait of a character). The closed test makes them replaceable unless listed.
- A misspelled pose with no body word that the dictionary doesn't know (e.g. 'arm crossed') stays identity through the unknown-name branch. The reviewer's finding does not cover this case, but it is the same open-world default in a different branch.
- The Danbooru pages could not be fetched directly (HTTP 403 to the fetch tool); their placement of clenched teeth and licking lips comes from search-result summaries.

## Alternatives

- Extend DROP again with clenched, licking, biting, wet, messy, ... Rejected: it is the third repetition of the one-instance fix that has failed twice, and a reviewer can always name the next modifier.
- A Danbooru tag-group table (hair color, eye color, hair styles, skin color, body parts) as an exact identity allowlist of whole tags. More precise than word membership and the upgrade the ponytail note at cast.py:25 names. Not first: it needs a new data file and a way to fetch Danbooru, which returned 403 to automated fetches. The word-level closed test gets the same fail-safe direction with no data file.
- Let the user mark identity tags on the sheet (explicit per-tag choice). Most correct, but it is a schema, UI and migration change beyond this finding. It also leaves existing sheets needing a default, which brings back the same classifier.
- Let the LLM decide what is identity. Adds nondeterminism to a split that tests pin exactly, and loses the guarantee that the character's hair or eyes are always written. Rejected, as in cycle 1.
- Stop inserting `who` unconditionally. Breaks the locked-identity guarantee (test_locked_and_sheet_tags_are_never_written_twice). Rejected.

## Experiment

Unit (backend/tests/test_characters.py): assert sheet_tags over traits 'black hair, aqua hair, very long hair, blue eyes, dark skin, large breasts, pointy ears, cat ears, fox tail, twintails, ahoge, freckles' (all GENERAL) returns all of them in `who`, and over states whose modifiers appear nowhere in cast.py, 'clenched teeth, licking lips, wet hair, messy hair, glowing eyes, tail wagging, sparkling eyes, biting lip', returns `who == []`. Keep the existing closed eyes / hand in own hair / parted lips / upper body split and the FOUND consistency check. Property: for each state tag, prepend a random modifier not in BODY|TRAIT to a BODY noun (e.g. 'zzq eyes') and require it in `rest`. That fails on any denylist design and passes on the closed one. Unknown branch: 'aoi \(oc\)' with kind None stays identity; 'zzq eyes' with kind None goes to rest. Pipeline (backend/tests/test_expand.py): sheet 'aoi \(oc\), blue eyes, clenched teeth, licking lips' with a fake expander answering expression_pose ['smile']; the final prompt contains blue eyes and smile and contains neither clenched teeth nor licking lips. Unchanged: test_locked_and_sheet_tags_are_never_written_twice (hatsune miku, vocaloid, aqua hair / school uniform). The hypothesis is refuted if any tag carrying a word outside BODY|TRAIT still lands in `who`.

## Result

Reproduced on f66be6f: sheet_tags("blue eyes, clenched teeth, licking lips", GENERAL) locked all three, and wet hair, messy hair, glowing eyes, tail wagging, sparkling eyes and zzq eyes were locked too (biting lip only escaped because "lip" is not a BODY word). The fix lands in the commit that carries this page ("캐릭터 카드에서 정해진 특징 낱말로만 된 태그만 고정되고…"). It replaces the open-world test with the closed one this page proposed. cast.TRAIT is a closed list of trait modifiers (colours, lengths, sizes, shapes, animal kinds, side/blunt/swept/between/sharp/thick/single/double). A general tag is identity iff it has a BODY word and only BODY|TRAIT words. An unknown tag is identity iff it has no BODY, CLOTHING or DROP word (a name), and character/copyright stay identity.

- Unit: backend/tests/test_characters.py::test_a_sheet_locks_only_lasting_traits_never_an_expression_pose_or_framing_with_a_body_word. The twelve traits from the experiment all land in `who`. The states (the eight above plus zzq eyes, zzq hair, zzq skin, zzq tail) give `who == []`. The round-2 split (closed eyes, hand in own hair, half-closed eyes, parted lips, upper body) is unchanged. With kind None, aoi \(oc\) and blue eyes are identity and zzq eyes is rest. The FOUND consistency test (only long hair and blue eyes locked, both kept by appearance()) passes unchanged. The invented-modifier cases stand in for the proposed random property; a random generator was not added.
- Pipeline: backend/tests/test_expand.py::test_a_sheets_clothing_pose_and_setting_are_replaceable_and_an_unknown_name_is_identity. Sheet "aoi \(oc\), black hair, blue eyes, closed eyes, hand in own hair, clenched teeth, licking lips, suit, standing, outdoors", with the fake answering open eyes, crossed arms, smile, sitting, bikini and indoors. The prompt is "safe, 1girl, aoi \(oc\), black hair, blue eyes, bikini, open eyes, crossed arms, smile, sitting, indoors", with neither clenched teeth nor licking lips.
- Both tests failed with the previous cast.py (stashed) and pass with the fix. test_locked_and_sheet_tags_are_never_written_twice is unchanged and passes. Focused run of test_expand.py, test_characters.py, test_prompt.py, test_comic_prompts.py and test_eval_expand.py: 154 passed.
- Not done: the expansion instructions are unchanged, so the recorded eval rates stand. There was no live app run, and no measurement of real sheets' traits that now fall outside TRAIT. appearance() (the tagger path) keeps its own APPEARANCE minus DROP test.

## Unresolved limits

Which real-world sheet traits fall outside a small TRAIT vocabulary, and how often the expander then drops them on unrelated ideas, is unmeasured; that needs an eval run over real sheets. The Danbooru group placements are from search summaries, not pages read in full. Whether appearance() should also adopt the closed test (so a sheet made from an image doesn't store clenched_teeth at all) is a separate decision; it is not needed for this finding once such tags are replaceable. The unknown-tag branch keeps a misspelled pose with no body word as identity.

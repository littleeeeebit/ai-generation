# Review research — F1, cycle 1

Draft research before the fix of review round 2 of PR #59, written 2026-10-31. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

A character sheet's tags are split by cast.sheet_tags into identity (`who`), which anima_base.blocks inserts unconditionally and tags.assemble preserves via `own`, and the rest, which an expanded idea may replace. The invariant: only who the character is (character/series name, an unknown OC name, and lasting body traits such as hair or eye colour) may be locked; clothing, expression, pose and setting must stay replaceable. sheet_tags("black hair, blue eyes, closed eyes, hand in own hair", lambda _: tags.GENERAL) still puts all four tags in `who`, so a request for open eyes and crossed arms still gets the old expression and pose inserted.

Trigger: repeat, rounds 1, 2.

- [P1] [P1] backend/studio/pipelines/cast.py:165 — Expressions and poses containing body words still become locked identity

## Failed fixes

- Before round 1 (16d9c32), identity was any tag with no CLOTHING word, so suit/standing/outdoors were locked. The fix (8e51cf9) added a BODY whitelist: identity = character/series, or (a BODY word or unknown) and no CLOTHING word. That solved standalone pose and setting tags, which have no BODY word, but it is still a positive word-membership test. Any expression or action tag that names a body part (closed eyes, half-closed eyes, hand in own hair, parted lips) has a BODY word and no CLOTHING word, so it remains identity. The negative list DROP that cast.appearance already uses for exactly these tags was never applied in sheet_tags.
- The regression added with that fix (test_a_sheets_clothing_pose_and_setting_are_replaceable_and_an_unknown_name_is_identity) only uses `suit, standing, outdoors`, so it tested the reported example rather than the class of tags. test_appearance_keeps_the_character_and_its_look already pins closed_eyes, hand_in_own_hair and parted_lips as non-appearance, but that predicate lives in a separate function the fix did not touch.

## Sources

### S1 — Tag Group:Eyes Tags Wiki (Danbooru)

- URL: https://danbooru.donmai.us/wiki_pages/tag_group:eyes_tags
- Retrieved: 2026-10-31
- Locator: section 'One or two eyes closed' vs. iris colour and pupils/sclera sections (via search-result summary; direct fetch failed)
- Fragment: The page is organized into sections: one covers iris colors, another covers pupils and sclera, and a separate section handles one or two eyes closed, listing tags such as closed eyes, one eye closed, and half-closed eyes. A secondary guide notes some listed eye tags did not work with its model, so results vary by checkpoint.
- Applicability: Shows that a tag containing 'eyes' can be a state (closed eyes) filed apart from the lasting trait (eye colour), which is the distinction sheet_tags misses at cast.py:165.
- Counterevidence: Danbooru's group is about tag organisation, not about what a generation tool must keep fixed; some eye-shape tags (tsurime, jitome) sit between trait and expression.
- Validation: The unit check moves closed eyes and half-closed eyes into the replaceable list while blue eyes stays identity.

### S2 — Closed Eyes Wiki (Danbooru)

- URL: https://danbooru.donmai.us/wiki_pages/closed_eyes
- Retrieved: 2026-10-31
- Locator: definition paragraph (via search-result summary)
- Fragment: Applies to a character with both eyes shut; when one eye stays open, one eye closed should be used instead. 'eyes closed' is deprecated in favour of closed_eyes.
- Applicability: closed eyes describes a momentary state of the eyes, not a trait of the character, so it belongs with expression, which an expanded idea may replace.
- Counterevidence: A character drawn with permanently closed eyes (itome) could arguably keep it as identity; Danbooru gives that a separate term.
- Validation: The pipeline check: an idea asking for open eyes yields no 'closed eyes' in the prompt.

### S3 — ComfyUI-Custom-Scripts autocomplete CSV (Danbooru tag list)

- URL: https://huggingface.co/datasets/LuKoi/ComfyUI-Custom-Scripts_autocomplete_csv/viewer/default/train?p=10
- Retrieved: 2026-10-31
- Locator: row hand_in_own_hair (as summarised in search results)
- Fragment: hand_in_own_hair, 33080 (danbooru: General); it appears in captions alongside pose tags such as 'hand up' and 'hand on own chest'. The post count comes from an undated snapshot.
- Applicability: hand in own hair is a general action/pose tag, not a hairstyle, so the 'hair' token in it must not make it identity.
- Counterevidence: Third-party snapshot, not Danbooru's own group page; the hair-styles group is curated by hand and may be incomplete.
- Validation: The unit check moves hand in own hair to the replaceable list.

### S4 — cast.py: sheet_tags, appearance, BODY/CLOTHING/DROP

- URL: backend/studio/pipelines/cast.py
- Retrieved: 2026-10-31
- Locator: lines 22-47 (word lists), 156-167 (sheet_tags), 170-180 (appearance.keep)
- Fragment: DROP = closed open half-closed one looking holding hand hands ... parted; appearance.keep: `bool(words & APPEARANCE) and not words & DROP`; sheet_tags: `body = bool(words & BODY) or k is None`; identity if `k in (CHARACTER, COPYRIGHT) or (body and not words & CLOTHING)`. The comment at line 25 reads: ponytail: a fixed word list ... a tag-group table if it misfires.
- Applicability: The two predicates disagree on exactly the reviewer's tags; sheet_tags lacks the DROP clause.
- Counterevidence: DROP was written for tagger output (underscore names, split on '_'); sheet_tags tokenises with tags.TOKEN, which also splits hyphens, so 'half-closed' never matches as a whole token (but 'closed' does).
- Validation: A test that runs both predicates over the same tags and requires them to agree on DROP words.

### S5 — anima_base.expand / blocks

- URL: backend/studio/pipelines/anima_base.py
- Retrieved: 2026-10-31
- Locator: lines 248-274 (blocks), 287-307 (expand)
- Fragment: slot[2][:0] = [t for t, k in zip(who, kinds) if k not in (CHARACTER, COPYRIGHT)] -- identity inserted unconditionally; own = [t for who, wear in sheets for t in who + wear] passed to tags.assemble, which never drops own tags.
- Applicability: Why a misclassified `who` tag survives even when the provider replaces it correctly.
- Counterevidence: none given
- Validation: The pipeline check reads out.params['prompt'].

### S6 — test_appearance_keeps_the_character_and_its_look / sheet regression

- URL: backend/tests/test_characters.py
- Retrieved: 2026-10-31
- Locator: lines 158-164; and backend/tests/test_expand.py lines 440-448
- Fragment: appearance(found) == 'aoi \\(x\\), long hair, blue eyes, school uniform, hair ribbon' -- closed_eyes, hand_in_own_hair, parted_lips excluded. The round-1 regression uses only 'aoi \\(oc\\), black hair, blue eyes, suit, standing, outdoors'.
- Applicability: Shows the repo already decided these tags are not appearance, and that the round-1 regression never exercised body-word expression tags.
- Counterevidence: none given
- Validation: Extend the test_expand regression with the reviewer's tags.

## Claims

- C1 (source; S4, S5): sheet_tags classifies a tag as identity when it has a BODY word and no CLOTHING word, with no check for state/action words, and blocks/assemble then insert and preserve identity unconditionally.
- C2 (source; S1, S2): Danbooru files closed/half-closed/one-eye-closed as an eye-state group separate from eye colour, so 'eyes' in a tag does not make it a lasting trait.
- C3 (source; S3): hand in own hair is a general pose/action tag, not a hairstyle.
- C4 (interpretation; S4, S6): The round-1 fix failed because it changed only one of two diverging classifiers in cast.py and tested only the reported example; sharing appearance()'s DROP exclusion with sheet_tags addresses the whole class the reviewer named.
- C5 (interpretation; S6): The existing round-1 regression cannot detect this failure because none of its tags contains a BODY word together with a state/action word.

## Core theory

Danbooru's eye tag group files eye colour and eye state under separate headings: 'one or two eyes closed' (closed eyes, one eye closed, half-closed eyes) is its own section, apart from iris colour and pupils. Hand-in-hair is a general action tag that appears next to pose tags such as 'hand up' and 'hand on own chest', not in the hair-style group. A tag naming a body part therefore does not mean the tag describes a lasting trait: the noun says where on the body, and the modifier (closed, hand in, parted) says whether it is a lasting trait or a momentary state.

## Applicability

backend/studio/pipelines/cast.py:163-166 (sheet_tags) tests `words & BODY` and `words & CLOTHING` only. cast.py:174-176 (appearance.keep) tests `words & APPEARANCE and not words & DROP`, and DROP (cast.py:44-47) already contains closed, open, one, hand, hands, parted, touching, holding, etc. The expansion path anima_base.py:287-288 feeds sheet_tags' `who` into blocks (anima_base.py:268-272, an unconditional insertion into the appearance slot) and into `own`, which assemble never drops. One shared predicate, identity = (BODY word or unknown) and no CLOTHING word and no DROP word, with character/copyright still identity, fixes both callers in one place. Note that tags.TOKEN splits on hyphens, so DROP's 'half-closed' entry never matches as a whole token in sheet_tags, but 'closed' still catches half-closed eyes.

## Hypothesis

cast.py has two classifiers for the same question, 'is this tag part of who the character is?': appearance() (APPEARANCE words minus DROP words) and sheet_tags() (BODY words minus CLOTHING words, with no DROP check). They drifted apart. The round-1 fix patched only sheet_tags and never added the DROP exclusion, so tags that pair a body word with a state or action word still classify as identity.

## Counterevidence

- DROP contains 'one', so 'hair over one eye' (a hairstyle, arguably identity) would become replaceable. appearance() already drops it on the tagger path, so the behaviour would at least be consistent.
- Body-word state tags with no DROP word still leak into identity after the fix: wet hair, messy hair, clenched teeth, licking lips, tail wagging, tongue out (tongue is not in BODY, so that one is fine). The word-list approach has a ceiling, already acknowledged by the `ponytail:` comment at cast.py:25.
- Unknown tags (kind None) are identity so that an OC name survives. A misspelled pose such as 'hands in hair' is unknown, and without a DROP check it stays identity. Applying DROP to the unknown branch too fixes that, but an OC name containing a DROP word would become replaceable.

## Alternatives

- A Danbooru tag-group table (eye colour, hair colour/length/style, skin, body vs. expressions/posture) as the identity whitelist. More accurate, but it means fetching and maintaining a new data file; the existing ponytail note names it as the upgrade if the word list misfires. Not first because the reviewer asked for the existing DROP distinction and the tagger path already relies on it.
- Letting the LLM classify sheet tags. It adds a network call and nondeterminism to a split that tests pin exactly; rejected.
- Not inserting `who` unconditionally in blocks (letting the model drop any sheet tag). It would break the locked-identity guarantee test_locked_and_sheet_tags_are_never_written_twice depends on; rejected.
- Adding only 'closed' and 'hand' to a sheet_tags-local exclusion. It repeats the one-instance fix that already failed once, and keeps two diverging lists.

## Experiment

Unit: assert sheet_tags("black hair, blue eyes, closed eyes, hand in own hair, half-closed eyes, parted lips", lambda _: tags.GENERAL) == (["black hair", "blue eyes"], ["closed eyes", "hand in own hair", "half-closed eyes", "parted lips"]), and that the existing suit/standing/outdoors and hatsune miku/vocaloid/aqua hair splits are unchanged. Consistency: for test_appearance_keeps_the_character_and_its_look's `found` list, no tag appearance() drops for a DROP word lands in sheet_tags' `who`. Pipeline: a BeachExpander-style fake answering expression ['open eyes'] and pose ['crossed arms'] for a sheet 'aoi \\(oc\\), black hair, blue eyes, closed eyes, hand in own hair'; the final prompt must contain open eyes and crossed arms and must contain neither closed eyes nor hand in own hair. The fix is refuted if any of these still puts a DROP-word tag in `who`.

## Result

Reproduced on 1ccbd2b: sheet_tags("black hair, blue eyes, closed eyes, hand in own hair", lambda _: tags.GENERAL) returned all four tags as identity. The fix adds DROP to sheet_tags' identity test, in the body branch and the unknown branch alike: identity = character/series, or (a BODY word or unknown) with no CLOTHING and no DROP word. It lands in the commit that carries this page ("한 캐릭터 카드의 감은 눈·머리에 손 같은 표정과 자세를 아이디어가 바꿀 수 있다").

- Unit and consistency: backend/tests/test_characters.py::test_a_sheet_locks_no_expression_pose_or_framing_with_a_body_word asserts the split (["black hair", "blue eyes"], ["closed eyes", "hand in own hair", "half-closed eyes", "parted lips", "upper body"]), and that over test_appearance's tagger list (now the module's FOUND) sheet_tags locks only long hair and blue eyes, both kept by appearance(). Failed before the fix, passes after.
- Pipeline: backend/tests/test_expand.py::test_a_sheets_clothing_pose_and_setting_are_replaceable_and_an_unknown_name_is_identity now uses the sheet "aoi \\(oc\\), black hair, blue eyes, closed eyes, hand in own hair, suit, standing, outdoors" with a fake answering open eyes, crossed arms, sitting, bikini, indoors. The prompt is "safe, 1girl, aoi \\(oc\\), black hair, blue eyes, bikini, open eyes, crossed arms, sitting, indoors": neither closed eyes nor hand in own hair. Failed before the fix, passes after.
- Unchanged splits: test_locked_and_sheet_tags_are_never_written_twice (hatsune miku, vocaloid, aqua hair / school uniform) and the suit/standing/outdoors split pass unchanged.
- Focused run after the fix: test_expand.py, test_characters.py, test_prompt.py, test_comic_prompts.py, test_eval_expand.py, 154 passed. The expansion prompt was not changed, so the recorded eval hit rates stand; no live app run for this round.

## Unresolved limits

The Danbooru wiki pages could not be fetched directly (connection reset twice); their content here comes from search-result summaries, not from reading the pages in full. The word lists remain a heuristic: body-word state tags without a DROP word (wet hair, messy hair, clenched teeth) stay locked, and DROP's 'one' unlocks 'hair over one eye'. Whether applying DROP to unknown (kind None) tags harms real OC names was not measured.

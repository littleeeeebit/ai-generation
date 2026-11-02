# Episode style verification

Production source remains at implementation commit
`173263c7fc89b066284f3f5cfc3567eb09e9824c`. The test baseline is
`054418a27ad385c141e560592bae907b2d29b3ab`: the complete API settings assertion now includes
both empty style defaults, and the duplicate API-default assertion was removed from the
style storage test. Its model-default, storage and frozen-reader checks remain.

The following Git trees identify the reviewed content independently of documentation-only
commits. Each tree must match the corresponding path at the checked head:

| Content | Git tree |
| --- | --- |
| `backend/studio` | `03c914aaa0a2f71ac7a79dc7c8d8d7e71693be65` |
| `backend/tests` | `9ff917d2edc329409b8efb78fd19f74f5fd33198` |
| `frontend` | `37b1f0e6a6ceb45fcdba52f70009ee3891654d6a` |

Focused checks below are repeated after this receipt update is committed. The round
completion supplies that exact head and the actual command results; earlier receipts
are historical evidence, not a claim that the revised tests have already passed.

## Focused checks

From the repository root, in the existing conda environment:

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic.py backend/tests/test_comic_style.py backend/tests/test_comic_prompts.py backend/tests/test_comic_moss.py backend/tests/test_comic_moss_page.py backend/tests/test_comic_continuity.py backend/tests/test_comic_post.py backend/tests/test_comic_pagelayout.py -q
```

The focused set contains 171 cases, including the revised general comic tests and all
17 episode-style cases. In particular:

- `test_line_limits_are_the_episodes_settings` checks the complete API settings shape,
  including empty style defaults, and retains the episode's lettering-limit checks.
- `test_style_defaults_storage_and_old_reader_save` covers empty defaults, saved values,
  an actual frozen older reader saving the episode, and clearing the settings.
- `test_style_precedes_camera_and_sheets_with_tag_and_lora_dedupe` covers tag order,
  deduplication, and both model and text-encoder strength precedence.
- `test_style_changes_every_panels_render_hash` checks multiple panels under all three
  renderers, including a style tag already present in a panel's own prompt.
- `test_invalid_style_is_refused_without_storing` and `test_style_refuses_video_loras`
  cover refusal without changing the episode.
- `test_style_loras_name_the_source_when_the_merged_list_overflows` checks the combined
  eight-LoRA limit and the source named in its error.
- `test_candidates_face_detail_and_unify_keep_the_style` and
  `test_generic_face_keeps_style_without_drawing_a_leads_identity` cover candidate,
  single-person and generic multi-person face, and unifying requests.
- `test_both_moss_renderers_send_style_tags_and_report_skipped_loras` checks both MOSS
  renderers' concrete requests and recorded skip reasons.

From `frontend/`:

```powershell
node --test src/comic/doc.test.ts
npm run build
npm run lint
```

The editor set contains 42 cases. Its episode-style case checks that either style field
invalidates preview inputs and is named in a save conflict. Build checks the generated API
types together with the editor. Existing unrelated lint warnings are reported separately
in the round completion; they are not repaired by this evidence-only change.

## Running app

The normal backend runs on port 8765 with `STUDIO_COMPILE=0` and the absolute scratch data
directory `artifacts/episode-style-layer/data`. Vite runs on port 5173. Model directories
are junctions to the repository's models, except the LoRA directory, which contains only
an agent-authored synthetic Anima fixture. No user's gallery or LoRA metadata is read.

The visible Playwright browser opens the agent-created episode and its previously rendered
848 x 1232 Anima panel. Through the editor it performs these checks:

1. Reopens the saved style tags and the model/text-encoder strengths 0.65 and 0.8.
2. Removes the LoRA, clears the tags and saves. The panel returns to `review`.
3. Enters style tags, picks the fixture with the shared LoRA chips, edits both strengths,
   and checks the selected panel's displayed request. It contains the panel prompt followed
   by the style tags and the selected LoRA at model strength 0.65.
4. Saves and checks the backend response: both strengths persist, panel status is `stale`,
   and its rendered image id is unchanged. Reloading the editor retains the settings.
5. Measures the controls at 1440 and 400 px. Document and scroll widths match at both sizes;
   the style field widths are 421 and 353 px. Its text is 14 px with 20 px line height and
   8 x 10 px padding. No browser page errors occur.

The browser run was recorded at `2d5d25b5680e22a992e696a6da2782b0dbc7dca5`, before the
test-only repair. Its assertions, returned values and inspected screenshots are retained under
`artifacts/episode-style-layer/results/review-1/`, outside Git as required for run outputs.
Its production and frontend trees match the content table above, so this evidence is reused
for the unchanged app; it does not establish that the revised tests pass. Fresh focused-check
results for the final head are retained under `artifacts/episode-style-layer/results/review-3/`
and are supplied in the round completion. The browser check
establishes selection, persistence, request composition and staleness; it does not measure
the synthetic LoRA's visual effect or rerun GPU generation. Backend and Vite listeners are
stopped by their verified process ids after the check. Repository-wide verification remains
owned by the review server.

# Delete an episode from the Comics list

Checked on 2026-11-02 against the task branch, using Vite at `http://localhost:5173` and
`python -m studio.server --port 8765` in the `ai-generation` conda environment. The backend used
`STUDIO_DATA_DIR=artifacts/delete-episode-live/data` resolved to an absolute path, with a models
junction and `STUDIO_COMPILE=0`. The browser's LoRA listing was intercepted with an empty list
to avoid reading the user's LoRA metadata. All episodes and the character sheet were synthetic.

The visible Chromium check used the normal application, queue and API. A scratch-only
`sitecustomize.py` replaced `script.generate_beats` with a cancellation-aware wait, keeping a
real `comic.beats` job running without calling a model provider. A character, episode and beats
run were prepared through the API. The idle episode was created through the Comics form.

1. Opened Comics, created the idle episode, and returned from the editor to the list.
2. Clicked its `삭제` control. The native confirmation named its title and warned that deletion
   cannot be undone. Cancel kept the card and sent no DELETE request.
3. Clicked `삭제` again and confirmed. `DELETE /comics/{id}` returned `204` and the card disappeared.
4. Clicked `삭제` on the episode whose queue job was running and confirmed. The endpoint returned
   `409`. The card stayed, showing the backend's Korean refusal. The job was still `running`.
5. Checked the refusal at 1280 px and 400 px. At 400 px the card was 368 px wide with 12 px
   horizontal padding; the delete button was 28 px high. Document width and scroll width were
   both 400 px. No page error or navigation occurred during the deletion checks.
6. Cancelled the synthetic run after recording the refusal.

Copies of the raw record and inspected screenshots are committed under
`docs/verification/delete-episode/`:
`browser-evidence.json`, `idle-deleted.png`, `running-refused.png`, and `running-refused-400.png`.
The scratch scripts and data remain under the ignored `artifacts/delete-episode-live/` directory.

The frontend regression uses mocked API responses in an isolated browser context, separate from
the live backend evidence. To run it, install the frontend dependencies and Playwright's Chromium
(`npx playwright install chromium`), start Vite with `npm run dev`, then run
`npm run test:browser` from `frontend/`. It checks the title, cancellation, the pending disabled
control, removal after success, the exact refusal message, card retention and absence of reloads.

The repository-wide pytest gate remains server-owned. Focused implementation checks do not
replace that gate. Generated images are retained and hidden, as specified; undo, image cleanup
and cancelling a run as part of deletion are outside this change.

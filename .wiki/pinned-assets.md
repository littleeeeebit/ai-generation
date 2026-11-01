---
scope: project
severity: contract
triggers: ["(?i)assets|에셋|font|폰트|글꼴|layouts\\.json|레이아웃 라이브러리|layout library|corpus|코퍼스|manifest|sha256|hash|해시|gitattributes|line ending|줄바꿈|CRLF"]
slots: []
sources: [.gitattributes, backend/studio/comic/choice.py#L259-L283, backend/tests/test_comic.py#L377]
links: []
---

# Files under `assets/comic/` are pinned by sha256: rebuild them with their tool and update the pin

Rule. Never hand-edit, reformat or re-save a file under `assets/comic/`. The layout library is
written only by `tools/fetch_comic_layouts.py`, the Choice corpus only by
`tools/build_choice_corpus.py`; fonts and the pose corpus are fixed. Changing one means writing
its new sha256 into the pin in the same commit: `CORPORA` (`backend/studio/comic/choice.py:263`),
`PROMPTS` (`backend/studio/comic/pose_benchmark.py:81`), the font entries of
`assets/comic/fonts/manifest.json`. Keep `.gitattributes` marking these folders `-text`, and never
let an editor or a git setting convert their line endings.

Why. Each loader refuses a file whose hash differs from its pin
(`backend/studio/comic/choice.py:282-283`, `backend/studio/comic/pose_benchmark.py:178-179`), and
`backend/tests/test_comic.py:377` checks every font and licence file against the manifest. The
corpora are frozen on purpose: the Jev-versus-Mica adoption result was measured on exactly that
file, so a changed corpus is a different experiment. The layout library's manifest hash goes into
every layout question's input hash (`backend/studio/comic/choice.py:117-120`), so a re-imported
library makes every earlier layout answer stale. On Windows with autocrlf, a checkout would turn
LF into CRLF and change every hash, which is why each folder was marked `-text` when it arrived
(`.gitattributes:1-8`).

What goes wrong. A tidied JSON file or a CRLF checkout makes the comparison, the pose benchmark or
the lettering refuse to run, and the run-to-end preflight blocks when a font is missing
(`backend/studio/comic/runner.py:405-412`).

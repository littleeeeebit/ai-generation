---
scope: project
severity: landmine
triggers: ["(?i)\\.env|api.?key|키|토큰|token|secret|비밀|GEMINI_API_KEY|DEEPSEEK_API_KEY|TYPESAFE_API_KEY|CIVITAI_TOKEN|GELBOORU|환경 ?변수|environment variable|settings|설정"]
slots: []
sources: [commit:e05d2e0, .gitignore, backend/tests/conftest.py#L49-L53]
links: ["privacy-boundary", "live-check-launch"]
---

# Keys live only in the repo-root `.env`; no `.env` is ever committed, read aloud or read by tests

Rule. API keys and tokens live in the repository-root `.env` (or the absolute file
`STUDIO_ENV_FILE` names), written by the user or by the settings screen; `.env.example` lists the
names with empty values. Never commit a file named `.env` anywhere in the tree, never `cat`,
print, log or echo its contents, and never paste a key into a command line, plan or wiki page. A
live check that needs a key lets the backend load it from the file without the agent reading it.
Tests never read the real file: the autouse fixture points `REPO_ROOT` at a temp dir and drops
`STUDIO_ENV_FILE` (`backend/tests/conftest.py:49-53`); a test that needs an env file makes its own
(`backend/tests/test_screens.py:133`). Before committing, check `git status` for any `.env`.

Why. An empty `docs/.env` was committed by accident in #7 and had to be removed in commit
`e05d2e0` (#8). It was empty that time; the root file holds the user's Gemini, DeepSeek,
TypeSafe, Civitai and Gelbooru credentials (`.env.example`). `.gitignore` already ignored `.env`
then (it still does, with `.env-*`, the settings screen's temporary file), so the ignore rule alone
did not keep it out; checking what is staged does. The comic live-check records state the key was used
from the repo `.env` and never read or echoed (`docs/plans/comic/11-jev-choice.md:92`).

What goes wrong. A committed or echoed key is published: pushed history, review transcripts and
logs keep it after deletion, and the user has to rotate every credential in the file.

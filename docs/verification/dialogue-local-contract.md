# Registered comic dialogue verification

`verification.json` registers `comic-dialogue-editor` as one browser flow. Its actual HTTP
requests also supply API evidence, as the host's verification contract permits. This catalog
entry covers this dialogue change; it does not claim coverage of unrelated studio features.

The command runs in the existing `ai-generation` conda environment. Node, the installed
frontend dependencies and Playwright Chromium are prerequisites. Ports 10765 and 5173 must
be free (the backend port moved off the studio's usual 8765 so a flow never meets another
session's server; the frontend is built with `VITE_API_URL` pointing at it). The flow refuses an occupied port rather than stopping another service.

The host-approved command contains an inline Python bootstrap and uses `-I`. Before executing
any worktree verifier code, the bootstrap accepts only a literal lowercase 40-digit commit
identity, checks it against the current commit, and reads the verifier's raw committed blob
through the absolute installed Git executable. Object replacement is disabled. Git receives
only named OS/temp settings and explicit system/global configuration exclusions. The committed
source is compiled in memory with its expected repository filename; no worktree entry or
temporary Python copy supplies the checker or receipt writer.

Interpreter isolation removes the script directory and inherited Python import paths before
the bootstrap imports its standard-library measurement tools. The backend child reuses the
same inline bootstrap from the already measured manifest and also starts with `-I`;
its attempt-owned bytecode cache is supplied with
`-X pycache_prefix=...`, because isolation ignores Python environment variables. A direct
script's early isolation refusal remains a diagnostic safeguard; registered attribution
depends on the host-approved inline command, not that worktree safeguard. Backend source
paths are added only after the committed checker measures the inventory. The artwork helper
is loaded by its checked file path, without adding `tools/` to the import path.

The host supplies `WIKI_VERIFICATION_HEAD`, `WIKI_VERIFICATION_ENVIRONMENT`,
`WIKI_VERIFICATION_SCOPE`, `WIKI_VERIFICATION_BROWSER` and `WIKI_VERIFICATION_ARTIFACTS`.
The artifact directory must be absolute and outside the checkout. The command creates a
new disposable studio store and synthetic provider environment there. It does not read the
installation's database, gallery, prompts or environment file. Child environments are built
from the declared platform settings below. A fixture adapter disables external provider access;
there are no paid requests, model downloads or GPU generation steps.

All synchronous commands and long-lived children share one constructed environment. It
accepts only named OS location, user-directory, temporary-directory, locale and CPU settings
from the approved installation, preserving Windows `SystemRoot`. It constructs `PATH` from
the trusted Node/Git installations, the running Python/conda directories and OS binary
directories. It explicitly adds only the five host verification fields, the scratch data/env
paths, compile-off and fixture model settings, and the fixture result path. Other inherited
variables, including runtime initialization, module-search, browser overrides, build variables,
proxies and credentials, do not cross into children.

The supported Windows executables are `C:/Program Files/nodejs/node.exe` and
`C:/Program Files/Git/cmd/git.exe`; the system equivalents on POSIX are `/usr/bin/node` and
`/usr/bin/git`. Python uses the running conda interpreter. These absolute paths cannot be
selected by an inherited `PATH`. Git checks use the same platform environment, ignore
system/global configuration, pin platform newline conversion, disable filesystem-monitor
callbacks, and prohibit external diff/text conversion. The runtime owner closes every
started process and log handle in the existing finalizer, including failed starts.

The trusted boundary starts with the host-approved manifest command and requested commit,
and includes these installed tools, frontend packages, Playwright Chromium,
the conda environment and declared OS/user-directory settings. This is not a container or an
attestation of binary integrity, and does not defend against a compromised installation or
concurrent host/filesystem modification. The research draft records a pre-fix contaminated
negative control; its emitted receipt is invalid and must never be reused as acceptance.

The flow uses the production HTTP server, queue, script generation and rewrite code, editor,
manual-art import, SVG lettering and PNG exporter. Deterministic provider replies contain
four safe Korean reductions and one ambiguous noun-boundary edit that must retain its source.
The fixture checks runtime behavior and persistence; it does not replace the separately
recorded paid-model output inspection and explicit wording acceptance.

The browser opens Comics, selects the scratch episode and script stage, generates the panel
script, accepts it, reloads and reopens it, and exports a lettered PNG. Readback checks source
retention, safe reductions, speaker/line identity, punctuation, length limits and SVG text.
No public API or persisted-document format is added for verification.

Before importing production code or preparing an attempt, the command requires the requested
commit to match the checkout and every tracked file outside `.wiki/` to match that commit.
The expected paths, modes and raw blobs come from the committed tree, with object replacement
disabled. Every current regular file is read afresh and compared with its blob. Index flags
and cached file timestamps do not authorize content; unchanged flagged files may pass after
comparison, and changed or missing ones fail. A separate index-entry comparison rejects
staged changes even when the worktree has been restored. The verifier never clears flags or
rewrites the index. Local wiki metadata is not a runtime input. The same
check runs after the frontend build, in the backend child before its imports, and immediately
before writing or printing the receipt. Backend imports must resolve to this checkout; child
processes receive its explicit backend import path. A failed check produces no passing receipt.

The supported checkout conversion is narrow: ordinary valid UTF-8 text stored with LF may
use CRLF in a Windows checkout. Other bytes and all files under the four pinned comic asset
groups compare exactly. Supported root attributes are only the existing pinned `-text` rules;
nested attributes, local attribute overrides and configured filter drivers are refused without
running them. Linked/redirected paths, unsupported committed types and unreadable inputs are
also refused. Whitespace, encoding and Unicode normalization are never used to repair a mismatch.

The guard also rejects untracked files under `backend/`, `tools/`, `frontend/` and `assets/`,
including ignored files. A fresh filesystem walk compares names with the committed manifest,
independently of index metadata, without importing or reading extra code. Unreadable directories
stop the check. Installed
frontend dependencies, editable-install metadata, lint/test caches and generated frontend or
native build outputs are excluded from that source inventory. Python uses a fresh bytecode
cache in the attempt directory for both the runner's production imports and the backend
child; checkout bytecode caches do not supply those imports. Loose untracked bytecode and
native Python modules in source directories are rejected like source files. Local wiki
metadata remains outside the runtime scope. No extra files are deleted or staged.

The frontend is built into the attempt's artifact directory from that checked checkout.
Its generated HTML records the measured source commit; each browser stage reads that marker
from the served document. The receipt cannot substitute the requested commit for a missing
build marker. Vite serves that disposable build on 5173. Both owned server processes and file
handles are closed in a finalizer, including on a failed command or assertion. Scratch outputs
remain outside Git for diagnosis; no installation data is deleted.

Backend readiness allows 180 seconds for the fresh isolated bytecode cache and production
imports; a measured cold start on this installation took 146.891 seconds. Frontend readiness
retains its 45-second bound. Both waits require HTTP 200, stop immediately if their owned
process exits, and close their HTTP client on success or failure. A timeout names the URL and
the elapsed limit; it does not retry startup or emit passing evidence. The existing finalizer
still stops owned children and closes their logs when readiness fails.

The command prints exactly one compact `local-evidence` block after successful assertions and
cleanup. It includes the actual requests, observed browser actions, served-build commit and
every registered assertion. The server remains responsible for receipt judgment and final
verification; running the command manually does not authorize a review or merge.

Local verification settings are approved through wiki-agent, not committed by this branch.
The supported test API origin is `http://127.0.0.1:10765`; the browser opens
`http://localhost:5173`. The browser-tool label must describe Playwright Chromium. The scope
is agent-owned disposable dialogue fixtures, with no production account or external dataset.
Changing the manifest requires the host's approval of its new digest.

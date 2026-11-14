# Review research — F2, cycle 1

Draft research before the fix of review round 6 of PR #82, written 2026-11-13. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

F2 concerns receipt attribution: the recorded commit must identify the application sources actually exercised, within an explicitly trusted runtime environment. The verifier currently certs repository contents while allowing inherited Node startup settings to introduce executable code outside that inventory. Its HTML commit marker and final Git check cannot establish the provenance of observations made by an already contaminated process. [C4, C5, C10]

Trigger: recurrence, rounds 3, 4, 5, 6.

- [P1] [P1] tools/verify_dialogue_local.py:133 — the registered flow passes inherited Node initialization settings into every frontend verification process / when `NODE_OPTIONS` names `outside/helper.js` / browser and API receipts can execute code outside the reviewed head

## Failed fixes

- After round 3 at d20abd9, the a9b5bda repair expanded the frontend-only comparison to every tracked file outside .wiki/, checked production module origins, and guarded receipt emission. This closed modified, staged and deleted tracked-file cases. It did not inventory untracked import candidates, so backend/rank_bm25.py could supply an unreviewed dependency while the tracked comparison remained clean. [C1]
- After round 4 at a9b5bda, the e4ea20e repair added an inventory of ordinary and ignored untracked files in backend/, tools/, frontend/ and assets/, plus fresh Python bytecode caches. However, the verifier had already imported its checking libraries before that inventory ran. Its tests created inert additions after importing the verifier, so they could not detect startup-time replacement of subprocess itself. [C2, C7]
- After round 5 at e4ea20e, the a28d5f4 repair moved Python isolation to interpreter startup: the registered runner and backend child use -I, nonisolated direct entry refuses early, and the artwork helper loads by explicit path. This addresses the Python bootstrap finding. It does not constrain Node initialization: run_flow still copies os.environ and passes the resulting environment to both synchronous commands and long-lived children. Round 6 therefore crosses a separate, untested runtime boundary. [C3, C4, C6, C7]

## Sources

### S1 — Registered dialogue verifier

- URL: tools/verify_dialogue_local.py
- Retrieved: 2026-11-13
- Locator: Lines 27–40, 107–160, 175–240
- Fragment: Tracked comparison: git diff --quiet against head, excluding .wiki/. Untracked inventory: backend, tools, frontend and assets, excluding named caches, metadata and installed/generated frontend outputs. Child environment: "env = dict(os.environ)"; "env.pop(\"PYTHONPATH\", None)"; "env.pop(\"PYTHONPYCACHEPREFIX\", None)". Both subprocess.run and subprocess.Popen receive "env=env".
- Applicability: Connects the repository inventory, inherited environment, Node launches, build marker and final receipt in the current implementation.
- Counterevidence: The verifier already rejects many source substitutions and rechecks the checkout at multiple lifecycle boundaries.
- Validation: Trace every launch through the same explicit environment policy and retain all existing source and receipt checks.

### S2 — Recorded repair history for dialogue verification

- URL: docs/verification/dialogue-action-roles.md
- Retrieved: 2026-11-13
- Locator: Review round 3, lines 1129–1180; round 4, lines 1182–1230; round 5, lines 1232–1280
- Fragment: "Comparing tracked files with a commit cannot establish that all local import candidates belong to it"; "Its fixture files contain inert text and are never imported"; "No later inventory can repair an already replaced measurement mechanism"; "The installed conda environment remains the trusted source of standard and third-party libraries".
- Applicability: Documents what each repair intended to close and explicitly identifies the limits of the inventory tests and installed-environment trust.
- Counterevidence: These are implementation records and reported historical results, not independent reproductions performed during this research.
- Validation: Preserve the prior denial properties while adding the missing Node startup experiment.

### S3 — Dialogue verifier boundary tests

- URL: backend/tests/test_dialogue_local_verification.py
- Retrieved: 2026-11-13
- Locator: Lines 16–18, 91–158, 168–190, 225–273
- Fragment: The verifier is loaded with "spec.loader.exec_module(local)" before test bodies. Untracked fixtures write "unreviewed fixture\n". Fresh-process startup cases parameterize Python modules "subprocess", "argparse", "json", "pathlib", "httpx", "socket" in "tools" or "outside". The runtime environment inspection asserts absence of PYTHONPYCACHEPREFIX and PYTHONPATH.
- Applicability: Shows why inert inventory tests missed checker replacement and why the later fresh-process tests still do not exercise JavaScript initialization.
- Counterevidence: The fresh Python subprocess tests meaningfully cover the round 5 finding; their coverage should be retained.
- Validation: Add behavioral Node startup checks for both synchronous and long-lived launches, plus a complete registered flow.

### S4 — Registered comic dialogue verification contract

- URL: docs/verification/dialogue-local-contract.md
- Retrieved: 2026-11-13
- Locator: Lines 7–17, 19–25, 38–64
- Fragment: "Node, the installed frontend dependencies and Playwright Chromium are prerequisites." "Installed frontend dependencies, editable-install metadata, lint/test caches and generated frontend or native build outputs are excluded from that source inventory." "The server remains responsible for receipt judgment and final verification".
- Applicability: Defines the existing operational dependencies, inventory exceptions and ownership of final verification.
- Counterevidence: It describes Python isolation but does not define an equivalent Node startup-input policy.
- Validation: Document the enforced environment boundary and trusted installed dependencies without claiming complete host isolation.

### S5 — Node.js v24.12.0 command-line API

- URL: https://nodejs.org/download/release/v24.12.0/docs/api/cli.html
- Retrieved: 2026-11-13
- Locator: NODE_OPTIONS; --require; --import
- Fragment: "Preload the specified module at startup." "NODE_OPTIONS='--require \"./a.js\"' node --require \"./b.js\"
# is equivalent to:
node --require \"./a.js\" --require \"./b.js\""
- Applicability: Explains the inherited startup hook used by the round 6 reproduction.
- Counterevidence: Disallowed environment options error; singleton options can be overridden. Import-feature availability depends on Node version.
- Validation: Use a positive preload control, then verify absence under the production launch policy.

### S6 — Python 3.12 command line and environment

- URL: https://docs.python.org/3.12/using/cmdline.html#cmdoption-I
- Retrieved: 2026-11-13
- Locator: -I isolated mode
- Fragment: "In isolated mode sys.path contains neither the script’s directory nor the user’s site-packages directory. All PYTHON* environment variables are ignored, too."
- Applicability: Supports the Python startup repair and its runtime-specific scope.
- Counterevidence: Python isolation does not specify the behavior or environment of a separately launched Node executable.
- Validation: Retain fresh Python startup denials and explicit backend isolation while testing Node separately.

### S7 — Python 3.12 subprocess environment mapping

- URL: https://docs.python.org/3.12/library/subprocess.html#subprocess.Popen
- Retrieved: 2026-11-13
- Locator: Popen env parameter and Windows execution note
- Fragment: "On Windows, in order to run a side-by-side assembly the specified env must include a valid SystemRoot."
- Applicability: The env mapping replaces default inheritance, enabling explicit construction while requiring necessary platform variables.
- Counterevidence: An empty environment can break valid execution; an allowlist must be validated on the actual Windows installation.
- Validation: Exercise actual subprocess creation and the complete flow with the approved minimal environment.

### S8 — SLSA v1.2 build provenance

- URL: https://slsa.dev/spec/v1.2/build-provenance
- Retrieved: 2026-11-13
- Locator: Model; BuildDefinition.externalParameters and internalParameters
- Fragment: "They MUST be complete at SLSA Build L3"; "(At lower SLSA Build levels, the completeness MAY be best effort.)"
- Applicability: Provides a model for distinguishing externally controlled launch inputs from a declared trusted platform.
- Counterevidence: This is a build provenance specification, not this application's verification contract. Its completeness requirements vary by level.
- Validation: Enumerate the verifier's accepted launch inputs and demonstrate that undeclared startup inputs cannot affect its children.

### S9 — Node.js CommonJS global module lookup

- URL: https://nodejs.org/download/release/v24.12.0/docs/api/modules.html#loading-from-the-global-folders
- Retrieved: 2026-11-13
- Locator: Loading from the global folders
- Fragment: "if they are not found elsewhere." "On Windows, NODE_PATH is delimited by semicolons (;) instead of colons."
- Applicability: Supports reviewing inherited module-search settings alongside startup hooks.
- Counterevidence: This is conditional CommonJS fallback behavior; it does not prove replacement of an explicitly resolved dependency or an ESM import here.
- Validation: Exclude undeclared search overrides and verify normal installed dependencies still resolve.

### S10 — Registered verification flow manifest

- URL: verification.json
- Retrieved: 2026-11-13
- Locator: comic-dialogue-editor command and six assertions, lines 6–26
- Fragment: The registered command uses the ai-generation conda environment and "python -I tools/verify_dialogue_local.py". Assertions include rewrite-rules, identity-and-limits, saved-readback, lettered-export, served-build and isolated-cleanup.
- Applicability: Identifies the real entry point and acceptance criteria that the proposed experiment must exercise.
- Counterevidence: Registration and assertion names alone do not establish the integrity of the process environment.
- Validation: Collect a new current-commit receipt through this registered flow after the fix.

## Claims

- C1 (interpretation; S1, S2): The round 3 repair expanded tracked-file checks but left untracked import candidates outside the comparison.
- C2 (interpretation; S2, S3): The round 4 repair added untracked inventory and cache isolation, but its post-import inert fixtures could not establish checker integrity during startup.
- C3 (interpretation; S1, S2, S3, S6, S10): The round 5 repair introduced isolated Python runner/backend startup and fresh-process tests; its recorded scope remained Python initialization.
- C4 (interpretation; S1): Current code forwards a copied parent environment through both child-launch paths while its Git inventory covers repository files. Its build marker and final check do not inspect external startup execution.
- C5 (source; S5): Node processes permitted NODE_OPTIONS before CLI options. --require preloads modules; repeatable requirements accumulate, while singleton flags may be overridden. --import also preloads on supporting versions.
- C6 (interpretation; S6, S1): Python -I excludes the script directory and user site-packages from sys.path and ignores PYTHON* settings. It is not a policy for other runtimes.
- C7 (interpretation; S3): The inspected tests cover tracked/untracked inputs, caches and Python startup replacement, but contain no Node initialization-hook experiment.
- C8 (source; S8): SLSA distinguishes external parameters from trusted platform parameters, recommends reducing interface complexity, and requires external-parameter completeness at Build L3 while permitting best effort at lower levels.
- C9 (interpretation; S1, S4, S5, S6, S7, S8): The preferred repair is a shared explicit child-environment policy enforced before launch, preserving required OS settings and named fixture inputs while excluding undeclared runtime initialization and search settings. Toolchain selection belongs to the declared trust boundary.
- C10 (interpretation; S1, S2, S4): The existing contract trusts installed runtime dependencies. This finding establishes an uncontrolled input channel, not historical receipt tampering or complete host compromise; a source commit alone cannot attest the entire installation.
- C11 (interpretation; S1, S3, S4, S5, S7, S10): A real external-preload positive control, both production launch paths, and a fresh complete registered flow can distinguish effective startup isolation from another inventory-only repair. These checks remain proposed and unexecuted.
- C12 (interpretation; S9): NODE_PATH provides additional CommonJS lookup locations when ordinary lookup fails; Windows uses semicolon separation. This documentation does not establish a working substitution in the inspected flow.
- C13 (interpretation; S1, S2): Recorded build-marker timeout and generation-response wait repairs concern separate failures and do not explain an inherited external startup hook.

## Core theory

Runtime initialization is part of execution provenance. The [Node.js CLI documentation](https://nodejs.org/download/release/v24.12.0/docs/api/cli.html#node_optionsoptions) establishes startup preloading and repeatable-option composition. The [SLSA provenance model](https://slsa.dev/spec/v1.2/build-provenance#builddefinition) distinguishes externally controlled parameters from trusted platform inputs and recommends minimizing the external interface. Applying that distinction here is an engineering interpretation, not a claim that this local verifier must implement SLSA Build L3. [C5, C8, C9]

## Applicability

tools/verify_dialogue_local.py:133 copies the parent environment. Lines 134–139 remove known studio settings and two Python variables, then add scratch settings. Both command() at lines 145–153 and start() at lines 155–160 pass that environment to subprocesses. These paths launch TypeScript, the Vite build, the Vite server and every browser-helper stage at lines 179–195 and 212. Meanwhile, assert_reviewed_tree() at lines 27–40 inventories repository paths, with explicit dependency/cache exclusions. An external preload is outside that inventory. The marker inserted at lines 183–185 identifies the intended source commit but does not attest to the Node process that built, served or observed it. [C4, C10]

## Hypothesis

The recurring cause is an incomplete execution-input model. Each repair addressed the latest demonstrated input class, but the verifier never defined and enforced the complete boundary between reviewed sources, trusted installed tooling and caller-controlled startup inputs. Repository cleanliness and Python isolation were treated as sufficient evidence for a process graph that also contains Node. The current concrete escape is inherited NODE_OPTIONS, before any registered JavaScript assertion executes. [C4, C5, C9]

## Counterevidence

- The previous repairs have real value: tracked and untracked source changes are rejected, Python startup uses interpreter isolation, and receipt emission remains guarded. The hypothesis does not require those protections to be ineffective. [C1, C2, C3, C6]
- An absent or harmless NODE_OPTIONS does not itself invalidate an ordinary run. The defect is that the verifier accepts the execution channel without constraining it; this research does not establish that an accepted historical receipt was actually altered. [C4, C5, C10]
- A preload that exits demonstrates execution before the entry point and should prevent a receipt. It does not alone demonstrate a false passing receipt. A marker-only preload that continues execution is the stronger attribution experiment. [C11]
- The contract explicitly depends on installed Node packages, the conda environment and Playwright Chromium. Literal execution solely from Git-tracked files is already outside its design; the useful invariant must include those declared trusted dependencies. [C10]

## Alternatives

- Remove NODE_OPTIONS alone: this should close the reported preload route, but retains the reactive pattern. Prefer constructing a small child environment from approved operational inputs, then explicitly adding fixture settings. Keep the existing Python protections. [C9]
- Add a JavaScript-side environment check: too late for a startup preload. Enforce the policy in the trusted Python parent before either subprocess launch path. [C5, C9]
- Add command-line flags to cancel inherited preloads: repeatable --require options compose rather than replace earlier instances. [C5]
- Extend Git inventory to the referenced external helper: this does not define which external inputs are legitimate and still treats ambient startup configuration as authorization. Control the launch inputs instead. [C9]
- Treat NODE_PATH as an identical exploit: its documented CommonJS fallback applies when a module is not found elsewhere. It deserves exclusion from an undeclared import environment, but no working NODE_PATH substitution in this flow was established here. [C12]
- Rework build markers or browser timeouts first: the repository records separate marker-read and response-wait failures, but those do not explain execution of an external startup module. [C4, C13]
- Require a container, reinstall dependencies or defend against arbitrary concurrent host compromise: these exceed the demonstrated defect. First enforce a bounded launch contract under the existing trusted installation, and state its limits. [C9, C10]

## Experiment

Proposed checks only; none were executed in this research. (1) In a disposable fixture, place a harmless helper outside all inventoried roots. Have it write a unique startup marker without reading secrets; provide a second variant that exits distinctly. Use an absolute .cjs path with spaces to test quoting. (2) Establish a positive control with the trusted installed Node executable and inherited NODE_OPTIONS: the helper must run, otherwise the reproduction is inconclusive. (3) Before repair, run the actual registered command against clean application sources with the marker-only helper. Check whether observations and a receipt complete despite the external startup marker; classify that receipt as an invalid negative control. (4) Implement one explicit environment policy before child creation, shared by command() and start(). Derive permitted OS/tool settings from the approved environment, add named verification and scratch settings explicitly, and exclude inherited runtime hooks and import-path overrides. Preserve Windows SystemRoot and necessary temporary-directory settings; treat executable selection as part of the trusted toolchain. (5) Exercise both real subprocess launch paths with harmless Node fixtures. Verify that the reviewed entry executes and the external helper never does. Cover --require and, where supported by the installed Node version, --import; inspect every production launch to ensure no stage bypasses the policy. An unrelated injected variable should also fail to propagate, distinguishing an allowlist from another one-key blacklist. (6) After committing, let the server run the complete registered flow and affected regressions. Require all six assertions, clean startup markers, correct commit identity and normal cleanup. A failure must emit no passing local-evidence block. [C9, C11]

## Result

Draft implementation observations, 2026-11-14, against pre-repair commit `a068801792a62dfacbea5a9d41aea3f9aabadbc3`: the trusted installed Node executable was `C:/Program Files/nodejs/node.exe`, version `v24.18.0`. Four positive controls exercised both proposed preload mechanisms with an absolute path containing spaces: marker controls continued to their entry; exit controls returned 73 before it. The actual registered command then completed with seven external startup markers and all six assertions reported as passed. Its receipt is an invalid negative control, not acceptance evidence, and was not submitted for host receipt judgment. The agent-owned experiment record is `C:/Users/dasdk/AppData/Local/Temp/dialogue-node-inputs-20261114/experiment-result.json`.

After preserving the original environment behavior in the extracted launch owner, the focused denial checks returned `24 failed, 3 passed`; all eight real launch-path cases demonstrated the reported gap. After the policy repair, `test_runtime_launches_exclude_undeclared_startup_inputs` passed all eight cases and `test_runtime_environment_excludes_every_undeclared_variable` passed all nineteen cases. Path/fixture override, failed-command diagnostics, failed-start log cleanup and active-child cleanup checks also passed. The affected-file command returned `99 passed in 93.68s (0:01:33)`; Ruff returned `All checks passed!`. These checks cover fix source commit `eaeef93ab7a43a62c956278f136ea9566512af16`, which committed this draft together with the implementation. These are bounded implementation observations. The research remains a draft, and the complete post-commit registered flow and final verification remain server-owned and pending.

## Unresolved limits

The original research was source inspection and web research only; the later implementation experiments are separated in Result above. Historical repairs were reconstructed from the supplied review chronology and repository implementation notes, not independent checkouts of every old commit. Node and optional preload support were measured in those experiments, but dependency integrity was not established. Environment allowlisting does not eliminate concurrent filesystem races or protect against a compromised OS/toolchain. The research interpretation remains a draft, and independent current-commit runtime acceptance remains pending. [C10, C11]

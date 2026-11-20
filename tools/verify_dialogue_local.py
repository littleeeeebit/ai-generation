"""Registered, credential-free editor flow; provider replies are deterministic test fixtures."""

# The interpreter boundary must be checked before any path-resolved imports.
import sys

if __name__ == "__main__" and not sys.flags.isolated:
    raise SystemExit("Isolated startup required: run this verifier with python -I")

import argparse
import importlib.util
import io
import json
import os
import runpy
import shlex
import socket
import stat
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parents[1]
FLOW = "comic-dialogue-editor"
MODEL = "gemini-3.5-flash-lite"
NODE = Path("C:/Program Files/nodejs/node.exe" if os.name == "nt" else "/usr/bin/node")
GIT = Path("C:/Program Files/Git/cmd/git.exe" if os.name == "nt" else "/usr/bin/git")
GIT_COMMAND = (str(GIT), "--no-replace-objects", "-c", "core.autocrlf=true" if os.name == "nt" else "core.autocrlf=false",
               "-c", "core.fsmonitor=false")
PINNED_DIRS = (*tuple(f"assets/comic/{name}/" for name in ("fonts", "layouts", "choice", "pose")),
               "assets/panorama/world-fixtures/")
PLATFORM_ENV = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR",
                "USERPROFILE", "LOCALAPPDATA", "APPDATA", "HOME", "HOMEDRIVE", "HOMEPATH", "OS",
                "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "LANG", "LC_ALL"}
VERIFICATION_ENV = ("HEAD", "ENVIRONMENT", "SCOPE", "BROWSER", "ARTIFACTS")
PANORAMA_INPUTS = (".gitattributes", "backend", "tools", "frontend", "requirements.txt",
                   "assets/comic", "assets/panorama", "verification.json")


def tool_environment():
    # Only declared platform settings cross into tools; PATH is built from trusted installations.
    env = {name.upper(): value for name, value in os.environ.items() if name.upper() in PLATFORM_ENV}
    prefix = Path(sys.prefix)
    paths = [NODE.parent, GIT.parent, Path(sys.executable).parent, prefix / "Library/bin", prefix / "Scripts", prefix / "DLLs"]
    paths += [Path(env["SYSTEMROOT"]) / "System32", Path(env["SYSTEMROOT"])] if os.name == "nt" else [Path("/usr/bin"), Path("/bin")]
    env.update(PATH=os.pathsep.join(map(str, paths)), CONDA_PREFIX=str(prefix),
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return env


class Runtime:
    def __init__(self, root):
        self.root = root
        self.env = tool_environment()
        self.env.update({"WIKI_VERIFICATION_" + name: os.environ["WIKI_VERIFICATION_" + name] for name in VERIFICATION_ENV})
        self.env.update(STUDIO_DATA_DIR=str(root / "data"), STUDIO_ENV_FILE=str(root / "provider.env"), STUDIO_COMPILE="0",
                        STUDIO_GEMINI_MODEL=MODEL, DIALOGUE_VERIFICATION_RESULTS=str(root),
                        VITE_API_URL="http://127.0.0.1:10765")  # the built frontend calls the flow's own backend
        self.processes, self.logs = [], []
        self.command_count = 0
        self.kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}

    def command(self, args, cwd=REPO, timeout=180):
        self.command_count += 1
        result = subprocess.run(args, cwd=cwd, env=self.env, check=False, capture_output=True, text=True,
                                encoding="utf-8", timeout=timeout, **self.kwargs)
        (self.root / f"command-{self.command_count}.txt").write_text(result.stdout + result.stderr, encoding="utf-8")
        if result.returncode:
            raise RuntimeError(f"Command failed ({result.returncode}): {args}; {result.stderr[-3000:]}")
        return result

    def start(self, args, name, cwd=REPO):
        log = (self.root / name).open("w", encoding="utf-8")
        self.logs.append(log)
        child = subprocess.Popen(args, cwd=cwd, env=self.env, stdout=log, stderr=subprocess.STDOUT, **self.kwargs)
        self.processes.append(child)
        return child

    def close(self):
        try:
            for child in reversed(self.processes):
                if child.poll() is None:
                    child.terminate()
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
        finally:
            for log in self.logs:
                log.close()


def git_output(*args, input=None):
    return subprocess.check_output([*GIT_COMMAND, *args], cwd=REPO, env=tool_environment(), input=input,
                                   stderr=subprocess.PIPE, timeout=30)


def scoped_entries(output, index=False):
    entries = {}
    for record in output.split(b"\0"):
        if not record:
            continue
        metadata, encoded = record.split(b"\t", 1)
        relative = encoded.decode("utf-8")
        if relative.startswith(".wiki/"):
            continue
        path = Path(relative)
        assert not path.is_absolute() and not path.drive and ".." not in path.parts and "\\" not in relative, "Unsupported tracked path"
        if index:
            mode, oid, stage = metadata.split()
            assert stage == b"0", "Runtime inputs differ from the reviewed commit: unmerged index"
        else:
            mode, kind, oid = metadata.split()
            assert kind == b"blob", "Runtime inputs differ from the reviewed commit: unsupported entry"
        assert mode in (b"100644", b"100755"), "Runtime inputs differ from the reviewed commit: unsupported file type"
        assert relative not in entries, "Runtime inputs differ from the reviewed commit: duplicate entry"
        entries[relative] = (mode, oid)
    return entries


def worktree_bytes(relative):
    file = REPO / relative
    try:
        assert file.resolve() == file and stat.S_ISREG(file.lstat().st_mode), "Runtime inputs differ from the reviewed commit: unsupported file type"
        return file.read_bytes()
    except OSError as exc:
        raise AssertionError("Runtime inputs differ from the reviewed commit: unreadable file") from exc


def checkout_matches(actual, expected, relative):
    if actual == expected:
        return True
    if os.name != "nt" or relative.startswith(PINNED_DIRS) or b"\0" in expected or b"\r" in expected:
        return False
    try:
        expected.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return actual.replace(b"\r\n", b"\n") == expected


def assert_reviewed_tree(head, paths=()):
    assert git_output("rev-parse", "HEAD").decode("ascii").strip() == head, "Requested commit differs from the checkout"
    attributes = Path(git_output("rev-parse", "--git-path", "info/attributes").decode("utf-8").strip())
    attributes = attributes if attributes.is_absolute() else REPO / attributes
    assert not attributes.exists() and not attributes.is_symlink(), "Unsupported checkout conversion policy"
    filters = subprocess.run([*GIT_COMMAND, "config", "--local", "--get-regexp", r"^(filter\.|core\.attributesfile$)"],
                             cwd=REPO, env=tool_environment(), check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
    assert filters.returncode == 1, "Unsupported checkout conversion policy"
    # HEAD defines the inputs; the index only enforces the separate no-staged-changes contract.
    selection = ("--", *paths) if paths else ()
    tree = scoped_entries(git_output("ls-tree", "-r", "-z", "--full-tree", head, *selection))
    assert scoped_entries(git_output("ls-files", "--stage", "-z", *selection), index=True) == tree, "Runtime inputs differ from the reviewed commit: staged changes"
    with io.BytesIO(git_output("cat-file", "--batch", input=b"".join(oid + b"\n" for _, oid in tree.values()))) as blobs:
        for relative, (_, oid) in tree.items():
            header = blobs.readline().split()
            assert len(header) == 3 and header[:2] == [oid, b"blob"], "Invalid committed blob response"
            size = int(header[2])
            expected = blobs.read(size)
            assert len(expected) == size and blobs.read(1) == b"\n", "Invalid committed blob response"
            if Path(relative).name == ".gitattributes":
                rules = [tuple(line.split()) for line in expected.decode("utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")]
                assert relative == ".gitattributes" and all(rule in {(prefix + "*", "-text") for prefix in PINNED_DIRS} for rule in rules), "Unsupported checkout conversion policy"
            assert checkout_matches(worktree_bytes(relative), expected, relative), "Runtime inputs differ from the reviewed commit"
        assert blobs.read(1) == b"", "Unexpected committed blob response"
    generated = {"__pycache__", ".ruff_cache", ".pytest_cache"}
    installed = {"frontend/node_modules", "frontend/dist", "frontend/src-tauri/target", "frontend/src-tauri/gen"}

    def unreadable_directory(exc):
        raise AssertionError("Untracked runtime inputs cannot be inventoried") from exc

    source_dirs = ("backend", "tools", "frontend", "assets")
    for name in paths or source_dirs:
        if name.split("/")[0] not in source_dirs:
            continue
        root = REPO / name
        if not root.exists() and not root.is_symlink():
            continue
        assert root.resolve() == root and root.is_dir(), "Untracked runtime inputs are absent from the reviewed commit"
        for directory, dirs, files in os.walk(root, followlinks=False, onerror=unreadable_directory):
            base = Path(directory)
            dirs[:] = [name for name in dirs if name not in generated and not name.endswith(".egg-info")
                       and (base / name).relative_to(REPO).as_posix() not in installed]
            assert all((base / name).resolve() == base / name for name in dirs), "Untracked runtime inputs are absent from the reviewed commit"
            assert all((base / name).relative_to(REPO).as_posix() in tree for name in files), "Untracked runtime inputs are absent from the reviewed commit"


def emit_receipt(root, receipt, paths=()):
    if paths:
        assert_reviewed_tree(receipt["head"], paths)
    else:
        assert_reviewed_tree(receipt["head"])
    (root / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print("```local-evidence\n" + json.dumps(receipt) + "\n```")


def cases():
    corpus = json.loads((REPO / "backend/tests/fixtures/dialogue_roles.json").read_text(encoding="utf-8"))
    selected = [next(c for c in corpus if c["id"] == key) for key in (
        "contextual_offer_ellipsis", "contextual_request_ellipsis", "ability_particle", "progressive_past")]
    rows = [{"source": c["source"], "candidate": c["expected"], "final": c["expected"]} for c in selected]
    rows.append({"source": "나는 아이를 학교 앞까지 데려다줄게.",
                 "candidate": "나는 아이 학교 앞까지 데려다줄게.", "final": "나는 아이를 학교 앞까지 데려다줄게."})
    return rows


def serve(root):
    assert_reviewed_tree(os.environ["WIKI_VERIFICATION_HEAD"])
    assert sys.pycache_prefix == str(root / "pycache"), "Backend bytecode cache must be isolated"
    sys.path.insert(0, str(REPO / "backend"))
    if FLOW == "comic-boundary-editor":
        return boundary_helper().serve(root)
    if FLOW == 'comic-clothing-editor':
        assert Path(os.environ['STUDIO_DATA_DIR']).resolve() == root / 'data'
        assert Path(os.environ['STUDIO_ENV_FILE']).resolve() == root / 'provider.env'
        from studio.engine import llm
        from studio.jobs.queue import JobQueue
        def forbidden(*args, **kwargs):
            raise AssertionError('The clothing data-contract flow permits no provider or generation jobs')
        llm.Expander._hosted = forbidden
        llm.Expander.generate_structured = forbidden
        JobQueue.submit = forbidden
        sys.argv = ['studio.server', '--port', '10765']
        return runpy.run_module('studio.server', run_name='__main__')
    from studio.comic import script
    from studio.engine import llm

    assert Path(script.__file__).resolve() == REPO / "backend/studio/comic/script.py", "Backend imports must come from the reviewed checkout"
    assert Path(llm.__file__).resolve() == REPO / "backend/studio/engine/llm.py", "Backend imports must come from the reviewed checkout"
    assert Path(os.environ["STUDIO_DATA_DIR"]).resolve() == root / "data"
    assert Path(os.environ["STUDIO_ENV_FILE"]).resolve() == root / "provider.env"
    rows, records = cases(), []
    prose = ("Two friends stand outside a small shop, with the girl on the right and the boy on the left. "
             "Their hands and the bags they carry are visible against the plain wall. "
             "Soft afternoon light falls on the pavement and the shop doorway behind them. "
             "The camera keeps their ordinary proportions clear and leaves space above their heads. "
             "Their expressions and gestures make the direction of the help understandable within the scene. "
             "The wide doorway and the clean pavement keep the background easy to recognize. "
             "Both friends remain fully inside their panel borders.")

    class FixtureReplies(llm.Expander):
        def _hosted(self, *args, **kwargs):
            raise AssertionError("External provider access is disabled in this registered flow")

        def generate_structured(self, messages, provider, model, schema, context=None):
            assert (provider, model) == ("gemini", MODEL)
            if schema is script.PanelsDraft:
                assert messages[0]["content"].startswith(script.KOREAN_DIALOGUE)
                answer = {"scenes": [{"key": "s1", "setting": "A small shop doorway and a clear pavement in afternoon light.",
                                      "staging": ["c1", "c2"]}], "extras": [], "panels": [
                    {"key": f"p{i + 1}", "page": 1, "scene": "s1", "cast": ["c1", "c2"],
                     "outfits": {"c1": "green jacket", "c2": "blue hoodie"},
                     "shot": ["wide", "bust", "cowboy", "bust", "wide"][i], "angle": "eye_level",
                     "prose": prose, "emphasis": .9 if i == 4 else .4,
                     "lines": [{"speaker": "c1", "emotion": "normal", "text": row["source"]}]}
                    for i, row in enumerate(rows)]}
            else:
                assert schema is script.SpokenDraft, "Unexpected extra model call"
                answer = {"lines": [{"key": f"L{i + 1}", "source_text": row["source"], "text": row["candidate"]}
                                    for i, row in enumerate(rows)]}
            records.append({"schema": schema.__name__, "answer": answer, "offline_fixture": True})
            (root / "serve-calls.json").write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
            return schema.model_validate(answer), {"provider": provider, "model": model, "seconds": 0, "offline_fixture": True}

    llm.Expander = FixtureReplies
    sys.argv = ["studio.server", "--port", "10765"]
    runpy.run_module("studio.server", run_name="__main__")


def ready(url, child, timeout):
    deadline = time.monotonic() + timeout
    with httpx.Client(trust_env=False, timeout=1) as client:
        while time.monotonic() < deadline:
            assert child.poll() is None, f"Owned server exited ({child.returncode}): {url}"
            try:
                if client.get(url).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(.2)
    raise RuntimeError(f"Owned server did not become ready within {timeout}s: {url}")


def committed_bootstrap():
    # The backend reuses the inline entry from the already measured manifest.
    flow = next(f for f in json.loads((REPO / "verification.json").read_text(encoding="utf-8"))["flows"] if f["id"] == FLOW)
    args = shlex.split(flow["command"].split(" python ", 1)[1])
    assert len(args) == 3 and args[:2] == ["-I", "-c"], "Committed isolated bootstrap required"
    return args[2]


def boundary_helper():
    assert_reviewed_tree(os.environ["WIKI_VERIFICATION_HEAD"])
    spec = importlib.util.spec_from_file_location("boundary_verification", REPO / "tools/verify_comic_boundaries.py")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


def run_flow():
    head = git_output("rev-parse", "HEAD").decode("ascii").strip()
    identity = {"head": head, "flow": FLOW,
                "environment_id": os.environ["WIKI_VERIFICATION_ENVIRONMENT"],
                "test_scope": os.environ["WIKI_VERIFICATION_SCOPE"],
                "browser_tool": os.environ["WIKI_VERIFICATION_BROWSER"]}
    assert head == os.environ["WIKI_VERIFICATION_HEAD"], "Requested commit differs from the checkout"
    assert identity["browser_tool"] == "playwright-chromium", "Registered browser tool must be playwright-chromium"
    artifact = Path(os.environ["WIKI_VERIFICATION_ARTIFACTS"])
    assert artifact.is_absolute(), "Artifacts must be absolute"
    artifact = artifact.resolve()
    assert not artifact.is_relative_to(REPO), "Artifacts must be outside the checkout"
    assert_reviewed_tree(head)
    sys.path.insert(0, str(REPO / "backend"))
    package = importlib.util.find_spec("studio")
    assert package and Path(package.origin).resolve() == REPO / "backend/studio/__init__.py", "Backend imports must come from the reviewed checkout"
    artifact.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="comic-dialogue-", dir=artifact))
    sys.pycache_prefix = str(root / "pycache")
    from studio import settings
    from studio.comic import script

    assert Path(settings.__file__).resolve() == REPO / "backend/studio/settings.py", "Backend imports must come from the reviewed checkout"
    assert Path(script.__file__).resolve() == REPO / "backend/studio/comic/script.py", "Backend imports must come from the reviewed checkout"
    (root / "data/models").mkdir(parents=True)
    (root / "provider.env").write_text("GEMINI_API_KEY=offline-verification-placeholder\n", encoding="utf-8")
    runtime, stages = Runtime(root), []
    node = str(NODE)

    try:
        for port in (10765, 5173):
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))  # refuse occupied ports; never stop another process
        runtime.command([node, "node_modules/typescript/bin/tsc", "-b"], REPO / "frontend")
        dist = root / "dist"
        runtime.command([node, "node_modules/vite/bin/vite.js", "build", "--outDir", str(dist)], REPO / "frontend")
        assert_reviewed_tree(head)
        index = dist / "index.html"
        index.write_text(index.read_text(encoding="utf-8").replace("</head>",
                         f'<meta name="verification-head" content="{head}"></head>'), encoding="utf-8")
        backend = runtime.start([sys.executable, "-I", "-X", f"pycache_prefix={root / 'pycache'}",
                         "-c", committed_bootstrap(), "--serve", str(root)], "backend.txt")
        # Fresh isolated bytecode compilation took 147s on the supported Windows installation.
        ready("http://127.0.0.1:10765/pipelines", backend, timeout=180)
        vite = runtime.start([node, "node_modules/vite/bin/vite.js", str(dist), "--host", "localhost",
                      "--port", "5173", "--strictPort"], "vite.txt", REPO / "frontend")
        ready("http://localhost:5173", vite, timeout=45)
        if FLOW == 'comic-clothing-editor':
            runtime.command([node, 'node_modules/openapi-typescript/bin/cli.js', 'http://127.0.0.1:10765/openapi.json',
                             '-o', 'src/api/schema.d.ts'], REPO / 'frontend')
            assert_reviewed_tree(head)
            runtime.command([node, 'tools/verify_comic_clothing.mjs'])
            stages = [json.loads((root / 'browser-clothing.json').read_text(encoding='utf-8'))]
            from PIL import Image
            with Image.open(root / 'wardrobe.png') as image:
                assert image.size == (1702, 2400)
            actuals = stages[0]['observations']
            actuals['versioned-export'] += f'; downloaded PNG is 1702 by 2400; sha256 {stages[0]["export_sha256"]}'
            actuals['served-build'] = (f'Frontend and backend from {head}; Python {sys.version.split()[0]}; '
                f'Chromium {stages[0]["browser_version"]}; synthetic imported art; no browser/HTTP errors')
        elif FLOW == "comic-boundary-editor":
            runtime.command([node, "tools/verify_comic_boundaries.mjs"])
            stages = [json.loads((root / "browser-boundaries.json").read_text(encoding="utf-8"))]
            actuals = boundary_helper().check(root)
        else:
            browser = [node, "tools/verify_dialogue_roles.mjs"]
            runtime.command([*browser, "seed"])
            for action in ("generate", "accept"):
                runtime.command([*browser, action])
                stages.append(json.loads((root / f"browser-{action}.json").read_text(encoding="utf-8")))
            ep = json.loads((root / "episode-reopened.json").read_text(encoding="utf-8"))
            lines = [p["lines"][0] for p in ep["script"]["panels"]["panels"]]
            assert [line["text"] for line in lines] == [row["final"] for row in cases()]
            assert all(line["speaker_ref"] == "lead:1" and line["emotion"] == "normal" for line in lines)
            assert all(script.punctuation(line["text"]) == script.punctuation(row["source"])
                       and len(line["text"]) <= ep["settings"]["max_chars"] for line, row in zip(lines, cases(), strict=True))
            calls = ep["script"]["panels_run"]["usage"]["calls"]
            assert calls[-1]["rewritten"] == 4 and calls[-1]["retained"] == [{"key": "L5", "reason": "surface"}]
            assert len(calls) == 2 and all(c["offline_fixture"] for c in calls)
            assert_reviewed_tree(head)
            helper_spec = importlib.util.spec_from_file_location("dialogue_artwork", REPO / "tools/verify_dialogue_roles.py")
            helper = importlib.util.module_from_spec(helper_spec)
            helper_spec.loader.exec_module(helper)
            helper.RESULTS = root
            helper.artwork()
            runtime.command([*browser, "export"])
            stages.append(json.loads((root / "browser-export.json").read_text(encoding="utf-8")))
            actuals = {"rewrite-rules": "Four safe reductions stored; the fifth candidate retained its original recipient boundary",
                       "identity-and-limits": "All five speakers, line positions, punctuation and 40-character limits matched",
                       "saved-readback": "Accept, reload and reopen preserved the validated script and page lines",
                       "lettered-export": "PNG export was current and canonical SVG text matched all five saved lines",
                       "served-build": f"Three browser stages loaded build {head}; backend imports used the same reviewed checkout; no page or HTTP errors"}
        assert all(stage["buildHead"] == head and not stage["errors"] for stage in stages)
        actuals.setdefault("served-build", f"Browser loaded build {head}; no page or HTTP errors")
    finally:
        runtime.close()
    assert runtime.processes and all(child.poll() is not None for child in runtime.processes)
    actuals["isolated-cleanup"] = "Disposable scratch store used; both owned server processes exited and their handles closed"
    flow = next(f for f in json.loads((REPO / "verification.json").read_text(encoding="utf-8"))["flows"] if f["id"] == FLOW)
    assert set(actuals) == {a["id"] for a in flow["assertions"]}
    receipt = {**identity, "build_head": stages[0]["buildHead"],
               "observations": [{**a, "actual": actuals[a["id"]], "pass": True} for a in flow["assertions"]],
               "requests": [request for stage in stages for request in stage["requests"]],
               "actions": [{"action": " / ".join(stage["clicks"]), "expected": actuals[key], "actual": actuals[key]}
                           for stage, key in zip(stages, ('preview-save',) if FLOW == 'comic-clothing-editor' else ("requested-boundaries",) if FLOW == "comic-boundary-editor" else
                                                 ("rewrite-rules", "saved-readback", "lettered-export"), strict=True)]}
    emit_receipt(root, receipt)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", type=Path)
    parser.add_argument("--boundaries", action="store_true")
    parser.add_argument('--clothing', action='store_true')
    parser.add_argument('--panorama', choices=('browser', 'desktop'))
    parser.add_argument('--world', choices=('browser', 'desktop'))
    parser.add_argument('--timeline', choices=('browser', 'desktop'))
    args = parser.parse_args()
    if args.world or args.timeline:
        paths = (*PANORAMA_INPUTS, "docs/lab")
        assert_reviewed_tree(os.environ["WIKI_VERIFICATION_HEAD"], paths)
        sys.path.insert(0, str(REPO / "tools"))
        if args.timeline:
            from verify_timeline_host import run
        else:
            from verify_world_host import run
        run(sys.modules[__name__], args.timeline or args.world, paths)
        sys.exit(0)
    if args.panorama:
        assert_reviewed_tree(os.environ["WIKI_VERIFICATION_HEAD"], PANORAMA_INPUTS)
        helper = runpy.run_path(str(REPO / "tools/verify_panorama_local.py"))
        helper["run"](sys.modules[__name__], args.panorama)
        sys.exit(0)
    if args.boundaries:
        FLOW = "comic-boundary-editor"
    if args.clothing:
        FLOW = 'comic-clothing-editor'
    if args.serve:
        serve(args.serve.resolve())
    else:
        run_flow()

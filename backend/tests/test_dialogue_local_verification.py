"""The registered dialogue fixture and its checkout/data isolation boundaries."""

import importlib.util
import json
import os
import shlex
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from studio.comic import dialogue

spec = importlib.util.spec_from_file_location("dialogue_local", Path(__file__).parents[2] / "tools/verify_dialogue_local.py")
local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(local)


def identity(monkeypatch):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=local.REPO, text=True).strip()
    for name, value in {"HEAD": head, "ENVIRONMENT": "isolated-test", "SCOPE": "synthetic-dialogue",
                        "BROWSER": "playwright-chromium"}.items():
        monkeypatch.setenv("WIKI_VERIFICATION_" + name, value)
    return head


def test_registered_fixture_exercises_safe_reductions_and_recipient_retention():
    rows = local.cases()
    sources = {str(i): row["source"] for i, row in enumerate(rows)}
    candidates = {str(i): row["candidate"] for i, row in enumerate(rows)}
    context = {str(i): {"speaker": "lead:1", "cast": ["lead:1", "lead:2"], "emotion": "normal"} for i in range(len(rows))}
    allowed = dialogue.surface_edits(sources, candidates, context)
    assert [row["candidate"] if str(i) in allowed else row["source"] for i, row in enumerate(rows)] == [r["final"] for r in rows]
    assert len(allowed) == 4 and "4" not in allowed
    manifest = json.loads((local.REPO / "verification.json").read_text(encoding="utf-8"))
    flow = next(f for f in manifest["flows"] if f["id"] == local.FLOW)
    assert flow["kind"] == "browser" and len(flow["assertions"]) == 6
    assert all((local.REPO / p).is_file() for p in manifest["contracts"])


def test_a_different_requested_commit_stops_before_creating_an_attempt(monkeypatch, tmp_path):
    identity(monkeypatch)
    monkeypatch.setenv("WIKI_VERIFICATION_HEAD", "0" * 40)
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    with pytest.raises(AssertionError, match="Requested commit"):
        local.run_flow()
    assert not artifact.exists()


def test_a_different_browser_tool_cannot_be_claimed_by_the_receipt(monkeypatch, tmp_path):
    identity(monkeypatch)
    monkeypatch.setenv("WIKI_VERIFICATION_BROWSER", "unconfigured-browser")
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    with pytest.raises(AssertionError, match="Registered browser tool"):
        local.run_flow()
    assert not artifact.exists()


@pytest.mark.parametrize("artifact", ["relative-attempt", str(local.REPO)], ids=["relative", "checkout"])
def test_artifacts_cannot_be_relative_or_inside_the_checkout(monkeypatch, artifact):
    identity(monkeypatch)
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", artifact)
    with pytest.raises(AssertionError, match="Artifacts must be"):
        local.run_flow()


@pytest.fixture
def reviewed_repo(tmp_path, monkeypatch):
    repo = tmp_path / "checkout"
    repo.mkdir()
    files = ["backend/runtime.py", "frontend/src/view.ts", "tools/fixture.py",
             "backend/tests/fixtures/case.json", "verification.json", "requirements.txt",
             "docs/verification/contract.md", ".wiki/graph.json"]
    for name in files:
        file = repo / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("fixture\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "Fixture"], cwd=repo, check=True)
    monkeypatch.setattr(local, "REPO", repo)
    head = identity(monkeypatch)
    return repo, head


@pytest.mark.parametrize("name", ["backend/runtime.py", "frontend/src/view.ts", "tools/fixture.py",
                                  "backend/tests/fixtures/case.json", "verification.json", "requirements.txt",
                                  "docs/verification/contract.md"])
@pytest.mark.parametrize("change", ["working-tree", "staged", "deleted"])
def test_dirty_tracked_inputs_cannot_start_or_certify_a_run(reviewed_repo, monkeypatch, tmp_path, capsys, name, change):
    """Every tracked executable/contract input must match the requested commit at both boundaries."""
    repo, head = reviewed_repo
    file = repo / name
    if change == "deleted":
        file.unlink()
    else:
        file.write_text("changed fixture\n", encoding="utf-8")
        if change == "staged":
            subprocess.run(["git", "add", name], cwd=repo, check=True)
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    monkeypatch.setattr(local.tempfile, "mkdtemp", lambda **kw: pytest.fail("No runtime resources may be prepared"))
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.run_flow()
    assert not artifact.exists()
    with pytest.raises(AssertionError, match="Runtime inputs differ"):
        local.emit_receipt(tmp_path, {"head": head})
    assert not (tmp_path / "receipt.json").exists()
    assert "```local-evidence" not in capsys.readouterr().out


@pytest.mark.parametrize("name", ["backend/dependency.py", "backend/dependency/__init__.py",
                                  "backend/dependency.pyc", "backend/dependency.pyd", "backend/studio/plugin.py",
                                  "tools/dependency.py", "frontend/src/dependency.ts",
                                  "frontend/vite.config.local.ts", "assets/comic/fonts/local.json"])
@pytest.mark.parametrize("ignored", [False, True], ids=["untracked", "ignored"])
def test_untracked_runtime_inputs_cannot_start_or_certify_a_run(reviewed_repo, monkeypatch, tmp_path, capsys, name, ignored):
    """Runtime source and data must belong to the commit, regardless of Git ignore rules."""
    repo, head = reviewed_repo
    file = repo / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("unreviewed fixture\n", encoding="utf-8")
    if ignored:
        with (repo / ".git/info/exclude").open("a", encoding="utf-8") as excludes:
            excludes.write("\n/" + name + "\n")
    assert subprocess.run(["git", "check-ignore", "-q", name], cwd=repo, check=False).returncode == (0 if ignored else 1)
    assert subprocess.run(["git", "diff", "--quiet", head], cwd=repo, check=False).returncode == 0
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    monkeypatch.setattr(local.tempfile, "mkdtemp", lambda **kw: pytest.fail("No runtime resources may be prepared"))
    with pytest.raises(AssertionError, match="Untracked runtime inputs"):
        local.assert_reviewed_tree(head)
    with pytest.raises(AssertionError, match="Untracked runtime inputs"):
        local.run_flow()
    with pytest.raises(AssertionError, match="Untracked runtime inputs"):
        local.serve(tmp_path)
    assert not artifact.exists()
    with pytest.raises(AssertionError, match="Untracked runtime inputs"):
        local.emit_receipt(tmp_path, {"head": head})
    assert not (tmp_path / "receipt.json").exists()
    assert "```local-evidence" not in capsys.readouterr().out


def test_generated_outputs_and_installed_dependencies_do_not_contaminate_source_inventory(reviewed_repo):
    repo, head = reviewed_repo
    for name in ["backend/__pycache__/runtime.cpython-312.pyc", "tools/__pycache__/fixture.cpython-312.pyc",
                 "backend/.ruff_cache/index", "backend/.pytest_cache/index", "backend/example.egg-info/PKG-INFO",
                 "frontend/node_modules/example/index.js", "frontend/dist/index.html",
                 "frontend/src-tauri/target/state", "frontend/src-tauri/gen/state"]:
        file = repo / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("generated fixture\n", encoding="utf-8")
    local.assert_reviewed_tree(head)


@pytest.mark.parametrize("prefix", [None, "outside/cache"], ids=["default-cache", "foreign-cache"])
def test_backend_child_refuses_a_cache_outside_its_attempt(reviewed_repo, monkeypatch, tmp_path, prefix):
    monkeypatch.setattr(local.sys, "pycache_prefix", prefix)
    with pytest.raises(AssertionError, match="Backend bytecode cache must be isolated"):
        local.serve(tmp_path)


def test_runtime_uses_a_fresh_external_bytecode_cache(monkeypatch, tmp_path):
    importlib.import_module("studio.comic.script")
    identity(monkeypatch)
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(tmp_path / "attempt"))
    monkeypatch.setattr(local, "assert_reviewed_tree", lambda head: None)
    monkeypatch.setattr(local.sys, "path", list(local.sys.path))
    monkeypatch.setattr(local.sys, "pycache_prefix", None)
    monkeypatch.setattr(local.socket, "socket", lambda: nullcontext(SimpleNamespace(bind=lambda address: None)))
    run = local.subprocess.run

    def inspect_cache(args, **kwargs):
        if args[0] == str(local.GIT):
            return run(args, **kwargs)
        cache = Path(local.sys.pycache_prefix)
        assert cache.parent.parent == tmp_path / "attempt"
        assert not cache.is_relative_to(local.REPO)
        assert "PYTHONPYCACHEPREFIX" not in kwargs["env"]
        assert "PYTHONPATH" not in kwargs["env"]
        raise RuntimeError("Cache boundary inspected before runtime commands")

    monkeypatch.setattr(local.subprocess, "run", inspect_cache)
    with pytest.raises(RuntimeError, match="Cache boundary inspected"):
        local.run_flow()


def test_clean_runtime_can_emit_evidence_with_unrelated_wiki_metadata(reviewed_repo, tmp_path, capsys):
    repo, head = reviewed_repo
    (repo / ".wiki/graph.json").write_text("local metadata\n", encoding="utf-8")
    (repo / ".wiki/local.md").write_text("untracked local metadata\n", encoding="utf-8")
    local.assert_reviewed_tree(head)
    local.emit_receipt(tmp_path, {"head": head})
    assert json.loads((tmp_path / "receipt.json").read_text(encoding="utf-8"))["head"] == head
    assert "```local-evidence" in capsys.readouterr().out


def test_reviewed_tree_uses_declared_newline_rules_without_global_configuration(reviewed_repo, tmp_path, monkeypatch):
    repo, head = reviewed_repo
    config = tmp_path / "startup.rc"
    config.write_text("[core]\n\tautocrlf = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    file = repo / "backend/runtime.py"
    stamp = file.stat().st_mtime + 2
    os.utime(file, (stamp, stamp))
    local.assert_reviewed_tree(head)


def test_a_changed_head_cannot_certify_an_earlier_run(reviewed_repo, tmp_path, capsys):
    repo, head = reviewed_repo
    local.assert_reviewed_tree(head)
    (repo / "backend/runtime.py").write_text("new committed fixture\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "Next fixture"], cwd=repo, check=True)
    with pytest.raises(AssertionError, match="Requested commit"):
        local.emit_receipt(tmp_path, {"head": head})
    assert not (tmp_path / "receipt.json").exists()
    assert "```local-evidence" not in capsys.readouterr().out


def test_backend_imports_from_another_checkout_cannot_start_a_run(reviewed_repo, monkeypatch, tmp_path):
    artifact = tmp_path / "attempt"
    monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(artifact))
    monkeypatch.setattr(local.sys, "path", list(local.sys.path))
    with pytest.raises(AssertionError, match="Backend imports must come from the reviewed checkout"):
        local.run_flow()
    assert not artifact.exists()


@pytest.mark.parametrize("module", ["subprocess", "argparse", "json", "pathlib", "httpx", "socket"])
@pytest.mark.parametrize("location", ["tools", "outside"], ids=["script-directory", "python-path"])
def test_registered_startup_denies_unreviewed_inputs_without_importing_shadow_modules(reviewed_repo, tmp_path, module, location):
    """A fresh registered process must measure the checkout without loading local checker replacements."""
    repo, _ = reviewed_repo
    runner = repo / "tools/verify_dialogue_local.py"
    runner.write_bytes(Path(local.__file__).read_bytes())
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "Verification fixture"], cwd=repo, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    outside = tmp_path / "outside"
    outside.mkdir()
    shadow = (runner.parent if location == "tools" else outside) / (module + ".py")
    shadow.write_text("raise RuntimeError('Unreviewed startup module was imported')\n", encoding="utf-8")
    (repo / "backend/dependency.py").write_text("unreviewed fixture\n", encoding="utf-8")
    manifest = json.loads((Path(local.__file__).parents[1] / "verification.json").read_text(encoding="utf-8"))
    flow = next(f for f in manifest["flows"] if f["id"] == local.FLOW)
    args = shlex.split(flow["command"].split(" python ", 1)[1])
    artifact = tmp_path / "attempt"
    env = {**os.environ, "WIKI_VERIFICATION_HEAD": head, "WIKI_VERIFICATION_ENVIRONMENT": "isolated-test",
           "WIKI_VERIFICATION_SCOPE": "synthetic-dialogue", "WIKI_VERIFICATION_BROWSER": "playwright-chromium",
           "WIKI_VERIFICATION_ARTIFACTS": str(artifact), "PYTHONPATH": str(outside)}
    result = subprocess.run([sys.executable, *args], cwd=repo, env=env, check=False,
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode != 0
    assert "Untracked runtime inputs" in result.stderr
    assert "Unreviewed startup module was imported" not in result.stderr
    assert "```local-evidence" not in result.stdout
    assert not artifact.exists()


@pytest.mark.parametrize("module", ["subprocess", "httpx"])
@pytest.mark.parametrize("child", [False, True], ids=["runner", "backend-child"])
def test_nonisolated_entry_refuses_before_path_resolved_imports(tmp_path, module, child):
    runner = tmp_path / "tools/check.py"
    runner.parent.mkdir()
    runner.write_bytes(Path(local.__file__).read_bytes())
    (runner.parent / (module + ".py")).write_text(
        "raise RuntimeError('Unreviewed startup module was imported')\n", encoding="utf-8")
    artifact = tmp_path / "attempt"
    args = ["--serve", str(artifact)] if child else []
    result = subprocess.run([sys.executable, str(runner), *args], cwd=tmp_path, check=False,
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode != 0
    assert "Isolated startup required" in result.stderr
    assert "Unreviewed startup module was imported" not in result.stderr
    assert "```local-evidence" not in result.stdout
    assert not artifact.exists()

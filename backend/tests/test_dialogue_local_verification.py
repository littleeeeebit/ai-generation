"""The registered dialogue fixture and its checkout/data isolation boundaries."""

import importlib.util
import json
import subprocess
from pathlib import Path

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


def test_clean_runtime_can_emit_evidence_with_unrelated_wiki_metadata(reviewed_repo, tmp_path, capsys):
    repo, head = reviewed_repo
    (repo / ".wiki/graph.json").write_text("local metadata\n", encoding="utf-8")
    (repo / ".wiki/local.md").write_text("untracked local metadata\n", encoding="utf-8")
    local.assert_reviewed_tree(head)
    local.emit_receipt(tmp_path, {"head": head})
    assert json.loads((tmp_path / "receipt.json").read_text(encoding="utf-8"))["head"] == head
    assert "```local-evidence" in capsys.readouterr().out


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

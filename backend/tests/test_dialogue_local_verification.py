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

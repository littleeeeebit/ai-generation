import json
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def packet(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    import verify_timeline_packet
    return verify_timeline_packet


@pytest.mark.parametrize("path,selected", [
    ("backend/studio/pipelines/panorama_crossview.py", True),
    ("backend/studio/engine/h3.py", True),
    ("backend/tests/test_panorama_timeline.py", True),
    ("frontend/src/PanoramaTimeline.tsx", True),
    ("tools/verify_panorama_timeline.mjs", True),
    ("docs/verification/evidence/panorama-timeline/browser.json", True),
    ("docs/knowledge/manga-craft.md", False),
])
def test_round_checks_timeline_packet_and_tests_for_affected_paths(packet, monkeypatch, path, selected):
    import verify_round

    calls = []
    def git(args, **kwargs):
        return (path + "\0").encode() if "--name-only" in args else b"reviewed"
    monkeypatch.setattr(subprocess, "check_output", git)
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: calls.append(args))
    monkeypatch.setattr(verify_round, "check_world", lambda head: None)
    monkeypatch.setattr(verify_round, "check_timeline", lambda head: calls.append(head), raising=False)
    verify_round.main()
    assert ("reviewed" in calls) is selected
    assert any(isinstance(args, list) and set(packet.TESTS).issubset(args) for args in calls) is selected


@pytest.mark.parametrize("change", ["runtime", "evidence"])
def test_receipt_reuse_requires_equivalent_execution_inputs(packet, tmp_path, monkeypatch, change):
    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args], cwd=tmp_path)
    git("init", "-q")
    paths = [tmp_path / "backend/studio/server.py", tmp_path / packet.PACKET / "browser.json"]
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("original", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "measured")
    measured = git("rev-parse", "HEAD").decode().strip()
    paths[int(change == "evidence")].write_text("updated", encoding="utf-8")
    git("commit", "-qam", "candidate")
    monkeypatch.setattr(packet, "REPO", tmp_path)
    if change == "runtime":
        with pytest.raises(subprocess.CalledProcessError):
            packet.equivalent(measured, "HEAD")
    else:
        packet.equivalent(measured, "HEAD")


@pytest.mark.parametrize("change", ["source_head", "served_bundle", "native", "environment", "request",
                                    "assertion", "projection", "audio", "lineage"])
def test_host_receipt_requires_observed_build_requests_and_outputs(packet, change):
    root = packet.REPO / packet.PACKET
    lab = json.loads((root / "lab.json").read_bytes())
    path, = [p for p in lab["browser_evidence"] if "/desktop/" in p]
    receipt = json.loads((root / path).read_bytes())
    flow = next(f for f in json.loads((packet.REPO / "verification.json").read_bytes())["flows"] if f["id"] == receipt["flow"])
    packet.verify_host(receipt, flow)
    stage = receipt["measurements"]["crossview"]
    if change == "source_head":
        receipt["head"] = "0" * 40
    elif change == "served_bundle":
        stage["build"]["bundle"] = "0" * 64
    elif change == "native":
        receipt["identity"]["native_sha256"] = None
    elif change == "environment":
        stage["environment_id"] = ""
    elif change == "request":
        receipt["requests"].clear()
    elif change == "assertion":
        receipt["observations"].pop()
    elif change == "projection":
        receipt["measurements"]["editor"]["outputs"][0]["projection"] = 180
    elif change == "audio":
        stage["output"]["streams"] = [s for s in stage["output"]["streams"] if s["codec_type"] != "audio"]
    else:
        stage["output"]["parents"].reverse()
    if change != "assertion":
        for o in receipt["observations"]:
            o["actual"] = json.dumps(receipt["measurements"][o["id"]])
    with pytest.raises((AssertionError, KeyError, TypeError)):
        packet.verify_host(receipt, flow)

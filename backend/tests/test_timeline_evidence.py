import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

import pytest


@pytest.mark.parametrize("path", [
    "docs/verification/evidence/panorama-timeline/browser/receipt.json",
    "docs/verification/evidence/panorama-timeline/desktop/receipt.json",
    "docs/verification/evidence/panorama-timeline/sample.mp4",
    "docs/verification/evidence/panorama-timeline/comparison.jpg",
    "docs/verification/evidence/panorama-timeline/lab.json",
    "docs/lab/results/panorama-women-walking-20261120.json",
    "docs/lab/results/panorama-timeline-sample.json",
    "artifacts/review/results/panorama-timeline/sample/packet.zip",
])
def test_timeline_run_outputs_are_ignored_and_refused_in_candidate_trees(packet, tmp_path, monkeypatch, path):
    repo = packet.REPO
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.write_bytes(b"sample")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "--", path], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "sample"], cwd=tmp_path, check=True)
    monkeypatch.setattr(packet, "REPO", tmp_path)
    with pytest.raises(ValueError, match="run output is tracked"):
        packet.check("HEAD")
    subprocess.run(["git", "check-ignore", "-q", "--", path], cwd=repo, check=True)


@pytest.fixture
def packet(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    import verify_timeline_packet
    return verify_timeline_packet


@pytest.mark.parametrize("owner", ["main-worktree", "mount", "explicit", "missing-mount"])
def test_linked_checkout_reads_only_the_requested_owner_archive(packet, monkeypatch, tmp_path, owner):
    main, checkout = tmp_path / "main", tmp_path / "checkout"
    main.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=main, check=True)
    archive = main / "artifacts/review" / packet.ARCHIVE
    archive.parent.mkdir(parents=True)
    with zipfile.ZipFile(archive, "w") as opened:
        opened.writestr("observation.txt", "sample")
    report = main / packet.REPORT
    report.parent.mkdir(parents=True)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    report.write_text(f"Review archive SHA-256 `{digest}`.\n", encoding="utf-8")
    subprocess.run(["git", "add", "--", packet.REPORT], cwd=main, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "sample"], cwd=main, check=True)
    subprocess.run(["git", "worktree", "add", "-q", "--detach", checkout], cwd=main, check=True)
    monkeypatch.setattr(packet, "REPO", checkout)
    monkeypatch.delenv("WIKI_VERIFICATION_ARTIFACTS", raising=False)
    mount = tmp_path / "mounted"
    if owner != "main-worktree":
        monkeypatch.setenv("WIKI_VERIFICATION_ARTIFACTS", str(mount))
    if owner == "mount":
        dest = mount / packet.ARCHIVE
        dest.parent.mkdir(parents=True)
        archive.rename(dest)
    if owner == "missing-mount":
        with pytest.raises(FileNotFoundError):
            packet.load_archive("HEAD")
    else:
        assert packet.load_archive("HEAD", archive if owner == "explicit" else None) == {"observation.txt": b"sample"}


@pytest.mark.parametrize("path,selected", [
    ("backend/studio/pipelines/panorama_crossview.py", True),
    ("backend/studio/engine/h3.py", True),
    ("backend/tests/test_panorama_timeline.py", True),
    ("tests/acceptance/test_panorama_timeline_hosts.py", True),
    ("frontend/src/PanoramaTimeline.tsx", True),
    ("tools/verify_panorama_timeline.mjs", True),
    ("docs/verification/evidence/panorama-timeline/browser.json", True),
    ("artifacts/review/results/panorama-timeline/sample/packet.zip", True),
    ("docs/lab/results/panorama-timeline-sample.json", True),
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
    monkeypatch.setattr(verify_round, "check_freefield", lambda head: None)
    monkeypatch.setattr(verify_round, "check_timeline", lambda head: calls.append(head), raising=False)
    verify_round.main()
    assert ("reviewed" in calls) is selected
    required = {"backend/tests/test_panorama_timeline.py", "backend/tests/test_timeline_evidence.py",
                "tests/acceptance/test_panorama_timeline_hosts.py"}
    assert any(isinstance(args, list) and required.issubset(args) for args in calls) is selected


@pytest.mark.parametrize("path,reusable", [
    ("backend/studio/server.py", False), ("tools/verify_timeline_host.py", False),
    ("tools/verify_panorama_timeline.mjs", False), ("backend/tests/fixtures/source.txt", False),
    ("docs/lab/workload.json", False), ("verification.json", False),
    ("backend/tests/test_expand.py", True), ("docs/verification/panorama-timeline.md", True),
    ("tools/measure_freefield_memory.py", True), ("tools/verify_freefield_packet.py", True),
    ("tools/pack_freefield_results.py", True), ("tools/verify_world_host.py", False),
])
def test_receipt_reuse_requires_equivalent_execution_inputs(packet, tmp_path, monkeypatch, path, reusable):
    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args], cwd=tmp_path)
    git("init", "-q")
    target = tmp_path / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("original", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "measured")
    measured = git("rev-parse", "HEAD").decode().strip()
    target.write_text("updated", encoding="utf-8")
    git("commit", "-qam", "candidate")
    monkeypatch.setattr(packet, "REPO", tmp_path)
    if not reusable:
        with pytest.raises(subprocess.CalledProcessError):
            packet.equivalent(measured, "HEAD")
    else:
        packet.equivalent(measured, "HEAD")


@pytest.mark.parametrize("change", ["source_head", "served_bundle", "native", "environment", "request",
                                    "assertion", "projection", "audio", "lineage"])
def test_host_receipt_requires_observed_build_requests_and_outputs(packet, change):
    files = packet.load_archive("HEAD")
    lab = json.loads(files["lab.json"])
    path, = [p for p in lab["browser_evidence"] if "/desktop/" in p]
    receipt = json.loads(files[path])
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

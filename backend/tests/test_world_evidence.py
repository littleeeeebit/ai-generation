import hashlib
import subprocess
import zipfile
from pathlib import Path

import pytest


@pytest.mark.parametrize("name", [
    "browser.json", "desktop.json", "lab.json", "inputs.json", "offline.xml", "rollback.json", "rollback.png",
    "browser-comparison.jpg", "desktop-comparison.jpg", "lab-comparison.jpg",
    "browser-upstream-comparison.jpg", "desktop-upstream-comparison.jpg",
])
def test_world_run_outputs_stay_in_ignored_review_results(monkeypatch, name):
    repo = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(repo / "tools"))
    from verify_world_packet import FORMER_PACKET, PACKET

    destination = PACKET.parent / name
    assert "results" in destination.parts
    subprocess.run(["git", "check-ignore", "-q", "--", destination], cwd=repo, check=True)
    tracked = subprocess.check_output(["git", "ls-files", "--", destination, Path(FORMER_PACKET) / name], cwd=repo)
    assert not tracked


@pytest.mark.parametrize("folder", ["former", "results", "historical"])
def test_packet_check_rejects_committed_run_output(monkeypatch, tmp_path, folder):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    import verify_world_packet as packet

    monkeypatch.setattr(packet, "REPO", tmp_path)
    folders = {"former": packet.FORMER_PACKET, "results": packet.PACKET.parent,
               "historical": Path(packet.WORLD_RESULTS) / "world-round2"}
    target = tmp_path / folders[folder] / "sample.json"
    target.parent.mkdir(parents=True)
    target.write_text("{}", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "--", target], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "fixture"], cwd=tmp_path, check=True)
    with pytest.raises(ValueError, match="World run output is tracked"):
        packet.check("HEAD")


@pytest.mark.parametrize("path,selected", [
    ("backend/studio/panorama_splat.py", True),
    ("backend/studio/api/panorama.py", True),
    ("tools/verify_panorama_world.mjs", True),
    ("verification.json", True),
    ("tools/verify_round.py", True),
    ("docs/verification/panorama-world.md", True),
    ("docs/verification/evidence/panorama-world/browser.json", True),
    ("artifacts/review/results/panorama-world/world-round2/world-round2.zip", True),
    ("docs/lab/panorama-world.manifest.json", True),
    ("docs/lab/video-character-scenes.json", True),
    ("backend/tests/test_panorama_rollback.py", True),
    ("docs/plans/comic/1-manual-episode.md", False),
])
def test_round_selects_world_runtime_tests_and_receipts(monkeypatch, path, selected):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from verify_world_packet import selected_paths

    assert selected_paths({path}) is selected


@pytest.mark.parametrize("available,unchanged", [(True, True), (True, False), (False, False)])
def test_review_archive_requires_the_pinned_bytes(monkeypatch, tmp_path, available, unchanged):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from verify_world_packet import read_packet

    archive = tmp_path / "review.zip"
    member = {"observation.txt": b"sample"}
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("observation.txt", member["observation.txt"])
    expected = hashlib.sha256(archive.read_bytes()).hexdigest()
    if not available:
        archive.unlink()
        with pytest.raises(FileNotFoundError):
            read_packet(archive, expected)
    elif not unchanged:
        with zipfile.ZipFile(archive, "a") as output:
            output.writestr("second.txt", b"additional sample")
        with pytest.raises(ValueError, match="checksum"):
            read_packet(archive, expected)
    else:
        assert read_packet(archive, expected) == member


@pytest.fixture
def desktop_receipt():
    names = ("first", "second", "third")
    head = "a" * 40
    build = dict(head=head, bundle="b" * 64, browser="test browser", desktop=True)
    sources = [dict(name=name, moss={"sha256": f"{i:064x}"}, anima={"sha256": f"{i + 3:064x}"})
               for i, name in enumerate(names)]
    requests = [["/panoramas/world-assets", 422]]
    scenes = [dict(name=n, scene=n, build=build.copy(), reopened=True, actions=["open"], requests=requests.copy(),
                   missing={"detail": "Missing World asset"}, hashes={"input": "c" * 64},
                   reconstructed={"job": 1, "params": dict(resolution_level=9, valid_pixels=64,
                                    geometry="scene.npz", scene_id=n, source=1)},
                   completed={"job": 2, "params": dict(mode="anyangle", steps=25, seed=1234, adapter_strength=1,
                                    mask=None, scene_id=n, reference=1)}) for n in names]
    measurements = dict(
        identity=dict(closed=True, port=8765, backend_pid=1, native_sha256="d" * 64, build=build),
        reshoot=[dict(scene=n, reconstruction_job=1, completion_job=2, moved_pixels=8, filled_changed=4,
                      missing=4, pixels=64, masked=False) for n in names],
        camera=[dict(scene=n, pose=p, pixels=64, coverage_disagreement=0, overlap_rgb_mae=0, overlap_rgb_p99=0)
                for n in names for p in ("original", "yaw", "translated", "framed")])
    return dict(head=head, build_head=head, flow="panorama-world-desktop", browser_tool="playwright-chromium",
                environment_id="test", test_scope="receipt contract", actions=["open"], requests=requests,
                scenes=scenes, sources=sources, measurements=measurements)


@pytest.mark.parametrize("change", ["build", "host", "source", "coverage", "generation", "reopen", "http"])
def test_world_receipt_requires_observed_host_and_three_completed_camera_runs(monkeypatch, desktop_receipt, change):
    repo = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(repo / "tools"))
    from verify_world_packet import verify_host

    receipt = desktop_receipt
    verify_host(receipt, "desktop")
    first = receipt["scenes"][0]
    if change == "build":
        first["build"]["head"] = "0" * 40
    elif change == "host":
        first["build"]["desktop"] = False
    elif change == "source":
        receipt["sources"][0] = receipt["sources"][1]
    elif change == "coverage":
        receipt["measurements"]["camera"][0]["coverage_disagreement"] += 1000
    elif change == "generation":
        first["completed"]["params"]["reference"] = None
    elif change == "reopen":
        first["reopened"] = False
    else:
        first["requests"].clear()
    with pytest.raises((ValueError, AssertionError)):
        verify_host(receipt, "desktop")

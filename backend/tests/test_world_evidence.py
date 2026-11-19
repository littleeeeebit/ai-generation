import json
from pathlib import Path

import pytest


@pytest.mark.parametrize("path,selected", [
    ("backend/studio/panorama_splat.py", True),
    ("backend/studio/api/panorama.py", True),
    ("tools/verify_panorama_world.mjs", True),
    ("verification.json", True),
    ("tools/verify_round.py", True),
    ("docs/verification/evidence/panorama-world/browser.json", True),
    ("docs/lab/panorama-world.manifest.json", True),
    ("backend/tests/test_panorama_rollback.py", True),
    ("docs/plans/comic/1-manual-episode.md", False),
])
def test_round_selects_world_runtime_tests_and_receipts(monkeypatch, path, selected):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from verify_world_packet import selected_paths

    assert selected_paths({path}) is selected


@pytest.mark.parametrize("change", ["build", "host", "source", "coverage", "generation", "reopen", "http"])
def test_world_receipt_requires_observed_host_and_three_completed_camera_runs(monkeypatch, change):
    repo = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(repo / "tools"))
    from verify_world_packet import PACKET, verify_host

    receipt = json.loads((repo / PACKET / "desktop.json").read_bytes())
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

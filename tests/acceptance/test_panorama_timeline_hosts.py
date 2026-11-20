"""Check both registered timeline executions after the candidate commit is final."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("surface", ["browser", "desktop"])
def test_editor_and_api_were_exercised_on_current_head(surface, monkeypatch, capsys):
    repo = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(repo / "tools"))
    from verify_timeline_packet import verify_host
    from verify_world_packet import review_artifact

    head = subprocess.check_output(["git", "--no-replace-objects", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    mount = Path(os.environ.get("WIKI_VERIFICATION_ARTIFACTS", ""))
    results = mount if mount.name == head else review_artifact(repo, Path("results/panorama-timeline") / head)
    flow_id = "panorama-timeline-" + surface
    receipts = list(results.glob(flow_id + "-*/receipt.json"))
    assert len(receipts) == 1, f"Expected one completed {flow_id} execution in {results}, found {len(receipts)}"
    raw = receipts[0].read_bytes()
    receipt = json.loads(raw)
    assert receipt["head"] == receipt["build_head"] == head, f"{flow_id} did not measure {head}"
    catalog = json.loads(subprocess.check_output(["git", "--no-replace-objects", "show", f"{head}:verification.json"], cwd=repo))
    flow = next(f for f in catalog["flows"] if f["id"] == flow_id)
    verify_host(receipt, flow)
    with capsys.disabled():
        print(f"\n{flow_id} at {head}: {len(receipt['requests'])} successful API responses, "
              f"{len(receipt['observations'])} assertions, receipt SHA-256 {hashlib.sha256(raw).hexdigest()}", flush=True)

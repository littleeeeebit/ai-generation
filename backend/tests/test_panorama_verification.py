import copy
from pathlib import Path

import pytest


@pytest.mark.parametrize("field,value", [
    ("head", "prior"), ("bundle", "older-bundle"), ("environment", "another"),
    ("desktop", False), ("errors", ["page error"]), ("actions", []), ("requests", []),
])
def test_receipt_requires_observed_build_host_and_actions(monkeypatch, field, value):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from verify_panorama_local import verify_stage

    stage = dict(head="current", bundle="bundle", environment="scratch", desktop=True,
                 errors=[], actions=["capture"], requests=[{"status": 200}])
    verify_stage(stage, "current", "bundle", "scratch", True)
    with pytest.raises(ValueError):
        verify_stage({**stage, field: value}, "current", "bundle", "scratch", True)


@pytest.mark.parametrize("field", ["source", "reported_by", "dirty", "manifest_sha256", "lock"])
def test_station_comparison_requires_measured_head_and_matching_controls(monkeypatch, field):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from verify_panorama_station import verify_comparison

    previous = dict(lock={"identity": "weights"}, manifest_sha256="request")
    current = dict(previous, source={"head":"current", "dirty":[]}, reported_by={"head":"current", "dirty":[]})
    verify_comparison("current", current, previous)
    changed = copy.deepcopy(current)
    if field in ("source", "reported_by"):
        changed[field]["head"] = "prior"
    elif field == "dirty":
        changed["source"]["dirty"] = ["changed"]
    else:
        changed[field] = "different"
    with pytest.raises(ValueError):
        verify_comparison("current", changed, previous)

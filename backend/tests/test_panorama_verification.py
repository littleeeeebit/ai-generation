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


@pytest.mark.parametrize("section,field,value", [
    ("edit", "head", "previous"), ("edit", "desktop", False), ("edit", "errors", ["page error"]),
    ("job", "status", "failed"), ("job", "pipeline", "panorama"), ("artifact", "job_id", 99),
    ("artifact", "id", 1), ("artifact", "parent_ids", "[]"), ("sticker", "asset", 1),
    ("sticker", "capture", "older"), ("sticker", "camera", {"yaw": 50}), ("edit", "editor_yaw", 179),
    ("edit", "result_sha256", "1" * 64), ("edit", "requests", []),
])
def test_native_edit_requires_one_generated_return(monkeypatch, section, field, value):
    import json

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from verify_panorama_local import verify_edit

    stage = dict(head="measured", desktop=True, bundle="build", environment="scratch", host="localhost", scene="village")
    capture = dict(id="frame", image=1, scene_id="village", camera='{"yaw":179}')
    request = dict(mode="capture", scene_id="village", source=1, capture_id="frame", steps=25)
    job = dict(id=3, pipeline="panorama.edit", status="done", timings={"steps":25}, request_json=json.dumps(request))
    edit = dict(**stage, capture=capture, job=job, artifact=dict(id=2, job_id=3, parent_ids="[1]"),
                sticker=dict(asset=2, capture="frame", camera={"yaw":179}), editor_yaw=50, errors=[],
                source_sha256="1"*64, result_sha256="2"*64, export_sha256="3"*64,
                requests=[dict(method="POST", url=f"/panoramas/village/{r}", status=200)
                          for r in ("capture", "generate", "reinsert", "export")])
    verify_edit(edit, stage)
    (edit if section == "edit" else edit[section])[field] = value
    with pytest.raises(ValueError):
        verify_edit(edit, stage)


@pytest.mark.parametrize("changed", ["backend/studio/panorama.py", "tools/verify_panorama_station.py",
                                     "frontend/src/Panorama.tsx", "verification.json", "docs/lab/lock.json",
                                     "docs/verification/evidence/panorama/another.json"])
def test_reviewed_tree_allows_only_retained_observations(monkeypatch, changed):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from verify_panorama_packet import FILES, require_equivalent

    require_equivalent(FILES)
    with pytest.raises(ValueError):
        require_equivalent([*FILES, changed])

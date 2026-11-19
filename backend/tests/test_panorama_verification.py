import copy
from pathlib import Path

import pytest


@pytest.mark.parametrize("field,value", [
    ("pipeline", "panorama.edit"), ("parents", [1]), ("init", 1), ("reference", 1),
    ("sha256", "0" * 64), ("uploaded_rgba_sha256", "0" * 64), ("capture_parents", [2]),
])
def test_capture_uses_original_text_to_image_pixels(monkeypatch, field, value):
    import hashlib
    import json
    from PIL import Image

    repo = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(repo / "tools"))
    from verify_panorama_local import SAMPLES, verify_sample

    path = repo / SAMPLES / "coastal-station.png"
    generation = json.loads((path.parent / "generation.json").read_bytes())
    original = path.read_bytes()
    with Image.open(path) as image:
        pixels = hashlib.sha256(image.convert("RGBA").tobytes()).hexdigest()
    sample = dict(sha256=hashlib.sha256(original).hexdigest(), uploaded_rgba_sha256=pixels,
                  background=1, capture_parents=[1, 3])
    verify_sample(original, generation, sample)
    if field in sample:
        sample[field] = value
    elif field in ("init", "reference"):
        generation["request"][field] = value
    else:
        generation[field] = value
    with pytest.raises(ValueError, match="original text-to-image"):
        verify_sample(original, generation, sample)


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
    ("job", "status", "failed"), ("job", "pipeline", "panorama"), ("edit", "stored_tags", 0), ("artifact", "job_id", 99),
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
    edit = dict(**stage, capture=capture, job=job, stored_tags=1, artifact=dict(id=2, job_id=3, parent_ids="[1]"),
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


@pytest.mark.parametrize("evidence_file", [
    "browser/receipt.json", "browser/native-edit.json", "browser/native-roundtrip.png",
    "desktop/receipt.json", "desktop/native-edit.json", "desktop/native-roundtrip.png",
    "offline.xml", "station",
])
def test_round_requires_current_head_check_for_each_retained_result(tmp_path, monkeypatch, evidence_file):
    import json
    import subprocess

    repo = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(repo / "tools"))
    import verify_panorama_packet as packet
    import verify_round

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path).decode().strip()

    def commit():
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture")
        return git("rev-parse", "HEAD")

    # The base already has the other evidence. Change exactly one packet member in this proposal.
    git("init", "-q")
    (tmp_path / "runtime.txt").write_text("measured", encoding="utf-8")
    measured = commit()
    report = tmp_path / packet.STATION
    report.parent.mkdir(parents=True)
    report.write_text(json.dumps({"source": {"head": measured}}), encoding="utf-8")
    base = commit()
    git("update-ref", "refs/remotes/origin/main", base)
    target = report if evidence_file == "station" else tmp_path / packet.PACKET / evidence_file
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("ab") as out:
        out.write(b"\n" if evidence_file == "station" else b"fixture\n")
    (tmp_path / "runtime.txt").write_text("changed", encoding="utf-8")
    commit()
    monkeypatch.setattr(verify_round, "REPO", tmp_path)
    monkeypatch.setattr(packet, "REPO", tmp_path)
    with pytest.raises(ValueError, match="runtime.txt"):
        verify_round.main()

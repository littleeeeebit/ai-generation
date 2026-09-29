"""Phase 15: the anime pose benchmark. Metrics on synthetic persons; the app end to end with a fake
t2i and fake readers standing in for the extractors. Phase 16: the pose library, with the real
control.extract drawing, a fake RTMW, and fake t2i and i2i that check requests as Anima does."""

import io
import json
import threading
import uuid
from typing import ClassVar

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from PIL import Image
from test_comic import (
    FakeDetail,
    FakeI2I,
    FakeT2I,
    get,
    new_episode,
    render_panel,
    save,
)

from studio import storage
from studio.api.app import create_app
from studio.comic import models, poses, service
from studio.comic import pose_benchmark as pb
from studio.engine.registry import ModelRegistry
from studio.jobs.store import Artifact, Job, PoseEntry, PoseRun
from studio.pipelines.base import registry
from studio.pipelines.control_extract import ControlExtract
from studio.pipelines.i2i_anima import I2IAnimaRequest
from studio.pipelines.t2i_anima import T2IAnimaRequest
from studio.recipes.comic import (
    ComicCrop,
    ComicPoseBench,
    ComicPoseCapture,
    ComicPoseSamples,
    ComicRender,
)

SIZE = (200, 100)  # wide on purpose: PCK's limit is in pixels of the box's longer side


def person(pid="a", box=(0.1, 0.1, 0.5, 0.9), hidden=()):
    """A ground-truth person whose joints sit on a diagonal inside its box; `hidden` joints are
    invisible."""
    x0, y0, x1, y1 = box
    joints = [[x0 + (x1 - x0) * (j + 1) / 20, y0 + (y1 - y0) * (j + 1) / 20, j not in hidden] for j in range(pb.JOINTS)]
    return {"id": pid, "box": list(box), "joints": joints}


def predicted(gt, dx=0.0, score=0.9, box=None):
    """A prediction of `gt` shifted by dx (fractions of the width), every joint at `score`."""
    return {"box": list(box or gt["box"]), "body": [[x + dx, y, score] for x, y, _ in gt["joints"]]}


# --- metrics ------------------------------------------------------------------------------------


def test_a_perfect_person_is_usable():
    g = person()
    e = pb.evaluate([g], [predicted(g)], 0.3, SIZE)
    assert e["persons"][0] | {} == {"id": "a", "pred": 0, "visible": 18, "correct": 18, "wrong": 0, "drawn_invisible": 0, "usable": True}
    assert e["false"] == [] and pb.summarize([e])["usable_recall"] == 1.0


def test_pck_limit_is_a_tenth_of_the_boxs_longer_side_in_pixels():
    g = person(box=(0.1, 0.1, 0.5, 0.9))  # 80 × 80 px on the 200 × 100 image: the limit is 8 px
    inside = pb.evaluate([g], [predicted(g, dx=7.9 / 200)], 0.3, SIZE)["persons"][0]
    outside = pb.evaluate([g], [predicted(g, dx=8.1 / 200)], 0.3, SIZE)["persons"][0]
    assert inside["correct"] == 18 and outside["correct"] == 0 and outside["wrong"] == 18


def test_invisible_joints_leave_the_denominator_and_count_when_drawn():
    g = person(hidden=range(10, 18))
    e = pb.evaluate([g], [predicted(g)], 0.3, SIZE)["persons"][0]
    assert (e["visible"], e["correct"], e["drawn_invisible"]) == (10, 10, 8) and e["usable"]
    s = pb.summarize([pb.evaluate([g], [predicted(g)], 0.3, SIZE)])
    assert s["pck"] == 1.0 and s["invisible_drawn"] == 1.0


def test_a_joint_under_the_threshold_is_not_drawn():
    g = person()
    e = pb.evaluate([g], [predicted(g, score=0.2)], 0.3, SIZE)["persons"][0]
    assert e["correct"] == 0 and not e["usable"]


def test_usable_needs_eighty_percent_of_the_visible_joints():
    g = person(hidden=range(8, 18))  # 8 visible: 7 correct is 87.5 %, 6 is 75 %
    for good, usable in ((7, True), (6, False)):
        p = predicted(g)
        for j in range(good, 8):
            p["body"][j][0] += 0.5
        assert pb.evaluate([g], [p], 0.3, SIZE)["persons"][0]["usable"] is usable


def test_a_missing_person_lowers_recall_and_counts_in_the_usable_denominator():
    a, b = person("a", (0.05, 0.1, 0.4, 0.9)), person("b", (0.6, 0.1, 0.95, 0.9))
    s = pb.summarize([pb.evaluate([a, b], [predicted(a)], 0.3, SIZE)])
    assert (s["persons"], s["matched"], s["person_recall"], s["usable_recall"], s["pck"]) == (2, 1, 0.5, 0.5, 1.0)


def test_swapped_persons_match_by_box_not_order():
    a, b = person("a", (0.05, 0.1, 0.4, 0.9)), person("b", (0.6, 0.1, 0.95, 0.9))
    e = pb.evaluate([a, b], [predicted(b), predicted(a)], 0.3, SIZE)
    assert [p["pred"] for p in e["persons"]] == [1, 0] and all(p["usable"] for p in e["persons"])


def test_an_extra_person_is_false_only_when_it_draws_a_joint():
    g, ghost = person(), person("x", (0.6, 0.1, 0.95, 0.9))
    loud = pb.evaluate([g], [predicted(g), predicted(ghost)], 0.3, SIZE)
    quiet = pb.evaluate([g], [predicted(g), predicted(ghost, score=0.1)], 0.3, SIZE)
    assert (loud["false"], loud["false_joints"]) == ([1], 18) and quiet["false"] == []


def test_a_box_under_the_iou_threshold_does_not_match():
    g = person(box=(0.1, 0.1, 0.5, 0.9))
    e = pb.evaluate([g], [predicted(g, box=(0.3, 0.1, 0.7, 0.9))], 0.3, SIZE)  # IoU 1/3
    assert e["persons"][0]["pred"] is None and e["false"] == [0]


def test_given_boxes_pair_by_index():
    a, b = person("a", (0.05, 0.1, 0.4, 0.9)), person("b", (0.6, 0.1, 0.95, 0.9))
    e = pb.evaluate([a, b], [predicted(a, box=(0, 0, 1, 1)), predicted(b, box=(0, 0, 1, 1))], 0.3, SIZE, given=True)
    assert [p["pred"] for p in e["persons"]] == [0, 1] and all(p["usable"] for p in e["persons"])


def test_calibration_picks_the_best_f1_and_the_lowest_threshold_on_a_tie():
    g = person(hidden=range(12, 18))
    p = predicted(g, score=0.9)
    for j in range(12, 18):  # invisible joints drawn at 0.4: any threshold over 0.4 drops them
        p["body"][j][2] = 0.4
    t, table = pb.calibrate([([g], [p], SIZE)])
    assert t == 0.9 and table == {"0.4": 0.8, "0.9": 1.0}  # at 0.4: 12 right, 6 invisible drawn


def test_calibration_follows_the_candidates_score_scale():
    """RTMW scores run about 1-8: a fixed 0-1 grid would never drop a joint. The grid is the
    candidate's own score quantiles, so a scale of 10 calibrates as a scale of 1 does."""
    g = person(hidden=range(12, 18))
    p = predicted(g, score=9.0)
    for j in range(12, 18):
        p["body"][j][2] = 4.0
    t, table = pb.calibrate([([g], [p], SIZE)])
    assert t == 9.0 and table["9"] == 1.0 and table["4"] < 1.0
    # the lowest threshold is a score that occurs, unrounded, so it still draws that score's joints
    t, table = pb.calibrate([([g], [predicted(g, score=0.89996)], SIZE)])
    assert t == 0.89996 and table["0.89996"] > 0
    assert pb.thresholds([]) == [0.0] and len(pb.thresholds([([g], [predicted(g, score=s / 100) for s in range(100)], SIZE)])) == pb.LEVELS


def test_selection_rule():
    row = lambda i, u, p50=1.0, p95=2.0, ram=500, status="done": {
        "id": i, "status": status, "usable_recall": u, "p50": p50, "p95": p95, "peak_ram_mib": ram, "peak_vram_mib": None}
    # within one point: the lower median latency wins
    assert pb.select([row("a", 0.80, p50=2.0), row("b", 0.795, p50=1.0)])["selected_id"] == "b"
    assert pb.select([row("a", 0.80, p50=2.0), row("b", 0.785, p50=1.0)])["selected_id"] == "a"
    # automatic at 70 %, assisted below
    assert pb.select([row("a", 0.70)])["mode"] == "automatic"
    assert pb.select([row("a", 0.69)])["mode"] == "assisted"
    # too slow at p95, or too big: not eligible
    got = pb.select([row("a", 0.9, p95=10.5), row("b", 0.5, ram=5000), row("c", 0.6)])
    assert (got["selected_id"], got["mode"]) == ("c", "assisted")
    # nothing measured: DWPose, unqualified
    got = pb.select([row("a", None, status="excluded"), row("b", None, status="failed")])
    assert (got["selected_id"], got["mode"]) == ("dwpose", "unqualified") and "no candidate was measured" in got["reason"]


def test_split_and_review_are_fixed_and_spread_over_buckets():
    samples = pb.corpus_samples("v1")
    assert len(samples) == 120 and len({s["bucket"] for s in samples}) == 12
    parts = pb.split(samples)
    cal = [s for s in samples if parts[s["id"]] == "calibration"]
    assert len(cal) == 20 and sum(v == "test" for v in parts.values()) == 100
    per = {}
    for s in cal:
        per[s["bucket"]] = per.get(s["bucket"], 0) + 1
    assert max(per.values()) <= 2 and pb.split(list(reversed(samples))) == parts
    review = pb.review_ids(samples)
    assert len(review) == 10 and len({i.rsplit("-", 1)[0] for i in review}) == 10 and review == pb.review_ids(samples[::-1])


def test_the_prompt_file_is_pinned(monkeypatch, tmp_path):
    (tmp_path / "corpus-v1.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(pb, "PROMPTS_DIR", tmp_path)
    with pytest.raises(pb.BenchError, match="not the pinned file"):
        pb.prompts("v1")


def test_a_candidate_lacking_a_package_is_not_ready(settings, monkeypatch):
    monkeypatch.setitem(pb.CANDIDATES["vitpose"], "needs", ("no_such_package_xyz",))
    assert pb.missing("vitpose", settings) == "needs no_such_package_xyz: run `pip install -r requirements.txt`"


# --- the app ------------------------------------------------------------------------------------


class Reader:
    """Stands in for an extractor: reads each person's annotated joints back (from `truth`, the
    image path's sample persons) shifted by `dx`, and records whether it was given boxes."""

    truth: ClassVar[dict] = {}

    def __init__(self, d, dx=0.0, score=0.9):
        self.dx, self.score = dx, score

    def __call__(self, image, boxes=None):
        persons = Reader.truth[image.size]
        if boxes is not None:
            persons = persons[: len(boxes)]
        return [predicted(p, dx=self.dx, score=self.score) for p in persons]


@pytest.fixture
def pose_app(settings, monkeypatch):
    t2i = FakeT2I()
    readers = {"dwpose": Reader, "vitpose": lambda d: Reader(d, dx=0.3), "rtmw": Reader}
    # dwpose and vitpose count as fetched here; rtmw does not
    real_missing = pb.missing
    monkeypatch.setattr(pb, "missing", lambda cid, s: None if cid in ("dwpose", "vitpose") else real_missing(cid, s))
    monkeypatch.setattr(pb, "verify", lambda cid, s: {"file": "0" * 64})
    app = create_app(settings, registry(t2i, ComicPoseSamples(), ComicPoseBench(settings, readers)), ModelRegistry({}))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def annotate_all(c, bench):
    """Every sample one person, the same annotation (the fake t2i draws one flat image)."""
    g = person()
    Reader.truth = {(64, 90): [g]}
    for s in bench["samples"]:
        r = c.put(f"/comic-pose-benchmarks/{bench['id']}/samples/{s['id']}/annotation",
                  json={"expected_version": s["annotation_version"], "annotation": {"persons": [g]}})
        assert r.status_code == 200, r.text
        bench = r.json()
    return bench


def generated(c):
    b = c.post("/comic-pose-benchmarks", json={}).json()
    assert b["counts"] == {"samples": 120, "generated": 0, "annotated": 0, "persons": 0, "reviewed": 0, "review": 10}
    r = c.post(f"/comic-pose-benchmarks/{b['id']}/samples/generate")
    assert r.status_code == 202, r.text
    wait_for(c, r.json()["generation"]["job_id"], "done", timeout=60)
    return c.get(f"/comic-pose-benchmarks/{b['id']}").json()


def test_only_the_benchmarks_own_generation_fills_a_sample(pose_app):
    c = pose_app
    b = c.post("/comic-pose-benchmarks", json={}).json()
    item = {"sample_id": b["samples"][0]["id"], "prompt": "x", "seed": 1, "ratio": "3:4"}
    job = c.post("/jobs", json={"pipeline": "comic.pose_samples", "request": {"benchmark_id": b["id"], "items": [item]}}).json()
    wait_for(c, job["id"], "failed", timeout=30)
    assert c.get(f"/comic-pose-benchmarks/{b['id']}").json()["counts"]["generated"] == 0


def test_annotation_round_trip_keeps_invisible_joints_and_coordinates(pose_app):
    c = pose_app
    b = generated(c)
    assert b["counts"]["generated"] == 120 and all(s["width"] == 64 for s in b["samples"])
    s = b["samples"][0]
    g = person(hidden=(3, 17))
    g["joints"][17] = [1.2, -0.1, False]  # an invisible joint may lie off the image
    url = f"/comic-pose-benchmarks/{b['id']}/samples/{s['id']}/annotation"
    assert c.put(url, json={"expected_version": s["annotation_version"], "annotation": {"persons": [g]}}).status_code == 200
    back = next(x for x in c.get(f"/comic-pose-benchmarks/{b['id']}").json()["samples"] if x["id"] == s["id"])
    assert back["annotation"]["persons"][0]["joints"] == g["joints"] and back["annotation_version"] == s["annotation_version"] + 1
    # a stale version is refused; so are a visible joint off the image and duplicate ids
    assert c.put(url, json={"expected_version": s["annotation_version"], "annotation": {"persons": [g]}}).status_code == 409
    bad = person()
    bad["joints"][0] = [1.2, 0.5, True]
    assert c.put(url, json={"expected_version": back["annotation_version"], "annotation": {"persons": [bad]}}).status_code == 422
    assert c.put(url, json={"expected_version": back["annotation_version"], "annotation": {"persons": [person(), person()]}}).status_code == 422


def test_freeze_needs_every_annotation_and_the_review_then_locks(pose_app):
    frozen(pose_app)


def frozen(c):
    b = annotate_all(c, generated(c))
    bid = b["id"]
    r = c.post(f"/comic-pose-benchmarks/{bid}/freeze", json={"expected_revision": b["revision"]})
    assert r.status_code == 422 and "10 of the 10 review samples" in r.text
    outside = next(s for s in b["samples"] if not s["review"])
    review = lambda s, v: c.post(f"/comic-pose-benchmarks/{bid}/samples/{s['id']}/review", json={"reviewed": True, "expected_version": v})
    assert review(outside, outside["annotation_version"]).status_code == 422
    # a check of an annotation that changed since it was seen is refused, not applied to the new one
    first = next(s for s in b["samples"] if s["review"])
    assert review(first, first["annotation_version"] - 1).status_code == 409
    for s in [s for s in b["samples"] if s["review"]]:
        b = review(s, s["annotation_version"]).json()
    assert b["blockers"] == [] and b["report"] is None
    assert c.post(f"/comic-pose-benchmarks/{bid}/runs", json={"candidate_ids": ["dwpose"]}).status_code == 422  # not frozen
    assert c.post(f"/comic-pose-benchmarks/{bid}/freeze", json={"expected_revision": b["revision"] - 1}).status_code == 409
    f = c.post(f"/comic-pose-benchmarks/{bid}/freeze", json={"expected_revision": b["revision"]}).json()
    assert f["status"] == "frozen" and f["frozen"]["corpus_hash"] and f["frozen"]["annotations_version"]
    assert sum(s["split"] == "calibration" for s in f["samples"]) == 20
    s = f["samples"][0]
    r = c.put(f"/comic-pose-benchmarks/{bid}/samples/{s['id']}/annotation",
              json={"expected_version": s["annotation_version"], "annotation": {"persons": [person()]}})
    assert r.status_code == 409 and "frozen" in r.text
    # a generation posted to /jobs by hand never lands on it: the job fails, the image and annotation stay
    item = {"sample_id": s["id"], "prompt": "x", "seed": 1, "ratio": "3:4"}
    job = c.post("/jobs", json={"pipeline": "comic.pose_samples", "request": {"benchmark_id": bid, "items": [item]}}).json()
    wait_for(c, job["id"], "failed", timeout=30)
    after = next(x for x in c.get(f"/comic-pose-benchmarks/{bid}").json()["samples"] if x["id"] == s["id"])
    assert (after["artifact_id"], after["annotation"]) == (s["artifact_id"], s["annotation"])
    return c.get(f"/comic-pose-benchmarks/{bid}").json()


def test_runs_measure_select_and_record_a_missing_checkpoint_as_excluded(pose_app):
    c = pose_app
    f = frozen(c)
    r = c.post(f"/comic-pose-benchmarks/{f['id']}/runs", json={"candidate_ids": ["dwpose", "vitpose", "rtmw", "bizarre"]})
    assert r.status_code == 202, r.text
    wait_for(c, r.json()["runs_job"]["job_id"], "done", timeout=60)
    rep = c.get(f"/comic-pose-benchmarks/{f['id']}").json()["report"]
    rows = {x["id"]: x for x in rep["candidates"]}
    assert rows["dwpose"]["status"] == "done" and rows["dwpose"]["usable_recall"] == 1.0 and rows["dwpose"]["persons"] == 100
    assert rows["dwpose"]["keypoint_only"]["usable_recall"] == 1.0 and rows["dwpose"]["fits"] is True
    assert rows["vitpose"]["status"] == "done" and rows["vitpose"]["usable_recall"] == 0.0  # shifted off every joint
    for cid in ("rtmw", "bizarre"):  # excluded with the reason, never scored zero
        assert rows[cid]["status"] == "excluded" and rows[cid]["usable_recall"] is None and rows[cid]["exclusion_reason"]
    assert "fetch_pose_candidates.py rtmw" in rows["rtmw"]["exclusion_reason"]
    assert (rep["selected_id"], rep["mode"]) == ("dwpose", "automatic") and rep["report_hash"]
    detail = c.get(f"/comic-pose-benchmarks/{f['id']}/runs/{rows['vitpose']['run_id']}").json()
    one = next(iter(detail["samples"].values()))
    assert one["eval"]["persons"][0]["usable"] is False and len(one["people"][0]["body"]) == 18
    # a job posted to /jobs by hand onto a finished run fails before measuring and leaves it
    runs = {"bizarre": rows["dwpose"]["run_id"]}
    job = c.post("/jobs", json={"pipeline": "comic.pose_bench", "request": {"benchmark_id": f["id"], "runs": runs}}).json()
    wait_for(c, job["id"], "failed", timeout=30)
    assert c.get(f"/comic-pose-benchmarks/{f['id']}").json()["report"] == rep
    # nor claim a run still marked running whose own job ended (cancelled while queued, not yet reconciled)
    store = c.app.state.store
    orphan = store.add(PoseRun(id="orphan", benchmark_id=f["id"], candidate_id="dwpose", job_id=r.json()["runs_job"]["job_id"],
                               result_json=json.dumps({"candidate": "dwpose", "status": "running"})))  # fmt: skip
    job = c.post("/jobs", json={"pipeline": "comic.pose_bench", "request": {"benchmark_id": f["id"], "runs": {"dwpose": orphan.id}}}).json()
    wait_for(c, job["id"], "failed", timeout=30)
    assert store.get(PoseRun, "orphan").status == "running"


def test_measure_calibrates_on_the_calibration_images_only(settings, monkeypatch):
    """Calibration images draw their invisible joints at 0.5, so their best threshold is 0.9;
    test images draw their visible joints at 0.5. Calibrated apart, every test joint falls under
    the threshold. Had the test images been in it, the threshold would be 0.5."""
    monkeypatch.setattr(pb, "missing", lambda cid, s: None)
    monkeypatch.setattr(pb, "verify", lambda cid, s: {})
    g = person(hidden=range(12, 18))
    samples = [{"id": f"s{i}", "bucket": "b", "split": "calibration" if i < 2 else "test", "path": (64 + i, 90),
                "size": (64 + i, 90), "persons": [g]} for i in range(5)]  # fmt: skip

    class Split:
        def __init__(self, d):
            pass

        def __call__(self, image, boxes=None):
            cal = image.size[0] < 66
            p = predicted(g, score=0.9 if cal else 0.5)
            for j in range(12, 18):
                p["body"][j][2] = 0.5 if cal else 0.1
            return [p]

    from PIL import Image

    monkeypatch.setattr(Image, "open", _Img)
    frozen = {"corpus_hash": "c", "annotations_version": "a", "samples": samples}
    summary, out = pb.measure("dwpose", settings, frozen, lambda f: None, lambda: None, {"dwpose": Split})
    assert summary["threshold"] == 0.9 and summary["calibration_f1"]["0.9"] == 1.0
    assert summary["metrics"]["images"] == 3 and summary["metrics"]["usable_recall"] == 0.0
    assert set(out) == {s["id"] for s in samples} and summary["latency"]["images"] == 5


class _Img:
    """Image.open stand-in: the 'path' is the size."""

    def __init__(self, size):
        self.size = size

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def convert(self, mode):
        from PIL import Image

        return Image.new("RGB", self.size)


def test_cancel_marks_the_current_and_later_runs_cancelled(pose_app, monkeypatch):
    c = pose_app
    f = frozen(c)
    gate = threading.Event()

    class Slow(Reader):
        def __call__(self, image, boxes=None):
            gate.wait(5)
            return super().__call__(image, boxes)

    # vitpose measured first: a cancelled re-run must not drop that measurement
    first = c.post(f"/comic-pose-benchmarks/{f['id']}/runs", json={"candidate_ids": ["vitpose"]}).json()
    wait_for(c, first["runs_job"]["job_id"], "done", timeout=60)
    bench = next(p for p in c.app.state.queue.pipelines.values() if p.name == "comic.pose_bench")
    monkeypatch.setitem(bench.readers, "dwpose", Slow)
    r = c.post(f"/comic-pose-benchmarks/{f['id']}/runs", json={"candidate_ids": ["dwpose", "vitpose", "bizarre"]}).json()
    job = r["runs_job"]["job_id"]
    wait_for(c, job, "running")
    running = {x["id"]: x for x in c.get(f"/comic-pose-benchmarks/{f['id']}").json()["report"]["candidates"]}
    assert running["vitpose"]["status"] == "running"  # a re-run in progress shows as such
    assert c.delete(f"/jobs/{job}").status_code in (200, 202)
    gate.set()
    wait_for(c, job, "cancelled")
    rows = {x["id"]: x for x in c.get(f"/comic-pose-benchmarks/{f['id']}").json()["report"]["candidates"]}
    assert rows["dwpose"]["status"] == "cancelled" and rows["dwpose"]["usable_recall"] is None
    assert rows["vitpose"]["status"] == "done" and rows["vitpose"]["usable_recall"] == 0.0 and rows["vitpose"]["run_id"] == next(
        x for x in first["report"]["candidates"] if x["id"] == "vitpose")["run_id"]
    # the excluded candidate stays excluded with its reason, not cancelled
    assert rows["bizarre"]["status"] == "excluded" and rows["bizarre"]["error"] is None and rows["bizarre"]["exclusion_reason"]


# --- phase 16: the pose library ------------------------------------------------------------------


def pose_person(n=18, x=0.5, spread=0.3, score=0.9):
    """control.extract's person with its first `n` body joints visible, spread down a column."""
    body = [[x + (j % 3 - 1) * 0.05, 0.1 + spread * j / 18, score if j < n else 0.0] for j in range(18)]
    return {"body": body, "face": [], "hands": []}


def entry(id, count=1, shot="full_body", action=(), revision=1):
    return PoseEntry(id=id, revision=revision, episode_id="e", source_artifact_id=1, keypoints=[], shot=shot,
                     action_tags=list(action), head_count=count, control_artifact_id=1)


def test_selection_filters_exact_head_count_and_near_shots():
    lib = [entry("a", 2), entry("b", 1, "wide"), entry("c", 1, "close_up"), entry("d", 3)]
    assert poses.select(lib, 1, "full_body", set()).id == "b"  # wide is one step from full body; close-up is not
    assert poses.select(lib, 2, "close_up", set()) is None  # the two-person pose is full body: too far
    assert poses.select(lib, 2, None, set()).id == "a"  # no shot: any
    assert poses.select(lib, 4, None, set()) is None


def test_selection_ranks_action_then_exact_shot_then_a_stable_id():
    lib = [entry("z", action=["running"]), entry("m", shot="cowboy", action=["running", "arms up"]), entry("b", shot="cowboy")]
    assert poses.select(lib, 1, "full_body", {"running", "arms up"}).id == "m"  # two tags beat an exact shot
    assert poses.select(lib, 1, "full_body", {"running"}).id == "z"  # a tie on tags: the exact shot
    lib += [entry("a", action=["running"])]
    assert poses.select(lib, 1, "full_body", {"running"}).id == "a"  # a full tie: the lowest id, in any order
    assert poses.select(list(reversed(lib)), 1, "full_body", {"running"}).id == "a"


def test_tags_count_and_suggestion():
    assert poses.tags("1girl, (Running:1.2), arms_up, running, ") == ["1girl", "running", "arms up"]
    assert poses.head_count(models.Panel(polygon=models.rect(0, 0, 1, 1), prompt="2girls, 1boy, park")) == 3
    p = models.Panel(polygon=models.rect(0, 0, 1, 1), prompt="1girl, running, park", leads=[1, 2], shot="cowboy")
    assert poses.head_count(p) == 2
    assert poses.suggested(p, models.Script()) == {"shot": "cowboy", "action_tags": ["running", "park"], "head_count": 2}
    # Past the library's eight: Auto finds no pose (no eight-person stand-in); a capture suggests eight.
    crowd = models.Panel(polygon=models.rect(0, 0, 1, 1), prompt="5girls, 4boys, running")
    assert poses.head_count(crowd) == 9 and poses.select([entry("a", 8)], poses.head_count(crowd), None, set()) is None
    assert poses.suggested(crowd, models.Script())["head_count"] == poses.MAX_PEOPLE


def test_transform_contains_and_centres_keeping_proportions():
    square = [{"body": [[0.0, 0.0, 1], [1.0, 1.0, 1], [0.5, 0.25, 0.1]], "face": [], "hands": []}]
    [p], t = poses.transform(square, (100, 100), (200, 100), "contain")
    assert p["body"] == [[0.25, 0.0, 1], [0.75, 1.0, 1], [0.5, 0.25, 0.1]] and t["scale"] == 1.0 and t["offset"] == [50.0, 0.0]
    [p], _ = poses.transform(square, (100, 100), (200, 100), "cover")  # fills the width: the top and bottom go
    assert p["body"][0] == [0.0, -0.5, 1] and p["body"][1] == [1.0, 1.5, 1]
    # One scale for both axes: a limb keeps its proportions in pixels.
    [p], _ = poses.transform([{"body": [[0.2, 0.2, 1], [0.4, 0.6, 1]], "face": [], "hands": []}], (300, 400), (832, 1248), "contain")
    (ax, ay, _), (bx, by, _) = p["body"]
    assert abs((bx - ax) * 832 / ((by - ay) * 1248) - (0.2 * 300) / (0.4 * 400)) < 1e-9


class FakeRtmw:
    """Stands in for preprocess.Rtmw: `found` for every image."""

    def __init__(self):
        self.found = [pose_person()]

    def __call__(self, image):
        return json.loads(json.dumps(self.found))


class AnimaT2I(FakeT2I):
    """The fake t2i with the real request model: controls are checked as Anima checks them."""

    Request = T2IAnimaRequest


class AnimaI2I(FakeI2I):
    Request = I2IAnimaRequest


@pytest.fixture
def lib_app(settings, fake):
    class World:
        t2i, i2i, rtmw = AnimaT2I(), AnimaI2I(), FakeRtmw()

    w = World()
    pipelines = registry(ComicRender(None, None, settings), w.t2i, w.i2i, FakeDetail(), ComicCrop(), ComicPoseCapture(),
                         ControlExtract(None, None, w.rtmw), fake)  # fmt: skip
    with TestClient(create_app(settings, pipelines, ModelRegistry({})), base_url="http://127.0.0.1") as c:
        w.c = c
        yield w


def rendered_panel(c, prompt="1girl, running, park", shot="full_body", **panel):
    """A one-page episode whose panel is rendered (one candidate, no face): (episode, panel id, image id)."""
    ep = new_episode(c, page_count=1)
    ep["pages"][0]["panels"][0].update(prompt=prompt, shot=shot, **panel)
    r = save(c, ep)
    assert r.status_code == 200, r.text
    ep = r.json()
    pid = ep["pages"][0]["panels"][0]["id"]
    r = render_panel(c, ep)
    assert r.status_code == 202, r.text
    assert wait_for(c, r.json()["job_id"], "done", "failed")["status"] == "done"
    ep = get(c, ep)
    return ep, pid, ep["pages"][0]["panels"][0]["image_id"]


def extracted(c, ep, image, panel=None):
    r = c.post("/comic-poses/extract", json={"episode_id": ep["id"], "source_artifact_id": image, "panel_id": panel})
    assert r.status_code == 202, r.text
    out = r.json()
    assert wait_for(c, out["job_id"], "done", "failed")["status"] == "done"
    [art] = c.get(f"/jobs/{out['job_id']}/artifacts").json()
    return out, art


def capture(c, ep, image, keypoints, shot="full_body", action=("running",), count=1, extraction=None):
    body = {"episode_id": ep["id"], "source_artifact_id": image, "extraction_id": extraction, "keypoints": keypoints,
            "tags": {"shot": shot, "action_tags": list(action), "head_count": count}}  # fmt: skip
    return c.post("/comic-poses/capture", content=json.dumps(body), headers={"content-type": "application/json"})


def test_capture_previews_the_extraction_then_saves_the_corrected_pose(lib_app):
    c = lib_app.c
    ep, pid, image = rendered_panel(c)
    out, art = extracted(c, ep, image, pid)
    assert out["extractor"]["mode"] == "assisted" and out["suggested"] == {"shot": "full_body", "action_tags": ["running", "park"], "head_count": 1}
    assert art["kind"] == "control" and art["pipeline"] == "control.extract"
    found = json.loads(art["request_json"])["keypoints"]
    assert c.get("/comic-poses").json() == []  # a preview joins nothing
    moved = json.loads(json.dumps(found))
    moved[0]["body"][0][0] = 0.3  # the user moved the nose
    r = capture(c, ep, image, moved, extraction=art["id"])
    assert r.status_code == 201, r.text
    e = r.json()
    assert (e["revision"], e["head_count"], e["shot"], e["action_tags"], e["corrected"]) == (1, 1, "full_body", ["running"], True)
    assert e["extractor"]["id"] == "rtmw" and e["extractor"]["extraction_id"] == art["id"] and e["keypoints"][0]["body"][0][0] == 0.3
    m = c.get(f"/artifacts/{e['control_artifact_id']}").json()
    assert (m["kind"], m["pipeline"], json.loads(m["parent_ids"]), m["width"], m["height"]) == ("control", "control.extract", [image], 64, 90)
    assert json.loads(m["request_json"])["keypoints"] == e["keypoints"]  # the map redraws exactly the saved points
    assert e["control_artifact_id"] in [a["id"] for a in c.get(f"/comics/{ep['id']}/assets").json()]  # an episode asset
    assert all(a["id"] != e["control_artifact_id"] for a in c.get("/artifacts").json()["items"])  # never the gallery
    # Saved as extracted: not corrected.
    assert not capture(c, ep, image, found, extraction=art["id"]).json()["corrected"]


def test_an_empty_or_thin_extraction_is_never_saved(lib_app):
    c = lib_app.c
    lib_app.rtmw.found = []
    ep, _, image = rendered_panel(c)
    _, art = extracted(c, ep, image)
    assert json.loads(art["request_json"])["keypoints"] == []  # the editor opens empty, to place by hand
    r = capture(c, ep, image, [], extraction=art["id"])
    assert r.status_code == 422 and "no one" in r.json()["detail"]
    r = capture(c, ep, image, [pose_person(n=3)])
    assert r.status_code == 422 and "at least 4" in r.json()["detail"]
    ok = capture(c, ep, image, [pose_person(n=4)])  # placed by hand
    assert ok.status_code == 201 and ok.json()["extractor"] == {"id": "manual", "mode": "manual"} and ok.json()["corrected"]


def test_invalid_keypoints_and_a_wrong_head_count_are_refused(lib_app):
    c = lib_app.c
    ep, _, image = rendered_panel(c)
    short = pose_person()
    short["body"] = short["body"][:17]
    nan = pose_person()
    nan["body"][2][0] = float("nan")
    for bad in ([short], [nan], [{**pose_person(), "face": [[0.5, 0.5, 1]]}], [{**pose_person(), "body": [[3, 0.5, 1]] * 18}]):
        assert capture(c, ep, image, bad).status_code == 422
    r = capture(c, ep, image, [pose_person()], count=2)
    assert r.status_code == 422 and "its tag says 2" in r.json()["detail"]
    assert capture(c, ep, image, [pose_person()], shot="medium").status_code == 422
    assert c.get("/comic-poses").json() == []


def test_only_the_episodes_rendered_images_are_captured(lib_app, settings):
    c = lib_app.c
    ep, pid, image = rendered_panel(c)
    other = new_episode(c)
    assert capture(c, other, image, [pose_person()]).status_code == 422  # another episode's
    buf = io.BytesIO()
    Image.new("RGB", (200, 280)).save(buf, "PNG")
    r = c.post(f"/comics/{ep['id']}/imports", files={"file": ("a.png", buf.getvalue(), "image/png")},
               data={"panel_id": pid, "expected_revision": str(get(c, ep)["revision"])})
    assert r.status_code == 200, r.text
    imported = r.json()["pages"][0]["panels"][0]["image_id"]
    r = capture(c, ep, imported, [pose_person()])
    assert r.status_code == 422 and "renders made" in r.json()["detail"]
    assert c.post("/comic-poses/extract", json={"episode_id": ep["id"], "source_artifact_id": imported}).status_code == 422
    # A continuation's crop only rescales its source (an import's, possibly): not a render either.
    store = c.app.state.store
    job = store.add(Job(pipeline="comic.render", request_json=json.dumps({"episode_id": ep["id"]}), status="done"))
    png = storage.encode_png(Image.new("RGB", (200, 280)), {})
    crop = store.add_artifact(Artifact(job_id=job.id, kind="image", pipeline="comic.crop", request_json="{}", width=200, height=280),
                              lambda id: storage.write_png(settings.data_dir, id, png))
    assert capture(c, ep, crop.id, [pose_person()]).status_code == 422
    assert c.post("/comic-poses/extract", json={"episode_id": ep["id"], "source_artifact_id": crop.id}).status_code == 422


def saved_pose(c, ep, image, **kw):
    r = capture(c, ep, image, kw.pop("keypoints", [pose_person()]), **kw)
    assert r.status_code == 201, r.text
    return r.json()


def test_an_auto_render_takes_the_matching_pose_as_an_anima_control(lib_app):
    c, t2i = lib_app.c, lib_app.t2i
    ep, _, image = rendered_panel(c)
    e = saved_pose(c, ep, image)
    saved_pose(c, ep, image, keypoints=[pose_person(), pose_person(x=0.2)], count=2, action=())  # a two-person pose: not this panel's
    ep2, pid2, _ = rendered_panel(c, prompt="1girl, running, beach")
    sent = t2i.requests[-1]
    stage = ep2["panels"][pid2]
    pose = stage["snapshot"]["pose"]
    assert pose["status"] == "applied" and pose["entry_id"] == e["id"] and pose["revision"] == 1 and "keypoints" not in pose
    assert pose["reason"].startswith("Auto: 1 of its 1 action tags (running)") and pose["transform"]["fit"] == "contain"
    # The exact map, in the request Anima validated, with the phase's defaults.
    assert sent["controls"] == [{"type": "pose", "map": pose["control_artifact_id"], "strength": 0.7, "start": 0.0, "end": 0.8}]
    assert stage["snapshot"]["controls"] == sent["controls"] and stage["pose"] == pose
    m = c.get(f"/artifacts/{pose['control_artifact_id']}").json()
    assert (m["kind"], m["pipeline"], json.loads(m["parent_ids"])) == ("control", "comic.pose_map", [e["control_artifact_id"]])
    assert [m["width"], m["height"]] == stage["snapshot"]["geometry"]["render_size"] == pose["transform"]["size"]
    assert pose["control_artifact_id"] in [a["id"] for a in c.get(f"/comics/{ep2['id']}/assets").json()]
    # The preview says the same before a render.
    [res] = c.post(f"/comics/{ep2['id']}/preview", json={"page": ep2["pages"][0]}).json()["resolved"].values()
    assert res["pose"]["entry_id"] == e["id"] and res["pose_error"] is None and len(res["pose"]["keypoints"][0]["body"]) == 18


def test_no_match_renders_without_a_pose_and_says_why(lib_app):
    c, t2i = lib_app.c, lib_app.t2i
    ep, _, image = rendered_panel(c)
    saved_pose(c, ep, image)
    ep2, pid2, _ = rendered_panel(c, prompt="2girls, talking, cafe")
    pose = ep2["panels"][pid2]["snapshot"]["pose"]
    assert pose["status"] == "no_match" and "No library pose shows 2 people at a shot near full body" in pose["reason"]
    assert t2i.requests[-1]["controls"] == [] and ep2["panels"][pid2]["status"] == "review"
    ep3, pid3, _ = rendered_panel(c, prompt="scenery, street", shot=None)
    assert "names no one" in ep3["panels"][pid3]["snapshot"]["pose"]["reason"]


def test_pin_and_off_override_auto(lib_app):
    c, t2i = lib_app.c, lib_app.t2i
    ep, _, image = rendered_panel(c)
    saved_pose(c, ep, image)
    b = saved_pose(c, ep, image, shot="close_up", action=("waving",))  # auto never takes it for a full-body panel
    ep2, pid2, _ = rendered_panel(c, pose={"mode": "pinned", "pose_id": b["id"], "pose_revision": 1, "strength": 1.1, "fit": "cover"})
    snap = ep2["panels"][pid2]["snapshot"]
    assert snap["pose"]["entry_id"] == b["id"] and snap["pose"]["reason"].startswith("Pinned") and snap["pose"]["transform"]["fit"] == "cover"
    assert t2i.requests[-1]["controls"][0]["strength"] == 1.1
    ep3, pid3, _ = rendered_panel(c, pose={"mode": "off"})
    assert ep3["panels"][pid3]["snapshot"]["pose"]["status"] == "off" and t2i.requests[-1]["controls"] == []
    # A pinned pose names its revision, and only a pinned one does.
    bad = new_episode(c, page_count=1)
    bad["pages"][0]["panels"][0]["pose"] = {"mode": "pinned", "pose_id": b["id"]}
    assert save(c, bad).status_code == 422


def test_a_changed_library_revision_keeps_old_renders_and_stops_a_stale_pin(lib_app):
    c = lib_app.c
    ep, _, image = rendered_panel(c)
    e = saved_pose(c, ep, image)
    ep2, pid2, _ = rendered_panel(c, pose={"mode": "pinned", "pose_id": e["id"], "pose_revision": 1})
    old_map = ep2["panels"][pid2]["snapshot"]["pose"]["control_artifact_id"]
    moved = json.loads(json.dumps(e["keypoints"]))
    moved[0]["body"][4][1] = 0.9
    assert c.put(f"/comic-poses/{e['id']}", json={"expected_revision": 2, "keypoints": moved}).status_code == 409
    r = c.put(f"/comic-poses/{e['id']}", json={"expected_revision": 1, "keypoints": moved})
    assert r.status_code == 200, r.text
    e2 = r.json()
    assert e2["revision"] == 2 and e2["corrected"] and e2["control_artifact_id"] != e["control_artifact_id"]
    assert c.get(f"/artifacts/{e['control_artifact_id']}").status_code == 200  # the old map stays
    # The earlier render keeps the map it was drawn with, and is not stale for it.
    ep2 = get(c, ep2)
    assert ep2["panels"][pid2]["snapshot"]["pose"]["control_artifact_id"] == old_map and ep2["panels"][pid2]["status"] == "review"
    # Rendering the pinned panel again is refused until it is pinned to the new revision.
    r = render_panel(c, ep2, panel=pid2)
    assert r.status_code == 422 and "changed since it was pinned (revision 1 → 2)" in r.json()["detail"]
    [res] = c.post(f"/comics/{ep2['id']}/preview", json={"page": ep2["pages"][0]}).json()["resolved"].values()
    assert "pin it again" in res["pose_error"]
    ep2["pages"][0]["panels"][0]["pose"]["pose_revision"] = 2
    ep2 = save(c, ep2).json()
    assert ep2["panels"][pid2]["status"] == "stale"  # the pin is a render input
    r = render_panel(c, ep2, panel=pid2)
    assert r.status_code == 202 and wait_for(c, r.json()["job_id"], "done")["status"] == "done"
    new = get(c, ep2)["panels"][pid2]["snapshot"]["pose"]
    assert new["revision"] == 2 and new["control_artifact_id"] not in (old_map, None)
    # Deleting the entry keeps every map; a pinned panel then says so.
    assert c.delete(f"/comic-poses/{e['id']}", params={"expected_revision": 1}).status_code == 409
    assert c.delete(f"/comic-poses/{e['id']}", params={"expected_revision": 2}).status_code == 204
    assert all(c.get(f"/artifacts/{i}").status_code == 200 for i in (old_map, new["control_artifact_id"], e2["control_artifact_id"]))
    r = render_panel(c, get(c, ep2), panel=pid2)
    assert r.status_code == 422 and "deleted" in r.json()["detail"]


def test_tags_change_as_a_revision_and_filter_the_library(lib_app):
    c = lib_app.c
    ep, _, image = rendered_panel(c)
    e = saved_pose(c, ep, image)
    saved_pose(c, ep, image, keypoints=[pose_person(), pose_person(x=0.2)], count=2)
    assert [x["head_count"] for x in c.get("/comic-poses", params={"head_count": 2}).json()] == [2]
    assert c.get("/comic-poses", params={"shot": "bust"}).json() == []
    r = c.put(f"/comic-poses/{e['id']}", json={"expected_revision": 1, "tags": {"shot": "bust", "action_tags": ["Arms_Up"], "head_count": 1}})
    assert r.status_code == 200 and (r.json()["revision"], r.json()["shot"], r.json()["action_tags"]) == (2, "bust", ["arms up"])
    assert r.json()["control_artifact_id"] == e["control_artifact_id"]  # the points did not change: nor does the map
    r = c.put(f"/comic-poses/{e['id']}", json={"expected_revision": 2, "tags": {"shot": "bust", "head_count": 2}})
    assert r.status_code == 422 and "its tag says 2" in r.json()["detail"]


def test_controls_merge_up_to_three_and_overflow_is_refused_before_queueing(lib_app):
    c, t2i = lib_app.c, lib_app.t2i
    ep, _, image = rendered_panel(c)
    saved_pose(c, ep, image)
    job = c.post("/jobs", json={"pipeline": "control.extract", "request": {"source": image, "type": "pose", "keypoints": []}}).json()
    wait_for(c, job["id"], "done")
    [m] = c.get(f"/jobs/{job['id']}/artifacts").json()
    two = [{"type": "depth", "map": m["id"]}, {"type": "any", "map": m["id"], "strength": 0.5}]
    ep2, pid2, _ = rendered_panel(c, controls=two)
    sent = t2i.requests[-1]["controls"]
    assert [x["type"] for x in sent] == ["pose", "depth", "any"] and sent[2]["strength"] == 0.5
    jobs = len(c.get("/jobs").json())
    ep2["pages"][0]["panels"][0]["controls"] = [*two, {"type": "depth", "map": m["id"]}]
    ep2 = save(c, ep2).json()
    r = render_panel(c, ep2, panel=pid2)
    assert r.status_code == 422 and "make 4 controls" in r.json()["detail"] and len(c.get("/jobs").json()) == jobs
    [res] = c.post(f"/comics/{ep2['id']}/preview", json={"page": ep2["pages"][0]}).json()["resolved"].values()
    assert "make 4 controls" in res["pose_error"]
    ep2["pages"][0]["panels"][0]["pose"] = {"mode": "off"}
    assert render_panel(c, save(c, ep2).json(), panel=pid2).status_code == 202  # three maps, no pose


def test_a_continuation_takes_the_pose_too(lib_app):
    c, i2i = lib_app.c, lib_app.i2i
    ep, _, image = rendered_panel(c)
    saved_pose(c, ep, image)
    ep = new_episode(c, page_count=1)
    page = ep["pages"][0]
    first = page["panels"][0]
    first.update(prompt="1girl, running", polygon=models.rect(0.05, 0.05, 0.9, 0.4), shot="full_body")
    second = {"id": str(uuid.uuid4()), "order": 1, "polygon": models.rect(0.05, 0.5, 0.9, 0.4), "prompt": "1girl, running, smile",
              "shot": "full_body", "continues_from": first["id"]}  # fmt: skip
    page["panels"].append(second)
    ep = save(c, ep).json()
    for pid in (first["id"], second["id"]):
        r = render_panel(c, get(c, ep), panel=pid)
        assert r.status_code == 202, r.text
        assert wait_for(c, r.json()["job_id"], "done")["status"] == "done"
    pose = get(c, ep)["panels"][second["id"]]["snapshot"]["pose"]
    assert i2i.requests[-1]["controls"][0] == {"type": "pose", "map": pose["control_artifact_id"], "strength": 0.7, "start": 0.0, "end": 0.8}


def test_the_default_pose_keeps_older_hashes_and_a_pose_edit_stales():
    p = models.Panel(polygon=models.rect(0, 0, 1, 1), prompt="1girl")
    sc, es = models.Script(), models.EpisodeSettings()
    page = models.Page(index=0, side="left", panels=[p])
    before = service.input_hash(p, sc, es, [page])
    older = {k: v for k, v in p.model_dump().items() if k not in ("pose", "controls")}
    assert models.Panel.model_validate(older) == p  # a phase 15 panel reads as the default pose, no maps
    q = p.model_copy(update={"pose": models.PanelPose(strength=0.9)})
    moved = page.model_copy(update={"panels": [q]})
    assert service.input_hash(q, sc, es, [moved]) != before
    assert service.page_hash(page, es) == service.page_hash(moved, es)  # the page shows the same

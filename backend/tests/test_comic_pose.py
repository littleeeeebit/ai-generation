"""Phase 15: the anime pose benchmark. Metrics on synthetic persons; the app end to end with a fake
t2i and fake readers standing in for the extractors."""

import json
import threading
from typing import ClassVar

import pytest
from conftest import wait_for
from fastapi.testclient import TestClient
from test_comic import FakeT2I

from studio.api.app import create_app
from studio.comic import pose_benchmark as pb
from studio.engine.registry import ModelRegistry
from studio.jobs.store import PoseRun
from studio.pipelines.base import registry
from studio.recipes.comic import ComicPoseBench, ComicPoseSamples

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

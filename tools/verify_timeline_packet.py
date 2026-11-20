"""Check the registered timeline runs and their execution trees against the round candidate."""

import argparse
import hashlib
import json
import re
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PACKET = "docs/verification/evidence/panorama-timeline"
TESTS = ["backend/tests/test_panorama_timeline.py", "backend/tests/test_timeline_evidence.py"]
INPUTS = ["backend", "frontend", "tools", "assets", "docs/lab", "requirements.txt", "verification.json", ".gitattributes"]
DIGEST = re.compile("[0-9a-f]{64}")


def selected(paths, catalog):
    patterns = {p for flow in catalog if flow["id"].startswith("panorama-timeline-") for p in flow["paths"]}
    patterns.update([*TESTS, PACKET + "/*", "docs/verification/panorama-timeline.md", "verification.json"])
    return any(fnmatchcase(path, pattern) for path in paths for pattern in patterns)


def video(output, size, audio):
    assert output["artifact"] > 0 and DIGEST.fullmatch(output["sha256"])
    streams = {s["codec_type"]: s for s in output["streams"]}
    v = streams["video"]
    assert (v["codec_name"], v["width"], v["height"], v["r_frame_rate"], int(v["nb_read_frames"])) == ("h264", *size, "24/1", 124)
    if audio:
        assert streams["audio"]["codec_name"] == "aac" and int(streams["audio"]["nb_read_frames"]) > 0


def verify_host(r, flow):
    head = r["head"]
    desktop = flow["kind"] == "desktop"
    assert re.fullmatch("[0-9a-f]{40}", head) and head == r["build_head"]
    assert flow["id"] == r["flow"] == "panorama-timeline-" + flow["kind"]
    assert r["environment_id"] and r["test_scope"] and r["browser_tool"] == "playwright-chromium"
    ident, stages = r["identity"], r["measurements"]
    assert ident["closed"] and ident["backend_pid"] > 0 and ident["os"] and ident["python"]
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+", ident["api"]) and ident["scratch"]
    if desktop:
        assert DIGEST.fullmatch(ident["native_sha256"])
    else:
        assert ident["restarted_pid"] > 0 and ident["restarted_pid"] != ident["backend_pid"]
    assertions = flow["assertions"]
    assert set(stages) == {a["id"] for a in assertions}
    assert [{k:o[k] for k in ("id", "expected")} for o in r["observations"]] == assertions
    assert all(o["pass"] is True and json.loads(o["actual"]) == stages[o["id"]] for o in r["observations"])
    assert [a["action"] for a in r["actions"]] == [a["id"] for a in assertions]
    editor = stages["editor"]
    build = editor["build"]
    assert build["head"] == head and build["desktop"] is desktop and build["browser"] and DIGEST.fullmatch(build["bundle"])
    for stage in stages.values():
        assert stage["build"] == build and stage["head"] == head and stage["environment_id"] == r["environment_id"]
        assert stage["host"] == ident["api"] and stage["errors"] == [] and stage["requests"]
    assert r["requests"] == [row for stage in stages.values() for row in stage["requests"]]
    assert all(200 <= row["status"] < 300 for row in r["requests"])
    routes = {(row["method"], row["url"]) for row in r["requests"]}
    assert ("POST", "/uploads") in routes and ("POST", f"/panoramas/{editor['scene']}/video") in routes
    sources = {s["name"]:s for s in r["sources"]}
    assert set(sources) == {"arcade", "platform", "promenade"}
    for s in sources.values():
        assert s["video"]["parent"] == s["anima"]["artifact"] and DIGEST.fullmatch(s["video"]["sha256"])
    source = sources["arcade" if desktop else "platform"]["video"]
    assert editor["source"]["sha256"] == source["sha256"] and editor["source"]["parents"] == [source["parent"]]
    frames = editor["displayed"]
    assert editor["source"]["fps"] == 24 and editor["source"]["frames"] == 124
    assert frames == sorted(set(frames)) and len(frames) >= 3 and (frames[0], frames[-1]) == (7, 123)
    assert stages["preview"]["scene"] == editor["scene"] and stages["preview"]["detachedFrame"] == 3
    assert [o["projection"] for o in editor["outputs"]] == ["perspective", 180, 360]
    assert len({o["job"] for o in editor["outputs"]}) == 3
    for o in editor["outputs"]:
        size = (640 if o["projection"] == 180 else 1280, 640)
        video(o["output"], size, audio=True)
        assert o["media"][:2] == list(size) and abs(o["media"][2]*24 - 124) < .01
        assert ("GET", f"/jobs/{o['job']}/artifacts") in routes
    if desktop:
        depth, cross = stages["depth"], stages["crossview"]
        assert depth["depthFrames"] == 124 and depth["fps"] == 24
        assert depth["source"] == cross["source"] == sources["promenade"]["video"]["sha256"]
        request = cross["request"]
        assert (request["width"], request["height"], request["frames"]) == (960, 544, 124)
        assert cross["output"]["parents"] == [request["source"], request["guide"]]
        assert request["source"] != request["guide"] == cross["guide"]["artifact"]
        video(cross["guide"], (968, 544), audio=False)
        video(cross["output"], (960, 544), audio=True)
        assert ("POST", "/jobs") in routes and ("POST", "/panoramas/import") in routes
    else:
        cancel, retry = stages["cancel"], stages["retry"]
        assert cancel["id"] == retry["scene"] == editor["scene"] and cancel["job"] == retry["interrupted"]
        assert cancel["cancelledArtifacts"] == retry["interruptedArtifacts"] == 0 and retry["identicalRequest"]
        assert len({cancel["cancelled"], cancel["job"], retry["retried"]}) == 3
        video(retry["output"], (1280, 640), audio=True)


def equivalent(head, candidate):
    assert re.fullmatch("[0-9a-f]{40}", head)
    subprocess.run(["git", "--no-replace-objects", "merge-base", "--is-ancestor", head, candidate], cwd=REPO, check=True)
    subprocess.run(["git", "--no-replace-objects", "diff", "--quiet", head, candidate, "--", *INPUTS], cwd=REPO, check=True)


def check(candidate):
    def read(path):
        return json.loads(subprocess.check_output(["git", "--no-replace-objects", "show", f"{candidate}:{path}"], cwd=REPO))

    catalog = {f["id"]:f for f in read("verification.json")["flows"]}
    lab = read(f"{PACKET}/lab.json")
    entries = [f"{lab['run']}-browser/{surface}/receipt.json" for surface in ("browser", "desktop")]
    assert sorted(lab["browser_evidence"]) == entries and re.fullmatch(r"[\w-]+", lab["run"])
    receipts = []
    for surface, entry in zip(("browser", "desktop"), entries, strict=True):
        receipt = read(f"{PACKET}/{entry}")
        equivalent(receipt["head"], candidate)
        verify_host(receipt, catalog["panorama-timeline-" + surface])
        receipts.append(receipt)
        print(f"{receipt['flow']} {receipt['head']}: {len(receipt['requests'])} API responses; {', '.join(receipt['measurements'])}")
    assert receipts[0]["sources"] == receipts[1]["sources"] and receipts[0]["identity"]["scratch"] != receipts[1]["identity"]["scratch"]
    for identity in (lab["source"], lab["reported_by"]):
        assert identity["dirty"] == []
        equivalent(identity["head"], candidate)
        for path, oid in identity["code"].items():
            actual = subprocess.check_output(["git", "--no-replace-objects", "rev-parse", identity["head"] + ":" + path], cwd=REPO)
            assert actual.decode().strip() == oid
    from lab import digest
    programme = read(f"{PACKET}/seam-programme.json")
    assert digest(programme) == lab["manifest_sha256"] == lab["lock"]["manifest_sha256"]
    assert lab["denominator"] == lab["counts"]["passed"] == 6
    trials = {t["case"]: t for t in lab["trials"] if t["status"] == "passed" and t["metrics"]["job"] > 0}
    comparisons = read(f"{PACKET}/seams.json")
    assert set(trials) == {f"video-strips-{strip}-{s['name']}" for s in receipts[0]["sources"] for strip in (16,64)}
    for source in receipts[0]["sources"]:
        row = comparisons[source["name"]]
        workload = programme["workloads"]["animated-seam-" + source["name"]]
        assert workload["panorama"]["assets"]["subject"]["sha256"] == source["video"]["sha256"]
        assert len(row) == 2 and row[0]["frames_sha256"] == row[1]["frames_sha256"]
        for strip, sample in zip((16, 64), row, strict=True):
            metrics = trials[f"video-strips-{strip}-{source['name']}"]["metrics"]
            assert sample["job"] == metrics["job"] and [sample["artifact"]] == metrics["artifacts"]
            assert sample["frames"] == sample["distinct_frames"] == 124 and DIGEST.fullmatch(sample["frames_sha256"])
    print(f"{candidate}: both editor builds, isolated API requests and six measured walking-video seam trials passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", nargs="?", default="HEAD")
    parser.add_argument("--measure-seams", type=Path, help="Inspect the six encoded outputs of a completed lab run")
    args = parser.parse_args()
    if args.measure_seams:
        from imageio_ffmpeg import get_ffmpeg_exe

        run = args.measure_seams.resolve()
        report = json.loads((run / "results" / (run.name + ".json")).read_bytes())
        comparisons = {}
        for trial in sorted(report["trials"], key=lambda t: t["case"]):
            metrics = trial["metrics"]
            filename, = metrics["files"]
            path = (run / filename).resolve()
            assert path.is_relative_to(run / "outputs") and trial["status"] == "passed"
            hashes = subprocess.check_output([get_ffmpeg_exe(), "-v", "error", "-i", str(path), "-map", "0:v:0",
                                              "-f", "framehash", "-hash", "sha256", "-"]).decode()
            frames = [line.split(",")[-1].strip() for line in hashes.splitlines() if not line.startswith("#")]
            assert len(frames) == len(set(frames)) == 124 and all(DIGEST.fullmatch(h) for h in frames)
            comparisons.setdefault(trial["case"].rsplit("-", 1)[1], []).append(dict(
                job=metrics["job"], artifact=metrics["artifacts"][0], frames=len(frames), distinct_frames=len(set(frames)),
                frames_sha256=hashlib.sha256("".join(frames).encode("ascii")).hexdigest()))
        assert len(comparisons) == 3 and all(len(pair) == 2 and pair[0]["frames_sha256"] == pair[1]["frames_sha256"]
                                             for pair in comparisons.values())
        (run / "results/seams.json").write_text(json.dumps(comparisons, indent=2) + "\n", encoding="utf-8")
        print("All six outputs contained 124 distinct frames. Every pair matched frame for frame.")
    else:
        check(args.candidate)

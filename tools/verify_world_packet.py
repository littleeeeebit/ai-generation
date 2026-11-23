"""Validate retained World observations against the measured and proposed Git trees."""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import zipfile
from fnmatch import fnmatchcase
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REVIEW_RUN = "world-freefield-h3-reader-20261123"
REVIEW_ARCHIVE = Path("results/panorama-world") / REVIEW_RUN / f"{REVIEW_RUN}.zip"
PACKET = Path("artifacts/review") / REVIEW_ARCHIVE
WORLD_RESULTS = PACKET.parent.parent.as_posix()
REPORT = "docs/verification/panorama-world.md"
FORMER_PACKET = "docs/verification/evidence/panorama-world"
FOCUSED = [f"backend/tests/test_{name}.py" for name in (
    "panorama_rollback", "panorama_world", "panorama_api", "panorama_generation",
    "image_benchmark", "world_evidence",
)]
PATTERNS = ("backend/studio/*panorama*", "backend/studio/api/panorama.py", "backend/studio/jobs/store.py",
            "backend/studio/engine/qwen21*", "backend/tests/test_panorama*", *FOCUSED,
            "assets/panorama/world-fixtures/*", "docs/lab/panorama-world*", "docs/lab/character-scenes.json",
            "docs/lab/video-character-scenes.json", "tools/*world*", "tools/image_benchmark.py", "tools/generate_benchmark_scenes.mjs",
            "frontend/src/Panorama*", "verification.json", "tools/verify_round.py", "tools/verify_dialogue_local.py",
            FORMER_PACKET + "/*", WORLD_RESULTS + "/*", REPORT)
DIGEST = re.compile("[0-9a-f]{64}")
# These three tools produce or validate Freefield evidence only. Neither Panorama host imports them.
FREEFIELD_ONLY = [":(exclude)tools/" + name for name in ("measure_freefield_memory.py", "verify_freefield_packet.py",
                                                       "pack_freefield_results.py")]


def selected_paths(paths):
    return any(fnmatchcase(path, pattern) for path in paths for pattern in PATTERNS)


def verify_host(receipt, surface):
    head, sources = receipt["head"], receipt["sources"]
    assert re.fullmatch("[0-9a-f]{40}", head) and receipt["build_head"] == head
    assert receipt["flow"] == "panorama-world-" + surface and receipt["browser_tool"] == "playwright-chromium"
    assert receipt["environment_id"] and receipt["test_scope"] and receipt["actions"] and receipt["requests"]
    names = [s["name"] for s in sources]
    assert len(names) == len(set(names)) == 3 and len({s[k]["sha256"] for s in sources for k in ("moss", "anima")}) == 6
    assert [s["name"] for s in receipt["scenes"]] == names
    observed = receipt["measurements"]
    identity = observed["identity"]
    build = identity["build"]
    assert identity["closed"] and identity["port"] > 0 and identity["backend_pid"] > 0
    assert build["desktop"] is (surface == "desktop") and build["browser"] and build["head"] == head
    assert DIGEST.fullmatch(build["bundle"]) and (surface == "browser" or DIGEST.fullmatch(identity["native_sha256"]))
    assert [r["scene"] for r in observed["reshoot"]] == names
    for r, scene in zip(observed["reshoot"], receipt["scenes"], strict=True):
        assert scene["build"] == build and scene["reopened"] and scene["actions"] and scene["requests"]
        assert ["/panoramas/world-assets", 422] in scene["requests"] and "Missing World asset" in scene["missing"]["detail"]
        assert all(DIGEST.fullmatch(v) for v in scene["hashes"].values())
        assert r["reconstruction_job"] == scene["reconstructed"]["job"] and r["completion_job"] == scene["completed"]["job"]
        assert r["moved_pixels"] > 0 and 0 < r["filled_changed"] <= r["missing"] < r["pixels"] and not r["masked"]
        req = scene["reconstructed"]["params"]
        edit = scene["completed"]["params"]
        assert req["resolution_level"] == 9 and req["valid_pixels"] > 0 and req["geometry"].endswith(".npz")
        assert req["scene_id"] == scene["scene"] == edit["scene_id"] and req["source"] == edit["reference"]
        assert (edit["mode"], edit["steps"], edit["seed"], edit["adapter_strength"], edit["mask"]) == ("anyangle", 25, 1234, 1, None)
    poses = ["original", "yaw", "translated"] + (["framed"] if surface == "desktop" else [])
    assert [(p["scene"], p["pose"]) for p in observed["camera"]] == [(name, pose) for name in names for pose in poses]
    for p in observed["camera"]:
        assert p["pixels"] > 0 and 0 <= p["coverage_disagreement"] <= .0001 * p["pixels"]
        assert 0 <= p["overlap_rgb_mae"] <= .05 and 0 <= p["overlap_rgb_p99"] <= 1


def read_packet(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Review archive checksum differs at {path}")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def review_artifact(repo, relative):
    if mount := os.environ.get("WIKI_VERIFICATION_ARTIFACTS"):
        return Path(mount) / relative
    relative = Path("artifacts/review") / relative
    if (repo / relative).exists():
        return repo / relative
    # Ignored review results are normally held in the main worktree.
    listing = subprocess.check_output(["git", "--no-replace-objects", "worktree", "list", "--porcelain", "-z"], cwd=repo)
    main = listing.split(b"\0", 1)[0].removeprefix(b"worktree ")
    return Path(main.decode()) / relative


def review_files(repo, candidate, label, report_path, archive_path, output_paths, packet=None):
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=repo)

    candidate = git("rev-parse", "--verify", candidate + "^{commit}").decode().strip()
    names = git("ls-tree", "-rz", "--name-only", candidate).decode("utf-8", "surrogateescape").split("\0")
    tracked = [p for p in names if any(fnmatchcase(p, pattern) for pattern in output_paths)]
    if tracked:
        raise ValueError(f"{label} run output is tracked in {candidate}: {', '.join(tracked)}")
    if packet is None:
        packet = review_artifact(repo, archive_path)
    report = git("show", f"{candidate}:{report_path}").decode()
    expected, = re.findall(r"^Review archive SHA-256 `([0-9a-f]{64})`\.$", report, re.MULTILINE)
    files = read_packet(packet, expected)
    print(f"{label} review archive: {len(files)} files, SHA-256 {expected}")
    return files


def check(candidate, packet=None):
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=REPO)

    def equivalent(head, paths):
        assert re.fullmatch("[0-9a-f]{40}", head)
        git("merge-base", "--is-ancestor", head, candidate)
        changed = git("diff", "--name-only", head, candidate, "--", *paths).decode().splitlines()
        if changed:
            raise ValueError(f"Measured inputs changed since {head}: {changed}")

    candidate = git("rev-parse", "--verify", candidate + "^{commit}").decode().strip()
    files = review_files(REPO, candidate, "World", REPORT, REVIEW_ARCHIVE,
                         (FORMER_PACKET + "/*", WORLD_RESULTS + "/*"), packet)
    catalog = {f["id"]: f for f in json.loads(git("show", f"{candidate}:verification.json"))["flows"]}
    sources = None
    for surface in ("browser", "desktop"):
        r = json.loads(files[surface + ".json"])
        verify_host(r, surface)
        # The registered hosts execute the app and fixtures. Pytest cases run separately on the candidate.
        equivalent(r["head"], ["backend", "tools", "frontend", "assets",
                                "requirements.txt", ".gitattributes", "verification.json", "docs/lab",
                                ":(exclude,glob)backend/tests/test_*.py",
                                ":(exclude)tools/verify_world_packet.py", ":(exclude)tools/verify_timeline_packet.py",
                                ":(exclude)tools/verify_panorama_timeline.mjs", *FREEFIELD_ONLY,
                                ":(exclude)docs/lab/results/panorama-women-walking-20261120.json"])
        if sources is not None:
            assert sources == r["sources"]
        sources = r["sources"]
        flow = catalog[r["flow"]]
        assert flow["kind"] == surface
        assert [{k: v for k, v in o.items() if k in ("id", "expected")} for o in r["observations"]] == flow["assertions"]
        assert all(o["pass"] is True and json.loads(o["actual"]) == r["measurements"][o["id"]] for o in r["observations"])
        for image in ("comparison", "upstream-comparison"):
            assert hashlib.sha256(files[f"{surface}-{image}.jpg"]).hexdigest() == r["exhibits"][image]
        print(f"{r['flow']} at {r['head']}: {len(r['requests'])} API observations, {len(r['measurements']['camera'])} camera comparisons")
    lab = json.loads(files["lab.json"])
    assert not lab["source"]["dirty"] and not lab["reported_by"]["dirty"]
    equivalent(lab["reported_by"]["head"], ["tools/lab.py"])
    for identity in (lab["source"], lab["reported_by"]):
        for path, oid in identity["code"].items():
            assert git("rev-parse", identity["head"] + ":" + path).decode().strip() == oid
    equivalent(lab["source"]["head"], ["backend/studio", "frontend", "requirements.txt", "assets/panorama",
                "tools/lab.py", "tools/image_benchmark.py", "tools/generate_benchmark_scenes.mjs", "docs/lab",
                ":(exclude)docs/lab/results/panorama-women-walking-20261120.json"])
    assert lab["host"]["gpu"]["memory_gib"] == 10 and lab["denominator"] == lab["counts"]["passed"] == 9
    names = [s["name"] for s in sources]
    assert {t["case"] for t in lab["trials"]} == {f"world-{work}-{n}" for work in ("render", "reconstruct", "anyangle") for n in names}
    for t in lab["trials"]:
        m = t["metrics"]
        assert t["status"] == "passed" and 0 < m["device_peak_used_gib"] <= 10 and m["artifacts"] and m["job"]
    manifest = json.loads(files["inputs.json"])
    from lab import digest
    assert manifest["sources"] == sources and digest(manifest["programme"]) == lab["manifest_sha256"]
    assert hashlib.sha256(files["lab-comparison.jpg"]).hexdigest() == manifest["comparison_sha256"]
    for trial in lab["trials"]:
        sample = manifest["outputs"][trial["case"]]
        assert [sample["artifact"]] == trial["metrics"]["artifacts"] and DIGEST.fullmatch(sample["sha256"])
        assert sample["size"] == manifest["programme"]["workloads"][trial["workload"]]["contract"]["size"]
    workloads = manifest["programme"]["workloads"]
    for s in sources:
        name = s["name"]
        for surface in ("browser", "desktop"):
            case = next(c for c in json.loads(files[surface + ".json"])["scenes"] if c["name"] == name)
            for work in ("render", "reconstruct"):
                assert workloads[f"world-{work}-{name}"]["panorama"]["assets"]["original"]["sha256"] == case["hashes"]["input"]
        moss, redraw = [manifest["jobs"][s["name"] + "-" + pipeline] for pipeline in ("t2i.moss", "i2i.anima")]
        assert moss["artifact"] == s["moss"]["artifact"] == redraw["parent"] and redraw["artifact"] == s["anima"]["artifact"]
        assert moss["request"]["steps"] == 50 and moss["request"]["variant"] == "base"
        assert redraw["request"]["steps"] == 30 and redraw["request"]["strength"] == .6
    print(f"{candidate}: 2 host receipts, 3 source pairs and 9 measured {lab['host']['gpu']['name']} trials")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", nargs="?", default="HEAD")
    parser.add_argument("--packet", type=Path, help="World review archive supplied by the execution owner")
    args = parser.parse_args()
    check(args.candidate, args.packet)

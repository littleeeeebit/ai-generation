"""Verify Freefield's retained app outputs and measurements, and the candidate browser execution."""
import csv
import hashlib
import io
import json
import re
import subprocess
import zipfile
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path

from PIL import Image

from verify_world_packet import REPO, review_artifact

CATALOG = "docs/verification/freefield-executions.json"
ARCHIVE = Path("results/freefield/catalogue-images-v1.zip")
TESTS = ["backend/tests/test_freefield.py", "backend/tests/test_image_benchmark.py",
         "backend/tests/test_fetch_models.py", "backend/tests/test_freefield_evidence.py"]
RUNTIME = ["backend/studio", "backend/pyproject.toml", "frontend", "requirements.txt", "docs/lab/inventory.json",
           "docs/lab/freefield.manifest.json", "docs/lab/freefield.manifest.lock.json", "tools/lab.py",
           "tools/image_benchmark.py", "tools/generate_benchmark_scenes.mjs", "tools/verify_freefield.mjs"]
PATTERNS = [*(p + "/*" if p in ("backend/studio", "frontend") else p for p in RUNTIME),
            "tools/*freefield*", "tools/fetch_models.py", "tools/verify_round.py", "verification.toml",
            "verification.json", "docs/verification/freefield*", *TESTS]


def selected(paths):
    return any(fnmatchcase(p, pattern) for p in paths for pattern in PATTERNS)


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=REPO)


def forms_match(forms, inventory):
    apps = inventory["freefield"]["apps"]
    all_ids = {a["id"] for a in [*apps, *inventory["smoke"]["freefield"]]}
    stages = {w["id"] for app in apps if (w := (app.get("prerequisite_image") or {}).get("workflow"))}
    assert sorted(forms["seen"]) == sorted(all_ids) and sorted(forms["stages"]) == sorted(stages)
    assert forms["instance"] and forms["errors"] == []
    return {a["id"] for a in apps if a["owner"] == "image"} | stages


def verify_browser(r, head, inventory, png):
    forms, job = r["forms"], r["job"]
    forms_match(forms, inventory)
    assert r["head"] == forms["head"] == head and re.fullmatch("[0-9a-f]{64}", forms["bundle"])
    assert forms["bundles"] == {"qwen2509-configs": 7, "z-image-configs": 5, "krea2-vae-config": 1, "moss-configs": 7}
    assert r["environment"] and r["platform"] and r["python"] and forms["browser"]
    assert r["backend_pid"] > 0 and re.fullmatch(r"http://127\.0\.0\.1:\d+", r["api"])
    assert "RTX 3080" in r["gpu"] and "10240 MiB" in r["gpu"]
    assert job["instance"] == forms["instance"] and job["entry"] == "z-image" and job["desktop"] is False
    assert job["job"] > 0 and job["artifact"] > 0 and job["timings"]["total"] > 0 and job["request"]["model_sha256"]
    output, = job["outputs"]
    assert output["id"] == job["artifact"] and output["sha256"] == job["sha256"] == hashlib.sha256(png).hexdigest()
    with Image.open(io.BytesIO(png)) as image:
        assert image.format == "PNG" and image.size == (output["width"], output["height"])
        image.verify()


def verify_sample(archive, prefix, entry, sample, revision, count, locked_hashes):
    r = json.loads(archive.read(prefix + "/receipt.json"))
    assert r["entry"] == entry and r["instance"] and r["request"]["upstream"] == revision
    pins = r["request"]["model_sha256"]
    hashes = set(pins.values()) if isinstance(pins, dict) else {pins}
    assert hashes and hashes <= locked_hashes
    assert r["parents"] == sample["parents"] and r["job"] == sample["job"] > 0
    outputs = sample["outputs"]
    assert len(outputs) == count and len({o["artifact"] for o in outputs}) == count
    assert r["artifact"] == outputs[0]["artifact"] and r["sha256"] == outputs[0]["sha256"]
    observed = r.get("outputs")
    if observed is not None:
        assert [(o["id"], o["sha256"]) for o in observed] == [(o["artifact"], o["sha256"]) for o in outputs]
    pixels = set()
    for n, item in enumerate(outputs, 1):
        name = "output.png" if n == 1 else f"output-{n}.png"
        data = archive.read(prefix + "/" + name)
        assert hashlib.sha256(data).hexdigest() == item["sha256"]
        with Image.open(io.BytesIO(data)) as image:
            assert image.format == "PNG" and list(image.size) == item["size"]
            if entry == "remove-bg":
                assert image.mode == "RGBA" and image.getchannel("A").getextrema() == (0, 255)
            pixels.add(hashlib.sha256(image.tobytes()).digest())
    assert len(pixels) == count
    return r["instance"], r["job"]


def memory_results(archive):
    def rows(name):
        return list(csv.DictReader(io.StringIO(archive.read("performance/" + name).decode())))
    def compare(folder, name, ids):
        readings = rows(name)
        result = []
        for scene, job in zip(("greenhouse", "observatory", "ferry"), ids, strict=True):
            prefix = f"performance/{folder}/{scene}"
            r = json.loads(archive.read(prefix + "/receipt.json"))
            body = archive.read(prefix + "/output.png")
            assert r["job"] == job and r["entry"] == "chameleon-still" and hashlib.sha256(body).hexdigest() == r["sha256"]
            source = r["sources"]["image"]
            assert source["artifact"] == r["request"]["image"] and re.fullmatch("[0-9a-f]{64}", source["sha256"])
            record, = [row for row in readings if int(row["job"]) == job and row["stage"] == "end"]
            with Image.open(io.BytesIO(body)) as im:
                controls = dict(r["request"], image=source["sha256"])
                result.append((controls, im.size, hashlib.sha256(im.convert("RGB").tobytes()).digest(),
                               float(record["rss"]), record["tid"]))
        return result
    before = compare("before", "encoder-allocations.csv", [312, 314, 316])
    after = compare("after", "worker-allocations.csv", [324, 326, 328])
    for old, new in zip(before, after, strict=True):
        assert old[:3] == new[:3]
    assert len({r[4] for r in before}) > 1 and len({r[4] for r in after}) == 1
    assert 0 < after[-1][3] < before[-1][3]
    sustained = [r for r in rows("sign-allocations.csv") if r["stage"] == "end"]
    assert len({r["job"] for r in sustained}) == len(sustained) == 33 and len({r["tid"] for r in sustained}) == 1
    samples = rows("clothing-memory.csv")
    assert len(samples) >= 12391
    result = dict(before_rss_gib=[r[3] for r in before], after_rss_gib=[r[3] for r in after],
                  equal_images=len(after), sustained_jobs=len(sustained), samples=len(samples),
                  minimum_available_gib=min(float(r["available_gib"]) for r in samples),
                  minimum_commit_gib=min(float(r["commit_available_gib"]) for r in samples))
    assert min(result["minimum_available_gib"], result["minimum_commit_gib"]) >= 10
    return result


def check(candidate):
    from lab import digest
    head = git("rev-parse", candidate + "^{commit}").decode().strip()
    def tracked(path):
        return json.loads(git("show", head + ":" + path))
    catalog = tracked(CATALOG)
    git("merge-base", "--is-ancestor", catalog["original_owner"], catalog["validated_runtime"])
    git("merge-base", "--is-ancestor", catalog["validated_runtime"], head)
    git("diff", "--exit-code", "--quiet", catalog["validated_runtime"], head, "--", *RUNTIME)
    path = review_artifact(REPO, ARCHIVE)
    with path.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == catalog["archive_sha256"], "Freefield archive checksum differs"
    inventory = tracked("docs/lab/inventory.json")
    programme = tracked("docs/lab/freefield.manifest.json")
    lock = tracked("docs/lab/freefield.manifest.lock.json")
    locked_hashes = {value.removeprefix("sha256:") for value in lock["identity"]["models"].values()}
    assert digest(programme) == lock["manifest_sha256"]
    assert Counter(c["role"] for c in programme["cases"]) == {"baseline":79, "candidate":89}
    assert len(lock["trials"]) == len(programme["cases"])
    assert all(name.endswith(f"-{value}-r0") for name, value in lock["trials"].items())
    assert {name.rsplit("-", 2)[0] for name in lock["trials"]} == {c["id"] for c in programme["cases"]}
    baseline = {programme["workloads"][c["workload"]]["pipeline"].removeprefix("freefield."):
                programme["workloads"][c["workload"]]["contract"]["count"] for c in programme["cases"] if c["role"] == "baseline"}
    with zipfile.ZipFile(path) as archive:
        entries = forms_match(json.loads(archive.read("forms.json")), inventory)
        index = json.loads(archive.read("index.json"))
        assert index["upstream"] == catalog["upstream"] and not index["pending"]
        assert catalog["upstream"] == "neuregex/freefield@" + inventory["upstreams"]["freefield"]
        assert entries == set(index["workflows"]) == set(baseline) == set(catalog["jobs"])
        identities = set()
        total = 0
        for entry, workflow in index["workflows"].items():
            samples = workflow["samples"]
            scenes = ("platform", "promenade", "arcade") if entry == "mixed-media-still" else ("greenhouse", "observatory", "ferry")
            assert [s["scene"] for s in samples] == list(scenes)
            assert [s["job"] for s in samples] == catalog["jobs"][entry]
            for s in samples:
                identity = verify_sample(archive, entry + "/" + s["scene"], entry, s,
                                         inventory["upstreams"]["freefield"], baseline[entry], locked_hashes)
                assert identity not in identities
                identities.add(identity)
                total += baseline[entry]
        assert (len(identities), total) == (237, 246)
        assert memory_results(archive) == catalog["memory"]
    print(f"Retained {len(entries)} workflows, {len(identities)} app jobs, {total} PNGs and memory comparison: {catalog['memory']}")
    base = review_artifact(REPO, Path("results/freefield") / head)
    observed = json.loads((base / "browser.json").read_bytes())
    verify_browser(observed, head, inventory, (base / "output.png").read_bytes())
    print(f"{head}: {observed['gpu']}, Chromium {observed['forms']['browser']}, bundle {observed['forms']['bundle']}, "
          f"{len(observed['forms']['seen'])} catalogue forms, Z-Image job {observed['job']['job']} opened and restored")


if __name__ == "__main__":
    import sys
    check(sys.argv[1] if len(sys.argv) > 1 else "HEAD")

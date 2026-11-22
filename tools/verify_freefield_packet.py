"""Verify Freefield's retained app outputs and measurements, and the candidate browser execution."""
import csv
import hashlib
import io
import json
import re
import subprocess
import tempfile
import zipfile
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path

from PIL import Image

from verify_world_packet import REPO, review_artifact

CATALOG = "docs/verification/freefield-executions.json"
ARCHIVE = Path("results/freefield/catalogue-images-r1.zip")
TESTS = ["backend/tests/test_freefield.py", "backend/tests/test_image_benchmark.py",
         "backend/tests/test_fetch_models.py", "backend/tests/test_freefield_evidence.py"]
RUNTIME = ["backend/studio", "backend/pyproject.toml", "frontend", "requirements.txt", "docs/lab/inventory.json",
           "docs/lab/freefield.manifest.json", "docs/lab/freefield.manifest.lock.json", "tools/lab.py",
           "tools/image_benchmark.py", "tools/generate_benchmark_scenes.mjs", "tools/verify_freefield.mjs", "tools/fetch_models.py"]
PATTERNS = [*(p + "/*" if p in ("backend/studio", "frontend") else p for p in RUNTIME),
            "tools/*freefield*", "tools/fetch_models.py", "tools/verify_round.py", "verification.toml",
            "tools/verify_world_host.py", "tools/verify_dialogue_local.py", "docs/lab/character-scenes.json",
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


def verify_series(receipt, read):
    jobs, pixels = set(), set()
    first = receipt["job"]
    assert receipt["repeats"][0]["receipt"] == first
    for name, row in zip(("output.png", "output-2.png", "output-3.png"), receipt["repeats"], strict=True):
        run = row["receipt"]
        assert run["instance"] == first["instance"] and run["entry"] == first["entry"]
        assert run["request"] == first["request"] and run["job"] > 0 and run["job"] not in jobs
        jobs.add(run["job"])
        assert min(row["rss_gib"], row["private_gib"]) > 0
        assert min(row["available_gib"], row["commit_available_gib"]) >= 10
        body = read(name)
        assert hashlib.sha256(body).hexdigest() == run["sha256"]
        with Image.open(io.BytesIO(body)) as im:
            pixels.add((im.size, hashlib.sha256(im.convert("RGB").tobytes()).digest()))
    assert len(pixels) == 1, "Repeated requests produced different decoded images"


def verify_owner(archive, catalog, inventory):
    receipt = json.loads(archive.read("validation/browser.json"))
    verify_browser(receipt, catalog["validated_runtime"], inventory, archive.read("validation/output.png"))
    verify_series(receipt, lambda filename: archive.read("validation/" + filename))
    forms, job = receipt["forms"], receipt["job"]
    summary = dict(environment=receipt["environment"], platform=receipt["platform"], gpu=receipt["gpu"],
                   python=receipt["python"], chromium=forms["browser"], bundle=forms["bundle"],
                   instance=forms["instance"], forms=len(forms["seen"]), stages=len(forms["stages"]),
                   config_files=forms["bundles"], job=job["job"], pipeline=job["entry"],
                   size=[job["outputs"][0][k] for k in ("width", "height")], sha256=job["sha256"])
    assert summary == catalog["current_execution"], "Owner observations differ from the execution catalogue"


def verify_controls(archive, pinned):
    cancel = json.loads(archive.read("controls/cancel.json"))
    assert cancel["instance"] and cancel["id"] > 0 and cancel["errors"] == []
    assert 0 < cancel["before"] < 1 and cancel["status"] == "cancelled" and cancel["artifacts"] == []
    repair = json.loads(archive.read("controls/download.json"))
    body = archive.read("controls/config.json")
    assert repair["instance"] and repair["errors"] == []
    assert repair["download"] == dict(status="ready", downloaded=len(body), total=len(body), error=None)
    assert repair["sha256"] == hashlib.sha256(body).hexdigest() == pinned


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


def historical_memory(archive):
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


def verify_memory_build(host, role, candidate):
    from measure_freefield_memory import BASELINE, DRIVER, INPUTS, implementation
    identity = host["identity"]
    measured = identity["head"]
    assert re.fullmatch("[0-9a-f]{40}", measured) and re.fullmatch("[0-9a-f]{40}", host["driver_head"])
    assert identity["implementation"] == implementation(REPO, measured)
    assert identity["pid"] > 0 and identity["created"] > 0 and identity["instance"]
    git("merge-base", "--is-ancestor", measured, candidate)
    git("merge-base", "--is-ancestor", host["driver_head"], candidate)
    git("diff", "--quiet", host["driver_head"], candidate, "--", *DRIVER)
    if role == "before":
        assert measured == BASELINE
    else:
        git("diff", "--quiet", measured, candidate, "--", *INPUTS)


REGISTRY_GROUP = {"flux3": "flux3-klein", "qwen2509": "freefield-qwen2509", "seedvr2": "freefield-upscale",
                  "krea2": "freefield-krea2", "z-image": "freefield-z-image", "moss": "freefield-moss-sft",
                  "remove-bg": "freefield-birefnet", "depth-map": "moge2-vitl"}
WRITERS = {"moss": "freefield-qwen3.5_9b_w4a8_gptq", "flux3": "freefield-qwen3.5_9b_flux3_prompt_upsampler_w4a8"}


def registry_transition(previous, window, stack, request):
    initial, final = window["initial"], window["final"]
    assert initial == previous, "Registry state changed between measured jobs"
    terminal = REGISTRY_GROUP[stack]
    groups = [terminal]
    if stack == "moss" or (stack == "flux3" and request.get("expand")):
        groups.insert(0, WRITERS[stack])
    assert final["model"] == terminal
    activated = set()
    for counter in ("loads", "moves"):
        before, after = initial[counter], final[counter]
        for group in before.keys() | after.keys():
            delta = after.get(group, 0) - before.get(group, 0)
            assert delta >= 0, "Registry counter reset during the run"
            if delta:
                activated.add(group)
    required = set(groups)
    if initial["model"] == groups[0]:
        required.discard(groups[0])
    assert required <= activated <= set(groups), "Registry did not activate the requested native stack"
    assert final["loads"].get(terminal, 0) > 0
    return groups


def require_engine_coverage(groups):
    missing = (set(REGISTRY_GROUP.values()) | set(WRITERS.values())) - groups
    assert not missing, f"Unmeasured native engine groups: {sorted(missing)}"


def paired_output(job, body, scene, recipe, workflow, locked_hashes):
    request = job["request"].copy()
    pins = request["model_sha256"]
    assert pins and (set(pins.values()) if isinstance(pins, dict) else {pins}) <= locked_hashes
    assert hashlib.sha256(body).hexdigest() == job["sha256"]
    with Image.open(io.BytesIO(body)) as im:
        assert im.format == "PNG" and json.loads(im.info["studio"]) == {"pipeline": "freefield." + job["entry"],
                                                                       "request": job["request"]}
        if job["entry"] == "remove-bg":
            assert im.mode == "RGBA" and im.getchannel("A").getextrema() == (0, 255)
        pixels = (im.size, im.mode, hashlib.sha256(im.tobytes()).hexdigest())
    references = [c["id"] for c in workflow["inputs"] if c["type"] == "image"]
    assert set(job["sources"]) == set(references)
    for field in references:
        source = job["sources"][field]
        assert request[field] == source["artifact"] and source["sha256"] == scene["anima"]["sha256"]
        request[field] = source["sha256"]
    if not references:
        assert request["prompt"] == recipe["prompt"]
    return request, pixels


def process_samples(body, identity):
    samples = []
    for row in csv.DictReader(io.StringIO(body.decode())):
        assert (row["head"], row["instance"], int(row["pid"])) == (identity["head"], identity["instance"], identity["pid"])
        sample = tuple(int(row[k]) for k in ("time_ns", "rss", "private", "available", "commit_available"))
        assert min(sample[1:]) > 0 and min(sample[3:]) >= 10 * 2**30
        if samples:
            assert sample[0] > samples[-1][0], "Nonmonotonic process trace"
        samples.append(sample)
    assert len(samples) >= 12_391, "Incomplete sustained headroom trace"
    assert samples[0][0] >= int(identity["created"] * 1e9)
    return samples


def memory_results(archive, candidate, locked_hashes):
    from image_benchmark import read_set
    from measure_freefield_memory import ALLOCATOR, WORKING_SET_BYTES
    def read(name):
        return json.loads(archive.read(name))

    recipes = json.loads(git("show", candidate + ":docs/lab/character-scenes.json"))
    assert read("scenes.json") == recipes
    with tempfile.TemporaryDirectory() as directory:
        inputs = Path(directory)
        for name in ["jobs.json", *(r["name"] + "-" + stage + ".png" for r in recipes for stage in ("moss", "anima"))]:
            (inputs / name).write_bytes(archive.read(name))
        scenes = read_set(inputs, recipes)
    assert scenes == read("sources.json")

    apps = json.loads(git("show", candidate + ":docs/lab/inventory.json"))["freefield"]["apps"]
    workflows = {w["id"]: w for app in apps for w in (app, (app.get("prerequisite_image") or {}).get("workflow")) if w}
    pairs, summary = {}, {}
    for role in ("before", "after"):
        host = read(role + "/host.json")
        entries = host["entries"]
        assert len(entries) == len(set(entries)) and len(entries)*len(scenes) >= 33 and entries[0] == "chameleon-still"
        verify_memory_build(host, role, candidate)
        identity = host["identity"]
        if role == "before":
            baseline_host = host
        else:
            assert identity["implementation"] != baseline_host["identity"]["implementation"]
            assert identity["instance"] != baseline_host["identity"]["instance"]
            for key in ("run", "gpu", "platform", "python", "host", "bundle", "allocator", "driver_head", "entries"):
                assert host[key] == baseline_host[key], f"Different comparison conditions: {key}"
        assert "RTX 3080" in host["gpu"] and "10240 MiB" in host["gpu"] and host["allocator"] == ALLOCATOR
        assert host["working_set_limit"] == WORKING_SET_BYTES, "Different backend working-set limit"
        assert re.fullmatch("[0-9a-f]{64}", host["bundle"])
        collector = process_samples(archive.read(role + "/samples.csv"), identity)
        try:
            observer = archive.read(role + "/observer.csv")
        except KeyError:
            observer = None
        # A second observer must independently cover the entire run, including every job boundary.
        samples = collector if observer is None else process_samples(observer, identity)
        gap = max(b[0]-a[0] for a, b in zip(samples, samples[1:]))
        assert gap <= 5_000_000_000, "Interrupted sampler"
        jobs, paired_end, paired_peak, paired_private = set(), [], [], []
        measured_groups, trials = set(), {}
        previous = {"model": None, "loads": {}, "moves": {}}
        last = samples[0][0]
        for entry in entries:
            workflow = workflows[entry]
            edit = workflow.get("reference_edit")
            stack = edit.get("engine", "flux3") if edit else entry
            records = []
            boundary = last
            for scene, recipe in zip(scenes, recipes, strict=True):
                prefix = f"{role}-{entry}/{scene['name']}/"
                window, job = read(prefix + "window.json"), read(prefix + "receipt.json")
                assert window["identity"] == identity and job["instance"] == identity["instance"]
                assert job["entry"] == entry and job["job"] == window["job"] > 0 and job["job"] not in jobs
                jobs.add(job["job"])
                assert last <= window["start"] < window["end"] <= samples[-1][0]
                if not records:
                    switch = [s for s in samples if boundary <= s[0] <= window["end"]]
                    assert switch and switch[0][0] <= window["start"], "Missing headroom at engine boundary"
                    headroom = dict(samples=len(switch), min_available=min(s[3] for s in switch),
                                    min_commit_available=min(s[4] for s in switch))
                last = window["end"]
                trial = [s for s in samples if window["start"] <= s[0] <= last]
                assert len(trial) >= 2 and job["timings"]["total"] > 0
                assert last - window["start"] >= job["timings"]["total"] * 1e9, "Trace does not cover job duration"
                groups = registry_transition(previous, window, stack, job["request"])
                previous = window["final"]
                measured_groups.update(groups)
                result = paired_output(job, archive.read(prefix + "output.png"), scene, recipe, workflow, locked_hashes)
                key = entry, scene["name"]
                if role == "before":
                    pairs[key] = result
                else:
                    assert pairs[key] == result, f"Different request or decoded pixels for {key}"
                peak = max(s[2] for s in trial)
                records.append(dict(job=job["job"], seconds=job["timings"]["total"], peak_private=peak,
                                    peak_rss=max(s[1] for s in trial), end_rss=trial[-1][1], pixels=result[1][2]))
                if entry == "chameleon-still":
                    paired_end.append(trial[-1][1])
                    paired_peak.append(max(s[1] for s in trial))
                    paired_private.append(peak)
            trials[entry] = dict(groups=groups, first_job_headroom=headroom, scenes=records)
        require_engine_coverage(measured_groups)
        summary[role] = dict(**host, trials=trials, loads=previous["loads"], moves=previous["moves"],
                             trace="samples.csv" if observer is None else "observer.csv", maximum_gap_ns=gap,
                             collector_samples=len(collector), collector_maximum_gap_ns=max(
                                 b[0]-a[0] for a, b in zip(collector, collector[1:])),
                             jobs=len(jobs), samples=len(samples), end_rss=paired_end, peak_rss=paired_peak,
                             peak_private=paired_private, min_available=min(s[3] for s in samples),
                             min_commit_available=min(s[4] for s in samples), max_rss=max(s[1] for s in samples),
                             elapsed_seconds=round((samples[-1][0]-samples[0][0]) / 1e9, 3))
    assert max(summary["after"]["peak_private"]) < max(summary["before"]["peak_private"]), "No reduction in peak host commit"
    assert summary["after"]["end_rss"][-1] < summary["before"]["end_rss"][-1], "No reduction in warm working set"
    return summary


def check(candidate):
    from lab import digest
    head = git("rev-parse", candidate + "^{commit}").decode().strip()
    def tracked(path):
        return json.loads(git("show", head + ":" + path))
    catalog = tracked(CATALOG)
    git("merge-base", "--is-ancestor", catalog["original_owner"], catalog["validated_runtime"])
    changes = git("diff", "--no-renames", "--name-only", catalog["original_owner"], catalog["validated_runtime"],
                  "--", *RUNTIME).decode().splitlines()
    assert sorted(catalog["reused_runtime_changes"]) == sorted(changes), "Undocumented changes since the matrix owner report"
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
    assert Counter(c["role"] for c in programme["cases"]) == {"baseline": 79, "candidate": 89}
    assert len(lock["trials"]) == len(programme["cases"])
    assert all(name.endswith(f"-{value}-r0") for name, value in lock["trials"].items())
    assert {name.rsplit("-", 2)[0] for name in lock["trials"]} == {c["id"] for c in programme["cases"]}
    baseline = {programme["workloads"][c["workload"]]["pipeline"].removeprefix("freefield."):
                programme["workloads"][c["workload"]]["contract"]["count"] for c in programme["cases"] if c["role"] == "baseline"}
    with zipfile.ZipFile(path) as archive:
        verify_owner(archive, catalog, inventory)
        verify_controls(archive, lock["identity"]["models"]["tokenizers/flux3/config.json"].removeprefix("sha256:"))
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
        assert historical_memory(archive) == catalog["historical_memory"]
    print(f"Retained {len(entries)} workflows, {len(identities)} app jobs and {total} PNGs")
    performance = review_artifact(REPO, Path("results/freefield/memory-r3.zip"))
    with performance.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == catalog["performance"]["archive_sha256"]
    with zipfile.ZipFile(performance) as archive:
        observed = memory_results(archive, head, locked_hashes)
    assert observed == catalog["performance"]["measurements"]
    print(f"{observed['after']['jobs']} matched before/after requests and decoded PNGs across "
          f"{len(REGISTRY_GROUP)} native stacks and {len(WRITERS)} prompt writers")
    for role, run in observed.items():
        peaks = [round(value / 2**30, 3) for value in run["peak_private"]]
        print(f"{role} {run['identity']['head']}: {run['jobs']} jobs, {run['samples']} samples, "
              f"paired peak private GiB {peaks}, free RAM/commit minima "
              f"{run['min_available']/2**30:.3f}/{run['min_commit_available']/2**30:.3f} GiB")
    base = review_artifact(REPO, Path("results/freefield") / head)
    observed = json.loads((base / "browser.json").read_bytes())
    verify_browser(observed, head, inventory, (base / "output.png").read_bytes())
    verify_series(observed, lambda name: (base / name).read_bytes())
    print("Three identical decoded images. Post-gallery backend working sets (GiB):", [r["rss_gib"] for r in observed["repeats"]])
    print(f"{head}: {observed['gpu']}, Chromium {observed['forms']['browser']}, bundle {observed['forms']['bundle']}, "
          f"{len(observed['forms']['seen'])} catalogue forms, Z-Image job {observed['job']['job']} opened and restored")


if __name__ == "__main__":
    import sys
    check(sys.argv[1] if len(sys.argv) > 1 else "HEAD")

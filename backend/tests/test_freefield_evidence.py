import hashlib
import io
import json
import subprocess
import zipfile
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def packet(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    import verify_freefield_packet
    return verify_freefield_packet


@pytest.mark.parametrize("path,required", [
    ("backend/studio/pipelines/freefield.py", True), ("frontend/src/Freefield.tsx", True),
    ("backend/studio/engine/catalogue.py", True), ("backend/studio/jobs/queue.py", True),
    ("docs/lab/inventory.json", True), ("docs/lab/freefield.manifest.lock.json", True),
    ("docs/verification/freefield-executions.json", True), ("tools/fetch_models.py", True),
    ("tools/measure_freefield_memory.py", True), ("docs/lab/character-scenes.json", True),
    ("tools/verify_world_host.py", True), ("tools/verify_dialogue_local.py", True),
    ("tools/verify_round.py", True), ("docs/knowledge/manga-craft.md", False),
])
def test_round_requires_freefield_packet_and_tests_for_affected_paths(packet, monkeypatch, path, required):
    import verify_round

    calls = []
    def git(args, **kw):
        return (path + "\0").encode() if "--name-only" in args else b"candidate"
    monkeypatch.setattr(subprocess, "check_output", git)
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: calls.append(args))
    monkeypatch.setattr(verify_round, "check_world", lambda head: None)
    monkeypatch.setattr(verify_round, "check_timeline", lambda head: None)
    monkeypatch.setattr(verify_round, "check_freefield", lambda head: calls.append(head))
    verify_round.main()
    assert ("candidate" in calls) is required
    assert any(isinstance(c, list) and set(packet.TESTS).issubset(c) for c in calls) is required


@pytest.mark.parametrize("change", ["head", "bundle", "form", "stage", "error", "instance", "device", "image", "job"])
def test_current_browser_requires_matching_build_inputs_and_opened_output(packet, change):
    buf = io.BytesIO()
    Image.new("RGB", (2, 3)).save(buf, format="PNG")
    data = buf.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    head = "a" * 40
    forms = dict(head=head, bundle="b"*64, instance="one", browser="149", seen=["photo"], stages=["still"], errors=[])
    forms["bundles"] = {"qwen2509-configs": 7, "z-image-configs": 5, "krea2-vae-config": 1, "moss-configs": 7}
    job = dict(instance="one", entry="z-image", desktop=False, job=1, artifact=2, timings={"total":1},
               request={"model_sha256":{"model":"c"*64}}, sha256=digest,
               outputs=[dict(id=2, width=2, height=3, sha256=digest)])
    inv = {"freefield":{"apps":[dict(id="photo", owner="image", prerequisite_image={"workflow":{"id":"still"}})]},
           "smoke":{"freefield":[]}}
    r = dict(head=head, forms=forms, job=job, environment="local", platform="Windows", python="3.12",
             gpu="RTX 3080, 10240 MiB", api="http://127.0.0.1:8765", backend_pid=123)
    packet.verify_browser(r, head, inv, data)
    if change == "image":
        data += b"changed"
    else:
        obj, key, value = {"head":(forms, "head", "d"*40), "bundle":(forms,"bundle",""), "form":(forms,"seen",[]),
                           "stage":(forms,"stages",[]), "error":(forms,"errors",["failed"]), "instance":(job,"instance","other"),
                           "device":(r,"gpu","CPU"), "job":(job,"job",0)}[change]
        obj[key] = value
    with pytest.raises(AssertionError):
        packet.verify_browser(r, head, inv, data)


@pytest.mark.parametrize("change", ["missing", "different-output", "different-source", "different-preset", "different-model"])
def test_retained_output_requires_a_matching_request_parent_and_download(packet, change):
    import zipfile

    image = io.BytesIO()
    Image.new("RGB", (2, 3)).save(image, format="PNG")
    data = image.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    sample = dict(job=2, parents=[1], outputs=[dict(artifact=3, size=[2, 3], sha256=digest)])
    r = dict(entry="photo", job=2, artifact=3, instance="instance", parents=[1], sha256=digest,
             request={"upstream":"rev", "model_sha256":digest})
    def archive():
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("photo/scene/receipt.json", json.dumps(r))
            if data:
                z.writestr("photo/scene/output.png", data)
        return zipfile.ZipFile(buf)
    with archive() as z:
        assert packet.verify_sample(z, "photo/scene", "photo", sample, "rev", 1, {digest}) == ("instance", 2)
    if change == "missing":
        data = b""
    elif change == "different-output":
        data += b"changed"
    elif change == "different-source":
        r["parents"] = []
    elif change == "different-model":
        r["request"]["model_sha256"] = "d" * 64
    else:
        r["entry"] = "other"
    with archive() as z, pytest.raises((AssertionError, KeyError)):
        packet.verify_sample(z, "photo/scene", "photo", sample, "rev", 1, {digest})


@pytest.mark.parametrize("changed", ["reused-job", "different-request", "different-pixels", "headroom"])
def test_repeated_candidate_jobs_require_matching_outputs_and_memory_samples(packet, changed):
    images, rows = {}, []
    for n, name in enumerate(("output.png", "output-2.png", "output-3.png"), 1):
        buf = io.BytesIO()
        Image.new("RGB", (2, 3)).save(buf, format="PNG")
        images[name] = buf.getvalue()
        job = dict(job=n, entry="photo", instance="same", request={"seed":1},
                   sha256=hashlib.sha256(images[name]).hexdigest())
        rows.append(dict(receipt=job, rss_gib=8, private_gib=16, available_gib=18, commit_available_gib=47))
    receipt = dict(job=rows[0]["receipt"], repeats=rows)
    packet.verify_series(receipt, images.__getitem__)
    last = rows[-1]
    if changed == "reused-job":
        last["receipt"]["job"] = 1
    elif changed == "different-request":
        last["receipt"]["request"] = {"seed":2}
    elif changed == "different-pixels":
        other = io.BytesIO()
        Image.new("RGB", (2, 3), "white").save(other, format="PNG")
        images["output-3.png"] = other.getvalue()
        last["receipt"]["sha256"] = hashlib.sha256(other.getvalue()).hexdigest()
    else:
        last["available_gib"] = 9
    with pytest.raises(AssertionError):
        packet.verify_series(receipt, images.__getitem__)


@pytest.mark.parametrize("changed", ["progress", "result", "incomplete", "bytes"])
def test_retained_controls_require_running_cancellation_and_pinned_download(packet, changed):
    from types import SimpleNamespace

    body = b'{"version":1}'
    pinned = hashlib.sha256(body).hexdigest()
    cancel = dict(instance="one", id=2, errors=[], before=0.25, status="cancelled", artifacts=[])
    transfer = dict(status="ready", downloaded=len(body), total=len(body), error=None)
    repair = dict(instance="two", errors=[], sha256=pinned, download=transfer)
    def check():
        files = {"controls/cancel.json": json.dumps(cancel), "controls/download.json": json.dumps(repair),
                 "controls/config.json": body}
        packet.verify_controls(SimpleNamespace(read=files.__getitem__), pinned)
    check()
    if changed == "progress":
        cancel["before"] = 0
    elif changed == "result":
        cancel["artifacts"] = [1]
    elif changed == "incomplete":
        transfer["downloaded"] -= 1
    else:
        body = b'{"version":2}'
    with pytest.raises(AssertionError):
        check()


@pytest.mark.parametrize("changed", ["after-rss", "source", "output", "headroom", "samples"])
def test_historical_memory_requires_same_images_and_sustained_headroom(packet, changed):
    def measure(mutation):
        files = {}
        for label, jobs, csv_name in [("before", [312, 314, 316], "encoder"), ("after", [324, 326, 328], "worker")]:
            records = ["job,stage,rss,tid"]
            for i, (scene, job) in enumerate(zip(("greenhouse", "observatory", "ferry"), jobs, strict=True)):
                newer = label == "after"
                body = io.BytesIO()
                Image.new("RGB", (2, 2), i + int(newer and mutation == "output")).save(body, format="PNG")
                output = body.getvalue()
                sha = hashlib.sha256(output).hexdigest()
                source = dict(artifact=job-1, sha256=("b" if newer and mutation == "source" else "a")*64)
                receipt = dict(job=job, entry="chameleon-still", sha256=sha, sources={"image":source},
                               request={"image":job-1, "seed":1})
                prefix = f"performance/{label}/{scene}"
                files[prefix + "/receipt.json"] = json.dumps(receipt).encode()
                files[prefix + "/output.png"] = output
                rss = 9 if not newer or mutation == "after-rss" else 8
                records.append(f"{job},end,{rss},{1 if newer else i+1}")
            files[f"performance/{csv_name}-allocations.csv"] = "\n".join(records).encode()
        files["performance/sign-allocations.csv"] = ("job,stage,tid\n" + "".join(f"{n},end,1\n" for n in range(33))).encode()
        reading = "18,9\n" if mutation == "headroom" else "18,47\n"
        files["performance/clothing-memory.csv"] = ("available_gib,commit_available_gib\n" +
                                                    reading * (1 if mutation == "samples" else 12391)).encode()
        from types import SimpleNamespace
        return packet.historical_memory(SimpleNamespace(read=files.__getitem__))

    assert measure(None)["equal_images"] == 3
    with pytest.raises(AssertionError):
        measure(changed)


@pytest.fixture
def memory_packet(packet, monkeypatch, request):
    from PIL.PngImagePlugin import PngInfo
    import image_benchmark
    from measure_freefield_memory import ALLOCATOR, BASELINE, ENTRIES, implementation

    head = packet.git("rev-parse", "HEAD").decode().strip()
    recipes = json.loads(packet.git("show", head + ":docs/lab/character-scenes.json"))
    scenes = [dict(name=r["name"], anima={"sha256": str(i) * 64}) for i, r in enumerate(recipes, 1)]
    # Source lineage has its own PNG-based tests. Here the inputs to the comparison are already verified.
    monkeypatch.setattr(image_benchmark, "read_set", lambda folder, recipes: scenes)
    files = {"scenes.json": json.dumps(recipes).encode(), "sources.json": json.dumps(scenes).encode(), "jobs.json": b"{}"}
    for scene in scenes:
        for stage in ("moss", "anima"):
            files[f"{scene['name']}-{stage}.png"] = b"input"
    digest = "b"*64
    groups = {"angles": ["freefield-qwen2509"], "depth-map": ["moge2-vitl"], "styles": ["freefield-krea2"],
              "remove-bg": ["freefield-birefnet"], "upscale": ["freefield-upscale"], "z-image": ["freefield-z-image"],
              "moss-image": ["freefield-qwen3.5_9b_w4a8_gptq", "freefield-moss-sft"],
              "create-image": ["freefield-qwen3.5_9b_flux3_prompt_upsampler_w4a8", "flux3-klein"]}
    entries = ENTRIES
    if getattr(request, "param", None) == "one-stack":
        entries = ("chameleon-still", "brick-toy", "color-grade", "game-styles", "giallo", "headshot",
                   "comic-book", "burning-sunset", "cafe-60s", "billboard", "figure-3d")
    for role, measured in (("before", BASELINE), ("after", head)):
        identity = dict(head=measured, implementation=implementation(ROOT, measured), pid=1, created=1, instance=role)
        host = dict(identity=identity, driver_head=head, platform="Windows", python="3", host="host", run="series",
                    bundle="b"*64, gpu="RTX 3080, 10240 MiB", allocator=ALLOCATOR, entries=entries,
                    working_set_limit=18*2**30)

        trace = ["head,instance,pid,time_ns,rss,private,available,commit_available"]
        health = dict(model=None, loads={}, moves={})
        for index in range(3 * len(entries)):
            entry, scene = entries[index // 3], scenes[index % 3]
            prefix = f"{role}-{entry}/{scene['name']}/"
            start = 10 + index * 400
            window = dict(identity=identity, job=index+1, start=(start+1)*10**8, end=(start+398)*10**8)
            window["initial"] = json.loads(json.dumps(health))
            for group in groups.get(entry, ["flux3-klein"]):
                if health["model"] != group:
                    health["loads"][group] = health["loads"].get(group, 0) + 1
                    health["model"] = group
            window["final"] = health
            params, sources = {"model_sha256": digest}, {}
            if entry in ("styles", "z-image", "moss-image", "create-image"):
                params["prompt"] = recipes[index % 3]["prompt"]
                if entry == "create-image":
                    params["expand"] = True
            else:
                params["image"] = 1
                sources["image"] = dict(artifact=1, **scene["anima"])
            info = PngInfo()
            info.add_text("studio", json.dumps({"pipeline": "freefield." + entry, "request": params}))
            im = Image.new("RGB", (2, 2))
            if entry == "remove-bg":
                im.putalpha(Image.frombytes("L", (2, 2), bytes([0, 40, 90, 255])))
            image = io.BytesIO()
            im.save(image, format="PNG", pnginfo=info)
            output = image.getvalue()
            receipt = dict(instance=role, entry=entry, job=index+1, timings={"total": 1},
                           sha256=hashlib.sha256(output).hexdigest(), request=params, sources=sources)
            files.update({prefix+"window.json": json.dumps(window).encode(), prefix+"receipt.json": json.dumps(receipt).encode(),
                          prefix+"output.png": output})
            for t in range(start, start+400):
                rss, private = (9, 10) if role == "before" else (8, 9)
                trace.append(f"{measured},{role},1,{t*10**8},{rss},{private},{12*2**30},{20*2**30}")
        files[role+"/samples.csv"] = "\n".join(trace).encode()
        host["samples_sha256"] = hashlib.sha256(files[role+"/samples.csv"]).hexdigest()
        files[role+"/host.json"] = json.dumps(host).encode()
    class Archive:
        read = files.__getitem__
    return files, lambda: packet.memory_results(Archive(), head, {digest})


def bind_fixture_trace(files, role):
    path = role + "/host.json"
    host = json.loads(files[path])
    host["samples_sha256"] = hashlib.sha256(files[role + "/samples.csv"]).hexdigest()
    files[path] = json.dumps(host).encode()


@pytest.mark.parametrize("memory_packet", ["one-stack"], indirect=True)
def test_many_workflows_on_one_engine_cannot_satisfy_representative_coverage(memory_packet):
    _, verify = memory_packet
    with pytest.raises(AssertionError, match="Unmeasured native engine groups"):
        verify()


@pytest.mark.parametrize("role,change", [("before", "first-workflow"), ("after", "first-workflow"), ("after", "reordered")])
def test_performance_comparison_requires_the_same_sustained_sequence_on_both_builds(memory_packet, role, change):
    files, verify = memory_packet
    path = role + "/host.json"
    host = json.loads(files[path])
    entries = host["entries"]
    host["entries"] = entries[:1] if change == "first-workflow" else [entries[0], *reversed(entries[1:])]
    files[path] = json.dumps(host).encode()
    with pytest.raises(AssertionError):
        verify()


@pytest.mark.parametrize("missing", ["flux3-klein", "freefield-qwen2509", "moge2-vitl", "freefield-krea2",
    "freefield-birefnet", "freefield-upscale", "freefield-z-image", "freefield-moss-sft",
    "freefield-qwen3.5_9b_w4a8_gptq", "freefield-qwen3.5_9b_flux3_prompt_upsampler_w4a8"])
def test_each_native_lifetime_requires_registry_evidence(packet, missing):
    groups = set(packet.REGISTRY_GROUP.values()) | set(packet.WRITERS.values())
    with pytest.raises(AssertionError, match="Unmeasured native engine groups"):
        packet.require_engine_coverage(groups - {missing})


@pytest.mark.parametrize("role,change", [("before", "no-load"), ("after", "different-model"),
                                         ("before", "reset"), ("after", "missing-window")])
def test_engine_switches_require_contiguous_observed_registry_transitions(memory_packet, role, change):
    files, verify = memory_packet
    path = role + "-angles/greenhouse/window.json"
    window = json.loads(files[path])
    if change == "no-load":
        window["final"]["loads"] = window["initial"]["loads"]
    elif change == "different-model":
        window["final"]["model"] = window["initial"]["model"]
    elif change == "reset":
        window["initial"]["loads"] = {}
    else:
        del window["initial"]
    files[path] = json.dumps(window).encode()
    with pytest.raises((AssertionError, KeyError)):
        verify()


@pytest.mark.parametrize("role", ["before", "after"])
def test_memory_comparison_requires_the_same_resident_limit_on_each_backend(memory_packet, role):
    files, verify = memory_packet
    path = role + "/host.json"
    host = json.loads(files[path])
    host["working_set_limit"] //= 2
    files[path] = json.dumps(host).encode()
    with pytest.raises(AssertionError, match="working-set limit"):
        verify()


@pytest.mark.parametrize("role", ["before", "after"])
@pytest.mark.parametrize("extra_trace", [False, True])
def test_only_the_driver_collector_can_establish_continuity(memory_packet, role, extra_trace):
    files, verify = memory_packet
    path = role + "/samples.csv"
    original = files[path]
    expected = verify()[role]
    if extra_trace:
        files[role + "/observer.csv"] = original
    rows = original.splitlines()
    files[path] = b"\n".join(rows[:4000] + rows[4060:])
    bind_fixture_trace(files, role)
    with pytest.raises(AssertionError, match="Interrupted sampler"):
        verify()
    files[path] = original
    bind_fixture_trace(files, role)
    if extra_trace:
        files[role + "/observer.csv"] = original.replace(str(12*2**30).encode(), str(11*2**30).encode())
    assert verify()[role] == expected


@pytest.mark.parametrize("role", ["before", "after"])
def test_packing_and_verification_require_the_recorded_collector_bytes(memory_packet, tmp_path, role, monkeypatch):
    import image_benchmark
    from pack_freefield_results import pack_memory

    files, verify = memory_packet
    for path, body in files.items():
        dest = tmp_path / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
    monkeypatch.setattr(image_benchmark, "prepare", lambda run: (tmp_path, []))
    sidecar = role + "/observer.csv"
    (tmp_path / sidecar).write_bytes(files[role + "/samples.csv"])
    target = tmp_path / "original.zip"
    pack_memory("trial", target)
    with zipfile.ZipFile(target) as archive:
        assert sidecar not in archive.namelist()
        assert archive.read(role + "/samples.csv") == files[role + "/samples.csv"]

    path = role + "/samples.csv"
    # The edited trace has the same rows, times and memory values.
    files[path] += b"\n"
    (tmp_path / path).write_bytes(files[path])
    with pytest.raises(AssertionError, match="Collector bytes changed"):
        verify()
    with pytest.raises(AssertionError, match="Collector bytes changed"):
        pack_memory("trial", tmp_path / "changed.zip")
    assert not (tmp_path / "changed.zip").exists()


@pytest.mark.parametrize("role", ["before", "after"])
def test_headroom_floor_includes_the_interval_between_engine_jobs(memory_packet, role):
    files, verify = memory_packet
    start = json.loads(files[role + "-chameleon-still/ferry/window.json"])["end"]
    end = json.loads(files[role + "-angles/greenhouse/window.json"])["start"]
    path = role + "/samples.csv"
    lines = files[path].decode().splitlines()
    columns = lines[0].split(",")
    for i, line in enumerate(lines[1:], 1):
        sample = line.split(",")
        if start < int(sample[columns.index("time_ns")]) < end:
            sample[columns.index("commit_available")] = str(9 * 2**30)
            lines[i] = ",".join(sample)
            break
    else:
        pytest.fail("Missing inter-job sample in fixture")
    files[path] = "\n".join(lines).encode()
    bind_fixture_trace(files, role)
    with pytest.raises(AssertionError):
        verify()


@pytest.mark.parametrize("role,record,field", [
    ("before", "host", "head"), ("after", "host", "implementation"),
    ("before", "pair", "head"), ("after", "pair", "head"),
    ("after", "sustained", "head"), ("after", "sustained", "instance"),
    ("before", "samples", "head"), ("after", "samples", "head"), ("after", "samples", "pid"),
])
def test_each_performance_measurement_requires_its_own_build_and_process(memory_packet, role, record, field):
    files, verify = memory_packet
    if record == "samples":
        path = role + "/samples.csv"
        rows = files[path].decode().splitlines()
        values = rows[-1].split(",")
        values[rows[0].split(",").index(field)] = "0"
        rows[-1] = ",".join(values)
        files[path] = "\n".join(rows).encode()
        bind_fixture_trace(files, role)
    else:
        path = (role + "/host.json" if record == "host" else
                f"{role}-{'chameleon-still' if record == 'pair' else 'figure-3d'}/ferry/window.json")
        row = json.loads(files[path])
        del row["identity"][field]
        files[path] = json.dumps(row).encode()
    with pytest.raises((KeyError, AssertionError)):
        verify()


@pytest.mark.parametrize("change", ["coverage", "sample-count", "reserve", "duplicate-job", "source", "output", "rss", "private"])
def test_bound_memory_comparison_requires_comparable_jobs_and_continuous_headroom(memory_packet, change):
    files, verify = memory_packet
    summary = verify()
    assert (summary["before"]["jobs"], summary["after"]["jobs"]) == (33, 33)
    prefix = "after-chameleon-still/observatory/"
    if change in ("coverage", "sample-count"):
        rows = files["after/samples.csv"].splitlines()
        retained = rows[:-5] if change == "coverage" else [rows[0], *rows[1:-1:2], rows[-1]]
        files["after/samples.csv"] = b"\n".join(retained)
    elif change in ("reserve", "rss", "private"):
        path = "after/samples.csv"
        lines = files[path].decode().splitlines()
        # Change the observation itself. Both series still belong to their original processes.
        key, value = {"reserve": ("available", "1"), "rss": ("rss", "9"), "private": ("private", "10")}[change]
        column = lines[0].split(",").index(key)
        for i, row in enumerate(lines[1:], 1):
            cells = row.split(",")
            cells[column] = value
            lines[i] = ",".join(cells)
        files[path] = "\n".join(lines).encode()
    else:
        job = json.loads(files[prefix + "receipt.json"])
        if change == "source":
            job["sources"]["image"]["sha256"] = "f" * 64
        elif change == "duplicate-job":
            job["job"] = 1
            window = json.loads(files[prefix + "window.json"])
            window["job"] = 1
            files[prefix + "window.json"] = json.dumps(window).encode()
        else:
            from PIL.PngImagePlugin import PngInfo
            # Change only a pixel in a post-transition matte. Preserve its metadata and alpha extrema.
            prefix = "after-remove-bg/observatory/"
            job = json.loads(files[prefix + "receipt.json"])
            im = Image.open(io.BytesIO(files[prefix + "output.png"]))
            info = PngInfo()
            info.add_text("studio", im.info["studio"])
            im.putpixel((1, 0), (0, 0, 0, 120))
            buf = io.BytesIO()
            im.save(buf, format="PNG", pnginfo=info)
            files[prefix + "output.png"] = buf.getvalue()
            job["sha256"] = hashlib.sha256(buf.getvalue()).hexdigest()
        files[prefix + "receipt.json"] = json.dumps(job).encode()
    bind_fixture_trace(files, "after")
    with pytest.raises(AssertionError):
        verify()


@pytest.mark.parametrize("path,reusable", [
    ("backend/studio/jobs/queue.py", False), ("backend/studio/engine/flux3.py", False),
    ("frontend/src/Freefield.tsx", False), ("tools/measure_freefield_memory.py", False),
    ("docs/verification/freefield-images.md", True),
])
def test_measured_build_reuse_requires_unchanged_app_and_collector(packet, tmp_path, monkeypatch, path, reusable):
    from measure_freefield_memory import implementation
    monkeypatch.setattr(packet, "REPO", tmp_path)
    packet.git("init", "-q")
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.write_text("one", encoding="utf-8")
    packet.git("add", ".")
    commit = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qam")
    packet.git(*commit, "Measured")
    measured = packet.git("rev-parse", "HEAD").decode().strip()
    host = dict(driver_head=measured, identity=dict(head=measured, implementation=implementation(tmp_path, measured),
                                                   instance="one", pid=1, created=1))
    target.write_text("two", encoding="utf-8")
    packet.git(*commit, "Candidate")
    if reusable:
        packet.verify_memory_build(host, "after", "HEAD")
    else:
        with pytest.raises(subprocess.CalledProcessError):
            packet.verify_memory_build(host, "after", "HEAD")

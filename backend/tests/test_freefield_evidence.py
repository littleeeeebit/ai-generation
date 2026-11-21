import hashlib
import io
import json
import subprocess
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
def test_memory_comparison_requires_same_images_and_sustained_headroom(packet, changed):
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
        return packet.memory_results(SimpleNamespace(read=files.__getitem__))

    assert measure(None)["equal_images"] == 3
    with pytest.raises(AssertionError):
        measure(changed)

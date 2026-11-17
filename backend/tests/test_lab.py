"""The optimization lab (tools/lab.py) and its committed records (docs/lab/): offline, with synthetic
media and a stub backend; the GPU programme itself runs through the app (docs/plans/lab/)."""

import copy
import importlib.util
import json
import subprocess

import pytest
from PIL import Image
from studio.settings import REPO_ROOT

spec = importlib.util.spec_from_file_location("lab", REPO_ROOT / "tools" / "lab.py")
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)
DOCS = REPO_ROOT / "docs" / "lab"


def manifest() -> dict:
    return {
        "baseline_env": {},
        "workloads": {"w": {"pipeline": "t2i.anima", "request": {"prompt": "p", "seed": 1},
                            "contract": {"kind": "image", "count": 1, "size": [64, 64]}}},
        "cases": [{"id": "base", "role": "baseline", "workload": "w", "repeats": 2},
                  {"id": "cand", "role": "candidate", "candidate": "x", "workload": "w", "env": {"STUDIO_SAGE": "0"}},
                  {"id": "blocked", "role": "candidate", "candidate": "y", "workload": "w",
                   "requires": {"implementation": "impl-y"}}],
    }


def test_a_trial_id_carries_the_hash_of_everything_that_decides_its_output():
    m = manifest()
    ids = [t["id"] for t in lab.trials(m)]
    assert len(ids) == 4 and ids[0].endswith("-r0") and ids[1].endswith("-r1") and ids[0][:-3] == ids[1][:-3]
    reordered = json.loads(json.dumps(m, sort_keys=True))
    assert [t["id"] for t in lab.trials(reordered)] == ids  # key order is not part of the hash
    for path, value in ((("workloads", "w", "request", "seed"), 2), (("cases", 1, "env", "STUDIO_SAGE"), "1"),
                        (("workloads", "w", "contract", "size"), [32, 32])):
        changed = copy.deepcopy(m)
        node = changed
        for k in path[:-1]:
            node = node[k]
        node[path[-1]] = value
        assert [t["id"] for t in lab.trials(changed)] != ids


def test_a_run_refuses_an_unfrozen_or_changed_manifest(tmp_path):
    m, lock = manifest(), tmp_path / "manifest.lock.json"
    with pytest.raises(SystemExit, match="not frozen"):
        lab.check_frozen(m, lock)
    lab.freeze(m, lock)
    lab.check_frozen(m, lock)
    m["workloads"]["w"]["request"]["prompt"] = "another"
    with pytest.raises(SystemExit, match="changed after it was frozen"):
        lab.check_frozen(m, lock)


def test_a_case_may_change_only_the_settings_the_lab_controls(tmp_path):
    m = manifest()
    m["cases"][1]["env"] = {"STUDIO_DATA_DIR": "C:/elsewhere"}
    path = tmp_path / "m.json"
    path.write_text(json.dumps(m))
    with pytest.raises(SystemExit, match="outside the lab's control"):
        lab.load_manifest(path)


@pytest.mark.parametrize("error, reason", [
    ("OutOfMemoryError('CUDA out of memory. Tried to allocate 2.00 GiB')", "oom"),
    ("ExpandError('Ollama at http://127.0.0.1:9 is unreachable')", "dependency"),
    ("URLError(ConnectionRefusedError(10061))", "dependency"),
    ("ValueError('bad latent shape')", "error"),
    (None, "error"),
])
def test_failures_are_classified_from_the_job_error(error, reason):
    assert lab.classify(error) == reason


def test_the_watchdog_needs_progress_backend_work_or_disk_reads_to_stay_alive():
    dog = lab.Watchdog(stall_s=10, max_s=100, t0=0)
    assert dog.see(1, 0.0, cpu_s=5.0, io_read=0) is None
    assert dog.see(5, 0.0, cpu_s=5.0, io_read=0) is None  # idle, but under stall_s
    assert dog.see(12, 0.0, cpu_s=5.01, io_read=10) == "stall"  # 11 s of nothing
    dog = lab.Watchdog(stall_s=10, max_s=100, t0=0)
    for t in range(1, 40):  # no progress, but the backend computes: alive
        assert dog.see(t, 0.0, cpu_s=float(t), io_read=0) is None
    dog = lab.Watchdog(stall_s=10, max_s=100, t0=0)
    for t in range(1, 40):  # no progress, no CPU, but it streams from disk: alive
        assert dog.see(t, 0.0, cpu_s=1.0, io_read=t * (4 << 20)) is None
    dog = lab.Watchdog(stall_s=10, max_s=30, t0=0)
    assert [dog.see(t, t / 100, None, None) for t in range(1, 32)][-1] == "timeout"  # moving, but past max_s


def test_precheck_lists_every_blocker_with_hardware_first(tmp_path):
    (tmp_path / "present.safetensors").write_bytes(b"x")
    case = {"requires": {"compute_capability": [10, 0], "modules": ["json", "no_such_module_here"],
                         "files": ["present.safetensors", "absent.safetensors"], "implementation": "impl-z"}}
    blocks = lab.precheck(case, tmp_path, (8, 6))
    assert [r for r, _ in blocks] == ["hardware", "blocked-dependency", "blocked-dependency", "implementation"]
    assert "no_such_module_here" in blocks[1][1] and "json" not in blocks[1][1] and "absent.safetensors" in blocks[2][1]
    assert lab.precheck({"requires": {"compute_capability": [8, 0]}}, tmp_path, (8, 6)) == []
    gated = lab.precheck({"requires": {"files": ["absent"], "gated": True}}, tmp_path, None)
    assert gated[0][0] == "access" and lab.final_status("access") == "unexecuted"
    assert lab.final_status("hardware") == "incompatible" and lab.final_status("stall") == "timed-out"
    # A workload's model files block every case on it, alongside the case's own requirements.
    m = {"workloads": {"w": {"requires": {"files": ["a", "b"]}}}}
    req = lab.requirements(m, {"workload": "w", "requires": {"files": ["b", "c"], "implementation": "impl-z"}})
    assert req == {"requires": {"files": ["a", "b", "c"], "modules": [], "implementation": "impl-z"}}
    assert lab.requirements(m, {"workload": "w"})["requires"]["files"] == ["a", "b"]


def test_spill_is_evidenced_by_reserve_past_the_card_not_by_shared_usage_alone():
    host = {"device_total_gib": 10.0, "process_dedicated_peak_gib": 9.9, "process_shared_peak_gib": 6.0}
    assert lab.spill({"peak_reserved_gib": 11.2}, host, explicit_offload=True) == "suspected"
    assert lab.spill({"peak_reserved_gib": 6.0}, host, explicit_offload=True) == "none"  # pinned RAM counts as shared
    assert lab.spill({"peak_reserved_gib": 6.0}, host, explicit_offload=False) == "suspected"
    # The untiled-VAE case as two runs saw it: once with the device full (decode 250x slower), once
    # with the device sampled under full but 0.28 GiB shared (decode 40x slower).
    full = {"device_total_gib": 10.0, "device_peak_used_gib": 9.97, "process_dedicated_peak_gib": None}
    assert lab.spill({"peak_reserved_gib": 9.23}, full, explicit_offload=True) == "suspected"
    shared = {"device_total_gib": 10.0, "device_peak_used_gib": 9.68, "process_dedicated_peak_gib": 9.29,
              "process_shared_peak_gib": 0.28}
    assert lab.spill({"peak_reserved_gib": 9.23}, shared, explicit_offload=False) == "suspected"
    # A normal warm Anima job: the 1 Hz dedicated sample missed the reserve's sub-second peak.
    sampled = {"device_total_gib": 10.0, "device_peak_used_gib": 7.25, "process_dedicated_peak_gib": 5.31,
               "process_shared_peak_gib": 0.08}
    assert lab.spill({"peak_reserved_gib": 6.12}, sampled, explicit_offload=False) == "none"
    assert lab.spill(None, host, False) == "unknown"
    assert lab.spill({"peak_reserved_gib": 6.0}, {"device_total_gib": None}, False) == "unknown"


def test_warmth_reads_the_registry_counters_around_the_job():
    h = {"loads": {"anima": 1}, "moves": {"anima": 0}}
    assert lab.warmth({"loads": {}, "moves": {}}, h, fresh=True) == "cold-load"
    assert lab.warmth(h, {"loads": {"anima": 1}, "moves": {"anima": 1}}, fresh=False) == "warm-from-ram"
    assert lab.warmth(h, h, fresh=False) == "warm-resident"
    assert lab.warmth(None, h, fresh=False) == "unknown"


def test_an_image_output_is_held_to_its_contract(tmp_path):
    good, flat = tmp_path / "a.png", tmp_path / "b.png"
    Image.effect_noise((64, 64), 60).convert("RGB").save(good)
    Image.new("RGB", (64, 32), (90, 90, 90)).save(flat)
    contract = {"kind": "image", "count": 1, "size": [64, 64]}
    assert lab.inspect("image", [good], contract) == []
    problems = lab.inspect("image", [flat], contract)
    assert any("64x32" in p for p in problems) and any("uniform" in p for p in problems)
    assert any("2 outputs" in p for p in lab.inspect("image", [good, good], contract))
    assert lab.difference(good, good) == 0.0 and lab.difference(good, flat) is None  # sizes differ: not comparable


def test_a_video_output_is_held_to_frames_fps_and_audio(tmp_path):
    import imageio_ffmpeg

    clip = tmp_path / "c.mp4"
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=96x64:rate=24", "-f", "lavfi", "-i", "sine=frequency=440", "-t", "1",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(clip)], check=True)
    v = lab.probe_video(clip)
    assert v["fps"] == 24 and v["audio"] and v["size"] == (96, 64)
    contract = {"kind": "video", "count": 1, "size": [96, 64], "fps": 24, "frames": v["frames"], "audio": True}
    assert lab.inspect("video", [clip], contract) == []
    assert any("frames" in p for p in lab.inspect("video", [clip], {**contract, "frames": v["frames"] + 1}))
    assert any("audio" in p for p in lab.inspect("video", [clip], {**contract, "audio": False}))
    assert lab.difference(clip, clip) == 0.0


def test_the_summary_keeps_denominators_and_leaves_the_unmeasured_unknown():
    m = manifest()
    ts = {t["case"]["id"] + str(t["repeat"]): t["id"] for t in lab.trials(m)}
    timings = {"total": 20.0, "phases": {"sampling": 15.0}, "steps": 30, "peak_vram_gib": 6.0,
               "memory": {"peak_reserved_gib": 7.0, "resident_allocated_gib": 5.0}}
    rows = [
        {"type": "attempt", "trial": ts["base0"], "reason": None, "timings": timings, "host": {}, "files": ["outputs/1.png"]},
        {"type": "trial", "trial": ts["base0"], "case": "base", "role": "baseline", "workload": "w", "status": "passed",
         "reason": None, "detail": None, "expect": None, "attempts": 1, "attempt_reasons": [None], "candidate": None},
        {"type": "attempt", "trial": ts["cand0"], "reason": None, "timings": {**timings, "total": 10.0, "memory": None},
         "host": {}, "files": ["outputs/2.png"]},
        {"type": "trial", "trial": ts["cand0"], "case": "cand", "role": "candidate", "workload": "w", "status": "passed",
         "reason": None, "detail": None, "expect": None, "attempts": 1, "attempt_reasons": [None], "candidate": "x"},
        {"type": "trial", "trial": ts["blocked0"], "case": "blocked", "role": "candidate", "workload": "w",
         "status": "unexecuted", "reason": "implementation", "detail": "needs impl-y", "expect": None, "attempts": 0,
         "attempt_reasons": [], "candidate": "y"},
    ]
    out = lab.summarise(rows, m, diff=lambda a, b: 3.5)
    assert out["denominator"] == 4
    assert out["counts"]["passed"] == 2 and out["counts"]["unexecuted"] == 1 and out["counts"]["not yet run"] == 1
    cand = next(c for c in out["comparisons"] if c["candidate"] == "x")
    assert cand["vs_baseline"]["time_ratio"] == 0.5 and cand["vs_baseline"]["mean_abs_pixel"] == 3.5
    assert cand["vs_baseline"]["phase_ratios"] == {"sampling": 1.0}
    assert cand["vs_baseline"]["peak_reserved_delta_gib"] is None  # the candidate's reserve was not measured
    assert cand["vs_fidelity"] is None  # no fidelity reference ran: unknown, not zero
    blocked = next(c for c in out["comparisons"] if c["candidate"] == "y")
    assert blocked["vs_baseline"] is None and blocked["status"] == "unexecuted"
    assert out["blockers"] == {"implementation": [{"case": "blocked", "detail": "needs impl-y"}]}
    unrun = next(x for x in out["trials"] if x["trial"] == ts["base1"])
    assert unrun["status"] == "not yet run" and unrun["metrics"] is None
    # With a warm repeat beside the cold one, a cold candidate is held to the cold repeat.
    warm = [{"type": "attempt", "trial": ts["base1"], "reason": None, "timings": {**timings, "total": 5.0}, "host": {},
             "files": [], "warmth": "warm-from-ram"}, {**rows[1], "trial": ts["base1"]}]
    cold = [{**r, "warmth": "cold-load"} if r["type"] == "attempt" else r for r in rows]
    cand = next(c for c in lab.summarise(cold + warm, m)["comparisons"] if c["candidate"] == "x")
    assert cand["vs_baseline"]["reference"] == ts["base0"]


def test_an_expected_fault_is_a_blocker_only_when_a_different_failure_happened():
    m = manifest()
    m["cases"] += [{"id": "oom", "role": "fault", "workload": "w", "expect": "oom",
                    "env": {"PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True,per_process_memory_fraction:0.2"}},
                   {"id": "spill", "role": "candidate", "candidate": "z", "workload": "w", "expect": "spill"}]
    ts = {t["case"]["id"]: t["id"] for t in lab.trials(m)}

    def trial(case, reasons):
        return {"type": "trial", "trial": ts[case], "case": case, "role": "fault", "workload": "w", "status": "failed",
                "reason": reasons[-1], "detail": "d", "expect": "oom", "attempts": len(reasons),
                "attempt_reasons": reasons, "candidate": None}

    spilled = {"type": "attempt", "trial": ts["spill"], "reason": "spill", "timings": {"total": 300.0}, "host": {}, "files": []}
    base = lab.trials(m)[0]["id"]
    spilled_base = [{"type": "attempt", "trial": base, "reason": "spill", "timings": {"total": 90.0}, "host": {}, "files": []},
                    {**trial("base", ["spill"]), "trial": base, "role": "baseline", "expect": None}]
    spill = {**trial("spill", ["spill"]), "expect": "spill", "role": "candidate", "candidate": "z"}
    out = lab.summarise([trial("oom", ["oom", "oom"]), spilled, spill, *spilled_base], m)
    rows = {x["case"]: x for x in out["trials"] if "case" in x}
    assert rows["oom"]["expected_fault_seen"] and set(out["blockers"]) == {"spill"}  # the baseline's spill
    assert rows["spill"]["metrics"]["total_s"] == 300.0  # a spilled job's numbers are the finding
    z = next(c for c in out["comparisons"] if c["candidate"] == "z")
    assert z["vs_baseline"] is None  # ... but a spilled baseline is no reference
    out = lab.summarise([trial("oom", ["error"])], m)
    assert out["blockers"] == {"error": [{"case": "oom", "detail": "d"}]}


class StubBackend:
    pid, env, boots = None, None, 0

    def alive(self):
        return False


def make_run(tmp_path, monkeypatch, m, script):
    """A Run whose attempts return `script`'s reasons in order, without a backend."""
    monkeypatch.setattr(lab, "RUNS", tmp_path)
    run = lab.Run("r", m, None)
    run.backend = StubBackend()
    run.backend.stop = lambda: None
    calls = []

    def attempt(t, n, reattach):
        calls.append((t["id"], n, reattach))
        return {"reason": script.pop(0), "error": "x"}

    run.attempt = attempt
    return run, calls


def test_retries_are_bounded_and_a_pass_ends_the_trial(tmp_path, monkeypatch):
    m = manifest()
    m["cases"][1]["attempts"] = 3
    t = lab.trials(m)[2]  # cand
    run, calls = make_run(tmp_path, monkeypatch, m, ["oom", "oom", "oom", None])
    run.trial(t)
    final = [r for r in run.rows() if r["type"] == "trial"][-1]
    assert len(calls) == 3 and final["status"] == "failed" and final["attempt_reasons"] == ["oom"] * 3
    run2, calls2 = make_run(tmp_path / "b", monkeypatch, m, ["stall", None])
    run2.trial(t)
    final = [r for r in run2.rows() if r["type"] == "trial"][-1]
    assert len(calls2) == 2 and final["status"] == "passed"
    run3, calls3 = make_run(tmp_path / "c", monkeypatch, m, ["incompatible-request"])
    run3.trial(t)  # a request the backend refuses is not retried
    assert len(calls3) == 1 and [r for r in run3.rows() if r["type"] == "trial"][-1]["status"] == "incompatible"


def test_a_resumed_run_counts_finished_attempts_and_notes_the_interrupted_one(tmp_path, monkeypatch):
    m = manifest()
    t = lab.trials(m)[2]
    run, calls = make_run(tmp_path, monkeypatch, m, [None])
    run.record({"type": "attempt", "trial": t["id"], "attempt": 1, "reason": "oom"})
    run.state["current"] = {"trial": t["id"], "attempt": 2, "job": 41}  # killed while job 41 ran; backend gone
    run.trial(t)
    rows = run.rows()
    assert rows[1]["interrupted"] and rows[1]["job"] == 41
    assert calls == [(t["id"], 2, None)]  # the second attempt, run afresh
    assert rows[-1]["status"] == "passed" and rows[-1]["attempts"] == 2


def test_a_blocked_case_is_recorded_without_any_attempt(tmp_path, monkeypatch):
    m = manifest()
    run, calls = make_run(tmp_path, monkeypatch, m, [])
    run.trial(lab.trials(m)[3])
    [row] = run.rows()
    assert calls == [] and row["status"] == "unexecuted" and row["reason"] == "implementation"


# ---- the committed records -----------------------------------------------------------------------

def test_the_committed_manifest_is_frozen_and_covers_every_register_entry():
    m = lab.load_manifest()
    lab.check_frozen(m)
    reg = json.loads((DOCS / "research.json").read_text(encoding="utf-8"))
    ids = {c["id"] for c in reg["candidates"]}
    covered = set(m["covered_by_baseline"]) | {c.get("candidate") for c in m["cases"]} - {None}
    assert covered == ids
    assert {c["role"] for c in m["cases"]} == {"baseline", "fidelity", "candidate", "fault"}
    # Every workload that runs has a baseline; the ones with experimental approximations, a fidelity reference.
    runs = {c["workload"] for c in m["cases"] if not c.get("requires")}
    assert {c["workload"] for c in m["cases"] if c["role"] == "baseline"} >= runs - {"anima-t2i-expand-local"}


def test_every_register_entry_records_what_the_spec_asks_for():
    reg = json.loads((DOCS / "research.json").read_text(encoding="utf-8"))
    fields = {"mechanism", "affects", "models", "windows", "ampere", "dependencies", "licensing", "calibration",
              "failure_modes", "numerics", "studio", "sources", "status"}
    for c in reg["candidates"]:
        assert fields <= set(c), c["id"]
        assert c["status"] in reg["statuses"], c["id"]
        assert c["sources"] and all(s["url"].startswith("https://") for s in c["sources"]), c["id"]


def test_the_inventory_assigns_every_upstream_item_a_task_and_an_acceptance_case():
    inv = json.loads((DOCS / "inventory.json").read_text(encoding="utf-8"))
    apps = inv["freefield"]["apps"] + inv["smoke"]["freefield"]
    counts = inv["freefield"]["counts"]
    assert len(apps) == sum(counts.values()) == 120 and counts["template"] == 72 and counts["draft"] == 1
    assert {a["id"] for a in inv["smoke"]["freefield"]} == {"smoke", "smoke-invert"}
    tasks = {t["id"] for t in inv["tasks"]}
    items = apps + inv["panorama"]["workflows"]
    for item in items:
        assert item["tasks"] and "unassigned" not in item["tasks"] and set(item["tasks"]) <= tasks, item["id"]
        assert item["acceptance"]["observable"], item["id"]
    for item in inv["panorama"]["nodes"] + inv["panorama"]["capabilities"]:
        assert item["task"] in tasks and item["acceptance"]["observable"], item["id"]
    assert {n["id"] for n in inv["panorama"]["nodes"]} >= {"PanoramaStudio", "PanoramaSeamPrep", "PanoramaCutout"}


def test_the_lock_resolves_every_reference_or_names_its_blocker():
    lock = json.loads((DOCS / "lock.json").read_text(encoding="utf-8"))
    assert all(len(u["commit"]) == 40 for u in lock["upstreams"])
    for m in lock["models"]:
        assert (m["revision"] is not None and len(m["revision"]) == 40) != bool(m.get("blocker")), m["file"]
    named = [x for k in ("comfyui", "custom_nodes") for x in lock[k]]
    assert all((x.get("commit") is not None) != bool(x.get("blocker")) for x in named)
    assert len(lock["unresolved"]) == sum(1 for m in lock["models"] if m.get("blocker")) + sum(1 for x in named if x.get("blocker"))

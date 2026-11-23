"""The optimization lab (tools/lab.py) and its committed records (docs/lab/): offline, with synthetic
media and a stub backend; the GPU programme itself runs through the app (docs/plans/lab/)."""

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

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


def test_frozen_panorama_workloads_keep_upstream_megapixel_convention():
    import math

    program = json.loads((DOCS / 'panorama.manifest.json').read_text(encoding='utf-8'))
    capture = program['workloads']['panorama-capture']
    capture_side = round(math.sqrt(2 * 1024**2) / 8) * 8
    assert [capture['panorama']['scene']['camera'][key] for key in ('width', 'height')] == [capture_side] * 2
    assert capture['contract']['size'] == [round(capture_side / 32) * 32] * 2
    erp_height = round(math.sqrt(4 * 1024**2 / 2) / 32) * 32
    for name in ('panorama-outpaint', 'panorama-seam'):
        workload = program['workloads'][name]
        assert workload['panorama']['scene']['width'] == erp_height * 2
        assert workload['contract']['size'] == [erp_height * 2, erp_height]


def test_freefield_trials_require_only_the_selected_style_or_prompt_writer():
    m = lab.load_manifest(DOCS / "freefield.manifest.json")
    cases = {c["id"]: c for c in m["cases"]}
    styles = {}
    for case in cases.values():
        if case["workload"] == "freefield-styles":
            request = m["workloads"][case["workload"]]["request"] | case.get("request", {})
            adapter, = [f for f in lab.model_files(m, case) if Path(f).name.startswith("krea2_") and "turbo" not in f]
            styles[request["style"]] = adapter
    assert len(styles) == len(set(styles.values())) == 9
    plain = lab.model_files(m, cases["create-image-default"])
    expanded = lab.model_files(m, cases["create-image-caption"])
    assert not any("prompt_upsampler" in f for f in plain)
    assert any("prompt_upsampler" in f for f in expanded)
    assert set(plain) < set(expanded)


def test_each_freefield_workflow_has_a_distinct_experiment_for_its_baseline():
    manifest = lab.load_manifest(DOCS / "freefield.manifest.json")
    for workload in manifest["workloads"]:
        cases = [c for c in manifest["cases"] if c["workload"] == workload]
        baseline, = [c for c in cases if c["role"] == "baseline"]
        candidates = [c for c in cases if c["role"] == "candidate"]
        assert candidates, workload
        default = lab.config(manifest, baseline)
        for candidate in candidates:
            experiment = lab.config(manifest, candidate)
            assert any(experiment[key] != default[key] for key in ("request", "env")), candidate["id"]


def test_freefield_matte_and_photodump_contracts_inspect_decoded_pixels(tmp_path):
    from PIL.PngImagePlugin import PngInfo

    m = lab.load_manifest(DOCS / "freefield.manifest.json")
    matte = m["workloads"]["freefield-remove-bg"]["contract"]
    batch = m["workloads"]["freefield-photodump"]["contract"]
    source, output = tmp_path / "source.png", tmp_path / "matte.png"
    im = Image.new("RGB", (8, 8), "orange")
    im.save(source)
    im.putalpha(255)
    im.save(output)
    assert any("matte" in p for p in lab.inspect("image", [output], matte, source))
    im.putpixel((0, 0), (*im.getpixel((0, 0))[:3], 0))
    im.save(output)
    assert lab.inspect("image", [output], matte, source) == []
    im.putpixel((0, 0), (10, 20, 30, 0))
    im.save(output)
    assert any("RGB" in p for p in lab.inspect("image", [output], matte, source))

    paths = []
    for i in range(4):
        p = tmp_path / f"photo-{i}.png"
        im.putpixel((1, 1), (i, 140, 255, 255))
        im.save(p)
        paths.append(p)
    assert lab.inspect("image", paths, batch) == []
    metadata = PngInfo()
    metadata.add_text("different", "file bytes")
    im.save(paths[0], pnginfo=metadata)
    assert any("repeats" in p for p in lab.inspect("image", paths, batch))


def test_upscale_trials_check_their_selected_dimensions_and_alpha(tmp_path):
    source = tmp_path / "source.png"
    output = tmp_path / "upscaled.png"
    image = Image.effect_noise((16, 8), 60).convert("RGBA")
    image.putalpha(image.getchannel("R"))
    image.save(source)
    manifest = lab.load_manifest(DOCS / "freefield.manifest.json")
    configs = {t["config"]["request"]["scale"]: t["config"] for t in lab.trials(manifest)
               if t["case"]["workload"] == "freefield-upscale"}
    assert set(configs) == {2, 4}
    for scale, cfg in configs.items():
        size = tuple(n * scale for n in image.size)
        rgb = image.convert("RGB").resize(size)
        rgb.putalpha(image.getchannel("A").resize(size, Image.Resampling.LANCZOS))
        rgb.save(output)
        assert lab.inspect("image", [output], cfg["contract"], source) == []
        rgb.putalpha(255)
        rgb.save(output)
        assert any("alpha" in p for p in lab.inspect("image", [output], cfg["contract"], source))
        assert any(f"{scale}x" in p for p in lab.inspect("image", [source], cfg["contract"], source))


def test_inpaint_contract_checks_the_grown_red_channel_mask(tmp_path):
    manifest = lab.load_manifest(DOCS / "freefield.manifest.json")
    contract = manifest["workloads"]["freefield-inpaint"]["contract"]
    source, mask, output = (tmp_path / f"{name}.png" for name in ("source", "mask", "output"))
    original = Image.effect_noise((1024, 1024), 50).convert("RGB")
    original.save(source)
    brush = Image.new("RGB", original.size, (0, 255, 255))
    brush.putpixel((40, 40), (128, 0, 0))
    brush.save(mask)
    assert "no pixels inside" in lab.inspect("image", [source], contract, source, mask)[0]
    original.putpixel((48, 40), (255, 0, 0))
    original.save(output)
    assert lab.inspect("image", [output], contract, source, mask) == []
    original.putpixel((48, 41), (255, 0, 0))
    original.save(output)
    assert lab.inspect("image", [output], contract, source, mask) == [
        "output.png: protected pixels changed outside the grown brush mask: 1"
    ]


def test_panorama_inputs_are_hashed_and_refused_if_changed(tmp_path, monkeypatch):
    import hashlib

    monkeypatch.setattr(lab, "ROOT", tmp_path)
    folder = tmp_path / "artifacts/panorama/fixtures"
    folder.mkdir(parents=True)
    path = folder / "synthetic.png"
    path.write_bytes(b"synthetic")
    fixture = {"path": "artifacts/panorama/fixtures/synthetic.png", "sha256": hashlib.sha256(b"synthetic").hexdigest()}
    assert lab.fixture_bytes(fixture) == b"synthetic"
    m = manifest()
    m["workloads"]["w"]["panorama"] = {"assets": {"background": fixture}, "scene": {"camera": {"roll": 20}}}
    before = lab.trials(m)[0]["hash"]
    m["workloads"]["w"]["panorama"]["scene"]["camera"]["roll"] = 25
    assert lab.trials(m)[0]["hash"] != before
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        lab.fixture_bytes(fixture)
    with pytest.raises(ValueError, match="fixture directory"):
        lab.fixture_bytes({**fixture, "path": "outside.png"})


def test_panorama_trial_uses_backend_capture_identity(tmp_path, monkeypatch):
    import io
    monkeypatch.setattr(lab, "fixture_bytes", lambda fixture: b"synthetic")
    monkeypatch.setattr(lab.urllib.request, "urlopen", lambda *args, **kw: io.BytesIO(b'{"id": 17}'))
    calls = []
    def http(route, body, **kwargs):
        calls.append((route, body))
        if route == "/panoramas":
            return {"id": "scene", "revision": 1}
        if "/capture?" in route:
            return {"id": "immutable-capture"}
        assert kwargs['timeout'] == 600  # Cold SHA256 validation reads the pinned model files.
        return {"id": 123}
    monkeypatch.setattr(lab, "http", http)
    cfg = {"pipeline": "panorama.edit", "panorama": {"assets": {"bg": {"path": "background.png"}}, "scene": {"background": "bg"}},
           "request": {"mode": "capture", "cache": False}}
    assert lab.submit_panorama(cfg) == {"id": 123}
    assert calls == [("/panoramas", {"background": 17}), ("/panoramas/scene/capture?revision=1", {}),
                     ("/panoramas/scene/generate", {"mode": "capture", "cache": False, "revision": 1, "capture": "immutable-capture"})]
    assert cfg["panorama"]["scene"]["background"] == "bg"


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
    Image.new("RGB", (64, 32), (255, 90, 0)).save(flat)
    contract = {"kind": "image", "count": 1, "size": [64, 64]}
    assert lab.inspect("image", [good], contract) == []
    problems = lab.inspect("image", [flat], contract)
    assert any("64x32" in p for p in problems) and any("uniform" in p for p in problems)
    assert any("2 outputs" in p for p in lab.inspect("image", [good, good], contract))
    assert lab.difference(good, good) == 0.0 and lab.difference(good, flat) is None  # sizes differ: not comparable


def test_outpaint_contract_measures_only_the_requested_fill_area(tmp_path):
    source, result = tmp_path / "source.png", tmp_path / "result.png"
    image = Image.new("RGBA", (8, 2), "navy")
    image.paste((0, 255, 0, 255), (0, 0, 2, 2))
    image.save(source)
    contract = {"kind": "image", "min_green_fill": 0.5}
    image.paste((50, 80, 100, 244), (0, 0, 1, 2))
    image.putpixel((1, 0), (5, 250, 5, 255))
    image.save(result)
    assert lab.inspect("image", [result], contract, source) == ["result.png: 0.00% of green area filled, minimum 50%"]
    image.paste((50, 80, 100, 245), (0, 0, 1, 2))
    image.save(result)
    assert lab.inspect("image", [result], contract, source) == []
    assert "missing outpaint reference" in lab.inspect("image", [result], contract)[0]
    Image.new("RGB", image.size).save(source)
    assert "no opaque green" in lab.inspect("image", [result], contract, source)[0]
    Image.new("RGB", (2, 8)).save(source)
    assert "size differs" in lab.inspect("image", [result], contract, source)[0]


def test_wrap_contract_compares_visible_edges_with_interior_columns(tmp_path):
    from PIL import ImageChops

    output = tmp_path / "panorama.png"
    image = Image.new("RGBA", (8, 8))
    for x in range(image.width):
        image.paste((x * 30, 100, 80, 255), (x, 0, x + 1, 8))
    image.save(output)
    contract = {"kind": "image", "continuous_wrap": True}
    assert "wrap jump 70.00/255 exceeds strongest interior jump 10.00/255" in lab.inspect("image", [output], contract)[0]
    assert lab.inspect("image", [output], {"kind": "image"}) == []
    for offset in (-1, 1):
        ImageChops.offset(image, offset, 0).save(output)
        assert f"wrap jump 70.00/255 at offset {offset:+d} px" in lab.inspect("image", [output], contract)[0]
    ImageChops.offset(image, 2, 0).save(output)
    assert lab.inspect("image", [output], contract) == []
    image.putalpha(0)
    image.save(output)
    assert lab.inspect("image", [output], contract) == []


def test_a_video_output_is_held_to_frames_fps_and_audio():
    import hashlib
    from video_footage import FOOTAGE as clip

    assert hashlib.sha256(clip.read_bytes()).hexdigest() == json.loads(clip.with_suffix(".json").read_bytes())["sha256"]
    contract = {"kind": "video", "count": 1, "size": [640, 640], "fps": 24, "frames": 124, "audio": True}
    assert lab.inspect("video", [clip], contract) == []
    assert any("frames" in p for p in lab.inspect("video", [clip], {**contract, "frames": 125}))
    assert any("audio" in p for p in lab.inspect("video", [clip], {**contract, "audio": False}))
    assert lab.difference(clip, clip) == 0.0


def test_the_summary_keeps_denominators_and_leaves_the_unmeasured_unknown():
    m = manifest()
    ts = {t["case"]["id"] + str(t["repeat"]): t["id"] for t in lab.trials(m)}
    timings = {"total": 20.0, "phases": {"sampling": 15.0}, "steps": 30, "peak_vram_gib": 6.0,
               "memory": {"peak_reserved_gib": 7.0, "resident_allocated_gib": 5.0}}
    rows = [
        {"type": "attempt", "trial": ts["base0"], "reason": None, "timings": timings, "host": {}, "files": ["outputs/1.png"],
         "warmth": "cold-load"},
        {"type": "trial", "trial": ts["base0"], "case": "base", "role": "baseline", "workload": "w", "status": "passed",
         "reason": None, "detail": None, "expect": None, "attempts": 1, "attempt_reasons": [None], "candidate": None},
        {"type": "attempt", "trial": ts["cand0"], "reason": None, "timings": {**timings, "total": 10.0, "memory": None},
         "host": {}, "files": ["outputs/2.png"], "warmth": "cold-load"},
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
    # With a warm repeat beside the cold one, a cold candidate's times are held to the cold repeat.
    warm = [{"type": "attempt", "trial": ts["base1"], "reason": None, "timings": {**timings, "total": 5.0}, "host": {},
             "files": [], "warmth": "warm-from-ram"}, {**rows[1], "trial": ts["base1"]}]
    cand = next(c for c in lab.summarise(rows + warm, m)["comparisons"] if c["candidate"] == "x")
    assert cand["vs_baseline"]["timing_reference"] == ts["base0"] and cand["vs_baseline"]["time_ratio"] == 0.5


@pytest.mark.parametrize("candidate, references, timed", [
    ("cold-load", ["cold-load", "warm-from-ram"], 0),
    ("warm-resident", ["unknown (reattached)", "warm-resident"], 1),
    ("cold-load", ["warm-resident", "warm-from-ram"], None),  # no cold reference: times unknown, not mixed
    ("cold-load", ["unknown (reattached)", "warm-resident"], None),
    ("unknown (reattached)", ["cold-load", "warm-resident"], None),  # the candidate's own warmth unknown
    (None, [None, None], None),  # warmth not recorded on either side
])
def test_times_compare_only_under_the_same_known_warmth_while_outputs_always_compare(candidate, references, timed):
    m = manifest()
    ts = {t["case"]["id"] + str(t["repeat"]): t["id"] for t in lab.trials(m)}

    def attempt(trial, total, warmth):
        return {"type": "attempt", "trial": trial, "reason": None, "host": {}, "files": [f"outputs/{trial}.png"],
                "timings": {"total": total, "phases": {"sampling": total / 2}, "memory": {"peak_reserved_gib": 6.0}},
                **({"warmth": warmth} if warmth else {})}

    def final(trial, case, role):
        return {"type": "trial", "trial": trial, "case": case, "role": role, "workload": "w", "status": "passed",
                "reason": None, "detail": None, "expect": None, "attempts": 1, "attempt_reasons": [None],
                "candidate": "x" if role == "candidate" else None}

    rows = [attempt(ts["base0"], 100.0, references[0]), final(ts["base0"], "base", "baseline"),
            attempt(ts["base1"], 40.0, references[1]), final(ts["base1"], "base", "baseline"),
            attempt(ts["cand0"], 50.0, candidate), final(ts["cand0"], "cand", "candidate")]
    vs = next(c for c in lab.summarise(rows, m, diff=lambda a, b: 2.5)["comparisons"] if c["candidate"] == "x")["vs_baseline"]
    assert vs["mean_abs_pixel"] == 2.5 and vs["reference"] == ts["base1"]  # the output is compared regardless
    if timed is None:
        assert vs["timing_reference"] is None and vs["time_ratio"] is None and vs["phase_ratios"] is None
        assert vs["peak_reserved_delta_gib"] is None
    else:
        ref = ts[f"base{timed}"]
        assert vs["timing_reference"] == ref and vs["time_ratio"] == round(50.0 / (100.0, 40.0)[timed], 3)
        assert vs["phase_ratios"] == {"sampling": vs["time_ratio"]} and vs["peak_reserved_delta_gib"] == 0.0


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
    pid, proc, env, boots, jobs_since_boot = None, None, None, 0, 0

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


def test_a_blocked_case_is_recorded_without_any_attempt(tmp_path, monkeypatch):
    m = manifest()
    run, calls = make_run(tmp_path, monkeypatch, m, [])
    run.trial(lab.trials(m)[3])
    [row] = run.rows()
    assert calls == [] and row["status"] == "unexecuted" and row["reason"] == "implementation"


@pytest.mark.parametrize("persisted, current, budget, calls_expected, status", [
    # A settled attempt (a pass, or a reason no retry helps) recorded before the run stopped,
    # with or without the job still named in state.json: the trial is finalised, nothing re-run.
    ([None], None, 2, 0, "passed"),
    ([None], "recorded", 2, 0, "passed"),
    (["oom", None], None, 3, 0, "passed"),
    (["incompatible-request"], None, 2, 0, "incompatible"),
    (["contract"], "recorded", 2, 0, "failed"),
    # A retryable failure inside the budget gets the remaining attempt; at the budget, none.
    (["oom"], None, 2, 1, "passed"),
    (["oom", "oom"], None, 2, 0, "failed"),
])
def test_resuming_never_runs_a_settled_attempt_again(tmp_path, monkeypatch, persisted, current, budget,
                                                      calls_expected, status):
    m = manifest()
    m["cases"][1]["attempts"] = budget
    t = lab.trials(m)[2]
    run, calls = make_run(tmp_path, monkeypatch, m, [None])
    monkeypatch.setattr(lab, "owned", lambda proc: object())  # even with the backend up, a recorded job is not observed twice
    for n, reason in enumerate(persisted, 1):
        run.record({"type": "attempt", "trial": t["id"], "attempt": n, "job": 40 + n, "reason": reason})
    if current == "recorded":
        run.state["current"] = {"trial": t["id"], "attempt": len(persisted), "job": 40 + len(persisted)}
    run.safe_job = lambda j: {"id": j, "status": "done"}
    run.trial(t)
    final = run.rows()[-1]
    assert len(calls) == calls_expected and all(r is None for _, _, r in calls)
    assert final["type"] == "trial" and final["status"] == status and final["attempts"] == len(persisted) + calls_expected
    assert not any(r.get("interrupted") for r in run.rows())


@pytest.mark.parametrize("exc, reason", [
    (ConnectionResetError(10054, "reset by peer"), "transport"),
    (TimeoutError("read timed out"), "transport"),
    (json.JSONDecodeError("Expecting value", "", 0), "error"),
    (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"), "error"),
    (RuntimeError("backend did not start"), "crash"),
])
def test_a_transport_or_decoding_failure_is_one_attempt_and_the_next_trial_still_runs(tmp_path, monkeypatch, exc, reason):
    m = manifest()
    ts = lab.trials(m)
    run, _ = make_run(tmp_path, monkeypatch, m, [])
    stopped, script = [], [exc, None, None]

    def attempt(t, n, reattach):
        step = script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return {"reason": step}

    run.attempt = attempt
    run.backend.stop = lambda: stopped.append(1)
    run.trial(ts[2])  # cand: the failure, then its retry passes
    run.trial(ts[0])  # an independent trial afterwards
    finals = [r for r in run.rows() if r["type"] == "trial"]
    assert [f["status"] for f in finals] == ["passed", "passed"]
    assert finals[0]["attempt_reasons"] == [reason, None]
    first = next(r for r in run.rows() if r["type"] == "attempt")
    assert first["reason"] == reason and first["error"]
    assert stopped == ([1] if reason in ("transport", "crash") else [])  # a fresh backend before the retry


@pytest.mark.parametrize("process, silent_s, cpu_moves, end, available", [
    ("alive", 40, True, None, 8),  # Slow replies with sufficient RAM still allow progress.
    ("alive", 40, False, "stall", 8),
    ("gone", 3, True, "crash", 8),
    ("alive", 40, True, "memory-pressure", 7.9),  # Active computation cannot excuse host exhaustion.
    ("alive", 0, True, "memory-pressure", 7.9),  # A just-finished job must not start the next under pressure.
])
def test_a_backend_that_does_not_answer_is_judged_by_its_process_not_by_its_reply(tmp_path, monkeypatch, process,
                                                                                    silent_s, cpu_moves, end, available):
    import urllib.error

    m = manifest()
    run, _ = make_run(tmp_path, monkeypatch, m, [])
    clock = [0.0]
    monkeypatch.setattr(lab.time, "time", lambda: clock[0])
    monkeypatch.setattr(lab.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(lab, "owned", lambda proc: object() if process == "alive" else None)

    class Sampler:
        child = None

        def __init__(self, pid):
            pass

        def sample(self):
            return {"cpu_s": clock[0] if cpu_moves else 1.0, "io_read": 0, "available_ram_gib": available}

        def close(self):
            return {}

    def http(path, *a, **k):
        if clock[0] < silent_s:
            raise urllib.error.URLError(TimeoutError("timed out"))
        return {"status": "done", "progress": 1.0}

    monkeypatch.setattr(lab, "Sampler", Sampler)
    monkeypatch.setattr(lab, "http", http)
    cancelled = []
    stopped = []
    run.backend.stop = lambda: stopped.append(json.loads(run.state_path.read_text())["current"].get("ending"))
    # What a runner killed at the cancel leaves on disk: the verdict is saved before the DELETE.
    run.cancel = lambda j: cancelled.append((j, json.loads(run.state_path.read_text())["current"].get("ending")))
    run.state["current"] = {"trial": "t", "attempt": 1, "job": 7}
    seen = run.observe(7, {**m["cases"][0], "stall_s": 10, "max_s": 1000}, "t", 0.0)
    assert seen["end"] == end
    assert (seen["job"] or {}).get("status") == ("done" if end is None or silent_s == 0 else None)
    assert cancelled == ([(7, "stall")] if end == "stall" else [])
    assert stopped == (["memory-pressure"] if end == "memory-pressure" else [])
    assert not lab.retryable("memory-pressure")


def refusal(code):
    import urllib.error

    return urllib.error.HTTPError("http://127.0.0.1/jobs/41", code, "x", {}, None)


@pytest.mark.parametrize("reply, reattached", [
    ("timeout", True),  # no answer in time is no answer: the saved job is observed, not submitted again
    ("reset", True),
    ("answer", True),
    (500, True),  # an error from a live backend says nothing about the job
    (404, False),  # the backend says it has no such job: only then a new attempt
])
def test_resume_keeps_the_saved_job_of_a_live_backend_unless_the_backend_denies_it(tmp_path, monkeypatch, reply, reattached):
    import urllib.error

    m = manifest()
    t = lab.trials(m)[2]
    run, calls = make_run(tmp_path, monkeypatch, m, [None])
    run.state["current"] = {"trial": t["id"], "attempt": 1, "job": 41}
    monkeypatch.setattr(lab, "owned", lambda proc: object())  # the backend this run started is still up

    def http(path, *a, **k):
        if reply == "timeout":
            raise urllib.error.URLError(TimeoutError("timed out"))
        if reply == "reset":
            raise ConnectionResetError(10054, "reset")
        if reply == "answer":
            return {"id": 41, "status": "running", "progress": 0.4}
        raise refusal(reply)

    monkeypatch.setattr(lab, "http", http)
    run.trial(t)
    # A denied job was still submitted: it used attempt 1, and the fresh job is attempt 2.
    assert calls == [(t["id"], 1, 41) if reattached else (t["id"], 2, None)]
    assert any(r.get("interrupted") for r in run.rows()) == (not reattached)


@pytest.mark.parametrize("settings, process, port, started", [
    ("same", "ours", "ours", False),  # ours, with these settings: kept, however slowly it answers
    ("other", "ours", "ours", True),
    ("same", "gone", "none", True),
    ("same", "ours", "another", True),  # someone else answers on the port: start() refuses it
])
def test_ensure_keeps_its_own_backend_and_never_judges_it_by_a_slow_reply(monkeypatch, settings, process, port, started):
    import psutil

    me = psutil.Process()
    monkeypatch.setattr(lab, "owned", lambda proc: me if process == "ours" else None)
    monkeypatch.setattr(lab, "listener", lambda p: {"ours": me, "none": None,
                                                    "another": type("P", (), {"pid": -1})()}[port])

    def http(*a, **k):
        raise AssertionError("ensure() must not ask the backend")

    monkeypatch.setattr(lab, "http", http)
    b = lab.Backend(REPO_ROOT, {"server": {"pid": me.pid, "created": me.create_time()}, "server_env": {"A": "1"}})
    starts = []
    b.start = lambda env, hole: starts.append(env)
    b.ensure({"A": "1"} if settings == "same" else {"A": "2"}, None)
    assert bool(starts) == started


# ---- checkpoint and journal across a killed runner -----------------------------------------------

@pytest.mark.parametrize("server, jobs, fresh_after_resume", [
    ({"pid": 5, "created": 1.0}, 1, False),  # the kept backend already ran a job: the next one is warm
    ({"pid": 5, "created": 1.0}, 0, True),
    (None, 3, True),  # no backend recorded: whatever starts next is a fresh process
])
def test_a_resumed_run_keeps_what_its_backend_has_already_run(tmp_path, monkeypatch, server, jobs, fresh_after_resume):
    m = manifest()
    monkeypatch.setattr(lab, "RUNS", tmp_path)
    run = lab.Run("r", m, None)
    run.backend.proc, run.backend.jobs_since_boot = server, jobs
    run.save_state(current={"trial": "t", "attempt": 1, "job": 9})
    again = lab.Run("r", m, None)  # the runner killed and started again
    assert (again.backend.jobs_since_boot == 0) == fresh_after_resume


def test_a_checkpoint_write_cut_short_leaves_the_previous_checkpoint(tmp_path, monkeypatch):
    m = manifest()
    run, _ = make_run(tmp_path, monkeypatch, m, [])
    run.save_state(current={"trial": "t", "attempt": 1, "job": 7})

    def killed(fd):
        raise KeyboardInterrupt  # the runner terminated after writing part of the new checkpoint

    monkeypatch.setattr(lab.os, "fsync", killed)
    with pytest.raises(KeyboardInterrupt):
        run.save_state(current={"trial": "t", "attempt": 2, "job": 8})
    monkeypatch.undo()
    monkeypatch.setattr(lab, "RUNS", tmp_path)
    assert lab.Run("r", m, None).state["current"] == {"trial": "t", "attempt": 1, "job": 7}


@pytest.mark.parametrize("damaged", ["", "{\"server\": {\"pid\": 12", "\x00\x00\x00", "[1, 2"])
def test_an_unreadable_checkpoint_is_rebuilt_from_the_journal(tmp_path, monkeypatch, damaged):
    # A checkpoint an older lab left torn: the run still resumes, and cleanup still finds the
    # processes the journal says it started and never stopped.
    m = manifest()
    monkeypatch.setattr(lab, "RUNS", tmp_path)
    run = lab.Run("r", m, None)
    for row in ({"event": "start", "role": "vite", "pid": 11, "created": 1.0},
                {"event": "start", "role": "backend", "pid": 21, "created": 2.0, "boot": 1},
                {"event": "stop", "role": "backend", "pid": 21, "created": 2.0},
                {"event": "start", "role": "backend", "pid": 22, "created": 3.0, "boot": 2}):
        run.record({"type": "process", **row})
    run.state_path.write_text(damaged, encoding="utf-8")
    again = lab.Run("r", m, None)
    assert again.backend.proc == {"pid": 22, "created": 3.0} and again.backend.env is None
    assert again.vite == [{"pid": 11, "created": 1.0}] and again.backend.boots == 2
    assert again.state.get("current") is None
    assert (again.dir / "state.json.unreadable").read_text(encoding="utf-8") == damaged


A, B, NPM, NODE = ({"pid": 21, "created": 2.0}, {"pid": 22, "created": 3.0}, {"pid": 11, "created": 1.0},
                   {"pid": 12, "created": 1.5})


def started(role, p, boot=None):
    return {"type": "process", "event": "start", "role": role, **p, **({"boot": boot} if boot else {})}


def stopped(role, p):
    return {"type": "process", "event": "stop", "role": role, **p}


@pytest.mark.parametrize("checkpoint, journal, server, env, vite", [
    # killed after start() journaled backend B, before the checkpoint was saved again
    ({"server": None, "server_env": None}, [started("backend", B, 1)], B, None, []),
    ({"server": A, "server_env": {"S": "1"}}, [started("backend", A, 1), stopped("backend", A), started("backend", B, 2)],
     B, None, []),
    # killed after a stop was journaled
    ({"server": A, "server_env": {"S": "1"}}, [started("backend", A, 1), stopped("backend", A)], None, None, []),
    # checkpoint and journal agree: the checkpoint's settings stand
    ({"server": A, "server_env": {"S": "1"}}, [started("backend", A, 1)], A, {"S": "1"}, []),
    # vite: the npm shell is checkpointed before it is journaled, the listening node the other way round
    ({"server": None, "vite": [NPM]}, [started("vite", NODE)], None, None, [NPM, NODE]),
    ({"server": None, "vite": [NPM, NODE]}, [started("vite", NPM), started("vite", NODE), stopped("vite", NODE),
                                            stopped("vite", NPM)], None, None, []),
    # a journal without process records (an older lab): the checkpoint stands
    ({"server": A, "server_env": {"S": "1"}}, [{"type": "attempt", "trial": "t", "attempt": 1}], A, {"S": "1"}, []),
])
def test_a_readable_checkpoint_is_reconciled_with_the_processes_the_journal_records(tmp_path, monkeypatch, checkpoint,
                                                                                     journal, server, env, vite):
    m = manifest()
    monkeypatch.setattr(lab, "RUNS", tmp_path)
    run = lab.Run("r", m, None)
    for row in journal:
        run.record(row)
    run.state_path.write_text(json.dumps(checkpoint), encoding="utf-8")
    again = lab.Run("r", m, None)
    assert again.backend.proc == server and again.backend.env == env and again.vite == vite


def test_cleanup_ends_a_backend_the_checkpoint_missed_but_the_journal_recorded(tmp_path, monkeypatch, sleeper):
    m = manifest()
    monkeypatch.setattr(lab, "RUNS", tmp_path)
    run = lab.Run("r", m, None)
    run.save_state()  # a valid checkpoint without a server
    run.record(started("backend", lab.ident(sleeper.pid), 1))  # the runner was killed right after this
    again = lab.Run("r", m, None)
    assert again.backend.serving() is False  # not on the port, so the next trial would start its own...
    again.stop_all()  # ...after cleanup has ended this one
    assert sleeper.wait(timeout=30) is not None
    assert lab.read_journal(again.results)[-1]["event"] == "stop"


@pytest.mark.parametrize("tail, kept", [
    ("", 2),  # a clean journal
    ('{"type": "attempt", "trial": "t", "rea', 2),  # an append cut short: left out
    ('{"type": "trial", "trial": "t", "status": "passed"}', 3),  # complete, only its newline lost
    ('{"type": "attempt", "trial": "t", "note": "é', 2),
])
def test_a_journal_append_cut_short_keeps_every_complete_record(tmp_path, monkeypatch, tail, kept):
    m = manifest()
    run, _ = make_run(tmp_path, monkeypatch, m, [])
    run.record({"type": "process", "event": "start", "role": "backend", "pid": 1, "created": 1.0})
    run.record({"type": "attempt", "trial": "t", "attempt": 1, "reason": "oom"})
    with run.results.open("a", encoding="utf-8") as f:
        f.write(tail)
    assert len(run.rows()) == kept and len(lab.read_journal(run.results)) == kept
    monkeypatch.setattr(lab, "RUNS", tmp_path)
    again = lab.Run("r", m, None)  # resuming repairs the end before appending to it
    again.record({"type": "attempt", "trial": "t", "attempt": 2, "reason": None})
    assert len(again.rows()) == kept + 1 and again.rows()[-1]["attempt"] == 2
    partial = again.dir / "results.jsonl.partial"
    assert partial.is_file() == (kept == 2 and bool(tail))


def test_a_damaged_record_before_the_end_of_the_journal_is_an_error(tmp_path):
    path = tmp_path / "results.jsonl"
    path.write_text('{"a": 1}\n{"b": \n{"c": 3}\n', encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        lab.read_journal(path)


def test_repeats_of_one_case_share_a_backend_and_the_baseline_comes_back_between_cases():
    m = manifest()
    m["cases"][1]["repeats"] = 2
    todo = lab.trials(m)  # base r0, base r1, cand r0, cand r1, blocked r0
    got = [lab.restore_after(todo, i, m["baseline_env"]) for i in range(len(todo))]
    # base runs the baseline settings: nothing to restore; cand's two repeats share one backend (the
    # second is the warm measurement), then the baseline returns before the next case.
    assert got == [False, False, False, True, False]
    assert lab.restore_after(todo[2:3], 0, m["baseline_env"])  # the last trial of a run, too


# ---- processes: the run stops only what it started -----------------------------------------------

@pytest.fixture
def sleeper():
    import sys

    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    yield p
    p.kill()
    p.wait()


@pytest.mark.parametrize("record, killed", [
    ("owned", True),
    ("reused pid", False),  # the pid it recorded now belongs to another program (another creation time)
    ("ended", False),
    ("none", False),
])
def test_cleanup_ends_a_recorded_process_only_while_it_is_the_same_process(tmp_path, monkeypatch, sleeper, record, killed):
    me = lab.ident(sleeper.pid)
    proc = {"owned": me, "reused pid": {**me, "created": me["created"] - 5.0}, "ended": {"pid": 2**22 + 3, "created": 1.0},
            "none": None}[record]
    assert (lab.owned(proc) is not None) == (record == "owned")
    for stop in ("backend", "vite"):
        monkeypatch.setattr(lab, "RUNS", tmp_path / stop)
        run = lab.Run("r", manifest(), None)
        if stop == "backend":
            run.backend.proc = proc
        else:
            run.vite = [proc] if proc else []
        run.stop_all()
        assert (sleeper.poll() is not None) == killed, stop
        assert run.state["server"] is None and run.state["vite"] == []
        if killed:
            break


def test_a_vite_port_held_by_another_program_is_refused_not_adopted(tmp_path, monkeypatch, sleeper):
    import psutil

    monkeypatch.setattr(lab, "RUNS", tmp_path)
    run = lab.Run("r", manifest(), None)
    monkeypatch.setattr(lab, "listener", lambda port: psutil.Process(sleeper.pid) if port == lab.VITE_PORT else None)
    spawned = []
    monkeypatch.setattr(lab.subprocess, "Popen", lambda *a, **k: spawned.append(a))
    with pytest.raises(RuntimeError, match=f"held by pid {sleeper.pid}"):
        run.ensure_vite()
    assert spawned == [] and run.vite == []
    run.stop_all()
    assert sleeper.poll() is None  # the foreign listener survives the run's cleanup
    run.vite = [lab.ident(sleeper.pid)]  # one this run recorded is reused as its own
    run.ensure_vite()
    assert spawned == []


def test_a_browser_case_is_unexecuted_when_vite_could_not_start(tmp_path, monkeypatch):
    m = manifest()
    m["cases"][0]["browser"] = "reload"
    run, calls = make_run(tmp_path, monkeypatch, m, [None])
    run.vite_error = "port 5173 is held by pid 1 (x), not by this run"
    run.trial(lab.trials(m)[0])
    [row] = run.rows()
    assert calls == [] and row["status"] == "unexecuted" and "5173" in row["detail"]


# ---- identities and pinned inputs ----------------------------------------------------------------

def with_files(m: dict) -> dict:
    m["workloads"]["w"]["requires"] = {"files": ["w.safetensors", "dir"]}
    return m


def test_a_trial_id_follows_the_content_of_every_model_it_loads_and_the_packages(tmp_path, monkeypatch):
    m, models, cache = with_files(manifest()), tmp_path / "models", tmp_path / "cache.json"
    (models / "dir" / "sub").mkdir(parents=True)
    (models / "w.safetensors").write_bytes(b"weights-1")
    (models / "dir" / "sub" / "config.json").write_text("{}")
    (models / "dir" / ".cache").mkdir()
    (models / "dir" / ".cache" / "lock").write_text("download bookkeeping")
    monkeypatch.setattr(lab, "packages", lambda: {"python": "3.12.0", "torch": "2.9.0"})
    lock = lab.freeze(m, tmp_path / "lock.json", models, cache)
    assert lock["identity"]["models"]["w.safetensors"].startswith("sha256:")
    assert lock["identity"]["models"]["dir"].startswith("tree:")
    ids = list(lock["trials"])
    assert lab.check_identity(m, lock, models, cache) == []
    (models / "dir" / ".cache" / "lock").write_text("other bookkeeping")
    assert lab.check_identity(m, lock, models, cache) == []  # hidden download caches are not the model

    def changed(mutate) -> tuple[list[str], list[str]]:
        mutate()
        ident = lab.identity(m, models, cache)
        return [t["id"] for t in lab.trials(m, ident)], lab.check_identity(m, lock, models, cache)

    for what, mutate in (
        ("model w.safetensors", lambda: (models / "w.safetensors").write_bytes(b"weights-2-other")),  # same path
        ("model dir", lambda: (models / "dir" / "sub" / "config.json").write_text('{"a": 1}')),
        ("model dir", lambda: (models / "dir" / "extra.bin").write_bytes(b"x")),
        ("package torch", lambda: monkeypatch.setattr(lab, "packages", lambda: {"python": "3.12.0", "torch": "2.9.1"})),
    ):
        new_ids, report = changed(mutate)
        assert new_ids != ids and any(r.startswith(what) for r in report), what


def test_the_committed_lock_holds_every_model_a_runnable_workload_loads():
    m, lock = lab.load_manifest(), lab.check_frozen(lab.load_manifest())
    for wid, w in m["workloads"].items():
        if w["pipeline"].split(":")[0] in ("freefield", "panorama"):
            continue
        files = w["requires"]["files"]
        folder = {"t2i.anima": "anima-2.9b", "t2va.h3": "minimax-h3", "t2i.moss": "moss-image"}[w["pipeline"]]
        # the whole model folder (checkpoint, LoRA, encoders, VAE, configs) and the tagger every job runs
        assert f"diffusion_models/{folder}" in files and "taggers/pixai-tagger-v1.0" in files, wid
        assert all(lock["identity"]["models"].get(f) for f in files), wid
    assert lock["identity"]["packages"]["torch"]


def pinned_run(tmp_path, monkeypatch, src):
    monkeypatch.setattr(lab, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(lab, "source", lambda: src)
    monkeypatch.setattr(lab, "host_receipt", lambda: {"gpu": {"name": "test"}})
    m = manifest()
    lock = lab.freeze(m, tmp_path / "lock.json", tmp_path, tmp_path / "cache.json")
    return lab.Run("r", m, None), m, lock


def test_a_run_pins_its_inputs_and_refuses_a_resume_with_another_programme_or_code(tmp_path, monkeypatch):
    clean = {"head": "a" * 40, "code": {"tools": "t1", "backend": "b1"}, "dirty": []}
    run, m, lock = pinned_run(tmp_path, monkeypatch, clean)
    run.pin_inputs(lock)
    pinned = run.dir / "inputs"
    assert json.loads((pinned / "manifest.json").read_text(encoding="utf-8")) == m
    assert json.loads((pinned / "receipt.json").read_text())["source"] == clean
    run.pin_inputs(lock)  # the same programme and code: resumes
    monkeypatch.setattr(lab, "source", lambda: {**clean, "head": "b" * 40})
    run.pin_inputs(lock)  # another commit with the same code trees is the same code
    other = {**lock, "manifest_sha256": "0" * 64}
    with pytest.raises(SystemExit, match="another frozen programme"):
        run.pin_inputs(other)
    with pytest.raises(SystemExit, match="another frozen programme"):
        run.pin_inputs({**lock, "trials": {**lock["trials"], "x-1-r0": "1"}})
    monkeypatch.setattr(lab, "source", lambda: {**clean, "code": {"tools": "t2", "backend": "b1"}})
    with pytest.raises(SystemExit, match="code changed"):
        run.pin_inputs(lock)
    assert json.loads((pinned / "manifest.lock.json").read_text()) == lock  # the pinned copy is untouched


@pytest.mark.parametrize("phase", ["start", "resume"])
@pytest.mark.parametrize("dirty", [["backend/module.py"], ["tools/runner.py"], ["frontend/src/view.tsx"],
                                   ["frontend/vite.config.ts"], ["backend/module.py", "tools/runner.py"]])
def test_uncommitted_code_is_refused_at_the_start_and_at_every_resume(tmp_path, monkeypatch, phase, dirty):
    # The code trees name what runs only when nothing is changed on top of them: a working-tree
    # edit keeps HEAD's trees, so it must be refused, before the inputs are pinned and after.
    clean = {"head": "a" * 40, "code": {"tools": "t1", "backend": "b1"}, "dirty": []}
    run, m, lock = pinned_run(tmp_path, monkeypatch, clean)
    if phase == "resume":
        run.pin_inputs(lock)
    pinned = sorted(p.name for p in (run.dir / "inputs").glob("*")) if phase == "resume" else []
    monkeypatch.setattr(lab, "source", lambda: {**clean, "dirty": dirty})
    with pytest.raises(SystemExit, match="uncommitted"):
        run.pin_inputs(lock)
    assert sorted(p.name for p in (run.dir / "inputs").glob("*")) == pinned  # nothing written or replaced


def test_source_reports_a_working_tree_edit_under_unchanged_trees(tmp_path, monkeypatch):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=tmp_path,
                       check=True, capture_output=True)

    for rel in lab.CODE:
        path = tmp_path / rel / "module.py" if "." not in rel.rsplit("/", 1)[-1] else tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x = 1\n")
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "c")
    monkeypatch.setattr(lab, "ROOT", tmp_path)
    before = lab.source()
    assert before["dirty"] == []
    (tmp_path / "backend" / "module.py").write_text("x = 2\n")
    after = lab.source()
    assert after["code"] == before["code"] and after["dirty"] == ["backend/module.py"]


@pytest.mark.parametrize("text", [str, str.encode])  # pynvml returns bytes in older releases
def test_the_host_receipt_names_the_gpu_and_driver(monkeypatch, text):
    import sys
    import types

    nvml = types.SimpleNamespace(
        nvmlInit=lambda: None, nvmlDeviceGetHandleByIndex=lambda i: "h",
        nvmlDeviceGetName=lambda h: text("NVIDIA GeForce RTX 3080"), nvmlSystemGetDriverVersion=lambda: text("591.86"),
        nvmlDeviceGetMemoryInfo=lambda h: types.SimpleNamespace(total=10 * 2**30),
        nvmlDeviceGetCudaComputeCapability=lambda h: (8, 6))
    monkeypatch.setitem(sys.modules, "pynvml", nvml)
    r = lab.host_receipt()
    assert r["gpu"] == {"name": "NVIDIA GeForce RTX 3080", "driver": "591.86", "memory_gib": 10.0, "compute_capability": [8, 6]}
    assert r["ram_gib"] > 0 and r["packages"]["python"]


def test_the_report_reads_the_programme_the_run_pinned(tmp_path, monkeypatch):
    src = {"head": "a" * 40, "code": {"tools": "t1"}, "dirty": []}
    run, m, lock = pinned_run(tmp_path, monkeypatch, src)
    run.pin_inputs(lock)
    t = lab.trials(m, lock["identity"])[0]
    run.record({"type": "trial", "trial": t["id"], "case": "base", "role": "baseline", "workload": "w", "status": "passed",
                "reason": None, "detail": None, "expect": None, "attempts": 1, "attempt_reasons": [None], "candidate": None})
    shots = run.dir / "browser" / t["id"]
    shots.mkdir(parents=True)
    Image.new("RGB", (1920, 1080), (20, 30, 40)).save(shots / "after-reload.png")
    (shots / "browser.json").write_text('{"ok": true}')
    monkeypatch.setattr(lab, "DOCS", tmp_path / "docs")
    monkeypatch.setattr(lab, "MANIFEST", tmp_path / "elsewhere.json")  # today's manifest is not read
    out = lab.report("r")
    assert out["denominator"] == 4 and out["counts"]["passed"] == 1
    # the browser check's screenshots and step log, committable beside the report
    assert out["browser_evidence"] == [f"r-browser/{t['id']}/after-reload.jpg", f"r-browser/{t['id']}/browser.json"]
    assert Image.open(tmp_path / "docs" / "results" / out["browser_evidence"][0]).size == (960, 540)
    assert out["source"] == src and out["lock"] == lock and out["host"] == {"gpu": {"name": "test"}}
    assert json.loads((tmp_path / "docs" / "results" / "r.json").read_text(encoding="utf-8"))["source"] == src
    monkeypatch.setattr(lab, "RUNS", tmp_path / "none")
    (tmp_path / "none" / "old").mkdir(parents=True)
    with pytest.raises(SystemExit, match="no pinned inputs"):
        lab.report("old")


# ---- the committed records -----------------------------------------------------------------------

def test_the_committed_manifest_is_frozen_and_covers_every_register_entry():
    m = lab.load_manifest()
    lab.check_frozen(m)
    reg = json.loads((DOCS / "research.json").read_text(encoding="utf-8"))
    ids = {c["id"] for c in reg["candidates"]}
    covered = set(m["covered_by_baseline"]) | {c.get("candidate") for c in m["cases"]} - {None}
    panorama = lab.load_manifest(DOCS / "panorama.manifest.json")
    lab.check_frozen(panorama, DOCS / "panorama.manifest.lock.json")
    covered |= {c.get("candidate") for c in panorama["cases"]} - {None}
    assert covered == ids
    assert {c["role"] for c in m["cases"]} == {"baseline", "fidelity", "candidate", "fault"}
    # Every workload that runs has a baseline; the ones with experimental approximations, a fidelity reference.
    runs = {c["workload"] for c in m["cases"] if not c.get("requires")}
    assert {c["workload"] for c in m["cases"] if c["role"] == "baseline"} >= runs - {"anima-t2i-expand-local"}
    # ... and every workload with a baseline, a fidelity reference with every approximation off: run
    # here, or recorded as blocked with what it needs. One that keeps an approximation says which.
    for w in {c["workload"] for c in m["cases"] if c["role"] == "baseline"}:
        fid = [c for c in m["cases"] if c["workload"] == w and c["role"] == "fidelity"]
        exact = [c for c in fid if not c.get("retains")]
        assert exact, w
        assert all(c.get("requires", {}).get("why") for c in exact if c.get("requires")), w
    assert all(isinstance(c["retains"], dict) and c["retains"] for c in m["cases"] if "retains" in c)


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

    ff = inv["freefield"]
    creative = {a["id"] for a in ff["apps"]}
    categories = [app for group in ff["categories"].values() for app in group]
    assert len(categories) == len(creative) and set(categories) == creative
    video = [app for group in ff["video_tabs"].values() for app in group]
    assert len(video) == len(set(video))
    assert set(video) == {a["id"] for a in apps if a["owner"] == "video"}
    assert all(a["owner"] == "smoke" for a in inv["smoke"]["freefield"])
    assert all(p["owner"] == a["owner"] for a in apps for p in a.get("presets", []))
    preset_steps = {a["id"]: [s["value"] for s in p["sets"] if s["field"] == "steps"]
                    for a in apps for p in a.get("presets", [])}
    assert preset_steps == {"camera-moves": [4, 4], "effects": [6]}
    stages = {a["id"]: a["prerequisite_image"] for a in apps if a.get("prerequisite_image")}
    assert set(stages) == {
        "bullet-time-splash", "bullet-time-white", "chameleon", "cinema-video", "cloud-surf",
        "mixed-media", "morph", "roller-coaster", "volcano-ad",
    }
    assert all(s["owner"] == "image" and s["task"] == "impl-flux3-klein" for s in stages.values())


def test_the_lock_resolves_every_reference_or_names_its_blocker():
    lock = json.loads((DOCS / "lock.json").read_text(encoding="utf-8"))
    assert all(len(u["commit"]) == 40 for u in lock["upstreams"])
    for m in lock["models"]:
        assert (m["revision"] is not None and len(m["revision"]) == 40) != bool(m.get("blocker")), m["file"]
    named = [x for k in ("comfyui", "custom_nodes") for x in lock[k]]
    assert all((x.get("commit") is not None) != bool(x.get("blocker")) for x in named)
    assert len(lock["unresolved"]) == sum(1 for m in lock["models"] if m.get("blocker")) + sum(1 for x in named if x.get("blocker"))


@pytest.mark.parametrize("form, config, expected", [
    ("a few unanswered requests", {"fails": 3}, {"value": "running", "misses": 3}),
    ("unanswered past the stall window", {"fails": 200}, {"thrown": "TypeError", "misses": 120}),
    ("an HTTP error status", {"fails": 0, "status": 500}, {"value": "http-500", "misses": 0}),
    ("a broken body", {"fails": 0, "broken": True}, {"thrown": "SyntaxError", "misses": 0}),
])
def test_the_browser_check_reads_through_unanswered_requests_only_within_the_stall_window(form, config, expected):
    """tools/lab_api.mjs: a rejected fetch from a starved backend is retried for 120 s and recorded;
    an HTTP answer of any status and a broken body are not retried."""
    module = (REPO_ROOT / "tools" / "lab_api.mjs").as_uri()
    js = f"""
    import {{ apiReader }} from '{module}'
    const {{ fails, status = 200, broken = false }} = {json.dumps(config)}
    let clock = 0, calls = 0
    const misses = []
    const fetchImpl = async () => {{
      if (calls++ < fails) throw new TypeError('fetch failed')
      return {{ json: async () => {{ if (broken) throw new SyntaxError('bad'); return {{ status: status === 200 ? 'running' : 'http-' + status }} }} }}
    }}
    const api = apiReader('http://127.0.0.1:1', misses, {{ fetchImpl, sleep: async (ms) => {{ clock += ms }}, now: () => clock }})
    try {{ console.log(JSON.stringify({{ value: (await api('/jobs/1')).status, misses: misses.length }})) }}
    catch (e) {{ console.log(JSON.stringify({{ thrown: e.constructor.name, misses: misses.length }})) }}
    """
    out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == expected, form


RUNNER = """
import importlib.util, json, subprocess, sys, time
spec = importlib.util.spec_from_file_location("lab", sys.argv[1]); lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)
sleep = [sys.executable, "-c", "import time; time.sleep(120)"]
starter = [sys.executable, "-c", "import subprocess, sys, time; g = subprocess.Popen(sys.argv[1:]); "
           "print(g.pid, flush=True); time.sleep(120)", *sleep]
child = lab.CHILDREN.popen(starter, stdout=subprocess.PIPE, text=True)
grandchild = int(child.stdout.readline())
sampler = lab.CHILDREN.popen(sleep)
plain = subprocess.Popen(sleep)
print(json.dumps({"contained child": child.pid, "what it started": grandchild, "contained sampler": sampler.pid,
                  "plain child": plain.pid}), flush=True)
time.sleep(120)
"""


def test_contained_children_end_with_a_killed_runner_and_plain_ones_do_not():
    """The property behind the resume fix: what an attempt starts ends with the runner, however the
    runner ends. A plain child (the control) outlives it, which is what the containment prevents."""
    import psutil

    runner = subprocess.Popen([sys.executable, "-c", RUNNER, str(REPO_ROOT / "tools" / "lab.py")],
                              stdout=subprocess.PIPE, text=True)
    procs = {form: psutil.Process(pid) for form, pid in json.loads(runner.stdout.readline()).items()}
    assert all(p.is_running() for p in procs.values())
    psutil.Process(runner.pid).kill()  # as a killed runner ends: no cleanup code runs
    runner.wait()
    gone, alive = psutil.wait_procs([p for f, p in procs.items() if f != "plain child"], timeout=15)
    survivor = procs["plain child"]
    try:
        assert not alive, [f for f, p in procs.items() if p in alive]
        assert survivor.is_running()
    finally:
        for p in procs.values():
            try:
                p.kill()
            except psutil.Error:
                pass


@pytest.mark.parametrize("role", lab.CHILD_ROLES)
@pytest.mark.parametrize("form", ["still running", "ended with the runner", "already stopped"])
def test_a_resumed_run_settles_every_journaled_attempt_child_before_starting(tmp_path, monkeypatch, role, form):
    import psutil

    run, _ = make_run(tmp_path, monkeypatch, manifest(), [])
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    child = lab.ident(proc.pid)
    if form == "ended with the runner":
        proc.kill()
        proc.wait()
    run.record({"type": "process", "event": "start", "role": role, **child, "trial": "t"})
    run.record({"type": "process", "event": "start", "role": "backend", "pid": 1, "created": 1.0, "boot": 1})
    if form == "already stopped":
        run.record({"type": "process", "event": "stop", "role": role, **child})
    before = len(run.rows())
    try:
        run.settle_children()
        stops = [r for r in run.rows()[before:] if r.get("event") == "stop"]
        if form == "already stopped":
            assert stops == []
        else:
            assert [(r["role"], r["pid"], r["was_running"]) for r in stops] == [(role, child["pid"], form == "still running")]
            assert not psutil.pid_exists(proc.pid) or proc.poll() is not None
        assert lab.recover_state(run.rows())["children"] == []
        assert lab.recover_state(run.rows())["server"] == {"pid": 1, "created": 1.0}  # the backend is not an attempt child
    finally:
        proc.kill()


@pytest.mark.parametrize("earlier", [None, "empty", "one check", "two checks"])
def test_a_browser_check_writes_where_no_earlier_check_wrote(tmp_path, earlier):
    out = tmp_path / "browser" / "trial-r0"
    for n in range({"one check": 1, "two checks": 2}.get(earlier, 0)):
        out.mkdir(parents=True)
        (out / "browser.json").write_text(json.dumps({"check": n}))
        assert lab.set_aside(out) == f"trial-r0.set-aside-{n + 1}"
    if earlier == "empty":
        out.mkdir(parents=True)
    elif earlier in ("one check", "two checks"):
        out.mkdir(parents=True)
        (out / "browser.json").write_text(json.dumps({"check": "last"}))
    aside = lab.set_aside(out)
    assert not out.exists()
    kept = sorted(p.name for p in out.parent.iterdir()) if out.parent.exists() else []
    if earlier in (None, "empty"):
        assert aside is None and kept == []
    else:
        n = {"one check": 2, "two checks": 3}[earlier]
        assert aside == f"trial-r0.set-aside-{n}" and len(kept) == n
        assert json.loads((out.parent / aside / "browser.json").read_text()) == {"check": "last"}


def test_a_resumed_browser_check_leaves_one_valid_receipt_and_journals_its_process(tmp_path, monkeypatch):
    """The gpu16 case: a check settled with a killed runner left files in the trial's directory; the
    resumed check sets them aside and writes the only receipt there, and its node process is
    journaled from start to stop."""
    run, _ = make_run(tmp_path, monkeypatch, manifest(), [])
    fake = tmp_path / "repo"
    (fake / "tools").mkdir(parents=True)
    (fake / "tools" / "lab_browser.mjs").write_text(
        "import { writeFile } from 'node:fs/promises'\n"
        "const [job, out] = process.argv.slice(2)\n"
        "const r = { ok: true, job: Number(job), steps: [], errors: [] }\n"
        "await writeFile(out + '/browser.json', JSON.stringify(r))\n"
        "console.log(JSON.stringify(r))\n")
    monkeypatch.setattr(lab, "ROOT", fake)
    stale_dir = run.dir / "browser" / "trial-r0"
    stale_dir.mkdir(parents=True)
    (stale_dir / "browser.json").write_text('{"ok": true, "job": 160, "steps": [{"what": "chip before reload"')
    result = run.browser_reload(160, "trial-r0")
    assert result["ok"] and result["set_aside"] == "trial-r0.set-aside-1"
    assert json.loads((stale_dir / "browser.json").read_text()) == {"ok": True, "job": 160, "steps": [], "errors": []}
    events = [(r["event"], r["role"], r.get("exit_code")) for r in run.rows() if r.get("type") == "process"]
    assert events == [("start", "browser-check", None), ("stop", "browser-check", 0)]
    assert lab.recover_state(run.rows())["children"] == []


OOM_ERROR = "OutOfMemoryError('CUDA out of memory')"


def scripted_run(tmp_path, monkeypatch, budget, jobs, alive=True):
    """A Run on the real trial(), attempt() and observe() code, with a scripted backend. `jobs` maps a
    job id to its status at the resume; a running job ends once its browser check has started or
    after two more polls, and a job submitted afresh (42 on) runs like one. The browser check is
    stubbed and passes. Returns the run, its browser case's trial and what the backend saw."""
    m = manifest()
    m["cases"][0].update(browser="reload", repeats=1, attempts=budget)
    t = lab.trials(m)[0]
    monkeypatch.setattr(lab, "RUNS", tmp_path)
    run = lab.Run("r", m, None)
    run.backend = StubBackend()
    run.backend.ensure = run.backend.stop = lambda *a: None
    seen = {"posts": [], "checks": [], "cancels": [], "polls": {}}

    def http(path, body=None, method=None, **k):
        if path == "/health":
            return {"loads": {}, "moves": {}}
        if path == "/jobs":
            assert k['timeout'] == 600
            seen["posts"].append(body)
            new = max(jobs) + 1
            jobs[new] = "running"
            return {"id": new}
        job = int(path.rsplit("/", 1)[-1])
        if method == "DELETE":
            seen["cancels"].append(job)
            jobs[job] = "cancelled" if jobs[job] == "running" else jobs[job]
            return {}
        polls = seen["polls"][job] = seen["polls"].get(job, 0) + 1
        status = jobs[job]
        if status == "running" and (job in seen["checks"] or polls > 2):
            jobs[job] = "done"
        return {"id": job, "status": status, "progress": 0.5, "error": OOM_ERROR if status == "failed" else None,
                "timings": {"memory": {"peak_reserved_gib": 5.0}}}

    class Sampler:  # a normal job's host: no spill to be seen in what was sampled
        child = None

        def __init__(self, pid):
            pass

        def sample(self):
            return {}

        def close(self):
            return {"device_total_gib": 10.0, "device_peak_used_gib": 6.0, "process_shared_peak_gib": 0.05}

    def browser_reload(job, trial):
        seen["checks"].append(job)
        return {"ok": True, "job": job}

    monkeypatch.setattr(lab, "http", http)
    monkeypatch.setattr(lab, "owned", lambda proc: object() if alive else None)
    monkeypatch.setattr(lab, "Sampler", Sampler)
    monkeypatch.setattr(lab, "tree_bytes", lambda *a, **k: 0)
    monkeypatch.setattr(lab, "inspect", lambda *a: [])
    monkeypatch.setattr(lab.time, "sleep", lambda s: None)
    run.browser_reload = browser_reload
    run.outputs = lambda job: ("image", [], [])
    return run, t, seen


def resumed_verdict(job_then, left, budget):
    """What an uninterrupted run records from the same facts, plus the interruption rule: the job's
    own failure decides a failed or cancelled job; browser evidence decides a finished one; a
    finished job whose check was lost is an interrupted attempt, which counts against the budget.
    (status, reason, attempts, jobs submitted, checks run, recovered)"""
    kept = left in ("passing check", "failing check")
    if job_then == "failed":
        return ("failed", "oom", 1, 0, 0, None) if budget == 1 else ("passed", None, 2, 1, 1, None)
    if job_then == "cancelled":
        return "failed", "cancelled", 1, 0, 0, None
    if kept:
        return ("passed", None, 1, 0, 0, True) if left == "passing check" else ("failed", "browser", 1, 0, 0, True)
    if job_then == "running":
        return "passed", None, 1, 0, 1, None
    return ("unexecuted", "interrupted", 1, 0, 0, None) if budget == 1 else ("passed", None, 2, 1, 1, None)


@pytest.mark.parametrize("budget", [1, 2])
@pytest.mark.parametrize("left", ["no check", "passing check", "failing check", "another job's check"])
@pytest.mark.parametrize("job_then", ["done", "failed", "cancelled", "running"])
def test_a_resumed_browser_trial_reaches_the_verdict_an_uninterrupted_run_would_within_its_budget(
        tmp_path, monkeypatch, job_then, left, budget):
    run, t, seen = scripted_run(tmp_path, monkeypatch, budget, {41: job_then})
    run.state["current"] = {"trial": t["id"], "attempt": 1, "job": 41}
    out = run.dir / "browser" / t["id"]
    out.mkdir(parents=True)
    if left != "no check":
        (out / "browser.json").write_text(json.dumps(
            {"ok": left == "passing check", "job": 40 if left == "another job's check" else 41, "steps": [], "errors": []}))
    run.trial(t)
    rows = run.rows()
    final = [r for r in rows if r["type"] == "trial"][-1]
    tried = [r for r in rows if r["type"] == "attempt"]
    status, reason, attempts, submitted, checks, recovered = resumed_verdict(job_then, left, budget)
    assert (final["status"], final["reason"], final["attempts"]) == (status, reason, attempts)
    assert len(tried) == final["attempts"] <= budget
    assert (len(seen["posts"]), len(seen["checks"])) == (submitted, checks)
    first = tried[0]
    assert first["job"] == 41
    if job_then in ("failed", "cancelled"):  # the job's own failure, classified as when watched
        assert first["reason"] == {"failed": "oom", "cancelled": "cancelled"}[job_then] and not first.get("interrupted")
    if job_then == "done" and recovered is None:  # finished unwatched, its check lost
        assert first["interrupted"] and first["reason"] == "interrupted"
    if final["status"] == "passed":
        b, last = tried[-1]["browser"], tried[-1]
        assert b.get("recovered") is recovered
        # Sampled from the reattach on, "no spill seen" is no evidence; a fresh job was sampled whole.
        assert last["spill"] == ("none" if last["job"] != 41 else "unknown")


@pytest.mark.parametrize("earlier, now, budget, status, reason, submitted", [
    # Restarts at the same point do not add attempts: every submitted job is one.
    ("interrupted", "finished, check lost", 2, "unexecuted", "interrupted", 0),
    ("interrupted", "backend gone", 2, "unexecuted", "interrupted", 0),
    ("oom", "finished, check lost", 2, "failed", "oom", 0),  # the last attempt the lab saw end decides
    ("oom", "backend gone", 2, "failed", "oom", 0),
    ("interrupted", "finished, check lost", 3, "passed", None, 1),  # budget left: one fresh job
    ("interrupted", "backend gone", 3, "passed", None, 1),
])
def test_restarts_never_take_a_trial_past_its_attempt_budget(tmp_path, monkeypatch, earlier, now, budget, status,
                                                            reason, submitted):
    run, t, seen = scripted_run(tmp_path, monkeypatch, budget, {41: "done", 42: "done"}, alive=now != "backend gone")
    run.record({"type": "attempt", "trial": t["id"], "attempt": 1, "job": 41, "reason": earlier,
                **({"interrupted": True} if earlier == "interrupted" else {})})
    run.state["current"] = {"trial": t["id"], "attempt": 2, "job": 42}  # stopped again, on the second job
    run.trial(t)
    rows = run.rows()
    final = [r for r in rows if r["type"] == "trial"][-1]
    assert (final["status"], final["reason"], final["attempts"]) == (status, reason, 2 + submitted)
    assert len(seen["posts"]) == submitted and len([r for r in rows if r["type"] == "attempt"]) == 2 + submitted


@pytest.mark.parametrize("job_then", ["cancelled", "running"])  # the cancel landed, or the runner stopped before it
@pytest.mark.parametrize("ending, budget, status, submitted", [
    ("stall", 1, "timed-out", 0), ("timeout", 1, "timed-out", 0), ("stall", 2, "passed", 1)])
def test_a_runner_stopped_while_cancelling_a_stalled_job_leaves_the_stall_as_the_verdict(
        tmp_path, monkeypatch, job_then, ending, budget, status, submitted):
    run, t, seen = scripted_run(tmp_path, monkeypatch, budget, {41: job_then})
    run.state["current"] = {"trial": t["id"], "attempt": 1, "job": 41, "ending": ending, "stalled_at": 0.3}
    run.trial(t)
    rows = run.rows()
    first = next(r for r in rows if r["type"] == "attempt")
    final = [r for r in rows if r["type"] == "trial"][-1]
    assert (first["job"], first["reason"], first["stalled_at_progress"]) == (41, ending, 0.3)
    assert final["status"] == status and final["attempts"] == 1 + submitted and len(seen["posts"]) == submitted
    assert seen["cancels"][:1] == [41]  # a cancel the earlier runner may not have landed is sent again


def test_a_reattached_attempt_leaves_what_it_sampled_from_the_middle_of_the_job_unknown():
    """Its sampler starts at the reattach: peaks, the RAM minimum and disk growth miss the job's start,
    so they are unknown. What the job itself records (phases, PyTorch's peaks) covers the whole job."""
    m = manifest()
    host = {"device_peak_used_gib": 9.0, "backend_rss_peak_gib": 20.0, "system_ram_available_min_gib": 1.0,
            "process_dedicated_peak_gib": 5.0, "process_shared_peak_gib": 0.1}
    timings = {"total": 10.0, "phases": {"sampling": 5.0}, "peak_vram_gib": 4.0, "memory": {"peak_reserved_gib": 5.0}}
    tids = [t["id"] for t in lab.trials(m)][:2]
    rows = []
    for tid, reattached in zip(tids, (False, True)):
        rows += [{"type": "attempt", "trial": tid, "attempt": 1, "reason": None, "timings": timings, "host": host,
                  "disk_delta_gib": 0.01, "spill": "unknown" if reattached else "none", "reattached": reattached},
                 {"type": "trial", "trial": tid, "case": "base", "role": "baseline", "workload": "w", "candidate": None,
                  "status": "passed", "reason": None, "detail": None, "expect": None, "attempts": 1, "attempt_reasons": [None]}]
    whole, partial = (next(x["metrics"] for x in lab.summarise(rows, m)["trials"] if x["trial"] == tid) for tid in tids)
    sampled = ("device_peak_used_gib", "backend_rss_peak_gib", "ram_available_min_gib", "process_dedicated_peak_gib",
               "process_shared_peak_gib", "disk_delta_gib")
    assert all(whole[k] is not None for k in sampled) and all(partial[k] is None for k in sampled)
    assert {k: partial[k] for k in ("total_s", "peak_allocated_gib", "peak_reserved_gib")} == {
        k: whole[k] for k in ("total_s", "peak_allocated_gib", "peak_reserved_gib")}
    assert partial["warmth"] == "unknown (reattached)"


def stale(recorded):
    """Why a run's recorded source does not measure the checkout's code; empty when it does. Only the
    code trees count, so a later commit of results or documents leaves a run current. It lives here, not
    in tools/, so adding it did not change the code the runs measure."""
    now = lab.source()
    return ([f"code differs: {p}" for p in lab.CODE if recorded.get("code", {}).get(p) != now["code"][p]] +
            [f"ran uncommitted: {p}" for p in recorded.get("dirty", ["(unrecorded)"])] +
            [f"checkout uncommitted: {p}" for p in now["dirty"]])


def _code_repo(tmp_path, monkeypatch):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=tmp_path,
                       check=True, capture_output=True)

    for rel in (*lab.CODE, "docs/notes.md"):
        _edit(tmp_path, rel, "x = 1\n")
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "c")
    monkeypatch.setattr(lab, "ROOT", tmp_path)
    return git


def _edit(root, rel, text="x = 2\n"):
    path = root / rel / "module.py" if "." not in rel.rsplit("/", 1)[-1] else root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.mark.parametrize("rel", lab.CODE)
def test_a_run_is_stale_after_any_code_path_changes(tmp_path, monkeypatch, rel):
    git = _code_repo(tmp_path, monkeypatch)
    recorded = lab.source()
    _edit(tmp_path, rel)
    assert any(r.startswith("checkout uncommitted") for r in stale(recorded))
    git("commit", "-qam", "edit")
    assert stale(recorded) == [f"code differs: {rel}"]


@pytest.mark.parametrize("form", ["code path missing", "ran uncommitted", "dirty unrecorded"])
def test_a_run_is_stale_when_its_record_cannot_vouch_for_the_code(tmp_path, monkeypatch, form):
    _code_repo(tmp_path, monkeypatch)
    recorded = lab.source()
    assert stale(recorded) == []
    if form == "code path missing":
        del recorded["code"]["tools"]
    elif form == "ran uncommitted":
        recorded["dirty"] = ["outside/target.txt"]
    else:
        del recorded["dirty"]
    assert stale(recorded)


def test_a_run_stays_current_after_results_and_documents_are_committed(tmp_path, monkeypatch):
    git = _code_repo(tmp_path, monkeypatch)
    recorded = lab.source()
    _edit(tmp_path, "docs/notes.md")
    git("commit", "-qam", "results")
    assert stale(recorded) == []


# The runs that measured the reviewed code, and what each was expected to show before it ran.
# Named by a document (docs/lab/results/CURRENT.json), so naming fresh runs does not change the code they measure.
RESULTS = DOCS / "results"
_current = json.loads((RESULTS / "CURRENT.json").read_text(encoding="utf-8"))
FOCUSED_RUN, RESUMED_RUN, RECOVERED_RUN, CANCELLED_RUN, HISTORY_RUN = (
    _current[k] for k in ("focused", "resumed", "recovered", "cancelled", "history"))
EXPECTED_FOCUSED = {
    ("anima-baseline", "r0"): ("passed", None), ("anima-baseline", "r1"): ("passed", None),
    ("h3-baseline", "r0"): ("passed", None), ("h3-baseline", "r1"): ("passed", None),
    ("fault-stalled-service", "r0"): ("timed-out", "stall"),
    ("fault-missing-service", "r0"): ("failed", "dependency"),
    ("fault-oom", "r0"): ("failed", "oom"),
}


def _report(run):
    return json.loads((RESULTS / f"{run}.json").read_text(encoding="utf-8"))


def _trials(report):
    """Keyed by (case, repeat) read from the trial id: a `not yet run` row has no other fields."""
    return {(t["trial"].rsplit("-", 2)[0], t["trial"].rsplit("-", 1)[-1]): t for t in report["trials"]}


def assert_test_receipt(receipt, code):
    """A focused-test receipt vouches for code only when the whole pytest process succeeded on it."""
    assert receipt.get("exit_code") == 0, "test process did not exit 0"
    assert receipt["code"] == code and receipt["dirty"] == [], "tests ran on other code"
    assert receipt["cases"] and all(c["outcome"] == "passed" for c in receipt["cases"]), "a case did not pass"


@pytest.mark.parametrize("form", ["missing exit code", "nonzero exit", "failed case", "no cases", "other code", "dirty"])
def test_a_test_receipt_is_refused_unless_the_whole_process_passed_on_the_code(form):
    code = {"tools": "a" * 40}
    receipt = {"exit_code": 0, "code": dict(code), "dirty": [], "cases": [{"id": "x::t", "outcome": "passed"}]}
    assert_test_receipt(copy.deepcopy(receipt), code)
    if form == "missing exit code":
        del receipt["exit_code"]
    elif form == "nonzero exit":
        receipt["exit_code"] = 1
    elif form == "failed case":
        receipt["cases"][0]["outcome"] = "failed"
    elif form == "no cases":
        receipt["cases"] = []
    elif form == "other code":
        receipt["code"]["tools"] = "b" * 40
    else:
        receipt["dirty"] = ["outside/target.txt"]
    with pytest.raises(AssertionError):
        assert_test_receipt(receipt, code)


def _all_started_stopped(report):
    started = {p["pid"] for p in report["processes"] if p["event"] == "start"}
    stopped = {p["pid"] for p in report["processes"] if p["event"] == "stop"}
    return bool(started) and started <= stopped


def _close_to_history(trial, history):
    """Before/after on the same case and repeat: same warmth and steps, sampling within 1.5x, reserve within 0.25 GiB."""
    now, then = trial["metrics"], history["metrics"]
    assert now["warmth"] == then["warmth"] and now.get("steps") == then.get("steps")
    assert 2 / 3 <= now["phases_s"]["sampling"] / then["phases_s"]["sampling"] <= 3 / 2
    assert abs(now["peak_reserved_gib"] - then["peak_reserved_gib"]) <= 0.25


@pytest.mark.parametrize("run", [FOCUSED_RUN, RESUMED_RUN, RECOVERED_RUN, CANCELLED_RUN])
def test_historical_runs_remain_bound_to_their_measured_revision(run):
    report = _report(run)
    measured = lab.git("rev-parse", "67cc350")
    for provenance in (report["source"], report["reported_by"]):
        assert provenance["head"] == measured and provenance["dirty"] == []
        assert set(provenance["code"]) == set(lab.CODE)
        assert provenance["code"] == {path: lab.git("rev-parse", f"{measured}:{path}") for path in lab.CODE}
    receipt = json.loads((RESULTS / f"{FOCUSED_RUN}-tests.json").read_text(encoding="utf-8"))
    assert_test_receipt(receipt, report["source"]["code"])
    assert report["host"]["gpu"]["name"] == "NVIDIA GeForce RTX 3080" and _all_started_stopped(report)


def test_the_focused_run_shows_what_was_expected_before_it_ran():
    report, history = _report(FOCUSED_RUN), _trials(_report(HISTORY_RUN))
    trials = _trials(report)
    for key, trial in trials.items():
        assert (trial["status"], trial.get("reason")) == EXPECTED_FOCUSED.get(key, ("not yet run", None)), key
    for case in ("anima-baseline", "h3-baseline"):
        cold, warm = trials[(case, "r0")], trials[(case, "r1")]
        assert cold["metrics"]["warmth"] == "cold-load" and warm["metrics"]["warmth"].startswith("warm-")
        assert warm["metrics"]["total_s"] < cold["metrics"]["total_s"]
        for repeat in (cold, warm):
            assert repeat["metrics"]["spill"] == "none"
            _close_to_history(repeat, history[(case, repeat["trial"].rsplit("-", 1)[-1])])
    assert all(trials[("h3-baseline", r)]["metrics"]["browser"]["ok"] for r in ("r0", "r1"))


def test_the_resumed_run_reattached_its_job_without_resubmitting():
    trials = _trials(_report(RESUMED_RUN))
    first, second = trials[("h3-baseline", "r0")], trials[("h3-baseline", "r1")]
    assert first["status"] == second["status"] == "passed" and first["attempts"] == second["attempts"] == 1
    assert first["metrics"]["warmth"] == "unknown (reattached)" and first["metrics"]["browser"]["ok"]
    assert second["metrics"]["job"] == first["metrics"]["job"] + 1
    _close_to_history(second, _trials(_report(HISTORY_RUN))[("h3-baseline", "r1")])


def test_the_killed_runners_browser_check_ended_with_it_and_the_resume_wrote_the_only_receipt():
    """The runner was killed while r0's browser check ran (killresume.py, outside the lab's code):
    the check's node and Chrome ended with the runner, the resume journaled it stopped before
    starting its own, set the killed check's files aside, and wrote one valid receipt for the job."""
    report, kill = _report(RESUMED_RUN), json.loads((RESULTS / f"{RESUMED_RUN}-kill.json").read_text(encoding="utf-8"))
    killed = kill["killed"]
    assert len(killed["check_tree"]) > 1 and killed["survivors_after_5s"] == []
    trial = _trials(report)[("h3-baseline", "r0")]
    assert trial["trial"] == killed["trial"] and trial["metrics"]["job"] == killed["job"]
    rows = [p for p in report["processes"] if p["role"] in lab.CHILD_ROLES]
    for pid in {p["pid"] for p in rows}:
        assert sorted(p["event"] for p in rows if p["pid"] == pid) == ["start", "stop"], pid
    settled = [p for p in rows if p.get("by") == "resume"]
    assert {(p["role"], p["trial"], p["was_running"]) for p in settled} == {
        ("browser-check", killed["trial"], False), ("sampler", killed["trial"], False)}
    assert next(p for p in settled if p["role"] == "browser-check")["pid"] == killed["check_pid"]
    checks = [p for p in rows if p["role"] == "browser-check" and p["event"] == "stop" and p.get("by") != "resume"]
    browsed = [t["trial"] for t in report["trials"] if (t.get("metrics") or {}).get("browser")]
    assert browsed and sorted(p["trial"] for p in checks) == sorted(browsed) and all(p["exit_code"] == 0 for p in checks)
    assert trial["metrics"]["browser"]["set_aside"] == f"{killed['trial']}.set-aside-1"
    receipt = json.loads((RESULTS / f"{RESUMED_RUN}-browser" / killed["trial"] / "browser.json").read_text(encoding="utf-8"))
    assert receipt["ok"] and receipt["job"] == killed["job"]


def test_the_runner_killed_after_its_browser_check_completed_kept_that_check():
    """Killed after r0's check journaled its stop and before r0's attempt row (killresume.py, outside
    the lab's code): the resume read the completed check back, ran none again, reattached the job
    and passed the trial; what its sampler saw from mid-job on is left unknown."""
    report = _report(RECOVERED_RUN)
    killed = json.loads((RESULTS / f"{RECOVERED_RUN}-kill.json").read_text(encoding="utf-8"))["killed"]
    assert killed["boundary"] == "after the check's stop, before the attempt row"
    assert killed["check_stop"]["exit_code"] == 0 and killed["attempt_rows"] == 0
    trials = _trials(report)
    first, second = trials[("h3-baseline", "r0")], trials[("h3-baseline", "r1")]
    assert first["trial"] == killed["trial"] and first["metrics"]["job"] == killed["job"]
    assert first["status"] == second["status"] == "passed" and first["attempts"] == 1
    assert second["metrics"]["job"] == first["metrics"]["job"] + 1  # nothing was submitted again
    b = first["metrics"]["browser"]
    assert b["ok"] and b["recovered"] and b["job"] == killed["job"]
    checks = [p for p in report["processes"] if p["role"] == "browser-check" and p["trial"] == killed["trial"]]
    assert [(p["event"], p["pid"]) for p in checks] == [("start", killed["check_stop"]["pid"]), ("stop", killed["check_stop"]["pid"])]
    m = first["metrics"]
    assert m["warmth"] == "unknown (reattached)" and m["spill"] == "unknown"
    assert m["device_peak_used_gib"] is m["ram_available_min_gib"] is m["disk_delta_gib"] is None
    assert m["peak_reserved_gib"] is not None and m["total_s"] is not None  # the job's own record covers it whole
    _close_to_history(second, _trials(_report(HISTORY_RUN))[("h3-baseline", "r1")])


def test_the_runner_killed_while_cancelling_a_stalled_job_kept_the_stall_and_its_budget():
    """Killed once the watchdog's stall verdict was saved and before the attempt row (killresume.py,
    outside the lab's code): the resume recorded that stall, not the `cancelled` its own DELETE
    left, retried within the two-attempt budget, and the trial timed out as an uninterrupted one does."""
    report = _report(CANCELLED_RUN)
    killed = json.loads((RESULTS / f"{CANCELLED_RUN}-kill.json").read_text(encoding="utf-8"))["killed"]
    assert killed["boundary"] == "after the stall verdict was saved, before the attempt row"
    assert killed["ending"] == "stall" and killed["attempt_rows"] == 0
    trial = _trials(report)[("fault-stalled-service", "r0")]
    assert trial["trial"] == killed["trial"]
    assert (trial["status"], trial["reason"], trial["attempts"]) == ("timed-out", "stall", 2)
    assert trial["attempt_reasons"] == ["stall", "stall"] and trial["expected_fault_seen"]
    assert report["counts"]["timed-out"] == 1 and report["denominator"] == 32 and _all_started_stopped(report)

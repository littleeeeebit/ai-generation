"""Contracts for fresh image inputs and complete per-source benchmark reporting."""

import json
import sys

import pytest
from PIL import Image, PngImagePlugin
from studio.settings import REPO_ROOT


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    import image_benchmark

    return image_benchmark


def source_set(bench, folder):
    recipes = [
        {"name": n, "prompt": f"A scene of {n}", "tags": n}
        for n in ("green", "blue", "red")
    ]
    jobs = {}
    for index, recipe in enumerate(recipes):
        for stage, pipeline in enumerate(("t2i.moss", "i2i.anima")):
            parent = 2 * index + 1 if stage else None
            prompt = bench.ARTIST + ", " + recipe["tags"] if stage else recipe["prompt"]
            request = {"prompt": prompt, "seed": index + stage}
            if stage:
                request.update(source=parent, strength=0.6, steps=30)
            else:
                request.update(variant="base", steps=50)
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text(
                "studio", json.dumps({"pipeline": pipeline, "request": request})
            )
            suffix = "anima" if stage else "moss"
            Image.new("RGB", (1024, 1024), (index * 80, stage * 100, 0)).save(
                folder / f"{recipe['name']}-{suffix}.png", pnginfo=metadata
            )
            jobs[f"{recipe['name']}-{pipeline}"] = {
                "artifact": index * 2 + stage + 1,
                "job": index * 2 + stage + 10,
                "parent": parent,
                "seed": request["seed"],
                "prompt": prompt,
            }
    (folder / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
    return recipes, jobs


def test_resume_binds_both_generations_and_rejects_a_changed_parent(
    bench, tmp_path, monkeypatch
):
    monkeypatch.setattr(bench, "RESULTS", tmp_path)
    folder = tmp_path / "resume"
    folder.mkdir()
    recipes, jobs = source_set(bench, folder)
    spec = tmp_path / "recipes.json"
    spec.write_text(json.dumps(recipes), encoding="utf-8")
    assert bench.prepare("resume", spec) == bench.prepare("resume", spec)
    jobs["blue-i2i.anima"]["parent"] = 1
    (folder / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
    with pytest.raises(ValueError, match="lineage"):
        bench.prepare("resume", spec)
    with pytest.raises(ValueError, match="three distinct"):
        bench.read_set(folder, recipes[:1] * 3)


def test_each_case_runs_on_every_image_after_a_failure(bench, tmp_path):
    recipes, _ = source_set(bench, tmp_path)
    rows = bench.read_set(tmp_path, recipes)
    command = [
        sys.executable,
        "-c",
        "import os,sys; from pathlib import Path; assert Path(sys.argv[1]).is_file(); "
        "assert Path(sys.argv[2]).is_dir(); sys.exit(os.environ['STUDIO_BENCHMARK_SCENE']=='blue')",
        "{image}",
        "{output}",
    ]
    assert not bench.apply_all(tmp_path, rows, command, "candidate", 80)
    results = json.loads((tmp_path / "candidate/results.json").read_bytes())
    assert [r["exit"] for r in results["cases"]] == [0, 1, 0]
    assert [r["source"] for r in results["cases"]] == [
        r["anima"]["sha256"] for r in rows
    ]
    assert all(r["source"] != r["input"] for r in results["cases"])


def test_panorama_video_refuses_a_different_subject_before_generation(bench, tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "RESULTS", tmp_path)
    recipes = json.loads(bench.VIDEO_SCENES.read_bytes())
    recipes[0]["motion"] = "A different subject"
    changed = tmp_path / "recipes.json"
    changed.write_text(json.dumps(recipes), encoding="utf-8")
    with pytest.raises(ValueError, match="approved walking women"):
        bench.prepare("wrong-subject", changed, video=True)


def test_freefield_still_run_blocks_only_the_stage_missing_its_video(bench, tmp_path, monkeypatch):
    lab = bench.lab
    monkeypatch.setattr(bench, "ROOT", tmp_path)
    monkeypatch.setattr(lab, "ROOT", tmp_path)
    monkeypatch.setattr(lab, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(lab, "identity", lambda *args: {"models": {}, "packages": {}})
    monkeypatch.setattr(bench, "RESULTS", tmp_path)
    folder = tmp_path / "still-check"
    folder.mkdir()
    recipes, _ = source_set(bench, folder)
    scenes = folder / "scenes.json"
    scenes.write_text(json.dumps(recipes), encoding="utf-8")
    program = lab.load_manifest(REPO_ROOT / "docs/lab/freefield.manifest.json")
    ids = {"mixed-media-still-default", "remove-bg-default"}
    program["cases"] = [c for c in program["cases"] if c["id"] in ids]
    program["workloads"] = {c["workload"]: {**program["workloads"][c["workload"]], "requires": {}}
                            for c in program["cases"]}
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(program), encoding="utf-8")
    lab.freeze(program, lock=manifest.with_suffix(".lock.json"))
    checked = []
    def inspect_run(run):
        for w in run.m["workloads"].values():
            if w.get("video_input"):
                assert w["requires"]["missing_inputs"] and "image_fixture" not in w
            else:
                assert w["image_fixture"] and not w["requires"].get("missing_inputs")
            checked.append(w["pipeline"])
    monkeypatch.setattr(lab.Run, "go", inspect_run)
    monkeypatch.setattr(lab, "report", lambda *args: None)
    monkeypatch.setattr(sys, "argv", ["lab.py", "--manifest", str(manifest), "run", "--run", folder.name, "--scenes", str(scenes)])
    lab.main()
    assert checked.count("freefield.mixed-media-still") == checked.count("freefield.remove-bg") == 3


def test_lab_compares_the_same_three_images_for_each_candidate(
    bench, tmp_path, monkeypatch
):
    monkeypatch.setattr(bench, "ROOT", tmp_path)
    recipes, _ = source_set(bench, tmp_path)
    rows = bench.read_set(tmp_path, recipes)
    workload = {"pipeline": "ref2va.h3", "request": {"references": [42, 43]}}
    cases = [{"id": name, "workload": "ref"} for name in ["base", "candidate"]]
    program = bench.expand_lab(
        {"workloads": {"ref": workload}, "cases": cases}, tmp_path, rows
    )
    assert len(program["workloads"]) == 3 and len(program["cases"]) == 6
    assert [c["workload"] for c in program["cases"][:3]] == [
        c["workload"] for c in program["cases"][3:]
    ]
    for w in program["workloads"].values():
        field, fixture = w["image_fixture"]
        assert (tmp_path / fixture["path"]).is_file()
        bench.bind_image(w["request"], field, 99)
        assert w["request"]["references"] == [99, 43]
    assert workload["request"]["references"] == [42, 43]


def test_moodboard_rotates_three_distinct_references_and_freezes_their_order(bench, tmp_path, monkeypatch):
    m = bench.lab.load_manifest(REPO_ROOT / "docs/lab/freefield.manifest.json")
    key = "freefield-moodboard"
    case = next(c for c in m["cases"] if c["workload"] == key)
    monkeypatch.setattr(bench, "ROOT", tmp_path)
    recipes, _ = source_set(bench, tmp_path)
    rows = bench.read_set(tmp_path, recipes)
    m = bench.expand_lab({**m, "cases": [case], "workloads": {key: m["workloads"][key]}}, tmp_path, rows)
    expected = [r["name"] for r in rows]
    for i, trial in enumerate(bench.lab.trials(m)):
        cfg = trial["config"]
        fixtures = dict([cfg["image_fixture"]], **cfg["reference_fixtures"])
        assert list(fixtures) == ["style1", "style2", "style3"]
        assert len({f["sha256"] for f in fixtures.values()}) == 3
        for offset, fixture in enumerate(fixtures.values()):
            assert (tmp_path / fixture["path"]).name.startswith(expected[(i + offset) % 3] + "-")
    hashes = [t["hash"] for t in bench.lab.trials(m)]
    refs = m["workloads"][key + "-" + expected[0]]["reference_fixtures"]
    refs["style2"], refs["style3"] = refs["style3"], refs["style2"]
    assert bench.lab.trials(m)[0]["hash"] != hashes[0]


@pytest.mark.parametrize(("entry", "field", "role"), [
    ("inpaint", "mask", "inpaint-mask"),
    ("fashion-factory", "image2", "garment"),
    ("outfit-shot", "image2", "garment"),
    ("try-on", "image2", "garment"),
])
def test_required_reference_is_bound_only_to_its_own_redraw(bench, tmp_path, monkeypatch, entry, field, role):
    m = bench.lab.load_manifest(REPO_ROOT / "docs/lab/freefield.manifest.json")
    key = "freefield-" + entry
    case = next(c for c in m["cases"] if c["workload"] == key)
    monkeypatch.setattr(bench, "ROOT", tmp_path)
    recipes, _ = source_set(bench, tmp_path)
    rows = bench.read_set(tmp_path, recipes)
    reference = tmp_path / f"{rows[0]['name']}-{role}.png"
    Image.new("L" if field == "mask" else "RGB", (8, 8), 128).save(reference)
    m = bench.expand_lab({**m, "cases": [case], "workloads": {key: m["workloads"][key]}}, tmp_path, rows)
    first, second, third = m["workloads"].values()
    assert (tmp_path / first["reference_fixtures"][field]["path"]).read_bytes() == reference.read_bytes()
    for row, workload in zip(rows[1:], (second, third), strict=True):
        assert workload["requires"]["missing_inputs"] == [f"{row['name']}-{role}.png"]


def test_charref_uses_the_generated_redraw_for_each_character(
    bench, tmp_path, monkeypatch
):
    import hashlib
    import io
    import charref_benchmark as charref

    monkeypatch.setattr(charref, "ROOT", tmp_path)
    patches = []

    def call(api, method, path, body=None):
        if path == "/settings":
            return [
                {"name": "STUDIO_DATA_DIR", "running": str(tmp_path / "artifacts/data")}
            ]
        if method == "POST":
            return {"id": len(patches) + 100}
        patches.append((path, body))

    def prepare(run, recipe_path, api, data):
        recipes = json.loads(recipe_path.read_bytes())
        assert len(recipes) == 3 and data == tmp_path / "artifacts/data"
        jobs = {}
        rows = []
        for i, recipe in enumerate(recipes):
            for stage in ("t2i.moss", "i2i.anima"):
                jobs[f"{recipe['name']}-{stage}"] = {"timings": {"total": 5}}
            rows.append(
                {
                    "name": recipe["name"],
                    "anima": {
                        "artifact": i + 1,
                        "sha256": hashlib.sha256(bytes([i + 1])).hexdigest(),
                    },
                }
            )
        (tmp_path / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
        return tmp_path, rows

    monkeypatch.setattr(charref, "call", call)
    monkeypatch.setattr(charref, "prepare", prepare)
    monkeypatch.setattr(
        charref.urllib.request,
        "urlopen",
        lambda url, timeout: io.BytesIO(bytes([int(url.split("/")[-2])])),
    )
    state = {"characters": {}, "renders": {}}
    charref.setup("http://127.0.0.1:8765", state, tmp_path, lambda: None)
    assert patches == [
        (f"/characters/{i + 100}", {"references": [i + 1]}) for i in range(3)
    ]
    assert [c["seconds"] for c in state["characters"].values()] == [10, 10, 10]

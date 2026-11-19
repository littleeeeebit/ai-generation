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

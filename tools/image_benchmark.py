"""Generate three character scenes, then apply an image-input benchmark to each scene."""

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import shutil
import uuid
from contextlib import contextmanager
from datetime import datetime

from PIL import Image, ImageOps
import lab


ROOT = lab.ROOT
RESULTS = ROOT / "artifacts/panorama/character-scenes/results"
SCENES = ROOT / "docs/lab/character-scenes.json"
VIDEO_SCENES = ROOT / "docs/lab/video-character-scenes.json"
ARTIST = r"@wagashi \(dagashiya\)"


def run_folder(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", name):
        raise ValueError("Invalid benchmark run name")
    return RESULTS / name


def read_set(folder, recipes):
    jobs = json.loads((folder / "jobs.json").read_bytes())
    if len(recipes) != 3 or len({r["name"] for r in recipes}) != 3:
        raise ValueError("An image benchmark requires three distinct scenes")
    rows = []
    pixels = set()
    for recipe in recipes:
        name = recipe["name"]
        if not re.fullmatch(r"[a-z][a-z0-9-]*", name):
            raise ValueError("Invalid scene name")
        stages = {}
        for pipeline, suffix in (("t2i.moss", "moss"), ("i2i.anima", "anima")):
            record = jobs[f"{name}-{pipeline}"]
            filename = folder / f"{name}-{suffix}.png"
            with Image.open(filename) as image:
                pixels.add(hashlib.sha256(image.convert("RGB").tobytes()).digest())
                meta = json.loads(image.info["studio"])
                request = meta["request"]
                correct = (
                    image.size == (1024, 1024)
                    and meta["pipeline"] == pipeline
                    and request["seed"] == record["seed"]
                    and request["prompt"] == record["prompt"]
                )
                if suffix == "moss":
                    correct &= (
                        request.get("variant") == "base"
                        and request["steps"] == 50
                        and not record["parent"]
                        and not request.get("init")
                        and not request.get("reference")
                        and request["prompt"] == recipe["prompt"]
                    )
                else:
                    parent = stages["moss"]["artifact"]
                    correct &= (
                        request["source"] == parent == record["parent"]
                        and request["steps"] == 30
                        and request["strength"] == 0.6
                        and request["prompt"] == ARTIST + ", " + recipe["tags"]
                    )
            if not correct:
                raise ValueError(
                    f"Image lineage or generation controls disagree for {name} {pipeline}"
                )
            stages[suffix] = {
                "file": filename.name,
                "job": record["job"],
                "artifact": record["artifact"],
                "seed": record["seed"],
                "sha256": hashlib.sha256(filename.read_bytes()).hexdigest(),
            }
        rows.append({"name": name, **stages})
    if len(pixels) != 6:
        raise ValueError("The three originals and their redraws must be distinct")
    return rows


@contextmanager
def studio(run_name, api, data, *, video=False):
    if api:
        from urllib.parse import urlsplit

        if urlsplit(api).hostname != "127.0.0.1" or urlsplit(api).scheme != "http":
            raise ValueError("Use a local scratch Studio API")
        if not data or not data.resolve().is_relative_to(
            (ROOT / "artifacts").resolve()
        ):
            raise ValueError("Use a scratch Studio data directory under artifacts")
        yield api, data.resolve()
        return
    lab.scratch_models()
    environment = {"STUDIO_COMPILE": "0"}
    if video:
        environment["STUDIO_H3_PIN_ARENA"] = "0"
    owner = lab.Run("image-sources-" + run_name, {"baseline_env": environment}, None)
    try:
        owner.backend.ensure(owner.m["baseline_env"], owner.hole)
        owner.ensure_vite()
        yield lab.API, lab.DATA
    finally:
        owner.stop_all()
        owner.hole.sock.close()


def video_sources(folder, rows, recipes):
    from studio.storage import read_meta

    jobs = json.loads((folder / "jobs.json").read_bytes())
    sources = []
    for row, recipe in zip(rows, recipes, strict=True):
        name = row["name"]
        record = jobs[name + "-i2va.h3"]
        path = folder / f"{name}-i2v.mp4"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        meta = read_meta(path)
        if (digest != record["sha256"] or meta["pipeline"] != "i2va.h3"
                or meta["request"]["seed"] != record["seed"]
                or meta["request"]["source"] != record["parent"] or record["parent"] != row["anima"]["artifact"]
                or meta["request"]["prompt"] != recipe["motion"]):
            raise ValueError(f"Video generation or lineage disagrees for {name}")
        sources.append({**row, "video": {"file": path.name, "sha256": digest,
                        **{key: record[key] for key in ("job", "artifact", "parent", "seed")}}})
    return sources


def prepare(run_name, recipes_path=SCENES, api=None, data=None, *, video=False):
    folder = run_folder(run_name)
    folder.mkdir(parents=True, exist_ok=True)
    recipes = json.loads(recipes_path.read_bytes())
    if video and recipes != json.loads(VIDEO_SCENES.read_bytes()):
        raise ValueError("Panorama video requires the three approved walking women and their artist-tagged redraws")
    recipe_file = folder / "scenes.json"
    if recipe_file.exists() and json.loads(recipe_file.read_bytes()) != recipes:
        raise ValueError("This run already has different scene prompts")
    lab.write_atomic(recipe_file, json.dumps(recipes, ensure_ascii=False, indent=2))
    try:
        rows = read_set(folder, recipes)
    except (FileNotFoundError, KeyError):
        with studio(run_name, api, data) as (base, scratch):
            env = dict(
                os.environ,
                STUDIO_BENCHMARK_API=base,
                STUDIO_BENCHMARK_DATA=str(scratch),
                STUDIO_BENCHMARK_RESULTS=str(folder),
                STUDIO_BENCHMARK_SCENES=str(recipe_file),
            )
            subprocess.run(
                ["node", "tools/generate_benchmark_scenes.mjs"],
                cwd=ROOT,
                env=env,
                check=True,
            )
        rows = read_set(folder, recipes)
    bound = folder / "sources.json"
    if bound.exists() and json.loads(bound.read_bytes()) != rows:
        raise ValueError("Generated sources changed since this run was bound")
    lab.write_atomic(bound, json.dumps(rows, indent=2))
    if video:
        try:
            rows = video_sources(folder, rows, recipes)
        except (KeyError, FileNotFoundError):
            with studio(run_name, api, data, video=True) as (base, scratch):
                env = dict(os.environ, STUDIO_BENCHMARK_API=base, STUDIO_BENCHMARK_DATA=str(scratch),
                           STUDIO_BENCHMARK_RESULTS=str(folder), STUDIO_BENCHMARK_SCENES=str(recipe_file))
                subprocess.run(["node", "tools/generate_benchmark_scenes.mjs", "--video"], cwd=ROOT, env=env, check=True)
            rows = video_sources(folder, rows, recipes)
    return folder, rows


def primary_image(workload):
    if workload.get("video_input"):
        return workload["video_input"]
    if workload.get("image_input"):
        return workload["image_input"]
    if spec := workload.get("panorama"):
        scene = spec["scene"]
        return (
            scene.get("background")
            or next((s["asset"] for s in scene.get("stickers", [])), None)
            or next(
                (
                    k
                    for k, f in spec["assets"].items()
                    if f.get("kind") != "geometry" and "reconstruct" not in f
                ),
                None,
            )
        )
    request = workload["request"]
    if workload["pipeline"] == "video.retime":
        return None
    for field in ("source", "init", "reference", "image"):
        if request.get(field) is not None:
            return field
    if request.get("references"):
        return "references.0"
    if request.get("controls"):
        return "controls.0.map"
    return None


def lab_inputs(manifest):
    fields = {}
    for case in manifest["cases"]:
        key = case["workload"]
        workload = manifest["workloads"][key]
        request = {**workload["request"], **case.get("request", {})}
        field = primary_image({**workload, "request": request})
        if field:
            if key in fields and fields[key] != field:
                raise ValueError(f"Workload {key} needs an explicit common image_input")
            fields[key] = field
    return fields


def bind_image(request, field, artifact):
    parts = field.split(".")
    target = request
    for part in parts[:-1]:
        target = target[int(part) if isinstance(target, list) else part]
    target[int(parts[-1]) if isinstance(target, list) else parts[-1]] = artifact


def expand_lab(manifest, folder, rows):
    """Freeze one workload per source so candidates compare with the same image's baseline."""
    expanded = {**manifest, "workloads": {}, "cases": [], "image_sources": rows}
    inputs = ROOT / "artifacts/panorama/fixtures" / folder.name
    inputs.mkdir(parents=True, exist_ok=True)
    variants = {}
    fields = lab_inputs(manifest)
    fixtures = {}

    def image_fixture(row, size=None):
        cache_key = (row["name"], tuple(size or ()))
        if cache_key not in fixtures:
            with Image.open(folder / row["anima"]["file"]) as im:
                size = tuple(size or im.size)
                path = inputs / f"{row['name']}-{size[0]}x{size[1]}.png"
                ImageOps.fit(im.convert("RGB"), size, method=Image.Resampling.LANCZOS).save(path)
            fixtures[cache_key] = {"path": path.relative_to(ROOT).as_posix(),
                                   "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        return fixtures[cache_key]

    for key, workload in manifest["workloads"].items():
        source = fields.get(key)
        references = workload.get("additional_image_inputs", [])
        if references and (not source or workload.get("panorama") or len(references) >= len(rows)
                           or len(set([source, *references])) != 1 + len(references)):
            raise ValueError(f"{key} needs a distinct scene and field for every reference")
        variants[key] = []
        if source is None:
            expanded["workloads"][key] = workload
            variants[key].append(("", key))
            continue
        for index, row in enumerate(rows):
            name = row["name"]
            w = copy.deepcopy(workload)
            size = None
            variant = key + "-" + name
            expanded["workloads"][variant] = w
            variants[key].append(("-" + name, variant))
            if workload.get("video_input"):
                if "video" not in row:
                    w.setdefault("requires", {})["missing_inputs"] = [name + " verified Studio video"]
                else:
                    video = row["video"]
                    path = inputs / video["file"]
                    shutil.copyfile(folder / video["file"], path)
                    w["image_fixture"] = [source, {"kind": "video", "path": path.relative_to(ROOT).as_posix(),
                                                   "sha256": video["sha256"]}]
                continue
            if spec := w.get("panorama"):
                asset = spec["assets"][source]
                if asset.get("generated") == "video":
                    video = row["video"]
                    path = inputs / video["file"]
                    shutil.copyfile(folder / video["file"], path)
                    spec["assets"][source] = {"kind": "video", "path": path.relative_to(ROOT).as_posix(),
                                              "sha256": video["sha256"]}
                    continue
                size = asset.get("size")
                if not size and "path" in asset:
                    import io

                    with Image.open(io.BytesIO(lab.fixture_bytes(asset))) as template:
                        size = template.size
            fixture = image_fixture(row, size)
            if spec:
                spec["assets"][source] = fixture
            else:
                w["image_fixture"] = [source, fixture]
                if references:
                    w["reference_fixtures"] = {
                        field: image_fixture(rows[(index + offset) % len(rows)])
                        for offset, field in enumerate(references, 1)
                    }
                for field, role in workload.get("scene_images", {}).items():
                    filename = f"{name}-{role}.png"
                    source_path = folder / filename
                    if not source_path.is_file():
                        w.setdefault("requires", {}).setdefault("missing_inputs", []).append(filename)
                        continue
                    path = inputs / filename
                    shutil.copyfile(source_path, path)
                    w.setdefault("reference_fixtures", {})[field] = {
                        "path": path.relative_to(ROOT).as_posix(), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    for case in manifest["cases"]:
        for suffix, key in variants[case["workload"]]:
            expanded["cases"].append(
                {
                    **case,
                    "id": case["id"] + suffix,
                    "workload": key,
                    "template_case": case["id"],
                }
            )
    return expanded


def apply_all(folder, rows, command, case, side=None, studio_env=None):
    if not command or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", case):
        raise ValueError("Provide a case name and a benchmark command")
    verdicts = []
    for row in rows:
        name = row["name"]
        dest = folder / case / name
        dest.mkdir(parents=True, exist_ok=True)
        image = folder / row["anima"]["file"]
        if side:
            with Image.open(image) as source:
                image = dest / "input.png"
                source.convert("RGB").resize(
                    (side, side), Image.Resampling.LANCZOS
                ).save(image)
        env = dict(
            os.environ,
            **(studio_env or {}),
            STUDIO_BENCHMARK_IMAGE=str(image),
            STUDIO_BENCHMARK_ORIGINAL=str(folder / row["moss"]["file"]),
            STUDIO_BENCHMARK_SCENE=name,
            STUDIO_BENCHMARK_OUTPUT=str(dest),
            STUDIO_BENCHMARK_PYTHON=sys.executable,
        )
        args = [
            str(image) if arg == "{image}" else str(dest) if arg == "{output}" else arg
            for arg in command
        ]
        if "video" in row:
            env["STUDIO_BENCHMARK_VIDEO"] = str(folder / row["video"]["file"])
        input_digest = hashlib.sha256(image.read_bytes()).hexdigest()
        try:
            outcome = {"exit": subprocess.run(args, cwd=ROOT, env=env).returncode}
        except OSError as error:
            outcome = {"exit": None, "error": str(error)}
        verdicts.append(
            {
                "name": name,
                "source": row["anima"]["sha256"],
                "input": input_digest,
                "command": args,
                **outcome,
            }
        )
        lab.write_atomic(
            folder / case / "results.json",
            json.dumps({"expected": len(rows), "cases": verdicts}, indent=2),
        )
    passed = sum(r["exit"] == 0 for r in verdicts)
    print(f"{case}: {passed}/{len(rows)} image benchmarks passed", flush=True)
    return passed == len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run",
        default=datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
    )
    parser.add_argument("--scenes", type=Path, default=SCENES)
    parser.add_argument(
        "--api", help="An already running scratch Studio with its Vite frontend on 5173"
    )
    parser.add_argument("--data", type=Path)
    parser.add_argument("--case", default="benchmark")
    parser.add_argument("--video", action="store_true", help="Bind each redraw's verified Studio video")
    parser.add_argument("--side", type=int, choices=range(64, 4097), metavar="PIXELS")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    cmd = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not cmd:
        parser.error("supply the benchmark command after --")
    run_folder(args.run)
    with studio(args.run, args.api, args.data, video=args.video) as (base, scratch):
        folder, rows = prepare(args.run, args.scenes, base, scratch, video=args.video)
        env = {"STUDIO_BENCHMARK_API": base, "STUDIO_BENCHMARK_DATA": str(scratch)}
        passed = apply_all(folder, rows, cmd, args.case, args.side, env)
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()

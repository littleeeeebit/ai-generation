"""The optimization lab's upstream record: pinned revisions and the inventory derived from them.

python tools/lab_upstream.py lock        # writes docs/lab/lock.json (network: codeload.github.com, huggingface.co)
python tools/lab_upstream.py inventory   # writes docs/lab/inventory.json from the pinned trees (no network once cached)

`lock` fetches each pinned upstream at its commit into artifacts/lab/upstream/ (read as data, never run),
collects every model, ComfyUI and custom-node reference its manifests and workflows make, and resolves each
Hugging Face repository to the commit it is at now plus each referenced file's LFS sha256. A reference that
cannot be resolved keeps `revision: null` and a `blocker`; nothing is filled in by guess. The studio's own
fetch entries (backend/studio/engine/catalogue.py) are pinned already and are copied with their revisions.

`inventory` lists every Panorama Stickers node, capability and example workflow and every Freefield app
(ready, template, IC-LoRA, draft), each with the implementation task it belongs to and an observable
acceptance case; the model-free smoke entries are listed separately.
"""

import argparse
import hashlib
import importlib.metadata as md
import io
import json
import re
import sys
import tarfile
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "artifacts" / "lab" / "upstream"
DOCS = ROOT / "docs" / "lab"
# Resolved on 2026-11-17 from each default branch's head; changing a pin is a reviewed edit here.
UPSTREAMS = {
    "panorama-stickers": ("nomadoor/ComfyUI-Panorama-Stickers", "6db991a7ef077170ce51a2f32e29737678285183"),
    "freefield": ("neuregex/freefield", "f0c2358a46c7008ff8503d4324b6cc8bc7657e75"),
    "comfyui-freefield": ("neuregex/ComfyUI-freefield", "56c2f6bb435510d1bb36b6c6218488052d974381"),
}
STUDIO_PACKAGES = ("torch", "diffusers", "transformers", "safetensors", "accelerate", "comfy-kitchen", "sageattention",
                   "triton-windows", "huggingface-hub", "numpy", "pillow", "imageio-ffmpeg", "psutil", "nvidia-ml-py",
                   "fastapi", "sqlmodel")
HF_URL = re.compile(r"https://huggingface\.co/([^/]+/[^/]+)/resolve/([^/]+)/(.+)")


def get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "studio-lab"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def tree(name: str) -> Path:
    """The pinned upstream unpacked under artifacts/lab/upstream/<name>@<sha12>, fetched once."""
    repo, sha = UPSTREAMS[name]
    dest = CACHE / f"{name}@{sha[:12]}"
    if (dest / ".tarball-sha256").is_file():
        return dest
    data = get(f"https://codeload.github.com/{repo}/tar.gz/{sha}", timeout=600)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        for m in tf.getmembers():
            parts = m.name.split("/")[1:]  # drop the archive's <repo>-<sha> top folder
            if not parts or not (m.isfile() or m.isdir()) or ".." in parts:
                continue  # links and anything climbing out are skipped: this is data, not a checkout
            target = dest.joinpath(*parts)
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(tf.extractfile(m).read())
    (dest / ".tarball-sha256").write_text(hashlib.sha256(data).hexdigest())
    return dest


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def freefield_apps() -> list[dict]:
    root = tree("freefield")
    return [read_json(p) for p in sorted((root / "apps").glob("*/app.json"))]


def panorama_workflows() -> dict[str, dict]:
    root = tree("panorama-stickers")
    return {p.name: read_json(p) for p in sorted((root / "example_workflows").glob("*.json"))}


def workflow_nodes(w: dict) -> list[dict]:
    """A UI-format workflow's nodes, its subgraphs' included."""
    return w.get("nodes", []) + [n for d in w.get("definitions", {}).get("subgraphs", []) for n in d.get("nodes", [])]


# ---- lock ----------------------------------------------------------------------------------------

def model_refs() -> dict[tuple[str, str], dict]:
    """(repo, file) -> what refers to it: Freefield manifests and Panorama workflow model links."""
    refs: dict[tuple[str, str], dict] = {}
    for a in freefield_apps():
        for m in a["models"]:
            r = refs.setdefault((m["repo"], m["file"]), {"license": m["license"], "gated": bool(m.get("gated")),
                                                          "gb": m["gb"], "requested_revision": None, "used_by": []})
            r["used_by"].append(f"freefield:{a['id']}")
    for name, w in panorama_workflows().items():
        for n in workflow_nodes(w):
            for m in n.get("properties", {}).get("models") or []:
                hit = HF_URL.match(m.get("url", ""))
                if not hit:
                    continue
                repo, rev, file = hit.groups()
                r = refs.setdefault((repo, file), {"license": None, "gated": None, "gb": None, "used_by": []})
                r["requested_revision"] = rev
                tag = f"panorama:{name}"
                if tag not in r["used_by"]:
                    r["used_by"].append(tag)
    return refs


def hf_repo(repo: str, cache: dict) -> dict | None:
    if repo not in cache:
        try:
            cache[repo] = json.loads(get(f"https://huggingface.co/api/models/{repo}?blobs=true"))
        except urllib.error.HTTPError as e:
            cache[repo] = {"error": f"HTTP {e.code}"}
    return cache[repo]


def resolve_models() -> list[dict]:
    cache: dict = {}
    out = []
    for (repo, file), ref in sorted(model_refs().items()):
        info = hf_repo(repo, cache)
        row = {"repo": repo, "file": file, **ref, "revision": None, "lfs_sha256": None, "size": None}
        if "error" in info:
            row["blocker"] = f"repository metadata unavailable ({info['error']})"
        else:
            sib = {s["rfilename"]: s for s in info.get("siblings", [])}.get(file)
            row["hf_gated"] = info.get("gated")
            if sib is None:
                row["blocker"] = f"file absent at {info['sha'][:12]}"
            else:
                row["revision"] = info["sha"]
                row["lfs_sha256"] = (sib.get("lfs") or {}).get("sha256")
                row["size"] = (sib.get("lfs") or {}).get("size", sib.get("size"))
                if row.get("requested_revision") not in (None, "main", info["sha"]):
                    row["note"] = f"the workflow names revision {row['requested_revision']}"
        out.append(row)
    return out


def github_commit(repo: str, sha: str) -> dict:
    try:
        c = json.loads(get(f"https://api.github.com/repos/{repo}/commits/{sha}"))
        return {"repo": repo, "commit": c["sha"], "date": c["commit"]["committer"]["date"]}
    except urllib.error.HTTPError as e:
        return {"repo": repo, "commit": None, "requested": sha, "blocker": f"commit not found (HTTP {e.code})"}


def comfy_pins() -> dict:
    ff = tree("freefield")
    pin = re.search(r'COMFYUI_COMMIT = "([0-9a-f]{40})"', (ff / "infra" / "common.py").read_text(encoding="utf-8"))
    nodes = {}
    for a in freefield_apps():
        for c in a.get("custom_nodes", []):
            nodes.setdefault((c["repo"].removeprefix("https://github.com/"), c["commit"]), []).append(a["id"])
    saved = set()
    for name, w in panorama_workflows().items():
        for n in workflow_nodes(w):
            p = n.get("properties", {})
            if p.get("cnr_id") not in (None, "comfy-core") and p.get("ver"):
                saved.add((p["cnr_id"], p["ver"], name))
    pano = tree("panorama-stickers")
    need = re.search(r'"requires-comfyui" = "([^"]+)"', (pano / "pyproject.toml").read_text(encoding="utf-8"))
    return {
        "comfyui": [{**github_commit("comfyanonymous/ComfyUI", pin.group(1)), "declared_by": "freefield infra/common.py"},
                    {"repo": "comfyanonymous/ComfyUI", "commit": None, "constraint": need.group(1),
                     "declared_by": "panorama-stickers pyproject.toml",
                     "blocker": "a version range, not a revision; the Freefield pin is the only immutable ComfyUI revision"}],
        "custom_nodes": [{**github_commit(r, s), "used_by": ids} for (r, s), ids in sorted(nodes.items())],
        "saved_in_workflows": [{"cnr_id": c, "ver": v, "workflow": w,
                                "note": "the node pack version the example was saved with; informational"}
                               for c, v, w in sorted(saved)],
    }


def studio_env() -> dict:
    import platform

    pkgs = {}
    for p in STUDIO_PACKAGES:
        try:
            pkgs[p] = md.version(p)
        except md.PackageNotFoundError:
            pkgs[p] = None
    return {"python": platform.python_version(), "packages": pkgs}


def studio_models() -> list[dict]:
    sys.path.insert(0, str(ROOT / "backend"))
    from studio.engine.catalogue import CODE, ENTRIES

    return ([{"entry": k, "repo": e.repo, "revision": e.revision, "dir": e.dir} for k, e in sorted(ENTRIES.items())]
            + [{"entry": k, "repo": c.repo, "commit": c.commit, "dir": c.dir} for k, c in sorted(CODE.items())])


def lock() -> dict:
    ups = []
    for name, (repo, sha) in UPSTREAMS.items():
        root = tree(name)
        meta = json.loads(get(f"https://api.github.com/repos/{repo}"))
        ups.append({"name": name, "repo": repo, "commit": sha, "license": (meta.get("license") or {}).get("spdx_id"),
                    "tarball_sha256": (root / ".tarball-sha256").read_text().strip()})
    models = resolve_models()
    pins = comfy_pins()
    blockers = [f"model {m['repo']}/{m['file']}: {m['blocker']}" for m in models if m.get("blocker")]
    blockers += [f"{k} {x['repo']}: {x['blocker']}" for k in ("comfyui", "custom_nodes") for x in pins[k] if x.get("blocker")]
    return {"resolved_on": date.today().isoformat(), "upstreams": ups, **pins, "models": models,
            "studio_models": studio_models(), "studio_env": studio_env(), "unresolved": blockers}


# ---- inventory -----------------------------------------------------------------------------------

# Denoise-model family -> (implementation task, what the studio has for it today).
FAMILIES = [
    ("flux3-image-klein", "impl-flux3-klein", "none"),
    ("ltx-2.5-22b", "impl-ltx25", "none"),
    ("qwen_image_edit_2509", "impl-qwen-image-edit-2509", "none"),
    ("minimax_h3_fl2va_pruned", "impl-h3-official", "partial: t2va/i2va/fl2va.h3 load the DaSiWa Hybrid v2, not this file; euler only"),
    ("minimax_h3_ref2va_pruned", "impl-h3-official", "partial: ref2va.h3 loads the DaSiWa Hybrid v2, not this file"),
    ("wan2.1_i2v_480p_14B", "impl-wan21-i2v", "none (the studio's Wan is the 2.2 DaSiWa Lightspeed i2v)"),
    ("wan2.2_fun_camera", "impl-wan22-fun-camera", "none"),
    ("krea2_turbo", "impl-krea2-turbo", "none"),
    ("seedvr2_3b_int8", "impl-seedvr2-int8", "partial: upscale.seedvr2 runs the 3B FP8 file through the CLI"),
    ("moss_image_sft", "impl-moss-upstream", "partial: t2i.moss runs the SFT INT8 file; no er_sde sampler"),
    ("wan_animate_2", "impl-wan-animate-2", "none"),
    ("minimax_music3", "impl-minimax-music3", "none"),
    ("SCAIL_2", "impl-scail2", "none"),
    ("z_image_turbo", "impl-z-image-turbo", "none"),
]
# Apps whose models are not denoisers (estimators, matting, interpolation, audio in one file).
AUX = {"depth-map": "impl-aux-moge2", "remove-bg": "impl-aux-birefnet", "video-remove-bg": "impl-aux-birefnet",
       "smooth": "impl-aux-film", "sfx": "impl-stable-audio3"}
IC_LORA = {"genjutsu", "reframe", "sdr-hdr", "mixed-media", "dub"}
OUTPUT_CHECK = {"image": "a decodable image, not uniform (pixel std > 2)",
                "video": "a decodable MP4 whose frame count and fps match the requested duration",
                "audio": "a decodable audio stream of non-zero RMS and the requested duration"}


def app_tasks(a: dict) -> list[str]:
    if a["id"] in AUX:
        return [AUX[a["id"]]]
    # Mixed-media graphs also load still-image denoisers in the auxiliary phase.
    files = " ".join(m["file"] for m in a["models"] if m["dir"] == "diffusion_models" or
                     (m["phase"].startswith("denoise") and m["dir"] != "loras"))
    tasks = [t for key, t, _ in FAMILIES if key in files]
    return list(dict.fromkeys(tasks)) or (["impl-smoke"] if not a["models"] else ["unassigned"])


def app_kind(a: dict) -> str:
    if not a["models"]:
        return "smoke"
    if a["status"] != "ready":
        return a["status"]
    if "template_apps.py" in a["source"].get("notes", ""):
        return "template"
    return "ic-lora" if a["id"] in IC_LORA else "workflow"


def acceptance(a: dict) -> dict:
    kinds = sorted({o["type"] for o in a["outputs"]})
    checks = dict(OUTPUT_CHECK)
    if a["id"] == "smoke":
        checks["image"] = "a solid RGB image at the requested width, height and color"
    elif a["id"] == "smoke-invert":
        checks["image"] = "same size as the input, with every RGB channel inverted"
    elif a["id"] == "photodump":
        checks["image"] = "four separate photos in the selected aesthetic and scene order"
    elif a["id"] == "remove-bg":
        checks["image"] = "an RGBA PNG preserving source colors with a foreground alpha matte"
    return {"inputs": a["test"], "expect": [{"type": k, "check": checks.get(k, "a non-empty output")} for k in kinds],
            "observable": f"run {a['id']} in the studio with these inputs and seed 1; the job ends done and returns "
                          + " and ".join(kinds) + " passing the checks"}


def freefield_groups(name: str) -> dict[str, list[str]]:
    """Read the pinned frontend's ordered catalogue lists as data."""
    source = (tree("freefield") / "web/js/catalog.js").read_text(encoding="utf-8")
    block = source.split(f"export const {name} = [", 1)[1].split("\n];", 1)[0]
    return {group: json.loads(ids) for group, ids in
            re.findall(r'\{ id: "([^"]+)", apps: (\[[^\]]*\]) \}', block)}


def flux_reference_edit(app: dict) -> dict | None:
    if app["id"] == "upscale":
        graph = read_json(tree("freefield") / "apps" / app["id"] / app["workflow"])
        assert graph["66:54"]["inputs"]["steps"] == 1 and graph["66:59"]["inputs"]["color_correction_method"] == "none"
        return {"engine": "seedvr2", "references": ["image"], "steps": 1}
    if app["id"] in ("styles", "style-reference"):
        graph = read_json(tree("freefield") / "apps" / app["id"] / app["workflow"])
        gen = graph["30:16"]["inputs"]
        enhancement = {k.removeprefix("sampling_mode."): v for k, v in gen.items() if k.startswith("sampling_mode.")}
        enhancement.update(max_length=gen["max_length"], instruction=graph["30:18"]["inputs"]["value"])
        edit = {"engine": "krea2", "references": [], "steps": 8, "prompt": None, "prompt_field": "prompt",
                "enhancement": enhancement}
        if app["id"] == "styles":
            control = next(c for c in app["inputs"] if c["id"] == "style")
            edit["styles"] = {o["value"]: "freefield-" + Path(o["sets"][0]["value"]).stem for o in control["options"]}
        else:
            edit.update(references=["style"], style_adapter="freefield-" + Path(graph["30:15"]["inputs"]["lora_name"]).stem)
        return edit
    if app["id"] == "z-image":
        graph = read_json(tree("freefield") / "apps" / app["id"] / app["workflow"])
        sampler = graph["57:3"]["inputs"]
        assert (sampler["sampler_name"], sampler["scheduler"], sampler["cfg"], graph["57:11"]["inputs"]["shift"]) == (
            "res_multistep", "simple", 1, 3)
        return {"engine": "z-image", "references": [], "prompt": None, "prompt_field": "prompt"}
    if app["id"] in ("create-image", "moss-image"):
        graph = read_json(tree("freefield") / "apps" / app["id"] / app["workflow"])
        gen = graph["18:11"]["inputs"]
        writer = {k.removeprefix("sampling_mode."): v for k, v in gen.items() if k.startswith("sampling_mode.")}
        writer.update(system=graph["18:14"]["inputs"]["value"], max_length=gen["max_length"])
        if app["id"] == "create-image":
            edit = flux_text_workflow(app, graph)
        else:
            assert graph["18:24"]["inputs"]["switch"] is False
            edit = {"engine": "moss", "references": [], "prompt_field": "prompt", "prompt": None}
        edit["writer"] = writer
        return edit
    if app["id"] in ("angles", "shots", "whats-next", "relight", "zooms"):
        graph = read_json(tree("freefield") / "apps" / app["id"] / app["workflow"])
        sampler = graph["10:3"]["inputs"]
        assert (sampler["steps"], sampler["cfg"], sampler["sampler_name"], sampler["scheduler"],
                graph["10:66"]["inputs"]["shift"]) == (4, 1, "euler", "simple", 3)
        second = graph["10:118"]["inputs"]
        assert second["model"] == ["10:89", 0]
        field, binding = next((c["id"], b) for c in app["inputs"] for b in c.get("bind", [])
                              if (b["node"], b["field"]) == ("15", "value"))
        return {"engine": "qwen2509", "references": ["image"], "steps": sampler["steps"],
                "adapter": "freefield-" + Path(second["lora_name"]).stem.lower(),
                "strength": second["strength_model"], "prefix": graph["14"]["inputs"]["string_a"],
                "prompt_field": field, "prompt": binding["template"]}
    if app["section"] != "image" or app["pack"] != "image-flux3":
        return None
    graph = read_json(tree("freefield") / "apps" / app["id"] / app["workflow"])
    kinds = {node["class_type"] for node in graph.values()}
    if app["id"] in ("inpaint", "expand-image", "face-swap"):
        controls = {control["id"]: control for control in app["inputs"]}
        field = "instruction" if app["id"] == "inpaint" else "details"
        edit = {"references": [c["id"] for c in app["inputs"] if c["type"] == "image"],
                "prompt": controls[field]["bind"][0]["template"], "prompt_field": field}
        if app["id"] == "face-swap":
            assert graph["fm_find"]["inputs"]["detector_variant"] == "both" and graph["fm_mask"]["inputs"]["regions"] == "all"
            edit["face_model"] = "freefield-" + Path(graph["fm_model"]["inputs"]["model_name"]).stem
        elif field == "instruction":
            edit["grow"] = graph["ip_grow"]["inputs"]["expand"]
        else:
            edit["padding"] = {}
            for option in controls["direction"]["options"]:
                pad = {s["field"]: s["value"] for s in option["sets"] if s["node"] == "op_pad"}
                edit["padding"][option["value"]] = [pad[k] for k in ("left", "top", "right", "bottom")]
            edit["feather"] = graph["op_pad"]["inputs"]["feathering"]
            blur = graph["op_blur"]["inputs"]
            edit["blur"] = [blur["blur_radius"], blur["sigma"]]
        return edit
    if kinds == {"CLIPLoader", "CLIPTextEncode", "EmptyFlux2LatentImage", "KSampler", "LatentUpscaleBy",
                 "PreviewAny", "PrimitiveStringMultiline", "SaveImage", "UNETLoader", "VAEDecode", "VAELoader"}:
        return flux_text_workflow(app, graph)
    edit_nodes = {
        "CLIPLoader", "CLIPTextEncode", "ConditioningZeroOut", "KSampler", "LoadImage", "ReferenceMultiLatent",
        "SaveImage", "UNETLoader", "VAEDecode", "VAELoader",
    }
    if kinds not in (edit_nodes, edit_nodes | {"EmptyFlux2LatentImage", "LatentUpscaleBy"},
                     edit_nodes | {"EmptyFlux2LatentImage", "ImageBatch"}):
        return None
    sampler = graph["7"]["inputs"]
    reference = graph["17"]["inputs"]
    if (sampler["cfg"], sampler["denoise"], sampler["sampler_name"], sampler["scheduler"],
        reference["resolution"], reference["resolution.megapixels"]) != (
        1, 1, "euler", "simple", "resize", 1
    ):
        raise ValueError(f"Changed reference sampling graph in {app['id']}")
    bindings = {(b["node"], b["field"]): (control["id"], b)
                for control in app["inputs"] for b in control.get("bind", [])}
    ids = [bindings[(reference[key][0], "image")][0] for key in sorted(reference) if key.startswith("images.image")]
    edit = {"references": ids}
    if "ImageBatch" in kinds:
        control = next(c for c in app["inputs"] if c["id"] == "aesthetic")
        edit["aesthetics"] = {}
        # Walk backward from SaveImage to retain the output order of the nested batches.
        nodes = [graph["9"]["inputs"]["images"][0]]
        while graph[nodes[0]]["class_type"] == "ImageBatch":
            pair = graph[nodes.pop(0)]["inputs"]
            nodes[:0] = [pair["image1"][0], pair["image2"][0]]
        encoders = []
        for decode in nodes:
            sample = graph[graph[decode]["inputs"]["samples"][0]]["inputs"]
            ref = graph[sample["positive"][0]]["inputs"]
            encoders.append(ref["positive"][0])
        for option in control["options"]:
            prompts = {s["node"]: s["value"] for s in option["sets"] if s["field"] == "text"}
            edit["aesthetics"][option["value"]] = [prompts[n] for n in encoders]
    else:
        field, binding = bindings[("4", "text")]
        edit.update(prompt=binding.get("template"), prompt_field=field)
    if sampler["latent_image"] == ["ff_size", 0]:
        size = graph["ff_size"]["inputs"]
        edit["output_size"] = [size["width"], size["height"]]
    elif sampler["latent_image"] == ["ff_res", 0]:
        aspect = next(c for c in app["inputs"] if c["id"] == "aspect")
        edit["sizes"] = {}
        for option in aspect["options"]:
            size = {s["field"]: s["value"] for s in option["sets"] if s["node"] == "ff_size"}
            edit["sizes"][option["value"]] = [size["width"], size["height"]]
    elif sampler["latent_image"] != ["17", 2]:
        raise ValueError(f"Unknown FLUX output dimensions in {app['id']}")
    return edit


def flux_text_workflow(app, graph, prefix=""):
    sampler = graph[prefix + "18:7"]["inputs"]
    assert (sampler["sampler_name"], sampler["cfg"], sampler["scheduler"], sampler["denoise"]) == ("er_sde", 1, "simple", 1)
    bindings = {(b["node"], b["field"]): (c["id"], b) for c in app["inputs"] for b in c.get("bind", [])}
    field, binding = bindings[(prefix + "18:17", "value")]
    info = {"references": [], "prompt_field": field, "prompt": binding["template"], "sampler": sampler["sampler_name"]}
    if (prefix + "18:7", "steps") not in bindings:
        info["steps"] = sampler["steps"]
    aspect = next(c for c in app["inputs"] if c["id"] == "aspect")
    info["sizes"] = {}
    for option in aspect["options"]:
        size = {s["field"]: s["value"] for s in option["sets"] if s["node"] == prefix + "18:6"}
        info["sizes"][option["value"]] = [size["width"], size["height"]]
    return info


def freefield_owner(a: dict) -> dict:
    owner = a["section"]
    if owner == "utility":
        owner = "video" if any(o["type"] == "video" for o in a["outputs"]) else "smoke"
    controls = []
    for input_ in a["inputs"]:
        control = {k: v for k, v in input_.items() if k not in ("bind", "options")}
        if "options" in input_:
            control["options"] = [{"label": o["label"], "value": o["value"]} for o in input_["options"]]
        controls.append(control)
    result = {"owner": owner, "pack": a["pack"], "summary": a["summary"], "inputs": controls}
    if edit := flux_reference_edit(a):
        result["reference_edit"] = edit
    if a.get("modes"):
        result["modes"] = a["modes"]
    if a.get("presets"):
        result["presets"] = [{**p, "owner": owner} for p in a["presets"]]
    if owner == "video" and "impl-flux3-klein" in app_tasks(a):
        graph = read_json(tree("freefield") / "apps" / a["id"] / a["workflow"])
        # The still decode feeding the video graph is also the hand-off for its native port.
        [decode] = [k for k, n in graph.items() if n["class_type"] == "VAEDecode"
                    and k.startswith(("edit:", "still:"))]
        result["prerequisite_image"] = {"owner": "image", "task": "impl-flux3-klein", "output_node": decode}
        if decode == "edit:8":
            result["prerequisite_image"]["workflow"] = prerequisite_edit(a, graph, controls)
        else:
            assert decode == "still:18:8"
            edit = flux_text_workflow(a, graph, "still:")
            used = set(re.findall(r"\{(\w+)\}", edit["prompt"])) | {"seed", "aspect"}
            result["prerequisite_image"]["workflow"] = {
                "id": a["id"] + "-still", "inputs": [c for c in controls if c["id"] in used],
                "models": stage_models(a, graph, "still:18:"), "reference_edit": edit,
            }
    return result


def prerequisite_edit(app, graph, controls):
    sampler = graph[graph["edit:8"]["inputs"]["samples"][0]]["inputs"]
    reference = graph[sampler["positive"][0]]["inputs"]
    assert sampler["sampler_name"] == "euler" and sampler["cfg"] == 1 and sampler["latent_image"] == ["edit:17", 2]
    source = reference["images.image0"][0]
    first_frame = graph[source]["class_type"] == "ImageFromBatch"
    if first_frame:
        assert graph[source]["inputs"]["batch_index"] == 0
        components = graph[source]["inputs"]["image"][0]
        source = graph[components]["inputs"]["video"][0]
    bindings = {(b["node"], b["field"]): (c["id"], b) for c in app["inputs"] for b in c.get("bind", [])}
    media = bindings[(source, "file" if first_frame else "image")][0]
    prompt = graph[reference["positive"][0]]["inputs"]["text"]
    edit = {"references": [media], "steps": sampler["steps"]}
    used = {media}
    if first_frame:
        edit["first_frame"] = True
        concat = graph[prompt[0]]["inputs"]
        prefix = graph[concat["string_a"][0]]["inputs"]
        detail = bindings[(concat["string_b"][0], "value")][0]
        style = next(c for c in app["inputs"] if any(
            s["node"] == prefix["string_b"][0] for o in c.get("options", []) for s in o.get("sets", [])))
        edit["selector"] = style["id"]
        edit["prompt_options"] = {
            o["value"]: prefix["string_a"] + prefix["delimiter"] + next(
                s["value"] for s in o["sets"] if s["node"] == prefix["string_b"][0]
            ) + concat["delimiter"] + "{" + detail + "}" for o in style["options"]
        }
        used.update((detail, style["id"]))
    else:
        key = (reference["positive"][0], "text")
        edit["prompt"] = bindings.get(key, (None, {}))[1].get("template", prompt)
        used.update(re.findall(r"\{(\w+)\}", edit["prompt"]))
        for c in app["inputs"]:
            options = {o["value"]: s["value"] for o in c.get("options", []) for s in o.get("sets", [])
                       if (s["node"], s["field"]) == key}
            if options:
                edit.update(selector=c["id"], prompt_options=options)
                used.add(c["id"])
    if ("edit:7", "seed") in bindings:
        used.add(bindings["edit:7", "seed"][0])
    else:
        edit["fixed_seed"] = sampler["seed"]
    return {"id": app["id"] + "-still", "inputs": [c for c in controls if c["id"] in used],
            "models": stage_models(app, graph, "edit:"), "reference_edit": edit}


def stage_models(app, graph, prefix):
    files = {graph[prefix + n]["inputs"][key] for n, key in (("1", "unet_name"), ("2", "clip_name"), ("3", "vae_name"))}
    models = [m for m in app["models"] if Path(m["file"]).name in files]
    if len(models) != len(files):
        raise ValueError(f"Unresolved FLUX stage models in {app['id']}")
    return models


def freefield_assets() -> dict:
    lock = read_json(DOCS / "lock.json")
    pin = next(u for u in lock["upstreams"] if u["name"] == "freefield")
    if pin["commit"] != UPSTREAMS["freefield"][1]:
        raise ValueError("Freefield model lock and catalogue revisions disagree")
    locked = {(m["repo"], m["file"]): m for m in lock["models"]}
    assets = {}
    for app in freefield_image_workflows():
        for model in app["models"]:
            repo, file = model["repo"], model["file"]
            m = locked[repo, file]
            name = Path(file).stem.lower()
            asset = assets.setdefault(name, {
                "repo": repo, "revision": m["revision"], "file": file, "sha256": m["lfs_sha256"],
                "required_by": [], "optional_for": [],
            })
            # Krea and Qwen publish the same VAE bytes in different repositories.
            if not asset["sha256"] or asset["sha256"] != m["lfs_sha256"]:
                raise ValueError(f"Different model bytes for {name}")
            asset["optional_for" if model.get("optional") else "required_by"].append(app["id"])
    return dict(sorted(assets.items()))


def freefield_image_workflows():
    for app in freefield_apps():
        if app["section"] == "image":
            yield app
        elif app["section"] == "video" and "impl-flux3-klein" in app_tasks(app):
            stage = freefield_owner(app)["prerequisite_image"].get("workflow")
            if stage:
                fields = {c["id"] for c in stage["inputs"]}
                yield {**stage, "section": "image", "pack": app["pack"],
                       "test": {k: v for k, v in app["test"].items() if k in fields}}


def freefield_manifest() -> dict:
    """Build one native lab baseline per still workflow with available input roles."""
    sys.path.insert(0, str(ROOT / "backend"))
    from studio.engine.catalogue import ENTRIES, FREEFIELD_SHARED

    workloads, cases = {}, []
    for app in freefield_image_workflows():
        name = app["id"]
        controls = {i["id"]: i for i in app["inputs"]}
        images = [field for field, i in controls.items() if i["type"] == "image"]
        videos = [field for field, i in controls.items() if i["type"] == "video"]
        request = {k: v for k, v in app["test"].items() if k not in images + videos}
        if "seed" in controls:
            request["seed"] = 1
        files = []
        style_files = {}
        caption_files = []
        for model in app["models"]:
            stem = Path(model["file"]).stem.lower()
            entry = ENTRIES[FREEFIELD_SHARED.get(stem, f"freefield-{stem}")]
            paths = [f"{entry.dir}/{entry.saved(f)}" for f in entry.files]
            if name == "styles" and model["dir"] == "loras":
                style_files[Path(model["file"]).name], = paths
            elif name == "create-image" and "prompt_upsampler" in stem:
                caption_files.extend(paths)
            else:
                files.extend(paths)
        edit = app.get("reference_edit") or flux_reference_edit(app)
        if edit:
            dependencies = (() if edit.get("engine") == "seedvr2" else
                            ("flux3-config", "flux3-tokenizer", "krea2-vae-config") if edit.get("engine") == "krea2" else
                            ("z-image-configs",) if edit.get("engine") == "z-image" else
                            ("moss-configs",) if edit.get("engine") == "moss" else
                            ("qwen2509-configs",) if edit.get("engine") == "qwen2509" else ("flux3-config", "flux3-tokenizer"))
            if name == "create-image":
                dependencies += ("moss-configs",)
            for dependency in dependencies:
                entry = ENTRIES[dependency]
                target = caption_files if name == "create-image" and dependency == "moss-configs" else files
                target.extend(f"{entry.dir}/{entry.saved(f)}" for f in entry.files)
        requires = {"files": files}
        if any(m.get("gated") for m in app["models"]):
            requires["gated"] = True
        if name not in ("depth-map", "remove-bg") and not edit:
            requires["implementation"] = f"freefield.{name}"
        contract = {"kind": "image", "count": 1}
        if name == "photodump":
            contract.update(count=4, distinct_images=True)
        if name == "remove-bg":
            contract["foreground_alpha_from"] = "image"
        if name == "upscale":
            contract.update(scaled_alpha_from="image", scale=request["scale"])
        if name == "inpaint":
            contract.update(painted_source="image", paint_mask="mask", grow_px=edit["grow"])
        key = f"freefield-{name}"
        w = workloads[key] = {"pipeline": f"freefield.{name}", "request": request,
                              "contract": contract, "requires": requires}
        if images:
            w["image_input"] = images[0]
        if videos:
            w["video_input"], = videos
        if name == "character-3":
            w["scene_images"] = {"photo2": "moss", "photo3": "alternate-view"}
        elif name == "inpaint":
            w["scene_images"] = {"mask": "inpaint-mask"}
        elif name in ("fashion-factory", "outfit-shot", "try-on"):
            w["scene_images"] = {"image2": "garment"}
        elif len(images) > 1:
            w["additional_image_inputs"] = images[1:]
        if name == "depth-map":
            request.update(map="depth_colored", detail=6)
            contract["size"] = [1024, 1024]
            w["max_s"] = 300
        cases.append({"id": f"{name}-default", "workload": key, "role": "baseline"})
        if name == "depth-map":
            cases.append({"id": "depth-map-detail-9", "workload": key, "role": "candidate",
                          "candidate": "moge2-detail-9", "request": {"detail": 9}})
        elif name == "photodump":
            cases.append({"id": "photodump-beach", "workload": key, "role": "candidate",
                          "candidate": "beach-aesthetic", "request": {"aesthetic": "Beach trip"}})
        elif edit and "writer" in edit:
            field = "rewrite" if name == "moss-image" else "expand"
            cases.append({"id": f"{name}-caption", "workload": key, "role": "candidate",
                          "candidate": "upstream-prompt-rewriting", "request": {field: True}})
            if caption_files:
                cases[-1]["requires"] = {"files": caption_files}
            if name == "moss-image":
                layout = {
                    "summary": {"caption": "An ivory harbor poster with a title and two separate flat-color illustrations."},
                    "items": [
                        {"label": "text", "caption": "Large black uppercase title", "text": "TIDE TABLE",
                         "bbox": [-460, -410, -280, 410]},
                        {"label": "object", "caption": "An orange lighthouse", "bbox": [-200, -448, 370, -40]},
                        {"label": "object", "caption": "A blue passenger ferry", "bbox": [-160, 50, 360, 450]},
                    ],
                    "bbox_coord_space": "abs_centralized", "bbox_format": "yxyx",
                }
                cases.append({"id": "moss-image-layout", "workload": key, "role": "candidate",
                              "candidate": "upstream-layout-json", "request": {"rewrite": False, "prompt": json.dumps(layout)}})
        elif edit and edit.get("engine") == "krea2":
            enhance = not controls["enhance"]["default"]
            cases.append({"id": f"{name}-enhancement-toggle", "workload": key, "role": "candidate",
                          "candidate": "upstream-prompt-enhancement", "request": {"enhance": enhance}})
        elif name == "upscale":
            other = next(o["value"] for o in controls["scale"]["options"] if o["value"] != request["scale"])
            cases.append({"id": f"upscale-{other}x", "workload": key, "role": "candidate",
                          "candidate": "upstream-resize-multiplier", "request": {"scale": other}, "contract": {"scale": other}})
        elif edit and edit.get("engine") == "qwen2509":
            control = next(c for c in app["inputs"] if c["type"] == "select")
            field = control["id"]
            alternate = next(o["value"] for o in control["options"] if o["value"] != request.get(field, control.get("default")))
            cases.append({"id": f"{name}-alternate", "workload": key, "role": "candidate",
                          "candidate": f"alternate-{field}", "request": {field: alternate}})
        elif edit and "steps" in controls and (steps := controls["steps"]["min"]) != request.get("steps", controls["steps"]["default"]):
            cases.append({"id": f"{name}-{steps}-steps", "workload": key, "role": "candidate",
                          "candidate": "minimum-upstream-steps", "request": {"steps": steps}})
        elif edit and (choice := next((c for c in controls.values() if c["type"] == "select"
                                       and not c.get("multiple") and len(c["options"]) > 1), None)):
            field = choice["id"]
            alternate = next(o["value"] for o in choice["options"] if o["value"] != request.get(field, choice.get("default")))
            cases.append({"id": f"{name}-alternate-{field}", "workload": key, "role": "candidate",
                          "candidate": f"alternate-{field}", "request": {field: alternate}})
        else:
            cases.append({"id": f"{name}-bounded-vram", "workload": key, "role": "candidate",
                          "candidate": "bounded-cuda-allocator",
                          "env": {"PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True,per_process_memory_fraction:0.58"}})
        if name == "expand-image":
            steps = controls["steps"]["max"]
            cases.append({"id": f"{name}-{steps}-steps", "workload": key, "role": "candidate",
                          "candidate": "outpaint-join-at-maximum-steps", "request": {"steps": steps}})
        if style_files:
            styles = {o["value"]: style_files[next(s["value"] for s in o["sets"] if s["field"] == "lora_name")]
                      for o in controls["style"]["options"]}
            for case in cases:
                if case["workload"] == key:
                    case["requires"] = {"files": [styles[request["style"]]]}
            for style, path in styles.items():
                if style != request["style"]:
                    cases.append({"id": f"styles-{Path(path).stem}", "workload": key, "role": "candidate",
                                  "candidate": "upstream-style-adapter", "request": {"style": style},
                                  "requires": {"files": [path]}})
    return {"about": "Freefield native still workflows with per-entry requests and model requirements.",
            "baseline_env": {"STUDIO_COMPILE": "0"}, "workloads": workloads, "cases": cases}


PANO_CAPABILITIES = [
    # (id, what, source, model-free, acceptance)
    ("paste-to-erp", "Paste images anywhere on a 360° panorama and shoot an ERP with the background colour around them", "README: Main uses 1", True,
     "two stickers placed at known yaw/pitch appear at those pixel centres in a 2:1 ERP; the rest is the background colour"),
    ("erp-outpaint", "Fill the panorama around pasted images with a panorama LoRA (Qwen-Image 2.1)", "README: Main uses 1, step 3", False,
     "the ERP's masked area is repainted and its left/right edges match within a seam tolerance"),
    ("frame-cutout", "Shoot part of a panorama with a Frame (perspective) camera", "README: Main uses 2", True,
     "a perspective shot at a given yaw/pitch/FOV matches a reference reprojection of the ERP within 1 px RMS"),
    ("sticker-state-return", "Put a fixed shot back where it was shot through sticker_state", "README: Main uses 2, step 3", True,
     "a shot returned through sticker_state reprojects onto the source ERP with < 1 px drift"),
    ("world-reshoot", "Turn an image or video into 3D (MoGe 3) and shoot it from another angle", "README: Main uses 3", False,
     "a camera translated from the source pose produces a shot whose disocclusion mask is non-empty and whose overlap matches the source"),
    ("world-mesh-splat", "Place meshes and Gaussian splats in the World with parallax", "README: Panorama Studio inputs", True,
     "a mesh at a known position shifts by the expected parallax when the camera moves"),
    ("keyframes-video", "Move stickers and the camera with keyframes on a timeline; the video output holds every frame", "README: Make a video", True,
     "a two-keyframe camera move yields frame_count = length × fps frames with the interpolated pose at the midpoint"),
    ("video-background", "Use a video as the background panorama", "README: Make a video", True,
     "an N-frame background video yields an N-frame output in step with it"),
    ("paint-mask", "Paint and draw masks in the editor and shoot them", "README: Panorama Studio editor", True,
     "a painted stroke appears in first_frame and its mask in first_frame_mask"),
    ("erp-180", "Shoot 180° as well as 360° panoramas", "studio_node.py: background_range", True,
     "background_range 180 yields a 1:1 equirectangular half-sphere"),
    ("scene-chaining", "Carry one Studio's scene into another and edit upstream objects as overrides", "README: scene input; 2.0.3 notes", True,
     "a downstream Studio reproduces the upstream shot when unchanged and applies an override when changed"),
    ("preview", "Look around panorama images, videos or a scene in a separate window", "README: Panorama Preview", True,
     "the preview node returns its ui payload for an image, a video and a scene without error"),
    ("seam-prep", "Move the left-right seam to the centre and make a seam-fix mask", "README: Panorama Seam Prep", True,
     "the output is the input rolled by width/2 (+ offset) and the mask covers seam_width_px around the centre"),
    ("legacy-nodes", "The earlier Stickers, Cutout and Preview (legacy) nodes still work", "README: Other nodes", True,
     "each legacy node runs its own example state without error"),
    ("h3-crossview", "Fill what the original camera never saw with MiniMax H3 Ref2VA (Pika H3 Flex + CrossView-Warp LoRA)", "README: Workflows, pika-h3-flex-moge3-crossview.json", False,
     "a reshot clip's disoccluded regions are filled; frame count, fps and audio follow the H3 contract"),
    ("ltx-360vr", "Make a 360° VR video with LTX-2 in three stages", "example_workflows/LTX-2.3_360vr_distilled_3stage.json", False,
     "a 2:1 video whose left and right edges match within a seam tolerance in every frame"),
]
PANO_WORKFLOW_TASKS = {"qwen_image_2.1": "impl-qwen-image-21", "ltx-2.3": "impl-ltx23-22b", "minimax_h3": "impl-h3-official",
                       "moge": "impl-aux-moge3"}


def ampere_note(file: str) -> str | None:
    """What a weight format means on the RTX 3080 (compute capability 8.6)."""
    f = file.lower()
    if "nvfp4" in f:
        return "NVFP4 needs Blackwell (compute capability 10+): incompatible here; an INT8 file is a declared substitution"
    if "fp8" in f:
        return "FP8 weights: Ampere has no FP8 math, so they run as weight-only storage upcast per layer"
    return None


def pano_nodes() -> list[dict]:
    root = tree("panorama-stickers") / "comfyui_pano_suite"
    nodes = []
    for p in sorted(root.glob("*.py")):
        text = p.read_text(encoding="utf-8")
        for m in re.finditer(r"def define_schema\(cls\):(.*?)\n    @classmethod", text, re.S):
            block = m.group(1)
            nid = re.search(r'node_id="(\w+)"', block)
            if not nid:
                continue
            ins, _, outs = block.partition("outputs=")
            nodes.append({"id": nid.group(1), "display_name": (re.search(r'display_name="([^"]+)"', block) or nid).group(1),
                          "file": p.name, "inputs": re.findall(r'\.Input\(\s*"(\w+)"', ins),
                          "outputs": re.findall(r'\.Output\(\s*"(\w+)"', outs)})
    return nodes


def inventory() -> dict:
    nodes = [{**n, "task": f"impl-pano-{n['id'].lower()}", "model_free": True,
              "acceptance": {"observable": f"{n['id']} runs in the studio's port with the upstream test state and returns "
                                           f"{', '.join(n['outputs']) or 'its ui payload'} matching the ComfyUI node's output for the same state"}}
             for n in pano_nodes()]
    caps = [{"id": c, "what": w, "source": s, "model_free": f, "task": f"impl-pano-{c}", "acceptance": {"observable": a}}
            for c, w, s, f, a in PANO_CAPABILITIES]
    flows = []
    for name, w in panorama_workflows().items():
        # Saved loader widgets select the actual weights. Download suggestions can name an older checkpoint.
        files = [value.replace("\\", "/").rsplit("/", 1)[-1] for n in workflow_nodes(w)
                 for value in n.get("widgets_values") or [] if isinstance(value, str) and value.endswith(".safetensors")
                 and "\n" not in value]
        types = sorted({n.get("type") for n in workflow_nodes(w)} - {None, "MarkdownNote", "Reroute"})
        tasks = sorted({t for key, t in PANO_WORKFLOW_TASKS.items() if any(key in f.lower() for f in files)}
                       | {f"impl-pano-{t.lower()}" for t in types if t.startswith("Panorama")})
        observable = (f"the studio's port of {name} runs with the workflow's own widget values and seed "
                      "and its output matches the workflow's output contract (size, frame count, fps)")
        if name == "pika-h3-flex-moge3-crossview.json":
            observable = ("the installed H3 and CrossView-Warp LoRA use the original video and audio with a "
                          "frame-zero World camera guide to generate a coherent alternate view at the declared size, fps and duration")
        flows.append({"id": name, "node_types": types, "models": sorted(set(files)), "tasks": tasks,
                      "ampere": sorted({f"{f}: {n}" for f in files if (n := ampere_note(f))}),
                      "acceptance": {"observable": observable}})
    apps = [{"id": a["id"], "name": a["name"], "section": a["section"], "status": a["status"], "kind": app_kind(a),
             "higgsfield_feature": a.get("higgsfield_feature"), "tasks": app_tasks(a),
             "models": [{"file": m["file"], "phase": m["phase"], "gb": m["gb"], "license": m["license"],
                         **({"ampere": n} if (n := ampere_note(m["file"])) else {})} for m in a["models"]],
             **freefield_owner(a), "acceptance": acceptance(a)} for a in freefield_apps()]
    status = {t: s for _, t, s in FAMILIES}
    for item in (*caps, *nodes):
        stage = {
            "keyframes-video": "timeline", "video-background": "timeline",
            "world-reshoot": "World and timeline", "world-mesh-splat": "World and timeline",
            "preview": "still and timeline", "PanoramaPreview": "still and timeline",
            "PanoramaPreviewNode": "still and timeline", "PanoramaStudio": "still, World and timeline",
            "h3-crossview": "timeline: native H3 with the CrossView-Warp adapter, reference video and audio, and camera guide",
            "ltx-360vr": "pending by decision: original LTX 2.3 22B three-stage text-to-video generation",
        }.get(item["id"], "still")
        status[item["task"]] = stage
    tasks = sorted({t for a in apps for t in a["tasks"]} | {t for f in flows for t in f["tasks"]}
                   | {n["task"] for n in nodes} | {c["task"] for c in caps})
    return {
        "upstreams": {k: v[1] for k, v in UPSTREAMS.items()},
        "panorama": {"nodes": nodes, "capabilities": caps, "workflows": flows},
        "freefield": {"apps": [a for a in apps if a["kind"] != "smoke"],
                      "categories": freefield_groups("CATEGORIES"), "video_tabs": freefield_groups("VIDEO_TABS"),
                      "counts": {k: sum(a["kind"] == k for a in apps) for k in ("workflow", "ic-lora", "template", "draft", "smoke")}},
        "smoke": {"freefield": [a for a in apps if a["kind"] == "smoke"],
                  "panorama": [c["id"] for c in caps if c["model_free"]] + [n["id"] for n in nodes]},
        "tasks": [{"id": t, "studio": status.get(t, "none")} for t in tasks],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["lock", "inventory", "freefield-assets", "freefield-manifest"])
    args = ap.parse_args()
    DOCS.mkdir(parents=True, exist_ok=True)
    if args.cmd == "freefield-manifest":
        out = DOCS / "freefield.manifest.json"
        data = freefield_manifest()
        out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{out}: {len(data['workloads'])} workflows and {len(data['cases'])} cases")
        return
    if args.cmd == "freefield-assets":
        out = ROOT / "backend/studio/engine/freefield_models.json"
        data = freefield_assets()
        out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{out}: {len(data)} distinct still-image assets")
        return
    data = lock() if args.cmd == "lock" else inventory()
    out = DOCS / f"{args.cmd}.json"
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{out}: {len(json.dumps(data))} bytes"
          + (f", {len(data['unresolved'])} unresolved" if args.cmd == "lock" else ""))


if __name__ == "__main__":
    main()

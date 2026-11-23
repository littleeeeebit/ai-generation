"""Still-image jobs from neuregex/freefield at the lab's pinned revision."""

import json
import re
import secrets
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from typing import ClassVar, Literal

import numpy as np
import torch
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationInfo, create_model, model_validator

from studio.engine import birefnet, flux3, freefield_face, freefield_krea, freefield_text, freefield_upscale, freefield_z, moge3, qwen2509
from studio.engine.catalogue import CODE, ENTRIES
from studio.pipelines.anima_base import artifact
from studio.pipelines.base import ArtifactRef, Output
from studio.settings import REPO_ROOT


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    upstream: Literal["f0c2358a46c7008ff8503d4324b6cc8bc7657e75"] = "f0c2358a46c7008ff8503d4324b6cc8bc7657e75"


class SolidColorRequest(Request):
    width: int = Field(default=256, ge=64, le=1024, multiple_of=64)
    height: int = Field(default=256, ge=64, le=1024, multiple_of=64)
    color: int = Field(default=2781079, ge=0, le=0xffffff)


class SolidColor:
    name = "freefield.smoke"
    Request = SolidColorRequest

    def run(self, req, ctx):
        ctx.check_cancel()
        image = Image.new("RGB", (req.width, req.height), f"#{req.color:06x}")
        return [Output(image=image, seed=None, params=req.model_dump())]


class ImageRequest(Request):
    image: int = Field(gt=0)
    _source: ArtifactRef = PrivateAttr()

    @model_validator(mode="after")
    def check_image(self, info: ValidationInfo):
        self._source = artifact(info, self.image, "image", "image")
        if not self._source.path.is_file():
            raise ValueError(f"Source image #{self.image} is missing")
        if self._source.path.stat().st_size > 20 * 1024**2:
            raise ValueError("Freefield source images must fit in 20 MB")
        return self

    def rgb(self):
        with Image.open(self._source.path) as im:
            return ImageOps.exif_transpose(im).convert("RGB")


class Invert:
    name = "freefield.smoke-invert"
    Request = ImageRequest

    def run(self, req, ctx):
        ctx.check_cancel()
        return [Output(image=ImageOps.invert(req.rgb()), seed=None, params=req.model_dump(), parents=[req.image])]


class DepthRequest(ImageRequest):
    map: Literal["depth_colored", "depth", "normal_opengl", "normal_directx"] = "depth_colored"
    detail: int = Field(default=6, ge=0, le=9)
    model_sha256: str = ENTRIES["moge2-vitl"].sha256
    model_code: str = CODE["moge3-code"].commit

    @model_validator(mode="after")
    def dependencies(self, info: ValidationInfo):
        if self.model_sha256 != ENTRIES["moge2-vitl"].sha256 or self.model_code != CODE["moge3-code"].commit:
            raise ValueError("Saved MoGe model identity differs from the installed workflow")
        moge3.check(Path(info.context["models_dir"]), "moge2-vitl")
        return self


class MatteRequest(ImageRequest):
    model_sha256: str = ENTRIES[birefnet.NAME].sha256

    @model_validator(mode="after")
    def dependencies(self, info: ValidationInfo):
        if self.model_sha256 != ENTRIES[birefnet.NAME].sha256:
            raise ValueError("Saved BiRefNet identity differs from the pinned workflow")
        birefnet.checkpoint(Path(info.context["models_dir"]))
        return self


class RemoveBackground:
    name = "freefield.remove-bg"
    Request = MatteRequest

    @torch.inference_mode()
    def run(self, req, ctx):
        ctx.check_cancel()
        source = req.rgb()
        model = ctx.engine.get(birefnet.NAME)
        rgb = torch.from_numpy(np.array(source)).permute(2, 0, 1).unsqueeze(0).to("cuda", torch.float32)
        pixels = torch.nn.functional.interpolate(rgb, size=(1024, 1024), mode="bicubic", antialias=True)
        ctx.progress(0.15)
        ctx.check_cancel()
        logits = model(pixels.round().clamp_(0, 255).div_(255))
        ctx.check_cancel()
        alpha = torch.nn.functional.interpolate(logits, size=(source.height, source.width), mode="bicubic")
        source.putalpha(Image.fromarray((alpha[0, 0].sigmoid() * 255).byte().cpu().numpy()))
        return [Output(image=source, seed=None, parents=[req.image], params=req.model_dump())]


class ReferenceEditRequest(Request):
    workflow: ClassVar[dict]
    seed: int = Field(-1, ge=-1, le=2**53 - 1)
    model_sha256: dict[str, str] = Field(default_factory=lambda: {
        name: ENTRIES[name].sha256 for name in flux3.FILES
    })
    _sources: list[ArtifactRef] = PrivateAttr()
    _models_dir: Path = PrivateAttr()

    @model_validator(mode="after")
    def validate_inputs(self, info: ValidationInfo):
        self._sources = []
        controls = {c["id"]: c for c in self.workflow["inputs"]}
        for field in self.workflow["reference_edit"]["references"]:
            control = controls[field]
            kinds = ("image", "mask") if control.get("paint") else control["type"]
            ref = artifact(info, getattr(self, field), kinds, field)
            if not ref.path.is_file():
                raise ValueError(f"{field}: source file is missing")
            limit = control.get("limits", {}).get("max_mb")
            if limit and ref.path.stat().st_size > limit * 1024**2:
                raise ValueError(f"{field}: source exceeds {limit} MB")
            if seconds := control.get("limits", {}).get("seconds"):
                from studio.storage import probe
                if not seconds[0] <= probe(ref.path)["duration"] <= seconds[1]:
                    raise ValueError(f"{field}: expected a clip of {seconds[0]} to {seconds[1]} seconds")
            self._sources.append(ref)
        for control in self.workflow["inputs"]:
            value = getattr(self, control["id"])
            if control.get("required") and isinstance(value, str) and not value.strip():
                raise ValueError(f"{control['label']} is required")
            if control.get("multiple") and len(value) != len(set(value)):
                raise ValueError(f"{control['label']} contains duplicate selections")
        edit = self.workflow["reference_edit"]
        folder = Path(info.context["models_dir"])
        self._models_dir = folder
        pinned = self.__class__.model_fields["model_sha256"].get_default(call_default_factory=True)
        used = dict(pinned)
        if styles := edit.get("styles"):
            for name in set(styles.values()) - {styles[self.style]}:
                used.pop(name)
        if self.workflow["id"] == "create-image" and not self.expand:
            used.pop(freefield_text.FLUX_WRITER)
        # Older requests stored the complete catalogue of optional adapters.
        if self.model_sha256 != used and self.model_sha256 != pinned:
            raise ValueError("Saved model identity differs from the pinned workflow")
        self.model_sha256 = used
        if edit.get("engine") == "qwen2509":
            qwen2509.paths(folder, (*qwen2509.BASE, edit["adapter"]))
        elif edit.get("engine") == "z-image":
            qwen2509.paths(folder, freefield_z.FILES)
        elif edit.get("engine") == "krea2":
            required = edit["styles"][self.style] if "styles" in edit else edit["style_adapter"]
            qwen2509.paths(folder, (*freefield_krea.FILES, required))
        elif edit.get("engine") == "seedvr2":
            qwen2509.paths(folder, freefield_upscale.FILES)
            freefield_upscale.code_path(folder)
        elif edit.get("engine") == "moss":
            qwen2509.paths(folder, ("moss-sft-int8", "moss-vae", "moss-configs", freefield_text.MOSS_WRITER))
        else:
            flux3.paths(folder, verify=False)
            if "face_model" in edit:
                qwen2509.paths(folder, [edit["face_model"]])
            if "writer" in edit and self.expand:
                qwen2509.paths(folder, (freefield_text.FLUX_WRITER, "moss-configs"))
        if self.seed == -1:
            self.seed = secrets.randbelow(2**32)
        return self

    def prompts(self):
        edit = self.workflow["reference_edit"]
        if edit.get("engine") == "seedvr2":
            return []
        if "aesthetics" in edit:
            templates = edit["aesthetics"][self.aesthetic]
        elif "selector" in edit:
            templates = [edit["prompt_options"][getattr(self, edit["selector"])]]
        elif edit["prompt"] is not None:
            templates = [edit["prompt"]]
        else:
            return [getattr(self, edit["prompt_field"])]
        values = self.model_dump()
        for control in self.workflow["inputs"]:
            if multiple := control.get("multiple"):
                picked = values[control["id"]]
                values[control["id"]] = (multiple.get("prefix", "") + multiple.get("join", ", ").join(picked)
                                         + multiple.get("suffix", "")) if picked else ""
        prompts = []
        for template in templates:
            text = re.sub(r"\{([a-z][a-z0-9_]*)\}", lambda m: str(values[m[1]]), template)
            text = re.sub(r",\s*,+", ",", re.sub(r"\s+,", ",", text))
            prompts.append(edit.get("prefix", "") + re.sub(r"\s{2,}", " ", text).strip().rstrip(","))
        return prompts

    def output_size(self):
        edit = self.workflow["reference_edit"]
        if "sizes" in edit:
            return tuple(round(side // 16 * getattr(self, "resolution", 1)) * 16 for side in edit["sizes"][self.aspect])
        return edit.get("output_size")


class ReferenceEdit:
    def __init__(self, workflow):
        self.name = "freefield." + workflow["id"]
        edit = workflow["reference_edit"]
        fields = {"seed": (Literal[edit["fixed_seed"]], edit["fixed_seed"])} if "fixed_seed" in edit else {}
        if "steps" in edit:
            fields["steps"] = Literal[edit["steps"]], edit["steps"]
        if edit.get("engine") == "qwen2509":
            fields["model_sha256"] = dict[str, str], {
                key: ENTRIES[key].sha256 for key in (*qwen2509.BASE, edit["adapter"]) if ENTRIES[key].sha256
            }
            revision = ENTRIES[qwen2509.CONFIG].revision
            fields["config_revision"] = Literal[revision], revision
        elif edit.get("engine") == "z-image":
            fields["model_sha256"] = dict[str, str], {k: ENTRIES[k].sha256 for k in freefield_z.FILES if ENTRIES[k].sha256}
            revision = ENTRIES[freefield_z.CONFIG].revision
            fields["config_revision"] = Literal[revision], revision
        elif edit.get("engine") == "krea2":
            adapters = edit["styles"].values() if "styles" in edit else [edit["style_adapter"]]
            fields["model_sha256"] = dict[str, str], {k: ENTRIES[k].sha256 for k in (*freefield_krea.FILES, *adapters) if ENTRIES[k].sha256}
            revision = ENTRIES["krea2-vae-config"].revision
            fields["config_revision"] = Literal[revision], revision
        elif edit.get("engine") == "seedvr2":
            fields["model_sha256"] = dict[str, str], {key: ENTRIES[key].sha256 for key in freefield_upscale.FILES}
            revision = freefield_upscale.CODE["seedvr2-code"].commit
            fields["code_revision"] = Literal[revision], revision
        elif "writer" in edit:
            keys = (("moss-sft-int8", "moss-vae", freefield_text.MOSS_WRITER) if edit.get("engine") == "moss"
                    else (*flux3.FILES, freefield_text.FLUX_WRITER))
            fields["model_sha256"] = dict[str, str], {key: ENTRIES[key].sha256 for key in keys}
            revision = ENTRIES["moss-configs"].revision
            fields["config_revision"] = Literal[revision], revision
        elif "face_model" in edit:
            fields["model_sha256"] = dict[str, str], {key: ENTRIES[key].sha256 for key in (*flux3.FILES, edit["face_model"])}
        for c in workflow["inputs"]:
            if c["id"] == "seed":
                continue
            default = c.get("default", ... if c.get("required") else "")
            if c["type"] in ("image", "video"):
                field = int, Field(gt=0)
            elif c["type"] == "toggle":
                field = bool, default
            elif c["type"] == "slider":
                numeric = int if float(c["step"]).is_integer() else float
                field = numeric, Field(default, ge=c["min"], le=c["max"], multiple_of=c["step"])
            elif c["type"] == "select":
                allowed = Literal[tuple(option["value"] for option in c["options"])]
                field = (list[allowed], Field(default, max_length=c["multiple"].get("max"))) if c.get("multiple") else (allowed, default)
            else:
                field = str, default
            fields[c["id"]] = field
        self.Request = create_model("Freefield" + workflow["id"].title().replace("-", ""), __base__=ReferenceEditRequest, **fields)
        self.Request.workflow = workflow

    def run(self, req, ctx):
        ctx.check_cancel()
        edit = req.workflow["reference_edit"]
        pictures = []
        for source in req._sources:
            if source.kind == "video":
                from studio.panorama_media import VideoReader
                with ExitStack() as stack:
                    pictures.append(VideoReader(source.path, stack).following[1])
            else:
                with Image.open(source.path) as im:
                    pictures.append(ImageOps.exif_transpose(im).convert("RGBA" if edit.get("engine") == "seedvr2" else "RGB"))
        parents = [getattr(req, key) for key in edit["references"]]
        if edit.get("engine") == "seedvr2":
            image = ctx.engine.get(freefield_upscale.NAME).upscale(pictures[0], req, ctx)
            return [Output(image=image, seed=req.seed, parents=parents, params=req.model_dump())]
        if edit.get("engine") == "krea2":
            image = ctx.engine.get(freefield_krea.NAME).draw(req, pictures[0] if pictures else None, ctx)
            return [Output(image=image, seed=req.seed, parents=parents, params=req.model_dump())]
        if edit.get("engine") == "z-image":
            image = ctx.engine.get(freefield_z.NAME).draw(req, ctx)
            return [Output(image=image, seed=req.seed, params=req.model_dump())]
        if edit.get("engine") == "qwen2509":
            model = ctx.engine.get(qwen2509.NAME)
            image = model.edit(pictures[0], req.prompts()[0], edit["adapter"], edit["strength"], req.steps, req.seed, ctx)
            return [Output(image=image, seed=req.seed, parents=parents, params=req.model_dump())]
        prompts = req.prompts()
        if edit.get("engine") == "moss":
            writer = ctx.engine.get(freefield_text.MOSS_WRITER)
            text = writer.caption(prompts[0], edit["writer"], ctx.check_cancel) if req.rewrite else prompts[0]
            positive, negative = writer.encode(text), writer.encode("")
            del writer
            image = ctx.engine.get(freefield_text.MOSS).draw(positive, negative, req, ctx)
            return [Output(image=image, seed=req.seed, params=req.model_dump())]
        if "writer" in edit and req.expand:
            writer = ctx.engine.get(freefield_text.FLUX_WRITER)
            prompts = [writer.caption(prompts[0], edit["writer"], ctx.check_cancel)]
            del writer
        canvas = mask = None
        if "face_model" in edit:
            canvas = flux3.megapixel_canvas(pictures[0])
            mask = freefield_face.mask(canvas, req._models_dir)
            pictures = [pictures[1]]
        elif "grow" in edit or "padding" in edit:
            canvas, mask = flux3.masked_canvas(pictures, edit, getattr(req, "direction", None))
            pictures = [canvas]
        models = ctx.engine.get(flux3.NAME)
        outputs = []
        for i, prompt in enumerate(prompts):
            step = replace(ctx, progress=lambda value, index=i: ctx.progress((index + value) / len(prompts)))
            image = models.edit(prompt, pictures, req.steps, req.seed, step, req.output_size(),
                                edit.get("sampler", "euler"), canvas, mask)
            if "grow" in edit:
                image = Image.composite(image, canvas, Image.fromarray((mask.numpy() * 255).round().astype(np.uint8)))
            outputs.append(Output(image=image, seed=req.seed, parents=parents, params=req.model_dump()))
        return outputs


def reference_edits():
    inventory = json.loads((REPO_ROOT / "docs/lab/inventory.json").read_bytes())
    workflows = []
    for app in inventory["freefield"]["apps"]:
        if "reference_edit" in app:
            workflows.append(ReferenceEdit(app))
        if stage := app.get("prerequisite_image", {}).get("workflow"):
            workflows.append(ReferenceEdit(stage))
    return workflows


def render_map(geometry, mode):
    if mode.startswith("normal_"):
        normal = geometry["normal"].float().cpu().numpy()
        signs = (1, -1 if mode == "normal_opengl" else 1, -1)
        pixels = normal * signs * 0.5 + 0.5
    else:
        depth = geometry["depth"].float().cpu().numpy()
        valid = np.isfinite(depth) & (depth > 0)
        if not valid.any():
            raise ValueError("MoGe 2 found no valid depth")
        disparity = 1 / np.maximum(depth[valid], 1e-6)
        lo, hi = np.quantile(disparity, [0.001, 0.999])
        grey = np.zeros_like(depth)
        grey[valid] = np.clip((disparity - lo) / max(hi - lo, 1e-6), 0, 1)
        if mode == "depth":
            pixels = np.repeat(grey[..., None], 3, axis=-1)
        else:
            # Mikhailov's Turbo polynomial, evaluated on percentile-clipped inverse depth.
            coefficients = [
                [0.13572138, 4.61539260, -42.66032258, 132.13108234, -152.94239396, 59.28637943],
                [0.09140261, 2.19418839, 4.84296658, -14.18503333, 4.27729857, 2.82956604],
                [0.10667330, 12.64194608, -60.58204836, 110.36276771, -89.90310912, 27.34824973],
            ]
            pixels = np.stack([np.polynomial.polynomial.polyval(grey, c) for c in coefficients], axis=-1)
    return Image.fromarray((pixels.clip(0, 1) * 255).astype(np.uint8))


class DepthMap:
    name = "freefield.depth-map"
    Request = DepthRequest

    @torch.inference_mode()
    def run(self, req, ctx):
        ctx.check_cancel()
        image = req.rgb()
        if image.width > 2048:
            image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
        model = ctx.engine.get("moge2-vitl")
        ctx.progress(0.2)
        ctx.check_cancel()
        rgb = torch.from_numpy(np.array(image)).permute(2, 0, 1).to("cuda", dtype=torch.float32) / 255
        geometry = model.infer(rgb, resolution_level=req.detail, force_projection=True, apply_mask=True)
        ctx.check_cancel()
        ctx.progress(0.9)
        result = render_map(geometry, req.map)
        return [Output(image=result, seed=None, parents=[req.image], params=req.model_dump())]

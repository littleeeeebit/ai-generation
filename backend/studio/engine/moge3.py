"""Load the pinned ViT-G checkpoint into Microsoft's native MoGe 3 model."""

import json
import re
import sys
from pathlib import Path

import torch
from safetensors.torch import load_file

from studio.engine.catalogue import CODE, ENTRIES, STAMP
from studio.engine.comic_dependencies import valid

NAME = "moge3-vitg"
CODE_NAME = "moge3-code"


def locations(models: Path, name=NAME):
    weights = ENTRIES[name]
    return models / weights.dir / weights.files[0], models.parent / "vendor" / CODE[
        CODE_NAME
    ].dir


def check(models, name=NAME):
    path, code = locations(models, name)
    if not valid(path, ENTRIES[name].sha256):
        raise ValueError(f"Missing pinned {name} checkpoint; open Models to recover")
    stamp = code / STAMP
    if (
        not stamp.is_file()
        or stamp.read_text(encoding="utf-8").strip() != CODE[CODE_NAME].commit
    ):
        raise ValueError("Missing pinned MoGe 3 code; open Models to recover")
    return path, code


def native_state(weights):
    prefix = "encoder.backbone."
    renamed = {}
    for key, value in weights.items():
        if key.startswith(prefix):
            key = key[len(prefix) :]
            key = key.replace(
                "embeddings.patch_embeddings.projection", "patch_embed.proj"
            )
            key = key.replace(
                "embeddings.position_embeddings", "pos_embed"
            ).removeprefix("embeddings.")
            key = key.replace("encoder.layer.", "blocks.").replace(
                "layernorm.", "norm."
            )
            key = key.replace("attention.output.dense", "attn.proj").replace(
                "layer_scale1.lambda1", "ls1.gamma"
            )
            key = (
                key.replace("layer_scale2.lambda1", "ls2.gamma")
                .replace("mlp.weights_in", "mlp.w12")
                .replace("mlp.weights_out", "mlp.w3")
            )
            if match := re.fullmatch(
                r"blocks\.(\d+)\.attention\.attention\.(query|key|value)\.(weight|bias)",
                key,
            ):
                layer, component, param = match.groups()
                if component != "query":
                    continue
                stem = f"{prefix}encoder.layer.{layer}.attention.attention."
                value = torch.cat(
                    [
                        weights[f"{stem}{part}.{param}"]
                        for part in ("query", "key", "value")
                    ]
                )
                key = f"blocks.{layer}.attn.qkv.{param}"
            key = prefix + key
        renamed[key] = value
    return renamed


def load_v2(models):
    from accelerate import init_empty_weights

    path, code = check(models, "moge2-vitl")
    if str(code) not in sys.path:
        sys.path.insert(0, str(code))
    from moge.model.v2 import MoGeModel

    cfg = json.loads((code / "configs/train/v2.json").read_bytes())["model"]
    with init_empty_weights():
        model = MoGeModel(**cfg)
    model.load_state_dict(load_file(str(path)), strict=True, assign=True)
    return model.eval().requires_grad_(False).float().to("cuda")


def load(models):
    path, code = check(models)
    if str(code) not in sys.path:
        sys.path.insert(0, str(code))
    from moge.model.v3 import MoGeModel

    cfg = json.loads((code / "configs/train/v3.json").read_text(encoding="utf-8"))[
        "model"
    ]
    cfg["encoder"].update(
        backbone="dinov2_vitg14", intermediate_layers=[9, 19, 29, 39], dim_out=1536
    )
    cfg["neck"]["dim_in"][0] = cfg["refiner"]["encoder_channels"] = 1538
    widths = [1024, 512, 256, 128, 64]
    for name in ("neck", "points_head", "mask_head", "normal_head"):
        cfg[name]["dim_res_blocks"] = widths
        if name != "neck":
            cfg[name]["dim_in"] = widths
    cfg["scale_head"]["dims"] = [1536, 1536, 1536, 1]
    from accelerate import init_empty_weights

    with init_empty_weights():
        model = MoGeModel(**cfg)
    state = native_state(load_file(str(path)))
    model.load_state_dict(state, strict=True, assign=True)
    # Voxel bins require FP32 coordinates. The learned feature projection consumes FP16.
    model.refiner.input_proj.register_forward_pre_hook(
        lambda module, args: (args[0].to(module.weight.dtype),)
    )
    return model.eval().requires_grad_(False).to("cuda")

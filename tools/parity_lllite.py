"""LLLite weight-level parity: kohya's ComfyUI-Anima-LLLite module against engine/lllite.py, both
holding the real inpainting weight, on the same input and conditioning image. Prints one line
per stage: the trunk's conditioning, then a few target Linears with the correction applied.

python tools/parity_lllite.py [--node-dir C:\\ComfyUI_windows_portable\\ComfyUI\\custom_nodes\\ComfyUI-Anima-LLLite]

Only kohya's network file is imported (it needs torch alone); ComfyUI itself is not.
"""

import argparse
import importlib.util
from pathlib import Path

import torch
from safetensors.torch import load_file
from studio import settings as settings_mod
from studio.engine import lllite, lora
from studio.engine.registry import ANIMA_FOLDER, BLOCK_MAP

NODE_DIR = Path(r"C:\ComfyUI_windows_portable\ComfyUI\custom_nodes\ComfyUI-Anima-LLLite")
NAMES = ["lllite_dit_blocks_0_self_attn_q_proj", "lllite_dit_blocks_13_self_attn_k_proj",
         "lllite_dit_blocks_27_self_attn_v_proj", "lllite_dit_blocks_20_mlp_layer1"]


def line(label, ours, theirs):
    d = (ours.float() - theirs.float()).abs()
    scale = theirs.float().abs().mean()
    print(f"{label:44} max {d.max():.3e}  mean {d.mean():.3e}  (|ref| mean {scale:.3e})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--node-dir", type=Path, default=NODE_DIR)
    args = ap.parse_args()
    spec = importlib.util.spec_from_file_location("kohya_lllite", args.node_dir / "control_net_lllite_anima.py")
    k = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(k)

    settings = settings_mod.load()
    path = settings.lllite_inpaint_path
    w = lllite.load(path, settings.models_dir / ANIMA_FOLDER / BLOCK_MAP, "cuda")
    a = w.arch
    sd = load_file(path)

    g = torch.Generator().manual_seed(0)
    rgb = torch.rand(1, 3, 1024, 1024, generator=g)
    mask = torch.zeros(1, 1, 1024, 1024)
    mask[..., 560:, 320:704] = 1
    cond = lllite.cond_image(rgb, mask, a).cuda()

    trunk = k._Conditioning1(a.cond_dim, a.cond_emb_dim, a.cond_resblocks, use_aspp=a.use_aspp,
                             aspp_dilations=a.aspp_dilations, cond_in_channels=a.cond_in_channels)
    trunk.load_state_dict({key[len(lllite.COND_PREFIX):]: v for key, v in sd.items()
                           if key.startswith(lllite.COND_PREFIX)})
    trunk.cuda().float().eval()
    with torch.no_grad():
        ours_c, theirs_c = w.conditioning(cond), trunk(cond)
    line("conditioning (fp32)", ours_c, theirs_c)

    header, meta = lora.read_header(path)
    _, targets = lllite.plan(list(header), meta, settings.models_dir / ANIMA_FOLDER / BLOCK_MAP)
    for name in NAMES:
        own = {key[len(name) + 1:]: v for key, v in sd.items() if key.startswith(name + ".")}
        in_dim = own["down.weight"].shape[1]
        torch.manual_seed(1)
        base = torch.nn.Linear(in_dim, in_dim).cuda().to(torch.bfloat16)
        x = torch.randn(1, ours_c.shape[1], in_dim, generator=g).cuda().to(torch.bfloat16)

        m = k.LLLiteModuleDiT(name, base, a.cond_emb_dim, a.mlp_dim)
        m.load_state_dict({key: v for key, v in own.items() if key != "depth_embed"})
        m.cuda().float().eval()
        if "depth_embed" in own:
            m._depth_embeds_ref, m.layer_idx = [own["depth_embed"][None].cuda().float()], 0
        m.cond_emb = theirs_c
        m.apply_to()
        with torch.no_grad():
            theirs = base(x)
        m.restore()

        ours_lin = torch.nn.Linear(in_dim, in_dim).cuda().to(torch.bfloat16)
        ours_lin.load_state_dict(base.state_dict())
        ours_lin.__class__ = lllite.LLLiteLinear
        ours_lin.lllite = [(w.modules[targets[name]], ours_c, torch.tensor(1.0, device="cuda"))]
        with torch.no_grad():
            ours, plain = ours_lin(x), base(x)
        line(f"{name} (bf16 out)", ours, theirs)
        line("  correction itself, for scale", ours, plain)


if __name__ == "__main__":
    main()

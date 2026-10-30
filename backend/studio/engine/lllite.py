"""ControlNet-LLLite for Anima, on the diffusers transformer.

The network is a port of kohya-ss/ComfyUI-Anima-LLLite `control_net_lllite_anima.py`
(Apache-2.0, commit 6701c8d6): the conditioning trunk (`_Conditioning1`, resblocks, optional
ASPP) and the per-target module math of `LLLiteModuleDiT` (v2: FiLM, SiLU, depth embedding).
Only the v2 named-key weight format is read; v1 (`lllite_modules.*`) is refused, as there.

What differs is the attachment. kohya patches `Linear.forward` around every sampler call. Here
every target Linear of the transformer becomes an `LLLiteLinear` once, at model load, and stays
one: inert (an empty list) until a job switches it on. With torch.compile on, adding and
removing hooks per job would change the module structure the graph was traced over.

Numerics follow ComfyUI: the node moves the network to the sampler's input dtype, which is
fp32, so weights, conditioning and module math run in fp32 and the correction is cast to the
transformer's dtype before it is added.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

import torch
import torch.nn.functional as F
from torch import nn

from studio.engine import lora, quant

# LLLite module name -> original (Cosmos) target name within a block.
TARGETS = {
    "self_attn_q_proj": "self_attn.q_proj",
    "self_attn_k_proj": "self_attn.k_proj",
    "self_attn_v_proj": "self_attn.v_proj",
    "cross_attn_q_proj": "cross_attn.q_proj",
    "mlp_layer1": "mlp.layer1",
}
KEY = re.compile(rf"^lllite_dit_blocks_(\d+)_({'|'.join(TARGETS)})\.(.+)$")
TARGET_LINEAR = re.compile(rf"^blocks\.\d+\.(?:{'|'.join(re.escape(t) for t in TARGETS.values())})$")
COND_PREFIX = "lllite_conditioning1."
ASPP_DEFAULT_DILATIONS = (1, 2, 4, 8)


class LLLiteError(Exception):
    pass


# --- network (ported) ------------------------------------------------------------------------


def _gn(channels: int) -> nn.GroupNorm:
    g = 8
    while g > 1 and channels % g != 0:
        g //= 2
    return nn.GroupNorm(g, channels)


class _ResBlock(nn.Module):
    def __init__(self, ch: int):
        super().__init__()
        self.norm1 = _gn(ch)
        self.conv1 = nn.Conv2d(ch, ch, kernel_size=3, padding=1)
        self.norm2 = _gn(ch)
        self.conv2 = nn.Conv2d(ch, ch, kernel_size=3, padding=1)

    def forward(self, x):
        h = self.conv1(F.silu(self.norm1(x)))
        h = self.conv2(F.silu(self.norm2(h)))
        return x + h


class _ASPP(nn.Module):
    def __init__(self, ch: int, dilations: tuple[int, ...]):
        super().__init__()
        branches = []
        for d in dilations:
            conv = (
                nn.Conv2d(ch, ch, kernel_size=1)
                if d == 1
                else nn.Conv2d(ch, ch, kernel_size=3, padding=d, dilation=d)
            )
            branches.append(nn.Sequential(conv, _gn(ch), nn.SiLU()))
        self.branches = nn.ModuleList(branches)
        self.global_pool = nn.AdaptiveAvgPool2d(1)
        self.global_conv = nn.Sequential(nn.Conv2d(ch, ch, kernel_size=1), _gn(ch), nn.SiLU())
        self.proj = nn.Sequential(
            nn.Conv2d(ch * (len(dilations) + 1), ch, kernel_size=1), _gn(ch), nn.SiLU()
        )

    def forward(self, x):
        h, w = x.shape[-2:]
        outs = [b(x) for b in self.branches]
        g = self.global_conv(self.global_pool(x))
        outs.append(F.interpolate(g, size=(h, w), mode="bilinear", align_corners=False))
        return self.proj(torch.cat(outs, dim=1))


class _Conditioning1(nn.Module):
    def __init__(self, a: "Arch"):
        super().__init__()
        half = a.cond_dim // 2
        self.conv1 = nn.Conv2d(a.cond_in_channels, half, kernel_size=4, stride=4, padding=0)
        self.norm1 = _gn(half)
        self.conv2 = nn.Conv2d(half, half, kernel_size=3, stride=1, padding=1)
        self.norm2 = _gn(half)
        self.conv3 = nn.Conv2d(half, a.cond_dim, kernel_size=4, stride=4, padding=0)
        self.norm3 = _gn(a.cond_dim)
        self.resblocks = nn.ModuleList([_ResBlock(a.cond_dim) for _ in range(a.cond_resblocks)])
        self.aspp = _ASPP(a.cond_dim, a.aspp_dilations) if a.use_aspp else None
        self.proj = nn.Conv2d(a.cond_dim, a.cond_emb_dim, kernel_size=1)
        self.out_norm = nn.LayerNorm(a.cond_emb_dim)

    def forward(self, x):
        """(B, C, H, W) in [-1, 1] -> (B, H/16 · W/16, cond_emb_dim), tokens row-major."""
        h = F.silu(self.norm1(self.conv1(x)))
        h = F.silu(self.norm2(self.conv2(h)))
        h = F.silu(self.norm3(self.conv3(h)))
        for rb in self.resblocks:
            h = rb(h)
        if self.aspp is not None:
            h = self.aspp(h)
        h = self.proj(h)
        b, c, hh, ww = h.shape
        return self.out_norm(h.view(b, c, hh * ww).permute(0, 2, 1).contiguous())


class Module(nn.Module):
    """One target's correction, the math of LLLiteModuleDiT.forward."""

    def __init__(self, in_dim: int, cond_emb_dim: int, mlp_dim: int):
        super().__init__()
        self.down = nn.Linear(in_dim, mlp_dim)
        self.mid = nn.Linear(mlp_dim + cond_emb_dim, mlp_dim)
        self.cond_to_film = nn.Linear(cond_emb_dim, 2 * mlp_dim)
        self.up = nn.Linear(mlp_dim, in_dim)
        # Optional in the file (kohya loads non-strict and leaves it at its zero init).
        self.depth_embed = nn.Parameter(torch.zeros(cond_emb_dim))

    def forward(self, x, cond, strength):
        """x (B, S, D), cond (1, S, E) from the trunk, strength a 0-d tensor -> correction to x."""
        if cond.shape[1] != x.shape[1]:
            raise LLLiteError(f"conditioning has {cond.shape[1]} tokens, the model {x.shape[1]}")
        dtype = self.down.weight.dtype
        cond = cond.expand(x.shape[0], -1, -1) + self.depth_embed
        h = F.silu(self.down(x.to(dtype)))
        gamma, beta = self.cond_to_film(cond).chunk(2, dim=-1)
        m = F.silu(self.mid(torch.cat([cond, h], dim=-1)) * (1 + gamma) + beta)
        return (self.up(m) * strength).to(x.dtype)


class _Corrected:
    """A transformer linear with LLLite corrections added to its input. `lllite` holds
    (module, cond, strength) for the controls active at this step; empty, it is the layer.
    Controls apply in order, each seeing the input the previous one corrected, as cascaded
    ComfyUI nodes do (the last node applied runs first)."""

    lllite: list

    def forward(self, x):
        for module, cond, strength in self.lllite:
            x = x + module(x, cond, strength)
        return super().forward(x)


class LLLiteLinear(_Corrected, nn.Linear):
    pass


class LLLiteQuantLinear(_Corrected, quant.QuantLinear):
    """STUDIO_ANIMA_INT8's target layers."""


WRAPPED = {nn.Linear: LLLiteLinear, quant.QuantLinear: LLLiteQuantLinear}


# --- weights --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Arch:
    cond_in_channels: int = 3
    inpaint_masked_input: bool = False
    cond_dim: int = 64
    cond_emb_dim: int = 32
    mlp_dim: int = 64
    cond_resblocks: int = 1
    use_aspp: bool = False
    aspp_dilations: tuple[int, ...] = ASPP_DEFAULT_DILATIONS


def arch(meta: dict) -> Arch:
    """From the safetensors metadata, with the node's defaults for keys it lacks."""
    use_aspp = str(meta.get("lllite.use_aspp", "false")).lower() == "true"
    dilations = meta.get("lllite.aspp_dilations")
    return Arch(
        cond_in_channels=int(meta.get("lllite.cond_in_channels", 3)),
        inpaint_masked_input=str(meta.get("lllite.inpaint_masked_input", "false")).lower()
        == "true",
        cond_dim=int(meta.get("lllite.cond_dim", 64)),
        cond_emb_dim=int(meta.get("lllite.cond_emb_dim", 32)),
        mlp_dim=int(meta.get("lllite.mlp_dim", 64)),
        cond_resblocks=int(meta.get("lllite.cond_resblocks", 1)),
        use_aspp=use_aspp,
        aspp_dilations=tuple(int(d) for d in dilations.split(",") if d.strip())
        if use_aspp and dilations
        else ASPP_DEFAULT_DILATIONS,
    )


@dataclass
class Weights:
    arch: Arch
    conditioning: _Conditioning1
    modules: dict[str, Module]  # target Linear, original name in 2.9B numbering -> module


def plan(keys: list[str], meta: dict, block_map_path: Path) -> tuple[Arch, dict[str, str]]:
    """Check a file's layout and place it: (arch, LLLite module name -> target original name)."""
    if any(k.startswith("lllite_modules.") for k in keys):
        raise LLLiteError("v1 LLLite key layout (lllite_modules.*); only v2 named keys are read")
    version = meta.get("lllite.version")
    if version is not None and str(version) != "2":
        raise LLLiteError(f"LLLite version {version}; only v2 is read")
    names: dict[str, tuple[int, str]] = {}
    unknown = []
    for k in keys:
        if k.startswith(COND_PREFIX):
            continue
        m = KEY.match(k)
        if m is None:
            unknown.append(k)
            continue
        names[k[: -len(m.group(3)) - 1]] = (int(m.group(1)), TARGETS[m.group(2)])
    if unknown:
        raise LLLiteError(f"{len(unknown)} keys match no LLLite target ({', '.join(sorted(unknown)[:3])})")
    blocks = {b for b, _ in names.values()}
    n = len(blocks)
    if n not in (28, 40) or blocks != set(range(n)):
        raise LLLiteError(
            f"LLLite covers {n} transformer blocks (expected 0–27 for base Anima or 0–39 for 2.9B)"
        )
    block_map = lora.load_block_map(block_map_path) if n == 28 else list(range(n))
    targets = {name: f"blocks.{block_map[b]}.{t}" for name, (b, t) in names.items()}
    return arch(meta), targets


def load(path: Path, block_map_path: Path, device) -> Weights:
    from safetensors.torch import load_file

    header, meta = lora.read_header(path)
    a, targets = plan(list(header), meta, block_map_path)
    sd = load_file(path)
    cond = _Conditioning1(a)
    cond.load_state_dict({k[len(COND_PREFIX) :]: v for k, v in sd.items() if k.startswith(COND_PREFIX)})
    modules = {}
    for name, target in targets.items():
        own = {k[len(name) + 1 :]: v for k, v in sd.items() if k.startswith(name + ".")}
        if "down.weight" not in own:
            raise LLLiteError(f"{name}: no down.weight")
        m = Module(own["down.weight"].shape[1], a.cond_emb_dim, a.mlp_dim)
        own.setdefault("depth_embed", m.depth_embed.detach().clone())
        m.load_state_dict(own)
        modules[target] = m
    for m in (cond, *modules.values()):
        m.to(device=device, dtype=torch.float32).eval().requires_grad_(False)
    return Weights(a, cond, modules)


def cond_image(rgb: torch.Tensor, mask: torch.Tensor | None, a: Arch) -> torch.Tensor:
    """The trunk's input. rgb (1, 3, H, W) in [0, 1] at the working size; mask (1, 1, H, W), 1 =
    repaint. As the node: the mask binarised at 0.5; with inpaint_masked_input the RGB inside
    it zeroed; the mask appended as channel 4 scaled to [-1, 1]."""
    if rgb.shape[-2] % 16 or rgb.shape[-1] % 16:
        raise LLLiteError(f"conditioning image {tuple(rgb.shape[-2:])} is not a multiple of 16")
    x = rgb * 2.0 - 1.0
    if a.cond_in_channels == 3:
        return x
    if a.cond_in_channels != 4:
        raise LLLiteError(f"cond_in_channels {a.cond_in_channels} is not supported")
    if mask is None:
        raise LLLiteError("this LLLite was trained for inpainting (4 channels) and needs a mask")
    m = (mask >= 0.5).to(x.dtype)
    if a.inpaint_masked_input:
        x = x * (1 - m)
    return torch.cat([x, m * 2.0 - 1.0], dim=1)


# --- attachment -----------------------------------------------------------------------------


@dataclass
class Control:
    """One LLLite for one job."""

    path: Path
    image: torch.Tensor  # (1, 3, H, W) in [0, 1]
    mask: torch.Tensor | None = None
    strength: float = 1.0
    start: float = 0.0  # percent of the schedule, as the node
    end: float = 1.0


@dataclass
class _Active:
    modules: dict[str, Module]
    cond: torch.Tensor
    strength: torch.Tensor
    sigma_start: float
    sigma_end: float


@dataclass
class State:
    linears: dict[str, _Corrected]  # target original name -> wrapped linear
    block_map_path: Path
    cache: dict = field(default_factory=dict)  # (path, mtime_ns) -> Weights
    controls: list[_Active] = field(default_factory=list)
    on: tuple = ()  # indices of the controls switched on at the last step


def install(pipe, block_map_path: Path) -> None:
    """Called once by the model loader, before the transformer is compiled. The state lives and
    dies with the loaded pipeline, as the LoRA state does."""
    linears = {}
    for name, mod in pipe.transformer.named_modules():
        orig = lora.original_name(name)
        if type(mod) in WRAPPED and TARGET_LINEAR.match(orig):
            mod.__class__ = WRAPPED[type(mod)]  # same parameters and names; LoRAs still find it
            mod.lllite = []
            linears[orig] = mod
    pipe.studio_lllite = State(linears, block_map_path)


def percent_to_sigma(percent: float, shift: float) -> float:
    """ComfyUI's ModelSamplingDiscreteFlow.percent_to_sigma: 0 -> 1.0, 1 -> 0.0."""
    if percent <= 0.0:
        return 1.0
    if percent >= 1.0:
        return 0.0
    return shift * (1 - percent) / (1 + (shift - 1) * (1 - percent))


def apply(pipe, controls: list[Control], shift: float) -> None:
    """Load (cached by path and mtime), encode each conditioning once, and arm the window. The
    Linears switch on at the first step whose sigma falls inside a control's window."""
    state: State = pipe.studio_lllite
    device = pipe.transformer.device
    clear(pipe)
    with torch.no_grad():
        for c in controls:
            key = (str(c.path), c.path.stat().st_mtime_ns)
            # Kept for the life of the model (three controls and inpainting, tens of MiB): a reload makes new module
            # objects, and the compiled transformer would trace again for them (~2 min each).
            if key not in state.cache:
                state.cache[key] = load(c.path, state.block_map_path, device)
            w = state.cache[key]
            missing = w.modules.keys() - state.linears.keys()
            if missing:
                raise LLLiteError(f"{c.path.name}: no transformer Linear for {sorted(missing)[:3]}")
            image = cond_image(c.image, c.mask, w.arch).to(device, torch.float32)
            state.controls.append(
                _Active(
                    w.modules,
                    w.conditioning(image),
                    torch.tensor(c.strength, device=device, dtype=torch.float32),
                    percent_to_sigma(c.start, shift),
                    percent_to_sigma(c.end, shift),
                )
            )


def at_sigma(state: State, sigma: float) -> None:
    """Switch the Linears to the controls whose window holds this step's sigma."""
    on = tuple(i for i, c in enumerate(state.controls) if c.sigma_end <= sigma <= c.sigma_start)
    if on == state.on:
        return
    for name, linear in state.linears.items():
        linear.lllite = [
            (c.modules[name], c.cond, c.strength)
            for c in (state.controls[i] for i in on)
            if name in c.modules
        ]
    state.on = on


def clear(pipe) -> None:
    state: State = pipe.studio_lllite
    for linear in state.linears.values():
        linear.lllite = []
    state.controls, state.on = [], ()

"""Dump ComfyUI's schedules, sampler outputs and prompt weights for backend/tests/test_sampling.py
and backend/tests/test_prompt.py.

Run with ComfyUI's own interpreter, from anywhere:

    C:\\ComfyUI_windows_portable\\python_embeded\\python.exe tools/comfy_reference.py C:\\ComfyUI_windows_portable\\ComfyUI

The toy denoiser and the noise stream here must stay identical to the ones in the test.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import torch

sys.path.insert(0, sys.argv[1])
from comfy import model_sampling as ms
from comfy import samplers, sd1_clip
from comfy.k_diffusion import sampling

SHIFT, STEPS = 3.0, 10
# Weight syntax cases; each is parsed as SDTokenizer.tokenize_with_weights does.
WEIGHTS = [
    "a, (b), ((c)), (d:1.3), (e:0.5), ((f:1.2)), (g:x)",
    "a",
    "(b)",
    "((c))",
    "(d:1.3)",
    "((f:1.2))",
    "(g:x)",
    "((h)",
    "h))",
    "\\(i\\)",
    "rem (re:zero)",
    "rem \\(re:zero\\)",
    "(outer (inner:1.5) tail:0.8)",
    "(:1.2)",
    "()",
    "",
]
SCHEDULERS = ["simple", "normal", "sgm_uniform", "karras", "beta", "linear_quadratic"]
SAMPLERS = ["euler", "euler_ancestral", "dpmpp_2m", "res_multistep", "er_sde"]


class Flow(ms.ModelSamplingDiscreteFlow, ms.CONST):
    pass


def toy_denoiser(x, sigma):
    return 0.5 * torch.tanh(x) * (1 - sigma) + 0.1


def main():
    flow = Flow()
    flow.set_parameters(shift=SHIFT, multiplier=1.0)
    out = {"schedules": {}, "samplers": {}, "weights": {}}
    for text in WEIGHTS:
        parsed = sd1_clip.token_weights(sd1_clip.escape_important(text), 1.0)
        out["weights"][text] = [[sd1_clip.unescape_important(s), w] for s, w in parsed]
    for name in SCHEDULERS:
        out["schedules"][name] = samplers.calculate_sigmas(flow, name, STEPS).tolist()
    out["schedules"]["beta57"] = samplers.beta_scheduler(
        flow, STEPS, alpha=0.5, beta=0.7
    ).tolist()

    patcher = SimpleNamespace(get_model_object=lambda name: flow)
    for name in SAMPLERS:
        g = torch.Generator().manual_seed(0)
        x = torch.randn(1, 4, 2, 2, generator=g, dtype=torch.float64)
        noise = lambda s, sn, g=g, x=x: torch.randn(
            x.shape, generator=g, dtype=torch.float64
        )

        def model(x, sigma, **_):
            return toy_denoiser(x, float(sigma[0]))

        model.inner_model = SimpleNamespace(
            model_patcher=patcher, inner_model=SimpleNamespace(model_sampling=flow)
        )
        sigmas = samplers.calculate_sigmas(flow, "normal", STEPS).double()
        fn = getattr(sampling, f"sample_{name}")
        kwargs = {} if name in ("euler", "dpmpp_2m") else {"noise_sampler": noise}
        out["samplers"][name] = (
            fn(model, x, sigmas, disable=True, **kwargs).flatten().tolist()
        )

    dest = (
        Path(__file__).resolve().parents[1]
        / "backend"
        / "tests"
        / "comfy_reference.json"
    )
    dest.write_text(json.dumps(out, indent=1))
    print(f"wrote {dest}")


if __name__ == "__main__":
    main()

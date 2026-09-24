"""Our samplers and schedules against values ComfyUI itself produced (tools/comfy_reference.py)."""

import json
from pathlib import Path

import pytest
import torch
from studio.engine.sampling import SAMPLERS, SCHEDULERS, KSampler, schedule

REF = json.loads((Path(__file__).parent / "comfy_reference.json").read_text())
SHIFT, STEPS = 3.0, 10


def toy_denoiser(x, sigma):  # identical to tools/comfy_reference.py
    return 0.5 * torch.tanh(x) * (1 - sigma) + 0.1


@pytest.mark.parametrize("name", SCHEDULERS)
def test_schedule_matches_comfyui(name):
    ours = schedule(name, STEPS, SHIFT)
    assert ours.tolist() == pytest.approx(REF["schedules"][name], abs=1e-5)


@pytest.mark.parametrize("name", SAMPLERS)
def test_sampler_matches_comfyui(name):
    g = torch.Generator().manual_seed(0)
    x = torch.randn(1, 4, 2, 2, generator=g, dtype=torch.float64)
    ks = KSampler(name, "normal", SHIFT, generator=g)
    ks._noise = lambda like: torch.randn(like.shape, generator=g, dtype=torch.float64)
    ks.set_timesteps(
        sigmas=[0.0] * STEPS
    )  # the diffusers loop passes placeholder sigmas
    # The diffusers loop: model output is the flow velocity at sigma = timestep / 1000.
    for i, _ in enumerate(ks.timesteps):
        sigma = float(ks.sigmas[i])
        v = (x - toy_denoiser(x, sigma)) / sigma
        x = ks.step(v, None, x)[0].double()
    assert x.flatten().tolist() == pytest.approx(REF["samplers"][name], abs=1e-4)


def test_step_reports_progress():
    seen = []
    ks = KSampler(
        "euler",
        "simple",
        SHIFT,
        torch.Generator(),
        on_step=lambda i, n: seen.append((i, n)),
    )
    ks.set_timesteps(sigmas=[0.0] * 3)
    x = torch.zeros(1, 1)
    for _ in ks.timesteps:
        x = ks.step(torch.zeros(1, 1), None, x)[0]
    assert seen == [(1, 3), (2, 3), (3, 3)]

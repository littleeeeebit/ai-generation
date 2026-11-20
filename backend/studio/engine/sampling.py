"""ComfyUI-equivalent samplers and sigma schedules for flow (CONST) models, as a drop-in scheduler.

The diffusers Anima loop only calls `set_timesteps(sigmas=...)` and `step(model_output, t, sample)`,
so `KSampler` stands in for its FlowMatchEulerDiscreteScheduler. Formulas follow ComfyUI's
comfy/samplers.py and comfy/k_diffusion/sampling.py for a ModelSamplingDiscreteFlow model
(multiplier 1, 1000 discrete sigmas); tests pin them against values produced by ComfyUI itself.

Flow parameterisation: x = (1 - sigma) * x0 + sigma * noise, the model predicts v = noise - x0,
so denoised = x - sigma * v and the model is evaluated at timestep = sigma.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace

import torch

SAMPLERS = ("euler", "euler_ancestral", "dpmpp_2m", "res_multistep", "er_sde")
SCHEDULERS = (
    "simple",
    "normal",
    "sgm_uniform",
    "karras",
    "beta",
    "beta57",
    "linear_quadratic",
)


def shifted(shift: float, t):
    return shift * t / (1 + (shift - 1) * t)


def _table(shift: float) -> torch.Tensor:
    """ComfyUI's model_sampling.sigmas: 1000 discrete sigmas, ascending."""
    return shifted(shift, torch.arange(1, 1001, dtype=torch.float64) / 1000)


def _beta_ppf(q: torch.Tensor, a: float, b: float) -> torch.Tensor:
    # ponytail: numeric inverse CDF on a fine grid (no scipy); results are rounded to one of
    # 1000 timestep indices, far coarser than this grid's error.
    n = 1 << 20
    x = (torch.arange(n, dtype=torch.float64) + 0.5) / n
    cdf = torch.cumsum(x ** (a - 1) * (1 - x) ** (b - 1), 0)
    cdf /= cdf[-1].clone()
    return x[torch.searchsorted(cdf, q).clamp(max=n - 1)]


def schedule(scheduler: str, steps: int, shift: float, denoise: float = 1.0) -> torch.Tensor:
    """Descending sigmas ending in 0, float64. `denoise` < 1 as ComfyUI's KSampler.set_steps:
    the schedule for int(steps / denoise) steps, of which the last steps + 1 sigmas are kept."""
    if denoise <= 0.9999:
        return schedule(scheduler, int(steps / denoise), shift)[-(steps + 1) :]
    table = _table(shift)
    smin, smax = float(table[0]), float(table[-1])
    if scheduler == "simple":
        ss = len(table) / steps
        s = [float(table[-(1 + int(i * ss))]) for i in range(steps)] + [0.0]
    elif scheduler in ("normal", "sgm_uniform"):
        # timestep(sigma) = sigma * multiplier (not un-shifted): ComfyUI's quirk, kept on purpose.
        if scheduler == "sgm_uniform":
            ts = torch.linspace(smax, smin, steps + 1, dtype=torch.float64)[:-1]
        else:
            ts = torch.linspace(smax, smin, steps, dtype=torch.float64)
        s = shifted(shift, ts).tolist() + [0.0]
    elif scheduler == "karras":
        ramp = torch.linspace(0, 1, steps, dtype=torch.float64)
        rho = 7.0
        s = (
            (smax ** (1 / rho) + ramp * (smin ** (1 / rho) - smax ** (1 / rho))) ** rho
        ).tolist() + [0.0]
    elif scheduler in ("beta", "beta57"):
        a, b = (0.6, 0.6) if scheduler == "beta" else (0.5, 0.7)
        q = 1 - torch.linspace(0, 1, steps + 1, dtype=torch.float64)[:-1]
        ts = torch.round(_beta_ppf(q, a, b) * (len(table) - 1)).long().tolist()
        s = [float(table[t]) for i, t in enumerate(ts) if i == 0 or t != ts[i - 1]] + [
            0.0
        ]
    elif scheduler == "linear_quadratic":
        s = _linear_quadratic(steps, 0.025) if steps > 1 else [1.0, 0.0]
        s = [x * smax for x in s]
    else:
        raise ValueError(f"unknown scheduler {scheduler!r}")
    return torch.tensor(s, dtype=torch.float64)


def _linear_quadratic(steps: int, threshold: float) -> list[float]:
    linear_steps = steps // 2
    linear = [i * threshold / linear_steps for i in range(linear_steps)]
    diff = linear_steps - threshold * steps
    quadratic_steps = steps - linear_steps
    qc = diff / (linear_steps * quadratic_steps**2)
    lc = threshold / linear_steps - 2 * diff / (quadratic_steps**2)
    const = qc * linear_steps**2
    quadratic = [qc * i**2 + lc * i + const for i in range(linear_steps, steps)]
    return [1.0 - x for x in linear + quadratic + [1.0]]


def _noise_scaler(x):
    return x * ((x**0.3).exp() + 10.0)


@dataclass
class Inpaint:
    """ComfyUI's latent noise mask (SetLatentNoiseMask + KSamplerX0Inpaint). Outside the mask
    the model sees the source noised to the current sigma, and the denoised estimate is the
    source itself. Tensors are latent-shaped; mask is 1 where the image is repainted."""

    latents: torch.Tensor
    noise: torch.Tensor
    mask: torch.Tensor


class KSampler:
    """One image's sampling run. Build a fresh one per image (it keeps multistep history)."""

    order = 1

    def __init__(
        self,
        sampler: str,
        scheduler: str,
        shift: float,
        generator: torch.Generator,
        on_step: Callable[[int, int], None] = lambda i, n: None,
        denoise: float = 1.0,
        inpaint: Inpaint | None = None,
    ):
        if sampler not in SAMPLERS:
            raise ValueError(f"unknown sampler {sampler!r}")
        self.sampler, self.scheduler, self.shift = sampler, scheduler, shift
        self.generator, self.on_step = generator, on_step
        self.denoise, self.inpaint = denoise, inpaint
        self.config = SimpleNamespace(num_train_timesteps=1000)

    def start(self, latents: torch.Tensor, noise: torch.Tensor, steps: int) -> torch.Tensor:
        """The first latent from a source: noise_scaling at the first sigma, as ComfyUI does
        before sampling (the er_sde offset below happens inside its sampler, after this)."""
        sigma = float(schedule(self.scheduler, steps, self.shift, self.denoise)[0])
        return sigma * noise + (1 - sigma) * latents

    def model_input(self, x: torch.Tensor) -> torch.Tensor:
        """What the model is given at the current step; the sampler keeps its own x."""
        if self.inpaint is None:
            return x
        p, sigma = self.inpaint, float(self.sigmas[self._i])
        noised = sigma * p.noise + (1 - sigma) * p.latents
        return x * p.mask + noised.to(x.dtype) * (1 - p.mask)

    # --- the two calls the diffusers loop makes -------------------------------------------

    def set_timesteps(self, num_inference_steps=None, device=None, sigmas=None, **_):
        steps = len(sigmas) if sigmas is not None else num_inference_steps
        self.set_schedule(schedule(self.scheduler, steps, self.shift, self.denoise), device)

    def set_schedule(self, s: torch.Tensor, device=None):
        """Use a model-specific sigma grid, including its final zero."""
        if self.sampler == "er_sde" and s[0] >= 1:
            s[0] = shifted(
                self.shift, 1 - 1e-4
            )  # offset_first_sigma_for_snr: logit(1) is inf
        self.sigmas = s
        self.timesteps = (s[:-1] * 1000).to(device=device, dtype=torch.float32)
        self._i, self._old, self._old_d = 0, None, None
        self._lambdas = s / (1 - s)  # er_lambda = sigma / alpha for flow models

    def set_begin_index(self, index: int = 0):
        pass

    def step(self, model_output, timestep, sample, return_dict=False, **_):
        i, s = self._i, self.sigmas
        sigma, sigma_next = float(s[i]), float(s[i + 1])
        x = sample.float()
        if self.inpaint is None:
            denoised = x - model_output.float() * sigma
        else:  # the estimate is of the input the model saw, then pinned to the source outside
            p = self.inpaint
            denoised = self.model_input(x) - model_output.float() * sigma
            denoised = denoised * p.mask + p.latents.float() * (1 - p.mask)
        x = getattr(self, f"_{self.sampler}")(i, x, denoised, sigma, sigma_next)
        self._old = denoised
        self._i += 1
        self.on_step(self._i, len(s) - 1)
        return (x.to(sample.dtype),)

    # --- samplers -------------------------------------------------------------------------

    def _noise(self, like: torch.Tensor) -> torch.Tensor:
        return torch.randn(
            like.shape, generator=self.generator, dtype=torch.float32, device=self.generator.device
        ).to(like.device)

    def _euler(self, i, x, den, sigma, sigma_next):
        return x + (x - den) / sigma * (sigma_next - sigma)

    def _euler_ancestral(
        self, i, x, den, sigma, sigma_next
    ):  # sample_euler_ancestral_RF, eta=1
        if sigma_next == 0:
            return den
        sigma_down = sigma_next * (1 + (sigma_next / sigma - 1))
        alpha_next, alpha_down = 1 - sigma_next, 1 - sigma_down
        renoise = (
            max(sigma_next**2 - sigma_down**2 * alpha_next**2 / alpha_down**2, 0.0)
            ** 0.5
        )
        ratio = sigma_down / sigma
        x = ratio * x + (1 - ratio) * den
        return (alpha_next / alpha_down) * x + self._noise(x) * renoise

    def _dpmpp_2m(self, i, x, den, sigma, sigma_next):
        if sigma_next == 0:
            return den
        t, t_next = -math.log(sigma), -math.log(sigma_next)
        h = t_next - t
        if self._old is not None:
            r = (t + math.log(float(self.sigmas[i - 1]))) / h
            den = (1 + 1 / (2 * r)) * den - (1 / (2 * r)) * self._old
        return (sigma_next / sigma) * x - math.expm1(-h) * den

    def _res_multistep(
        self, i, x, den, sigma, sigma_next
    ):  # eta=0: sigma_down = sigma_next
        if sigma_next == 0 or self._old is None:
            return self._euler(i, x, den, sigma, sigma_next)
        t, t_next, t_prev = (
            -math.log(sigma),
            -math.log(sigma_next),
            -math.log(float(self.sigmas[i - 1])),
        )
        h = t_next - t
        c2 = (
            t_prev - t
        ) / h  # t_old == t because the previous sigma_down was this sigma
        phi1 = math.expm1(-h) / -h
        phi2 = (phi1 - 1.0) / -h
        b1, b2 = phi1 - phi2 / c2, phi2 / c2
        return math.exp(-h) * x + h * (b1 * den + b2 * self._old)

    def _er_sde(self, i, x, den, sigma, sigma_next):  # max_stage 3, s_noise 1
        if sigma_next == 0:
            return den
        lam = self._lambdas
        lam_s, lam_t = lam[i], lam[i + 1]
        alpha_t = sigma_next / float(lam_t)
        r_alpha = alpha_t / (sigma / float(lam_s))
        r = float(_noise_scaler(lam_t) / _noise_scaler(lam_s))
        x = r_alpha * r * x + alpha_t * (1 - r) * den
        stage = min(3, i + 1)
        if stage >= 2:
            points = torch.arange(0, 200, dtype=torch.float64)
            dt = lam_t - lam_s
            step = -dt / 200
            pos = lam_t + points * step
            scaled = _noise_scaler(pos)
            s2 = float(torch.sum(1 / scaled) * step)
            den_d = (den - self._old) / float(lam_s - lam[i - 1])
            x = x + alpha_t * float(dt + s2 * _noise_scaler(lam_t)) * den_d
            if stage >= 3:
                s3 = float(torch.sum((pos - lam_s) / scaled) * step)
                den_u = (den_d - self._old_d) / float((lam_s - lam[i - 2]) / 2)
                x = x + alpha_t * float(dt**2 / 2 + s3 * _noise_scaler(lam_t)) * den_u
            self._old_d = den_d
        amp = float(lam_t**2 - lam_s**2 * r**2)
        return x + alpha_t * self._noise(x) * (math.sqrt(amp) if amp > 0 else 0.0)

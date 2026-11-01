"""Engine 2: the Anima blocks that make diffusers sample as ComfyUI does (phase 4).

`install` puts these in place of three shipped blocks of a loaded pipeline. Each runs the shipped
code unless the call passes `engine=2`, so phase 1–3 requests reproduce bit for bit. The
differences each one fixes were measured by tools/parity_compare.py:

- Text: ComfyUI's tokenisation and weight syntax, the adapter without masks, weights applied
  row by row (`prompt.encode`). The shipped steps read parentheses as text and zero an empty
  prompt's Qwen3 state, where ComfyUI encodes a pad token.
- Timestep: the shipped loop casts t to bf16 before dividing by 1000, which rounds it by up to
  4/1000 near sigma 1; ComfyUI hands the DiT an fp32 timestep.
"""

from diffusers.modular_pipelines.anima.before_denoise import AnimaTextConditioningStep
from diffusers.modular_pipelines.anima.denoise import AnimaLoopBeforeDenoiser, AnimaLoopDenoiser
from diffusers.modular_pipelines.anima.encoders import AnimaTextEncoderStep
from diffusers.modular_pipelines.modular_pipeline_utils import InputParam

from studio.engine import lllite, prompt, snapref, timing

ENGINE = InputParam("engine", default=1, type_hint=int, description="1: as shipped, 2: ComfyUI")


class TextEncoderStep(AnimaTextEncoderStep):
    """On engine 2, writes the final conditioning straight into the state."""

    @property
    def inputs(self):
        return [*super().inputs, ENGINE]

    def __call__(self, components, state):
        # The guider still holds the last run's last step, which a CFG stop (cfg_end) has passed:
        # unreset, it would count one condition and encode no negative for this run.
        components.guider.set_state(step=0, num_inference_steps=None, timestep=None)
        if state.get("engine") != 2:
            return super().__call__(components, state)
        state.set("prompt_embeds", prompt.encode(components, state.get("prompt")))
        negative = None
        if components.guider.num_conditions > 1:
            negative = prompt.encode(components, state.get("negative_prompt") or "")
        state.set("negative_prompt_embeds", negative)
        return components, state


class TextConditioningStep(AnimaTextConditioningStep):
    """Skipped on engine 2: the encoder step already ran the adapter."""

    def __call__(self, components, state):
        if state.get("engine") == 2:
            return components, state
        return super().__call__(components, state)


class LoopBeforeDenoiser(AnimaLoopBeforeDenoiser):
    @property
    def inputs(self):
        return [*super().inputs, ENGINE]

    def __call__(self, components, block_state, i, t):
        timing.step()
        components, block_state = super().__call__(components, block_state, i, t)
        if block_state.engine == 2:
            steps = components.scheduler.config.num_train_timesteps
            block_state.timestep = t.expand(block_state.latents.shape[0]).float() / steps
        # Phase 5: the inpainting model input and the LLLite sigma window, both per step. The
        # scheduler is our KSampler; a stand-in without these (tests) skips them.
        model_input = getattr(components.scheduler, "model_input", None)
        if model_input is not None:
            block_state.latent_model_input = model_input(block_state.latents).to(block_state.dtype)
            state = getattr(components, "studio_lllite", None)
            if state is not None:
                lllite.at_sigma(state, float(components.scheduler.sigmas[i]))
        return components, block_state


class LoopDenoiser(AnimaLoopDenoiser):
    """As shipped, but while a SnapRef reference is on (comic plan 24): each pass reads it or not,
    and ref guidance adds its pass."""

    def __call__(self, components, block_state, i, t):
        if not snapref.active(components):
            return super().__call__(components, block_state, i, t)
        return snapref.denoise(self._guider_input_fields, components, block_state, i, t)


# The pipeline's top-level blocks and the job phase each one's time counts as (engine.timing).
PHASES = {"text_encoder": "text encode", "vae_encoder": "VAE encode", "denoise": "sampling", "decode": "VAE decode"}


def _timed(block, name: str) -> None:
    """Count the block's calls as phase `name`: the block becomes an instance of a subclass
    whose __call__ is timed, so the tree around it is untouched."""
    cls = type(block)

    def __call__(self, components, state):
        with timing.phase(name):
            return cls.__call__(self, components, state)

    block.__class__ = type(cls.__name__, (cls,), {"__call__": __call__})


def install(pipe) -> None:
    blocks = pipe._blocks  # the live tree; pipe.blocks returns a copy
    blocks.sub_blocks["text_encoder"] = TextEncoderStep()
    for key, name in PHASES.items():
        _timed(blocks.sub_blocks[key], name)
    for core in blocks.sub_blocks["denoise"].sub_blocks.values():  # text2image, img2img
        core.sub_blocks["text_conditioning"] = TextConditioningStep()
        core.sub_blocks["denoise"].sub_blocks["before_denoiser"] = LoopBeforeDenoiser()
        core.sub_blocks["denoise"].sub_blocks["denoiser"] = LoopDenoiser()

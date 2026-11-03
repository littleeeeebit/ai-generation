"""Speed 2: CFG tail truncation. The request field and its legacy rule, the Anima loop running one
conditional forward a step after `cfg_end`, the guider reset that keeps the next run's negative, and
the comic episode's value. A fake transformer and the real guider, loop and text step."""

import json
from types import SimpleNamespace

import pytest
import torch
from diffusers.guiders import ClassifierFreeGuidance
from diffusers.modular_pipelines.anima.denoise import AnimaLoopDenoiser
from diffusers.modular_pipelines.modular_pipeline import BlockState, PipelineState
from pydantic import ValidationError
from test_comic import get, new_episode, save
from test_comic_candidates import (  # noqa: F401 - an autouse fixture
    install_scorer,
    synthetic_sizes,
)
from test_comic_moss import stored, two_leads, w  # noqa: F401 - w: a fixture
from test_expand import CTX, FakeEngine

from studio.comic import service
from studio.engine import parity, prompt
from studio.pipelines.anima_base import CFG_END, AnimaPipeline
from studio.pipelines.base import RunContext
from studio.pipelines.i2i_anima import I2IAnimaRequest
from studio.pipelines.t2i_anima import T2IAnimaRequest


def test_a_request_stored_without_cfg_end_runs_cfg_on_every_step():
    stored_ = {"prompt": "x", "seed": 1}  # no request before speed 2 carries the key
    assert T2IAnimaRequest.model_validate(stored_, context=CTX).cfg_end == 1.0
    assert T2IAnimaRequest.model_validate({**stored_, "cfg_end": 0.6}, context=CTX).cfg_end == 0.6
    assert T2IAnimaRequest.model_json_schema()["properties"]["cfg_end"]["default"] == CFG_END
    assert "cfg_end" in I2IAnimaRequest.model_json_schema()["properties"]  # every Anima request
    for bad in (0.49, 1.01):
        with pytest.raises(ValidationError):
            T2IAnimaRequest.model_validate({**stored_, "cfg_end": bad}, context=CTX)


class Transformer:
    """Predicts its conditioning's mean: 1 for the prompt, 0 for the negative."""

    def __init__(self):
        self.forwards = []

    def __call__(self, hidden_states, encoder_hidden_states, **kw):
        self.forwards.append(float(encoder_hidden_states.mean()))
        return (torch.full_like(hidden_states, float(encoder_hidden_states.mean())),)


def test_after_cfg_end_each_step_is_one_conditional_forward_and_the_next_run_still_encodes_a_negative(monkeypatch):
    engine = FakeEngine([])
    engine.pipe.guider = ClassifierFreeGuidance(guidance_scale=4.5)
    req = T2IAnimaRequest.model_validate({"prompt": "x", "steps": 10, "cfg": 4.5, "cfg_end": 0.7}, context=CTX)
    pipe = AnimaPipeline().model(req, RunContext(engine=engine, progress=lambda _: None))
    components = SimpleNamespace(guider=pipe.guider, transformer=Transformer())
    bs = BlockState(num_inference_steps=10, padding_mask=None, dtype=torch.float32, timestep=None,
                    latent_model_input=torch.zeros(1, 2), prompt_embeds=torch.ones(1, 3), negative_prompt_embeds=torch.zeros(1, 3))  # fmt: skip
    preds = []
    for i in range(10):
        components, bs = AnimaLoopDenoiser()(components, bs, i, torch.tensor(1.0))
        preds.append(float(bs.noise_pred.mean()))
    t = components.transformer
    assert t.forwards == [1.0, 0.0] * 7 + [1.0] * 3  # steps 0–6 CFG, then the prompt alone
    assert preds == [4.5] * 7 + [1.0] * 3  # guidance 1: the conditional prediction as it is

    # The guider ends this run past its stop; the next run's text step must not read that as no CFG.
    monkeypatch.setattr(prompt, "encode", lambda pipe, text: f"cond[{text}]")
    state = PipelineState()
    for k, v in {"engine": 2, "prompt": "x", "negative_prompt": "bad"}.items():
        state.set(k, v)
    parity.TextEncoderStep()(components, state)
    assert state.get("negative_prompt_embeds") == "cond[bad]"


# --- the comic episode


def test_a_new_episode_renders_at_the_default_and_one_without_the_value_at_1(w):
    ep = new_episode(w.c, page_count=1)
    assert ep["settings"]["cfg_end"] == CFG_END
    # Held in the stage state, as the renderer is: the settings an older reader takes stay as they were.
    row = stored(w.c, ep)
    assert "cfg_end" not in json.loads(row.settings_json) and json.loads(row.stage_state_json)["cfg_end"] == CFG_END
    ep = save(w.c, ep, settings={**ep["settings"], "cfg_end": 1.0}).json()
    assert get(w.c, ep)["settings"]["cfg_end"] == 1.0 and "cfg_end" not in json.loads(stored(w.c, ep).stage_state_json)
    assert save(w.c, ep, settings={**ep["settings"], "cfg_end": 0.4}).status_code == 422


def test_a_historical_anima_render_keeps_its_cfg_tail_setting_and_staleness(w):
    from test_comic_colour import accepted_import, imported
    ep, *_ = two_leads(w.c, renderer="anima", cfg_end=0.8)
    p = ep["pages"][0]["panels"][0]
    ps, sc, es = service.pages(stored(w.c, ep)), service.script(stored(w.c, ep)), service.settings(stored(w.c, ep))
    panel = service.panel(ps, p["id"])
    assert service.input_hash(panel, sc, es, ps) != service.input_hash(panel, sc, es.model_copy(update={"cfg_end": 1.0}), ps)
    ep = imported(w.c, ep, p['id'], (80, 100, 120))
    ep = accepted_import(w.c, ep, p['id'])
    assert ep["panels"][p["id"]]["status"] == "accepted"
    ep = save(w.c, ep, settings={**ep["settings"], "cfg_end": 0.7}).json()
    assert get(w.c, ep)["panels"][p["id"]]["status"] == "stale"

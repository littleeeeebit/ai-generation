"""Phase 4: ComfyUI weight syntax, escaping, engine 2 conditioning and blocks, the engine field."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
import torch.nn.functional as F
from diffusers.guiders import ClassifierFreeGuidance
from pydantic import ValidationError
from studio.engine import parity, prompt, tags
from studio.engine.llm import Variant
from studio.pipelines.base import RunContext
from studio.pipelines.t2i_anima import NEGATIVE, T2IAnima, T2IAnimaRequest
from test_expand import CTX, FakeEngine, FakeExpander, FakePipe, dictionary, write_csv

WEIGHTS = json.loads((Path(__file__).parent / "comfy_reference.json").read_text())["weights"]


@pytest.mark.parametrize("text", list(WEIGHTS))
def test_parse_matches_comfyui(text):
    assert prompt.parse(text) == [tuple(x) for x in WEIGHTS[text]]


@pytest.mark.parametrize(
    "s", ["rem (re:zero)", "(x:1.3)", "((a)", "a)", "a\\(b", "(", "smile :) (and) more"]
)
def test_escape_round_trip(s):
    assert prompt.parse(prompt.escape(s)) == [(s, 1.0)]


def test_assemble_escapes_all_but_the_locked_tags():
    text, _ = tags.assemble(
        dictionary(), "(masterpiece:1.2), smile", "safe", ["rem (re:zero)"], "She waves (twice).",
        escape=True,
    )
    assert text == "(masterpiece:1.2), smile, safe, rem \\(re:zero\\). She waves \\(twice\\)."
    # A locked tag typed escaped still counts as the dictionary tag it spells...
    text, _ = tags.assemble(dictionary(), "rem \\(re:zero\\)", "safe", ["rem (re:zero)"], "", escape=True)
    assert text == "rem \\(re:zero\\), safe"
    # ...on engine 2 only: engine 1 assembles exactly as phase 3 did.
    text, _ = tags.assemble(dictionary(), "rem \\(re:zero\\)", "safe", ["rem (re:zero)"], "")
    assert text == "rem \\(re:zero\\), safe, rem (re:zero)"


class Tok:
    """One id per character; with `eos`, the tokenizer appends its end token, as T5's does."""

    def __init__(self, eos=None):
        self.eos_token_id = eos

    def __call__(self, text):
        return {"input_ids": [ord(c) for c in text] + ([self.eos_token_id] if self.eos_token_id else [])}


def test_tokenize_as_comfyui():
    t = prompt.tokenize(Tok(), Tok(eos=1), "ab(c:1.5)")
    assert (t.qwen, t.t5, t.weights) == ([97, 98, 99], [97, 98, 99, 1], [1.0, 1.0, 1.5, 1.0])
    t = prompt.tokenize(Tok(), Tok(eos=1), "")
    assert (t.qwen, t.t5, t.weights) == ([prompt.QWEN_PAD], [1], [1.0])


def adapter_padding(source_hidden_states, target_input_ids):  # as diffusers' AnimaTextConditioner
    return F.pad(torch.ones(1, target_input_ids.shape[1], 4), (0, 0, 0, 512 - target_input_ids.shape[1]))


def adapter_natural(source_hidden_states, target_input_ids):  # as ComfyUI's LLMAdapter
    return torch.ones(1, target_input_ids.shape[1], 4)


@pytest.mark.parametrize("adapter", [adapter_padding, adapter_natural])
def test_condition_weights_rows_then_pads(adapter):
    weights = torch.tensor([[1.3, 1.3, 0.8, 1.0]])  # the last one is the end token
    out = prompt.condition(adapter, torch.zeros(1, 3, 4), torch.zeros(1, 4, dtype=torch.long), weights)
    assert out.shape == (1, 512, 4)
    assert out[0, :4, 0].tolist() == pytest.approx([1.3, 1.3, 0.8, 1.0])
    assert not out[0, 4:].any()


def test_fp32_moves_parameters_only_and_restores_them():
    m = torch.nn.Linear(2, 2).to(torch.bfloat16)
    m.register_buffer("inv_freq", torch.tensor([1 / 3]))  # fp32, as Qwen3's rotary buffer
    weight, before = m.weight, m.weight.detach().clone()
    with prompt.fp32(m):
        assert m.weight.dtype == torch.float32
    assert m.weight is weight and m.weight.dtype == torch.bfloat16 and torch.equal(m.weight, before)
    assert m.inv_freq.dtype == torch.float32 and m.inv_freq.item() == torch.tensor(1 / 3).item()


def test_fp32_restores_what_it_cast_when_a_cast_fails(monkeypatch):
    m = torch.nn.Sequential(torch.nn.Linear(2, 2), torch.nn.Linear(2, 2)).to(torch.bfloat16)
    real, calls = torch.Tensor.float, []

    def flaky(t):  # the third cast runs out of memory
        calls.append(1)
        if len(calls) == 3:
            raise torch.OutOfMemoryError("CUDA out of memory")
        return real(t)

    monkeypatch.setattr(torch.Tensor, "float", flaky)
    with pytest.raises(torch.OutOfMemoryError):
        with prompt.fp32(m):
            pass
    assert {p.dtype for p in m.parameters()} == {torch.bfloat16}


# --- blocks


def test_engine_2_text_step_writes_the_conditioning(monkeypatch):
    from diffusers.modular_pipelines.modular_pipeline import PipelineState

    monkeypatch.setattr(prompt, "encode", lambda pipe, text: f"cond[{text}]")
    state = PipelineState()
    for k, v in {"engine": 2, "prompt": "(a:1.2)", "negative_prompt": None}.items():
        state.set(k, v)
    components = SimpleNamespace(guider=ClassifierFreeGuidance(guidance_scale=4.5))
    parity.TextEncoderStep()(components, state)
    parity.TextConditioningStep()(components, state)  # skipped: nothing to overwrite with
    assert state.get("prompt_embeds") == "cond[(a:1.2)]"
    assert state.get("negative_prompt_embeds") == "cond[]"


# Engine 1 as shipped: 943.1 -> bf16 944 -> / 1000 in bf16 -> 0.9453125.
@pytest.mark.parametrize("engine, want", [(1, 0.9453125), (2, 0.9431)])
def test_timestep_is_fp32_on_engine_2(engine, want):
    from diffusers.modular_pipelines.modular_pipeline import BlockState

    components = SimpleNamespace(scheduler=SimpleNamespace(config=SimpleNamespace(num_train_timesteps=1000)))
    bs = BlockState(latents=torch.zeros(1, 1), dtype=torch.bfloat16, engine=engine)
    _, bs = parity.LoopBeforeDenoiser()(components, bs, 0, torch.tensor(943.1))
    assert bs.timestep.item() == pytest.approx(want, abs=1e-6)


# --- the engine field


def test_engine_rule():
    stored = {"prompt": "x", "seed": 1}  # no phase 1–3 request carries the key
    assert T2IAnimaRequest.model_validate(stored, context=CTX).engine == 1
    assert T2IAnimaRequest.model_validate({**stored, "engine": 2}, context=CTX).engine == 2
    assert T2IAnimaRequest.model_json_schema()["properties"]["engine"]["default"] == 2
    with pytest.raises(ValidationError):
        T2IAnimaRequest.model_validate({**stored, "engine": 3}, context=CTX)


class RecordingPipe(FakePipe):
    def __call__(self, prompt, **kw):
        self.calls = [*getattr(self, "calls", []), {"prompt": prompt, **kw}]
        return super().__call__(prompt, **kw)


class ParenExpander(FakeExpander):
    def expand(self, locked, idea, n, provider, model):
        return [Variant(rating="safe", characters=["rem (re:zero)"], series=[], general=["1girl"],
                        caption="She waves (twice).")]


@pytest.mark.parametrize(
    "engine, tail",
    [(1, "rem (re:zero). She waves (twice)."), (2, "rem \\(re:zero\\). She waves \\(twice\\).")],
)
def test_engine_reaches_the_pipe_and_decides_escaping(tmp_path, engine, tail):
    engine_ = FakeEngine([])
    engine_.pipe = RecordingPipe()
    p = T2IAnima(ParenExpander([]), write_csv(tmp_path / "tags.csv"))
    typed = "(smile:1.3)"
    for request in ({"prompt": typed}, {"prompt": typed, "expand": {"idea": "rain"}}):
        r = T2IAnimaRequest.model_validate({**request, "engine": engine}, context=CTX)
        [out] = p.run(r, RunContext(engine=engine_, progress=lambda _: None))
        assert out.params["engine"] == engine
    plain, expanded = engine_.pipe.calls
    # The typed prompt is never rewritten; the phase 1–3 call keys are all there, plus the engine.
    assert plain["prompt"] == typed and plain["engine"] == engine
    assert set(plain) == {
        "prompt", "negative_prompt", "width", "height", "num_inference_steps", "generator",
        "engine", "output",
    }
    assert plain["negative_prompt"] == NEGATIVE
    assert expanded["prompt"] == f"{typed}, safe, 1girl, {tail}"

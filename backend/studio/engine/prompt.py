"""ComfyUI prompt weighting and ComfyUI-matching Anima conditioning (engine 2).

The weight syntax is ported from ComfyUI 0.34.5 `comfy/sd1_clip.py` (`parse_parentheses`,
`token_weights`, `escape_important`, `unescape_important`; GPL-3.0, used here in a personal,
unpublished program). `(x)` multiplies by 1.1 per level, `(x:1.3)` sets 1.3, a non-numeric
suffix after `:` stays text at ×1.1, and `\\(` `\\)` are literal parentheses.

Conditioning follows `comfy/text_encoders/anima.py` and `comfy/ldm/anima/model.py`: Qwen3 reads
the text without the syntax (every weight 1.0), the T5 ids carry the weights, the LLM adapter
runs without masks, its rows are multiplied by the T5 weights, and the result is zero-padded to
512 tokens.
"""

from contextlib import contextmanager
from dataclasses import dataclass

PAD_TO = 512
QWEN_PAD = 151643  # ComfyUI's Qwen3 pad token, the whole input of an empty prompt


def _parse_parentheses(string: str) -> list[str]:
    result, current, nesting = [], "", 0
    for char in string:
        if char == "(":
            if nesting == 0:
                if current:
                    result.append(current)
                current = "("
            else:
                current += char
            nesting += 1
        elif char == ")":
            nesting -= 1
            if nesting == 0:
                result.append(current + ")")
                current = ""
            else:
                current += char
        else:
            current += char
    if current:
        result.append(current)
    return result


def _token_weights(string: str, weight: float) -> list[tuple[str, float]]:
    out = []
    for x in _parse_parentheses(string):
        w = weight
        if len(x) >= 2 and x[-1] == ")" and x[0] == "(":
            x = x[1:-1]
            colon = x.rfind(":")
            w *= 1.1
            if colon > 0:
                try:
                    w = float(x[colon + 1 :])
                    x = x[:colon]
                except ValueError:
                    pass
            out += _token_weights(x, w)
        else:
            out += [(x, weight)]
    return out


def parse(text: str) -> list[tuple[str, float]]:
    """(segment, weight) pairs, escapes resolved, as ComfyUI's tokenizer sees them."""
    text = text.replace("\\)", "\0\1").replace("\\(", "\0\2")
    return [
        (s.replace("\0\1", ")").replace("\0\2", "("), w) for s, w in _token_weights(text, 1.0)
    ]


def escape(text: str) -> str:
    """Parentheses as literal text under the weight syntax."""
    return text.replace("(", "\\(").replace(")", "\\)")


def unescape(text: str) -> str:
    """escape's parentheses as plain text again, for a model without the weight syntax (MOSS)."""
    return text.replace("\\(", "(").replace("\\)", ")")


@dataclass
class Tokens:
    qwen: list[int]
    t5: list[int]
    weights: list[float]  # one per T5 id


def tokenize(qwen_tokenizer, t5_tokenizer, text: str) -> Tokens:
    """ComfyUI's AnimaTokenizer: each segment tokenised on its own, no Qwen3 start or end token,
    one T5 end token at weight 1.0, and a lone pad token for an empty Qwen3 input."""
    qwen, t5, weights = [], [], []
    for segment, w in parse(text):
        if not segment:
            continue
        qwen += qwen_tokenizer(segment)["input_ids"]
        ids = t5_tokenizer(segment)["input_ids"][:-1]  # the tokenizer's own end token
        t5 += ids
        weights += [w] * len(ids)
    t5.append(t5_tokenizer.eos_token_id)
    weights.append(1.0)
    return Tokens(qwen or [QWEN_PAD], t5, weights)


def condition(adapter, hidden, t5_ids, weights):
    """The adapter output, weighted row by row and zero-padded to 512, as
    `preprocess_text_embeds`. `hidden` [1, n, 1024], `t5_ids` [1, m], `weights` [1, m]."""
    import torch.nn.functional as F

    out = adapter(source_hidden_states=hidden, target_input_ids=t5_ids)
    # diffusers' adapter already pads to its min_sequence_length (512); its zero rows keep 1.0.
    weights = F.pad(weights.to(out), (0, out.shape[1] - weights.shape[1]), value=1.0)
    out = out * weights.unsqueeze(-1)
    return F.pad(out, (0, 0, 0, max(0, PAD_TO - out.shape[1])))


@contextmanager
def fp32(module):
    """Parameters in fp32 for the block, then back to each one's own dtype. ComfyUI runs Qwen3
    in fp32; in bf16 its outlier channels differ by up to 4 (of ~50). Only parameters move:
    `module.to()` would also round the fp32 rotary `inv_freq` buffer to bf16 for good, which
    changed every later encode, engine 1's included. `.data` keeps each parameter's identity
    (the LoRA backups are keyed by it), and bf16 values round-trip exactly."""
    import torch

    params = [(p, p.dtype) for p in module.parameters() if p.dtype != torch.float32]
    try:
        for p, _ in params:  # inside the try: a cast that fails (OOM) still restores the rest
            p.data = p.data.float()
        yield
    finally:
        for p, dtype in params:
            p.data = p.data.to(dtype)
        # The fp32 copy's 2.4 GB stays reserved otherwise, and sampling next to it on a 10 GB
        # card ran 15 % slower per step (phase 4).
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


def encode(pipe, text: str):
    """[1, max(512, m), 1024] conditioning for `text`, in the transformer's dtype."""
    import torch

    t = tokenize(pipe.tokenizer, pipe.t5_tokenizer, text)
    device = pipe._execution_device
    with torch.no_grad(), fp32(pipe.text_encoder):
        hidden = pipe.text_encoder(input_ids=torch.tensor([t.qwen], device=device)).last_hidden_state
    with torch.no_grad():
        cond = condition(
            pipe.text_conditioner,
            hidden.to(pipe.text_conditioner.dtype),
            torch.tensor([t.t5], device=device),
            torch.tensor([t.weights], device=device),
        )
    return cond.to(pipe.transformer.dtype)

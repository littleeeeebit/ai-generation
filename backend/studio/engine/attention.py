"""Attention backend selection: SageAttention 2 when its kernel runs on this driver, native otherwise."""

import logging

log = logging.getLogger(__name__)

active: str | None = None  # reported by GET /health; None until a model is loaded


def select(transformer, *keep_native) -> str:
    """Sage on `transformer` only. set_attention_backend also flips diffusers' global default, so
    every other model that runs attention (e.g. one passing attn_mask, which sage rejects) is pinned
    back to native afterwards; the transformer's processors keep their own setting."""
    global active
    try:
        import torch
        from sageattention import sageattn

        q = torch.randn(1, 2, 128, 64, device="cuda", dtype=torch.bfloat16)
        sageattn(q, q, q)  # the wheel can import fine and still fail at kernel launch
        transformer.set_attention_backend("sage")
        for model in keep_native:
            model.set_attention_backend("native")
        active = "sage"
    except Exception as e:  # noqa: BLE001 - any failure means "use native"
        log.warning("SageAttention unavailable, using native attention: %r", e)
        transformer.reset_attention_backend()
        active = "native"
    log.info("attention backend: %s", active)
    return active

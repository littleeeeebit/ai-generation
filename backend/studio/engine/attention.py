"""Attention backend selection: SageAttention 2 when its kernel runs on this driver, native otherwise."""

import logging

log = logging.getLogger(__name__)

active: str | None = None  # reported by GET /health; None until a model is loaded


def select(transformer, *keep_native, sage: bool = True) -> str:
    """Sage on `transformer` only. Order matters: set_attention_backend sets the model's processors
    *and* diffusers' global default. The Cosmos transformer's processors ignore their own setting
    and follow the global default, while the Anima text conditioner (which passes attn_mask, which
    sage rejects) honours its own. So the others are pinned to native first and the transformer is
    set last, leaving the global default on sage."""
    global active
    if not sage:
        transformer.reset_attention_backend()
        active = "native"
        log.info("attention backend: native (STUDIO_SAGE=0)")
        return active
    try:
        import torch
        from sageattention import sageattn

        q = torch.randn(1, 2, 128, 64, device="cuda", dtype=torch.bfloat16)
        sageattn(q, q, q)  # the wheel can import fine and still fail at kernel launch
        for model in keep_native:
            model.set_attention_backend("native")
        transformer.set_attention_backend("sage")
        active = "sage"
    except Exception as e:  # noqa: BLE001 - any failure means "use native"
        log.warning("SageAttention unavailable, using native attention: %r", e)
        transformer.reset_attention_backend()
        active = "native"
    log.info("attention backend: %s", active)
    return active

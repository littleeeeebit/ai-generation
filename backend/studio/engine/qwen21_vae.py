"""Single-frame reference encoding for the pinned Qwen panorama graph."""

from functools import partial

import torch
from diffusers.models.autoencoders.autoencoder_kl_qwenimage21 import AutoencoderKLQwenImage21, QwenImage21RMS_norm


def normalize_reference_rows(normalize, values):
    # Channel normalization is pixel-local. Bound its FP32 temporaries on the full ERP.
    if values.numel() <= 96 * 256**2:
        return normalize(values)
    rows = max(1, min(64, (64 * 2880) // values.shape[-1]))
    result = torch.empty_like(values)
    for start in range(0, values.shape[-2], rows):
        band = slice(start, start + rows)
        result[..., band, :] = normalize(values[..., band, :])
    return result


class PanoramaVAE(AutoencoderKLQwenImage21):
    whole_reference = False

    def bound_reference_normalization(self):
        for layer in self.encoder.modules():
            if isinstance(layer, QwenImage21RMS_norm) and layer.channel_first:
                layer.forward = partial(normalize_reference_rows, layer.forward)

    def _encode(self, pixels):
        if self.whole_reference:
            # Independent tiles lose scene context in regions containing only the green key.
            # A single frame needs no temporal history for subsequent frames.
            if pixels.shape[2] != 1 or self.config.patch_size is not None:
                raise ValueError("Whole-frame reference encoding requires the pinned single-frame Qwen VAE")
            return self.quant_conv(self.encoder(pixels))
        return super()._encode(pixels)

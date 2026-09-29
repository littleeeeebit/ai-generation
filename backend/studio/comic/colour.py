"""Scene colour matching (phase 17): one panel's art moved toward its scene reference's colour
statistics in CIE LAB, on the CPU, one image at a time.

The conversion is OpenCV's float one: sRGB in 0–1 to LAB with L in 0–100 and a, b about ±127
(cv2.COLOR_RGB2Lab on float32, D65), and back with cv2.COLOR_Lab2RGB. Statistics are taken over
the opaque pixels whose luminance lies between the 2nd and 98th percentile, so a blown sky or a
black border does not steer the match; when fewer than MIN_SAMPLE pixels remain, all opaque pixels
are used. Every target below is the source's value moved toward the reference's by `strength`.

- L keeps its ends: the source's 2nd/98th percentiles map linearly onto the targets (the span's
  ratio clamped to SCALE), and a gamma on that range (clamped to SCALE) carries the median to its
  target. Version 1 shifted L by the mean difference, which lifted a dark panel's blacks to grey.
- a and b move as (x - mean_src) * scale + mean_ref, the scale each std ratio clamped to SCALE
  (EPS guards a flat source), blended at `strength`; then both are scaled about neutral so the mean
  chroma lands on its target. Version 1 left chroma to the blend, and halfway between opposite hues
  (blue hour toward sunset) is grey: the match came out below both panels' saturation.
- `gap` is the CIE76 distance between the two panels' mean colours (L included: a colour-only
  distance put afternoon and night 5 apart). Above GAP the panels differ by more than drift, in
  light or in content (a close-up against a wide shot), and the editor says so (service.colour_view
  judges it, so a new GAP applies to stored matches).

Alpha is kept as it was. Whole-image statistics: a dominant object's colour can carry over to
another composition, which the clipping and the blend limit; this is no relighting.
"""

import cv2
import numpy as np
from PIL import Image

VERSION = 2  # of the transform: a change here stales every match (service.colour_plan hashes it)
CLIP = 2.0  # percent of the luminance cut at each end before the statistics
MIN_SAMPLE = 1024  # retained pixels below this: the statistics take every opaque pixel
EPS = 1e-3  # the smallest std a scale divides by
SPAN = 1.0  # the smallest L range (black to white point) a mapping divides by
SCALE = (0.5, 2.0)  # every ratio: a, b std, the L span, the gamma, the chroma gain
STRENGTH = 0.5  # the default blend (models.SceneColour)
# Measured on 25 renders, 5 lightings × 3 shots of one classroom (docs/plans/comic/17-colour-match.md):
# same light gave a median of 6.4 and at most 11.8 but for a close-up against a wide shot (up to 32);
# different light a median of 43.2, from 12.0. At 15: 3 of 57 same-light pairs flagged, all close-up
# against wide; 5 of 243 different-light pairs missed, all neighbours (blue hour/night, afternoon/overcast).
GAP = 15.0


def _lab(im: Image.Image) -> tuple[np.ndarray, np.ndarray | None]:
    """The image as float32 LAB (h, w, 3) and its alpha (None when opaque)."""
    alpha = np.asarray(im.getchannel("A")) if "A" in im.getbands() else None
    rgb = np.asarray(im.convert("RGB"), np.float32) / 255
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2Lab), alpha


def _retained(lab: np.ndarray, alpha: np.ndarray | None) -> np.ndarray:
    """Which pixels (flat, h·w) the statistics take."""
    opaque = alpha.reshape(-1) > 0 if alpha is not None and (alpha > 0).any() else np.ones(lab.shape[0] * lab.shape[1], bool)
    L = lab.reshape(-1, 3)[:, 0]
    lo, hi = np.percentile(L[opaque], [CLIP, 100 - CLIP])
    kept = opaque & (L >= lo) & (L <= hi)
    return kept if kept.sum() >= MIN_SAMPLE else opaque


def stats(lab: np.ndarray, alpha: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, int]:
    """Each channel's mean and std over the retained pixels, and how many were retained."""
    kept = lab.reshape(-1, 3)[_retained(lab, alpha)]
    return kept.mean(0), kept.std(0), len(kept)


def levels(lab: np.ndarray, alpha: np.ndarray | None = None) -> np.ndarray:
    """L's black point, median and white point: the 2nd, 50th and 98th percentile of the opaque."""
    L = lab[..., 0] if alpha is None or not (alpha > 0).any() else lab[..., 0][alpha > 0]
    return np.percentile(L, [CLIP, 50, 100 - CLIP])


def chroma(lab: np.ndarray, kept: np.ndarray) -> float:
    return float(np.hypot(*lab.reshape(-1, 3)[kept, 1:].T).mean())


def match(source: Image.Image, reference: Image.Image, strength: float = STRENGTH) -> tuple[Image.Image, dict]:
    """The source moved toward the reference's statistics at `strength` (0: the source as it is),
    and the transform that did it (models.PanelColour.transform)."""
    lab, alpha = _lab(source)
    ref, ref_alpha = _lab(reference)
    kept, kept_ref = _retained(lab, alpha), _retained(ref, ref_alpha)
    m_src, s_src, n_src = stats(lab, alpha)
    m_ref, s_ref, n_ref = stats(ref, ref_alpha)
    lv_src, lv_ref = levels(lab, alpha), levels(ref, ref_alpha)
    c_src, c_ref = chroma(lab, kept), chroma(ref, kept_ref)
    lerp = lambda a, b: a + strength * (b - a)
    # L: the black point anchored, the span clamped, the median carried by a gamma
    lo, med, hi = lerp(lv_src, lv_ref)
    span = max(lv_src[2] - lv_src[0], SPAN)
    ratio = float(np.clip((hi - lo) / span, *SCALE))
    u_med = np.clip((lv_src[1] - lv_src[0]) / span, EPS, 1 - EPS)
    v_med = np.clip((med - lo) / (ratio * span), EPS, 1 - EPS)
    gamma = float(np.clip(np.log(v_med) / np.log(u_med), *SCALE))
    scale = np.clip(s_ref / np.maximum(s_src, EPS), *SCALE)[1:]
    gap = float(np.linalg.norm(m_ref - m_src))
    transform = {
        "mean_src": m_src, "std_src": s_src, "mean_ref": m_ref, "std_ref": s_ref, "scale": scale,
        "levels_src": lv_src, "levels_ref": lv_ref,
    }  # fmt: skip
    transform = {k: [round(float(x), 4) for x in v] for k, v in transform.items()}
    transform |= {"span": round(ratio, 4), "gamma": round(gamma, 4), "chroma_src": round(c_src, 4),
                  "chroma_ref": round(c_ref, 4), "gap": round(gap, 2),
                  "blend": strength, "version": VERSION, "sample_src": n_src, "sample_ref": n_ref}  # fmt: skip
    if strength == 0:
        return source.copy(), transform | {"chroma_gain": 1.0}
    out = lab.copy()
    u = (lab[..., 0] - lv_src[0]) / span
    inside = np.clip(u, 0, 1)
    out[..., 0] = np.clip(lo + (inside**gamma + u - inside) * ratio * span, 0, 100)  # the tails stay linear
    moved = (lab[..., 1:] - m_src[1:]) * scale + m_ref[1:]
    out[..., 1:] = lab[..., 1:] + strength * (moved - lab[..., 1:])
    gain = float(np.clip(lerp(c_src, c_ref) / max(chroma(out, kept), EPS), *SCALE))
    out[..., 1:] = np.clip(out[..., 1:] * gain, -127, 127)
    transform["chroma_gain"] = round(gain, 4)
    rgb = np.clip(cv2.cvtColor(out.astype(np.float32), cv2.COLOR_Lab2RGB), 0, 1)
    image = Image.fromarray(np.round(rgb * 255).astype(np.uint8), "RGB")
    if alpha is not None:
        image.putalpha(Image.fromarray(alpha))
    return image, transform

"""Change-mask blending.

Any restoration pass -- classical filters or a VAE round trip -- perturbs every pixel a
little, including regions that had no artifacts. Blending the result back into the
original by a smoothed map of *how much* each region changed keeps small, diffuse
changes (VAE reconstruction error, filter leakage) out of the output while keeping the
large, localised corrections that are the actual cleanup.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage


def change_mask(src: np.ndarray, out: np.ndarray, lo: float, hi: float,
                sigma: float = 2.0) -> np.ndarray:
    """[H, W] weights in [0, 1]: 0 where |out - src| (smoothed) < lo, 1 where > hi."""
    d = np.abs(out - src).mean(-1) if src.ndim == 3 else np.abs(out - src)
    d = ndimage.gaussian_filter(d, sigma, mode="reflect")
    t = np.clip((d - lo) / max(hi - lo, 1e-8), 0, 1)
    return t * t * (3 - 2 * t)          # smoothstep


def change_mask_blend(src: np.ndarray, out: np.ndarray, lo: float, hi: float,
                      sigma: float = 2.0) -> np.ndarray:
    m = change_mask(src, out, lo, hi, sigma)
    if src.ndim == 3:
        m = m[..., None]
    return src + m * (out - src)

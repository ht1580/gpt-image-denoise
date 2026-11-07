"""Synthetic GPT-Image-like degradations.

Used for (a) benchmarking against a known clean image and (b) generating training pairs
for the latent model. The degradations approximate what users report -- grain,
scale-like quasi-periodic texture concentrated in flat areas, isolated bright specks and
over-sharpening halos -- but they are a model of the artifacts, not the real thing. Real
(GPT output, clean reference) pairs should replace or supplement them when available.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from .imageio import luma


@dataclass
class Degradation:
    grain_sigma: float = 0.02        # std of grain in intensity units
    grain_corr: float = 0.7          # spatial correlation (Gaussian sigma, px)
    scale_amp: float = 0.03          # amplitude of the scale-like pattern
    scale_period: float = 7.0        # px
    scale_coverage: float = 0.6      # fraction of the image the pattern occupies
    flat_bias: float = 1.0           # >0 concentrates grain/pattern in flat regions
    speck_density: float = 150e-6    # specks per pixel
    speck_amp: float = 0.35
    sharpen_amount: float = 0.8      # unsharp-mask amount (0 = off)
    sharpen_radius: float = 1.2


def smooth_noise(shape, sigma, rng) -> np.ndarray:
    n = ndimage.gaussian_filter(rng.standard_normal(shape).astype(np.float32), sigma)
    return n / (n.std() + 1e-8)


def scale_pattern(H, W, period, rng) -> np.ndarray:
    """Quasi-periodic 'fish scale' texture: three waves at 120 deg (a hexagonal lattice),
    rectified so it forms rounded cells, with orientation and period drifting slowly."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    theta = rng.uniform(0, np.pi) + 0.4 * smooth_noise((H, W), max(H, W) / 6, rng)
    per = period * (1 + 0.1 * smooth_noise((H, W), max(H, W) / 6, rng))
    k = 2 * np.pi / per
    acc = np.zeros((H, W), np.float32)
    for i in range(3):
        a = theta + i * 2 * np.pi / 3
        acc += np.cos(k * (xx * np.cos(a) + yy * np.sin(a)))
    p = np.abs(acc) - np.abs(acc).mean()
    return p / (p.std() + 1e-8)


def flatness(img: np.ndarray) -> np.ndarray:
    g = ndimage.gaussian_gradient_magnitude(luma(img), 1.5)
    return np.exp(-g / 0.03)


def degrade(img: np.ndarray, d: Degradation | None = None, seed: int | None = 0) -> np.ndarray:
    d = d or Degradation()
    rng = np.random.default_rng(seed)
    H, W = img.shape[:2]
    out = img.astype(np.float32).copy()

    if d.sharpen_amount > 0:
        blur = ndimage.gaussian_filter(out, (d.sharpen_radius, d.sharpen_radius, 0))
        out = out + d.sharpen_amount * (out - blur)

    w = 1.0 + d.flat_bias * (flatness(img) - 0.5) * 2
    w = np.clip(w, 0.2, None)

    if d.scale_amp > 0:
        region = smooth_noise((H, W), max(H, W) / 8, rng)
        thr = np.quantile(region, 1 - d.scale_coverage)
        region = np.clip((region - thr) / 0.5, 0, 1)
        out += (d.scale_amp * scale_pattern(H, W, d.scale_period, rng) * region * w)[..., None]

    if d.grain_sigma > 0:
        g = smooth_noise((H, W), d.grain_corr, rng) * d.grain_sigma * w
        cg = np.stack([smooth_noise((H, W), d.grain_corr, rng) for _ in range(3)], -1)
        out += g[..., None] + 0.3 * d.grain_sigma * cg

    n = rng.poisson(d.speck_density * H * W)
    if n:
        ys, xs = rng.integers(0, H, n), rng.integers(0, W, n)
        out[ys, xs] += d.speck_amp * rng.uniform(0.6, 1.0, (n, 1))

    return np.clip(out, 0, 1).astype(np.float32)


def random_degradation(rng: np.random.Generator) -> Degradation:
    """Randomised degradation for training-data generation."""
    return Degradation(
        grain_sigma=rng.uniform(0.0, 0.04),
        grain_corr=rng.uniform(0.4, 1.2),
        scale_amp=rng.uniform(0.0, 0.05) * (rng.random() < 0.7),
        scale_period=rng.uniform(4, 14),
        scale_coverage=rng.uniform(0.2, 0.9),
        flat_bias=rng.uniform(0.0, 1.5),
        speck_density=rng.uniform(0, 400e-6),
        speck_amp=rng.uniform(0.15, 0.6),
        sharpen_amount=rng.uniform(0.0, 1.5),
        sharpen_radius=rng.uniform(0.7, 2.0),
    )

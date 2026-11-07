"""Training-free cleanup of GPT Image artifacts (CPU only, numpy/scipy).

Four stages, each targeting one artifact class that users report:
  1. specks   -- isolated bright/dark pixels: robust outlier detection + median inpaint
  2. halos    -- over-sharpening overshoot: clamp to the local range of a blurred image,
                 only near edges
  3. spectral -- tiled STFT: suppress weak narrow spectral peaks (scale-like patterns)
                 and Wiener-shrink grain against a noise spectrum learned from flat tiles
  4. blend    -- optional change-mask blend so untouched regions stay pixel-exact

All strengths are in [0, 1+]; `Params.from_strength(s)` scales every stage together and
`auto_params(img)` picks per-stage strengths from no-reference measurements.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
from scipy import ndimage

from . import spectral
from .blend import change_mask_blend
from .imageio import luma, rgb_to_ycc, ycc_to_rgb


# ----------------------------------------------------------------------------- stages
def robust_sigma(r: np.ndarray) -> float:
    return float(1.4826 * np.median(np.abs(r - np.median(r))) + 1e-6)


def speck_mask(img: np.ndarray, k: float = 8.0, min_abs: float = 0.1,
               ring_ratio: float = 2.0, max_area: int = 4) -> np.ndarray:
    """Boolean [H, W] mask of small, isolated bright outliers in luminance.

    A pixel is a candidate if it exceeds its 5x5 median by more than `k` times the
    *local* residual scale (mean |residual| over 9x9) and by at least `min_abs`, and if
    it is isolated: it must also stand above the brightest pixel of the surrounding ring
    (5x5 minus the central 3x3) by `1/ring_ratio` of that excess. The local scale keeps
    fine texture from being flagged; the ring test rejects thin lines and highlights that
    continue past the speck. Only bright specks are detected: that is what users report.
    """
    Y = luma(img)
    r = Y - ndimage.median_filter(Y, size=5, mode="reflect")
    local = 1.25 * ndimage.uniform_filter(np.abs(r), size=9, mode="reflect") + 1e-3
    cand = r > np.maximum(k * local, min_abs)
    ring = np.ones((5, 5), bool)
    ring[1:4, 1:4] = False
    cand &= (Y - ndimage.maximum_filter(Y, footprint=ring, mode="reflect")) > r / ring_ratio
    lab, n = ndimage.label(cand)
    if n == 0:
        return cand
    sizes = np.bincount(lab.ravel())
    keep = sizes <= max_area
    keep[0] = False
    return keep[lab]


def remove_specks(img: np.ndarray, strength: float = 1.0, **kw) -> tuple[np.ndarray, np.ndarray]:
    if strength <= 0:
        return img, np.zeros(img.shape[:2], bool)
    m = speck_mask(img, **kw)
    if not m.any():
        return img, m
    # median of the 5x5 neighbourhood, computed only at the (few) flagged pixels
    ys, xs = np.nonzero(m)
    pad = np.pad(img, ((2, 2), (2, 2), (0, 0)), mode="reflect")
    dy, dx = np.mgrid[0:5, 0:5]
    med = np.median(pad[ys[:, None, None] + dy, xs[:, None, None] + dx], axis=(1, 2))
    out = img.copy()
    out[ys, xs] += np.clip(strength, 0, 1) * (med - img[ys, xs])
    return out, m


def edge_weight(Y: np.ndarray, sigma: float = 1.0, lo: float = 0.02, hi: float = 0.08) -> np.ndarray:
    g = ndimage.gaussian_gradient_magnitude(Y, sigma)
    w = np.clip((g - lo) / (hi - lo), 0, 1)
    return ndimage.maximum_filter(w, size=5)


def _halo_bounds(Yb: np.ndarray, win: int, margin: float, rel: float):
    lo = ndimage.minimum_filter(Yb, size=win)
    hi = ndimage.maximum_filter(Yb, size=win)
    m = margin + rel * (hi - lo)        # tolerance grows with local contrast
    return lo - m, hi + m


def reduce_halos(img: np.ndarray, strength: float = 1.0, sigma: float = 1.2,
                 win: int = 5, margin: float = 0.005, rel: float = 0.1) -> np.ndarray:
    """Clamp luminance overshoot next to edges.

    Sharpening pushes pixels beside an edge beyond both of its sides. Clamping Y to the
    local [min, max] of a slightly blurred copy removes that overshoot while keeping the
    edge step itself. Applied only where there is an edge, so flat-region texture and
    fine detail away from edges are not clipped.
    """
    if strength <= 0:
        return img
    ycc = rgb_to_ycc(img)
    Y = ycc[..., 0]
    Yb = ndimage.gaussian_filter(Y, sigma, mode="reflect")
    lo, hi = _halo_bounds(Yb, win, margin, rel)
    Yc = np.clip(Y, lo, hi)
    w = np.clip(strength, 0, 1) * edge_weight(Yb)
    ycc[..., 0] = Y + w * (Yc - Y)
    return ycc_to_rgb(ycc)


def overshoot_score(img: np.ndarray, sigma: float = 1.2, win: int = 5,
                    margin: float = 0.005, rel: float = 0.1) -> float:
    """Mean luminance overshoot (intensity units) over edge pixels."""
    Y = luma(img)
    Yb = ndimage.gaussian_filter(Y, sigma, mode="reflect")
    lo, hi = _halo_bounds(Yb, win, margin, rel)
    over = np.abs(Y - np.clip(Y, lo, hi))
    w = edge_weight(Yb)
    return float((over * w).sum() / (w.sum() + 1e-6))


def noise_sigma(img: np.ndarray) -> float:
    """Immerkaer's fast noise estimate on luminance (std of additive white-ish noise)."""
    Y = luma(img).astype(np.float64)
    k = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.float64)
    c = ndimage.convolve(Y, k, mode="reflect")[1:-1, 1:-1]
    H, W = Y.shape
    return float(np.sqrt(np.pi / 2) * np.abs(c).sum() / (6 * (W - 2) * (H - 2)))


# ---------------------------------------------------------------------------- pipeline
@dataclass
class Params:
    specks: float = 1.0
    halos: float = 0.5
    # Two luma passes with different tile sizes: large tiles resolve narrow pattern peaks,
    # small tiles keep the grain model local (a 64px noise model leaks real content).
    peaks: spectral.SpectralParams = field(
        default_factory=lambda: spectral.SpectralParams(tile=64, wiener=0.0, peaks=1.0))
    grain: spectral.SpectralParams = field(
        default_factory=lambda: spectral.SpectralParams(tile=32, wiener=1.0, peaks=0.0))
    chroma: spectral.SpectralParams = field(
        default_factory=lambda: spectral.SpectralParams(tile=32, wiener=1.5, peaks=0.0,
                                                        gain_floor=0.1))
    blend: bool = True             # keep untouched regions pixel-exact
    blend_lo: float = 0.002        # |change| below this is discarded ...
    blend_hi: float = 0.01         # ... above this is kept in full

    @classmethod
    def from_strength(cls, s: float) -> "Params":
        """One knob for all stages. 0 = no-op, 1 = default, >1 = more aggressive."""
        p = cls()
        return replace(
            p,
            specks=min(1.0, s),
            halos=min(1.0, 0.5 * s),
            peaks=replace(p.peaks, peaks=p.peaks.peaks * s),
            grain=replace(p.grain, wiener=p.grain.wiener * s),
            chroma=replace(p.chroma, wiener=p.chroma.wiener * s),
        )


def clean(img: np.ndarray, params: Params | None = None) -> np.ndarray:
    p = params or Params()
    out, _ = remove_specks(img, p.specks)
    out = reduce_halos(out, p.halos)
    ycc = rgb_to_ycc(out)
    ycc[..., 0] = spectral.process(ycc[..., 0], p.peaks)
    ycc[..., 0] = spectral.process(ycc[..., 0], p.grain)
    if p.chroma.wiener > 0 or p.chroma.peaks > 0:
        for c in (1, 2):
            ycc[..., c] = spectral.process(ycc[..., c], p.chroma)
    out = np.clip(ycc_to_rgb(ycc), 0, 1)
    if p.blend:
        out = change_mask_blend(img, out, p.blend_lo, p.blend_hi)
    return out.astype(np.float32)


# ------------------------------------------------------------------- analysis & auto
def analyze(img: np.ndarray) -> dict:
    """No-reference artifact measurements."""
    Y = luma(img)
    m = speck_mask(img)
    return {
        "noise_sigma": noise_sigma(img),
        "periodicity": spectral.periodicity_score(Y),
        "specks_per_mp": float(m.sum() / (img.shape[0] * img.shape[1]) * 1e6),
        "overshoot": overshoot_score(img),
    }


def _ramp(x: float, lo: float, hi: float) -> float:
    return float(np.clip((x - lo) / (hi - lo), 0, 1))


# Heuristic thresholds, set from synthetic degradations of skimage test images (see
# benchmarks/), not from real GPT Image output -- re-tune once real samples exist.
AUTO_RANGES = {
    "noise_sigma": (0.008, 0.025),
    "overshoot": (0.006, 0.025),
}


def auto_params(img: np.ndarray, scale: float = 1.0) -> tuple[Params, dict]:
    """Choose per-stage strengths from `analyze(img)`; returns (params, report).

    Only grain and halo strength are adapted. The speck, peak and grain stages are built
    to be near no-ops on clean content (they gate themselves), so they always run; the
    halo clamp does touch clean edges and is scaled by the measured overshoot. The speck
    count and periodicity score are reported but not used: on the test images they did
    not separate clean from degraded input reliably.
    """
    a = analyze(img)
    s = {k: _ramp(a[k], *AUTO_RANGES[k]) for k in AUTO_RANGES}
    p = Params()
    p = replace(
        p,
        specks=min(1.0, scale),
        halos=min(1.0, scale * 0.6 * s["overshoot"]),
        peaks=replace(p.peaks, peaks=scale * p.peaks.peaks),
        grain=replace(p.grain, wiener=scale * (0.5 + 0.7 * s["noise_sigma"])),
        chroma=replace(p.chroma, wiener=scale * (0.75 + 1.0 * s["noise_sigma"])),
    )
    return p, {"measurements": a, "strengths": s}

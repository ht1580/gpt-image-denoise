"""Tiled short-time Fourier processing of single-channel images.

GPT Image artifacts (grain, scale-like patterns) are local and quasi-periodic, so they are
handled per tile: overlapping windows (sqrt-Hann, 50% overlap) are analysed with an FFT,
their spectra are modified, and the tiles are overlap-added back. With a sqrt-Hann window
used for both analysis and synthesis at hop = tile/2 the windows sum to exactly 1, so an
unmodified spectrum reconstructs the input exactly.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy import ndimage


def _window(n: int) -> np.ndarray:
    w = np.sin(np.pi * np.arange(n) / n).astype(np.float32)   # periodic sqrt-Hann
    return np.outer(w, w)


def to_tiles(x: np.ndarray, tile: int):
    """Split [H, W] into windowed tiles [T, tile, tile]; returns (tiles, layout)."""
    H, W = x.shape
    hop = tile // 2
    ph = (-(H + 2 * hop - tile)) % hop
    pw = (-(W + 2 * hop - tile)) % hop
    xp = np.pad(x, ((hop, hop + ph), (hop, hop + pw)), mode="reflect")
    v = sliding_window_view(xp, (tile, tile))[::hop, ::hop]
    ny, nx = v.shape[:2]
    tiles = v.reshape(ny * nx, tile, tile) * _window(tile)
    return tiles, (H, W, xp.shape, ny, nx, tile)


def analyze_tiles(x: np.ndarray, tile: int):
    """Windowed spectra of mean-removed tiles.

    The (window-weighted) tile mean is removed *before* windowing: subtracting it after
    would leave `mean * (w - mean(w))`, i.e. the window's own spectrum, in the low bins.
    Returns (F, mu, layout) with tiles = (x - mu) * w and F = rfft2(tiles).
    """
    tiles, layout = to_tiles(x.astype(np.float32), tile)
    w = _window(tile)
    mu = tiles.sum(axis=(1, 2), keepdims=True) / w.sum()
    return np.fft.rfft2(tiles - mu * w), mu, layout


def from_tiles(tiles: np.ndarray, layout) -> np.ndarray:
    H, W, shape, ny, nx, tile = layout
    hop = tile // 2
    out = np.zeros(shape, np.float32)
    tiles = (tiles * _window(tile)).reshape(ny, nx, tile, tile)
    for i in range(ny):
        for j in range(nx):
            out[i * hop:i * hop + tile, j * hop:j * hop + tile] += tiles[i, j]
    return out[hop:hop + H, hop:hop + W]


def radial_freq(tile: int) -> np.ndarray:
    """|f| in cycles/pixel for an rfft2 layout of a tile x tile block."""
    fy = np.fft.fftfreq(tile)[:, None]
    fx = np.fft.rfftfreq(tile)[None, :]
    return np.sqrt(fy ** 2 + fx ** 2).astype(np.float32)


@dataclass
class SpectralParams:
    tile: int = 64
    # Wiener shrinkage of grain, against a noise spectrum learned from the flattest tiles.
    wiener: float = 1.0            # 0 disables; >1 over-subtracts
    gain_floor: float = 0.25       # minimum per-bin gain; avoids "musical" noise
    flat_quantile: float = 0.05    # tiles below this activity quantile define the noise PSD
    # Suppression of narrow spectral peaks (periodic / scale-like patterns).
    peaks: float = 1.0             # 0 disables; 1 pulls peaks fully down to their background
    peak_ratio: float = 3.0        # a bin is a peak if |F| exceeds background by this factor
    peak_max_amp: float = 0.05     # only peaks weaker than this (in [0,1] intensity) are
                                   # touched: genuine textures are usually high-contrast
    # Peak suppression is gated to tiles whose low-frequency *content* is weak: that is
    # where GPT patterns are visible, and where natural spectra are not spiky.
    gate_lo: float = 0.015         # low-band content RMS below which the gate is fully open
    gate_hi: float = 0.04          # ... and above which it is closed
    f_min: float = 0.05            # leave frequencies below this (cycles/px) alone


def noise_psd(F2: np.ndarray, rf: np.ndarray, p: SpectralParams) -> np.ndarray:
    """Noise power spectrum estimated from the least-active tiles.

    GPT Image grain and scale patterns are most visible -- and least masked by real
    content -- in flat regions, so their average spectrum is a usable noise model. It
    captures correlated (coloured) grain, not just white noise.
    """
    hf = rf >= p.f_min
    activity = F2[:, hf].mean(1)
    k = max(1, int(len(activity) * p.flat_quantile))
    idx = np.argpartition(activity, k - 1)[:k]
    psd = np.where(hf, np.median(F2[idx], axis=0), 0.0)
    psd = ndimage.uniform_filter(psd, size=3, mode="nearest")
    return np.where(hf, psd, 0.0).astype(np.float32)


def tile_gate(F: np.ndarray, rf: np.ndarray, p: SpectralParams) -> np.ndarray:
    """[T, 1, 1] weight in [0, 1]: 1 for tiles with little low-frequency content."""
    norm = _window(p.tile).sum()
    band = (rf > 0) & (rf < p.f_min)
    # Parseval (rfft2 counts most bins once, so x2): RMS of the band-limited content
    rms = np.sqrt(2 * (np.abs(F[:, band]) ** 2).sum(1)) / norm
    g = np.clip((p.gate_hi - rms) / (p.gate_hi - p.gate_lo), 0, 1)
    return g[:, None, None].astype(np.float32)


def peak_gain(F: np.ndarray, rf: np.ndarray, p: SpectralParams, gate: bool = True) -> np.ndarray:
    """Per-bin gain that pulls weak, narrow spectral peaks down to the local background.

    The background is the 9x9 mean of the log-magnitude spectrum (a single peak raises it
    by only 1/81 of its excess). With `gate`, only tiles whose gate is open are analysed.
    """
    gain = np.ones(F.shape, np.float32)
    g_tile = tile_gate(F, rf, p)[:, 0, 0] if gate else np.ones(len(F), np.float32)
    act = np.nonzero(g_tile > 0)[0]
    if len(act) == 0:
        return gain
    Fa = F[act]
    mag = np.abs(Fa) + 1e-8
    logm = np.log(mag)
    excess = logm - ndimage.uniform_filter(logm, size=(1, 9, 9), mode="nearest")
    # amplitude of the sinusoid a bin represents, in image-intensity units
    amp = mag / (_window(p.tile).sum() / 2.0)
    local_max = mag >= ndimage.maximum_filter(mag, size=(1, 3, 3), mode="nearest")
    is_peak = ((excess > np.log(p.peak_ratio)) & local_max
               & (rf[None] >= p.f_min) & (amp < p.peak_max_amp))
    # grow peaks by one bin: windowing spreads a sinusoid over neighbouring bins
    is_peak = ndimage.binary_dilation(is_peak, structure=np.ones((1, 3, 3), bool))
    strength = (p.peaks * g_tile[act])[:, None, None]
    g = np.exp(-np.clip(excess, 0, None) * strength)
    gain[act] = np.where(is_peak, g, 1.0)
    return gain


def process(x: np.ndarray, p: SpectralParams, psd: np.ndarray | None = None) -> np.ndarray:
    """Denoise one channel. `psd` can be supplied (e.g. shared across channels)."""
    if p.wiener <= 0 and p.peaks <= 0:
        return x
    F, mu, layout = analyze_tiles(x, p.tile)
    rf = radial_freq(p.tile)
    gain = np.ones(F.shape, np.float32)
    if p.peaks > 0:
        gain *= peak_gain(F, rf, p)
    if p.wiener > 0:
        F2 = np.abs(F * gain) ** 2
        N = psd if psd is not None else noise_psd(F2, rf, p)
        g = 1.0 - p.wiener * N[None] / (F2 + 1e-12)
        gain *= np.clip(g, p.gain_floor, 1.0)
    out = np.fft.irfft2(F * gain, s=(p.tile, p.tile)).astype(np.float32) + mu * _window(p.tile)
    return from_tiles(out, layout)


def periodicity_score(x: np.ndarray, p: SpectralParams | None = None) -> float:
    """Share of high-frequency energy sitting in weak narrow peaks, over low-content tiles
    (0 = none). A no-reference indicator of scale-like / periodic artifacts."""
    p = p or SpectralParams(tile=64)
    F, _, _ = analyze_tiles(x, p.tile)
    rf = radial_freq(p.tile)
    g = peak_gain(F, rf, SpectralParams(**{**p.__dict__, "peaks": 50.0}), gate=False)
    w = tile_gate(F, rf, p)[:, 0, 0]
    hf = rf[None] >= p.f_min
    e = np.abs(F) ** 2
    frac = (e * (g < 0.5) * hf).sum((1, 2)) / ((e * hf).sum((1, 2)) + 1e-12)
    return float((frac * w).sum() / (w.sum() + 1e-6))

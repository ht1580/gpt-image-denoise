import numpy as np
import pytest

from gpt_denoise import blend, classical, spectral, synth

skimage = pytest.importorskip("skimage")
from skimage import data  # noqa: E402


def psnr(a, b):
    return float(10 * np.log10(1.0 / np.mean((a - b) ** 2)))


@pytest.fixture(scope="module")
def img():
    return data.astronaut()[100:356, 100:420].astype(np.float32) / 255   # 256x320


@pytest.mark.parametrize("shape", [(97, 131), (64, 64), (200, 333)])
@pytest.mark.parametrize("tile", [32, 64])
def test_tiles_round_trip_exact(shape, tile):
    x = np.random.default_rng(0).random(shape).astype(np.float32)
    F, mu, layout = spectral.analyze_tiles(x, tile)
    t = np.fft.irfft2(F, s=(tile, tile)) + mu * spectral._window(tile)
    assert np.abs(spectral.from_tiles(t, layout) - x).max() < 1e-5


def test_spectral_noop_when_disabled(img):
    y = img[..., 0]
    assert spectral.process(y, spectral.SpectralParams(wiener=0, peaks=0)) is y


def test_mean_is_removed_before_windowing():
    # A constant tile must have no energy outside DC; subtracting the mean after
    # windowing would leak the window's own spectrum into the low bins.
    F, _, _ = spectral.analyze_tiles(np.full((96, 96), 0.7, np.float32), 32)
    assert np.abs(F).max() < 1e-3


def test_clean_image_nearly_untouched(img):
    assert psnr(img, classical.clean(img)) > 40


def test_improves_mixed_degradation(img):
    deg = synth.degrade(img, seed=1)
    assert psnr(img, classical.clean(deg)) > psnr(img, deg) + 1.0


def test_auto_improves_mixed_degradation(img):
    deg = synth.degrade(img, seed=2)
    p, rep = classical.auto_params(deg)
    assert set(rep["measurements"]) == {"noise_sigma", "periodicity", "specks_per_mp", "overshoot"}
    assert psnr(img, classical.clean(deg, p)) > psnr(img, deg) + 1.0


def test_strength_zero_is_identity(img):
    out = classical.clean(img, classical.Params.from_strength(0.0))
    assert np.abs(out - img).max() < 1e-5


def test_speck_detection_finds_injected_specks():
    rng = np.random.default_rng(0)
    base = np.full((128, 128, 3), 0.4, np.float32) + 0.01 * rng.standard_normal((128, 128, 1))
    base = base.astype(np.float32)
    ys, xs = rng.integers(5, 123, 20), rng.integers(5, 123, 20)
    noisy = base.copy()
    noisy[ys, xs] += 0.4
    m = classical.speck_mask(noisy)
    assert m[ys, xs].mean() > 0.9
    assert m.sum() <= 25
    out, _ = classical.remove_specks(noisy)
    assert np.abs(out[ys, xs] - base[ys, xs]).max() < 0.05


def test_speck_detection_ignores_thin_lines():
    img = np.full((64, 64, 3), 0.3, np.float32)
    img[:, 32] = 0.9                        # a 1px line is not a speck
    assert classical.speck_mask(img).sum() == 0


def test_halo_reduction_reduces_overshoot():
    x = np.zeros((64, 64, 3), np.float32) + 0.2
    x[:, 32:] = 0.8
    sharp = synth.degrade(x, synth.Degradation(grain_sigma=0, scale_amp=0, speck_density=0,
                                                 sharpen_amount=1.5))
    assert classical.overshoot_score(classical.reduce_halos(sharp, 1.0)) < \
        0.5 * classical.overshoot_score(sharp)


def test_grain_reduction_measured(img):
    deg = synth.degrade(img, synth.Degradation(scale_amp=0, speck_density=0, sharpen_amount=0))
    assert classical.noise_sigma(classical.clean(deg)) < classical.noise_sigma(deg)


def test_blend_keeps_small_changes_out():
    src = np.zeros((32, 32, 3), np.float32)
    out = src + 0.001                       # diffuse, tiny change -> discarded
    out[10:20, 10:20] += 0.2                # localised, large change -> kept
    b = blend.change_mask_blend(src, out, 0.002, 0.01)
    assert np.abs(b[0:4, 0:4]).max() < 1e-6
    assert b[15, 15, 0] > 0.19

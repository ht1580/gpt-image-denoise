import argparse

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from gpt_denoise import imageio, synth  # noqa: E402
from gpt_denoise.latent.codec import PixelShuffleCodec  # noqa: E402
from gpt_denoise.latent.infer import Restorer  # noqa: E402
from gpt_denoise.latent.model import (LatentResidualNet, NetConfig, load_checkpoint,  # noqa: E402
                                      save_checkpoint)


def _img(h=70, w=90, seed=0):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w] / max(h, w)
    base = np.stack([yy, xx, 0.5 * (yy + xx)], -1)
    return np.clip(base + 0.02 * rng.standard_normal((h, w, 3)), 0, 1).astype(np.float32)


def test_pixel_codec_lossless():
    c = PixelShuffleCodec(4)
    x = torch.rand(1, 3, 32, 48)
    assert torch.equal(c.decode(c.encode(x)), x)


@pytest.mark.parametrize("depth", [1, 2, 3])
def test_untrained_net_is_noop(depth):
    net = LatentResidualNet(NetConfig(channels=48, width=16, depth=depth))
    z = torch.randn(2, 48, 16, 24)
    out = net(z)
    assert out.shape == z.shape and out.abs().max() == 0


def test_restorer_alpha0_and_padding_roundtrip():
    net = LatentResidualNet(NetConfig(channels=48, width=16, depth=2))
    r = Restorer(PixelShuffleCodec(4), net)
    img = _img()                                      # 70x90, not a multiple of 16
    prep = r.prepare(img)
    out = r.render(prep, 0.0, blend=False)
    assert out.shape == img.shape
    assert np.abs(out - img).max() < 1e-5


def test_checkpoint_roundtrip_weights_only(tmp_path):
    net = LatentResidualNet(NetConfig(channels=48, width=16, depth=2))
    torch.nn.init.normal_(net.out.weight, std=0.01)
    p = tmp_path / "w.pt"
    save_checkpoint(str(p), net, {"codec": "pixel:4"})
    net2, meta = load_checkpoint(str(p))           # uses weights_only=True
    z = torch.randn(1, 48, 8, 8)
    assert torch.allclose(net(z), net2(z)) and meta["codec"] == "pixel:4"


def test_blend_and_auto_alpha_run():
    net = LatentResidualNet(NetConfig(channels=48, width=16, depth=2))
    torch.nn.init.normal_(net.out.weight, std=0.01)
    r = Restorer(PixelShuffleCodec(4), net)
    prep = r.prepare(_img())
    out = r.render(prep, 0.5, blend=True)
    assert out.shape == prep.src.shape and np.isfinite(out).all()
    alpha, info = r.auto_alpha(prep, candidates=(0.5, 1.0))
    assert alpha in (0.0, 0.5, 1.0) and set(info["scores"]) == {0.5, 1.0}


def test_training_reduces_loss_and_cleans(tmp_path):
    from gpt_denoise.latent.train import add_args, train
    d = tmp_path / "clean"
    d.mkdir()
    for i in range(4):
        imageio.save(str(d / f"{i}.png"), _img(96, 96, seed=i))
    p = argparse.ArgumentParser()
    add_args(p)
    a = p.parse_args(["--clean", str(d), "--codec", "pixel:4", "--out", str(tmp_path / "run"),
                      "--steps", "120", "--batch", "4", "--crop", "64", "--lr", "2e-3",
                      "--warmup", "10", "--ema", "0.9", "--width", "16", "--workers", "0",
                      "--device", "cpu", "--log-every", "1000", "--save-every", "1000"])
    path = train(a)
    net, meta = load_checkpoint(path)
    assert meta["step"] == 120
    # the trained model should beat doing nothing on a fresh degraded image
    clean = _img(96, 96, seed=10)
    deg = synth.degrade(clean, synth.Degradation(scale_amp=0, speck_density=0,
                                                 sharpen_amount=0, grain_sigma=0.04))
    r = Restorer(PixelShuffleCodec(4), net)
    out = r.render(r.prepare(deg), 1.0, blend=False)
    assert np.mean((out - clean) ** 2) < np.mean((deg - clean) ** 2)

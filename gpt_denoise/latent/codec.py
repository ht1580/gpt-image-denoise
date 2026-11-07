"""Codecs map images in [-1, 1] ([B, 3, H, W]) to a latent grid and back.

`FluxVAECodec` is the real one (the FLUX.2 VAE, Apache-2.0, fetched from HuggingFace or a
local directory). `PixelShuffleCodec` is a lossless space-to-depth stand-in: it needs no
download, makes tests fast, and also lets the residual network run in pixel space.
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


class Codec(nn.Module):
    channels: int
    align: int          # H and W passed to encode() must be multiples of this

    def encode(self, x: torch.Tensor) -> torch.Tensor:
        raise NotImplementedError

    def decode(self, z: torch.Tensor) -> torch.Tensor:
        raise NotImplementedError


class PixelShuffleCodec(Codec):
    def __init__(self, factor: int = 4):
        super().__init__()
        self.factor = factor
        self.channels = 3 * factor * factor
        self.align = factor

    def encode(self, x):
        return F.pixel_unshuffle(x, self.factor)

    def decode(self, z):
        return F.pixel_shuffle(z, self.factor)


class FluxVAECodec(Codec):
    """FLUX.2 VAE: 8x spatial downsampling, 32 latent channels. Uses the posterior mode,
    so encoding is deterministic."""

    def __init__(self, vae_id: str = "black-forest-labs/FLUX.2-VAE", vae=None):
        super().__init__()
        if vae is None:
            from diffusers import AutoencoderKLFlux2
            vae = AutoencoderKLFlux2.from_pretrained(vae_id)
        self.vae = vae.eval().requires_grad_(False)
        self.channels = int(self.vae.config.latent_channels)
        self.align = 2 ** (len(self.vae.config.block_out_channels) - 1)

    def encode(self, x):
        return self.vae.encode(x).latent_dist.mode()

    def decode(self, z):
        return self.vae.decode(z).sample


def build_codec(name: str) -> Codec:
    """'pixel', 'pixel:<factor>', 'flux2', or a HuggingFace id / local path of a FLUX.2 VAE."""
    if name == "pixel" or name.startswith("pixel:"):
        return PixelShuffleCodec(int(name.split(":")[1]) if ":" in name else 4)
    if name == "flux2":
        return FluxVAECodec()
    return FluxVAECodec(name)

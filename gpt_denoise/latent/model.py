"""Residual correction network over a latent grid: z_clean ~= z + alpha * R(z)."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import torch
import torch.nn as nn
import torch.nn.functional as F


@dataclass
class NetConfig:
    channels: int = 32          # latent channels of the codec
    width: int = 64             # channels at full latent resolution
    depth: int = 2              # number of 2x downsamplings
    blocks: int = 1             # residual blocks per level


class ResBlock(nn.Module):
    def __init__(self, c_in: int, c_out: int):
        super().__init__()
        self.n1 = nn.GroupNorm(min(8, c_in), c_in)
        self.c1 = nn.Conv2d(c_in, c_out, 3, padding=1)
        self.n2 = nn.GroupNorm(min(8, c_out), c_out)
        self.c2 = nn.Conv2d(c_out, c_out, 3, padding=1)
        self.skip = nn.Identity() if c_in == c_out else nn.Conv2d(c_in, c_out, 1)

    def forward(self, x):
        h = self.c1(F.silu(self.n1(x)))
        h = self.c2(F.silu(self.n2(h)))
        return self.skip(x) + h


class LatentResidualNet(nn.Module):
    """Small UNet predicting a latent correction.

    The output convolution is zero-initialised, so an untrained network is an exact
    no-op (R(z) = 0): training starts from "change nothing" rather than from noise, and
    alpha = 0 and an untrained model agree.
    """

    def __init__(self, cfg: NetConfig | None = None):
        super().__init__()
        self.cfg = cfg = cfg or NetConfig()
        w = [cfg.width * 2 ** i for i in range(cfg.depth + 1)]
        self.inp = nn.Conv2d(cfg.channels, w[0], 3, padding=1)
        self.down = nn.ModuleList()
        for i in range(cfg.depth + 1):
            c_in = w[max(i - 1, 0)]
            self.down.append(nn.Sequential(*[ResBlock(c_in if j == 0 else w[i], w[i])
                                             for j in range(cfg.blocks)]))
        self.up = nn.ModuleList()
        for i in reversed(range(cfg.depth)):
            self.up.append(nn.Sequential(*[ResBlock(w[i + 1] + w[i] if j == 0 else w[i], w[i])
                                           for j in range(cfg.blocks)]))
        self.norm = nn.GroupNorm(min(8, w[0]), w[0])
        self.out = nn.Conv2d(w[0], cfg.channels, 3, padding=1)
        nn.init.zeros_(self.out.weight)
        nn.init.zeros_(self.out.bias)

    @property
    def align(self) -> int:
        return 2 ** self.cfg.depth

    def forward(self, z):
        h = self.inp(z)
        skips = []
        for i, blk in enumerate(self.down):
            if i:
                h = F.avg_pool2d(h, 2)
            h = blk(h)
            skips.append(h)
        skips.pop()
        for blk in self.up:
            h = F.interpolate(h, scale_factor=2, mode="nearest")
            h = blk(torch.cat([h, skips.pop()], 1))
        return self.out(F.silu(self.norm(h)))


# ------------------------------------------------------------------- checkpoints
def save_checkpoint(path: str, net: LatentResidualNet, meta: dict | None = None,
                    state_dict: dict | None = None) -> None:
    """Tensors + plain-Python metadata only, so loading works with weights_only=True."""
    torch.save({"state_dict": state_dict or net.state_dict(),
                "config": asdict(net.cfg), "meta": meta or {}}, path)


def load_checkpoint(path: str, map_location="cpu") -> tuple[LatentResidualNet, dict]:
    ck = torch.load(path, map_location=map_location, weights_only=True)
    net = LatentResidualNet(NetConfig(**ck["config"]))
    net.load_state_dict(ck["state_dict"])
    return net.eval(), ck.get("meta", {})

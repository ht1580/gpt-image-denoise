"""Inference: encode once, then render any strength cheaply; adaptive blend; auto alpha.

Compared with a plain `decode(z + alpha * R(z))` this adds two things:

* **Adaptive change-mask blend.** The VAE round trip alters every pixel slightly. The
  reconstruction error at alpha = 0 measures that floor for *this* image; changes at or
  below it are discarded and only clearly larger, localised corrections are kept, so
  regions without artifacts come back pixel-exact.
* **Automatic alpha.** Renders a few strengths, scores each with the no-reference
  artifact measures from `classical.analyze`, and returns the lowest strength that gets
  most of the achievable reduction ("prefer the lowest setting that looks right").
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import torch
import torch.nn.functional as F

from .. import classical
from ..blend import change_mask_blend
from .codec import Codec
from .model import LatentResidualNet


def artifact_score(img: np.ndarray) -> float:
    """Single no-reference artifact score (lower = cleaner), in intensity units."""
    a = classical.analyze(img)
    return a["noise_sigma"] + a["overshoot"]


@dataclass
class Prepared:
    src: np.ndarray            # [H, W, 3] float32 in [0, 1]
    z: torch.Tensor
    dz: torch.Tensor
    floor: float | None = None # VAE reconstruction-error level, for the blend


class Restorer:
    def __init__(self, codec: Codec, net: LatentResidualNet, device: str = "cpu",
                 dtype: torch.dtype | None = None):
        self.codec = codec.to(device).eval()
        self.net = net.to(device).eval()
        self.device = device
        self.dtype = dtype or (torch.bfloat16 if device.startswith("cuda") else torch.float32)
        self.align = codec.align * net.align

    def _autocast(self):
        return torch.autocast(device_type=self.device.split(":")[0], dtype=self.dtype,
                              enabled=self.dtype != torch.float32)

    @torch.no_grad()
    def prepare(self, img: np.ndarray) -> Prepared:
        """Encode and run R once; every later `render` only decodes."""
        H, W = img.shape[:2]
        x = torch.from_numpy(np.ascontiguousarray(img)).permute(2, 0, 1)[None].to(self.device)
        ph, pw = (-H) % self.align, (-W) % self.align
        if ph or pw:
            x = F.pad(x, (0, pw, 0, ph), mode="reflect")
        with self._autocast():
            z = self.codec.encode(x * 2 - 1)
            dz = self.net(z)
        return Prepared(img.astype(np.float32), z, dz)

    @torch.no_grad()
    def _decode(self, z: torch.Tensor, H: int, W: int) -> np.ndarray:
        with self._autocast():
            y = self.codec.decode(z)
        y = ((y.float().clamp(-1, 1) + 1) / 2)[0, :, :H, :W]
        return y.permute(1, 2, 0).cpu().numpy()

    def render(self, prep: Prepared, alpha: float, blend: bool = True) -> np.ndarray:
        H, W = prep.src.shape[:2]
        out = self._decode(prep.z + alpha * prep.dz, H, W)
        if blend and alpha != 0:
            if prep.floor is None:
                rec = self._decode(prep.z, H, W)
                d = np.abs(rec - prep.src).mean(-1)
                prep.floor = float(np.quantile(d, 0.9))
            lo = 1.5 * prep.floor
            out = change_mask_blend(prep.src, out, lo, 3 * lo + 1e-3)
        return out.astype(np.float32)

    def auto_alpha(self, prep: Prepared, candidates=(0.25, 0.5, 0.75, 1.0, 1.25),
                   frac: float = 0.8, blend: bool = True) -> tuple[float, dict]:
        """Lowest alpha whose artifact-score drop is >= `frac` of the best drop."""
        base = artifact_score(prep.src)
        scores = {a: artifact_score(self.render(prep, a, blend)) for a in candidates}
        best = min(scores.values())
        if best >= base:                      # nothing helps: leave the image alone
            return 0.0, {"base": base, "scores": scores}
        target = base - frac * (base - best)
        alpha = min(a for a, s in scores.items() if s <= target)
        return alpha, {"base": base, "scores": scores}

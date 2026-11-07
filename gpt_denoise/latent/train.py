"""Training for the latent residual network (the part the reference project does not publish).

Data, either or both:
  * paired:  --pairs DIR with DIR/noisy/<name> and DIR/clean/<name> (real GPT output and a
             clean reference -- the best signal, if you can build it)
  * synthetic: --clean DIR of clean images, degraded on the fly by `synth.random_degradation`

Objective (codec frozen):
  latent  L1( z_noisy + R(z_noisy),  z_clean )              always
  pixel   L1( decode(z_noisy + R(z_noisy)),  clean )        --pixel-weight > 0; costs a
                                                             decoder backward pass
Because alpha scales R linearly, training at alpha = 1 is enough: the residual learned
for alpha = 1 is what alpha < 1 / alpha > 1 interpolate / extrapolate.
"""
from __future__ import annotations

import argparse
import copy
import math
import os
import time

import numpy as np
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from .. import imageio, synth
from .codec import build_codec
from .model import LatentResidualNet, NetConfig, save_checkpoint


class PairDataset(Dataset):
    def __init__(self, pairs_dir: str | None, clean_dir: str | None, crop: int,
                 synth_repeats: int = 1):
        self.items: list[tuple[str, str | None]] = []
        if pairs_dir:
            for c in imageio.collect(os.path.join(pairs_dir, "clean")):
                n = os.path.join(pairs_dir, "noisy", os.path.basename(c))
                if os.path.exists(n):
                    self.items.append((c, n))
        if clean_dir:
            self.items += [(c, None) for c in imageio.collect(clean_dir, recursive=True)] * synth_repeats
        if not self.items:
            raise ValueError("no training images found")
        self.crop = crop

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        rng = np.random.default_rng()          # fresh crop/degradation every visit
        c_path, n_path = self.items[i]
        clean = imageio.load(c_path)
        noisy = imageio.load(n_path) if n_path else None
        H, W = clean.shape[:2]
        if min(H, W) < self.crop:
            s = self.crop / min(H, W)
            from PIL import Image
            size = (math.ceil(W * s), math.ceil(H * s))
            clean = np.asarray(Image.fromarray(imageio.to_u8(clean)).resize(size, Image.LANCZOS),
                               np.float32) / 255
            if noisy is not None:
                noisy = np.asarray(Image.fromarray(imageio.to_u8(noisy)).resize(size, Image.LANCZOS),
                                   np.float32) / 255
            H, W = clean.shape[:2]
        y, x = rng.integers(0, H - self.crop + 1), rng.integers(0, W - self.crop + 1)
        sl = (slice(y, y + self.crop), slice(x, x + self.crop))
        clean = clean[sl]
        noisy = noisy[sl] if noisy is not None else synth.degrade(
            clean, synth.random_degradation(rng), seed=int(rng.integers(2**31)))
        if rng.random() < 0.5:
            clean, noisy = clean[:, ::-1], noisy[:, ::-1]
        t = lambda a: torch.from_numpy(np.ascontiguousarray(a)).permute(2, 0, 1)
        return t(noisy), t(clean)


@torch.no_grad()
def ema_update(ema: torch.nn.Module, net: torch.nn.Module, decay: float):
    for pe, p in zip(ema.parameters(), net.parameters()):
        pe.lerp_(p, 1 - decay)
    for be, b in zip(ema.buffers(), net.buffers()):
        be.copy_(b)


def train(args) -> str:
    torch.manual_seed(args.seed)
    dev = args.device
    codec = build_codec(args.codec).to(dev).eval()
    net = LatentResidualNet(NetConfig(channels=codec.channels, width=args.width,
                                      depth=args.depth, blocks=args.blocks)).to(dev)
    ema = copy.deepcopy(net).eval().requires_grad_(False)
    align = codec.align * net.align
    crop = max(align, args.crop // align * align)
    ds = PairDataset(args.pairs, args.clean, crop, args.synth_repeats)
    dl = DataLoader(ds, batch_size=args.batch, shuffle=True, num_workers=args.workers,
                    drop_last=len(ds) >= args.batch, persistent_workers=args.workers > 0)
    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-4)
    args.warmup = min(args.warmup, args.steps // 5)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / max(1, args.warmup))
        * 0.5 * (1 + math.cos(math.pi * min(s, args.steps) / args.steps)))
    amp = dev.startswith("cuda")
    os.makedirs(args.out, exist_ok=True)
    meta = {"codec": args.codec, "data": {"pairs": args.pairs, "clean": args.clean},
            "steps": args.steps, "pixel_weight": args.pixel_weight}

    step, t0, hist = 0, time.time(), []
    while step < args.steps:
        for noisy, clean in dl:
            noisy, clean = noisy.to(dev) * 2 - 1, clean.to(dev) * 2 - 1
            with torch.no_grad(), torch.autocast(dev.split(":")[0], torch.bfloat16, enabled=amp):
                zn, zc = codec.encode(noisy).float(), codec.encode(clean).float()
            with torch.autocast(dev.split(":")[0], torch.bfloat16, enabled=amp):
                zr = zn + net(zn)
                loss = F.l1_loss(zr.float(), zc)
                if args.pixel_weight > 0:
                    loss = loss + args.pixel_weight * F.l1_loss(codec.decode(zr).float(), clean)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            sched.step()
            ema_update(ema, net, args.ema if step >= args.warmup else 0.0)
            hist.append(loss.item())
            step += 1
            if step % args.log_every == 0 or step == args.steps:
                print(f"step {step}/{args.steps} loss {np.mean(hist[-args.log_every:]):.5f} "
                      f"lr {sched.get_last_lr()[0]:.2e} {time.time() - t0:.0f}s", flush=True)
            if step % args.save_every == 0 or step == args.steps:
                save_checkpoint(os.path.join(args.out, "latent_residual.pt"), ema,
                                {**meta, "step": step, "loss": float(np.mean(hist[-50:]))})
            if step >= args.steps:
                break
    return os.path.join(args.out, "latent_residual.pt")


def add_args(p: argparse.ArgumentParser):
    p.add_argument("--pairs", help="dir with noisy/ and clean/ subdirs of matching filenames")
    p.add_argument("--clean", help="dir of clean images, degraded synthetically on the fly")
    p.add_argument("--synth-repeats", type=int, default=1, help="epochs-worth of synthetic samples per clean image")
    p.add_argument("--codec", default="flux2", help="flux2 | pixel[:factor] | HF id / local path")
    p.add_argument("--out", default="runs/latent")
    p.add_argument("--steps", type=int, default=20000)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--crop", type=int, default=256)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--warmup", type=int, default=500)
    p.add_argument("--ema", type=float, default=0.999)
    p.add_argument("--pixel-weight", type=float, default=0.0)
    p.add_argument("--width", type=int, default=64)
    p.add_argument("--depth", type=int, default=2)
    p.add_argument("--blocks", type=int, default=1)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--log-every", type=int, default=50)
    p.add_argument("--save-every", type=int, default=1000)

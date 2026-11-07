"""Command line: gpt-denoise {analyze,classical,latent,synth,train}."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

from . import classical, imageio, synth


def _out_path(src: str, out_dir: str, fmt: str) -> str:
    stem, ext = os.path.splitext(os.path.basename(src))
    return os.path.join(out_dir, stem + (ext if fmt == "keep" else "." + fmt))


def _save(dst, src_img, out_img, side_by_side):
    if side_by_side:
        gap = np.ones((out_img.shape[0], 6, 3), np.float32)
        out_img = np.concatenate([src_img, gap, out_img], 1)
    imageio.save(dst, out_img)


def cmd_analyze(a):
    for f in imageio.collect(a.input, a.recursive):
        img = imageio.load(f)
        _, rep = classical.auto_params(img)
        print(json.dumps({"file": f, **rep}, indent=None if a.compact else 2))


def cmd_classical(a):
    files = imageio.collect(a.input, a.recursive)
    if not files:
        sys.exit(f"no images in {a.input}")
    os.makedirs(a.output, exist_ok=True)
    for f in files:
        t0 = time.time()
        img = imageio.load(f)
        if a.strength == "auto":
            p, rep = classical.auto_params(img)
            note = " ".join(f"{k}={v:.2f}" for k, v in rep["strengths"].items())
        else:
            p, note = classical.Params.from_strength(float(a.strength)), f"strength={a.strength}"
        p.blend = not a.no_blend
        out = classical.clean(img, p)
        _save(_out_path(f, a.output, a.format), img, out, a.side_by_side)
        print(f"{os.path.basename(f)}  {time.time() - t0:.2f}s  {note}", flush=True)


def cmd_latent(a):
    import torch
    from .latent.codec import build_codec
    from .latent.infer import Restorer
    from .latent.model import load_checkpoint

    files = imageio.collect(a.input, a.recursive)
    if not files:
        sys.exit(f"no images in {a.input}")
    os.makedirs(a.output, exist_ok=True)
    net, meta = load_checkpoint(a.weights)
    codec = build_codec(a.codec or meta.get("codec", "flux2"))
    r = Restorer(codec, net, a.device, torch.float32 if a.fp32 else None)
    for f in files:
        t0 = time.time()
        img = imageio.load(f)
        prep = r.prepare(img)
        if a.alpha == "auto":
            alpha, info = r.auto_alpha(prep, blend=not a.no_blend)
        else:
            alpha = float(a.alpha)
        out = r.render(prep, alpha, blend=not a.no_blend)
        _save(_out_path(f, a.output, a.format), img, out, a.side_by_side)
        print(f"{os.path.basename(f)}  alpha={alpha:.2f}  {time.time() - t0:.2f}s", flush=True)


def cmd_synth(a):
    files = imageio.collect(a.input, a.recursive)
    os.makedirs(a.output, exist_ok=True)
    rng = np.random.default_rng(a.seed)
    for f in files:
        d = synth.random_degradation(rng) if a.random else synth.Degradation()
        out = synth.degrade(imageio.load(f), d, seed=int(rng.integers(2**31)))
        imageio.save(_out_path(f, a.output, "png"), out)


def cmd_train(a):
    from .latent.train import train
    print("saved", train(a))


def main(argv=None):
    p = argparse.ArgumentParser(prog="gpt-denoise", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def io_args(s, out=True):
        s.add_argument("-i", "--input", required=True, help="image file or directory")
        if out:
            s.add_argument("-o", "--output", required=True, help="output directory")
            s.add_argument("--format", default="keep", choices=("keep", "png", "webp", "jpg"))
            s.add_argument("--side-by-side", action="store_true", help="write [input | output]")
        s.add_argument("-r", "--recursive", action="store_true")

    s = sub.add_parser("analyze", help="no-reference artifact measurements")
    io_args(s, out=False)
    s.add_argument("--compact", action="store_true")
    s.set_defaults(fn=cmd_analyze)

    s = sub.add_parser("classical", help="training-free cleanup (CPU)")
    io_args(s)
    s.add_argument("-s", "--strength", default="auto", help="'auto' or a number (1 = default)")
    s.add_argument("--no-blend", action="store_true", help="disable the change-mask blend")
    s.set_defaults(fn=cmd_classical)

    s = sub.add_parser("latent", help="learned latent-residual cleanup (needs torch + weights)")
    io_args(s)
    s.add_argument("-w", "--weights", required=True)
    s.add_argument("-a", "--alpha", default="auto", help="'auto' or a number (0.5 typical)")
    s.add_argument("--codec", help="override the codec stored in the checkpoint")
    s.add_argument("--device", default=None)
    s.add_argument("--fp32", action="store_true")
    s.add_argument("--no-blend", action="store_true")
    s.set_defaults(fn=cmd_latent)

    s = sub.add_parser("synth", help="apply synthetic GPT-like degradations")
    io_args(s)
    s.add_argument("--random", action="store_true", help="randomise degradation per image")
    s.add_argument("--seed", type=int, default=0)
    s.set_defaults(fn=cmd_synth)

    s = sub.add_parser("train", help="train the latent residual network (needs torch)")
    try:
        from .latent.train import add_args
        add_args(s)
        s.set_defaults(fn=cmd_train)
    except ImportError:                      # torch not installed: classical still works
        s.set_defaults(fn=lambda a: sys.exit("train needs: pip install 'gpt-image-denoise[latent]'"))

    a = p.parse_args(argv)
    if getattr(a, "device", "x") is None:
        import torch
        a.device = "cuda" if torch.cuda.is_available() else "cpu"
    a.fn(a)


if __name__ == "__main__":
    main()

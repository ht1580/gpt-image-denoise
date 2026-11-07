"""Image I/O and colour-space helpers. Images are float32 RGB arrays in [0, 1], shape [H, W, 3]."""
from __future__ import annotations

import os

import numpy as np
from PIL import Image

EXTS = (".png", ".webp", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff")

# BT.601 full-range RGB <-> YCbCr (chroma centred on 0).
_RGB2YCC = np.array([[0.299, 0.587, 0.114],
                     [-0.168736, -0.331264, 0.5],
                     [0.5, -0.418688, -0.081312]], np.float32)
_YCC2RGB = np.linalg.inv(_RGB2YCC).astype(np.float32)


def load(path: str) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"), np.float32) / 255.0


def save(path: str, img: np.ndarray, quality: int = 95) -> None:
    arr = (np.clip(img, 0, 1) * 255).round().astype(np.uint8)
    im = Image.fromarray(arr)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".jpg", ".jpeg", ".webp"):
        im.save(path, quality=quality)
    else:
        im.save(path)


def to_u8(img: np.ndarray) -> np.ndarray:
    return (np.clip(img, 0, 1) * 255).round().astype(np.uint8)


def rgb_to_ycc(img: np.ndarray) -> np.ndarray:
    return img @ _RGB2YCC.T


def ycc_to_rgb(ycc: np.ndarray) -> np.ndarray:
    return ycc @ _YCC2RGB.T


def luma(img: np.ndarray) -> np.ndarray:
    return img @ _RGB2YCC[0]


def collect(path: str, recursive: bool = False) -> list[str]:
    if os.path.isfile(path):
        return [path]
    out = []
    for root, dirs, files in os.walk(path):
        out += [os.path.join(root, f) for f in files if os.path.splitext(f)[1].lower() in EXTS]
        if not recursive:
            break
    return sorted(out)

"""Smooth 2-D upscaling (bilinear, bicubic, Lanczos).

Uses OpenCV when it is installed; a NumPy implementation is the fallback.
"""

from __future__ import annotations

import numpy as np

_CV2_INTER = {
    "nearest": "INTER_NEAREST",
    "nn": "INTER_NEAREST",
    "bilinear": "INTER_LINEAR",
    "linear": "INTER_LINEAR",
    "bicubic": "INTER_CUBIC",
    "cubic": "INTER_CUBIC",
    "lanczos": "INTER_LANCZOS4",
    "lanczos3": "INTER_LANCZOS4",
}


def _cv2():
    try:
        import cv2
    except ImportError:
        return None
    return cv2


def _sample_bilinear(image: np.ndarray, y: np.ndarray, x: np.ndarray) -> np.ndarray:
    rows, cols = image.shape[:2]
    y0 = np.floor(y).astype(np.int32)
    x0 = np.floor(x).astype(np.int32)
    y1 = np.clip(y0 + 1, 0, rows - 1)
    x1 = np.clip(x0 + 1, 0, cols - 1)
    y0 = np.clip(y0, 0, rows - 1)
    x0 = np.clip(x0, 0, cols - 1)
    wy = y - np.floor(y)
    wx = x - np.floor(x)
    if image.ndim == 2:
        i00 = image[y0, x0]
        i01 = image[y0, x1]
        i10 = image[y1, x0]
        i11 = image[y1, x1]
        top = i00 * (1.0 - wx) + i01 * wx
        bot = i10 * (1.0 - wx) + i11 * wx
        return top * (1.0 - wy) + bot * wy
    wy = wy[..., None]
    wx = wx[..., None]
    i00 = image[y0, x0]
    i01 = image[y0, x1]
    i10 = image[y1, x0]
    i11 = image[y1, x1]
    top = i00 * (1.0 - wx) + i01 * wx
    bot = i10 * (1.0 - wx) + i11 * wx
    return top * (1.0 - wy) + bot * wy


def _cubic(t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    t2 = t * t
    t3 = t2 * t
    w0 = -0.5 * t3 + t2 - 0.5 * t
    w1 = 1.5 * t3 - 2.5 * t2 + 1.0
    w2 = -1.5 * t3 + 2.0 * t2 + 0.5 * t
    w3 = 0.5 * t3 - 0.5 * t2
    return w0, w1, w2, w3


def _sample_bicubic(image: np.ndarray, y: np.ndarray, x: np.ndarray) -> np.ndarray:
    rows, cols = image.shape[:2]
    y0 = np.floor(y).astype(np.int32)
    x0 = np.floor(x).astype(np.int32)
    ty = y - np.floor(y)
    tx = x - np.floor(x)
    wy = _cubic(ty)
    wx = _cubic(tx)
    acc = 0.0
    for j, yk in enumerate((-1, 0, 1, 2)):
        yy = np.clip(y0 + yk, 0, rows - 1)
        row_acc = 0.0
        for i, xk in enumerate((-1, 0, 1, 2)):
            xx = np.clip(x0 + xk, 0, cols - 1)
            row_acc = row_acc + image[yy, xx] * (wx[i] if image.ndim == 2 else wx[i][..., None])
        acc = acc + row_acc * (wy[j] if image.ndim == 2 else wy[j][..., None])
    return acc


def _lanczos_weight(delta: np.ndarray, lobes: int = 3) -> np.ndarray:
    x = np.asarray(delta, dtype=np.float64)
    out = np.zeros_like(x, dtype=np.float64)
    inside = np.abs(x) < float(lobes)
    if np.any(inside):
        x_in = x[inside]
        out[inside] = np.sinc(x_in) * np.sinc(x_in / float(lobes))
    return out


def _sample_lanczos(image: np.ndarray, y: np.ndarray, x: np.ndarray, lobes: int = 3) -> np.ndarray:
    rows, cols = image.shape[:2]
    y0 = np.floor(y).astype(np.int32)
    x0 = np.floor(x).astype(np.int32)
    acc = 0.0
    weight = 0.0
    for j in range(-lobes + 1, lobes + 1):
        wy = _lanczos_weight(y - (y0 + j), lobes)
        yy = np.clip(y0 + j, 0, rows - 1)
        row_acc = 0.0
        row_w = 0.0
        for i in range(-lobes + 1, lobes + 1):
            wx = _lanczos_weight(x - (x0 + i), lobes)
            xx = np.clip(x0 + i, 0, cols - 1)
            if image.ndim == 2:
                row_acc = row_acc + image[yy, xx] * wx
                row_w = row_w + wx
            else:
                row_acc = row_acc + image[yy, xx] * wx[..., None]
                row_w = row_w + wx
        if image.ndim == 2:
            acc = acc + row_acc * wy
            weight = weight + row_w * wy
        else:
            acc = acc + row_acc * wy[..., None]
            weight = weight + row_w * wy
    if image.ndim == 2:
        return acc / np.maximum(weight, 1e-12)
    return acc / np.maximum(weight[..., None], 1e-12)


def _numpy_resize(img: np.ndarray, out_h: int, out_w: int, scale: float, name: str) -> np.ndarray:
    ys = (np.arange(out_h, dtype=np.float64) + 0.5) / scale - 0.5
    xs = (np.arange(out_w, dtype=np.float64) + 0.5) / scale - 0.5
    y, x = np.meshgrid(ys, xs, indexing="ij")
    if name in ("nearest", "nn"):
        yy = np.clip(np.rint(y).astype(np.int32), 0, img.shape[0] - 1)
        xx = np.clip(np.rint(x).astype(np.int32), 0, img.shape[1] - 1)
        return img[yy, xx]
    src = img.astype(np.float64, copy=False)
    if name in ("bilinear", "linear"):
        return _sample_bilinear(src, y, x)
    if name in ("bicubic", "cubic"):
        return _sample_bicubic(src, y, x)
    if name in ("lanczos", "lanczos3"):
        return _sample_lanczos(src, y, x, lobes=3)
    raise ValueError(f"unknown resize method: {name!r}")


def resize(image: np.ndarray, scale: int | float, method: str = "bicubic") -> np.ndarray:
    """Scale a 2-D or 3-D (H, W, C) image by an integer or fractional factor."""
    img = np.asarray(image)
    scale = float(scale)
    if scale == 1.0:
        return img.copy()
    if scale <= 0:
        raise ValueError("scale must be positive")
    out_h = max(1, int(round(img.shape[0] * scale)))
    out_w = max(1, int(round(img.shape[1] * scale)))
    name = method.strip().lower()
    cv2 = _cv2()
    inter_name = _CV2_INTER.get(name)
    if cv2 is not None and inter_name is not None:
        flag = getattr(cv2, inter_name)
        out = cv2.resize(img, (out_w, out_h), interpolation=flag)
        if img.ndim == 2 and out.ndim == 3:
            out = out[:, :, 0]
    else:
        if inter_name is None:
            raise ValueError(f"unknown resize method: {method!r}")
        out = _numpy_resize(img, out_h, out_w, scale, name)
    if np.issubdtype(img.dtype, np.integer):
        lo, hi = np.iinfo(img.dtype).min, np.iinfo(img.dtype).max
        return np.clip(np.rint(out), lo, hi).astype(img.dtype)
    return np.asarray(out, dtype=np.float64)

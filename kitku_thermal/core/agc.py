"""Histogram-based AGC and a light unsharp detail boost."""

from __future__ import annotations

import numpy as np

from kitku_thermal.core.contrast import percentile_limits, scale_to_u8
from kitku_thermal.core.denoise import gaussian_blur


def unsharp(image: np.ndarray, amount: float = 0.55, sigma: float = 1.1) -> np.ndarray:
    """I + amount * (I - blur(I)). Amount 0 leaves the image unchanged."""
    img = np.asarray(image, dtype=np.float64)
    if amount <= 0:
        return img
    blur = gaussian_blur(img, sigma=sigma)
    return img + float(amount) * (img - blur)


def plateau_equalize(
    image: np.ndarray,
    bins: int = 256,
    plateau: float = 0.008,
    p_low: float = 0.5,
    p_high: float = 99.5,
) -> tuple[np.ndarray, float, float]:
    """Plateau histogram equalisation to uint8, after a light percentile window.

    Each histogram bin is clipped to `plateau * N` counts so a large uniform
    region cannot steal the whole tone curve (the usual thermal-camera AGC).
    """
    values = np.asarray(image, dtype=np.float64)
    lo, hi = percentile_limits(values, p_low, p_high)
    windowed = np.clip(values, lo, hi)
    hist, edges = np.histogram(windowed, bins=int(bins), range=(lo, hi))
    cap = max(1.0, float(plateau) * float(windowed.size))
    clipped = np.minimum(hist.astype(np.float64), cap)
    leftover = float(hist.sum()) - float(clipped.sum())
    if leftover > 0:
        clipped += leftover / clipped.size
    cdf = np.cumsum(clipped)
    total = float(cdf[-1])
    if total <= 0:
        gray, _, _ = scale_to_u8(values, limits=(lo, hi))
        return gray, lo, hi
    cdf = cdf / total
    centres = 0.5 * (edges[:-1] + edges[1:])
    mapped = np.interp(windowed.reshape(-1), centres, cdf)
    gray = np.clip(np.rint(mapped * 255.0), 0, 255).astype(np.uint8).reshape(values.shape)
    return gray, lo, hi

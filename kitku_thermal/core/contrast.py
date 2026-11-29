"""Percentile-clipped scaling to 8-bit gray."""

from __future__ import annotations

import numpy as np


def percentile_limits(image, low: float = 1.0, high: float = 99.0) -> tuple[float, float]:
    """Return (lo, hi) display limits from percentiles of the array."""
    values = np.asarray(image, dtype=np.float64)
    if values.size == 0:
        return 0.0, 1.0
    lo, hi = np.percentile(values, (low, high))
    lo_f, hi_f = float(lo), float(hi)
    if hi_f <= lo_f:
        hi_f = lo_f + 1.0
    return lo_f, hi_f


def scale_to_u8(
    image,
    low: float = 1.0,
    high: float = 99.0,
    limits: tuple[float, float] | None = None,
) -> tuple[np.ndarray, float, float]:
    """Scale an array to uint8 in 0..255 using percentile (or given) limits."""
    values = np.asarray(image, dtype=np.float64)
    if limits is None:
        lo, hi = percentile_limits(values, low, high)
    else:
        lo, hi = float(limits[0]), float(limits[1])
        if hi <= lo:
            hi = lo + 1.0
    scaled = np.clip((values - lo) / (hi - lo), 0.0, 1.0)
    return (scaled * 255.0 + 0.5).astype(np.uint8), lo, hi

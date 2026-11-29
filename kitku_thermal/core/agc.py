"""Histogram-based AGC and a cored unsharp detail boost."""

from __future__ import annotations

import numpy as np

from kitku_thermal.core.contrast import percentile_limits, scale_to_u8
from kitku_thermal.core.denoise import gaussian_blur


def unsharp(
    image: np.ndarray,
    amount: float = 0.45,
    sigma: float = 1.6,
    core: float = 0.0,
) -> np.ndarray:
    """I + amount * (I - blur(I)), with optional soft coring of small detail.

    Coring shrinks coefficients below `core` so grain is not sharpened.
    Amount 0 leaves the image unchanged.
    """
    img = np.asarray(image, dtype=np.float64)
    if amount <= 0:
        return img
    blur = gaussian_blur(img, sigma=sigma)
    detail = img - blur
    if core > 0:
        core = float(core)
        gate = (detail * detail) / (detail * detail + core * core)
        detail = detail * gate
    return img + float(amount) * detail


def detail_split(
    image: np.ndarray,
    gain: float = 1.7,
    sigma: float = 1.1,
    core: float = 1.2,
) -> np.ndarray:
    """Split into a blurred base and a cored detail layer, then reassemble.

    `out = base + gain * core(I - base)`. Gain 1 leaves structure unchanged
    (aside from coring). A core of 0 applies a plain gain to every detail
    coefficient, which is the same as unsharp with amount `gain - 1`.
    """
    img = np.asarray(image, dtype=np.float64)
    gain = float(gain)
    if abs(gain - 1.0) < 1e-12 and core <= 0:
        return img
    base = gaussian_blur(img, sigma=sigma)
    detail = img - base
    if core > 0:
        core = float(core)
        gate = (detail * detail) / (detail * detail + core * core)
        detail = detail * gate
    return base + gain * detail


def _soft_window(values: np.ndarray, lo: float, hi: float, knee: float) -> np.ndarray:
    """Clip the floor at `lo` and compress the upper tail toward `hi`."""
    out = np.maximum(np.asarray(values, dtype=np.float64), lo)
    if hi <= lo:
        return out
    knee = float(knee)
    if knee >= 1.0:
        return np.minimum(out, hi)
    knee = min(max(knee, 0.5), 0.999)
    k = lo + knee * (hi - lo)
    span = max(hi - k, 1e-6)
    t = (out - k) / span
    compressed = k + span * (t / (1.0 + np.maximum(t, 0.0)))
    return np.where(out > k, compressed, out)



def invert_tone_curve(counts: np.ndarray, grays: np.ndarray) -> np.ndarray:
    """Map each 8-bit palette index to a count value along a monotone curve."""
    xs = np.asarray(counts, dtype=np.float64).reshape(-1)
    gs = np.clip(np.rint(np.asarray(grays, dtype=np.float64).reshape(-1)), 0, 255)
    order = np.argsort(gs, kind="mergesort")
    gs_s = gs[order]
    xs_s = xs[order]
    # Midpoint count for each gray that appears; interpolate the gaps.
    inv = np.full(256, np.nan, dtype=np.float64)
    uniq, start, count = np.unique(gs_s, return_index=True, return_counts=True)
    for value, i0, n in zip(uniq.astype(int), start, count, strict=True):
        segment = xs_s[i0 : i0 + n]
        inv[int(value)] = 0.5 * (float(segment[0]) + float(segment[-1]))
    ok = np.isfinite(inv)
    if ok.any() and not ok.all():
        inv[~ok] = np.interp(np.flatnonzero(~ok), np.flatnonzero(ok), inv[ok])
    elif not ok.any() and xs.size:
        inv[:] = float(xs[0])
    return inv


def linear_gray_to_counts(lo: float, hi: float) -> np.ndarray:
    return float(lo) + np.arange(256, dtype=np.float64) * ((float(hi) - float(lo)) / 255.0)


def plateau_equalize(
    image: np.ndarray,
    bins: int = 512,
    plateau: float = 0.0035,
    p_low: float = 0.5,
    p_high: float = 99.9,
    gamma: float = 0.9,
    headroom: float = 0.04,
    knee: float = 0.92,
    return_inverse: bool = False,
) -> tuple:
    """Plateau histogram equalisation to uint8, with highlight headroom.

    Each histogram bin is clipped to `plateau * N` counts so a large uniform
    region cannot steal the whole tone curve. A soft knee compresses the
    hottest tail instead of clipping it to white, the CDF is mapped into
    `[headroom, 1-headroom]`, and `gamma` redistributes midtones (`gamma` < 1
    lifts them). `gamma` of 1 and `headroom` of 0 recover a plain mapping.
    """
    values = np.asarray(image, dtype=np.float64)
    if values.size == 0:
        return values.astype(np.uint8), 0.0, 1.0
    # Limits and the histogram come from a stride sample; the LUT is applied
    # to every pixel so the display image stays full-resolution.
    step = 4 if min(values.shape) >= 512 else (2 if min(values.shape) >= 256 else 1)
    sample = values[::step, ::step]
    lo, hi = percentile_limits(sample, p_low, p_high)
    windowed = _soft_window(sample, lo, hi, knee)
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
    lut_n = 1024
    xs = np.linspace(lo, hi, lut_n, dtype=np.float64)
    mapped = np.interp(_soft_window(xs, lo, hi, knee), centres, cdf)
    room = min(max(float(headroom), 0.0), 0.2)
    mapped = room + mapped * (1.0 - 2.0 * room)
    gamma = float(gamma) if gamma > 1e-6 else 1.0
    if abs(gamma - 1.0) > 1e-6:
        mapped = np.power(np.clip(mapped, 0.0, 1.0), gamma)
    lut = np.clip(np.rint(mapped * 255.0), 0, 255).astype(np.uint8)
    scale = (lut_n - 1) / max(hi - lo, 1e-6)
    idx = np.clip(np.rint((values - lo) * scale), 0, lut_n - 1).astype(np.int32)
    gray = lut[idx]
    if not return_inverse:
        return gray, lo, hi
    return gray, lo, hi, invert_tone_curve(xs, lut)



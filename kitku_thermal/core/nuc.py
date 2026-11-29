"""V2 non-uniformity correction: offset map, bad pixels, auto recals."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class NucReference:
    flat: np.ndarray
    method: str
    n_frames: int
    offset: np.ndarray | None = None
    bad_pixels: np.ndarray | None = None
    level: float | None = None
    created_at: float | None = None


@dataclass(frozen=True)
class AutoNucConfig:
    interval_s: float = 30.0
    min_interval_s: float = 8.0
    drift_col_std: float = 35.0


def average_frames(frames) -> np.ndarray:
    """Mean of one or more image-sized arrays, as float64."""
    stack = [np.asarray(frame, dtype=np.float64) for frame in frames]
    if not stack:
        raise ValueError("need at least one frame to average")
    shape = stack[0].shape
    if any(item.shape != shape for item in stack):
        raise ValueError("all frames must have the same shape")
    return np.mean(np.stack(stack, axis=0), axis=0)


def apply_flat_field(image, reference, preserve_level: bool = True) -> np.ndarray:
    """Subtract a reference, optionally adding back mean(reference)."""
    img = np.asarray(image, dtype=np.float64)
    ref = np.asarray(reference, dtype=np.float64)
    if img.shape != ref.shape:
        raise ValueError(f"image shape {img.shape} does not match reference {ref.shape}")
    if preserve_level:
        return img - (ref - ref.mean())
    return img - ref


def apply_column_offset(image) -> np.ndarray:
    """Remove each column's mean relative to the image mean."""
    img = np.asarray(image, dtype=np.float64)
    col_mean = img.mean(axis=0, keepdims=True)
    return img - (col_mean - img.mean())


def apply_residual_stripes(image, sigma: float = 3.0, row_bands: int = 4) -> np.ndarray:
    """Remove high-frequency column FPN while keeping large-scale scene structure.

    A full column-mean subtraction also dims a real vertical object (a radiator,
    a doorway). This instead subtracts only the high-pass part of each band's
    column means: a smoothed copy of those means is treated as scene content.
    """
    img = np.asarray(image, dtype=np.float64)
    if img.ndim != 2:
        raise ValueError("expected a 2-D image")
    sigma = max(float(sigma), 0.5)
    radius = max(1, int(np.ceil(3.0 * sigma)))
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    kernel = np.exp(-(x * x) / (2.0 * sigma * sigma))
    kernel = kernel / kernel.sum()
    bands = int(max(1, row_bands))
    out = img.copy()
    rows = img.shape[0]
    for b in range(bands):
        r0 = int(round(b * rows / bands))
        r1 = int(round((b + 1) * rows / bands))
        if r1 <= r0:
            continue
        col = out[r0:r1].mean(axis=0)
        padded = np.pad(col, radius, mode="edge")
        smooth = np.convolve(padded, kernel, mode="valid")
        out[r0:r1] = out[r0:r1] - (col - smooth)
    return out


def find_bad_pixels(
    stack: np.ndarray,
    std_ratio: float = 0.18,
    deviant_sigma: float = 5.0,
) -> np.ndarray:
    """Mark stuck (low variance) or spatially deviant pixels in a shutter stack."""
    if stack.ndim != 3 or stack.shape[0] < 2:
        raise ValueError("need a stack of at least two frames")
    mean = stack.mean(axis=0)
    std = stack.std(axis=0)
    med_std = float(np.median(std))
    stuck = std < (std_ratio * max(med_std, 1e-3))
    # 3x3 median of the mean map, ignoring the centre, for spatial outliers.
    padded = np.pad(mean, 1, mode="edge")
    tiles = np.stack(
        [padded[dy : dy + mean.shape[0], dx : dx + mean.shape[1]] for dy in range(3) for dx in range(3)],
        axis=0,
    )
    neighbour = np.median(np.delete(tiles, 4, axis=0), axis=0)
    residual = np.abs(mean - neighbour)
    spread = float(np.median(residual)) * 1.4826  # MAD to sigma, roughly
    deviant = residual > (deviant_sigma * max(spread, 1e-3))
    return stuck | deviant


def replace_bad_pixels(image: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Replace masked pixels with the median of their valid 3x3 neighbours."""
    img = np.asarray(image, dtype=np.float64).copy()
    bad = np.asarray(mask, dtype=bool)
    if bad.shape != img.shape:
        raise ValueError("mask shape must match the image")
    if not bad.any():
        return img
    padded = np.pad(img, 1, mode="edge")
    pad_mask = np.pad(bad, 1, mode="constant", constant_values=True)
    rows, cols = np.where(bad)
    for r, c in zip(rows, cols, strict=True):
        window = padded[r : r + 3, c : c + 3]
        valid = ~pad_mask[r : r + 3, c : c + 3]
        if valid.any():
            img[r, c] = float(np.median(window[valid]))
    return img


def build_nuc_reference(
    frames,
    method: str = "shutter",
    created_at: float | None = None,
) -> NucReference:
    """Build a per-pixel offset map from averaged shutter (or uniform) frames."""
    stack = np.stack([np.asarray(frame, dtype=np.float64) for frame in frames], axis=0)
    if stack.ndim != 3:
        raise ValueError("frames must be a sequence of 2-D arrays")
    flat = stack.mean(axis=0)
    level = float(flat.mean())
    offset = flat - level
    bad = find_bad_pixels(stack) if stack.shape[0] >= 2 else np.zeros(flat.shape, dtype=bool)
    return NucReference(
        flat=flat,
        method=method,
        n_frames=int(stack.shape[0]),
        offset=offset,
        bad_pixels=bad,
        level=level,
        created_at=created_at,
    )


def apply_nuc_map(
    image,
    reference: NucReference,
    column_offset: bool = True,
    replace_bad: bool = True,
) -> np.ndarray:
    """Apply a stored per-pixel offset map and optional bad-pixel fill."""
    img = np.asarray(image, dtype=np.float64)
    if reference.offset is not None:
        result = img - reference.offset
    else:
        result = apply_flat_field(img, reference.flat, preserve_level=True)
    if replace_bad and reference.bad_pixels is not None:
        result = replace_bad_pixels(result, reference.bad_pixels)
    if column_offset:
        result = apply_column_offset(result)
    return result


def correct(image, reference=None, column_offset: bool = True, replace_bad: bool = True) -> np.ndarray:
    """Apply flat-field / offset map (if a reference is given) and column-offset."""
    result = np.asarray(image, dtype=np.float64)
    if reference is not None:
        if isinstance(reference, NucReference):
            return apply_nuc_map(result, reference, column_offset=column_offset, replace_bad=replace_bad)
        result = apply_flat_field(result, reference)
    if column_offset:
        result = apply_column_offset(result)
    return result


def nuc_due(
    config: AutoNucConfig,
    now: float,
    last_at: float | None,
    corrected: np.ndarray | None = None,
) -> str | None:
    """Return 'interval' or 'drift' when a new shutter reference should be taken."""
    if last_at is None:
        return "missing"
    elapsed = now - last_at
    if elapsed < config.min_interval_s:
        return None
    if elapsed >= config.interval_s:
        return "interval"
    if corrected is not None:
        col_std = float(np.asarray(corrected, dtype=np.float64).mean(axis=0).std())
        if col_std >= config.drift_col_std:
            return "drift"
    return None

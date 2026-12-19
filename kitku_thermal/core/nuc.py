"""V2 non-uniformity correction: offset map, bad pixels, auto recals."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

logger = logging.getLogger("kitku_thermal")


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
    interval_s: float = 120.0
    min_interval_s: float = 60.0
    drift_col_std: float = 8.0
    drift_enabled: bool = True
    drift_persist: int = 10
    motion_limit: float = 20.0
    flat_grad: float = 16.0


@dataclass
class AutoNucState:
    """Mutable persistence for the drift trigger (one instance per stream)."""

    persist_hits: int = 0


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
    stuck_fraction: float = 0.9,
    deviant_sigma: float = 8.0,
    min_frames_for_stuck: int = 8,
) -> np.ndarray:
    """Mark stuck or spatially deviant pixels in a shutter stack.

    Stuck: the reading does not change between consecutive frames in at
    least ``stuck_fraction`` of the steps. A live pixel with a few counts of
    noise almost never repeats the exact value that often, while a spread
    test (pixel std vs. the median std) is thrown off by the shutter
    settling and by integer quantisation on short stacks. Stacks shorter
    than ``min_frames_for_stuck`` skip this test.

    Deviant: the mean map differs from its 3x3 neighbourhood median by more
    than ``deviant_sigma`` robust (MAD) spreads.
    """
    if stack.ndim != 3 or stack.shape[0] < 2:
        raise ValueError("need a stack of at least two frames")
    data = np.asarray(stack, dtype=np.float64)
    mean = data.mean(axis=0)
    if data.shape[0] >= min_frames_for_stuck:
        steps = np.diff(data, axis=0)
        frozen = np.mean(np.abs(steps) < 0.5, axis=0)
        # A stack of identical frames is a capture problem, not a sensor
        # where every pixel is stuck.
        if float(np.median(frozen)) >= stuck_fraction:
            stuck = np.zeros(mean.shape, dtype=bool)
        else:
            stuck = frozen >= stuck_fraction
    else:
        stuck = np.zeros(mean.shape, dtype=bool)
    padded = np.pad(mean, 1, mode="edge")
    tiles = np.stack(
        [padded[dy : dy + mean.shape[0], dx : dx + mean.shape[1]] for dy in range(3) for dx in range(3)],
        axis=0,
    )
    neighbour = np.median(np.delete(tiles, 4, axis=0), axis=0)
    residual = mean - neighbour
    centre = float(np.median(residual))
    spread = float(np.median(np.abs(residual - centre))) * 1.4826
    deviant = np.abs(residual - centre) > (deviant_sigma * max(spread, 1e-3))
    return stuck | deviant


def replace_bad_pixels(image: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Replace masked pixels with the median of their valid 3x3 neighbours."""
    img = np.asarray(image, dtype=np.float64)
    bad = np.asarray(mask, dtype=bool)
    if bad.shape != img.shape:
        raise ValueError("mask shape must match the image")
    if not bad.any():
        return img.copy()
    if bad.all():
        return img.copy()
    padded = np.pad(img, 1, mode="edge")
    pad_mask = np.pad(bad, 1, mode="constant", constant_values=True)
    rows, cols = np.where(bad)
    tiles = np.stack(
        [padded[rows + dy, cols + dx] for dy in range(3) for dx in range(3)],
        axis=0,
    )
    valid = np.stack(
        [~pad_mask[rows + dy, cols + dx] for dy in range(3) for dx in range(3)],
        axis=0,
    )
    ok = valid.any(axis=0)
    out = img.copy()
    if ok.any():
        filled = np.nanmedian(np.where(valid[:, ok], tiles[:, ok], np.nan), axis=0)
        out[rows[ok], cols[ok]] = filled
    return out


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
    max_frac = 0.01
    n_bad = int(bad.sum())
    if bad.size and n_bad / bad.size > max_frac:
        logger.warning(
            "bad-pixel detection failed (%d/%d pixels marked, %.1f%%); ignoring the mask",
            n_bad,
            int(bad.size),
            100.0 * n_bad / bad.size,
        )
        bad = np.zeros(flat.shape, dtype=bool)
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


def _box_mean_1d(values: np.ndarray, radius: int, axis: int) -> np.ndarray:
    """Running mean of width 2*radius+1 along axis, with edge padding."""
    radius = int(max(1, radius))
    width = 2 * radius + 1
    pad_width = [(0, 0)] * values.ndim
    pad_width[axis] = (radius, radius)
    pad = np.pad(values, pad_width, mode="edge")
    # prepend a zero so window sums are csum[i+width] - csum[i]
    prefix_shape = list(pad.shape)
    prefix_shape[axis] = 1
    csum = np.cumsum(pad, axis=axis)
    zeros = np.zeros(prefix_shape, dtype=csum.dtype)
    ext = np.concatenate([zeros, csum], axis=axis)
    sl_hi = [slice(None)] * ext.ndim
    sl_lo = [slice(None)] * ext.ndim
    sl_hi[axis] = slice(width, None)
    sl_lo[axis] = slice(None, -width)
    return (ext[tuple(sl_hi)] - ext[tuple(sl_lo)]) / width


def _box_blur(image: np.ndarray, radius: int) -> np.ndarray:
    """Separable mean filter with edge padding."""
    img = np.asarray(image, dtype=np.float64)
    horiz = _box_mean_1d(img, radius, axis=1)
    return _box_mean_1d(horiz, radius, axis=0)


def column_fpn_score(
    image,
    previous=None,
    *,
    motion_limit: float = 20.0,
    flat_grad: float = 16.0,
) -> float:
    """Robust high-frequency column FPN score, or 0 when the scene is unusable.

    Scene structure is removed with a wide blur. Only low-gradient pixels
    contribute, each column is reduced with a median, and a slow left-right
    trend is subtracted so a radiator or a warm hand is not treated as FPN.
    A high mean absolute change versus the previous frame returns 0 so motion
    does not look like a new offset map.
    """
    img = np.asarray(image, dtype=np.float64)
    if img.ndim != 2 or min(img.shape) < 8:
        return 0.0
    if previous is not None:
        prev = np.asarray(previous, dtype=np.float64)
        if prev.shape == img.shape:
            motion = float(np.mean(np.abs(img - prev)))
            if motion >= motion_limit:
                return 0.0
    # Mask on a lightly smoothed copy so 1-pixel column FPN is not treated
    # as a scene edge, while a hand or a radiator still is.
    scene = _box_blur(img, radius=2)
    gx = np.abs(np.diff(scene, axis=1, prepend=scene[:, :1]))
    gy = np.abs(np.diff(scene, axis=0, prepend=scene[:1, :]))
    flat = (gx + gy) <= float(flat_grad)
    residual = img - _box_blur(img, radius=8)
    rows, cols = img.shape
    min_pix = max(12, rows // 8)
    medians = np.full(cols, np.nan, dtype=np.float64)
    for col in range(cols):
        vals = residual[flat[:, col], col]
        if vals.size >= min_pix:
            medians[col] = float(np.median(vals))
    valid = np.isfinite(medians)
    if int(valid.sum()) < max(8, cols // 4):
        return 0.0
    # Fill gaps so a 1-D smooth can remove a broad scene gradient.
    filled = medians.copy()
    if not valid.all():
        x = np.arange(cols, dtype=np.float64)
        filled[~valid] = np.interp(x[~valid], x[valid], medians[valid])
    smooth = _box_mean_1d(filled, radius=4, axis=0)
    highpass = filled - smooth
    centre = float(np.median(highpass))
    mad = float(np.median(np.abs(highpass - centre)))
    return 1.4826 * mad


def nuc_due(
    config: AutoNucConfig,
    now: float,
    last_at: float | None,
    corrected: np.ndarray | None = None,
    previous: np.ndarray | None = None,
    state: AutoNucState | None = None,
) -> str | None:
    """Return 'interval' or 'drift' when a new shutter reference should be taken.

    Drift requires a persistent column-FPN score in still, low-gradient
    regions. A single busy frame, or a moving warm object, is not enough.
    """
    if last_at is None:
        return "missing"
    elapsed = now - last_at
    if elapsed < config.min_interval_s:
        if state is not None:
            state.persist_hits = 0
        return None
    if elapsed >= config.interval_s:
        if state is not None:
            state.persist_hits = 0
        return "interval"
    if not config.drift_enabled or corrected is None:
        if state is not None:
            state.persist_hits = 0
        return None
    score = column_fpn_score(
        corrected,
        previous,
        motion_limit=config.motion_limit,
        flat_grad=config.flat_grad,
    )
    needed = max(1, int(config.drift_persist))
    if score >= config.drift_col_std:
        hits = 1 if state is None else state.persist_hits + 1
        if state is not None:
            state.persist_hits = hits
        if hits >= needed:
            if state is not None:
                state.persist_hits = 0
            return "drift"
        return None
    if state is not None:
        state.persist_hits = 0
    return None

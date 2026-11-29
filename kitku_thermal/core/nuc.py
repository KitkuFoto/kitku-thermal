"""V2 non-uniformity correction: flat-field and column-offset removal."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class NucReference:
    flat: np.ndarray
    method: str
    n_frames: int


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


def correct(image, reference=None, column_offset: bool = True) -> np.ndarray:
    """Apply flat-field (if a reference is given) and optional column-offset."""
    result = np.asarray(image, dtype=np.float64)
    if reference is not None:
        ref = reference.flat if isinstance(reference, NucReference) else reference
        result = apply_flat_field(result, ref)
    if column_offset:
        result = apply_column_offset(result)
    return result

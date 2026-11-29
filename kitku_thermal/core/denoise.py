"""Temporal (motion-adaptive) and spatial (edge-preserving) denoise."""

from __future__ import annotations

import numpy as np


def temporal_step(
    previous: np.ndarray,
    current: np.ndarray,
    sigma: float = 18.0,
    w_min: float = 0.18,
    w_max: float = 0.92,
) -> np.ndarray:
    """Recursive blend: more current-frame weight where the pixel changed a lot."""
    prev = np.asarray(previous, dtype=np.float64)
    curr = np.asarray(current, dtype=np.float64)
    if prev.shape != curr.shape:
        raise ValueError("previous and current frames must have the same shape")
    sigma = max(float(sigma), 1e-6)
    delta = curr - prev
    stay = np.exp(-(delta * delta) / (2.0 * sigma * sigma))
    weight = w_max - (w_max - w_min) * stay
    return prev * (1.0 - weight) + curr * weight


def _kernel_1d(sigma: float, radius: int) -> np.ndarray:
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    k = np.exp(-(x * x) / (2.0 * max(sigma, 1e-6) ** 2))
    return k / k.sum()


def gaussian_blur(image: np.ndarray, sigma: float = 1.2, radius: int | None = None) -> np.ndarray:
    """Separable Gaussian blur."""
    img = np.asarray(image, dtype=np.float64)
    if radius is None:
        radius = max(1, int(np.ceil(3.0 * sigma)))
    kernel = _kernel_1d(sigma, radius)
    padded = np.pad(img, ((radius, radius), (radius, radius)), mode="edge")
    tmp = np.empty_like(img)
    out = np.empty_like(img)
    for row in range(img.shape[0]):
        tmp[row] = np.convolve(padded[row + radius], kernel, mode="valid")
    padded_t = np.pad(tmp, ((radius, radius), (0, 0)), mode="edge")
    for col in range(img.shape[1]):
        out[:, col] = np.convolve(padded_t[:, col], kernel, mode="valid")
    return out


def bilateral(
    image: np.ndarray,
    spatial_sigma: float = 1.4,
    range_sigma: float = 14.0,
    radius: int = 2,
) -> np.ndarray:
    """Edge-preserving bilateral filter on a 2-D array."""
    img = np.asarray(image, dtype=np.float64)
    radius = int(max(1, radius))
    spatial_sigma = max(float(spatial_sigma), 1e-6)
    range_sigma = max(float(range_sigma), 1e-6)
    padded = np.pad(img, radius, mode="edge")
    rows, cols = img.shape
    acc = np.zeros((rows, cols), dtype=np.float64)
    weight = np.zeros((rows, cols), dtype=np.float64)
    centre = img
    inv_s = 1.0 / (2.0 * spatial_sigma * spatial_sigma)
    inv_r = 1.0 / (2.0 * range_sigma * range_sigma)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            sample = padded[radius + dy : radius + dy + rows, radius + dx : radius + dx + cols]
            spatial = np.exp(-(dx * dx + dy * dy) * inv_s)
            diff = sample - centre
            rangew = np.exp(-(diff * diff) * inv_r)
            w = spatial * rangew
            acc += w * sample
            weight += w
    return acc / np.maximum(weight, 1e-12)

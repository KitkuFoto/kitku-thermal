"""Temporal (motion-adaptive) and spatial (edge-preserving) denoise."""

from __future__ import annotations

import numpy as np


def temporal_step(
    previous: np.ndarray,
    current: np.ndarray,
    sigma: float = 22.0,
    w_min: float = 0.05,
    w_max: float = 0.88,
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


def _cv2():
    try:
        import cv2
    except ImportError:
        return None
    return cv2


def _separable_convolve(image: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """Apply a 1-D kernel along x then y without a Python pixel loop."""
    radius = kernel.size // 2
    pad = np.pad(image, ((0, 0), (radius, radius)), mode="edge")
    acc = kernel[0] * pad[:, 0 : image.shape[1]]
    for i, weight in enumerate(kernel[1:], start=1):
        acc = acc + weight * pad[:, i : i + image.shape[1]]
    pad = np.pad(acc, ((radius, radius), (0, 0)), mode="edge")
    out = kernel[0] * pad[0 : image.shape[0], :]
    for i, weight in enumerate(kernel[1:], start=1):
        out = out + weight * pad[i : i + image.shape[0], :]
    return out


def gaussian_blur(image: np.ndarray, sigma: float = 1.2, radius: int | None = None) -> np.ndarray:
    """Separable Gaussian blur. Uses OpenCV when it is installed."""
    img = np.asarray(image, dtype=np.float64)
    sigma = float(max(sigma, 1e-6))
    if radius is None:
        radius = max(1, int(np.ceil(3.0 * sigma)))
    cv2 = _cv2()
    if cv2 is not None and img.ndim == 2:
        ksize = 2 * radius + 1
        return cv2.GaussianBlur(
            img,
            (ksize, ksize),
            sigmaX=sigma,
            sigmaY=sigma,
            borderType=cv2.BORDER_REPLICATE,
        )
    return _separable_convolve(img, _kernel_1d(sigma, radius))


def box_filter(image: np.ndarray, radius: int) -> np.ndarray:
    """Uniform box mean using a summed-area table."""
    img = np.asarray(image, dtype=np.float64)
    radius = int(radius)
    if radius <= 0:
        return img.copy()
    pad = np.pad(img, radius, mode="edge")
    integ = np.zeros((pad.shape[0] + 1, pad.shape[1] + 1), dtype=np.float64)
    integ[1:, 1:] = np.cumsum(np.cumsum(pad, axis=0), axis=1)
    side = 2 * radius + 1
    area = float(side * side)
    return (integ[side:, side:] - integ[:-side, side:] - integ[side:, :-side] + integ[:-side, :-side]) / area


def guided(
    image: np.ndarray,
    radius: int = 3,
    eps: float = 80.0,
    guide: np.ndarray | None = None,
) -> np.ndarray:
    """Edge-preserving guided filter. The guide defaults to the image itself."""
    pixels = np.asarray(image, dtype=np.float64)
    guide_img = pixels if guide is None else np.asarray(guide, dtype=np.float64)
    if guide_img.shape != pixels.shape:
        raise ValueError("guide and image must have the same shape")
    radius = int(max(1, radius))
    eps = float(max(eps, 1e-8))
    mean_g = box_filter(guide_img, radius)
    mean_p = box_filter(pixels, radius)
    corr_g = box_filter(guide_img * guide_img, radius)
    corr_gp = box_filter(guide_img * pixels, radius)
    var_g = np.maximum(corr_g - mean_g * mean_g, 0.0)
    cov_gp = corr_gp - mean_g * mean_p
    a = cov_gp / (var_g + eps)
    b = mean_p - a * mean_g
    return box_filter(a, radius) * guide_img + box_filter(b, radius)


def nlm(
    image: np.ndarray,
    strength: float = 16.0,
    patch_radius: int = 1,
    search_radius: int = 3,
) -> np.ndarray:
    """Non-local means, with patch distances from a box filter on each shift."""
    img = np.asarray(image, dtype=np.float64)
    strength = max(float(strength), 1e-6)
    patch_radius = int(max(0, patch_radius))
    search_radius = int(max(1, search_radius))
    inv = -1.0 / (strength * strength)
    rows, cols = img.shape
    pad = np.pad(img, search_radius, mode="edge")
    centre = pad[search_radius : search_radius + rows, search_radius : search_radius + cols]
    acc = np.zeros_like(img)
    weight = np.zeros_like(img)
    for dy in range(-search_radius, search_radius + 1):
        for dx in range(-search_radius, search_radius + 1):
            sample = pad[
                search_radius + dy : search_radius + dy + rows,
                search_radius + dx : search_radius + dx + cols,
            ]
            dist2 = box_filter((centre - sample) ** 2, patch_radius)
            w = np.exp(dist2 * inv)
            acc += w * sample
            weight += w
    return acc / np.maximum(weight, 1e-12)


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


def spatial_denoise(image: np.ndarray, method: str = "guided", **kwargs) -> np.ndarray:
    """Dispatch to a named spatial filter."""
    name = (method or "guided").strip().lower()
    if name == "guided":
        return guided(
            image,
            radius=int(kwargs.get("radius", 3)),
            eps=float(kwargs.get("eps", 80.0)),
        )
    if name in {"nlm", "nlmeans", "nl-means"}:
        return nlm(
            image,
            strength=float(kwargs.get("strength", kwargs.get("range_sigma", 16.0))),
            patch_radius=int(kwargs.get("patch_radius", 1)),
            search_radius=int(kwargs.get("search_radius", 3)),
        )
    if name == "bilateral":
        return bilateral(
            image,
            spatial_sigma=float(kwargs.get("spatial_sigma", 1.4)),
            range_sigma=float(kwargs.get("range_sigma", 14.0)),
            radius=int(kwargs.get("radius", 2)),
        )
    raise ValueError(f"unknown spatial denoise method: {method!r}")

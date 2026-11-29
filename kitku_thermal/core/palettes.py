"""Colour palettes as 256-entry RGB look-up tables."""

from __future__ import annotations

import numpy as np

# Control points: (index 0..255, (r, g, b) in 0..255).
_IRONBOW_STOPS = (
    (0, (0, 0, 0)),
    (40, (20, 0, 70)),
    (80, (60, 0, 180)),
    (120, (200, 0, 140)),
    (160, (255, 20, 0)),
    (200, (255, 130, 0)),
    (230, (255, 220, 40)),
    (255, (255, 255, 255)),
)

_RAINBOW_STOPS = (
    (0, (0, 0, 130)),
    (51, (0, 180, 255)),
    (102, (0, 200, 0)),
    (153, (255, 255, 0)),
    (204, (255, 80, 0)),
    (255, (180, 0, 0)),
)

PALETTE_NAMES: tuple[str, ...] = (
    "ironbow",
    "rainbow",
    "gray",
    "white-hot",
    "black-hot",
)


def _lut_from_stops(stops: tuple[tuple[int, tuple[int, int, int]], ...]) -> np.ndarray:
    table = np.zeros((256, 3), dtype=np.float64)
    ordered = tuple(sorted(stops, key=lambda item: item[0]))
    for position in range(len(ordered) - 1):
        x0, c0 = ordered[position]
        x1, c1 = ordered[position + 1]
        span = max(x1 - x0, 1)
        for index in range(x0, x1 + (1 if position == len(ordered) - 2 else 0)):
            t = (index - x0) / span
            table[index] = (
                c0[0] + t * (c1[0] - c0[0]),
                c0[1] + t * (c1[1] - c0[1]),
                c0[2] + t * (c1[2] - c0[2]),
            )
    return np.clip(table, 0, 255).astype(np.uint8)


def _gray_lut() -> np.ndarray:
    ramp = np.arange(256, dtype=np.uint8)
    return np.stack((ramp, ramp, ramp), axis=1)


def _black_hot_lut() -> np.ndarray:
    return _gray_lut()[::-1].copy()


_CACHE: dict[str, np.ndarray] = {}


def palette_lut(name: str) -> np.ndarray:
    """Return a (256, 3) uint8 RGB table for the named palette."""
    key = name.strip().lower()
    if key not in _CACHE:
        if key == "ironbow":
            _CACHE[key] = _lut_from_stops(_IRONBOW_STOPS)
        elif key == "rainbow":
            _CACHE[key] = _lut_from_stops(_RAINBOW_STOPS)
        elif key in ("gray", "white-hot", "whitehot"):
            _CACHE[key] = _gray_lut()
        elif key in ("black-hot", "blackhot"):
            _CACHE[key] = _black_hot_lut()
        else:
            raise ValueError(f"unknown palette: {name!r}")
    return _CACHE[key]


def apply_palette(gray: np.ndarray, name: str = "ironbow") -> np.ndarray:
    """Map an 8-bit gray image to RGB using the named palette."""
    image = np.asarray(gray)
    if image.dtype != np.uint8:
        raise ValueError("palette input must be uint8")
    return np.take(palette_lut(name), image, axis=0)

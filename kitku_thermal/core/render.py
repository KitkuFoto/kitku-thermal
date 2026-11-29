"""Turn a counts image into an RGB frame for display."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from kitku_thermal.core.contrast import scale_to_u8
from kitku_thermal.core.nuc import NucReference, correct
from kitku_thermal.core.palettes import apply_palette


@dataclass(frozen=True)
class RenderResult:
    rgb: np.ndarray
    values: np.ndarray
    gray: np.ndarray
    lo: float
    hi: float
    minimum: float
    maximum: float
    centre: float


def render_rgb(
    counts: np.ndarray,
    *,
    reference: NucReference | np.ndarray | None = None,
    column_offset: bool = True,
    apply_nuc: bool = True,
    palette: str = "ironbow",
    low: float = 1.0,
    high: float = 99.0,
) -> RenderResult:
    """Correct, scale, and colourise a 192 x 256 counts image."""
    image = np.asarray(counts, dtype=np.float64)
    if apply_nuc:
        values = correct(image, reference=reference, column_offset=column_offset)
    else:
        values = image
    gray, lo, hi = scale_to_u8(values, low=low, high=high)
    rgb = apply_palette(gray, palette)
    rows, cols = values.shape
    centre = float(values[rows // 2, cols // 2])
    return RenderResult(
        rgb=rgb,
        values=values,
        gray=gray,
        lo=lo,
        hi=hi,
        minimum=float(values.min()),
        maximum=float(values.max()),
        centre=centre,
    )

"""Turn a counts image into an RGB frame for display."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from kitku_thermal.core.agc import plateau_equalize, unsharp
from kitku_thermal.core.contrast import scale_to_u8
from kitku_thermal.core.denoise import bilateral, temporal_step
from kitku_thermal.core.nuc import NucReference, correct
from kitku_thermal.core.palettes import apply_palette
from kitku_thermal.core.radiometry import Radiometry
from kitku_thermal.core.resize import resize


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
    temp_min_c: float | None = None
    temp_max_c: float | None = None
    temp_centre_c: float | None = None
    approximate_temp: bool = True


@dataclass
class RenderOptions:
    column_offset: bool = True
    replace_bad: bool = True
    apply_nuc: bool = True
    temporal: bool = True
    spatial: bool = True
    enhance: float = 0.5
    agc: str = "plateau"
    palette: str = "ironbow"
    low: float = 1.0
    high: float = 99.0
    temporal_sigma: float = 18.0
    spatial_range: float = 12.0
    spatial_sigma: float = 1.4
    scale: int = 1
    upscale_method: str = "bicubic"


def render_rgb(
    counts: np.ndarray,
    *,
    reference: NucReference | np.ndarray | None = None,
    column_offset: bool = True,
    apply_nuc: bool = True,
    palette: str = "ironbow",
    low: float = 1.0,
    high: float = 99.0,
    previous: np.ndarray | None = None,
    options: RenderOptions | None = None,
    radiometry: Radiometry | None = None,
    replace_bad: bool = True,
) -> RenderResult:
    """Correct, denoise, tone-map, and colourise a 192 x 256 counts image.

    `values` are the NUC-corrected (and optionally denoised) counts used for
    min/max/centre and for the Celsius conversion. Display tone-mapping does
    not change those readings.
    """
    opts = options or RenderOptions(
        column_offset=column_offset,
        replace_bad=replace_bad,
        apply_nuc=apply_nuc,
        temporal=False if previous is None else True,
        spatial=False,
        enhance=0.0,
        agc="percentile",
        palette=palette,
        low=low,
        high=high,
        scale=1,
    )
    image = np.asarray(counts, dtype=np.float64)
    if opts.apply_nuc:
        values = correct(
            image,
            reference=reference,
            column_offset=opts.column_offset,
            replace_bad=opts.replace_bad,
        )
    else:
        values = image
    if opts.temporal and previous is not None and previous.shape == values.shape:
        values = temporal_step(previous, values, sigma=opts.temporal_sigma)
    if opts.spatial:
        values = bilateral(values, spatial_sigma=opts.spatial_sigma, range_sigma=opts.spatial_range)
    display = values
    if opts.enhance > 0:
        display = unsharp(display, amount=opts.enhance)
    agc = (opts.agc or "percentile").lower()
    if agc == "plateau":
        gray, lo, hi = plateau_equalize(display, p_low=opts.low, p_high=opts.high)
    else:
        gray, lo, hi = scale_to_u8(display, low=opts.low, high=opts.high)
    if opts.scale and opts.scale > 1:
        gray = resize(gray, opts.scale, method=opts.upscale_method)
    rgb = apply_palette(gray, opts.palette)
    rows, cols = values.shape
    centre = float(values[rows // 2, cols // 2])
    tmin = tmax = tcentre = None
    approx = True
    if radiometry is not None and radiometry.is_ready():
        tmin = float(radiometry.counts_to_c(float(values.min())))
        tmax = float(radiometry.counts_to_c(float(values.max())))
        tcentre = float(radiometry.counts_to_c(centre))
        approx = radiometry.approximate
    return RenderResult(
        rgb=rgb,
        values=values,
        gray=gray,
        lo=lo,
        hi=hi,
        minimum=float(values.min()),
        maximum=float(values.max()),
        centre=centre,
        temp_min_c=tmin,
        temp_max_c=tmax,
        temp_centre_c=tcentre,
        approximate_temp=approx,
    )

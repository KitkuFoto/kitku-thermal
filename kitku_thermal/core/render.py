"""Turn a counts image into an RGB frame for display."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from kitku_thermal.core.agc import detail_split, linear_gray_to_counts, plateau_equalize, unsharp
from kitku_thermal.core.contrast import scale_to_u8
from kitku_thermal.core.denoise import spatial_denoise, temporal_step
from kitku_thermal.core.nuc import NucReference, apply_residual_stripes, correct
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
    gray_to_counts: np.ndarray | None = None


@dataclass
class RenderOptions:
    column_offset: bool = True
    residual_stripe: bool = False
    residual_stripe_sigma: float = 3.0
    residual_stripe_bands: int = 4
    replace_bad: bool = True
    apply_nuc: bool = True
    temporal: bool = True
    spatial: bool = True
    spatial_method: str = "bilateral"
    enhance: float = 0.5
    enhance_sigma: float = 1.1
    enhance_core: float = 0.0
    agc: str = "plateau"
    agc_plateau: float = 0.008
    agc_gamma: float = 1.0
    agc_headroom: float = 0.0
    agc_knee: float = 1.0
    agc_bins: int = 256
    palette: str = "ironbow"
    low: float = 1.0
    high: float = 99.0
    temporal_sigma: float = 18.0
    temporal_w_min: float = 0.18
    temporal_w_max: float = 0.92
    spatial_range: float = 12.0
    spatial_sigma: float = 1.4
    spatial_radius: int = 2
    spatial_eps: float = 80.0
    scale: int = 1
    upscale_method: str = "bicubic"
    upscale_before_palette: bool = False
    upscale_sharpen: float = 0.0
    upscale_sharpen_sigma: float = 0.9
    upscale_sharpen_core: float = 0.0
    sharpness: str = ""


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
    not change those readings. When `upscale_before_palette` is set, the
    float image is enlarged first so the palette is applied at display
    resolution.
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
    if opts.residual_stripe:
        values = apply_residual_stripes(
            values,
            sigma=opts.residual_stripe_sigma,
            row_bands=opts.residual_stripe_bands,
        )
    if opts.temporal and previous is not None and previous.shape == values.shape:
        values = temporal_step(
            previous,
            values,
            sigma=opts.temporal_sigma,
            w_min=opts.temporal_w_min,
            w_max=opts.temporal_w_max,
        )
    if opts.spatial:
        values = spatial_denoise(
            values,
            method=opts.spatial_method,
            spatial_sigma=opts.spatial_sigma,
            range_sigma=opts.spatial_range,
            radius=opts.spatial_radius,
            eps=opts.spatial_eps,
            strength=opts.spatial_range,
        )
    display = values
    if opts.enhance > 0:
        # base + (1 + amount) * cored(detail), so grain stays in the base
        # only when coring is off (amount is the unsharp-style gain above 1).
        display = detail_split(
            display,
            gain=1.0 + float(opts.enhance),
            sigma=opts.enhance_sigma,
            core=opts.enhance_core,
        )
    if opts.upscale_before_palette and opts.scale and opts.scale > 1:
        display = resize(display, opts.scale, method=opts.upscale_method)
        if opts.upscale_sharpen > 0:
            display = unsharp(
                display,
                amount=opts.upscale_sharpen,
                sigma=opts.upscale_sharpen_sigma,
                core=opts.upscale_sharpen_core,
            )
    agc = (opts.agc or "percentile").lower()
    if agc == "plateau":
        gray, lo, hi, gray_to_counts = plateau_equalize(
            display,
            bins=opts.agc_bins,
            plateau=opts.agc_plateau,
            p_low=opts.low,
            p_high=opts.high,
            gamma=opts.agc_gamma,
            headroom=opts.agc_headroom,
            knee=opts.agc_knee,
            return_inverse=True,
        )
    else:
        gray, lo, hi = scale_to_u8(display, low=opts.low, high=opts.high)
        gray_to_counts = linear_gray_to_counts(lo, hi)
    if (not opts.upscale_before_palette) and opts.scale and opts.scale > 1:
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
        gray_to_counts=np.asarray(gray_to_counts, dtype=np.float64),
    )

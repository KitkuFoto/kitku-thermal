"""NumPy-only processing for T2S+ frames."""

from kitku_thermal.core.agc import plateau_equalize, unsharp
from kitku_thermal.core.contrast import percentile_limits, scale_to_u8
from kitku_thermal.core.denoise import bilateral, gaussian_blur, temporal_step
from kitku_thermal.core.frame import (
    FRAME_COLS,
    FRAME_ROWS,
    IMAGE_ROWS,
    META_ROWS,
    ParsedFrame,
    parse_frame,
    to_full_frame,
)
from kitku_thermal.core.meta import MetaInfo, parse_meta
from kitku_thermal.core.nuc import (
    AutoNucConfig,
    NucReference,
    apply_column_offset,
    apply_flat_field,
    apply_nuc_map,
    average_frames,
    build_nuc_reference,
    correct,
    find_bad_pixels,
    nuc_due,
    replace_bad_pixels,
)
from kitku_thermal.core.palettes import PALETTE_NAMES, apply_palette, palette_lut
from kitku_thermal.core.radiometry import Radiometry, pick_body_temperature
from kitku_thermal.core.render import RenderOptions, RenderResult, render_rgb
from kitku_thermal.core.resize import resize

__all__ = [
    "AutoNucConfig",
    "FRAME_COLS",
    "FRAME_ROWS",
    "IMAGE_ROWS",
    "META_ROWS",
    "MetaInfo",
    "NucReference",
    "PALETTE_NAMES",
    "ParsedFrame",
    "Radiometry",
    "RenderOptions",
    "RenderResult",
    "apply_column_offset",
    "apply_flat_field",
    "apply_nuc_map",
    "apply_palette",
    "average_frames",
    "bilateral",
    "build_nuc_reference",
    "correct",
    "find_bad_pixels",
    "gaussian_blur",
    "nuc_due",
    "palette_lut",
    "parse_frame",
    "parse_meta",
    "percentile_limits",
    "pick_body_temperature",
    "plateau_equalize",
    "render_rgb",
    "replace_bad_pixels",
    "resize",
    "scale_to_u8",
    "temporal_step",
    "to_full_frame",
    "unsharp",
]

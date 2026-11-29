"""Processing core and desktop viewer for T2S+ thermal cameras."""

from kitku_thermal.core.contrast import percentile_limits, scale_to_u8
from kitku_thermal.core.frame import (
    FRAME_COLS,
    FRAME_ROWS,
    IMAGE_ROWS,
    META_ROWS,
    ParsedFrame,
    parse_frame,
    to_full_frame,
)
from kitku_thermal.core.nuc import NucReference, apply_column_offset, apply_flat_field, average_frames, correct
from kitku_thermal.core.palettes import PALETTE_NAMES, apply_palette, palette_lut
from kitku_thermal.core.render import RenderResult, render_rgb

__version__ = "0.1.0"

__all__ = [
    "FRAME_COLS",
    "FRAME_ROWS",
    "IMAGE_ROWS",
    "META_ROWS",
    "NucReference",
    "PALETTE_NAMES",
    "ParsedFrame",
    "RenderResult",
    "apply_column_offset",
    "apply_flat_field",
    "apply_palette",
    "average_frames",
    "correct",
    "palette_lut",
    "parse_frame",
    "percentile_limits",
    "render_rgb",
    "scale_to_u8",
    "to_full_frame",
    "__version__",
]

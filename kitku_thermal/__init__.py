"""Processing core and desktop viewer for T2S+ thermal cameras."""

from kitku_thermal.core import (
    FRAME_COLS,
    FRAME_ROWS,
    IMAGE_ROWS,
    META_ROWS,
    NucReference,
    PALETTE_NAMES,
    ParsedFrame,
    Radiometry,
    RenderOptions,
    RenderResult,
    apply_column_offset,
    apply_flat_field,
    apply_palette,
    average_frames,
    correct,
    palette_lut,
    parse_frame,
    percentile_limits,
    render_rgb,
    scale_to_u8,
    to_full_frame,
)

__version__ = "0.4.1"

__all__ = [
    "FRAME_COLS",
    "FRAME_ROWS",
    "IMAGE_ROWS",
    "META_ROWS",
    "NucReference",
    "PALETTE_NAMES",
    "ParsedFrame",
    "Radiometry",
    "RenderOptions",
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

from kitku_thermal.api import (
    CameraSource,
    Frame,
    MockSource,
    Pipeline,
    list_devices,
    palettes,
    param_schema,
    preset_keys,
    presets,
    save_snapshot,
)

__all__ += [
    "CameraSource",
    "Frame",
    "MockSource",
    "Pipeline",
    "list_devices",
    "palettes",
    "param_schema",
    "preset_keys",
    "presets",
    "save_snapshot",
]

"""Named render presets used by the public API and the desktop viewer."""

from __future__ import annotations

from kitku_thermal.core.render import RenderOptions

SHARPNESS_NAMES = ("soft", "normal", "sharp")


def stage1_options(palette: str, scale: int) -> RenderOptions:
    return RenderOptions(
        column_offset=True,
        replace_bad=False,
        apply_nuc=True,
        temporal=False,
        spatial=False,
        enhance=0.0,
        agc="percentile",
        palette=palette,
        scale=scale,
        upscale_method="nearest",
    )


def stage2_options(palette: str, scale: int) -> RenderOptions:
    return RenderOptions(
        column_offset=True,
        residual_stripe=False,
        replace_bad=True,
        apply_nuc=True,
        temporal=True,
        spatial=True,
        spatial_method="bilateral",
        enhance=0.5,
        enhance_sigma=1.1,
        enhance_core=0.0,
        agc="plateau",
        agc_plateau=0.008,
        agc_gamma=1.0,
        agc_headroom=0.0,
        agc_knee=1.0,
        agc_bins=256,
        palette=palette,
        low=1.0,
        high=99.0,
        temporal_sigma=18.0,
        temporal_w_min=0.18,
        temporal_w_max=0.92,
        scale=scale,
        upscale_method="bicubic",
        upscale_before_palette=False,
    )


def stage3_options(palette: str, scale: int) -> RenderOptions:
    return RenderOptions(
        column_offset=False,
        residual_stripe=False,
        residual_stripe_sigma=3.0,
        residual_stripe_bands=4,
        replace_bad=True,
        apply_nuc=True,
        temporal=True,
        spatial=True,
        spatial_method="guided",
        enhance=0.35,
        enhance_sigma=1.8,
        enhance_core=3.0,
        agc="plateau",
        agc_plateau=0.0035,
        agc_gamma=0.9,
        agc_headroom=0.04,
        agc_knee=0.92,
        agc_bins=512,
        palette=palette,
        low=0.5,
        high=99.9,
        temporal_sigma=22.0,
        temporal_w_min=0.05,
        temporal_w_max=0.88,
        spatial_radius=3,
        spatial_eps=80.0,
        spatial_range=16.0,
        scale=scale,
        upscale_method="bicubic",
        upscale_before_palette=True,
        sharpness="soft",
    )


def sharpness_options(name: str, palette: str, scale: int) -> RenderOptions:
    """soft keeps the Stage 3 path; normal/sharp use a lighter denoise and stronger detail."""
    name = (name or "normal").strip().lower()
    if name == "soft":
        opts = stage3_options(palette, scale)
        opts.sharpness = "soft"
        return opts
    if name == "sharp":
        return RenderOptions(
            column_offset=False,
            residual_stripe=False,
            residual_stripe_sigma=2.5,
            residual_stripe_bands=4,
            replace_bad=True,
            apply_nuc=True,
            temporal=True,
            spatial=True,
            spatial_method="guided",
            enhance=0.9,
            enhance_sigma=1.0,
            enhance_core=0.8,
            agc="plateau",
            agc_plateau=0.0035,
            agc_gamma=0.9,
            agc_headroom=0.04,
            agc_knee=0.92,
            agc_bins=512,
            palette=palette,
            low=0.5,
            high=99.9,
            temporal_sigma=8.0,
            temporal_w_min=0.32,
            temporal_w_max=0.98,
            spatial_radius=1,
            spatial_eps=16.0,
            scale=scale,
            upscale_method="lanczos",
            upscale_before_palette=True,
            upscale_sharpen=0.40,
            upscale_sharpen_sigma=0.8,
            upscale_sharpen_core=0.4,
            sharpness="sharp",
        )
    return RenderOptions(
        column_offset=False,
        residual_stripe=False,
        residual_stripe_sigma=2.5,
        residual_stripe_bands=4,
        replace_bad=True,
        apply_nuc=True,
        temporal=True,
        spatial=True,
        spatial_method="guided",
        enhance=0.7,
        enhance_sigma=1.05,
        enhance_core=1.2,
        agc="plateau",
        agc_plateau=0.0035,
        agc_gamma=0.9,
        agc_headroom=0.04,
        agc_knee=0.92,
        agc_bins=512,
        palette=palette,
        low=0.5,
        high=99.9,
        temporal_sigma=10.0,
        temporal_w_min=0.22,
        temporal_w_max=0.97,
        spatial_radius=1,
        spatial_eps=28.0,
        scale=scale,
        upscale_method="lanczos",
        upscale_before_palette=True,
        upscale_sharpen=0.28,
        upscale_sharpen_sigma=0.85,
        upscale_sharpen_core=0.5,
        sharpness="normal",
    )


def stage4_options(palette: str, scale: int) -> RenderOptions:
    return sharpness_options("normal", palette, scale)


def options_for_stage(stage: str, palette: str, scale: int) -> RenderOptions:
    if stage == "stage1":
        return stage1_options(palette, scale)
    if stage == "stage2":
        return stage2_options(palette, scale)
    if stage == "stage3":
        return stage3_options(palette, scale)
    return stage4_options(palette, scale)

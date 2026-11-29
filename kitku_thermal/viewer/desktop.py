"""OpenCV desktop viewer for a live T2S+ stream."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from kitku_thermal.core.frame import IMAGE_ROWS, ParsedFrame, parse_frame
from kitku_thermal.core.meta import parse_meta
from kitku_thermal.core.nuc import AutoNucConfig, NucReference, build_nuc_reference, nuc_due
from kitku_thermal.core.palettes import PALETTE_NAMES
from kitku_thermal.core.radiometry import Radiometry, pick_body_temperature
from kitku_thermal.core.render import RenderOptions, RenderResult, render_rgb

WINDOW_NAME = "kitku_thermal"
DEFAULT_SCALE = 4
SHUTTER_HOLD_S = 1.2
SHUTTER_FRAMES = 12
CALIBRATE_OPEN_FRAMES = 8


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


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
        replace_bad=True,
        apply_nuc=True,
        temporal=True,
        spatial=True,
        enhance=0.5,
        agc="plateau",
        palette=palette,
        scale=scale,
        upscale_method="bicubic",
    )


def _compose_view(
    result: RenderResult,
    parsed: ParsedFrame,
    *,
    palette: str,
    nuc_on: bool,
    method: str,
    scale: int,
) -> np.ndarray:
    import cv2

    rgb = result.rgb
    # Stage 2 render may already have upscaled the gray image.
    if rgb.shape[0] == IMAGE_ROWS and scale > 1:
        rgb = cv2.resize(
            rgb,
            (rgb.shape[1] * scale, rgb.shape[0] * scale),
            interpolation=cv2.INTER_NEAREST,
        )
    bar_h = 56
    canvas = np.zeros((rgb.shape[0] + bar_h, rgb.shape[1], 3), dtype=np.uint8)
    canvas[bar_h:] = rgb
    nuc_label = "off"
    if nuc_on:
        nuc_label = method or "on"
    identity = " / ".join(part for part in (parsed.model, parsed.serial) if part) or "unknown"
    line1 = f"{identity}   palette={palette}   NUC={nuc_label}"
    if result.temp_centre_c is not None:
        tag = "approx C" if result.approximate_temp else "C"
        line2 = (
            f"min={result.temp_min_c:.1f}{tag}   "
            f"max={result.temp_max_c:.1f}{tag}   "
            f"centre={result.temp_centre_c:.1f}{tag}"
        )
    else:
        line2 = f"min={result.minimum:.1f}   max={result.maximum:.1f}   centre={result.centre:.1f}"
    cv2.putText(canvas, line1, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(canvas, line2, (8, 44), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    return canvas


def _save_snapshot(out_dir: Path, stem: str, parsed: ParsedFrame, view: np.ndarray) -> dict[str, str]:
    import cv2

    out_dir.mkdir(parents=True, exist_ok=True)
    png_path = out_dir / f"{stem}.png"
    npy_path = out_dir / f"{stem}_raw.npy"
    cv2.imwrite(str(png_path), cv2.cvtColor(view, cv2.COLOR_RGB2BGR))
    np.save(str(npy_path), parsed.full)
    return {"png": str(png_path), "npy": str(npy_path)}


def _frame_stats(counts: np.ndarray) -> dict[str, float]:
    values = counts.astype(np.float64)
    col_std = float(values.mean(axis=0).std())
    return {
        "min": float(values.min()),
        "max": float(values.max()),
        "mean": float(values.mean()),
        "std": float(values.std()),
        "col_mean_std": col_std,
    }


def _looks_like_closed_shutter(open_stats: dict[str, float], closed_stats: dict[str, float], mean_abs_diff: float) -> bool:
    std_drop = closed_stats["std"] < open_stats["std"] * 0.7
    strong_change = mean_abs_diff > 40.0
    flatter_columns = closed_stats["col_mean_std"] < open_stats["col_mean_std"] * 0.85
    return strong_change or (std_drop and flatter_columns)


def _meta_snapshot(parsed: ParsedFrame, label: str) -> dict:
    info = parse_meta(parsed.meta)
    return {
        "label": label,
        "t": time.time(),
        "image_mean": float(parsed.counts.mean()),
        "image_std": float(parsed.counts.std()),
        "raw_words": info.raw_words,
        "ambient_c": info.ambient_c,
        "humidity": info.humidity,
        "emissivity": info.emissivity,
        "cal_floats": list(info.cal_floats),
        "body_guess": pick_body_temperature(info),
        "row192_nz": {str(i): int(info.row192[i]) for i in range(info.row192.size) if int(info.row192[i])},
        "row193_first64": [int(v) for v in info.row193[:64]],
    }


def collect_shutter_reference(camera, open_counts: np.ndarray, created_at: float | None = None) -> tuple[NucReference | None, dict, list[np.ndarray], list[ParsedFrame]]:
    """Hold 0x8000, average frames, then request raw again so the shutter can open."""
    report: dict = {"command_close": None, "command_reopen": None, "worked": False}
    open_stats = _frame_stats(open_counts)
    report["open_stats"] = open_stats
    report["command_close"] = camera.close_shutter()
    closed: list[np.ndarray] = []
    closed_parsed: list[ParsedFrame] = []
    deadline = time.time() + SHUTTER_HOLD_S
    while time.time() < deadline or len(closed) < SHUTTER_FRAMES:
        camera.close_shutter()
        parsed = parse_frame(camera.read())
        closed.append(parsed.counts)
        closed_parsed.append(parsed)
        if len(closed) >= SHUTTER_FRAMES * 2:
            break
    closed_avg = np.mean(np.stack(closed, axis=0), axis=0)
    closed_stats = _frame_stats(closed_avg)
    report["closed_stats"] = closed_stats
    report["n_closed_frames"] = len(closed)
    report["mean_abs_diff"] = float(np.abs(closed_avg - open_counts.astype(np.float64)).mean())
    report["worked"] = _looks_like_closed_shutter(open_stats, closed_stats, report["mean_abs_diff"])
    report["meta_closed"] = _meta_snapshot(closed_parsed[-1], "shutter_closed")
    report["command_reopen"] = camera.request_raw()
    wait_deadline = time.time() + 2.0
    reopened = False
    last = closed_parsed[-1]
    while time.time() < wait_deadline:
        parsed = parse_frame(camera.read())
        last = parsed
        diff = float(np.abs(parsed.counts.astype(np.float64) - closed_avg).mean())
        if diff > 20.0:
            reopened = True
            break
    report["reopened"] = reopened
    report["reopen_stats"] = _frame_stats(last.counts)
    report["meta_reopen"] = _meta_snapshot(last, "shutter_reopen")
    if report["worked"]:
        reference = build_nuc_reference(closed, method="shutter", created_at=created_at or time.time())
        return reference, report, closed, closed_parsed
    return None, report, closed, closed_parsed


def collect_uniform_reference(camera, n_frames: int = CALIBRATE_OPEN_FRAMES) -> NucReference:
    frames = [parse_frame(item).counts for item in camera.read_many(n_frames)]
    return build_nuc_reference(frames, method="uniform_scene", created_at=time.time())


def _render_state(
    parsed: ParsedFrame,
    reference,
    nuc_on: bool,
    options: RenderOptions,
    previous: np.ndarray | None = None,
    radiometry: Radiometry | None = None,
) -> RenderResult:
    use_ref = reference if nuc_on else None
    opts = RenderOptions(**{**options.__dict__, "apply_nuc": bool(nuc_on)})
    if not nuc_on:
        opts.temporal = False
        opts.spatial = False
        opts.enhance = 0.0
        opts.replace_bad = False
        opts.column_offset = False
        opts.agc = "percentile"
    return render_rgb(
        parsed.counts,
        reference=use_ref,
        previous=previous if opts.temporal else None,
        options=opts,
        radiometry=radiometry,
    )


def _acquire_reference(camera, open_counts: np.ndarray, created_at: float) -> tuple[NucReference, list[ParsedFrame] | None]:
    """Build a NUC reference, preferring a confirmed closed-shutter stack."""
    reference, shutter, _, closed_parsed = collect_shutter_reference(
        camera, open_counts, created_at=created_at
    )
    if reference is None:
        print("shutter reference not confirmed, using current frames as uniform scene")
        print("shutter report:", json.dumps(shutter, default=str))
        return collect_uniform_reference(camera), None
    print(f"shutter reference from {reference.n_frames} frames")
    return reference, closed_parsed


def _anchor_radiometry(radiometry: Radiometry, reference: NucReference, parsed: ParsedFrame) -> dict:
    info = parse_meta(parsed.meta)
    temp, source = pick_body_temperature(info)
    level = float(reference.level if reference.level is not None else reference.flat.mean())
    # Row 193 col 1 looks like a ~40 C FPA or housing reading, not the shutter
    # face, so it is not used as T_ref for the closed-shutter count level.
    result = {
        "fpa_or_housing_c": temp,
        "fpa_source": source,
        "shutter_level": level,
        "meta": info.raw_words,
        "anchored": False,
    }
    return result


def run_auto(camera, out_dir: Path, *, palette: str, scale: int, show_window: bool, compare: bool) -> dict:
    import cv2

    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {"started_utc": datetime.now(timezone.utc).isoformat()}
    camera.flush(8)
    parsed = parse_frame(camera.read())
    report["identity"] = {"model": parsed.model, "serial": parsed.serial, "ascii_fields": list(parsed.ascii_fields)}
    report["meta_open"] = _meta_snapshot(parsed, "open")
    radiometry = Radiometry()

    s1 = stage1_options(palette, scale)
    s2 = stage2_options(palette, scale)
    before = render_rgb(parsed.counts, apply_nuc=False, palette=palette)
    before_view = _compose_view(before, parsed, palette=palette, nuc_on=False, method="", scale=scale)
    report["before"] = _save_snapshot(out_dir, "before_nuc", parsed, before_view)
    report["before_stats"] = _frame_stats(parsed.counts)

    reference, shutter, closed, closed_parsed = collect_shutter_reference(camera, parsed.counts, created_at=time.time())
    report["shutter"] = {k: v for k, v in shutter.items() if k != "command_log"}
    if reference is not None:
        closed_render = render_rgb(reference.flat, apply_nuc=False, palette=palette)
        closed_parsed_view = closed_parsed[-1]
        closed_view = _compose_view(closed_render, closed_parsed_view, palette=palette, nuc_on=False, method="shutter-closed", scale=scale)
        report["shutter_closed"] = _save_snapshot(out_dir, "shutter_closed", closed_parsed_view, closed_view)
        np.save(str(out_dir / "shutter_reference.npy"), reference.flat)
        report["shutter_reference"] = str(out_dir / "shutter_reference.npy")
        report["radiometry_anchor"] = _anchor_radiometry(radiometry, reference, closed_parsed[-1])
        report["bad_pixel_count"] = int(reference.bad_pixels.sum()) if reference.bad_pixels is not None else 0

    # Same-scene burst after the shutter has opened again.
    burst: list[ParsedFrame] = []
    camera.flush(4)
    for _ in range(10):
        burst.append(parse_frame(camera.read()))
    report["meta_scene"] = _meta_snapshot(burst[-1], "scene")

    previous = None
    last = None
    for frame in burst:
        last = _render_state(frame, reference, nuc_on=True, options=s2, previous=previous, radiometry=radiometry)
        previous = last.values
    parsed_after = burst[-1]
    after = last if last is not None else _render_state(parsed_after, reference, True, s2, radiometry=radiometry)
    method = "shutter+column" if reference is not None else "column-offset"
    if reference is None:
        after = _render_state(parsed_after, None, True, s2, radiometry=radiometry)
        method = "column-offset"
    after_view = _compose_view(after, parsed_after, palette=palette, nuc_on=True, method=method, scale=1)
    report["after"] = _save_snapshot(out_dir, "after_nuc", parsed_after, after_view)
    report["after_stats"] = _frame_stats(after.values)
    report["after_method"] = method
    if after.temp_centre_c is not None:
        report["after_temp_c"] = {
            "min": after.temp_min_c,
            "max": after.temp_max_c,
            "centre": after.temp_centre_c,
            "approximate": after.approximate_temp,
        }

    if compare and reference is not None:
        s1_cmp = stage1_options(palette, scale)
        stage1 = render_rgb(parsed_after.counts, reference=reference, options=s1_cmp, radiometry=radiometry)
        stage1_view = _compose_view(stage1, parsed_after, palette=palette, nuc_on=True, method="stage1", scale=1)
        report["stage1"] = _save_snapshot(out_dir, "stage1_same_scene", parsed_after, stage1_view)
        report["stage2"] = _save_snapshot(out_dir, "stage2_same_scene", parsed_after, after_view)
        report["comparison_stats"] = {
            "stage1_value_std": float(stage1.values.std()),
            "stage2_value_std": float(after.values.std()),
            "stage1_col_std": float(stage1.values.mean(axis=0).std()),
            "stage2_col_std": float(after.values.mean(axis=0).std()),
        }

    # Second shutter, a few seconds later, to try fitting a counts/K gain.
    time.sleep(6.0)
    live = parse_frame(camera.read())
    reference2, shutter2, closed2, closed_parsed2 = collect_shutter_reference(camera, live.counts, created_at=time.time())
    report["shutter2"] = {k: v for k, v in shutter2.items() if k not in {"command_log"}}
    if reference2 is not None:
        report["radiometry_anchor2"] = _anchor_radiometry(radiometry, reference2, closed_parsed2[-1])
        pairs = []
        report["gain_fit"] = False
        # Re-render the earlier scene with whatever gain we now have.
        if radiometry.is_ready() and compare:
            after2 = _render_state(parsed_after, reference, True, s2, previous=None, radiometry=radiometry)
            view2 = _compose_view(after2, parsed_after, palette=palette, nuc_on=True, method=method, scale=1)
            report["after_with_temp"] = _save_snapshot(out_dir, "stage2_with_temp", parsed_after, view2)
            report["after_temp_c"] = {
                "min": after2.temp_min_c,
                "max": after2.temp_max_c,
                "centre": after2.temp_centre_c,
                "approximate": after2.approximate_temp,
            }
        # Keep the latest map on disk.
        np.save(str(out_dir / "shutter_reference2.npy"), reference2.flat)

    report["radiometry"] = radiometry.describe()
    report["command_log"] = camera.command_log

    if show_window:
        cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_AUTOSIZE)
        cv2.imshow(WINDOW_NAME, cv2.cvtColor(after_view, cv2.COLOR_RGB2BGR))
        cv2.waitKey(1500)
        cv2.destroyWindow(WINDOW_NAME)
        cv2.waitKey(1)

    path = out_dir / "stage2_report.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    report["report_path"] = str(path)
    return report


def run_interactive(
    camera,
    out_dir: Path,
    *,
    palette: str,
    scale: int,
    quality: bool,
    auto_nuc: AutoNucConfig,
) -> None:
    import cv2

    help_text = (
        "q/Esc quit  c force shutter NUC now  u uniform-scene ref\n"
        "n toggle NUC  o toggle column-offset  ,/. palette  s snapshot\n"
        "d toggle denoise  e toggle enhance  a toggle AGC  r auto-NUC interval"
    )
    print(help_text)
    palette_index = list(PALETTE_NAMES).index(palette) if palette in PALETTE_NAMES else 0
    nuc_on = True
    options = stage2_options(palette, scale) if quality else stage1_options(palette, scale)
    reference: NucReference | None = None
    previous: np.ndarray | None = None
    radiometry = Radiometry()
    last_nuc_at: float | None = None
    out_dir.mkdir(parents=True, exist_ok=True)
    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_AUTOSIZE)
    try:
        camera.flush(8)
        parsed = parse_frame(camera.read())
        preview = _render_state(parsed, None, False, options, previous=None, radiometry=None)
        view = _compose_view(preview, parsed, palette=options.palette, nuc_on=False, method="", scale=1)
        cv2.putText(
            view,
            "Calibrating shutter NUC...",
            (8, 80),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        cv2.imshow(WINDOW_NAME, cv2.cvtColor(view, cv2.COLOR_RGB2BGR))
        cv2.waitKey(1)
        reference, closed_parsed = _acquire_reference(camera, parsed.counts, time.time())
        if closed_parsed:
            _anchor_radiometry(radiometry, reference, closed_parsed[-1])
        last_nuc_at = time.time()
        previous = None
        print("startup shutter NUC ready; auto NUC stays on")
        while True:
            parsed = parse_frame(camera.read())
            options.palette = PALETTE_NAMES[palette_index]
            now = time.time()
            if nuc_on and reference is not None:
                reason = nuc_due(auto_nuc, now, last_nuc_at, previous)
                if reason in {"interval", "drift"}:
                    live = parsed
                    new_ref, shutter, _, closed_parsed = collect_shutter_reference(camera, live.counts, created_at=now)
                    if new_ref is not None:
                        reference = new_ref
                        last_nuc_at = now
                        _anchor_radiometry(radiometry, reference, closed_parsed[-1])
                        previous = None
                        print(f"auto NUC ({reason}) from {reference.n_frames} frames")
                    else:
                        print("auto NUC skipped; shutter not confirmed")
            result = _render_state(parsed, reference, nuc_on, options, previous=previous, radiometry=radiometry)
            if nuc_on:
                previous = result.values
            else:
                previous = None
            method = ""
            if nuc_on and reference is not None:
                method = reference.method
            elif nuc_on:
                method = "column-offset"
            view = _compose_view(result, parsed, palette=options.palette, nuc_on=nuc_on, method=method, scale=1)
            cv2.imshow(WINDOW_NAME, cv2.cvtColor(view, cv2.COLOR_RGB2BGR))
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("h"):
                print(help_text)
            elif key == ord("n"):
                nuc_on = not nuc_on
                previous = None
            elif key == ord("o"):
                options.column_offset = not options.column_offset
            elif key == ord("d"):
                flag = not (options.temporal or options.spatial)
                options.temporal = flag
                options.spatial = flag
                previous = None
            elif key == ord("e"):
                options.enhance = 0.0 if options.enhance > 0 else 0.5
            elif key == ord("a"):
                options.agc = "percentile" if options.agc == "plateau" else "plateau"
            elif key == ord(","):
                palette_index = (palette_index - 1) % len(PALETTE_NAMES)
            elif key == ord("."):
                palette_index = (palette_index + 1) % len(PALETTE_NAMES)
            elif key == ord("s"):
                saved = _save_snapshot(out_dir, f"snapshot_{_stamp()}", parsed, view)
                print("saved", saved)
            elif key == ord("u"):
                reference = collect_uniform_reference(camera)
                nuc_on = True
                last_nuc_at = time.time()
                previous = None
                print(f"uniform-scene reference from {reference.n_frames} frames")
            elif key == ord("c"):
                live = parse_frame(camera.read())
                reference, closed_parsed = _acquire_reference(camera, live.counts, time.time())
                if closed_parsed:
                    _anchor_radiometry(radiometry, reference, closed_parsed[-1])
                nuc_on = True
                last_nuc_at = time.time()
                previous = None
    finally:
        cv2.destroyAllWindows()
        cv2.waitKey(1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="T2S+ desktop viewer")
    parser.add_argument("--index", type=int, default=0, help="camera index (default 0)")
    parser.add_argument("--palette", default="ironbow", choices=list(PALETTE_NAMES))
    parser.add_argument("--scale", type=int, default=DEFAULT_SCALE, help="display scale factor")
    parser.add_argument("--out", type=Path, default=Path("snapshots"), help="snapshot directory")
    parser.add_argument("--auto", action="store_true", help="capture before/after NUC, test shutter, then exit")
    parser.add_argument("--window", action="store_true", help="in --auto mode, show the after image briefly")
    parser.add_argument("--stage1", action="store_true", help="use the simpler Stage 1 processing path")
    parser.add_argument("--nuc-interval", type=float, default=30.0, help="automatic shutter NUC period in seconds")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from kitku_thermal.capture.windows import WindowsMsmfCamera

    camera = WindowsMsmfCamera(index=args.index)
    auto_nuc = AutoNucConfig(interval_s=args.nuc_interval)
    try:
        camera.open()
        if args.auto:
            report = run_auto(
                camera,
                args.out,
                palette=args.palette,
                scale=args.scale,
                show_window=args.window,
                compare=True,
            )
            slim = {k: report[k] for k in report if k != "command_log"}
            print(json.dumps(slim, indent=2, default=str))
        else:
            run_interactive(
                camera,
                args.out,
                palette=args.palette,
                scale=args.scale,
                quality=not args.stage1,
                auto_nuc=auto_nuc,
            )
    finally:
        camera.close()
        try:
            import cv2

            cv2.destroyAllWindows()
            cv2.waitKey(1)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

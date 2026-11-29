"""OpenCV desktop viewer for a live T2S+ stream."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from kitku_thermal.capture.shutter import (
    CALIBRATE_OPEN_FRAMES,
    SHUTTER_FRAMES,
    SHUTTER_HOLD_S,
    acquire_reference,
    collect_shutter_reference,
    collect_uniform_reference,
    frame_stats as _frame_stats,
    looks_like_closed_shutter as _looks_like_closed_shutter,
    meta_snapshot as _meta_snapshot,
)
from kitku_thermal.core.calibration import (
    apply_to_radiometry,
    ellipse_mask,
    load_calibration,
    parse_roi_fractions,
    roi_bounds,
    roi_stats,
    save_calibration,
    upsert_point,
)
from kitku_thermal.core.frame import IMAGE_ROWS, ParsedFrame, parse_frame
from kitku_thermal.core.meta import as_deci_celsius, parse_meta
from kitku_thermal.core.nuc import (
    AutoNucConfig,
    AutoNucState,
    apply_nuc_map,
    NucReference,
    apply_residual_stripes,
    build_nuc_reference,
    correct,
    nuc_due,
)
from kitku_thermal.core.palettes import PALETTE_NAMES
from kitku_thermal.core.radiometry import Radiometry, pick_body_temperature
from kitku_thermal.core.render import RenderOptions, RenderResult, render_rgb

from kitku_thermal.core.presets import (
    SHARPNESS_NAMES,
    options_for_stage,
    sharpness_options,
    stage1_options,
    stage2_options,
    stage3_options,
    stage4_options,
)



WINDOW_NAME = "kitku_thermal"
DEFAULT_SCALE = 4


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _compose_view(
    result: RenderResult,
    parsed: ParsedFrame,
    *,
    palette: str,
    nuc_on: bool,
    method: str,
    scale: int,
    sharpness: str = "",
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
    sharp = f"   z={sharpness}" if sharpness else ""
    line1 = f"{identity}   palette={palette}   NUC={nuc_label}{sharp}"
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


def _acquire_reference(camera, open_counts: np.ndarray, created_at: float) -> tuple[NucReference, list[ParsedFrame] | None]:
    """Build a NUC reference, preferring a confirmed closed-shutter stack."""
    reference, closed_parsed, shutter = acquire_reference(camera, open_counts, created_at=created_at)
    if closed_parsed is None:
        print("shutter reference not confirmed, using current frames as uniform scene")
        print("shutter report:", json.dumps(shutter, default=str))
    else:
        print(f"shutter reference from {reference.n_frames} frames")
    return reference, closed_parsed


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
        opts.residual_stripe = False
        opts.agc = "percentile"
    return render_rgb(
        parsed.counts,
        reference=use_ref,
        previous=previous if opts.temporal else None,
        options=opts,
        radiometry=radiometry,
    )


def _anchor_radiometry(radiometry: Radiometry, reference: NucReference, parsed: ParsedFrame) -> dict:
    info = parse_meta(parsed.meta)
    temp, source = pick_body_temperature(info)
    level = float(reference.level if reference.level is not None else reference.flat.mean())
    # Public V2 fact: the shutter-temperature register is unreliable, so the
    # closed-shutter count level is anchored at the FPA / core word (row 193
    # col 1) decoded with the published 0.625 formula. That word can run a
    # little hot; a known scene point, if loaded, is later applied as an offset.
    anchored = False
    if temp is not None:
        radiometry.set_planck_shutter(level, temp, info, source=f"fpa_as_shutter:{source}")
        anchored = True
    result = {
        "fpa_or_housing_c": temp,
        "fpa_source": source,
        "shutter_level": level,
        "meta": info.raw_words,
        "anchored": anchored,
        "radiometry": radiometry.describe(),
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


def run_cal_capture(
    camera,
    out_dir: Path,
    *,
    point_id: int,
    celsius: float,
    roi_text: str,
    label: str,
    source: str,
    known_time: str,
    n_live: int,
    cal_file: Path,
) -> dict:
    """Close the shutter, average live frames, and store one ROI calibration point."""
    out_dir.mkdir(parents=True, exist_ok=True)
    camera.flush(8)
    first = parse_frame(camera.read())
    reference, shutter, closed, closed_parsed = collect_shutter_reference(
        camera, first.counts, created_at=time.time()
    )
    if reference is None:
        print("shutter reference not confirmed, using current frames as uniform scene")
        print("shutter report:", json.dumps(shutter, default=str))
        reference = collect_uniform_reference(camera)
        nuc_method = "uniform_scene_fallback"
    else:
        nuc_method = "shutter"
        print(f"shutter reference from {reference.n_frames} frames")

    shutter_level = float(reference.level) if reference.level is not None else float(reference.flat.mean())
    far = max(80.0, 0.2 * abs(float(shutter.get("mean_abs_diff") or 200.0)))
    settle_deadline = time.time() + 4.0
    streak = 0
    while time.time() < settle_deadline and streak < 3:
        parsed = parse_frame(camera.read())
        if abs(float(parsed.counts.mean()) - shutter_level) >= far:
            streak += 1
        else:
            streak = 0

    live_full = []
    live_counts = []
    live_parsed = []
    n_live = int(max(1, n_live))
    for _ in range(n_live):
        parsed = parse_frame(camera.read())
        live_full.append(np.asarray(parsed.full, dtype=np.uint16).copy())
        live_counts.append(parsed.counts.copy())
        live_parsed.append(parsed)

    corrected = []
    for counts in live_counts:
        # Radiometric counts use the NUC map only; residual stripe removal is a
        # display step and could bias a vertical object such as a radiator.
        values = correct(counts, reference=reference, column_offset=False, replace_bad=True)
        corrected.append(values)
    mean_map = np.mean(np.stack(corrected, axis=0), axis=0)

    x0, x1, y0, y1 = parse_roi_fractions(roi_text)
    r0, r1, c0, c1 = roi_bounds(x0, x1, y0, y1)
    mask = ellipse_mask(mean_map.shape, r0, r1, c0, c1)
    stats = roi_stats(mean_map, mask)
    rectangle = np.zeros(mean_map.shape, dtype=bool)
    rectangle[r0:r1, c0:c1] = True
    rect_stats = roi_stats(mean_map, rectangle)
    residual_mean = np.mean(
        np.stack([apply_residual_stripes(item) for item in corrected], axis=0),
        axis=0,
    )
    residual_stats = roi_stats(residual_mean, mask)

    housing_words = [int(parse_meta(item.meta).word_193_1) for item in live_parsed]
    housing_deci = [as_deci_celsius(word) for word in housing_words]
    info_last = parse_meta(live_parsed[-1].meta)
    local_now = datetime.now().astimezone().isoformat(timespec="seconds")

    point = {
        "id": int(point_id),
        "label": label or "calibration point",
        "celsius": float(celsius),
        "celsius_source": source or "user",
        "celsius_time_local": known_time or None,
        "captured_at_local": local_now,
        "roi": {
            "fractions": {"x0": x0, "x1": x1, "y0": y0, "y1": y1},
            "rows": [r0, r1],
            "cols": [c0, c1],
            "shape": "ellipse",
        },
        "nuc_corrected_mean_counts": stats["mean"],
        "nuc_corrected_std_counts": stats["std"],
        "nuc_corrected_min_counts": stats["min"],
        "nuc_corrected_max_counts": stats["max"],
        "n_pixels": stats["n_pixels"],
        "rectangle_mean_counts": rect_stats["mean"],
        "residual_stripe_roi_mean_counts": residual_stats["mean"],
        "n_frames": n_live,
        "nuc_method": nuc_method,
        "shutter_frames": int(reference.n_frames),
        "shutter_level": float(reference.level) if reference.level is not None else float(reference.flat.mean()),
        "housing_word_r193_c1": int(round(float(np.median(housing_words)))),
        "housing_c_deci": float(np.median(housing_deci)),
        "housing_words": housing_words,
        "ambient_c_meta": info_last.ambient_c,
        "identity": {"model": first.model, "serial": first.serial},
        "note": (
            "A second, distinctly hotter known-temperature point is still "
            "required before counts can be converted with a measured gain."
        ),
    }

    if cal_file.is_file():
        data = load_calibration(cal_file)
    else:
        data = {"version": 1, "points": []}
    data["camera"] = {"model": first.model, "serial": first.serial}
    data["updated_at_local"] = local_now
    data = upsert_point(data, point)
    saved = save_calibration(cal_file, data)
    also = save_calibration(out_dir / "calibration.json", data)

    np.save(str(out_dir / "cal_live_full.npy"), np.stack(live_full, axis=0))
    np.save(str(out_dir / "cal_shutter_counts.npy"), np.stack(closed, axis=0))
    np.save(str(out_dir / "cal_nuc_mean.npy"), mean_map)
    np.save(str(out_dir / "cal_roi_mask.npy"), mask.astype(np.uint8))

    report = {
        "calibration_file": str(saved),
        "calibration_copy": str(also),
        "point": point,
        "shutter_worked": bool(shutter.get("worked")),
        "shutter": {k: shutter[k] for k in shutter if k not in {"meta_closed", "meta_reopen"}},
    }
    return report



def _result_from_frame(frame, units: str = "C") -> RenderResult:
    stats = frame.stats or {}
    min_c = stats.get("min_c")
    max_c = stats.get("max_c")
    centre_c = stats.get("center_c")
    if units == "F" and centre_c is not None and centre_c == centre_c:
        min_c = None if min_c is None or min_c != min_c else min_c * 9.0 / 5.0 + 32.0
        max_c = None if max_c is None or max_c != max_c else max_c * 9.0 / 5.0 + 32.0
        centre_c = centre_c * 9.0 / 5.0 + 32.0
    return RenderResult(
        rgb=frame.rgb,
        values=frame.temp_c,
        gray=frame.rgb[:, :, 0] if frame.rgb.ndim == 3 else frame.rgb,
        lo=0,
        hi=255,
        minimum=float(stats.get("min_counts", 0.0)),
        maximum=float(stats.get("max_counts", 0.0)),
        centre=float(stats.get("center_counts", 0.0)),
        temp_min_c=min_c,
        temp_max_c=max_c,
        temp_centre_c=centre_c if centre_c == centre_c else None,
        approximate_temp=bool(stats.get("approximate_temp", True)),
    )


def run_interactive(
    camera,
    out_dir: Path,
    *,
    palette: str,
    scale: int,
    stage: str,
    auto_nuc: AutoNucConfig,
    cal_file: Path | None = None,
    source=None,
    use_pipeline: bool = True,
) -> None:
    """Live view. Uses the public Pipeline API; --direct keeps the older loop."""
    if not use_pipeline:
        run_interactive_direct(
            camera if source is None else source,
            out_dir,
            palette=palette,
            scale=scale,
            stage=stage,
            auto_nuc=auto_nuc,
            cal_file=cal_file,
        )
        return

    import cv2
    from kitku_thermal.api import Pipeline, presets as named_presets
    from kitku_thermal.core.palettes import PALETTE_NAMES

    help_text = (
        "q/Esc quit  c force shutter NUC now  u uniform-scene ref\n"
        "n toggle NUC  o toggle column-offset  ,/. palette  s snapshot\n"
        "d toggle denoise  e toggle enhance  a toggle AGC  z sharpness (soft/normal/sharp)"
    )
    print(help_text)
    out_dir.mkdir(parents=True, exist_ok=True)
    cal_path = cal_file or (out_dir / "calibration.json")
    src = source if source is not None else camera
    if hasattr(src, "is_open") and src.is_open():
        try:
            src.close()
        except Exception:
            pass
    pipe = Pipeline(src, cal_file=cal_path if cal_path.is_file() else None)
    if cal_path.is_file():
        print(f"loaded calibration from {cal_path}")
    start = {"palette": palette, "scale": int(scale), "auto_nuc": True, "nuc_interval": float(auto_nuc.interval_s)}
    if stage in named_presets():
        start.update(named_presets()[stage])
        start["palette"] = palette
        start["scale"] = int(scale)
        start["nuc_interval"] = float(auto_nuc.interval_s)
    elif stage in ("stage4", "normal", ""):
        start["sharpness"] = "normal"
    pipe.set_params(start)

    status = {"event": "starting", "fps": 0.0, "method": ""}

    def on_status(event, info=None, **kwargs):
        payload = info if isinstance(info, dict) else dict(kwargs)
        status["event"] = event
        if event == "fps":
            status["fps"] = float(payload.get("fps") or 0.0)
        elif event == "nuc_done":
            status["method"] = str(payload.get("method") or "shutter")
            print(f"NUC {status['method']} n={payload.get('n_frames')} worked={payload.get('worked')}")
        elif event == "error":
            print("pipeline error:", payload.get("msg"))
        elif event in {"connected", "disconnected", "nuc_running"}:
            print(event)

    pipe.on_status(on_status)
    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_AUTOSIZE)
    pipe.start()
    try:
        last_id = -1
        while True:
            frame = pipe.latest_frame()
            params = pipe.get_params()
            if frame is None or frame.frame_id == last_id:
                if frame is None:
                    placeholder = np.zeros((max(192, scale * 192) + 56, max(256, scale * 256), 3), dtype=np.uint8)
                    cv2.putText(
                        placeholder,
                        "Calibrating shutter NUC...",
                        (8, 80),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.7,
                        (255, 255, 255),
                        2,
                        cv2.LINE_AA,
                    )
                    cv2.imshow(WINDOW_NAME, placeholder)
                key = cv2.waitKey(15) & 0xFF
            else:
                last_id = frame.frame_id
                parsed = parse_frame(frame.raw)
                units = params.get("units", "C")
                result = _result_from_frame(frame, units=units)
                method = status.get("method") or ""
                if status.get("event") == "nuc_running":
                    method = "running"
                nuc_on = bool(params.get("nuc_enabled", True) and params.get("apply_nuc", True))
                view = _compose_view(
                    result,
                    parsed,
                    palette=params.get("palette", palette),
                    nuc_on=nuc_on,
                    method=method,
                    scale=1,
                    sharpness=params.get("sharpness") or "",
                )
                if units == "F" and result.temp_centre_c is not None:
                    # Relabel the HUD unit after compose swapped numbers already.
                    view = view.copy()
                    view[:56] = 0
                    identity = " / ".join(part for part in (parsed.model, parsed.serial) if part) or "unknown"
                    sharp = params.get("sharpness") or ""
                    line1 = f"{identity}   palette={params.get('palette', palette)}   NUC={method or ('on' if nuc_on else 'off')}"
                    if sharp:
                        line1 += f"   z={sharp}"
                    tag = "approx F" if result.approximate_temp else "F"
                    line2 = (
                        f"min={result.temp_min_c:.1f}{tag}   "
                        f"max={result.temp_max_c:.1f}{tag}   "
                        f"centre={result.temp_centre_c:.1f}{tag}"
                    )
                    cv2.putText(view, line1, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
                    cv2.putText(view, line2, (8, 44), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
                cv2.imshow(WINDOW_NAME, cv2.cvtColor(view, cv2.COLOR_RGB2BGR))
                key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == 0xFF or key == 255:
                continue
            if key == ord("h"):
                print(help_text)
            elif key == ord("n"):
                pipe.set_params({"nuc_enabled": not params.get("nuc_enabled", True)})
            elif key == ord("o"):
                pipe.set_params({"column_offset": not params.get("column_offset", False)})
            elif key == ord("d"):
                flag = not (params.get("temporal") or params.get("spatial"))
                pipe.set_params({"temporal": flag, "spatial": flag})
            elif key == ord("e"):
                current = float(params.get("enhance") or 0.0)
                pipe.set_params({"enhance": 0.0 if current > 0 else 0.5})
            elif key == ord("a"):
                nxt = "percentile" if params.get("agc") == "plateau" else "plateau"
                pipe.set_params({"agc": nxt})
            elif key == ord("z"):
                current = params.get("sharpness") if params.get("sharpness") in SHARPNESS_NAMES else "normal"
                nxt = SHARPNESS_NAMES[(SHARPNESS_NAMES.index(current) + 1) % len(SHARPNESS_NAMES)]
                pipe.set_params({"sharpness": nxt, "palette": params.get("palette", palette), "scale": int(params.get("scale") or scale)})
                print(f"sharpness {nxt}")
            elif key == ord(","):
                names = list(PALETTE_NAMES)
                idx = names.index(params["palette"]) if params.get("palette") in names else 0
                pipe.set_params({"palette": names[(idx - 1) % len(names)]})
            elif key == ord("."):
                names = list(PALETTE_NAMES)
                idx = names.index(params["palette"]) if params.get("palette") in names else 0
                pipe.set_params({"palette": names[(idx + 1) % len(names)]})
            elif key == ord("s"):
                dest = out_dir / f"snapshot_{_stamp()}"
                saved = pipe.save_snapshot(dest, frame=frame, raw=True)
                print("saved", saved)
            elif key == ord("u"):
                pipe.nuc("uniform")
            elif key == ord("c"):
                pipe.nuc()
    finally:
        pipe.stop()
        cv2.destroyAllWindows()
        cv2.waitKey(1)


def run_interactive_direct(
    camera,
    out_dir: Path,
    *,
    palette: str,
    scale: int,
    stage: str,
    auto_nuc: AutoNucConfig,
    cal_file: Path | None = None,
) -> None:
    import cv2

    help_text = (
        "q/Esc quit  c force shutter NUC now  u uniform-scene ref\n"
        "n toggle NUC  o toggle column-offset  ,/. palette  s snapshot\n"
        "d toggle denoise  e toggle enhance  a toggle AGC  z sharpness (soft/normal/sharp)"
    )
    print(help_text)
    palette_index = list(PALETTE_NAMES).index(palette) if palette in PALETTE_NAMES else 0
    nuc_on = True
    options = options_for_stage(stage, palette, scale)
    reference: NucReference | None = None
    previous: np.ndarray | None = None
    radiometry = Radiometry()
    last_nuc_at: float | None = None
    out_dir.mkdir(parents=True, exist_ok=True)
    cal_path = cal_file or (out_dir / "calibration.json")
    if cal_path.is_file():
        loaded = apply_to_radiometry(load_calibration(cal_path), radiometry)
        print(f"loaded {loaded} calibration point(s) from {cal_path}")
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
        fpn_previous = None
        auto_state = AutoNucState()
        print("startup shutter NUC ready; auto NUC stays on")
        while True:
            parsed = parse_frame(camera.read())
            options.palette = PALETTE_NAMES[palette_index]
            now = time.time()
            if nuc_on and reference is not None:
                measured = apply_nuc_map(parsed.counts, reference, column_offset=False, replace_bad=True)
                reason = nuc_due(auto_nuc, now, last_nuc_at, measured, fpn_previous, auto_state)
                fpn_previous = measured
                if reason in {"interval", "drift"}:
                    live = parsed
                    new_ref, shutter, _, closed_parsed = collect_shutter_reference(camera, live.counts, created_at=now)
                    if new_ref is not None:
                        reference = new_ref
                        last_nuc_at = now
                        _anchor_radiometry(radiometry, reference, closed_parsed[-1])
                        previous = None
                        fpn_previous = None
                        auto_state = AutoNucState()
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
            view = _compose_view(
                result,
                parsed,
                palette=options.palette,
                nuc_on=nuc_on,
                method=method,
                scale=1,
                sharpness=options.sharpness,
            )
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
            elif key == ord("z"):
                current = options.sharpness if options.sharpness in SHARPNESS_NAMES else "normal"
                nxt = SHARPNESS_NAMES[(SHARPNESS_NAMES.index(current) + 1) % len(SHARPNESS_NAMES)]
                palette_name = PALETTE_NAMES[palette_index]
                options = sharpness_options(nxt, palette_name, scale)
                previous = None
                print(f"sharpness {options.sharpness}")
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
                fpn_previous = None
                auto_state = AutoNucState()
                print(f"uniform-scene reference from {reference.n_frames} frames")
            elif key == ord("c"):
                live = parse_frame(camera.read())
                reference, closed_parsed = _acquire_reference(camera, live.counts, time.time())
                if closed_parsed:
                    _anchor_radiometry(radiometry, reference, closed_parsed[-1])
                nuc_on = True
                last_nuc_at = time.time()
                previous = None
                fpn_previous = None
                auto_state = AutoNucState()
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
    parser.add_argument("--stage2", action="store_true", help="use the Stage 2 processing path")
    parser.add_argument("--stage3", action="store_true", help="use the over-smoothed Stage 3 processing path")
    parser.add_argument("--nuc-interval", type=float, default=120.0, help="automatic shutter NUC period in seconds")
    parser.add_argument("--cal-point", type=int, default=None, help="capture a calibration point and exit")
    parser.add_argument("--cal-celsius", type=float, default=None, help="known temperature in Celsius for --cal-point")
    parser.add_argument("--cal-roi", default="0.32,0.50,0.28,0.46", help="ROI as x0,x1,y0,y1 fractions of the 256x192 image")
    parser.add_argument("--cal-label", default="", help="text label stored with the calibration point")
    parser.add_argument("--cal-source", default="", help="source of the known temperature")
    parser.add_argument("--cal-time", default="", help="local timestamp of the known temperature (ISO-8601)")
    parser.add_argument("--cal-file", type=Path, default=None, help="calibration JSON to read or update")
    parser.add_argument("--cal-frames", type=int, default=24, help="live frames to average for a calibration point")
    parser.add_argument("--source", default=None, help="camera index, camera:0, or path to a recorded .npz clip")
    parser.add_argument("--direct", action="store_true", help="use the pre-API capture loop (fallback)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from kitku_thermal.capture.windows import WindowsMsmfCamera

    camera = WindowsMsmfCamera(index=args.index)
    auto_nuc = AutoNucConfig(
        interval_s=args.nuc_interval,
        min_interval_s=min(60.0, max(15.0, float(args.nuc_interval))),
    )
    if args.stage1:
        stage = "stage1"
    elif args.stage2:
        stage = "stage2"
    elif args.stage3:
        stage = "stage3"
    else:
        stage = "stage4"
    cal_file = args.cal_file or (args.out / "calibration.json")
    source_spec = args.source if args.source is not None else args.index
    try:
        if args.cal_point is None and not args.auto and not args.direct:
            from kitku_thermal.api.sources import open_source

            run_interactive(
                camera,
                args.out,
                palette=args.palette,
                scale=args.scale,
                stage=stage,
                auto_nuc=auto_nuc,
                cal_file=cal_file,
                source=open_source(source_spec),
                use_pipeline=True,
            )
            return 0
        camera.open()
        if args.cal_point is not None:
            if args.cal_celsius is None:
                raise SystemExit("--cal-celsius is required with --cal-point")
            report = run_cal_capture(
                camera,
                args.out,
                point_id=args.cal_point,
                celsius=args.cal_celsius,
                roi_text=args.cal_roi,
                label=args.cal_label,
                source=args.cal_source,
                known_time=args.cal_time,
                n_live=args.cal_frames,
                cal_file=cal_file,
            )
            print(json.dumps(report, indent=2, default=str))
        elif args.auto:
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
                stage=stage,
                auto_nuc=auto_nuc,
                cal_file=cal_file,
                use_pipeline=False,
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

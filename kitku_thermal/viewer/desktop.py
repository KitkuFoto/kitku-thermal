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
from kitku_thermal.core.nuc import NucReference, average_frames
from kitku_thermal.core.palettes import PALETTE_NAMES
from kitku_thermal.core.render import RenderResult, render_rgb

WINDOW_NAME = "kitku_thermal"
DEFAULT_SCALE = 4
SHUTTER_HOLD_S = 1.2
SHUTTER_FRAMES = 12
CALIBRATE_OPEN_FRAMES = 8


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _compose_view(result: RenderResult, parsed: ParsedFrame, *, palette: str, nuc_on: bool, method: str, scale: int) -> np.ndarray:
    import cv2

    rgb = result.rgb
    if scale > 1:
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


def collect_shutter_reference(camera, open_counts: np.ndarray) -> tuple[NucReference | None, dict]:
    """Hold 0x8000, average frames, then request raw again so the shutter can open."""
    report: dict = {"command_close": None, "command_reopen": None, "worked": False}
    open_stats = _frame_stats(open_counts)
    report["open_stats"] = open_stats
    report["command_close"] = camera.close_shutter()
    closed: list[np.ndarray] = []
    first_closed = None
    deadline = time.time() + SHUTTER_HOLD_S
    while time.time() < deadline or len(closed) < SHUTTER_FRAMES:
        camera.close_shutter()
        parsed = parse_frame(camera.read())
        closed.append(parsed.counts)
        if first_closed is None:
            first_closed = parsed.counts
        if len(closed) >= SHUTTER_FRAMES * 2:
            break
    closed_avg = average_frames(closed)
    closed_stats = _frame_stats(closed_avg)
    report["closed_stats"] = closed_stats
    report["n_closed_frames"] = len(closed)
    report["mean_abs_diff"] = float(np.abs(closed_avg - open_counts.astype(np.float64)).mean())
    report["worked"] = _looks_like_closed_shutter(open_stats, closed_stats, report["mean_abs_diff"])
    report["command_reopen"] = camera.request_raw()
    # Wait until the picture is no longer stuck on the closed-shutter look, or time out.
    wait_deadline = time.time() + 2.0
    reopened = False
    last = closed_avg
    while time.time() < wait_deadline:
        parsed = parse_frame(camera.read())
        last = parsed.counts
        diff = float(np.abs(parsed.counts.astype(np.float64) - closed_avg).mean())
        if diff > 20.0:
            reopened = True
            break
    report["reopened"] = reopened
    report["reopen_stats"] = _frame_stats(last)
    if report["worked"]:
        reference = NucReference(flat=closed_avg, method="shutter", n_frames=len(closed))
        return reference, report
    return None, report


def collect_uniform_reference(camera, n_frames: int = CALIBRATE_OPEN_FRAMES) -> NucReference:
    frames = [parse_frame(item).counts for item in camera.read_many(n_frames)]
    return NucReference(flat=average_frames(frames), method="uniform_scene", n_frames=n_frames)


def _render_state(parsed: ParsedFrame, reference, nuc_on: bool, column_offset: bool, palette: str) -> RenderResult:
    use_ref = reference if nuc_on else None
    apply = bool(nuc_on and (reference is not None or column_offset))
    return render_rgb(
        parsed.counts,
        reference=use_ref,
        column_offset=column_offset if nuc_on else False,
        apply_nuc=apply,
        palette=palette,
    )


def run_auto(camera, out_dir: Path, *, palette: str, scale: int, show_window: bool) -> dict:
    import cv2

    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {"started_utc": datetime.now(timezone.utc).isoformat()}
    camera.flush(8)
    parsed = parse_frame(camera.read())
    report["identity"] = {"model": parsed.model, "serial": parsed.serial, "ascii_fields": list(parsed.ascii_fields)}
    before = _render_state(parsed, None, nuc_on=False, column_offset=False, palette=palette)
    before_view = _compose_view(before, parsed, palette=palette, nuc_on=False, method="", scale=scale)
    report["before"] = _save_snapshot(out_dir, "before_nuc", parsed, before_view)
    report["before_stats"] = _frame_stats(parsed.counts)

    reference, shutter = collect_shutter_reference(camera, parsed.counts)
    report["shutter"] = shutter
    if reference is not None:
        # Save a mid-shutter look if we still have the reference as the picture.
        closed_parsed = ParsedFrame(
            counts=reference.flat,
            meta=parsed.meta,
            full=parsed.full,
            serial=parsed.serial,
            model=parsed.model,
            ascii_fields=parsed.ascii_fields,
        )
        closed_render = render_rgb(reference.flat, apply_nuc=False, palette=palette)
        closed_view = _compose_view(closed_render, closed_parsed, palette=palette, nuc_on=False, method="shutter-closed", scale=scale)
        report["shutter_closed"] = _save_snapshot(out_dir, "shutter_closed", parsed, closed_view)
        ref_path = out_dir / "shutter_reference.npy"
        np.save(str(ref_path), reference.flat)
        report["shutter_reference"] = str(ref_path)

    parsed_after = parse_frame(camera.read())
    if reference is None:
        # Column-offset only, still a useful V2 improvement without a reference.
        after = _render_state(parsed_after, None, nuc_on=True, column_offset=True, palette=palette)
        method = "column-offset"
    else:
        after = _render_state(parsed_after, reference, nuc_on=True, column_offset=True, palette=palette)
        method = "shutter+column"
    after_view = _compose_view(after, parsed_after, palette=palette, nuc_on=True, method=method, scale=scale)
    report["after"] = _save_snapshot(out_dir, "after_nuc", parsed_after, after_view)
    report["after_stats"] = _frame_stats(after.values)
    report["after_method"] = method
    report["command_log"] = camera.command_log

    if show_window:
        cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_AUTOSIZE)
        cv2.imshow(WINDOW_NAME, cv2.cvtColor(after_view, cv2.COLOR_RGB2BGR))
        cv2.waitKey(1500)
        cv2.destroyWindow(WINDOW_NAME)
        cv2.waitKey(1)

    path = out_dir / "stage1_report.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    report["report_path"] = str(path)
    return report


def run_interactive(camera, out_dir: Path, *, palette: str, scale: int) -> None:
    import cv2

    help_text = (
        "q/Esc quit  c calibrate (shutter or current)  u uniform-scene ref\n"
        "n toggle NUC  o toggle column-offset  ,/. palette  s snapshot"
    )
    print(help_text)
    palette_index = list(PALETTE_NAMES).index(palette) if palette in PALETTE_NAMES else 0
    nuc_on = False
    column_offset = True
    reference: NucReference | None = None
    out_dir.mkdir(parents=True, exist_ok=True)
    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_AUTOSIZE)
    try:
        while True:
            parsed = parse_frame(camera.read())
            current = PALETTE_NAMES[palette_index]
            result = _render_state(parsed, reference, nuc_on, column_offset, current)
            method = ""
            if nuc_on and reference is not None:
                method = reference.method
            elif nuc_on:
                method = "column-offset"
            view = _compose_view(result, parsed, palette=current, nuc_on=nuc_on, method=method, scale=scale)
            cv2.imshow(WINDOW_NAME, cv2.cvtColor(view, cv2.COLOR_RGB2BGR))
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("h"):
                print(help_text)
            elif key == ord("n"):
                nuc_on = not nuc_on
            elif key == ord("o"):
                column_offset = not column_offset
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
                print(f"uniform-scene reference from {reference.n_frames} frames")
            elif key == ord("c"):
                live = parse_frame(camera.read())
                reference, shutter = collect_shutter_reference(camera, live.counts)
                if reference is None:
                    print("shutter reference not confirmed, using current frames as uniform scene")
                    print("shutter report:", json.dumps(shutter, default=str))
                    reference = collect_uniform_reference(camera)
                else:
                    print(f"shutter reference from {reference.n_frames} frames")
                nuc_on = True
    finally:
        cv2.destroyAllWindows()
        cv2.waitKey(1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="T2S+ desktop viewer")
    parser.add_argument("--index", type=int, default=0, help="camera index (default 0)")
    parser.add_argument("--palette", default="ironbow", choices=list(PALETTE_NAMES))
    parser.add_argument("--scale", type=int, default=DEFAULT_SCALE, help="nearest-neighbour scale")
    parser.add_argument("--out", type=Path, default=Path("snapshots"), help="snapshot directory")
    parser.add_argument("--auto", action="store_true", help="capture before/after NUC, test shutter, then exit")
    parser.add_argument("--window", action="store_true", help="in --auto mode, show the after image briefly")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from kitku_thermal.capture.windows import WindowsMsmfCamera

    camera = WindowsMsmfCamera(index=args.index)
    try:
        camera.open()
        if args.auto:
            report = run_auto(camera, args.out, palette=args.palette, scale=args.scale, show_window=args.window)
            print(json.dumps({k: report[k] for k in report if k != "command_log"}, indent=2, default=str))
        else:
            run_interactive(camera, args.out, palette=args.palette, scale=args.scale)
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

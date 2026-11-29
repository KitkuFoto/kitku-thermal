"""Collect a closed-shutter (or uniform-scene) NUC reference from a frame source."""

from __future__ import annotations

import time

import numpy as np

from kitku_thermal.core.frame import ParsedFrame, parse_frame
from kitku_thermal.core.meta import parse_meta
from kitku_thermal.core.nuc import NucReference, build_nuc_reference
from kitku_thermal.core.radiometry import pick_body_temperature

SHUTTER_HOLD_S = 1.8
SHUTTER_FRAMES = 32
CALIBRATE_OPEN_FRAMES = 8


def frame_stats(counts: np.ndarray) -> dict[str, float]:
    values = counts.astype(np.float64)
    col_std = float(values.mean(axis=0).std())
    return {
        "min": float(values.min()),
        "max": float(values.max()),
        "mean": float(values.mean()),
        "std": float(values.std()),
        "col_mean_std": col_std,
    }


def looks_like_closed_shutter(open_stats: dict[str, float], closed_stats: dict[str, float], mean_abs_diff: float) -> bool:
    std_drop = closed_stats["std"] < open_stats["std"] * 0.7
    strong_change = mean_abs_diff > 40.0
    flatter_columns = closed_stats["col_mean_std"] < open_stats["col_mean_std"] * 0.85
    return strong_change or (std_drop and flatter_columns)


def meta_snapshot(parsed: ParsedFrame, label: str) -> dict:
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


def collect_shutter_reference(camera, open_counts: np.ndarray, created_at: float | None = None, stop_event=None) -> tuple[NucReference | None, dict, list[np.ndarray], list[ParsedFrame]]:
    """Hold 0x8000, average frames, then request raw again so the shutter can open."""
    report: dict = {"command_close": None, "command_reopen": None, "worked": False}
    open_stats = frame_stats(open_counts)
    report["open_stats"] = open_stats
    report["command_close"] = camera.close_shutter()
    closed: list[np.ndarray] = []
    closed_parsed: list[ParsedFrame] = []
    deadline = time.time() + SHUTTER_HOLD_S
    while time.time() < deadline or len(closed) < SHUTTER_FRAMES:
        if stop_event is not None and stop_event.is_set():
            break
        camera.close_shutter()
        parsed = parse_frame(camera.read())
        closed.append(parsed.counts)
        closed_parsed.append(parsed)
        if len(closed) >= SHUTTER_FRAMES * 2:
            break
    if not closed:
        report["aborted"] = True
        try:
            report["command_reopen"] = camera.request_raw()
        except Exception as exc:
            report["command_reopen"] = {"error": str(exc)}
        return None, report, closed, closed_parsed
    closed_avg = np.mean(np.stack(closed, axis=0), axis=0)
    closed_stats = frame_stats(closed_avg)
    report["closed_stats"] = closed_stats
    report["n_closed_frames"] = len(closed)
    report["mean_abs_diff"] = float(np.abs(closed_avg - open_counts.astype(np.float64)).mean())
    report["worked"] = looks_like_closed_shutter(open_stats, closed_stats, report["mean_abs_diff"])
    report["meta_closed"] = meta_snapshot(closed_parsed[-1], "shutter_closed")
    report["command_reopen"] = camera.request_raw()
    change = max(float(report["mean_abs_diff"]), 1.0)
    reopen_threshold = max(80.0, 0.25 * change)
    report["reopen_threshold"] = reopen_threshold
    wait_deadline = time.time() + 4.0
    reopened = False
    last = closed_parsed[-1]
    while time.time() < wait_deadline:
        if stop_event is not None and stop_event.is_set():
            break
        parsed = parse_frame(camera.read())
        last = parsed
        diff = float(np.abs(parsed.counts.astype(np.float64) - closed_avg).mean())
        if diff > reopen_threshold:
            reopened = True
            break
    report["reopened"] = reopened
    report["reopen_stats"] = frame_stats(last.counts)
    report["meta_reopen"] = meta_snapshot(last, "shutter_reopen")
    if report["worked"]:
        reference = build_nuc_reference(closed, method="shutter", created_at=created_at or time.time())
        return reference, report, closed, closed_parsed
    return None, report, closed, closed_parsed


def collect_uniform_reference(camera, n_frames: int = CALIBRATE_OPEN_FRAMES) -> NucReference:
    if hasattr(camera, "read_many"):
        buffers = camera.read_many(n_frames)
    else:
        buffers = [camera.read() for _ in range(n_frames)]
    frames = [parse_frame(item).counts for item in buffers]
    return build_nuc_reference(frames, method="uniform_scene", created_at=time.time())


def acquire_reference(camera, open_counts: np.ndarray, created_at: float | None = None, stop_event=None) -> tuple[NucReference, list[ParsedFrame] | None, dict]:
    """Prefer a confirmed closed-shutter stack, otherwise a uniform-scene average."""
    reference, report, _, closed_parsed = collect_shutter_reference(
        camera, open_counts, created_at=created_at, stop_event=stop_event
    )
    if reference is None:
        if stop_event is not None and stop_event.is_set():
            raise RuntimeError("NUC aborted")
        reference = collect_uniform_reference(camera)
        return reference, None, report
    return reference, closed_parsed, report

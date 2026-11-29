"""Live processing pipeline: capture, NUC, render, temperature, events."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np

from kitku_thermal.api.schema import default_params, params_to_options, preset_keys, presets, validate_params
from kitku_thermal.api.sources import CameraSource, MockSource, open_source
from kitku_thermal.api.snapshot import save_snapshot as _save_snapshot
from kitku_thermal.capture.shutter import acquire_reference, collect_uniform_reference
from kitku_thermal.core.calibration import apply_to_radiometry, load_calibration
from kitku_thermal.core.frame import IMAGE_ROWS, parse_frame
from kitku_thermal.core.nuc import AutoNucConfig, AutoNucState, NucReference, apply_nuc_map, nuc_due
from kitku_thermal.core.radiometry import Radiometry, pick_body_temperature
from kitku_thermal.core.meta import parse_meta
from kitku_thermal.core.render import render_rgb


StatusCallback = Callable[..., None]
FrameCallback = Callable[["Frame"], None]


@dataclass
class Frame:
    """One processed output. Arrays stay valid until the caller mutates them."""

    rgb: np.ndarray
    temp_c: np.ndarray
    raw: np.ndarray
    frame_id: int
    ts: float
    stats: dict[str, Any] = field(default_factory=dict)


class Pipeline:
    """Thread-safe capture and processing loop for a camera or mock clip.

    Callbacks run on the worker thread. A GUI should marshal them to its
    own thread. set_params() may be called from any thread and takes effect
    on the next frame.
    """

    def __init__(self, source, cal_file: str | Path | None = None) -> None:
        self._source = open_source(source)
        self._cal_file = Path(cal_file) if cal_file else None
        self._lock = threading.RLock()
        self._params = default_params()
        self._running = False
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._nuc_request = threading.Event()
        self._uniform_request = threading.Event()
        self._latest: Frame | None = None
        self._status_cbs: list[StatusCallback] = []
        self._frame_cbs: list[FrameCallback] = []
        self._reference: NucReference | None = None
        self._radiometry = Radiometry()
        self._previous: np.ndarray | None = None
        self._fpn_previous: np.ndarray | None = None
        self._auto_nuc_state = AutoNucState()
        self._gray_to_counts: np.ndarray | None = None
        self._frame_id = 0
        self._last_nuc_at: float | None = None
        self._started = threading.Event()
        if self._cal_file and self._cal_file.is_file():
            apply_to_radiometry(load_calibration(self._cal_file), self._radiometry)

    def on_status(self, callback: StatusCallback) -> None:
        self._status_cbs.append(callback)

    def on_frame(self, callback: FrameCallback) -> None:
        self._frame_cbs.append(callback)

    def _emit(self, event: str, **info: Any) -> None:
        for callback in list(self._status_cbs):
            try:
                callback(event, info)
            except TypeError:
                try:
                    callback(event, **info)
                except Exception:
                    pass
            except Exception:
                pass

    def param_schema(self) -> list[dict]:
        from kitku_thermal.api.schema import param_schema

        return param_schema()

    def get_params(self) -> dict:
        with self._lock:
            return dict(self._params)

    def set_params(self, updates: dict) -> dict:
        """Apply a partial parameter update from the next frame.

        Setting `sharpness` to a named preset applies only that preset's own
        keys (see preset_keys()); palette, scale, and NUC/units are left
        unchanged. If a later (or same) update changes one of those keys,
        `sharpness` becomes `custom`.
        """
        cleaned = validate_params(updates)
        owned = set(preset_keys())
        with self._lock:
            merged = dict(self._params)
            name = cleaned.get("sharpness", merged.get("sharpness"))
            if "sharpness" in cleaned and cleaned["sharpness"] not in {"", "custom"}:
                preset = presets().get(cleaned["sharpness"])
                if preset:
                    for key in owned:
                        if key in preset:
                            merged[key] = preset[key]
                    merged["sharpness"] = cleaned["sharpness"]
                    name = cleaned["sharpness"]
            for key, value in cleaned.items():
                if key == "sharpness" and value not in {"", "custom"}:
                    continue
                merged[key] = value
            if name not in {"", "custom", None} and name in presets():
                preset = presets()[name]
                for key in owned:
                    if key in preset and merged.get(key) != preset[key]:
                        merged["sharpness"] = "custom"
                        break
            elif cleaned.get("sharpness") == "custom":
                merged["sharpness"] = "custom"
            if "emissivity" in cleaned and self._radiometry is not None:
                self._radiometry.emissivity = float(cleaned["emissivity"])
            self._params = merged
            return dict(self._params)

    def latest_frame(self) -> Frame | None:
        with self._lock:
            return self._latest

    def is_running(self) -> bool:
        return self._running

    def describe(self) -> dict[str, Any]:
        if hasattr(self._source, "describe"):
            return self._source.describe()
        return {"kind": getattr(self._source, "kind", "source"), "id": repr(self._source)}

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._stop.clear()
            self._nuc_request.clear()
            self._started.clear()
            self._thread = threading.Thread(target=self._run, name="kitku-thermal-pipeline", daemon=True)
            self._running = True
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if hasattr(self._source, "interrupt"):
            try:
                self._source.interrupt()
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.85)
        try:
            if self._source.is_open():
                self._source.close()
        except Exception:
            pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.1)
        with self._lock:
            self._running = False
            self._thread = None

    def nuc(self, mode: str = "shutter") -> None:
        """Request a shutter NUC (default) or a uniform-scene reference."""
        if mode == "uniform":
            self._uniform_request.set()
        else:
            self._nuc_request.set()

    def temp_at(self, x: float, y: float, space: str = "sensor") -> float | None:
        """Temperature at (x column, y row).

        `space` is `sensor` for the 256x192 field (default) or `rgb` for
        coordinates in the current `frame.rgb` image. The value follows
        the selected `units` parameter (°C/°F).
        """
        if space not in {"sensor", "rgb"}:
            raise ValueError("space must be 'sensor' or 'rgb'")
        frame = self.latest_frame()
        if frame is None or frame.temp_c.size == 0:
            return None
        temp = np.asarray(frame.temp_c, dtype=np.float32)
        rows, cols = temp.shape
        rx, ry = float(x), float(y)
        if space == "rgb":
            rgb = frame.rgb
            if rgb is None or rgb.shape[0] == 0 or rgb.shape[1] == 0:
                return None
            rx = rx * cols / float(rgb.shape[1])
            ry = ry * rows / float(rgb.shape[0])
        col = int(round(rx))
        row = int(round(ry))
        if not (0 <= row < rows and 0 <= col < cols):
            return None
        value = float(temp[row, col])
        if not np.isfinite(value):
            return None
        with self._lock:
            units = self._params.get("units", "C")
        if units == "F":
            return value * 9.0 / 5.0 + 32.0
        return value

    def lut_temp(self, index: float) -> float | None:
        """Temperature for a palette index (0=cold end, 255=hot end) under the current AGC.

        Follows the selected `units`. Returns None when radiometry is not ready.
        """
        with self._lock:
            lut = None if self._gray_to_counts is None else np.asarray(self._gray_to_counts, dtype=np.float64)
            units = self._params.get("units", "C")
            radio = self._radiometry
        if lut is None or lut.size < 2 or radio is None or not radio.is_ready():
            return None
        idx = int(round(float(index)))
        idx = 0 if idx < 0 else 255 if idx > 255 else idx
        if idx >= lut.size:
            idx = int(lut.size - 1)
        count = float(lut[idx])
        if not np.isfinite(count):
            return None
        value = float(radio.counts_to_c(count))
        if not np.isfinite(value):
            return None
        if units == "F":
            return value * 9.0 / 5.0 + 32.0
        return value

    def save_snapshot(self, path: str | Path, frame: Frame | None = None, raw: bool = True) -> dict[str, str]:
        if frame is None:
            frame = self.latest_frame()
        if frame is None:
            raise RuntimeError("no frame to save")
        return _save_snapshot(path, frame, raw=raw)

    def _anchor(self, reference: NucReference, parsed) -> None:
        info = parse_meta(parsed.meta)
        temp, source = pick_body_temperature(info)
        level = float(reference.level if reference.level is not None else reference.flat.mean())
        if temp is not None:
            self._radiometry.set_planck_shutter(level, temp, info, source=f"fpa_as_shutter:{source}")
            with self._lock:
                emis = self._params.get("emissivity")
            if emis is not None:
                self._radiometry.emissivity = float(emis)

    def _do_nuc(self, open_counts: np.ndarray) -> None:
        self._emit("nuc_running")
        try:
            reference, closed_parsed, report = acquire_reference(self._source, open_counts, created_at=time.time(), stop_event=self._stop)
            self._reference = reference
            self._last_nuc_at = time.time()
            self._previous = None
            self._fpn_previous = None
            self._auto_nuc_state = AutoNucState()
            if closed_parsed:
                self._anchor(reference, closed_parsed[-1])
            self._emit(
                "nuc_done",
                n_frames=int(reference.n_frames),
                method=reference.method,
                worked=bool(report.get("worked")),
            )
        except Exception as exc:
            self._emit("error", msg=str(exc))
            self._emit("nuc_done", n_frames=0, method="", worked=False)

    def _build_frame(self, raw: np.ndarray, params: dict) -> Frame:
        parsed = parse_frame(raw)
        nuc_on = bool(params.get("nuc_enabled", True) and params.get("apply_nuc", True))
        options = params_to_options(params)
        auto = AutoNucConfig(
            interval_s=float(params.get("nuc_interval", 120.0)),
            min_interval_s=float(params.get("nuc_min_interval", 60.0)),
            drift_enabled=bool(params.get("auto_nuc_drift", True)),
        )
        now = time.time()
        if nuc_on and params.get("auto_nuc", True) and self._reference is not None:
            measured = apply_nuc_map(parsed.counts, self._reference, column_offset=False, replace_bad=False)
            reason = nuc_due(
                auto,
                now,
                self._last_nuc_at,
                measured,
                self._fpn_previous,
                self._auto_nuc_state,
            )
            self._fpn_previous = measured
            if reason in {"interval", "drift"}:
                self._do_nuc(parsed.counts)
                parsed = parse_frame(self._source.read())
        result = render_rgb(
            parsed.counts,
            reference=self._reference if nuc_on else None,
            previous=self._previous if options.temporal and nuc_on else None,
            options=options,
            radiometry=self._radiometry if self._radiometry.is_ready() else None,
        )
        if result.gray_to_counts is not None:
            self._gray_to_counts = np.asarray(result.gray_to_counts, dtype=np.float64)
        if nuc_on and options.temporal:
            self._previous = result.values
        else:
            self._previous = None
        values = result.values
        if self._radiometry.is_ready():
            temp = np.asarray(self._radiometry.counts_to_c(values), dtype=np.float32)
        else:
            temp = np.full(values.shape, np.nan, dtype=np.float32)
        finite = np.isfinite(temp)
        if finite.any():
            min_c = float(temp[finite].min())
            max_c = float(temp[finite].max())
            flat = np.where(finite, temp, np.inf)
            min_idx = np.unravel_index(int(np.argmin(flat)), temp.shape)
            flat_max = np.where(finite, temp, -np.inf)
            max_idx = np.unravel_index(int(np.argmax(flat_max)), temp.shape)
        else:
            min_c = max_c = float("nan")
            min_idx = max_idx = (values.shape[0] // 2, values.shape[1] // 2)
        centre_c = float(temp[values.shape[0] // 2, values.shape[1] // 2])
        unit = str(params.get("units") or "C")
        if unit == "F":
            def _conv(celsius: float) -> float:
                if not np.isfinite(celsius):
                    return float("nan")
                return celsius * 9.0 / 5.0 + 32.0
        else:
            unit = "C"

            def _conv(celsius: float) -> float:
                return celsius

        stats = {
            "min_c": min_c,
            "max_c": max_c,
            "center_c": centre_c,
            "min": _conv(min_c),
            "max": _conv(max_c),
            "center": _conv(centre_c),
            "mid_c": float("nan"),
            "mid": float("nan"),
            "unit": unit,
            "min_xy": (int(min_idx[1]), int(min_idx[0])),
            "max_xy": (int(max_idx[1]), int(max_idx[0])),
            "min_counts": float(result.minimum),
            "max_counts": float(result.maximum),
            "center_counts": float(result.centre),
            "approximate_temp": bool(result.approximate_temp) if self._radiometry.is_ready() else True,
        }
        if self._radiometry.is_ready() and result.gray_to_counts is not None and result.gray_to_counts.size:
            mid_count = float(result.gray_to_counts[min(128, result.gray_to_counts.size - 1)])
            mid_c = float(self._radiometry.counts_to_c(mid_count))
            stats["mid_c"] = mid_c
            stats["mid"] = _conv(mid_c)
        elif np.isfinite(min_c) and np.isfinite(max_c):
            mid_c = 0.5 * (min_c + max_c)
            stats["mid_c"] = mid_c
            stats["mid"] = _conv(mid_c)
        self._frame_id += 1
        return Frame(
            rgb=np.ascontiguousarray(result.rgb, dtype=np.uint8),
            temp_c=temp,
            raw=np.ascontiguousarray(parsed.full, dtype=np.uint16),
            frame_id=self._frame_id,
            ts=now,
            stats=stats,
        )

    def _run(self) -> None:
        try:
            self._source.open()
        except Exception as exc:
            self._running = False
            self._started.set()
            self._emit("error", msg=str(exc))
            return
        self._emit("connected")
        try:
            if hasattr(self._source, "flush"):
                self._source.flush(6)
            self._started.set()
            last_fps_at = time.time()
            fps_count = 0
            pending_startup_nuc = True
            while not self._stop.is_set():
                loop_t0 = time.perf_counter()
                if self._nuc_request.is_set():
                    self._nuc_request.clear()
                    try:
                        live = parse_frame(self._source.read())
                        self._do_nuc(live.counts)
                    except Exception as exc:
                        self._emit("error", msg=str(exc))
                if self._uniform_request.is_set():
                    self._uniform_request.clear()
                    self._emit("nuc_running")
                    try:
                        self._reference = collect_uniform_reference(self._source)
                        self._last_nuc_at = time.time()
                        self._previous = None
                        self._fpn_previous = None
                        self._auto_nuc_state = AutoNucState()
                        self._emit("nuc_done", n_frames=int(self._reference.n_frames), method=self._reference.method, worked=True)
                    except Exception as exc:
                        self._emit("error", msg=str(exc))
                        self._emit("nuc_done", n_frames=0, method="uniform_scene", worked=False)
                try:
                    raw = self._source.read()
                except Exception as exc:
                    self._emit("error", msg=str(exc))
                    break
                with self._lock:
                    params = dict(self._params)
                try:
                    frame = self._build_frame(raw, params)
                except Exception as exc:
                    self._emit("error", msg=str(exc))
                    continue
                with self._lock:
                    self._latest = frame
                for callback in list(self._frame_cbs):
                    try:
                        callback(frame)
                    except Exception:
                        pass
                if pending_startup_nuc:
                    pending_startup_nuc = False
                    with self._lock:
                        want_nuc = bool(self._params.get("nuc_enabled", True))
                    if want_nuc and not self._stop.is_set():
                        try:
                            self._do_nuc(parse_frame(frame.raw).counts)
                        except Exception as exc:
                            self._emit("error", msg=str(exc))
                fps_count += 1
                now = time.time()
                if now - last_fps_at >= 1.0:
                    self._emit("fps", fps=fps_count / (now - last_fps_at))
                    fps_count = 0
                    last_fps_at = now
                cap = float(params.get("max_fps") or 0.0)
                if cap > 0:
                    remain = (1.0 / cap) - (time.perf_counter() - loop_t0)
                    if remain > 0:
                        self._stop.wait(timeout=remain)
        finally:
            self._started.set()
            try:
                self._source.close()
            except Exception:
                pass
            self._running = False
            self._emit("disconnected")

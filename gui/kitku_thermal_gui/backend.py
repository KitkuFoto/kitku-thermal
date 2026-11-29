# Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Bridge between the kitku_thermal Pipeline and the QML user interface.

Only the public core API is used: list_devices, Pipeline, MockSource,
param_schema, presets and palettes. Pipeline callbacks arrive on the worker
thread and are forwarded through a queued Qt signal; frames are pulled from
latest_frame() on a GUI timer, so nothing is queued.
"""

from __future__ import annotations

import math
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QStandardPaths, QTimer, Signal, Slot

import kitku_thermal as kt

from . import labels
from .images import FrameProvider, rgb_to_qimage


def _finite(value) -> bool:
    try:
        return value is not None and math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


class _Bridge(QObject):
    """Lives on the GUI thread; signals emitted from workers are queued."""

    status = Signal(str, "QVariantMap")
    opened = Signal(object, str)
    open_failed = Signal(str, str)
    closed = Signal()
    devices = Signal(list)


class Backend(QObject):
    devicesChanged = Signal()
    connectionChanged = Signal()
    fpsChanged = Signal()
    nucRunningChanged = Signal()
    paramsChanged = Signal()
    presetChanged = Signal()
    frameChanged = Signal()
    spotChanged = Signal()
    toast = Signal(str)

    def __init__(self, provider: FrameProvider, *, cal_file: str | None = None,
                 mock_fps: float | None = None, snapshot_dir: str | None = None,
                 max_view_fps: float = 25.0) -> None:
        super().__init__()
        self._provider = provider
        self._cal_file = cal_file
        self._mock_fps = mock_fps
        self._bridge = _Bridge()
        self._bridge.status.connect(self._on_status)
        self._bridge.opened.connect(self._on_opened)
        self._bridge.open_failed.connect(self._on_open_failed)
        self._bridge.closed.connect(self._on_closed)
        self._bridge.devices.connect(self._on_devices)

        self._schema = kt.param_schema()
        self._spec = {item["key"]: item for item in self._schema}
        self._presets = kt.presets()
        self._luts = kt.palettes()
        self._preset_keys = set(kt.preset_keys())
        self._params = {item["key"]: item["default"] for item in self._schema}

        self._pipe = None
        self._pending_pipe = None
        self._devices: list[dict] = []
        self._source_id = ""
        self._source_name = ""
        self._state = "disconnected"
        self._state_text = "Rozłączono"
        self._fps = 0.0
        self._nuc_running = False
        self._last_nuc = ""
        self._busy = False

        self._frame_id = 0
        self._core_frame_id = -1
        self._frame_size = (0, 0)
        self._stats: dict = {}
        self._ticks: list = []
        self._spot = None  # (nx, ny)
        self._spot_text = ""

        base = snapshot_dir or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        self._snapshot_dir = Path(base or Path.home()) / ("" if snapshot_dir else "Kitku Thermal")

        self._timer = QTimer(self)
        self._timer.setInterval(max(10, int(1000.0 / max(1.0, max_view_fps))))
        self._timer.timeout.connect(self._poll)
        self._timer.start()

    # ------------------------------------------------------------ devices
    @Slot()
    def refreshDevices(self) -> None:  # noqa: N802
        def work():
            try:
                found = kt.list_devices()
            except Exception:
                found = []
            self._bridge.devices.emit(found)

        threading.Thread(target=work, name="kitku-gui-devices", daemon=True).start()

    def add_source(self, source_id: str, name: str | None = None) -> None:
        if not any(d["id"] == source_id for d in self._devices):
            label = name or (f"Nagranie {Path(source_id[5:]).name}" if source_id.startswith("mock:") else source_id)
            self._devices.insert(0, {"id": source_id, "name": label, "kind": "mock" if source_id.startswith("mock:") else "camera", "manual": True})
            self.devicesChanged.emit()

    def _on_devices(self, found: list) -> None:
        merged = [d for d in self._devices if d.get("manual")]
        for dev in found:
            ident = str(dev.get("id"))
            if any(d["id"] == ident for d in merged):
                continue
            name = str(dev.get("name", ident))
            if dev.get("kind") == "mock":
                name = f"Nagranie: {Path(str(dev.get('path', ident[5:]))).name}"
            merged.append({"id": ident, "name": name, "kind": str(dev.get("kind", "")),
                           "preferred": bool(dev.get("preferred", False))})
        names = [d["name"] for d in merged]
        for d in merged:
            if names.count(d["name"]) > 1 and d["id"].startswith("mock:"):
                d["name"] += f" ({Path(d['id'][5:]).parent.name})"
        self._devices = merged
        self.devicesChanged.emit()
        if not self._source_id and self._state == "disconnected" and merged:
            cams = [d for d in merged if d["kind"] == "camera"]
            best = [d for d in cams if d.get("preferred")]
            self.connectSource((best or cams or merged)[0]["id"])

    def _get_devices(self):
        return self._devices

    devices = Property("QVariantList", _get_devices, notify=devicesChanged)

    def _get_source_id(self):
        return self._source_id

    sourceId = Property(str, _get_source_id, notify=connectionChanged)

    # --------------------------------------------------------- connection
    def _make_source(self, ident: str):
        # The core picks the clip's own rate (or 25 fps); override only on request.
        if ident.startswith("mock:") and self._mock_fps is not None:
            return kt.MockSource(ident[5:], loop=True, fps=self._mock_fps)
        return ident

    @Slot(str)
    def connectSource(self, ident: str) -> None:  # noqa: N802
        if self._busy or not ident:
            return
        self._busy = True
        old = self._pipe
        self._pipe = None
        self._source_id = ident
        self._source_name = next((d["name"] for d in self._devices if d["id"] == ident), ident)
        self._set_state("connecting", "Łączenie…")
        params = dict(self._params)

        def work():
            if old is not None:
                try:
                    old.stop()
                except Exception:
                    pass
            try:
                pipe = kt.Pipeline(self._make_source(ident), cal_file=self._cal_file)
                if params.get("sharpness") == "custom":
                    pipe.set_params({k: v for k, v in params.items() if k != "sharpness"})
                else:
                    pipe.set_params(params)
                pipe.on_status(lambda event, info=None, **kw: self._bridge.status.emit(
                    str(event), dict(info) if isinstance(info, dict) else dict(kw)))
                self._bridge.opened.emit(pipe, ident)
                pipe.start()
            except Exception as exc:
                self._bridge.open_failed.emit(ident, str(exc))

        threading.Thread(target=work, name="kitku-gui-connect", daemon=True).start()

    @Slot()
    def disconnectSource(self) -> None:  # noqa: N802
        pipe = self._pipe
        self._pipe = None
        if pipe is None:
            self._set_state("disconnected", "Rozłączono")
            return
        self._busy = True
        self._set_state("connecting", "Rozłączanie…")

        def work():
            try:
                pipe.stop()
            finally:
                self._bridge.closed.emit()

        threading.Thread(target=work, name="kitku-gui-stop", daemon=True).start()

    def shutdown(self) -> None:
        self._timer.stop()
        pipe, self._pipe = self._pipe, None
        if pipe is not None:
            try:
                pipe.stop()
            except Exception:
                pass

    def _on_opened(self, pipe, ident: str) -> None:
        self._busy = False
        if ident != self._source_id:
            threading.Thread(target=pipe.stop, daemon=True).start()
            return
        self._pipe = pipe
        self._core_frame_id = -1

    def _on_open_failed(self, ident: str, msg: str) -> None:
        self._busy = False
        self._set_state("error", f"Błąd: {msg}")
        self.toast.emit(f"Nie udało się otworzyć źródła: {msg}")

    def _on_closed(self) -> None:
        self._busy = False
        self._fps = 0.0
        self.fpsChanged.emit()
        self._set_state("disconnected", "Rozłączono")

    def _on_status(self, event: str, info: dict) -> None:
        if event == "connected":
            self._set_state("connected", "Połączono")
        elif event == "disconnected":
            self._fps = 0.0
            self.fpsChanged.emit()
            if self._state != "error":
                self._set_state("disconnected", "Rozłączono")
            self._set_nuc(False)
        elif event == "nuc_running":
            self._set_nuc(True)
        elif event == "nuc_done":
            self._set_nuc(False)
            ok = bool(info.get("worked", False))
            self._last_nuc = time.strftime("%H:%M:%S")
            self.toast.emit("NUC zakończony" if ok else "NUC nie powiódł się")
        elif event == "fps":
            self._fps = float(info.get("fps", 0.0))
            self.fpsChanged.emit()
        elif event == "error":
            msg = str(info.get("msg", ""))
            self.toast.emit(f"Błąd: {msg}")
            if self._state != "connected":
                self._set_state("error", f"Błąd: {msg}")

    def _set_state(self, state: str, text: str) -> None:
        self._state, self._state_text = state, text
        self.connectionChanged.emit()

    def _set_nuc(self, running: bool) -> None:
        if running != self._nuc_running:
            self._nuc_running = running
            self.nucRunningChanged.emit()

    def _get_state(self):
        return self._state

    def _get_state_text(self):
        return self._state_text

    def _get_source_name(self):
        return self._source_name

    def _get_fps(self):
        return self._fps

    def _get_nuc_running(self):
        return self._nuc_running

    def _get_last_nuc(self):
        return self._last_nuc

    state = Property(str, _get_state, notify=connectionChanged)
    stateText = Property(str, _get_state_text, notify=connectionChanged)
    sourceName = Property(str, _get_source_name, notify=connectionChanged)
    fps = Property(float, _get_fps, notify=fpsChanged)
    nucRunning = Property(bool, _get_nuc_running, notify=nucRunningChanged)
    lastNuc = Property(str, _get_last_nuc, notify=nucRunningChanged)

    # --------------------------------------------------------- parameters
    def _get_groups(self):
        groups = []
        present = []
        for item in self._schema:
            if item["group"] not in present:
                present.append(item["group"])
        order = [g for g in labels.GROUP_ORDER if g in present] + [g for g in present if g not in labels.GROUP_ORDER]
        for name in order:
            items = []
            for item in self._schema:
                if item["group"] != name or item["key"] in labels.HEADER_KEYS:
                    continue
                entry = dict(item)
                entry.setdefault("min", 0)
                entry.setdefault("max", 1)
                entry.setdefault("step", 1 if item["type"] == "int" else 0.01)
                entry["decimals"] = 0 if item["type"] == "int" else labels.decimals_for(entry["step"])
                opts = list(item.get("options") or [])
                entry["options"] = opts
                entry["optionLabels"] = [self._option_label(item, o) for o in opts]
                dep = item.get("enabled_if")
                if isinstance(dep, dict) and "key" in dep:
                    dep = (dep["key"], dep.get("value", True))
                else:
                    dep = labels.ENABLED_IF.get(item["key"])
                entry["depKey"] = dep[0] if dep else ""
                entry["depValue"] = dep[1] if dep else ""
                entry["presetKey"] = item["key"] in self._preset_keys
                items.append(entry)
            if items:
                groups.append({"name": name, "hint": labels.GROUP_HINTS.get(name, ""), "items": items})
        return groups

    groups = Property("QVariantList", _get_groups, constant=True)

    @staticmethod
    def _option_label(spec: dict, value: str) -> str:
        names = spec.get("option_labels")
        if isinstance(names, dict) and value in names:
            return str(names[value])
        return labels.option_label(spec["key"], value)

    def _get_params(self):
        return self._params

    params = Property("QVariantMap", _get_params, notify=paramsChanged)

    def _get_palettes(self):
        spec = self._spec.get("palette", {"key": "palette"})
        return [{"value": n, "label": self._option_label(spec, n)} for n in self._luts]

    palettes = Property("QVariantList", _get_palettes, constant=True)

    def _get_preset_options(self):
        spec = self._spec.get("sharpness", {"key": "sharpness"})
        opts = list(spec.get("options") or list(self._presets))
        if "custom" not in opts:
            opts.append("custom")
        return [{"value": n, "label": self._option_label(spec, n)} for n in opts]

    presetOptions = Property("QVariantList", _get_preset_options, constant=True)

    def _get_preset(self):
        return str(self._params.get("sharpness", "custom"))

    preset = Property(str, _get_preset, notify=presetChanged)

    def _push(self, update: dict) -> None:
        pipe = self._pipe
        if pipe is not None:
            try:
                self._params = dict(pipe.set_params(update))
            except ValueError as exc:
                self.toast.emit(str(exc))
                return
        else:
            self._params.update(update)
            if "sharpness" not in update and self._preset_keys & set(update):
                self._params["sharpness"] = "custom"
        self.paramsChanged.emit()
        self.presetChanged.emit()
        if "units" in update:
            self._refresh_stats()

    @Slot(str, "QVariant")
    def setParam(self, key: str, value) -> None:  # noqa: N802
        spec = self._spec.get(key)
        if spec is None:
            return
        if spec["type"] == "int":
            value = int(round(float(value)))
        elif spec["type"] == "float":
            value = float(value)
        elif spec["type"] == "bool":
            value = bool(value)
        else:
            value = str(value)
        if self._params.get(key) == value:
            return
        if key == "sharpness":
            self.applyPreset(value)
            return
        self._push({key: value})

    @Slot(str)
    def applyPreset(self, name: str) -> None:  # noqa: N802
        # "custom" is a state the core reports, not something to apply.
        if name not in self._presets:
            return
        if self._pipe is None:
            self._params.update(self._presets[name])
            self._params["sharpness"] = name
            self.paramsChanged.emit()
            self.presetChanged.emit()
        else:
            self._push({"sharpness": name})

    @Slot(str)
    def resetGroup(self, group: str) -> None:  # noqa: N802
        update = {i["key"]: i["default"] for i in self._schema if i["group"] == group and i["key"] not in labels.HEADER_KEYS}
        if update:
            self._push(update)

    # ------------------------------------------------------------ actions
    @Slot()
    def runNuc(self) -> None:  # noqa: N802
        if self._pipe is not None and not self._nuc_running:
            self._set_nuc(True)
            self._pipe.nuc()

    @Slot()
    def runUniformNuc(self) -> None:  # noqa: N802
        if self._pipe is not None and not self._nuc_running:
            self._set_nuc(True)
            self._pipe.nuc("uniform")

    @Slot(result=str)
    def takeSnapshot(self) -> str:  # noqa: N802
        pipe = self._pipe
        if pipe is None or pipe.latest_frame() is None:
            self.toast.emit("Brak obrazu do zapisania")
            return ""
        stem = self._snapshot_dir / time.strftime("kitku_%Y%m%d_%H%M%S")
        try:
            saved = pipe.save_snapshot(str(stem), raw=True)
        except Exception as exc:
            self.toast.emit(f"Zapis nieudany: {exc}")
            return ""
        png = saved.get("png", str(stem) + ".png")
        self.toast.emit(f"Zapisano {Path(png).name}" + (" + dane surowe" if "npy" in saved else ""))
        return png

    def _get_snapshot_dir(self):
        return str(self._snapshot_dir)

    snapshotDir = Property(str, _get_snapshot_dir, constant=True)

    # ------------------------------------------------------------- frames
    def _poll(self) -> None:
        pipe = self._pipe
        if pipe is None:
            return
        frame = pipe.latest_frame()
        if frame is None or frame.frame_id == self._core_frame_id:
            return
        self._core_frame_id = frame.frame_id
        self._provider.set_image(rgb_to_qimage(frame.rgb))
        self._frame_size = (int(frame.temp_c.shape[1]), int(frame.temp_c.shape[0]))
        self._stats = dict(frame.stats)
        self._ticks = self._legend_ticks(pipe)
        self._frame_id += 1
        self._refresh_stats(emit=False)
        self.frameChanged.emit()

    LEGEND_INDICES = (64, 128, 192)

    def _legend_ticks(self, pipe) -> list:
        """Intermediate legend ticks: palette index -> temperature (current AGC)."""
        ticks = []
        lut_temp = getattr(pipe, "lut_temp", None)
        for index in self.LEGEND_INDICES:
            value = None
            if index == 128:
                value = self._stats.get("mid")
            if not _finite(value) and lut_temp is not None:
                try:
                    value = lut_temp(index)
                except Exception:
                    value = None
            # position from the top of the bar (hot end at the top)
            ticks.append({"pos": 1.0 - index / 255.0, "text": self._fmt(value), "major": index == 128})
        return ticks

    def _unit(self) -> str:
        unit = self._stats.get("unit") or self._params.get("units", "C")
        return "°F" if unit == "F" else "°C"

    def _fmt(self, value) -> str:
        return f"{float(value):.1f}" if _finite(value) else "—"

    def _refresh_stats(self, emit: bool = True) -> None:
        if self._spot is not None:
            self._spot_text = self.tempAtNorm(*self._spot)
            self.spotChanged.emit()
        if emit:
            self.frameChanged.emit()

    def _get_frame_id(self):
        return self._frame_id

    def _get_stats(self):
        s = self._stats
        w, h = self._frame_size if self._frame_size[0] else (256, 192)

        def norm(xy):
            if not xy:
                return [0.5, 0.5]
            return [(float(xy[0]) + 0.5) / w, (float(xy[1]) + 0.5) / h]

        return {
            "unit": self._unit(),
            "min": self._fmt(s.get("min")),
            "max": self._fmt(s.get("max")),
            "center": self._fmt(s.get("center")),
            "minPos": norm(s.get("min_xy")),
            "maxPos": norm(s.get("max_xy")),
            "mid": self._fmt(s.get("mid")),
            "ticks": self._ticks,
            "approx": bool(s.get("approximate_temp", False)),
            "valid": _finite(s.get("max_c")),
            "width": w,
            "height": h,
        }

    frameId = Property(int, _get_frame_id, notify=frameChanged)
    stats = Property("QVariantMap", _get_stats, notify=frameChanged)

    @Slot(float, float, result=str)
    def tempAtNorm(self, nx: float, ny: float) -> str:  # noqa: N802
        pipe = self._pipe
        if pipe is None:
            return "—"
        w, h = self._frame_size if self._frame_size[0] else (256, 192)
        x = min(w - 1, max(0, int(nx * w)))
        y = min(h - 1, max(0, int(ny * h)))
        try:
            value = pipe.temp_at(x, y, space="sensor")
        except Exception:
            value = None
        return self._fmt(value)

    @Slot(float, float)
    def setSpot(self, nx: float, ny: float) -> None:  # noqa: N802
        self._spot = (min(1.0, max(0.0, nx)), min(1.0, max(0.0, ny)))
        self._spot_text = self.tempAtNorm(*self._spot)
        self.spotChanged.emit()

    @Slot()
    def clearSpot(self) -> None:  # noqa: N802
        self._spot = None
        self._spot_text = ""
        self.spotChanged.emit()

    def _get_spot_set(self):
        return self._spot is not None

    def _get_spot_pos(self):
        return list(self._spot) if self._spot else [0.5, 0.5]

    def _get_spot_text(self):
        return self._spot_text

    spotSet = Property(bool, _get_spot_set, notify=spotChanged)
    spotPos = Property("QVariantList", _get_spot_pos, notify=spotChanged)
    spotText = Property(str, _get_spot_text, notify=spotChanged)

    # Helpers for tests and scripting -----------------------------------
    @property
    def pipeline(self):
        return self._pipe

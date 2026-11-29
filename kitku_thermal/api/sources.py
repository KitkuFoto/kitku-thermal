"""Frame sources: Windows MSMF camera and a recorded-clip replay."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

from kitku_thermal.core.frame import FRAME_COLS, FRAME_ROWS, to_full_frame


def _as_full_frame(data) -> np.ndarray:
    return np.ascontiguousarray(to_full_frame(data), dtype=np.uint16)


class CameraSource:
    """Live USB camera via Media Foundation (Windows)."""

    kind = "camera"

    def __init__(self, index: int = 0) -> None:
        from kitku_thermal.capture.windows import WindowsMsmfCamera

        self.index = int(index)
        self._camera = WindowsMsmfCamera(index=self.index)

    def open(self) -> None:
        self._camera.open()

    def close(self) -> None:
        self._camera.close()

    def is_open(self) -> bool:
        return self._camera.is_open()

    def read(self) -> np.ndarray:
        return self._camera.read()

    def read_many(self, count: int, pause_s: float = 0.0) -> list[np.ndarray]:
        return self._camera.read_many(count, pause_s=pause_s)

    def close_shutter(self) -> dict[str, Any]:
        return self._camera.close_shutter()

    def request_raw(self) -> dict[str, Any]:
        return self._camera.request_raw()

    def flush(self, count: int = 6) -> None:
        self._camera.flush(count)

    def describe(self) -> dict[str, Any]:
        return {"kind": self.kind, "index": self.index, "id": f"camera:{self.index}"}


class MockSource:
    """Replay packed 196x256 uint16 frames from a .npz or .npy file.

    Expected npz keys:
      frames: (N, 196, 256) uint16, including metadata rows
      shutter_start, shutter_end: optional integer range of a closed-shutter stretch
      fps: optional playback hint (0 means 'as fast as the caller reads')
    """

    kind = "mock"

    def __init__(self, path: str | Path, loop: bool = True, fps: float | None = None) -> None:
        self.path = Path(path)
        self.loop = bool(loop)
        self._frames = None
        self._index = 0
        self._mode = "live"
        self._open = False
        self.shutter_start = 0
        self.shutter_end = 0
        self.recorded_fps = 25.0
        self.fps = 0.0 if fps is None else float(fps)
        self._last_read_at = 0.0

    def open(self) -> None:
        if not self.path.is_file():
            raise FileNotFoundError(f"mock clip not found: {self.path}")
        if self.path.suffix.lower() == ".npy":
            stack = np.load(str(self.path), allow_pickle=False)
            self.shutter_start = 0
            self.shutter_end = 0
            self.recorded_fps = 25.0
        else:
            payload = np.load(str(self.path), allow_pickle=False)
            stack = payload["frames"] if "frames" in payload.files else payload[payload.files[0]]
            self.shutter_start = int(payload["shutter_start"]) if "shutter_start" in payload.files else 0
            self.shutter_end = int(payload["shutter_end"]) if "shutter_end" in payload.files else 0
            if "fps" in payload.files:
                self.recorded_fps = float(np.array(payload["fps"]).reshape(-1)[0])
        if stack.ndim != 3 or stack.shape[1:] != (FRAME_ROWS, FRAME_COLS):
            raise ValueError(f"expected frames of shape (N, {FRAME_ROWS}, {FRAME_COLS}), got {stack.shape}")
        self._frames = np.ascontiguousarray(stack, dtype=np.uint16)
        if self.shutter_end <= self.shutter_start or self.shutter_end > self._frames.shape[0]:
            self.shutter_start = 0
            self.shutter_end = 0
        self._index = 0
        self._mode = "live"
        self._open = True
        if self.fps is None or self.fps < 0:
            self.fps = 0.0

    def close(self) -> None:
        self._open = False

    def is_open(self) -> bool:
        return self._open and self._frames is not None

    def _pace(self) -> None:
        rate = self.fps if self.fps > 0 else 0.0
        if rate <= 0:
            return
        now = time.time()
        gap = 1.0 / rate
        wait = self._last_read_at + gap - now
        if wait > 0:
            time.sleep(wait)
        self._last_read_at = time.time()

    def _next_index(self) -> int:
        assert self._frames is not None
        n = int(self._frames.shape[0])
        if self._mode == "shutter" and self.shutter_end > self.shutter_start:
            if self._index < self.shutter_start or self._index >= self.shutter_end:
                self._index = self.shutter_start
            index = self._index
            nxt = self._index + 1
            if nxt >= self.shutter_end:
                nxt = self.shutter_end - 1  # hold the last closed frame
            self._index = nxt
            return index
        # Live: skip the shutter stretch when one was recorded.
        if self._index < 0 or self._index >= n:
            if not self.loop:
                raise RuntimeError("mock clip finished")
            self._index = 0
        if self.shutter_end > self.shutter_start and self.shutter_start <= self._index < self.shutter_end:
            self._index = self.shutter_end if self.shutter_end < n else 0
        index = self._index
        self._index = index + 1
        if self._index >= n:
            self._index = 0 if self.loop else n
        return index

    def read(self) -> np.ndarray:
        if not self.is_open():
            raise RuntimeError("mock source is not open")
        self._pace()
        index = self._next_index()
        return self._frames[index].copy()

    def read_many(self, count: int, pause_s: float = 0.0) -> list[np.ndarray]:
        frames = []
        for _ in range(count):
            frames.append(self.read())
            if pause_s:
                time.sleep(pause_s)
        return frames

    def close_shutter(self) -> dict[str, Any]:
        self._mode = "shutter"
        if self.shutter_end > self.shutter_start:
            self._index = self.shutter_start
        return {"event": "zoom", "value": 0x8000, "value_hex": "0x8000", "set_ok": True, "note": "mock close shutter"}

    def request_raw(self) -> dict[str, Any]:
        self._mode = "live"
        if self.shutter_end > self.shutter_start:
            self._index = self.shutter_end
        return {"event": "zoom", "value": 0x8004, "value_hex": "0x8004", "set_ok": True, "note": "mock request raw"}

    def flush(self, count: int = 6) -> None:
        for _ in range(count):
            if self.is_open():
                self.read()

    def describe(self) -> dict[str, Any]:
        n = 0 if self._frames is None else int(self._frames.shape[0])
        return {
            "kind": self.kind,
            "path": str(self.path),
            "id": f"mock:{self.path}",
            "n_frames": n,
            "shutter_start": self.shutter_start,
            "shutter_end": self.shutter_end,
        }


def sample_paths() -> list[Path]:
    """Known locations of recorded clips, if present."""
    here = Path(__file__).resolve()
    roots = [
        here.parents[2] / "samples",  # repo samples/
    ]
    found: list[Path] = []
    seen = set()
    for root in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*.npz")):
            key = str(path.resolve()) if path.exists() else str(path)
            if key in seen:
                continue
            seen.add(key)
            found.append(path)
    return found


def list_devices() -> list[dict[str, Any]]:
    """Return available cameras and recorded clips.

    Each item has at least: id, name, kind ('camera' or 'mock').
    Camera entries also have index and backend. This does a cheap probe of
    a few MSMF indices on Windows; a busy camera may still be listed.
    """
    devices: list[dict[str, Any]] = []
    if sys.platform == "win32":
        devices.append(
            {
                "id": "camera:0",
                "name": "MSMF camera 0",
                "kind": "camera",
                "index": 0,
                "backend": "MSMF",
            }
        )
        try:
            import cv2

            for index in range(0, 4):
                cap = cv2.VideoCapture(index, cv2.CAP_MSMF)
                opened = bool(cap.isOpened())
                cap.release()
                if not opened:
                    continue
                ident = f"camera:{index}"
                if not any(item["id"] == ident for item in devices):
                    devices.append(
                        {
                            "id": ident,
                            "name": f"MSMF camera {index}",
                            "kind": "camera",
                            "index": index,
                            "backend": "MSMF",
                        }
                    )
                else:
                    devices[0]["name"] = "MSMF camera 0 (present)" if index == 0 else devices[0]["name"]
        except Exception:
            pass
    for path in sample_paths():
        devices.append(
            {
                "id": f"mock:{path}",
                "name": f"Replay {path.name}",
                "kind": "mock",
                "path": str(path),
            }
        )
    return devices


def open_source(source) -> CameraSource | MockSource:
    """Build a source from a device dict, path, index, or existing source."""
    if isinstance(source, (CameraSource, MockSource)):
        return source
    if hasattr(source, "read") and hasattr(source, "open") and hasattr(source, "close"):
        return source
    if isinstance(source, dict):
        kind = str(source.get("kind") or "")
        if kind == "mock" or str(source.get("id") or "").startswith("mock:"):
            path = source.get("path") or str(source.get("id", "")).split(":", 1)[-1]
            return MockSource(path)
        return CameraSource(index=int(source.get("index", 0)))
    if isinstance(source, int):
        return CameraSource(index=source)
    if isinstance(source, (str, Path)):
        text = str(source)
        if text.startswith("camera:"):
            return CameraSource(index=int(text.split(":", 1)[1]))
        if text.startswith("mock:"):
            return MockSource(text.split(":", 1)[1])
        if text.isdigit():
            return CameraSource(index=int(text))
        path = Path(text)
        if path.suffix.lower() in {".npz", ".npy"} or path.exists():
            return MockSource(path)
    raise TypeError(f"cannot open source: {source!r}")

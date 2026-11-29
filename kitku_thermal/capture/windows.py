"""Windows capture via OpenCV Media Foundation, packed 16-bit frames."""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from kitku_thermal.core.frame import FRAME_COLS, FRAME_ROWS, to_full_frame

ZOOM_CLOSE_SHUTTER = 0x8000
ZOOM_REQUEST_RAW = 0x8004
ZOOM_RANGE_LOW = 0x8020
ZOOM_RANGE_HIGH = 0x8021
ZOOM_COMMIT = 0x80FF


class CameraOpenError(RuntimeError):
    """Raised when the T2S+ stream cannot be opened."""


class WindowsMsmfCamera:
    """Read 196 x 256 uint16 frames from a UVC T2S+ on Windows."""

    def __init__(self, index: int = 0) -> None:
        self.index = index
        self._cap = None
        self.command_log: list[dict[str, Any]] = []

    def open(self) -> None:
        import cv2

        cap = cv2.VideoCapture(self.index, cv2.CAP_MSMF)
        if not cap.isOpened():
            cap.release()
            raise CameraOpenError(f"could not open camera index {self.index} with MSMF")
        cap.set(cv2.CAP_PROP_CONVERT_RGB, 0)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_COLS)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_ROWS)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"YUY2"))
        self._cap = cap
        self.command_log.append(
            {
                "event": "open",
                "backend": cap.getBackendName() if hasattr(cap, "getBackendName") else "MSMF",
                "width": cap.get(cv2.CAP_PROP_FRAME_WIDTH),
                "height": cap.get(cv2.CAP_PROP_FRAME_HEIGHT),
                "convert_rgb": cap.get(cv2.CAP_PROP_CONVERT_RGB),
                "fourcc": cap.get(cv2.CAP_PROP_FOURCC),
            }
        )
        self.send_zoom(ZOOM_REQUEST_RAW, note="request raw after open")
        self.flush(6)

    def is_open(self) -> bool:
        return self._cap is not None and bool(self._cap.isOpened())

    def send_zoom(self, value: int, note: str = "") -> dict[str, Any]:
        import cv2

        if self._cap is None:
            raise CameraOpenError("camera is not open")
        ok = bool(self._cap.set(cv2.CAP_PROP_ZOOM, value))
        readback = self._cap.get(cv2.CAP_PROP_ZOOM)
        entry = {
            "event": "zoom",
            "value": int(value),
            "value_hex": hex(int(value)),
            "set_ok": ok,
            "readback": readback,
            "note": note,
            "t": time.time(),
        }
        self.command_log.append(entry)
        return entry

    def close_shutter(self) -> dict[str, Any]:
        return self.send_zoom(ZOOM_CLOSE_SHUTTER, note="close shutter")

    def request_raw(self) -> dict[str, Any]:
        return self.send_zoom(ZOOM_REQUEST_RAW, note="request raw")

    def flush(self, count: int = 6) -> None:
        if self._cap is None:
            return
        for _ in range(count):
            self._cap.read()

    def read(self) -> np.ndarray:
        """Return one full 196 x 256 uint16 frame."""
        if self._cap is None:
            raise CameraOpenError("camera is not open")
        ok, buffer = self._cap.read()
        if not ok or buffer is None:
            raise CameraOpenError("camera read failed")
        return to_full_frame(buffer)

    def read_many(self, count: int, pause_s: float = 0.0) -> list[np.ndarray]:
        frames: list[np.ndarray] = []
        for _ in range(count):
            frames.append(self.read())
            if pause_s:
                time.sleep(pause_s)
        return frames

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None
            self.command_log.append({"event": "close", "t": time.time()})

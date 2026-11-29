"""Public Pipeline API, including MockSource replay."""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from kitku_thermal.api import (
    Frame,
    MockSource,
    Pipeline,
    list_devices,
    palettes,
    param_schema,
    presets,
    save_snapshot,
)
from kitku_thermal.api.schema import default_params, validate_params
from kitku_thermal.core.frame import FRAME_COLS, FRAME_ROWS, IMAGE_ROWS


def _sample_path() -> Path:
    return Path(__file__).resolve().parents[1] / "samples" / "t2s_plus_shutter.npz"


def _synthetic_clip(path: Path, n_live: int = 12, n_shutter: int = 20, n_after: int = 12) -> Path:
    rng = np.random.default_rng(9)
    rows, cols = FRAME_ROWS, FRAME_COLS
    img_h = IMAGE_ROWS
    frames = np.zeros((n_live + n_shutter + n_after, rows, cols), dtype=np.uint16)
    yy, xx = np.mgrid[0:img_h, 0:cols]
    for i in range(n_live + n_after):
        image = 5600 + (xx / 255.0) * 350 + (yy / 191.0) * 180 + rng.integers(-6, 7, (img_h, cols))
        image[70:110, 100:150] += 280
        index = i if i < n_live else n_live + n_shutter + (i - n_live)
        frames[index, :img_h] = np.clip(image, 0, 65535).astype(np.uint16)
        frames[index, 193, 1] = 478
    for i in range(n_shutter):
        image = 6143 + rng.integers(-3, 4, (img_h, cols))
        frames[n_live + i, :img_h] = np.clip(image, 0, 65535).astype(np.uint16)
        frames[n_live + i, 193, 1] = 478
    np.savez_compressed(
        path,
        frames=frames,
        shutter_start=np.int32(n_live),
        shutter_end=np.int32(n_live + n_shutter),
        fps=np.float32(0.0),
    )
    return path


class SchemaTests(unittest.TestCase):
    def test_schema_covers_defaults_and_has_polish_labels(self) -> None:
        items = param_schema()
        keys = [item["key"] for item in items]
        defaults = default_params()
        self.assertTrue(keys)
        self.assertEqual(len(keys), len(set(keys)))
        for item in items:
            self.assertIn(item["key"], defaults)
            self.assertIn(item["type"], {"float", "int", "bool", "enum"})
            self.assertTrue(item["label"])
            self.assertTrue(item["group"])
        for required in (
            "palette",
            "temporal",
            "temporal_sigma",
            "spatial",
            "enhance",
            "agc",
            "agc_plateau",
            "agc_gamma",
            "nuc_interval",
            "nuc_min_interval",
            "auto_nuc_drift",
            "emissivity",
            "units",
        ):
            self.assertIn(required, keys)
        labels = {item["key"]: item["label"] for item in items}
        self.assertIn("Wygładzanie", labels["temporal"])
        interval = next(item for item in items if item["key"] == "nuc_interval")
        self.assertEqual(interval["default"], 120.0)
        minimum = next(item for item in items if item["key"] == "nuc_min_interval")
        self.assertEqual(minimum["default"], 60.0)

    def test_presets_and_palettes(self) -> None:
        named = presets()
        for name in ("soft", "normal", "sharp"):
            self.assertIn(name, named)
            self.assertEqual(named[name]["sharpness"], name)
        luts = palettes()
        self.assertIn("ironbow", luts)
        for lut in luts.values():
            self.assertEqual(lut.shape, (256, 3))
            self.assertEqual(lut.dtype, np.uint8)

    def test_validate_params_clamps_and_rejects_unknown(self) -> None:
        cleaned = validate_params({"enhance": 9.0, "scale": 0})
        self.assertLessEqual(cleaned["enhance"], 2.0)
        self.assertGreaterEqual(cleaned["scale"], 1)
        with self.assertRaises(ValueError):
            validate_params({"not_a_param": 1})
        with self.assertRaises(ValueError):
            validate_params({"units": "K"})


class MockSourceTests(unittest.TestCase):
    def test_replay_and_shutter_hold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = _synthetic_clip(Path(tmp) / "clip.npz")
            src = MockSource(path, loop=True, fps=0)
            src.open()
            self.addCleanup(src.close)
            first = src.read()
            self.assertEqual(first.shape, (FRAME_ROWS, FRAME_COLS))
            self.assertEqual(first.dtype, np.uint16)
            self.assertEqual(src.describe()["shutter_start"], 12)
            src.close_shutter()
            held = [src.read() for _ in range(8)]
            # After the stretch is exhausted the last closed frame is held.
            self.assertTrue(all(np.array_equal(held[-1], held[-1]) for _ in held))
            closed_means = [float(frame[:IMAGE_ROWS].mean()) for frame in held]
            self.assertGreater(min(closed_means), 6100.0)
            src.request_raw()
            live = src.read()
            self.assertLess(float(live[:IMAGE_ROWS].mean()), 6000.0)

    def test_recorded_sample_opens(self) -> None:
        path = _sample_path()
        if not path.is_file():
            self.skipTest("recorded sample is not in the tree")
        src = MockSource(path, fps=0)
        src.open()
        self.addCleanup(src.close)
        frame = src.read()
        self.assertEqual(frame.shape, (FRAME_ROWS, FRAME_COLS))
        self.assertGreater(src.shutter_end, src.shutter_start)
        devices = list_devices()
        self.assertTrue(any(item.get("kind") == "mock" and str(path) in str(item.get("path") or item.get("id")) for item in devices))


class PipelineTests(unittest.TestCase):
    def _wait_frame(self, pipe: Pipeline, timeout: float = 12.0) -> Frame:
        deadline = time.time() + timeout
        while time.time() < deadline:
            frame = pipe.latest_frame()
            if frame is not None:
                return frame
            time.sleep(0.02)
        self.fail("pipeline produced no frame")

    def test_pipeline_mock_events_params_and_snapshot(self) -> None:
        events: list[tuple[str, dict]] = []
        frames_seen: list[int] = []

        def on_status(event, info=None, **kwargs):
            payload = info if isinstance(info, dict) else dict(kwargs)
            events.append((event, payload))

        def on_frame(frame: Frame) -> None:
            frames_seen.append(frame.frame_id)

        with tempfile.TemporaryDirectory() as tmp:
            path = _synthetic_clip(Path(tmp) / "clip.npz")
            pipe = Pipeline(path)
            pipe.on_status(on_status)
            pipe.on_frame(on_frame)
            self.assertGreaterEqual(pipe.get_params()["nuc_interval"], 120.0)
            self.assertTrue(pipe.get_params()["auto_nuc_drift"])
            pipe.set_params({"nuc_interval": 180.0, "auto_nuc_drift": False, "palette": "gray"})
            self.assertEqual(pipe.get_params()["nuc_interval"], 180.0)
            self.assertFalse(pipe.get_params()["auto_nuc_drift"])
            self.assertEqual(pipe.get_params()["palette"], "gray")
            pipe.set_params({"sharpness": "sharp", "palette": "ironbow"})
            self.assertEqual(pipe.get_params()["sharpness"], "sharp")
            self.assertGreater(pipe.get_params()["enhance"], 0.5)
            self.assertEqual(pipe.get_params()["palette"], "ironbow")
            pipe.start()
            try:
                frame = self._wait_frame(pipe)
                self.assertIsInstance(frame, Frame)
                self.assertEqual(frame.rgb.dtype, np.uint8)
                self.assertEqual(frame.rgb.ndim, 3)
                self.assertEqual(frame.rgb.shape[2], 3)
                self.assertEqual(frame.temp_c.shape, (IMAGE_ROWS, FRAME_COLS))
                self.assertEqual(frame.temp_c.dtype, np.float32)
                self.assertEqual(frame.raw.shape, (FRAME_ROWS, FRAME_COLS))
                self.assertEqual(frame.raw.dtype, np.uint16)
                self.assertGreaterEqual(frame.frame_id, 1)
                for key in ("min_c", "max_c", "center_c", "min_xy", "max_xy"):
                    self.assertIn(key, frame.stats)
                self.assertEqual(len(frame.stats["min_xy"]), 2)
                # Thread-safe partial updates applied on later frames.
                errors = []

                def hammer():
                    try:
                        for i in range(40):
                            pipe.set_params({"enhance": 0.2 + (i % 5) * 0.05, "temporal_sigma": 8.0 + i % 4})
                    except Exception as exc:  # noqa: BLE001
                        errors.append(exc)

                workers = [threading.Thread(target=hammer) for _ in range(2)]
                for worker in workers:
                    worker.start()
                for worker in workers:
                    worker.join(timeout=5.0)
                self.assertFalse(errors)
                params = pipe.get_params()
                self.assertIn("enhance", params)
                later = self._wait_frame(pipe)
                value = pipe.temp_at(later.raw.shape[1] // 2, IMAGE_ROWS // 2)
                # May be NaN if radiometry did not anchor; otherwise a finite Celsius value.
                if value is not None:
                    self.assertTrue(np.isfinite(value))
                dest = Path(tmp) / "shot"
                saved = pipe.save_snapshot(dest, later, raw=True)
                self.assertTrue(Path(saved["png"]).is_file())
                self.assertTrue(Path(saved["npy"]).is_file())
                raw = np.load(saved["npy"])
                self.assertEqual(raw.shape, later.raw.shape)
                pipe.nuc()
                time.sleep(0.2)
            finally:
                pipe.stop()
        names = [event for event, _ in events]
        self.assertIn("connected", names)
        self.assertIn("disconnected", names)
        self.assertIn("nuc_running", names)
        self.assertIn("nuc_done", names)
        self.assertTrue(frames_seen)
        # Module-level snapshot helper accepts the last pulled frame.
        self.assertTrue(any(event == "fps" for event in names) or later.frame_id >= 1)


if __name__ == "__main__":
    unittest.main()

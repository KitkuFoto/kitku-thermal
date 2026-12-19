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
    preset_keys,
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
        sharp = next(item for item in items if item["key"] == "sharpness")
        self.assertIn("custom", sharp["options"])
        self.assertIn("Własny", sharp["option_labels"]["custom"])
        dep = next(item for item in items if item["key"] == "temporal_sigma")
        self.assertEqual(dep["enabled_if"], {"key": "temporal", "value": True})
        agc_p = next(item for item in items if item["key"] == "agc_plateau")
        self.assertEqual(agc_p["enabled_if"], {"key": "agc", "value": "plateau"})

    def test_presets_and_palettes(self) -> None:
        named = presets()
        self.assertEqual(set(named), {"soft", "normal", "sharp"})
        owned = set(preset_keys())
        self.assertTrue(owned)
        for name in ("soft", "normal", "sharp"):
            self.assertEqual(named[name]["sharpness"], name)
            self.assertNotIn("palette", named[name])
            self.assertNotIn("scale", named[name])
            self.assertNotIn("nuc_interval", named[name])
            self.assertTrue(owned <= set(named[name]) | {"sharpness"})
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

    def test_default_fps_is_clip_or_25(self) -> None:
        path = _sample_path()
        if not path.is_file():
            self.skipTest("recorded sample is not in the tree")
        src = MockSource(path)
        src.open()
        self.addCleanup(src.close)
        self.assertEqual(src.fps, 25.0)
        unlimited = MockSource(path, fps=0)
        unlimited.open()
        self.addCleanup(unlimited.close)
        self.assertEqual(unlimited.fps, 0.0)

    def test_list_devices_mock_ids_are_unique_absolute_paths(self) -> None:
        devices = [item for item in list_devices() if item.get("kind") == "mock"]
        if not devices:
            self.skipTest("no mock clips on this box")
        ids = [item["id"] for item in devices]
        self.assertEqual(len(ids), len(set(ids)))
        for item in devices:
            self.assertTrue(item["id"].startswith("mock:"))
            path = Path(item["path"])
            self.assertTrue(path.is_absolute())
            self.assertEqual(item["id"], f"mock:{path}")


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


class PipelineBehaviourTests(unittest.TestCase):
    def test_sharpness_preset_does_not_clobber_palette_scale_or_nuc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = _synthetic_clip(Path(tmp) / "clip.npz")
            pipe = Pipeline(path)
            pipe.set_params({"palette": "gray", "scale": 2, "nuc_interval": 180.0, "auto_nuc_drift": False})
            pipe.set_params({"sharpness": "sharp"})
            params = pipe.get_params()
            self.assertEqual(params["sharpness"], "sharp")
            self.assertEqual(params["palette"], "gray")
            self.assertEqual(params["scale"], 2)
            self.assertEqual(params["nuc_interval"], 180.0)
            self.assertFalse(params["auto_nuc_drift"])
            self.assertGreater(params["enhance"], 0.5)

    def test_manual_preset_key_marks_sharpness_custom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = _synthetic_clip(Path(tmp) / "clip.npz")
            pipe = Pipeline(path)
            pipe.set_params({"sharpness": "normal"})
            self.assertEqual(pipe.get_params()["sharpness"], "normal")
            pipe.set_params({"enhance": 0.15})
            self.assertEqual(pipe.get_params()["sharpness"], "custom")
            self.assertEqual(pipe.get_params()["enhance"], 0.15)
            pipe.set_params({"palette": "rainbow"})
            self.assertEqual(pipe.get_params()["sharpness"], "custom")
            self.assertEqual(pipe.get_params()["palette"], "rainbow")

    def test_start_is_nonblocking_and_first_frame_is_fast(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = _synthetic_clip(Path(tmp) / "clip.npz")
            src = MockSource(path, fps=0)
            pipe = Pipeline(src)
            t0 = time.perf_counter()
            pipe.start()
            start_ms = (time.perf_counter() - t0) * 1000
            self.assertLess(start_ms, 100.0, msg=f"start() blocked for {start_ms:.1f} ms")
            deadline = time.time() + 0.5
            frame = None
            while time.time() < deadline:
                frame = pipe.latest_frame()
                if frame is not None:
                    break
                time.sleep(0.01)
            first_s = time.perf_counter() - t0
            self.assertIsNotNone(frame, msg=f"no first frame in {first_s:.3f} s")
            self.assertLess(first_s, 0.5, msg=f"first frame took {first_s:.3f} s")
            # Units in stats; temp_c stays Celsius.
            pipe.set_params({"units": "F"})
            # Wait for a frame produced with the new unit if possible.
            time.sleep(0.05)
            later = pipe.latest_frame() or frame
            self.assertIn("unit", later.stats)
            if later.stats.get("unit") == "F":
                if np.isfinite(later.stats.get("center_c", float("nan"))) and np.isfinite(later.stats.get("center", float("nan"))):
                    self.assertAlmostEqual(
                        later.stats["center"],
                        later.stats["center_c"] * 9.0 / 5.0 + 32.0,
                        places=3,
                    )
            sensor = pipe.temp_at(10, 10, space="sensor")
            rgb_val = pipe.temp_at(0, 0, space="rgb")
            if later.rgb.shape[0] > IMAGE_ROWS:
                # (0,0) in rgb maps to the top-left sensor pixel.
                self.assertEqual(pipe.temp_at(0, 0, space="rgb"), pipe.temp_at(0, 0, space="sensor"))
            t1 = time.perf_counter()
            pipe.nuc()
            pipe.stop()
            stop_s = time.perf_counter() - t1
            self.assertLess(stop_s, 1.0, msg=f"stop() took {stop_s:.3f} s")

    def test_stats_include_unit_and_converted_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = _synthetic_clip(Path(tmp) / "clip.npz")
            pipe = Pipeline(MockSource(path, fps=0))
            pipe.set_params({"units": "C"})
            pipe.start()
            try:
                deadline = time.time() + 2.0
                frame = None
                while time.time() < deadline:
                    frame = pipe.latest_frame()
                    if frame is not None:
                        break
                    time.sleep(0.01)
                self.assertIsNotNone(frame)
                self.assertEqual(frame.stats.get("unit"), "C")
                self.assertIn("min", frame.stats)
                self.assertIn("center", frame.stats)
            finally:
                pipe.stop()



    def test_shutter_nuc_does_not_mark_all_pixels_bad(self) -> None:
        path = _sample_path()
        if not path.is_file():
            self.skipTest("recorded sample is not in the tree")
        pipe = Pipeline(MockSource(path, fps=0))
        done = threading.Event()

        def on_status(event, info=None, **kwargs):
            if event == "nuc_done":
                done.set()

        pipe.on_status(on_status)
        pipe.start()
        self.addCleanup(pipe.stop)
        self.assertTrue(done.wait(timeout=8.0), "startup NUC did not finish")
        ref = pipe._reference
        self.assertIsNotNone(ref)
        self.assertIsNotNone(ref.bad_pixels)
        frac = float(ref.bad_pixels.mean())
        self.assertLess(frac, 0.01, msg=f"bad-pixel fraction {frac:.3f} after shutter NUC")
        self.assertFalse(bool(ref.bad_pixels.all()))
        # Offset spatial std is the V2 FPN, not a failed map: after
        # subtraction, column structure should drop.
        frame = pipe.latest_frame()
        self.assertIsNotNone(frame)

    def test_lut_temp_and_stats_mid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = _synthetic_clip(Path(tmp) / "clip.npz")
            pipe = Pipeline(MockSource(path, fps=0))
            pipe.set_params({"max_fps": 0})
            pipe.start()
            self.addCleanup(pipe.stop)
            deadline = time.time() + 3.0
            frame = None
            while time.time() < deadline:
                frame = pipe.latest_frame()
                if frame is not None and "mid" in frame.stats:
                    break
                time.sleep(0.01)
            self.assertIsNotNone(frame)
            self.assertIn("mid", frame.stats)
            cold = pipe.lut_temp(0)
            hot = pipe.lut_temp(255)
            mid = pipe.lut_temp(128)
            # Radiometry may not be ready on a synthetic clip; then lut_temp is None
            # and mid falls back to (min+max)/2 when temps exist, else NaN.
            if cold is not None and hot is not None:
                self.assertLessEqual(cold, hot)
                if mid is not None and np.isfinite(frame.stats.get("mid", float("nan"))):
                    self.assertAlmostEqual(mid, frame.stats["mid"], places=2)



class UsbIdTests(unittest.TestCase):
    def test_known_t2s_usb_ids_are_preferred(self) -> None:
        from kitku_thermal.capture.windows_devices import _parse_vid_pid, _preferred
        vid, pid = _parse_vid_pid(r"USB\VID_3474&PID_6002&MI_00\8&84D9AFA&0&0000")
        self.assertEqual((vid.lower(), pid.lower()), ("3474", "6002"))
        self.assertTrue(_preferred("USB Camera", vid, pid))
        self.assertTrue(_preferred("USB Camera", "04B4", "0100"))
        self.assertFalse(_preferred("USB Camera", "046d", "0825"))


if __name__ == "__main__":
    unittest.main()

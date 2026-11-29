"""Unit tests for the NumPy processing core, using captured T2S+ frames."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

import numpy as np

from kitku_thermal.core.contrast import percentile_limits, scale_to_u8
from kitku_thermal.core.frame import FRAME_COLS, FRAME_ROWS, IMAGE_ROWS, parse_frame, to_full_frame
from kitku_thermal.core.nuc import apply_column_offset, apply_flat_field, average_frames, correct
from kitku_thermal.core.palettes import PALETTE_NAMES, apply_palette, palette_lut
from kitku_thermal.core.render import render_rgb


def _probe_dir() -> Path:
    env = os.environ.get("KITKU_THERMAL_PROBE")
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    candidates = [
        here.parents[1].parent / "probe",
        here.parents[2],
    ]
    for path in candidates:
        if (path / "msmf_f00_u16.npy").is_file():
            return path
    raise FileNotFoundError("could not find msmf_f00_u16.npy in probe locations")


def _load_full() -> np.ndarray:
    return np.load(_probe_dir() / "msmf_f00_u16.npy")


class FrameTests(unittest.TestCase):
    def setUp(self) -> None:
        self.full = _load_full()

    def test_shape_and_dtype(self) -> None:
        self.assertEqual(self.full.shape, (FRAME_ROWS, FRAME_COLS))
        self.assertEqual(self.full.dtype, np.uint16)

    def test_parse_identity(self) -> None:
        parsed = parse_frame(self.full)
        self.assertEqual(parsed.counts.shape, (IMAGE_ROWS, FRAME_COLS))
        self.assertEqual(parsed.meta.shape, (4, FRAME_COLS))
        self.assertEqual(parsed.serial, "003CB-HFNB1003")
        self.assertEqual(parsed.model, "T2S+_A2")
        self.assertIn("003CB-HFNB1003", parsed.ascii_fields)
        self.assertIn("T2S+_A2", parsed.ascii_fields)

    def test_packed_uint8_roundtrip(self) -> None:
        packed = np.frombuffer(self.full.tobytes(), dtype=np.uint8).reshape(1, -1)
        parsed = parse_frame(packed)
        np.testing.assert_array_equal(parsed.full, self.full)
        self.assertEqual(parsed.serial, "003CB-HFNB1003")
        self.assertEqual(parsed.model, "T2S+_A2")

    def test_to_full_frame_rejects_bad_size(self) -> None:
        with self.assertRaises(ValueError):
            to_full_frame(np.zeros(10, dtype=np.uint8))


class NucTests(unittest.TestCase):
    def test_flat_field_removes_offset_pattern(self) -> None:
        rng = np.random.default_rng(0)
        scene = np.linspace(4000, 7000, IMAGE_ROWS * FRAME_COLS, dtype=np.float64).reshape(IMAGE_ROWS, FRAME_COLS)
        pattern = rng.normal(0, 400, size=scene.shape)
        reference = np.full_like(scene, 5500.0) + pattern
        observed = scene + pattern
        corrected = apply_flat_field(observed, reference)
        residual = corrected - scene
        self.assertLess(float(residual.std()), 1e-6)
        self.assertLess(abs(float(corrected.mean()) - float(scene.mean())), 1.0)

    def test_column_offset_reduces_stripes(self) -> None:
        full = parse_frame(_load_full())
        raw = full.counts.astype(np.float64)
        raw_col = float(raw.mean(axis=0).std())
        fixed = apply_column_offset(raw)
        fixed_col = float(fixed.mean(axis=0).std())
        self.assertLess(fixed_col, raw_col * 0.05)
        self.assertAlmostEqual(float(fixed.mean()), float(raw.mean()), places=6)

    def test_average_frames_and_correct(self) -> None:
        a = np.ones((4, 4), dtype=np.float64)
        b = np.full((4, 4), 3.0)
        mean = average_frames([a, b])
        np.testing.assert_allclose(mean, 2.0)
        out = correct(np.full((4, 4), 5.0), reference=mean, column_offset=False)
        np.testing.assert_allclose(out, 5.0)


class ContrastTests(unittest.TestCase):
    def test_percentile_limits_and_scale(self) -> None:
        data = np.arange(100, dtype=np.float64)
        lo, hi = percentile_limits(data, 0, 100)
        self.assertEqual(lo, 0.0)
        self.assertEqual(hi, 99.0)
        gray, glo, ghi = scale_to_u8(data, limits=(0.0, 99.0))
        self.assertEqual(gray.dtype, np.uint8)
        self.assertEqual(int(gray[0]), 0)
        self.assertEqual(int(gray[-1]), 255)
        self.assertEqual((glo, ghi), (0.0, 99.0))

    def test_flat_image_does_not_divide_by_zero(self) -> None:
        data = np.full((8, 8), 12.0)
        gray, lo, hi = scale_to_u8(data)
        self.assertGreater(hi, lo)
        self.assertTrue(np.all(gray == 0) or np.all((gray >= 0) & (gray <= 255)))


class PaletteTests(unittest.TestCase):
    def test_lut_shapes_and_endpoints(self) -> None:
        for name in PALETTE_NAMES:
            table = palette_lut(name)
            self.assertEqual(table.shape, (256, 3))
            self.assertEqual(table.dtype, np.uint8)
        gray = palette_lut("gray")
        self.assertEqual(tuple(gray[0]), (0, 0, 0))
        self.assertEqual(tuple(gray[255]), (255, 255, 255))
        white = palette_lut("white-hot")
        np.testing.assert_array_equal(white, gray)
        black = palette_lut("black-hot")
        self.assertEqual(tuple(black[0]), (255, 255, 255))
        self.assertEqual(tuple(black[255]), (0, 0, 0))
        iron = palette_lut("ironbow")
        self.assertEqual(tuple(iron[0]), (0, 0, 0))
        self.assertEqual(tuple(iron[255]), (255, 255, 255))

    def test_apply_palette_shape(self) -> None:
        gray = np.array([[0, 128], [255, 10]], dtype=np.uint8)
        rgb = apply_palette(gray, "ironbow")
        self.assertEqual(rgb.shape, (2, 2, 3))
        np.testing.assert_array_equal(rgb[0, 0], palette_lut("ironbow")[0])
        np.testing.assert_array_equal(rgb[1, 0], palette_lut("ironbow")[255])


class RenderTests(unittest.TestCase):
    def test_render_from_fixture(self) -> None:
        parsed = parse_frame(_load_full())
        raw = render_rgb(parsed.counts, apply_nuc=False, palette="ironbow")
        self.assertEqual(raw.rgb.shape, (IMAGE_ROWS, FRAME_COLS, 3))
        self.assertEqual(raw.rgb.dtype, np.uint8)
        self.assertEqual(raw.centre, float(parsed.counts[IMAGE_ROWS // 2, FRAME_COLS // 2]))
        nuc = render_rgb(parsed.counts, apply_nuc=True, column_offset=True, palette="gray")
        raw_col = float(parsed.counts.astype(np.float64).mean(axis=0).std())
        nuc_col = float(nuc.values.mean(axis=0).std())
        self.assertLess(nuc_col, raw_col * 0.05)


if __name__ == "__main__":
    unittest.main()

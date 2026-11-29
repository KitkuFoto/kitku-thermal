"""Tests for metadata parsing and the approximate Celsius model."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

import numpy as np

from kitku_thermal.core.frame import parse_frame
from kitku_thermal.core.meta import decode_sensor_word, parse_meta
from kitku_thermal.core.radiometry import Radiometry, pick_body_temperature, word_as_celsius


def _probe_dir() -> Path:
    env = os.environ.get("KITKU_THERMAL_PROBE")
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    for path in (here.parents[1].parent / "probe", here.parents[2]):
        if (path / "msmf_f00_u16.npy").is_file():
            return path
    raise FileNotFoundError("could not find msmf_f00_u16.npy")


class MetaTests(unittest.TestCase):
    def test_fixture_user_parameters(self) -> None:
        parsed = parse_frame(np.load(_probe_dir() / "msmf_f00_u16.npy"))
        info = parse_meta(parsed.meta)
        self.assertLess(abs(info.frame_mean_word - float(parsed.counts.mean())), 20.0)
        self.assertAlmostEqual(info.humidity or 0.0, 0.45, places=2)
        self.assertAlmostEqual(info.emissivity or 0.0, 0.98, places=2)
        self.assertIsNotNone(info.ambient_c)
        self.assertGreaterEqual(info.ambient_c or 0.0, 20.0)
        self.assertLessEqual(info.ambient_c or 100.0, 30.0)
        self.assertTrue(any(abs(v - 0.2347) < 1e-3 for v in info.cal_floats))
        self.assertTrue(any(abs(v - 31.179) < 1e-2 for v in info.cal_floats))


class RadiometryTests(unittest.TestCase):
    def test_word_as_celsius_range(self) -> None:
        # Published decode: shutTemper 451 = 28.1875 C (log says 28.19).
        self.assertAlmostEqual(decode_sensor_word(451), 28.1875, places=4)
        self.assertAlmostEqual(word_as_celsius(402) or 0.0, 25.125, places=4)
        self.assertIsNone(word_as_celsius(6000))
        self.assertIsNone(word_as_celsius(0))

    def test_two_point_fit_and_eval(self) -> None:
        model = Radiometry()
        model.set_shutter_anchor(6000.0, 25.0, "shutter")
        self.assertFalse(model.is_ready())
        model.add_point(6300.0, 40.0)
        self.assertTrue(model.is_ready())
        self.assertAlmostEqual(model.gain or 0.0, 20.0, places=5)
        self.assertAlmostEqual(float(model.counts_to_c(6000.0)), 25.0, places=5)
        self.assertAlmostEqual(float(model.counts_to_c(6300.0)), 40.0, places=5)
        grid = model.counts_to_c(np.array([6000.0, 6100.0]))
        self.assertAlmostEqual(float(grid[1]), 30.0, places=5)

    def test_pick_from_fixture_meta(self) -> None:
        parsed = parse_frame(np.load(_probe_dir() / "msmf_f00_u16.npy"))
        info = parse_meta(parsed.meta)
        temp, source = pick_body_temperature(info)
        self.assertIsNotNone(temp)
        self.assertEqual(source, "r193_c1")
        self.assertAlmostEqual(temp or 0.0, 25.125, places=4)

    def test_planck_shutter_and_point1(self) -> None:
        """Physical Planck model vs the 21.3 C radiator supply-pipe point."""
        model = Radiometry()
        # Captured shutter level and r193_c1 = 478 on 29 Nov 2026.
        model.set_planck_shutter(6143.257839921593, 29.875, source="fpa_as_shutter:r193_c1")
        model.emissivity = 0.98
        model.t_air_c = 25.0
        model.t_refl_c = 25.0
        model.tau = 0.9945
        model.offset_c = 0.0
        self.assertTrue(model.is_ready())
        raw = float(model.counts_to_c(5592.938659301548))
        # First-principles 10 um Planck, no scene offset, should be close.
        self.assertGreater(raw, 20.0)
        self.assertLess(raw, 28.0)
        model.add_point(5592.938659301548, 21.3)
        fitted = float(model.counts_to_c(5592.938659301548))
        self.assertAlmostEqual(fitted, 21.3, places=2)
        self.assertAlmostEqual(model.offset_c, 21.3 - raw, places=2)


if __name__ == "__main__":
    unittest.main()

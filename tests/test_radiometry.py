"""Tests for metadata parsing and the approximate Celsius model."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

import numpy as np

from kitku_thermal.core.frame import parse_frame
from kitku_thermal.core.meta import parse_meta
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
        self.assertAlmostEqual(word_as_celsius(402) or 0.0, 40.2, places=5)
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
        self.assertAlmostEqual(temp or 0.0, 40.2, places=5)


if __name__ == "__main__":
    unittest.main()

"""Tests for Stage 3 quality helpers and calibration records."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from kitku_thermal.core.agc import plateau_equalize, unsharp
from kitku_thermal.core.calibration import (
    apply_to_radiometry,
    ellipse_mask,
    load_calibration,
    parse_roi_fractions,
    roi_bounds,
    roi_stats,
    save_calibration,
    upsert_point,
)
from kitku_thermal.core.denoise import guided, nlm, temporal_step
from kitku_thermal.core.resize import resize
from kitku_thermal.core.nuc import apply_column_offset, apply_residual_stripes
from kitku_thermal.core.radiometry import Radiometry
from kitku_thermal.core.render import render_rgb
from kitku_thermal.viewer.desktop import stage2_options, stage3_options


class GuidedAndNlmTests(unittest.TestCase):
    def test_guided_keeps_an_edge_and_reduces_flat_noise(self) -> None:
        img = np.zeros((32, 32), dtype=np.float64)
        img[:, 16:] = 40.0
        rng = np.random.default_rng(4)
        noisy = img + rng.normal(0, 3.0, size=img.shape)
        out = guided(noisy, radius=3, eps=20.0)
        self.assertLess(float(out[:, :12].std()), float(noisy[:, :12].std()))
        self.assertLess(float(out[:, :12].mean()), 8.0)
        self.assertGreater(float(out[:, 20:].mean()), 32.0)

    def test_nlm_keeps_an_edge(self) -> None:
        img = np.zeros((20, 20), dtype=np.float64)
        img[:, 10:] = 30.0
        noisy = img.copy()
        noisy[::2, :] += 1.5
        noisy[1::2, :] -= 1.5
        out = nlm(noisy, strength=6.0, patch_radius=1, search_radius=2)
        self.assertLess(float(out[:, :8].mean()), 6.0)
        self.assertGreater(float(out[:, 12:].mean()), 24.0)


class ResidualStripeTests(unittest.TestCase):
    def test_residual_stripes_drop_narrow_fpn_but_keep_a_wide_bar(self) -> None:
        scene = np.full((48, 64), 100.0)
        scene[:, 20:40] = 160.0  # a wide, real vertical object
        fpn = np.zeros((48, 64))
        fpn[:, 0::2] = 8.0
        fpn[:, 1::2] = -8.0
        image = scene + fpn
        residual = apply_residual_stripes(image, sigma=2.0, row_bands=2)
        full = apply_column_offset(image)
        # Narrow alternating stripes should shrink.
        self.assertLess(float(residual[:, 0::2].mean() - residual[:, 1::2].mean()), 4.0)
        # The wide bar must stay clearly hotter than the background.
        self.assertGreater(float(residual[:, 24:36].mean() - residual[:, 2:10].mean()), 40.0)
        # Full column-mean subtraction eats more of that bar than the residual method.
        self.assertGreater(
            float(residual[:, 24:36].mean() - residual[:, 2:10].mean()),
            float(full[:, 24:36].mean() - full[:, 2:10].mean()),
        )


class TemporalDefaultsTests(unittest.TestCase):
    def test_stronger_static_blend_is_closer_to_the_history(self) -> None:
        prev = np.full((12, 12), 10.0)
        curr = np.full((12, 12), 12.0)
        mild = temporal_step(prev, curr, sigma=18.0, w_min=0.18, w_max=0.92)
        strong = temporal_step(prev, curr, sigma=22.0, w_min=0.05, w_max=0.88)
        self.assertLess(abs(float(strong.mean()) - 10.0), abs(float(mild.mean()) - 10.0))


class AgcStage3Tests(unittest.TestCase):
    def test_headroom_avoids_clipping_the_hottest_block(self) -> None:
        img = np.full((48, 48), 20.0)
        img[8:20, 8:20] = 80.0
        img[0, 0] = 120.0
        gray, lo, hi = plateau_equalize(
            img,
            plateau=0.0035,
            p_low=0.5,
            p_high=99.9,
            gamma=0.9,
            headroom=0.04,
            knee=0.92,
        )
        self.assertLess(int(gray.max()), 255)
        self.assertGreater(int(gray.min()), 0)
        # The hot block should sit below the extreme outlier, not all at 255.
        block = gray[8:20, 8:20]
        self.assertLess(int(block.max()), 255)
        self.assertGreater(int(block.mean()), int(gray[30:40, 30:40].mean()))

    def test_coring_does_not_boost_sub_threshold_noise(self) -> None:
        flat = np.full((24, 24), 10.0)
        flat[::2, ::2] = 10.4
        flat[1::2, 1::2] = 9.6
        raw = unsharp(flat, amount=0.8, sigma=1.0, core=0.0)
        cored = unsharp(flat, amount=0.8, sigma=1.0, core=3.0)
        self.assertLess(float(cored.std()), float(raw.std()))


class CalibrationTests(unittest.TestCase):
    def test_roi_and_json_roundtrip(self) -> None:
        x0, x1, y0, y1 = parse_roi_fractions("0.32,0.50,0.28,0.46")
        r0, r1, c0, c1 = roi_bounds(x0, x1, y0, y1, rows=192, cols=256)
        self.assertEqual((r0, r1, c0, c1), (54, 88, 82, 128))
        image = np.zeros((192, 256), dtype=np.float64)
        image[r0:r1, c0:c1] = 5550.0
        mask = ellipse_mask(image.shape, r0, r1, c0, c1)
        stats = roi_stats(image, mask)
        self.assertAlmostEqual(stats["mean"], 5550.0, places=5)
        self.assertGreater(stats["n_pixels"], 100)
        radio = Radiometry()
        data = {"version": 1, "points": []}
        data = upsert_point(
            data,
            {"id": 1, "celsius": 21.3, "nuc_corrected_mean_counts": stats["mean"]},
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calibration.json"
            save_calibration(path, data)
            loaded = load_calibration(path)
        self.assertEqual(len(loaded["points"]), 1)
        apply_to_radiometry(loaded, radio)
        self.assertEqual(len(radio.points), 1)
        self.assertFalse(radio.is_ready())


class RenderStageTests(unittest.TestCase):
    def test_stage3_upscales_before_palette(self) -> None:
        counts = np.linspace(5000, 5300, 192 * 256, dtype=np.float64).reshape(192, 256)
        counts[:, 128:] += 40.0
        result = render_rgb(counts, options=stage3_options("ironbow", 4), apply_nuc=False)
        self.assertEqual(result.rgb.shape, (768, 1024, 3))
        self.assertEqual(result.values.shape, (192, 256))
        older = render_rgb(counts, options=stage2_options("ironbow", 4), apply_nuc=False)
        self.assertEqual(older.rgb.shape, (768, 1024, 3))


if __name__ == "__main__":
    unittest.main()


class SharpnessTests(unittest.TestCase):
    def test_lanczos_is_sharper_than_bicubic_on_an_edge(self) -> None:
        img = np.zeros((16, 16), dtype=np.float64)
        img[:, 8:] = 10.0
        bilinear = resize(img, 4, method="bilinear")
        lanczos = resize(img, 4, method="lanczos")
        self.assertEqual(lanczos.shape, (64, 64))
        self.assertLess(float(lanczos[:, :20].mean()), float(lanczos[:, 44:].mean()))
        # Lanczos rings around a step; bilinear stays inside the original range.
        self.assertTrue(float(lanczos.max()) > 10.0 or float(lanczos.min()) < 0.0)
        self.assertGreater(float(lanczos.max()) - float(lanczos.min()), float(bilinear.max()) - float(bilinear.min()))

    def test_detail_split_gain_matches_unsharp_without_coring(self) -> None:
        from kitku_thermal.core.agc import detail_split, unsharp

        img = np.zeros((20, 20), dtype=np.float64)
        img[:, 10:] = 10.0
        split = detail_split(img, gain=1.6, sigma=1.0, core=0.0)
        sharp = unsharp(img, amount=0.6, sigma=1.0, core=0.0)
        self.assertLess(float(np.max(np.abs(split - sharp))), 1e-9)

    def test_stage4_has_more_edge_energy_than_stage3(self) -> None:
        from kitku_thermal.viewer.desktop import stage3_options, stage4_options

        rng = np.random.default_rng(4)
        counts = np.full((192, 256), 5500.0)
        counts[:, 128:] = 5700.0
        counts += rng.normal(0, 4, size=counts.shape)
        soft = render_rgb(counts, options=stage3_options("ironbow", 4), apply_nuc=False)
        normal = render_rgb(counts, options=stage4_options("ironbow", 4), apply_nuc=False)
        def edge_energy(gray: np.ndarray) -> float:
            return float(np.mean(np.abs(np.diff(gray.astype(np.float64), axis=1))))
        self.assertGreater(edge_energy(normal.gray), edge_energy(soft.gray))
        self.assertEqual(normal.rgb.shape, soft.rgb.shape)

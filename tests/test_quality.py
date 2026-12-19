"""Tests for Stage 2 image-quality helpers."""

from __future__ import annotations

import unittest

import numpy as np

from kitku_thermal.core.agc import plateau_equalize, unsharp
from kitku_thermal.core.denoise import bilateral, temporal_step
from kitku_thermal.core.nuc import (
    AutoNucConfig,
    AutoNucState,
    apply_nuc_map,
    build_nuc_reference,
    column_fpn_score,
    find_bad_pixels,
    nuc_due,
    replace_bad_pixels,
)
from kitku_thermal.core.resize import resize


class DenoiseTests(unittest.TestCase):
    def test_temporal_smooths_still_noise_more_than_a_step(self) -> None:
        rng = np.random.default_rng(1)
        scene = np.full((32, 32), 100.0)
        prev = scene + rng.normal(0, 4, size=scene.shape)
        curr = scene + rng.normal(0, 4, size=scene.shape)
        out = temporal_step(prev, curr, sigma=8.0, w_min=0.15, w_max=0.9)
        self.assertLess(float(np.mean((out - scene) ** 2)), float(np.mean((curr - scene) ** 2)))

    def test_temporal_follows_a_large_step(self) -> None:
        prev = np.zeros((16, 16), dtype=np.float64)
        curr = np.full((16, 16), 80.0)
        out = temporal_step(prev, curr, sigma=8.0, w_min=0.2, w_max=0.95)
        self.assertGreater(float(out.mean()), 60.0)

    def test_bilateral_keeps_an_edge(self) -> None:
        img = np.zeros((24, 24), dtype=np.float64)
        img[:, 12:] = 50.0
        noisy = img + np.array(
            [[0.8 if (r + c) % 2 == 0 else -0.8 for c in range(24)] for r in range(24)],
            dtype=np.float64,
        )
        out = bilateral(noisy, spatial_sigma=1.2, range_sigma=6.0, radius=2)
        left = float(out[:, :10].mean())
        right = float(out[:, 14:].mean())
        self.assertLess(left, 8.0)
        self.assertGreater(right, 42.0)


class AgcTests(unittest.TestCase):
    def test_plateau_uses_full_byte_range(self) -> None:
        rng = np.random.default_rng(0)
        img = rng.normal(20, 3, size=(64, 64))
        img[0, 0] = 80.0
        gray, lo, hi = plateau_equalize(img)
        self.assertEqual(gray.shape, img.shape)
        self.assertEqual(gray.dtype, np.uint8)
        self.assertGreater(int(gray.max()) - int(gray.min()), 200)
        self.assertLess(lo, hi)

    def test_unsharp_increases_high_frequency_on_an_edge(self) -> None:
        img = np.zeros((20, 20), dtype=np.float64)
        img[:, 10:] = 10.0
        sharp = unsharp(img, amount=0.8, sigma=1.0)
        self.assertGreater(float(np.std(sharp)), float(np.std(img)))
        self.assertEqual(unsharp(img, amount=0.0).shape, img.shape)


class ResizeTests(unittest.TestCase):
    def test_bilinear_scale_shape_and_ramp(self) -> None:
        ramp = np.tile(np.linspace(0, 10, 10), (8, 1))
        out = resize(ramp, 2, method="bilinear")
        self.assertEqual(out.shape, (16, 20))
        self.assertGreater(float(out[0, -1]), float(out[0, 0]))

    def test_bicubic_smooths_more_than_nearest(self) -> None:
        img = np.zeros((8, 8), dtype=np.float64)
        img[3:5, 3:5] = 10.0
        nearest = resize(img, 4, method="nearest")
        cubic = resize(img, 4, method="bicubic")
        # Nearest keeps a blocky step; bicubic spreads the peak.
        self.assertGreater(float((nearest == 0).mean()), float((np.abs(cubic) < 1e-6).mean()))


class NucMapTests(unittest.TestCase):
    def test_offset_map_and_bad_pixel_fill(self) -> None:
        rng = np.random.default_rng(2)
        pattern = rng.normal(0, 30, size=(24, 24))
        frames = [np.full((24, 24), 5000.0) + pattern + rng.normal(0, 1, size=pattern.shape) for _ in range(8)]
        frames[0][5, 7] = 8000.0
        for i in range(1, 8):
            frames[i][5, 7] = 8000.0
        frames[0][10, 10] = 4999.0
        for i in range(1, 8):
            frames[i][10, 10] = 4999.0
        # Pixel (10, 10) is stuck almost still; (5, 7) is a hot offset.
        ref = build_nuc_reference(frames, method="shutter")
        self.assertEqual(ref.offset.shape, pattern.shape)
        self.assertIsNotNone(ref.bad_pixels)
        scene = np.full((24, 24), 5100.0) + pattern
        scene[5, 7] = 8100.0
        fixed = apply_nuc_map(scene, ref, column_offset=False, replace_bad=True)
        self.assertLess(abs(float(fixed.mean()) - 5100.0), 15.0)
        self.assertLess(abs(float(fixed[5, 7]) - float(np.median(fixed[4:7, 6:9]))), 80.0)

    def test_find_and_replace_stuck_pixel(self) -> None:
        stack = np.ones((6, 12, 12), dtype=np.float64) * 100.0
        stack += np.random.default_rng(3).normal(0, 2, size=stack.shape)
        stack[:, 2, 3] = 40.0
        mask = find_bad_pixels(stack)
        self.assertTrue(bool(mask[2, 3]))
        image = stack.mean(axis=0)
        filled = replace_bad_pixels(image, mask)
        self.assertGreater(float(filled[2, 3]), 80.0)

    def test_identical_stack_does_not_mark_all_pixels_bad(self) -> None:
        # A NUC stack of the same frame has no temporal variance; marking
        # every pixel as stuck would make replace_bad_pixels a no-op at
        # a very high cost.
        frame = np.arange(24 * 32, dtype=np.float64).reshape(24, 32)
        stack = np.stack([frame] * 8, axis=0)
        ref = build_nuc_reference(stack, method="shutter")
        self.assertFalse(bool(ref.bad_pixels.all()))
        self.assertLessEqual(float(ref.bad_pixels.mean()), 0.01)

    def test_quantized_shutter_stack_flags_only_real_defects(self) -> None:
        # Integer counts, low noise, column FPN and a slow drift, like a short
        # real shutter stack. Only the planted defects may be marked.
        rng = np.random.default_rng(7)
        h, w, n = 192, 256, 32
        fpn = rng.normal(0.0, 300.0, (1, w)) + rng.normal(0.0, 40.0, (h, w))
        drift = np.linspace(0.0, 25.0, n)[:, None, None]
        stack = np.round(6000.0 + fpn[None] + drift + rng.normal(0.0, 1.2, (n, h, w)))
        stack[:, 10, 20] = 6000.0  # stuck
        stack[:, 100, 200] += 4000.0  # hot
        mask = find_bad_pixels(stack)
        self.assertTrue(mask[10, 20])
        self.assertTrue(mask[100, 200])
        self.assertLess(float(mask.mean()), 0.001)

    def test_isolated_bad_block_is_left_without_warning(self) -> None:
        import warnings

        image = np.arange(36, dtype=np.float64).reshape(6, 6)
        mask = np.zeros((6, 6), dtype=bool)
        mask[1:4, 1:4] = True
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            out = replace_bad_pixels(image, mask)
        self.assertEqual(out[2, 2], image[2, 2])
        self.assertNotEqual(out[1, 1], image[1, 1])

    def test_nuc_due_interval_and_min(self) -> None:
        cfg = AutoNucConfig(interval_s=10.0, min_interval_s=4.0, drift_enabled=False)
        self.assertEqual(nuc_due(cfg, 1.0, None), "missing")
        self.assertIsNone(nuc_due(cfg, 5.0, 2.0))
        self.assertEqual(nuc_due(cfg, 20.0, 5.0), "interval")

    def test_column_fpn_triggers_after_persistence(self) -> None:
        rng = np.random.default_rng(4)
        rows, cols = 96, 128
        base = 5400.0 + rng.normal(0, 2, (rows, cols))
        stripe = base + (16.0 * ((np.arange(cols) % 3) - 1))[None, :]
        cfg = AutoNucConfig(
            interval_s=999.0,
            min_interval_s=5.0,
            drift_col_std=8.0,
            drift_persist=5,
            drift_enabled=True,
        )
        state = AutoNucState()
        reasons = []
        previous = None
        for i in range(8):
            frame = stripe + rng.normal(0, 1.5, (rows, cols))
            reasons.append(nuc_due(cfg, 20.0 + i, 10.0, frame, previous, state))
            previous = frame
        self.assertIn("drift", reasons)
        self.assertGreaterEqual(reasons.index("drift"), 4)
        # A smooth left-right ramp is scene structure, not FPN.
        ramp = np.tile(np.arange(cols, dtype=np.float64), (rows, 1)) * 8.0
        self.assertLess(column_fpn_score(ramp), 2.0)
        self.assertIsNone(nuc_due(cfg, 20.0, 10.0, ramp, None, AutoNucState()))

    def test_moving_hand_does_not_trigger_drift(self) -> None:
        """A warm blob crossing the frame must not look like column FPN."""
        rng = np.random.default_rng(5)
        rows, cols = 192, 256
        background = 5400.0 + 0.2 * np.arange(cols)[None, :] + rng.normal(0, 3, (rows, cols))
        yy, xx = np.ogrid[:rows, :cols]
        cfg = AutoNucConfig(
            interval_s=999.0,
            min_interval_s=5.0,
            drift_col_std=8.0,
            drift_persist=10,
            drift_enabled=True,
        )
        state = AutoNucState()
        previous = None
        scores = []
        for i in range(36):
            cx = 36 + i * 5
            cy = 80 + (i % 6) * 3
            mask = ((yy - cy) / 28.0) ** 2 + ((xx - cx) / 22.0) ** 2 <= 1.0
            frame = background.copy()
            frame[mask] += 400.0
            scores.append(column_fpn_score(frame, previous))
            reason = nuc_due(cfg, 80.0 + i * 0.04, 10.0, frame, previous, state)
            self.assertIsNone(reason, msg=f"unexpected {reason} at step {i}")
            previous = frame
        self.assertLess(max(scores), 2.0)
        # Holding the hand still must also be ignored.
        held = background.copy()
        held[((yy - 100) / 28.0) ** 2 + ((xx - 140) / 22.0) ** 2 <= 1.0] += 400.0
        state = AutoNucState()
        previous = None
        for i in range(16):
            frame = held + rng.normal(0, 2, (rows, cols))
            self.assertIsNone(nuc_due(cfg, 80.0 + i * 0.04, 10.0, frame, previous, state))
            previous = frame

    def test_drift_trigger_can_be_disabled(self) -> None:
        rows, cols = 64, 96
        stripe = 5400.0 + (40.0 * ((np.arange(cols) % 3) - 1))[None, :]
        stripe = np.broadcast_to(stripe, (rows, cols)).copy()
        cfg = AutoNucConfig(
            interval_s=999.0,
            min_interval_s=5.0,
            drift_col_std=1.0,
            drift_persist=1,
            drift_enabled=False,
        )
        self.assertIsNone(nuc_due(cfg, 20.0, 10.0, stripe, None, AutoNucState()))


if __name__ == "__main__":
    unittest.main()

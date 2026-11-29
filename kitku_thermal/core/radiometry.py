"""Approximate counts-to-Celsius conversion, fitted from shutter and metadata."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from kitku_thermal.core.meta import MetaInfo, as_deci_celsius


def word_as_celsius(word: int) -> float | None:
    """Map a raw metadata word onto a plausible camera-body temperature."""
    value = int(word)
    deci = as_deci_celsius(value)
    if 5.0 <= deci <= 80.0:
        return deci
    if 5.0 <= value <= 80.0:
        return float(value)
    return None


def pick_body_temperature(info: MetaInfo) -> tuple[float | None, str]:
    """Choose a shutter / FPA temperature guess from parsed metadata words."""
    # Prefer words that already look like tenths of a degree in a camera-body range.
    ordered = [
        ("r193_c1", info.word_193_1),
        ("r193_c11", info.raw_words.get("r193_c11", 0)),
        ("r193_c0", info.word_193_0),
        ("r192_c1", info.word_192_1),
    ]
    for name, word in ordered:
        celsius = word_as_celsius(word)
        if celsius is not None:
            return celsius, name
    if info.ambient_c is not None:
        return float(info.ambient_c), "ambient_default"
    return None, "none"


@dataclass
class Radiometry:
    """Linear model: T = T_ref + (counts - counts_ref) / gain.

    Gain is in counts per degree Celsius. Until a second known-temperature
    point is supplied, the scale is approximate and should be labelled as such.
    """

    counts_ref: float | None = None
    t_ref_c: float | None = None
    t_ref_source: str = "none"
    gain: float | None = None
    gain_source: str = "none"
    approximate: bool = True
    points: list[tuple[float, float]] = field(default_factory=list)

    def is_ready(self) -> bool:
        return self.counts_ref is not None and self.t_ref_c is not None and self.gain not in (None, 0)

    def set_shutter_anchor(self, counts_ref: float, t_ref_c: float, source: str) -> None:
        self.counts_ref = float(counts_ref)
        self.t_ref_c = float(t_ref_c)
        self.t_ref_source = source
        self.points = [(self.counts_ref, self.t_ref_c)] + [
            point for point in self.points if abs(point[0] - self.counts_ref) > 1e-6
        ]
        self._refit()

    def add_point(self, counts: float, celsius: float) -> None:
        self.points.append((float(counts), float(celsius)))
        if self.counts_ref is None:
            self.counts_ref = float(counts)
            self.t_ref_c = float(celsius)
            self.t_ref_source = "user"
        self._refit()

    def estimate_gain_from_pairs(self, pairs: list[tuple[float, float]]) -> bool:
        """Fit gain from (counts, celsius) pairs with distinct temperatures."""
        if len(pairs) < 2:
            return False
        counts = np.array([p[0] for p in pairs], dtype=np.float64)
        temps = np.array([p[1] for p in pairs], dtype=np.float64)
        if float(np.std(temps)) < 0.2:
            return False
        # gain * (T - T0) ~= (C - C0); use least squares on all pairs vs the first.
        dt = temps - temps[0]
        dc = counts - counts[0]
        denom = float(np.dot(dt, dt))
        if denom < 1e-6:
            return False
        gain = float(np.dot(dc, dt) / denom)
        if not (0.3 <= abs(gain) <= 400.0):
            return False
        self.gain = gain
        self.gain_source = "pairs"
        self.approximate = True
        return True

    def _refit(self) -> None:
        unique = []
        for counts, temp in self.points:
            if all(abs(counts - u[0]) > 1e-6 or abs(temp - u[1]) > 1e-6 for u in unique):
                unique.append((counts, temp))
        if len(unique) >= 2 and self.estimate_gain_from_pairs(unique):
            self.approximate = len(unique) < 3
            self.gain_source = "calibration_points"

    def counts_to_c(self, counts: np.ndarray | float) -> np.ndarray | float | None:
        if not self.is_ready():
            return None
        values = (np.asarray(counts, dtype=np.float64) - self.counts_ref) / self.gain + self.t_ref_c
        if np.isscalar(counts):
            return float(values)
        return values

    def describe(self) -> dict:
        return {
            "counts_ref": self.counts_ref,
            "t_ref_c": self.t_ref_c,
            "t_ref_source": self.t_ref_source,
            "gain": self.gain,
            "gain_source": self.gain_source,
            "approximate": self.approximate,
            "ready": self.is_ready(),
            "n_points": len(self.points),
        }

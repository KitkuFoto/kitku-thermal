"""Counts-to-Celsius conversion from public T2S+ radiometric facts."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from kitku_thermal.core.meta import MetaInfo, decode_sensor_word


# Second radiation constant, micrometre-kelvin (CODATA).
C2_UM_K = 14387.768775
# Typical uncooled LWIR band centre used for a first-principles Planck slope.
PLANCK_WAVELENGTH_UM = 10.0
PLANCK_B = C2_UM_K / PLANCK_WAVELENGTH_UM
PLANCK_F = 1.0


def word_as_celsius(word: int) -> float | None:
    """Map a raw metadata word onto a plausible camera-body temperature."""
    decoded = decode_sensor_word(word)
    if 5.0 <= decoded <= 80.0:
        return decoded
    value = int(word)
    deci = float(value) / 10.0
    if 5.0 <= deci <= 80.0 and not (5.0 <= decoded <= 80.0):
        return deci
    if 5.0 <= value <= 80.0:
        return float(value)
    return None


def pick_body_temperature(info: MetaInfo) -> tuple[float | None, str]:
    """Choose an FPA / body temperature from parsed metadata words."""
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


def atmosphere_transmission(
    distance_m: float,
    humidity: float,
    air_c: float,
    ka: float,
    kb: float,
    kc: float,
) -> float:
    """Compact atmospheric transmission using the factory ka, kb, kc terms.

    The factory constants are logged by the vendor thermometry routine
    (EAthermometryT4Line) and stored in metadata row 193. At the usual
    defaults (1 m, humidity 0.45) the value is about 0.995, so this term
    is a small correction indoors. The form is a single exponential in
    sqrt(distance), with a humidity/temperature factor on kb.
    """
    distance_m = max(float(distance_m), 0.0)
    humidity = min(max(float(humidity), 0.0), 1.0)
    air_k = float(air_c) + 273.15
    if air_k < 1.0:
        air_k = 298.15
    kc_term = min(max(float(kc) * (1.0 - 273.15 / air_k), -20.0), 20.0)
    damp = math.exp(kc_term)
    optical = (float(ka) + float(kb) * math.sqrt(humidity) * damp) * math.sqrt(distance_m)
    optical = min(max(optical, -20.0), 20.0)
    tau = math.exp(-optical)
    return min(max(tau, 1e-4), 1.0)


def _planck_w(temp_c, R: float, B: float, F: float):
    Tk = np.asarray(temp_c, dtype=np.float64) + 273.15
    return R / (np.exp(B / Tk) - F)


def _planck_t(radiance, R: float, B: float, F: float):
    values = np.asarray(radiance, dtype=np.float64)
    argument = R / np.clip(values, 1e-9, None) + F
    argument = np.clip(argument, 1.0000001, None)
    temp = B / np.log(argument) - 273.15
    return temp


@dataclass
class Radiometry:
    """Radiometric model: a Planck inversion anchored on a closed shutter.

    The LUT idea (a 16384-entry count-to-°C table built from metadata) and
    the V2 rule "anchor the closed-shutter level at the FPA temperature"
    are public facts about this camera family. The inversion implemented
    here is the standard thermal-camera Planck form

        W(T) = R / (exp(B / T_K) - F)
        T_K  = B / ln(R / W + F)

    with B = c2 / 10 µm and F = 1, R chosen so that W(T_shutter) equals
    the NUC shutter-level counts. Emissivity, air temperature, humidity
    and the factory ka/kb/kc terms then undo a simple atmosphere/reflection
    measurement equation. A known-temperature scene point, if present, is
    applied as a constant offset after that model.
    """

    counts_ref: float | None = None
    t_ref_c: float | None = None
    t_ref_source: str = "none"
    gain: float | None = None
    gain_source: str = "none"
    approximate: bool = True
    points: list[tuple[float, float]] = field(default_factory=list)
    planck_R: float | None = None
    planck_B: float = PLANCK_B
    planck_F: float = PLANCK_F
    emissivity: float = 0.98
    tau: float = 1.0
    t_air_c: float = 25.0
    t_refl_c: float = 25.0
    offset_c: float = 0.0
    mode: str = "none"

    def is_ready(self) -> bool:
        if self.mode == "planck" and self.planck_R not in (None, 0):
            return self.counts_ref is not None and self.t_ref_c is not None
        return self.counts_ref is not None and self.t_ref_c is not None and self.gain not in (None, 0)

    def set_shutter_anchor(self, counts_ref: float, t_ref_c: float, source: str) -> None:
        self.counts_ref = float(counts_ref)
        self.t_ref_c = float(t_ref_c)
        self.t_ref_source = source
        self.points = [(self.counts_ref, self.t_ref_c)] + [
            point for point in self.points if abs(point[0] - self.counts_ref) > 1e-6
        ]
        self._refit()

    def set_planck_shutter(self, counts_ref: float, t_ref_c: float, info: MetaInfo | None = None, source: str = "fpa_as_shutter") -> None:
        """Anchor a Planck curve so the closed-shutter level reads T_ref."""
        self.counts_ref = float(counts_ref)
        self.t_ref_c = float(t_ref_c)
        self.t_ref_source = source
        self.planck_B = PLANCK_B
        self.planck_F = PLANCK_F
        Tk = self.t_ref_c + 273.15
        self.planck_R = self.counts_ref * (float(np.exp(self.planck_B / Tk)) - self.planck_F)
        self.mode = "planck"
        if info is not None:
            if info.emissivity is not None:
                self.emissivity = float(info.emissivity)
            if info.ambient_c is not None:
                self.t_air_c = float(info.ambient_c)
                self.t_refl_c = float(info.ambient_c)
            if info.humidity is not None and len(info.cal_floats) >= 5:
                ka, kb, kc = self._cal_atmosphere(info)
                self.tau = atmosphere_transmission(1.0, float(info.humidity), self.t_air_c, ka, kb, kc)
            elif info.humidity is not None:
                self.tau = atmosphere_transmission(1.0, float(info.humidity), self.t_air_c, -1e-5, 0.0082, 0.72)
        self.offset_c = 0.0
        self.approximate = True
        self.apply_scene_offsets()

    def _cal_atmosphere(self, info: MetaInfo) -> tuple[float, float, float]:
        # Published factory set is a, b, ka, kb, kc. Pick ka/kb/kc by magnitude
        # so a stray constant cannot overflow the transmission exponential.
        defaults = (-1.0e-5, 0.0082, 0.72)
        floats = [float(v) for v in info.cal_floats]
        ka = next((v for v in floats if -0.01 <= v < 0 and abs(v) < 0.01), defaults[0])
        kb = next((v for v in floats if 0.001 <= v <= 0.05), defaults[1])
        kc = next((v for v in floats if 0.3 <= v <= 1.5 and abs(v - kb) > 1e-6), defaults[2])
        return ka, kb, kc

    def add_point(self, counts: float, celsius: float) -> None:
        self.points.append((float(counts), float(celsius)))
        if self.counts_ref is None:
            self.counts_ref = float(counts)
            self.t_ref_c = float(celsius)
            self.t_ref_source = "user"
        if self.mode == "planck":
            self.apply_scene_offsets()
        else:
            self._refit()

    def apply_scene_offsets(self) -> None:
        """Add a constant °C bias from known scene points (not the shutter)."""
        if self.mode != "planck" or not self.is_ready():
            return
        residuals = []
        for counts, celsius in self.points:
            if self.counts_ref is not None and abs(counts - self.counts_ref) < 1.0:
                continue
            predicted = self._planck_counts_to_c(counts, apply_offset=False)
            residuals.append(float(celsius) - float(predicted))
        if residuals:
            self.offset_c = float(np.mean(residuals))
            self.gain_source = "planck_plus_scene_offset"
        else:
            self.offset_c = 0.0
            self.gain_source = "planck_shutter_anchor"
        self.approximate = True

    def estimate_gain_from_pairs(self, pairs: list[tuple[float, float]]) -> bool:
        """Fit gain from (counts, celsius) pairs with distinct temperatures."""
        if len(pairs) < 2:
            return False
        counts = np.array([p[0] for p in pairs], dtype=np.float64)
        temps = np.array([p[1] for p in pairs], dtype=np.float64)
        if float(np.std(temps)) < 0.2:
            return False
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
        if self.mode != "planck":
            self.mode = "linear"
        return True

    def _refit(self) -> None:
        unique = []
        for counts, temp in self.points:
            if all(abs(counts - u[0]) > 1e-6 or abs(temp - u[1]) > 1e-6 for u in unique):
                unique.append((counts, temp))
        if len(unique) >= 2 and self.estimate_gain_from_pairs(unique):
            self.approximate = len(unique) < 3
            self.gain_source = "calibration_points"

    def _planck_counts_to_c(self, counts, apply_offset: bool = True):
        R = float(self.planck_R)
        B = float(self.planck_B)
        F = float(self.planck_F)
        epsilon = min(max(float(self.emissivity), 0.1), 1.0)
        tau = min(max(float(self.tau), 1e-4), 1.0)
        w_refl = _planck_w(self.t_refl_c, R, B, F)
        w_atm = _planck_w(self.t_air_c, R, B, F)
        measured = np.asarray(counts, dtype=np.float64)
        scene = (measured - (1.0 - epsilon) * tau * w_refl - (1.0 - tau) * w_atm) / (epsilon * tau)
        temp = _planck_t(scene, R, B, F)
        if apply_offset:
            temp = temp + self.offset_c
        if np.isscalar(counts) or (isinstance(counts, float) or isinstance(counts, int)):
            return float(np.asarray(temp).reshape(-1)[0])
        return temp

    def counts_to_c(self, counts: np.ndarray | float) -> np.ndarray | float | None:
        if not self.is_ready():
            return None
        if self.mode == "planck" and self.planck_R not in (None, 0):
            return self._planck_counts_to_c(counts, apply_offset=True)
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
            "mode": self.mode,
            "planck_B": self.planck_B,
            "planck_R": self.planck_R,
            "emissivity": self.emissivity,
            "tau": self.tau,
            "offset_c": self.offset_c,
        }

"""Decode T2S+ metadata rows 192-195 without a vendor lookup table."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

import numpy as np


def _f32(word0: int, word1: int, order: str) -> float:
    if order == "low_first":
        bits = ((int(word1) & 0xFFFF) << 16) | (int(word0) & 0xFFFF)
    elif order == "high_first":
        bits = ((int(word0) & 0xFFFF) << 16) | (int(word1) & 0xFFFF)
    else:
        raise ValueError(f"unknown float word order: {order!r}")
    return float(struct.unpack("<f", struct.pack("<I", bits))[0])


def _plausible(value: float) -> bool:
    return value == value and abs(value) < 1.0e6 and not abs(value) > 1.0e5


@dataclass(frozen=True)
class MetaInfo:
    """Structured view of the four metadata rows."""

    row192: np.ndarray
    row193: np.ndarray
    row194: np.ndarray
    row195: np.ndarray
    frame_mean_word: int
    word_192_1: int
    word_193_0: int
    word_193_1: int
    ambient_c: float | None
    humidity: float | None
    emissivity: float | None
    cal_floats: tuple[float, ...]
    raw_words: dict[str, int] = field(default_factory=dict)


def _extract_user_floats(row193: np.ndarray) -> tuple[float | None, float | None, float | None, tuple[float, ...]]:
    """Read the IEEE-754 values packed in row 193 (little-endian uint32 words)."""
    row = np.asarray(row193, dtype=np.uint16)
    floats: list[float] = []
    # Walk even and odd alignments, keep values that look like cal / environment.
    for start in range(0, min(row.size - 1, 24)):
        value = _f32(int(row[start]), int(row[start + 1]), "low_first")
        if _plausible(value):
            floats.append(value)
    ambient = None
    humidity = None
    emissivity = None
    # The unit used for development stores, in low-first order:
    #   [3]=0.2347, [5]=31.179, [7]~-1e-5, [9]=0.0082, [11]~0.715,
    #   then 25 C, 25 C, 0.45, 0.98.
    candidates = []
    for start in range(0, min(row.size - 1, 40)):
        value = _f32(int(row[start]), int(row[start + 1]), "low_first")
        candidates.append((start, value))
    for start, value in candidates:
        if start < 15:
            continue
        if ambient is None and 10.0 <= value <= 45.0:
            ambient = value
        if humidity is None and 0.2 <= value <= 0.95:
            humidity = value
        if emissivity is None and 0.7 <= value <= 1.0:
            emissivity = value
    cal = tuple(
        value
        for start, value in candidates
        if start <= 12 and _plausible(value) and abs(value) > 1e-8
    )
    return ambient, humidity, emissivity, cal


def parse_meta(meta: np.ndarray) -> MetaInfo:
    """Parse a (4, 256) uint16 metadata block."""
    block = np.asarray(meta, dtype=np.uint16)
    if block.shape != (4, 256):
        raise ValueError(f"expected metadata shape (4, 256), got {block.shape}")
    ambient, humidity, emissivity, cal = _extract_user_floats(block[1])
    raw = {
        "r192_c0": int(block[0, 0]),
        "r192_c1": int(block[0, 1]),
        "r192_c16": int(block[0, 16]),
        "r193_c0": int(block[1, 0]),
        "r193_c1": int(block[1, 1]),
        "r193_c11": int(block[1, 11]),
        "r193_c12": int(block[1, 12]),
    }
    return MetaInfo(
        row192=block[0].copy(),
        row193=block[1].copy(),
        row194=block[2].copy(),
        row195=block[3].copy(),
        frame_mean_word=int(block[0, 0]),
        word_192_1=int(block[0, 1]),
        word_193_0=int(block[1, 0]),
        word_193_1=int(block[1, 1]),
        ambient_c=ambient,
        humidity=humidity,
        emissivity=emissivity,
        cal_floats=cal,
        raw_words=raw,
    )


def as_deci_celsius(word: int) -> float:
    """Interpret a metadata word as tenths of a degree Celsius."""
    return float(word) / 10.0


def decode_sensor_word(word: int) -> float:
    """Convert a T2S+ temperature register to Celsius.

    Public fact from Dmytro's T2S+ write-up (dmytroengineering.com / ddl.red):

        if word < 2049:
            x, scale = word, 0.625
        else:
            x, scale = 0xFFF - word, -0.625
        T = (x * scale + 2731.5) / 10 - 273.15

    Metadata offset 257 (row 193, column 1) is the core / FPA reading.
    The same formula is used for a shutter-temperature register when present.
    The published log line shutTemper=451 decodes to 28.1875 C, matching
    the camera's own floatShutTemper=28.19 printout.
    """
    value = int(word) & 0xFFFF
    if value < 2049:
        magnitude = float(value)
        scale = 0.625
    else:
        magnitude = float(0xFFF - value)
        scale = -0.625
    return (magnitude * scale + 2731.5) / 10.0 - 273.15


def nonzero_words(row: np.ndarray) -> list[tuple[int, int]]:
    data = np.asarray(row, dtype=np.uint16)
    return [(int(i), int(data[i])) for i in range(data.size) if int(data[i]) != 0]

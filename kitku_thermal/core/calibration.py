"""Calibration-point records: ROI stats and JSON load/save."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from kitku_thermal.core.frame import FRAME_COLS, IMAGE_ROWS
from kitku_thermal.core.radiometry import Radiometry


def roi_bounds(
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    rows: int = IMAGE_ROWS,
    cols: int = FRAME_COLS,
) -> tuple[int, int, int, int]:
    """Convert image-area fractions to integer row/column bounds [r0, r1), [c0, c1)."""
    c0 = int(round(float(x0) * cols))
    c1 = int(round(float(x1) * cols))
    r0 = int(round(float(y0) * rows))
    r1 = int(round(float(y1) * rows))
    c0 = min(max(c0, 0), cols - 1)
    c1 = min(max(c1, c0 + 1), cols)
    r0 = min(max(r0, 0), rows - 1)
    r1 = min(max(r1, r0 + 1), rows)
    return r0, r1, c0, c1


def parse_roi_fractions(text: str) -> tuple[float, float, float, float]:
    """Parse 'x0,x1,y0,y1' fractions."""
    parts = [float(item.strip()) for item in text.split(",")]
    if len(parts) != 4:
        raise ValueError("ROI must be four comma-separated fractions: x0,x1,y0,y1")
    x0, x1, y0, y1 = parts
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        raise ValueError("ROI fractions must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1")
    return x0, x1, y0, y1


def ellipse_mask(
    shape: tuple[int, int],
    r0: int,
    r1: int,
    c0: int,
    c1: int,
) -> np.ndarray:
    """Boolean ellipse inscribed in the rectangle [r0, r1) x [c0, c1)."""
    rows, cols = shape
    cy = 0.5 * (r0 + r1 - 1)
    cx = 0.5 * (c0 + c1 - 1)
    ry = max((r1 - r0) / 2.0, 0.5)
    rx = max((c1 - c0) / 2.0, 0.5)
    yy, xx = np.ogrid[0:rows, 0:cols]
    return ((yy - cy) / ry) ** 2 + ((xx - cx) / rx) ** 2 <= 1.0


def roi_stats(image: np.ndarray, mask: np.ndarray) -> dict[str, float]:
    """Mean, standard deviation, min, max and count of masked pixels."""
    values = np.asarray(image, dtype=np.float64)[np.asarray(mask, dtype=bool)]
    if values.size == 0:
        raise ValueError("ROI mask is empty")
    return {
        "mean": float(values.mean()),
        "std": float(values.std()),
        "min": float(values.min()),
        "max": float(values.max()),
        "n_pixels": int(values.size),
    }


def load_calibration(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("calibration file must contain a JSON object")
    data.setdefault("version", 1)
    data.setdefault("points", [])
    return data


def save_calibration(path: str | Path, data: dict) -> Path:
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return dest


def upsert_point(data: dict, point: dict) -> dict:
    """Replace or append a point with the same integer id."""
    points = list(data.get("points") or [])
    ident = point.get("id")
    replaced = False
    for index, existing in enumerate(points):
        if ident is not None and existing.get("id") == ident:
            points[index] = point
            replaced = True
            break
    if not replaced:
        points.append(point)
    data = dict(data)
    data["points"] = points
    data["version"] = int(data.get("version") or 1)
    return data


def apply_to_radiometry(data: dict, radiometry: Radiometry) -> int:
    """Add every stored (counts, celsius) point to a radiometry model."""
    added = 0
    for point in data.get("points") or []:
        counts = point.get("nuc_corrected_mean_counts")
        celsius = point.get("celsius")
        if counts is None or celsius is None:
            continue
        radiometry.add_point(float(counts), float(celsius))
        added += 1
    return added

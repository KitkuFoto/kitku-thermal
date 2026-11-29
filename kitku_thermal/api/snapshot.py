"""Save a processed view and optional raw frame."""

from __future__ import annotations

from pathlib import Path

import numpy as np

_MISSING_IMAGE_LIB = (
    "save_snapshot needs OpenCV or Pillow to write a PNG. "
    "Install one of:  pip install opencv-python    or    pip install Pillow"
)


def _write_png(path: Path, rgb: np.ndarray) -> None:
    image = np.asarray(rgb)
    if image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3:
        raise ValueError("rgb must be an HxWx3 uint8 array")
    try:
        import cv2
    except ImportError:
        cv2 = None
    if cv2 is not None:
        if not cv2.imwrite(str(path), cv2.cvtColor(image, cv2.COLOR_RGB2BGR)):
            raise RuntimeError(f"OpenCV could not write PNG: {path}")
        return
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(_MISSING_IMAGE_LIB) from exc
    Image.fromarray(image, mode="RGB").save(str(path))


def save_snapshot(path: str | Path, frame, raw: bool = True) -> dict[str, str]:
    """Write a PNG of frame.rgb and, if raw=True, a .npy of frame.raw.

    Requires `opencv-python` (the `desktop` extra) or `Pillow`.
    """
    dest = Path(path)
    if dest.suffix.lower() in {".png", ".npy"}:
        stem = dest.with_suffix("")
    else:
        stem = dest
    png_path = Path(str(stem) + ".png")
    png_path.parent.mkdir(parents=True, exist_ok=True)
    _write_png(png_path, frame.rgb)
    saved = {"png": str(png_path)}
    if raw:
        npy_path = Path(str(stem) + "_raw.npy")
        np.save(str(npy_path), np.asarray(frame.raw))
        saved["npy"] = str(npy_path)
    return saved

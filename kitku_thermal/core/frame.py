"""Parse a packed 256 x 196 little-endian uint16 T2S+ frame."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

FRAME_ROWS = 196
FRAME_COLS = 256
IMAGE_ROWS = 192
META_ROWS = 4
PACKED_BYTES = FRAME_ROWS * FRAME_COLS * 2


@dataclass(frozen=True)
class ParsedFrame:
    counts: np.ndarray
    meta: np.ndarray
    full: np.ndarray
    serial: str | None
    model: str | None
    ascii_fields: tuple[str, ...]


def to_full_frame(data) -> np.ndarray:
    """Return a writable (196, 256) uint16 array from a capture or file buffer."""
    array = np.ascontiguousarray(data)
    if array.dtype == np.uint16 and array.shape == (FRAME_ROWS, FRAME_COLS):
        return array.copy()
    if array.dtype == np.uint16 and array.size == FRAME_ROWS * FRAME_COLS:
        return np.ascontiguousarray(array.reshape(FRAME_ROWS, FRAME_COLS)).copy()

    raw = array.tobytes()
    if len(raw) != PACKED_BYTES:
        raise ValueError(
            f"expected {PACKED_BYTES} bytes ({FRAME_ROWS}x{FRAME_COLS} uint16), got {len(raw)}"
        )
    words = np.frombuffer(raw, dtype="<u2")
    return np.ascontiguousarray(words.reshape(FRAME_ROWS, FRAME_COLS)).copy()


def ascii_fields_from_row(row: np.ndarray) -> tuple[str, ...]:
    """Split a metadata row into printable ASCII fields (little-endian bytes)."""
    raw = np.ascontiguousarray(row, dtype="<u2").tobytes()
    fields: list[str] = []
    current: list[str] = []
    for value in raw:
        if 32 <= value < 127:
            current.append(chr(value))
        else:
            if current:
                fields.append("".join(current))
                current = []
    if current:
        fields.append("".join(current))
    return tuple(field for field in fields if len(field) >= 3)


def _pick_identity(fields: tuple[str, ...]) -> tuple[str | None, str | None]:
    serial: str | None = None
    model: str | None = None
    for field in fields:
        upper = field.upper()
        looks_like_model = (
            upper.startswith("T2")
            or upper.startswith("T3")
            or upper.startswith("HT")
            or "_A" in upper
        )
        if model is None and looks_like_model:
            model = field
            continue
        if serial is None and len(field) >= 6:
            serial = field
    if serial is None and fields:
        serial = fields[0]
    if model is None:
        for field in fields:
            if field != serial:
                model = field
                break
    return serial, model


def parse_frame(data) -> ParsedFrame:
    """Split image rows, metadata rows, and identity strings from one frame."""
    full = to_full_frame(data)
    counts = full[:IMAGE_ROWS].copy()
    meta = full[IMAGE_ROWS:].copy()
    fields = ascii_fields_from_row(meta[2])
    serial, model = _pick_identity(fields)
    return ParsedFrame(
        counts=counts,
        meta=meta,
        full=full,
        serial=serial,
        model=model,
        ascii_fields=fields,
    )

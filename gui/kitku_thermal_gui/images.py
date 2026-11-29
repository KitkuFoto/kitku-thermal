# Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Image providers: the live frame and palette gradient previews."""

from __future__ import annotations

import threading

import numpy as np
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtQuick import QQuickImageProvider


def rgb_to_qimage(rgb: np.ndarray) -> QImage:
    """Copy an HxWx3 uint8 array into a QImage that owns its pixels."""
    arr = np.ascontiguousarray(rgb, dtype=np.uint8)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()


class FrameProvider(QQuickImageProvider):
    """Serves the most recent frame as image://thermal/<n>."""

    def __init__(self) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._lock = threading.Lock()
        self._image = QImage(4, 3, QImage.Format.Format_RGB888)
        self._image.fill(QColor("#000000"))

    def set_image(self, image: QImage) -> None:
        with self._lock:
            self._image = image

    def image(self) -> QImage:
        with self._lock:
            return self._image

    def requestImage(self, ident: str, size: QSize, requested: QSize) -> QImage:  # noqa: N802
        img = self.image()
        if size is not None:
            size.setWidth(img.width())
            size.setHeight(img.height())
        return img


class LutProvider(QQuickImageProvider):
    """Serves palette gradients: image://lut/<name>/h (left=cold) or /v (top=hot)."""

    def __init__(self, luts: dict) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._luts = {name: np.asarray(lut, dtype=np.uint8) for name, lut in luts.items()}

    def requestImage(self, ident: str, size: QSize, requested: QSize) -> QImage:  # noqa: N802
        name, _, orient = ident.partition("/")
        lut = self._luts.get(name)
        if lut is None:
            lut = np.repeat(np.arange(256, dtype=np.uint8)[:, None], 3, axis=1)
        if orient == "v":
            strip = lut[::-1].reshape(256, 1, 3)
        else:
            strip = lut.reshape(1, 256, 3)
        img = rgb_to_qimage(strip)
        if size is not None:
            size.setWidth(img.width())
            size.setHeight(img.height())
        return img

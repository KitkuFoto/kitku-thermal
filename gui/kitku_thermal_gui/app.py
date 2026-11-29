# Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Application setup: Qt Quick engine, providers and the backend."""

from __future__ import annotations

import os
import sys
from pathlib import Path

QML_DIR = Path(__file__).resolve().parent / "qml"


def _prepare_env() -> None:
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Material")
    os.environ.setdefault("QT_QUICK_CONTROLS_MATERIAL_VARIANT", "Dense")
    os.environ.setdefault("QT_QUICK_CONTROLS_MATERIAL_THEME", "Dark")


def create_app(argv=None, *, source: str | None = None, cal_file: str | None = None,
               mock_fps: float | None = None, snapshot_dir: str | None = None, scan: bool = True):
    """Build (app, engine, backend). The caller runs app.exec()."""
    _prepare_env()
    from PySide6.QtGui import QFont, QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle

    from kitku_thermal import palettes

    from .backend import Backend
    from .images import FrameProvider, LutProvider

    app = QGuiApplication.instance() or QGuiApplication(list(argv or sys.argv))
    app.setApplicationName("Kitku Thermal")
    app.setOrganizationName("Kitku")
    app.setApplicationDisplayName("Kitku Thermal")
    QQuickStyle.setStyle("Material")
    font = QFont("Segoe UI" if sys.platform == "win32" else "Inter")
    font.setPointSizeF(9.5)
    app.setFont(font)

    frames = FrameProvider()
    backend = Backend(frames, cal_file=cal_file, mock_fps=mock_fps, snapshot_dir=snapshot_dir)
    engine = QQmlApplicationEngine()
    engine.addImageProvider("thermal", frames)
    engine.addImageProvider("lut", LutProvider(palettes()))
    engine.rootContext().setContextProperty("backend", backend)
    engine.load(str(QML_DIR / "Main.qml"))
    if not engine.rootObjects():
        raise RuntimeError("Nie udało się załadować interfejsu QML")
    app.aboutToQuit.connect(backend.shutdown)
    # keep Python wrappers alive as long as the engine
    engine._kitku_refs = (frames, backend)  # type: ignore[attr-defined]

    if source:
        backend.add_source(source)
        backend.connectSource(source)
    if scan:
        backend.refreshDevices()
    return app, engine, backend

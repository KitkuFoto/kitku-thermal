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


def _preload_qt_libraries() -> None:
    """Load PySide6's Qt DLLs by full path under the Microsoft Store Python.

    That interpreter runs in an app container that ignores PATH, so the Qt
    Quick plugins under qml/ cannot find Qt6Quick.dll and friends next to
    the PySide6 package. Loading them up front lets the plugins resolve.
    """
    if sys.platform != "win32":
        return
    base = getattr(sys, "_base_executable", "") or sys.executable
    if "WindowsApps" not in base:
        return
    import ctypes
    import PySide6

    root = Path(PySide6.__file__).resolve().parent
    pending = sorted(root.glob("Qt6*.dll"))
    # Dependencies between the DLLs make the order matter; retry until stable.
    while pending:
        failed = []
        for path in pending:
            try:
                ctypes.WinDLL(str(path))
            except OSError:
                failed.append(path)
        if len(failed) == len(pending):
            break
        pending = failed


def create_app(argv=None, *, source: str | None = None, cal_file: str | None = None,
               mock_fps: float | None = None, snapshot_dir: str | None = None, scan: bool = True):
    """Build (app, engine, backend). The caller runs app.exec()."""
    _prepare_env()
    _preload_qt_libraries()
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

# Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""python -m kitku_thermal_gui [--source camera:0 | mock:clip.npz]"""

from __future__ import annotations

import argparse
import sys


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="kitku_thermal_gui", description="Podgląd kamery termowizyjnej T2S+")
    parser.add_argument("--source", help="camera:0, numer kamery albo mock:ścieżka.npz")
    parser.add_argument("--cal", dest="cal_file", help="plik kalibracji JSON (opcjonalnie)")
    parser.add_argument("--mock-fps", type=float, default=None, help="tempo odtwarzania nagrań (domyślnie z nagrania albo 25; 0 = maksymalnie)")
    parser.add_argument("--snapshot-dir", help="katalog zdjęć (domyślnie Obrazy/Kitku Thermal)")
    args = parser.parse_args(argv)

    source = args.source
    if source and source.isdigit():
        source = f"camera:{source}"
    elif source and not source.startswith(("camera:", "mock:")):
        source = f"mock:{source}"

    from .app import create_app

    app, engine, backend = create_app(sys.argv[:1], source=source, cal_file=args.cal_file,
                                      mock_fps=args.mock_fps, snapshot_dir=args.snapshot_dir)
    code = app.exec()
    backend.shutdown()
    # tear the QML scene down before the objects it binds to
    import shiboken6

    shiboken6.delete(engine)
    return code


if __name__ == "__main__":
    sys.exit(main())

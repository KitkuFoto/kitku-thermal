# Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Headless self-test of the GUI against a recorded clip.

    QT_QPA_PLATFORM=offscreen python scripts/selftest.py --clip samples/t2s_plus_shutter_full.npz

Checks live parameter changes, presets, palette switch, NUC, snapshot and
units, then renders screenshots into render/.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QObject  # noqa: E402

import kitku_thermal as kt  # noqa: E402
from kitku_thermal_gui.app import create_app  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
FPS_INFO: list[tuple[float, float]] = []


def pump(seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def wait_for(cond, timeout: float, step: float = 0.02) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        QCoreApplication.processEvents()
        if cond():
            return True
        time.sleep(step)
    return False


def check(name: str, ok: bool, info: str = "") -> None:
    RESULTS.append((name, bool(ok), info))
    print(("OK   " if ok else "FAIL ") + name + (f"  [{info}]" if info else ""), flush=True)


def next_frame(backend, timeout=30.0):
    """Wait for a core frame built strictly after this call."""
    pipe = backend.pipeline
    start = pipe.latest_frame().frame_id if pipe.latest_frame() else 0
    ok = wait_for(lambda: pipe.latest_frame() is not None and pipe.latest_frame().frame_id >= start + 2, timeout)
    pump(0.1)
    return pipe.latest_frame() if ok else None


def detail_energy(rgb: np.ndarray) -> float:
    step = max(1, rgb.shape[1] // 256)  # measure at sensor resolution
    g = rgb[::step, ::step].astype(np.float32).mean(axis=2)
    lap = 4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]
    return float(np.mean(np.abs(lap)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", default=str(ROOT.parent / "samples" / "t2s_plus_shutter.npz"))
    ap.add_argument("--render", default=str(ROOT / "render"))
    ap.add_argument("--fast", action="store_true", help="scale=2 for quicker frames")
    ap.add_argument("--mock-fps", type=float, default=None, help="override clip playback rate")
    args = ap.parse_args()
    out = Path(args.render)
    out.mkdir(parents=True, exist_ok=True)
    snapdir = Path(tempfile.mkdtemp(prefix="kitku_snap_"))

    app, engine, be = create_app(["selftest"], source=f"mock:{args.clip}", snapshot_dir=str(snapdir),
                                  mock_fps=args.mock_fps, scan=False)
    win = engine.rootObjects()[0]
    win.resize(1440, 900)

    t0 = time.time()
    first = wait_for(lambda: be.frameId > 0, 40)
    check("połączenie i pierwsza klatka", first, f"state={be.state}, po {time.time() - t0:.2f} s")
    if be.frameId == 0:
        return finish(app, be, engine)
    if args.fast:
        be.setParam("scale", 2)
    pipe = be.pipeline

    # GUI-side rate: distinct frames shown per second (timer cap 25/s)
    wait_for(lambda: not be.nucRunning, 20)
    pump(1.0)
    n0, c0, t1 = be.frameId, pipe.latest_frame().frame_id, time.time()
    pump(5.0)
    dt = time.time() - t1
    gui_fps = (be.frameId - n0) / dt
    core_fps = (pipe.latest_frame().frame_id - c0) / dt
    check("GUI pokazuje każdą klatkę rdzenia (limit 25/s)", gui_fps >= 0.9 * min(core_fps, 25.0) - 0.5,
          f"GUI {gui_fps:.1f} kl/s, rdzeń {core_fps:.1f} kl/s")
    FPS_INFO.append((gui_fps, be.fps))

    # palette switch -> gray image (R == G == B)
    f0 = next_frame(be)
    be.setParam("palette", "gray")
    f1 = next_frame(be)
    gray = f1 is not None and np.array_equal(f1.rgb[..., 0], f1.rgb[..., 1]) and np.array_equal(f1.rgb[..., 1], f1.rgb[..., 2])
    color0 = f0 is not None and not np.array_equal(f0.rgb[..., 0], f0.rgb[..., 2])
    check("paleta na żywo (ironbow → szarość)", gray and color0 and pipe.get_params()["palette"] == "gray")

    # preset dropdown keeps palette, sets smoothing keys
    be.applyPreset("soft")
    p = pipe.get_params()
    soft = kt.presets()["soft"]
    keys = be._preset_keys  # noqa: SLF001
    same = all(p[k] == soft[k] for k in keys)
    check("preset 'soft' z listy (tylko klucze profilu)", same and be.preset == "soft" and p["palette"] == "gray", f"preset={be.preset}, palette={p['palette']}")
    fs = next_frame(be)
    be.applyPreset("sharp")
    fh = next_frame(be)
    es, eh = detail_energy(fs.rgb), detail_energy(fh.rgb)
    check("soft → sharp zmienia obraz", eh > es * 1.05, f"detal soft={es:.2f} sharp={eh:.2f}")

    # slider -> Własny + visible effect
    be.setParam("enhance", 0.0)
    be.setParam("upscale_sharpen", 0.0)
    fa = next_frame(be)
    fa2 = next_frame(be)
    be.setParam("enhance", 2.0)
    be.setParam("upscale_sharpen", 1.5)
    fb = next_frame(be)
    ea, eb = detail_energy(fa.rgb), detail_energy(fb.rgb)
    base = float(np.mean(np.abs(fa2.rgb.astype(np.int16) - fa.rgb.astype(np.int16))))
    dif = float(np.mean(np.abs(fb.rgb.astype(np.int16) - fa2.rgb.astype(np.int16))))
    check("suwak szczegółów działa na żywo", (eb > ea * 1.15 or dif > 2 * base) and pipe.get_params()["enhance"] == 2.0,
          f"detal {ea:.2f} → {eb:.2f}, zmiana pikseli {dif:.2f} vs szum klatek {base:.2f}")
    check("ruch suwaka → rdzeń zgłasza 'custom' (Własny)", be.preset == "custom" and pipe.get_params()["sharpness"] == "custom")
    be.applyPreset("normal")
    check("powrót do 'normal'", be.preset == "normal" and pipe.get_params()["enhance"] == kt.presets()["normal"]["enhance"])

    # bool / enum from schema
    be.setParam("spatial_method", "bilateral")
    be.setParam("temporal", False)
    pp = pipe.get_params()
    check("enum i przełącznik ze schematu", pp["spatial_method"] == "bilateral" and pp["temporal"] is False)
    be.resetGroup("Wygładzanie")
    pp = pipe.get_params()
    check("reset sekcji", pp["spatial_method"] == "guided" and pp["temporal"] is True)

    # units
    st_c = be.stats
    be.setParam("units", "F")
    next_frame(be)
    st_f = be.stats
    try:
        okf = st_f["unit"] == "°F" and abs(float(st_f["max"]) - (float(pipe.latest_frame().stats["max_c"]) * 9 / 5 + 32)) < 0.11
        okf = okf and pipe.latest_frame().stats.get("unit") == "F"
    except ValueError:
        okf = False
    check("°C → °F", okf, f"{st_c['max']} {st_c['unit']} → {st_f['max']} {st_f['unit']}")
    be.setParam("units", "C")

    # legend ticks (palette index -> temperature)
    st = be.stats
    ticks = sorted(st.get("ticks") or [], key=lambda t: t["pos"])  # top (hot) first
    try:
        vals = [float(t["text"]) for t in ticks]
        lo, hi = float(st["min"]), float(st["max"])
        mono = all(vals[i] > vals[i + 1] for i in range(len(vals) - 1))  # top (hot) first
        inside = all(lo - 0.05 <= v <= hi + 0.05 for v in vals)
        mid_ok = ticks[1]["text"] == st["mid"]
    except (ValueError, KeyError, IndexError):
        vals, mono, inside, mid_ok = [], False, False, False
    check("legenda: znaczniki pośrednie", len(vals) == 3 and mono and inside and mid_ok,
          f"{st.get('max')} | {' | '.join(t['text'] for t in ticks)} | {st.get('min')} {st.get('unit')}")

    # spot
    be.setSpot(0.3, 0.6)
    pump(0.2)
    check("punkt pomiaru (temp_at)", be.spotSet and be.spotText not in ("", "—"), be.spotText)
    be.clearSpot()

    # NUC
    seen = {"run": False}
    be.nucRunningChanged.connect(lambda: seen.__setitem__("run", seen["run"] or be.nucRunning))
    nuc_btn = win.findChild(QObject, "nucButton")
    nuc_btn.clicked.emit()  # same path as a click
    started = wait_for(lambda: seen["run"], 5)
    done = wait_for(lambda: not be.nucRunning, 40)
    check("przycisk NUC (stan w trakcie → koniec)", started and done and be.lastNuc != "", f"ostatni={be.lastNuc}")

    # snapshot
    snap_btn = win.findChild(QObject, "snapshotButton")
    before = set(snapdir.glob("*"))
    snap_btn.clicked.emit()
    pump(0.5)
    new = sorted(set(snapdir.glob("*")) - before)
    pngs = [p for p in new if p.suffix == ".png"]
    npys = [p for p in new if p.name.endswith("_raw.npy")]
    okraw = bool(npys) and np.load(npys[0]).shape == (196, 256)
    check("zdjęcie PNG + raw", bool(pngs) and okraw, ", ".join(p.name for p in new))

    # ---------------------------------------------------------- screenshots
    be.setParam("palette", "ironbow")
    be.applyPreset("normal")
    next_frame(be)
    next_frame(be)
    pump(3.2)  # let the snapshot toast fade out
    win.grabWindow().save(str(out / "01_widok_domyslny.png"))

    be.setParam("palette", "rainbow")
    win.findChild(QObject, "thermalView").setProperty("smoothDisplay", True)
    next_frame(be)
    be.setSpot(0.62, 0.32)
    pump(0.6)
    win.grabWindow().save(str(out / "02_paleta_teczowa_punkt.png"))

    be.clearSpot()
    be.setParam("palette", "white-hot")
    be.setParam("temporal_sigma", 16.0)
    panel = win.findChild(QObject, "sidePanel")
    panel.setProperty("expandedGroups", {"Wygładzanie": True, "Szczegóły": True})
    next_frame(be)
    pump(0.8)
    win.grabWindow().save(str(out / "03_wygladzanie_wlasny.png"))

    win.resize(1100, 700)
    be.setParam("palette", "ironbow")
    be.applyPreset("soft")
    panel.setProperty("expandedGroups", {"Kontrast": True})
    next_frame(be)
    pump(0.8)
    win.grabWindow().save(str(out / "04_minimalne_okno_1100x700.png"))
    check("zrzuty ekranu", all((out / n).is_file() for n in (
        "01_widok_domyslny.png", "02_paleta_teczowa_punkt.png", "03_wygladzanie_wlasny.png", "04_minimalne_okno_1100x700.png")))
    return finish(app, be, engine)


def finish(app, be, engine=None) -> int:
    be.shutdown()
    if engine is not None:
        import shiboken6

        shiboken6.delete(engine)
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

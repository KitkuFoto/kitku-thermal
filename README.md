# kitku-thermal

Desktop viewer and processing core for the Xinfrared / InfiRay T2S+ USB
thermal camera (256×192).

- Live view on Windows through Media Foundation (raw 16-bit frames)
- Shutter-based non-uniformity correction (NUC) for V2 sensors, run at
  start-up and kept up to date automatically
- Edge-preserving denoise, plateau AGC, detail enhancement, Lanczos upscaling
- Palettes, approximate temperatures in °C / °F, spot readings, snapshots
- A modern Qt Quick GUI (`gui/`) and a minimal OpenCV viewer, both built on
  the same public `Pipeline` API

![GUI](gui/render/01_widok_domyslny.png)

## Repository layout

| Path | Contents |
| --- | --- |
| `kitku_thermal/core` | NumPy only: frame parsing, NUC, denoise, AGC, palettes, radiometry |
| `kitku_thermal/capture` | Windows capture (OpenCV / MSMF) and camera discovery |
| `kitku_thermal/api` | public `Pipeline` API for a live camera or a recorded clip |
| `kitku_thermal/viewer` | minimal OpenCV desktop viewer |
| `gui/` | `kitku_thermal_gui` 0.2.1, Qt Quick desktop GUI (PySide6) |
| `samples/` | a short recorded clip for trying things without a camera |
| `tests/` | unit tests |

See [API.md](API.md) for the public interface and
[ALGORITHMS.md](ALGORITHMS.md) for how the image is processed.

## Supported cameras

The T2S+ is found automatically on Windows by name or by USB ID:
`04b4:0100` and `3474:6002` (shown as `T2S+_A2`). It is captured with
Media Foundation; DirectShow does not deliver the raw frames.

## Install

Python 3.10 or later. In a virtual environment:

```
git clone https://github.com/KitkuFoto/kitku-thermal.git
cd kitku-thermal
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -e ".[snapshots]"     # core + OpenCV
pip install -r gui/requirements.txt
pip install -e gui                # optional: kitku-thermal-gui command
```

## Run

Qt Quick GUI (picks the camera automatically, or a recorded clip):

```
python -m kitku_thermal_gui
python -m kitku_thermal_gui --source camera:0
python -m kitku_thermal_gui --source mock:samples/t2s_plus_shutter.npz
```

Minimal OpenCV viewer:

```
python -m kitku_thermal.viewer.desktop
python -m kitku_thermal.viewer.desktop --source samples/t2s_plus_shutter.npz
```

Viewer keys: `q`/`Esc` quit, `c` shutter NUC now, `u` uniform-scene NUC,
`n` NUC on/off, `,`/`.` palette, `s` snapshot (PNG + raw `.npy`),
`d` denoise, `e` detail, `a` plateau AGC vs. percentile stretch,
`z` sharpness preset (soft / normal / sharp), `h` help.

## Processing defaults

- A shutter NUC runs after the first frame, then every 120 s (minimum gap
  60 s) or when persistent column noise appears in still, flat regions.
  Moving warm objects do not trigger it; `auto_nuc_drift` turns the drift
  trigger off.
- Bad pixels are detected from the shutter stack (pixels that never change,
  or strong spatial outliers). If more than 1% would be marked, the mask is
  treated as a failed detection and ignored.
- Sharpness presets `soft`, `normal` (default) and `sharp` set the denoise
  and detail parameters. Changing one of those parameters switches the
  preset to `custom`.
- Banded stripe removal (`residual_stripe`) is off by default and available
  as an opt-in parameter.
- Processing is capped at `max_fps` (default 30, `0` = no cap).

## Temperatures

Readings are approximate. They use a Planck-style model anchored at the
sensor's FPA temperature word. An optional calibration point (a region of
known temperature) adds a constant offset:

```
python -m kitku_thermal.viewer.desktop --cal-point 1 --cal-celsius 21.3 --cal-roi 0.32,0.50,0.28,0.46 --cal-file calibration.json
```

## Tests

```
python -m unittest discover -s tests -v
QT_QPA_PLATFORM=offscreen python gui/scripts/selftest.py   # GUI, no screen needed
```

## License

MIT. Copyright (c) 2026 Michał (Kitku). Written from scratch; no code from
other projects.

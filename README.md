# kitku_thermal

Desktop viewer and processing core for the Xinfrared / InfiRay T2S+ USB
thermal camera. Live view, palettes, V2 non-uniformity correction, denoise, plateau AGC
improved denoise and AGC, and approximate Celsius readings from calibration points.

## Layout

- `kitku_thermal.core` — NumPy only. Frame parsing, NUC, contrast, palettes.
- `kitku_thermal.capture` — Windows Media Foundation capture (OpenCV).
- `kitku_thermal.api` — public `Pipeline` API for a live camera or a recorded clip.
- `kitku_thermal.viewer` — OpenCV desktop window (fallback UI on top of the API).

See [API.md](API.md) for the public interface and [ALGORITHMS.md](ALGORITHMS.md) for the processing description.

## Requirements

- Python 3.10 or later
- `numpy`
- `opencv-python` for capture and the desktop viewer

## Run

From the repository root, with the camera plugged in on Windows:

```
python -m kitku_thermal.viewer.desktop
python -m kitku_thermal.viewer.desktop --source samples/t2s_plus_shutter.npz
```

Keys:

- `q` or `Esc` — quit
- `c` — force a shutter NUC now (falls back to the current frames if the shutter is not confirmed)
- `u` — take the current frames as a uniform-scene reference
- `n` — toggle NUC
- `o` — toggle column-offset correction
- `,` / `.` — previous / next palette
- `s` — snapshot (PNG of the view plus raw `.npy`)
- `d` — toggle temporal and spatial denoise
- `e` — toggle detail enhancement
- `a` — toggle plateau AGC versus percentile stretch
- `z` — cycle sharpness presets: soft (Stage 3), normal (default), sharp
- `h` — show help in the terminal

The viewer runs a shutter NUC automatically at startup so the first live
image is already corrected, and keeps automatic shutter NUC enabled. It
repeats on an interval (default 120 s, `--nuc-interval`) with a 60 s
minimum gap, or when true column FPN persists in still regions. A moving
hand or other scene content does not trigger a shutter NUC. Press `c` to
force a new shutter NUC at any time. The drift trigger can be turned off
with the `auto_nuc_drift` parameter.
After a shutter NUC the viewer shows approximate min/max/centre in °C
from a Planck-style model anchored at the FPA word. If a known-temperature
calibration point is loaded, a constant offset is applied so that point
matches.

The default processing path is a sharper Stage 4 preset: a small-radius
guided filter, temporal blending only on nearly still pixels, a cored
base/detail split, and Lanczos upscaling with a light unsharp pass.
Highlight-safe AGC and residual stripe removal are kept. Press `z` for
soft (the older Stage 3 path), normal, or sharp. `--stage3`, `--stage2`
and `--stage1` select the earlier paths.

A known-temperature point is captured with:

```
python -m kitku_thermal.viewer.desktop --cal-point 1 --cal-celsius 21.3 --cal-roi 0.32,0.50,0.28,0.46 --cal-file calibration.json
```

`--stage1` uses the simpler processing path from the first release.

Options:

```
python -m kitku_thermal.viewer.desktop --help
```

## Tests

```
python -m unittest discover -s tests -v
```

## GUI

The Qt Quick desktop GUI lives in `gui/` (`kitku_thermal_gui` 0.2.0) and talks
only to this package's public API. See `gui/INTEGRATION.md`.

```
python -m kitku_thermal_gui --source samples/t2s_plus_shutter.npz
```

## License

MIT. Copyright (c) 2026 Michał (Kitku).

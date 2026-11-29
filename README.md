# kitku_thermal

Desktop viewer and processing core for the Xinfrared / InfiRay T2S+ USB
thermal camera. Stage 1: live view, palettes, V2 non-uniformity correction,
and snapshots. Temperature in degrees Celsius is not included yet.

## Layout

- `kitku_thermal.core` — NumPy only. Frame parsing, NUC, contrast, palettes.
- `kitku_thermal.capture` — Windows Media Foundation capture (OpenCV).
- `kitku_thermal.viewer` — OpenCV desktop window.

See [ALGORITHMS.md](ALGORITHMS.md) for the processing description.

## Requirements

- Python 3.10 or later
- `numpy`
- `opencv-python` for capture and the desktop viewer

## Run

From the repository root, with the camera plugged in on Windows:

```
python -m kitku_thermal.viewer.desktop
```

Keys:

- `q` or `Esc` — quit
- `c` — calibrate (try a closed-shutter reference, otherwise use the current frames)
- `u` — take the current frames as a uniform-scene reference
- `n` — toggle NUC
- `o` — toggle column-offset correction
- `,` / `.` — previous / next palette
- `s` — snapshot (PNG of the view plus raw `.npy`)
- `h` — show help in the terminal

Options:

```
python -m kitku_thermal.viewer.desktop --help
```

## Tests

```
python -m unittest discover -s tests -v
```

## License

MIT. Copyright (c) 2026 Michał (Kitku).

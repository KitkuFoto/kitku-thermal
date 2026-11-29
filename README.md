# kitku_thermal

Desktop viewer and processing core for the Xinfrared / InfiRay T2S+ USB
thermal camera. Live view, palettes, V2 non-uniformity correction, denoise, plateau AGC
and approximate Celsius readings from shutter metadata.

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
- `c` — force a shutter NUC now (falls back to the current frames if the shutter is not confirmed)
- `u` — take the current frames as a uniform-scene reference
- `n` — toggle NUC
- `o` — toggle column-offset correction
- `,` / `.` — previous / next palette
- `s` — snapshot (PNG of the view plus raw `.npy`)
- `d` — toggle temporal and spatial denoise
- `e` — toggle detail enhancement
- `a` — toggle plateau AGC versus percentile stretch
- `h` — show help in the terminal

The viewer runs a shutter NUC automatically at startup so the first live
image is already corrected, and keeps automatic shutter NUC enabled. It
repeats on an interval (default 30 s, `--nuc-interval`) or when residual
column striping grows. Press `c` to force a new shutter NUC at any time.
Celsius readings, when a shutter count anchor is available, are labelled
approximate until two known-temperature points are provided.

`--stage1` uses the simpler processing path from the first release.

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

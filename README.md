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
- `c` — calibrate (try a closed-shutter reference, otherwise use the current frames)
- `u` — take the current frames as a uniform-scene reference
- `n` — toggle NUC
- `o` — toggle column-offset correction
- `,` / `.` — previous / next palette
- `s` — snapshot (PNG of the view plus raw `.npy`)
- `d` — toggle temporal and spatial denoise
- `e` — toggle detail enhancement
- `a` — toggle plateau AGC versus percentile stretch
- `h` — show help in the terminal

Automatic shutter NUC runs on an interval (default 30 s, `--nuc-interval`)
or when residual column striping grows. Celsius readings, when a metadata
temperature word and a shutter anchor are available, are labelled approximate.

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

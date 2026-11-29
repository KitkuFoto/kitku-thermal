# kitku_thermal public API

Version 0.4.0. This is the processing core used by a GUI (`kitku_thermal_gui` or the bundled OpenCV viewer). Callbacks run on the worker thread; a GUI must marshal them to its own thread. Parameter changes are thread-safe and take effect on the next frame.

## Devices and sources

```python
from kitku_thermal import Pipeline, list_devices, MockSource, param_schema, presets, palettes, save_snapshot

list_devices()  # [{"id", "name", "kind": "camera"|"mock", ...}, ...]
```

`Pipeline(source, cal_file=None)` accepts a source object, a camera index, `"camera:0"`, a path to a `.npz` / `.npy` clip, or `"mock:/path/to/clip.npz"`.

- **Camera** (Windows): Media Foundation (MSMF), packed 196×256 `uint16`. Do not use DirectShow.
- **MockSource(path, loop=True, fps=0)**: replays a recorded clip. `fps=0` means “as fast as the reader pulls”.

Clip format (`.npz`):

| key | meaning |
| --- | --- |
| `frames` | `(N, 196, 256)` `uint16`, 192 image rows + 4 meta rows |
| `shutter_start`, `shutter_end` | optional half-open index range of a closed-shutter stretch |
| `fps` | optional playback hint |

`MockSource.close_shutter()` plays and holds that stretch; `request_raw()` returns to the live loop (skipping the stretch).

A short real clip is in `samples/t2s_plus_shutter.npz`.

## Lifecycle and status

```python
pipe = Pipeline("camera:0", cal_file="calibration.json")
pipe.on_status(lambda event, info: ...)
pipe.start()
pipe.stop()
pipe.nuc()            # shutter NUC on the worker thread
pipe.nuc("uniform")   # uniform-scene reference
```

`start()` opens the source, emits `connected`, runs a shutter NUC, then processes frames. Status events:

| event | info |
| --- | --- |
| `connected` | — |
| `disconnected` | — |
| `nuc_running` | — |
| `nuc_done` | `n_frames`, `method`, `worked` |
| `error` | `msg` |
| `fps` | `fps` |

`on_status` is called as `callback(event, info_dict)` or `callback(event, **info)`.

## Parameters

`param_schema()` returns a list of `{key, label, group, type, min, max, step, default, options}`. Types are `float`, `int`, `bool`, or `enum`. Labels are Polish; keys are English. Groups: Obraz, Temperatura, NUC, Wygładzanie, Szczegóły, Kontrast.

```python
pipe.get_params()                 # full dict
pipe.set_params({"enhance": 0.4, "palette": "ironbow"})
pipe.set_params({"sharpness": "sharp"})  # applies that preset, then any other keys in the same dict
```

Unknown keys raise `ValueError`. Numeric values are clamped to the schema range.

Included processing keys: palette, scale / upscale, denoise (temporal and spatial strengths and method), detail gain, AGC mode / plateau / gamma / headroom / knee, NUC enable / auto interval / minimum interval / drift trigger, residual stripe, emissivity, units `C`/`F`, and the sharpness presets.

`presets()` → `{name: dict}` with at least `soft`, `normal`, and `sharp` (also `stage1`, `stage2`).

`palettes()` → `{name: 256×3 uint8 RGB LUT}`.

Auto NUC defaults: a shutter NUC at start, then a periodic interval of **120 s**, with a **60 s** minimum gap between any two automatic NUCs. A drift trigger can fire after that minimum if true column FPN persists in still, low-gradient regions. A moving or held warm object (a hand) must not trigger it. Set `auto_nuc_drift` to `false` to disable the drift trigger, or lower `nuc_min_interval` if you also want a shorter `nuc_interval`.

## Frames

```python
frame = pipe.latest_frame()   # pull; no queue; None until the first frame
pipe.on_frame(lambda frame: ...)
pipe.temp_at(x, y)            # image coordinates; °C or °F from `units`
pipe.save_snapshot(path, frame=None, raw=True)  # PNG + optional `_raw.npy`
```

`Frame` fields:

| field | contents |
| --- | --- |
| `rgb` | `HxWx3` `uint8` (already scaled) |
| `temp_c` | `192x256` `float32`, always Celsius (NaN if radiometry is not ready) |
| `raw` | full `196x256` `uint16` packed frame |
| `frame_id` | increasing integer |
| `ts` | `time.time()` when the frame was built |
| `stats` | `min_c`, `max_c`, `center_c`, `min_xy`, `max_xy` (column, row in the 256×192 image) |

`latest_frame()` does not consume the frame. Each `Frame` holds its own arrays.

`temp_at(x, y)` uses the 256×192 field. If the coordinates look like they are in the current RGB display space, they are mapped back. The returned value follows `units`.

`save_snapshot(path, frame, raw=True)` writes `path` with a `.png` suffix and, when `raw=True`, `path_raw.npy`. Also available as `Pipeline.save_snapshot`.

## OpenCV viewer

`python -m kitku_thermal.viewer.desktop` uses this API. `--source` may be a camera index or a `.npz` clip. `--direct` keeps the older in-process capture loop as a fallback. `--cal-point` and `--auto` still talk to the camera directly.

## License

MIT. Copyright (c) 2026 Michał (Kitku).

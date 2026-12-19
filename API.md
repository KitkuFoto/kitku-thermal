# kitku_thermal public API

Version 0.4.2. This is the processing core used by a GUI (`kitku_thermal_gui` or the bundled OpenCV viewer). Callbacks run on the worker thread; a GUI must marshal them to its own thread. Parameter changes are thread-safe and take effect on the next frame.

## Devices and sources

```python
from kitku_thermal import Pipeline, list_devices, MockSource, param_schema, presets, preset_keys, palettes, save_snapshot

list_devices()  # [{"id", "name", "kind": "camera"|"mock", ...}, ...]
```

`Pipeline(source, cal_file=None)` accepts a source object, a camera index, `"camera:0"`, a path to a `.npz` / `.npy` clip, or `"mock:/path/to/clip.npz"`.

- **Camera** (Windows): Media Foundation (MSMF), packed 196×256 `uint16`. Do not use DirectShow for capture. `list_devices()` reports friendly names (DirectShow / WMI) and marks a T2S+ when the name or USB VID:PID `04b4:0100` or `3474:6002` matches (`preferred: true`).
- **MockSource(path, loop=True, fps=None)**: replays a recorded clip. The default `fps` is the clip's own `fps` if it is positive, otherwise **25**. Pass `fps=0` to replay as fast as the reader pulls (useful in tests). The pipeline parameter `max_fps` (default 30, `0` = unlimited) caps processing in that case so a fast mock does not spin the CPU.

Clip format (`.npz`):

| key | meaning |
| --- | --- |
| `frames` | `(N, 196, 256)` `uint16`, 192 image rows + 4 meta rows |
| `shutter_start`, `shutter_end` | optional half-open index range of a closed-shutter stretch |
| `fps` | optional playback hint |

`MockSource.close_shutter()` plays and holds that stretch; `request_raw()` returns to the live loop (skipping the stretch).

A short real clip is in `samples/t2s_plus_shutter.npz`. Mock device ids use the absolute path (`mock:/abs/path.npz`) so two clips never collide.

## Lifecycle and status

```python
pipe = Pipeline("camera:0", cal_file="calibration.json")
pipe.on_status(lambda event, info: ...)
pipe.start()   # returns immediately; `connected` or `error` arrive on the callback
pipe.stop()    # targets < 1 s, even if a shutter NUC is in progress
pipe.nuc()            # shutter NUC on the worker thread
pipe.nuc("uniform")   # uniform-scene reference
```

`start()` opens the source on the worker thread and emits `connected`. The first processed frame is published as soon as it is ready (on a mock clip this is typically well under 0.5 s). A shutter NUC then runs in the background (`nuc_running` / `nuc_done`) and later frames use the new reference.

Status events:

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

Enum items also have `option_labels`, a `{value: display label}` map. Dependent controls have `enabled_if: {"key": <other key>, "value": <value that enables this item>}`.

```python
pipe.get_params()                 # full dict
pipe.set_params({"enhance": 0.4, "palette": "ironbow"})
pipe.set_params({"sharpness": "sharp"})  # applies only that preset's keys
```

Unknown keys raise `ValueError`. Numeric values are clamped to the schema range.

`presets()` → `{name: dict}` for `soft`, `normal`, and `sharp`. Each dict contains only that preset's own keys (denoise, detail, AGC, upscaling, …), not palette, scale, or NUC/units. `preset_keys()` lists those keys. `set_params({"sharpness": "sharp"})` applies just those keys. If the user then changes one of them, `get_params()["sharpness"]` becomes `"custom"`. `"custom"` is also a valid `sharpness` enum value.

Auto NUC defaults: a shutter NUC after the first frame, then a periodic interval of **120 s**, with a **60 s** minimum gap between any two automatic NUCs. A drift trigger can fire after that minimum if true column FPN persists in still, low-gradient regions. Set `auto_nuc_drift` to `false` to disable it.

## Frames

```python
frame = pipe.latest_frame()   # pull; no queue; None until the first frame
pipe.on_frame(lambda frame: ...)
pipe.temp_at(x, y, space="sensor")  # or space="rgb"
pipe.lut_temp(index)              # palette index 0–255 → temperature (current AGC)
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
| `stats` | see below |

`stats`:

- `min_c`, `max_c`, `center_c` — always Celsius
- `min`, `max`, `center` — same readings in the selected `units`
- `mid_c`, `mid` — temperature at palette index 128 (current AGC), Celsius and selected `units`
- `unit` — `"C"` or `"F"`
- `min_xy`, `max_xy` — (column, row) in the 256×192 image
- `min_counts`, `max_counts`, `center_counts`, `approximate_temp`

`latest_frame()` does not consume the frame. Each `Frame` holds its own arrays.

`temp_at(x, y, space="sensor")` uses the 256×192 field. With `space="rgb"`, `(x, y)` are coordinates in the current `frame.rgb` image and are mapped back to the sensor. `lut_temp(index)` maps a palette / AGC index (`0` = cold end, `255` = hot) to the same unit; useful for a colour legend. Both return `None` when the value is unavailable.

`save_snapshot(path, frame, raw=True)` writes `path` with a `.png` suffix and, when `raw=True`, `path_raw.npy`. Also available as `Pipeline.save_snapshot`. Writing a PNG requires **opencv-python** (the `desktop` or `snapshots` extra) or **Pillow**. If neither is installed, the call raises `RuntimeError` with install instructions.

## OpenCV viewer

`python -m kitku_thermal.viewer.desktop` uses this API. `--source` may be a camera index or a `.npz` clip. `--direct` keeps the older in-process capture loop as a fallback. `--cal-point` and `--auto` still talk to the camera directly.

## License

MIT. Copyright (c) 2026 Michał (Kitku).

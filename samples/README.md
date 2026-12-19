# Sample clips

`t2s_plus_shutter.npz` is a short packed T2S+ recording for `MockSource`.

- `frames`: 32 frames of shape `(196, 256)` `uint16` (192 image rows plus 4 meta rows)
- `shutter_start` / `shutter_end`: `8`, `24` — closed-shutter stretch
- `fps`: `0` (replay as fast as the reader allows)

It was assembled from a calibration capture (a live stack and a
closed-shutter stack). The shutter stack was stored as 192×256 image rows
only; meta rows in the shutter segment were copied from a live frame of
the same session.

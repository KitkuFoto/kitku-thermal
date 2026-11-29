# Sample clips

`t2s_plus_shutter.npz` is a short packed T2S+ recording for `MockSource`.

- `frames`: 32 frames of shape `(196, 256)` `uint16` (192 image rows plus 4 meta rows)
- `shutter_start` / `shutter_end`: `8`, `24` — closed-shutter stretch
- `fps`: `0` (replay as fast as the reader allows)

It was assembled on 2026-11-29 from the Stage 3 capture on the camera PC
(`cal_live_full.npy` and `cal_shutter_counts.npy`) because a fresh live
recording was not possible after the PC was shut down. The shutter stack
was stored as 192×256 image rows only; meta rows in the shutter segment
were copied from a live frame of the same session.


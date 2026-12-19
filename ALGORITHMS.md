# Algorithms

Language-neutral description of the processing pipeline for the
Xinfrared / InfiRay T2S+ (and related Xtherm) USB camera.

## Camera frame

The device is a USB Video Class camera. After requesting raw delivery, each
frame is 256 columns by 196 rows of little-endian 16-bit words. The wire
format is often advertised as YUY2, but the bytes are not luma/chroma pairs:
they are unsigned integers packed in the same 2 bytes per pixel.

```
word[row][col]    row in 0..195, col in 0..255
```

- Rows 0..191 are sensor counts (the image). On hardware revision V2 these
  are uncorrected 14-bit counts sitting in a 16-bit container, with strong
  column/pixel fixed-pattern noise.
- Rows 192..195 are metadata. They are not part of the picture.

Identity strings sit in metadata row 194. That row, viewed as a little-endian
byte stream, contains printable ASCII fields separated by zero bytes. On the
unit used for development the first field is the serial number and a later
field is the model name (for example `T2S+_A2`).

Row 193 also contains IEEE-754 single-precision values packed as little-endian
32-bit words (low 16-bit word first). On the development unit these include a
short run of factory constants, then environment defaults of 25 C, relative
humidity 0.45 and emissivity 0.98. Those defaults are user/environment
parameters, not a live measurement of the focal plane. Which integer words
track shutter or FPA temperature is established at run time by watching them
during a closed-shutter cycle (see Radiometry).

## Non-uniformity correction (V2)

V2 units do not remove fixed-pattern noise in the camera.

### Per-pixel offset map

A stack of frames is taken while every pixel should be looking at the same
thing (a closed shutter, or a user-provided uniform scene). The mean map `R`
and its mean level `L = mean(R)` define a per-pixel offset:

```
O = R - L
I' = I - O
```

`L` is kept as the shutter-plate count, used later for the temperature
anchor. Several frames are averaged so that temporal noise is not frozen
into the map.

### Bad or dead pixels

From the same shutter stack, a pixel is marked bad if:

- it is stuck: its reading repeats between consecutive shutter frames in
  at least 90% of the steps (stacks of 8 frames or more), or
- its mean is a strong spatial outlier versus the 3x3 median of its
  neighbours (more than 8 robust MAD spreads).

If more than 1% of the sensor would be marked, detection is treated as
failed and the mask is ignored.

Each bad pixel in a corrected frame is replaced by the median of its valid
3x3 neighbours.

### Residual column-offset

A full subtraction of each column mean also dims a real vertical object
(a radiator, a doorway). The simplest option still does that:

```
for each column c:
    I''[row, c] = I'[row, c] - (mean(I'[:, c]) - mean(I'))
```

The optional `residual_stripe` filter (off by default, since the shutter
NUC already removes per-pixel offsets) splits the image into a few row
bands and, in
each band, subtracts only the high-pass part of the column means: the
column-mean curve is smoothed with a short Gaussian, and only
`mean - smooth(mean)` is removed. Large-scale horizontal structure stays;
narrow fixed-pattern stripes are reduced. Because it works in bands, a
warm object can show small steps at the band edges, which is why it is
opt-in.

The shutter stack used to build the offset map is averaged over about
32 frames held for around 1.8 s, so temporal noise is less likely to
freeze into the map.

### Periodic and drift-triggered recals

A new shutter map is taken when either:

- a configurable interval has elapsed (default 120 s, with a 60 s minimum
  gap so the live view is not interrupted constantly), or
- a drift trigger is enabled and a robust high-frequency column-FPN score
  stays above threshold for several still frames. The score is measured on
  the NUC-corrected image before column-mean cleanup, in low-gradient
  regions only, after a wide blur has removed scene structure. Motion
  (a high mean absolute frame difference) resets the persistence counter.
  A warm hand, a radiator, or other scene content must not trip this
  trigger. The drift check can be turned off.

In the desktop viewer this is automatic. The shutter is closed with the UVC
zoom command 0x8000, frames are collected, then 0x8004 is sent so the
shutter can open again.

## Temporal and spatial denoise

After NUC, two optional filters run on the count image.

### Motion-adaptive temporal filter

A recursive blend between the previous output `Y` and the current frame `X`:

```
d = |X - Y|
s = exp( -d^2 / (2 sigma^2) )
w = w_max - (w_max - w_min) * s
Y' = (1 - w) * Y + w * X
```

When a pixel is almost unchanged, `w` is small and the history is trusted.
When it jumps (motion or a real thermal change), `w` moves toward `w_max`
so the new value is kept.

When the scene is almost still, the default path uses a smaller `w_min`
(around 0.05) so static grain is averaged more strongly, while a jump still
moves `w` toward `w_max`.

### Edge-preserving spatial filter

The default path uses a guided filter: a local linear model `a * I + b` is
fitted in a box window of the image (which is also the guide), with a
regularisation `eps` so that flat, noisy regions are averaged and sharp
thermal edges keep their slope. A non-local-means variant (patch distances
from a box filter on each shift inside a small search window) is also
available. The earlier path used a small-radius bilateral filter:
neighbours weighted by spatial distance and by how close their value is to
the centre pixel.

## Display contrast (AGC)

A light percentile window (default 0.5 to 99.9) rejects a few outliers.
The upper tail is compressed with a soft knee rather than clipped to the
hottest display value, so a compact hot object is not blown to white.
Inside that window a plateau histogram equalisation is used: the histogram
is built (512 bins by default), each bin is clipped to `plateau * N` counts
(a tighter plateau than the earlier path, so a large wall cannot steal the
curve), leftover counts are spread evenly, and the cumulative distribution
is mapped into 8-bit gray with a small headroom at both ends and a gamma
slightly below 1 to lift midtones.

Detail enhancement, when enabled, is an unsharp mask applied to the already
denoised image, with soft coring so coefficients smaller than a count
threshold (grain) are not boosted.

The float image is then enlarged (bicubic, typically 4x) and only after
that is the tone curve and the colour palette applied, so the palette is
sampled at display resolution rather than stretched from 256 x 192.

A simple 1st/99th percentile stretch remains available.

## Detail enhancement

An unsharp term is added on the count image before AGC:

```
I_s = I + a * (I - blur(I))
```

`a = 0` disables it. The blur is a small Gaussian.

## Smooth upscaling

For display, the 8-bit gray image is enlarged with bicubic (Catmull-Rom)
interpolation, then the colour palette is applied. Nearest-neighbour
enlargement remains as an option.

## Palettes

`G` is used as an index into a 256-entry look-up table of RGB triples. The
tables are generated from a short list of control colours with linear
interpolation in RGB between neighbouring stops:

- ironbow: black, dark purple, blue-violet, magenta, red, orange, yellow, white
- rainbow: blue, cyan, green, yellow, orange, red
- gray / white-hot: `R = G = B = index`
- black-hot: the gray table reversed

## Radiometry (approximate Celsius)

Numeric constants, the temperature-register decode, command values and the
idea of a Planck-style count-to-°C table are taken from public T2S+
write-ups (Dmytro, dmytroengineering.com / ddl.red, and the logged
`EAthermometryT4Line` / `WriteTable` facts they quote). The code that
applies them here is original.

The metadata word at offset 257 (row 193, column 1) is the core / FPA
temperature register. It decodes as:

```
if word < 2049:
    x, s = word, 0.625
else:
    x, s = (0xFFF - word), -0.625
T = (x * s + 2731.5) / 10 - 273.15
```

The published example `shutTemper = 451` yields 28.1875 C, matching the
camera log `floatShutTemper: 28.19`. On V2 the dedicated shutter register
is described as unreliable, so the closed-shutter count level `I_ref` is
anchored at this FPA temperature `T_ref` (the FPA word can run a little
hot; that is a known caveat of the same write-ups).

Factory floats in row 193 include `a`, `b`, `ka`, `kb`, `kc` plus
environment defaults (25 C, humidity 0.45, emissivity 0.98, distance 1 m).
Those feed a standard thermal-camera Planck inversion, not a vendor binary:

```
W(T) = R / (exp(B / T_K) - F)
T_K  = B / ln(R / W + F)
```

`B = c2 / 10 µm` (c2 is the second radiation constant), `F = 1`, and `R`
is chosen so `W(T_ref) = I_ref`. A simple measurement equation then
applies emissivity and a compact atmospheric transmission built from
`ka`, `kb`, `kc`, humidity and distance (about 0.995 at the usual 1 m
defaults). The on-screen minimum, maximum and centre are labelled
"approx C".

Against calibration point 1 (radiator supply pipe at 21.3 C, NUC-corrected
mean 5592.94 counts, shutter level 6143.26 counts, FPA word 478 = 29.875 C)
the physical model reads about 24.0 C, a +2.7 C bias. When that known
point is loaded it is applied as a constant offset so the same region
reads 21.3 C. A second, distinctly hotter scene point is still useful to
check the slope.

## Centre, min and max

The on-screen minimum, maximum and centre readings are taken from the array
currently being viewed (raw counts if NUC is off, corrected values if NUC is
on). The centre is the sample at row 96, column 128 of the 192 x 256 image.
When the radiometric model is ready, the same three samples are also shown
in approximate Celsius.

## Shutter and other camera commands

Commands are sent on the UVC "Zoom, Absolute" control:

| Value    | Intended meaning              |
|----------|-------------------------------|
| 0x8000   | Close the shutter             |
| 0x8004   | Request packed 16-bit raw     |
| 0x8020   | Temperature range -20..120 C  |
| 0x8021   | Temperature range 120..450 C  |
| 0x80FF   | Commit radiometric parameters |

On Windows, raw frames are read with the Media Foundation backend and RGB
conversion disabled. DirectShow typically converts the packed words to an
8-bit BGR image and destroys the 16-bit counts. Command success is judged
from the image, not from the zoom read-back (which may stay at 0).

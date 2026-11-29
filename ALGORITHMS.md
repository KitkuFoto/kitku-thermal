# Algorithms

Language-neutral description of the Stage 1 processing pipeline for the
Xinfrared / InfiRay T2S+ (and related Xtherm) USB camera. Radiometric
conversion to degrees Celsius is out of scope here.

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

## Display contrast

Let `I` be the 192 x 256 array of values to display (raw counts, or counts
after NUC). Compute two percentiles:

```
lo = percentile(I, p_low)
hi = percentile(I, p_high)
```

Typical values are `p_low = 1` and `p_high = 99`. If `hi <= lo`, set
`hi = lo + 1`. Each pixel is then scaled to 8-bit gray:

```
G = clamp((I - lo) / (hi - lo), 0, 1) * 255
```

Percentile clipping ignores a few outliers so a single hot or dead pixel does
not flatten the contrast of the rest of the scene.

## Palettes

`G` is used as an index into a 256-entry look-up table of RGB triples. The
tables are generated from a short list of control colours with linear
interpolation in RGB between neighbouring stops:

- ironbow: black, dark purple, blue-violet, magenta, red, orange, yellow, white
- rainbow: blue, cyan, green, yellow, orange, red
- gray / white-hot: `R = G = B = index`
- black-hot: the gray table reversed

## Non-uniformity correction (V2)

V2 units do not remove fixed-pattern noise in the camera. Two independent
steps are used; either may be enabled on its own.

### Flat-field from a reference

A reference frame `R` is an average of several frames taken while every pixel
should be looking at the same thing (a closed shutter, or a user-provided
uniform scene). The correction preserves the mean level of the reference:

```
I' = I - (R - mean(R))
```

This subtracts per-pixel offset while leaving a roughly scene-valued baseline.
If no reference is available, this step is skipped.

### Column-offset (stripe) removal

After, or instead of, the flat-field, residual vertical stripes are reduced by
removing each column's mean relative to the image mean:

```
for each column c:
    I''[row, c] = I'[row, c] - (mean(I'[:, c]) - mean(I'))
```

This assumes that, over a full 192-pixel column, most of the column-mean
difference is fixed-pattern rather than scene structure. A strong vertical
feature in the scene can be slightly attenuated.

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
8-bit BGR image and destroys the 16-bit counts. Whether a given zoom value
actually reaches the camera, and whether 0x8000 produces a mechanical click,
is recorded at runtime from the command log and from whether the image
becomes uniform while the shutter command is asserted. After collecting a
shutter reference, 0x8000 is no longer sent and 0x8004 is sent once so the
shutter can open again.

## Centre, min and max

The on-screen minimum, maximum and centre readings are taken from the array
currently being viewed (raw counts if NUC is off, corrected values if NUC is
on). The centre is the sample at row 96, column 128 of the 192 x 256 image.

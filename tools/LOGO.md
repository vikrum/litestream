# Full-screen screensaver

The 160×128 player shows `timemachine/clip.bin` after 30 seconds of uninterrupted playback
without control input. Larger displays skip the clip. A missing or invalid file disables
the screensaver until restart. Playback uses MicroPython's native framebuf module.

To build a clip from a GIF, reduce it to 16 colors with ffmpeg and encode it. Run this from the
repository root.

```sh
ffmpeg -i screensaver/stealie-parade.gif -vf "split[a][b];[a]palettegen=max_colors=16:reserve_transparent=0[p];[b][p]paletteuse=dither=none" /tmp/clip.gif
uv run tools/make_clip.py /tmp/clip.gif
```

The colors come out slightly different from the current clip, which was made from
`screensaver/stealie-16-colors.gif`. That file is in the git history, at commit `f153730`.

Use 160×128 frames of equal duration with at most 16 distinct RGB565 colors across the
animation. Only the binary goes into the device update. The current 100 frames take
1,024,040 bytes on disk. The LSC2 header contains the magic, frame count and frame
duration in milliseconds (two little-endian uint16 values), followed by 16 big-endian
RGB565 palette entries. Each frame packs two pixels per byte, left pixel first in the
high nibble. Playback reuses a 10 KiB index buffer and a 40 KiB display buffer. The
player can seek directly to any frame when the audio buffer runs low.

To restore the old bouncing logo, set `USE_BOUNCING_LOGO` in `timemachine/screensaver.py`
to `True` and replace both occurrences of `clip.bin` with `logo.bin` in
`timemachine/package.json`. The two modes are mutually exclusive.

# Legacy bouncing logo: screen and image sizes

In legacy mode, after 30 seconds of playing with no input, `timemachine/screensaver.py` bounces the image in
`timemachine/logo.bin` around the screen. Any button or knob brings the normal display back.

## Screen

| Screen | Pixels (width x height) | Area the logo uses |
|---|---|---|
| Small, 1.8" (this unit) | 160x128 | 160x128 |
| Larger | 320x240 | 320x222; the Month/Day/Year labels take the bottom 18 rows |

To tell them apart: only the larger screen has the words Month, Day and Year on yellow tabs
along the bottom. The sizes are set in `timemachine/board.py`.

## Logo

The current logo is 64x64, including a 2-pixel black border, so the artwork is 60x60. The border
erases the edge of the previous frame as the logo moves.

Travel is the screen size minus the logo size. On the 160x128 screen:

| Logo | Sideways travel | Vertical travel |
|---|---|---|
| 56x56 | 104 | 72 |
| **64x64** | 96 | 64 |
| 80x80 | 80 | 48 |
| 96x96 | 64 | 32 |

Tips for the artwork:

- Use bold shapes. Thin lines and small text blur at this size.
- Use a transparent or black background. Transparency becomes black, like the screen.
- Draw it larger and crop it tight; the script scales it down.

## Changing it

```sh
uv run tools/make_logo.py path/to/logo.png --size 64
```

`--size` is the longest side, from 16 to 128 (default 96). PNG, JPG and animated GIF work. GIFs
are cut to at most 16 frames. With no image, the script makes a spinning record.

The logo moves 1 pixel per frame. For a still image, the speed is `frame_ms` in
`tools/make_logo.py` (81 ms, roughly 11 to 12 pixels a second); lower is faster. Rebuild
`logo.bin` after changing it. An animated GIF moves at its own frame rate, 80 ms per frame at the
fastest.

To install it, bump `.VERSION`, commit, run `git push fork main`, then choose
Config Menu > Update Code on the Micro and press Select when it asks.

# /// script
# requires-python = ">=3.9"
# dependencies = ["pillow"]
# ///
"""Make timemachine/logo.bin, the animation shown while music plays untouched.

    uv run tools/make_logo.py my_logo.gif     # animated GIF, or a still PNG/JPG
    uv run tools/make_logo.py                 # the default spinning record

File format: width, height, frame count, ms per frame (little-endian uint16), then the
frames as big-endian RGB565, which is what the display takes.
"""
import argparse
import colorsys
import struct
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

OUT = Path(__file__).resolve().parent.parent / "timemachine/logo.bin"
BORDER = 2  # Black edge that erases the previous frame as the logo moves.
MAX_FRAMES = 16  # At 96x96 this is 288 KB of the device's memory.
MIN_FRAME_MS = 80  # Leave time for audio decoding.


def default_frames(n=16, px=384):
    frames = []
    for i in range(n):
        im = Image.new("RGB", (px, px))
        d = ImageDraw.Draw(im)

        def disc(r, color, outline=None):
            box = (px / 2 - r, px / 2 - r, px / 2 + r, px / 2 + r)
            d.ellipse(box, fill=color, outline=outline, width=3)

        def hue(offset):
            return tuple(int(255 * c) for c in colorsys.hsv_to_rgb((i / n + offset) % 1, 0.85, 1))

        disc(190, hue(0))
        disc(174, (22, 22, 26))
        # Two opposite highlights. Half a turn over the loop brings them back to the start.
        for side in (0, 180):
            for spread, gray in ((22, 48), (13, 80), (5, 125)):
                mid = side + 180 * i / n
                d.pieslice((18, 18, px - 18, px - 18), mid - spread, mid + spread, fill=(gray, gray, gray + 8))
        for r in range(100, 170, 14):
            d.ellipse((px / 2 - r, px / 2 - r, px / 2 + r, px / 2 + r), outline=(8, 8, 10), width=3)
        disc(90, hue(0.5))
        bolt = [(18, -80), (-44, 12), (-6, 12), (-20, 80), (44, -18), (6, -18)]
        d.polygon([(px / 2 + x, px / 2 + y) for x, y in bolt], fill=(255, 255, 255))
        frames.append(im)
    return frames, 100


def load_frames(path):
    im = Image.open(path)
    frames, total_ms = [], 0
    for i in range(getattr(im, "n_frames", 1)):
        im.seek(i)
        rgba = im.convert("RGBA")
        frames.append(Image.alpha_composite(Image.new("RGBA", rgba.size, "black"), rgba).convert("RGB"))
        total_ms += im.info.get("duration", 0) or 100
    n = min(len(frames), MAX_FRAMES, max(1, int(total_ms // MIN_FRAME_MS)))
    return [frames[i * len(frames) // n] for i in range(n)], max(MIN_FRAME_MS, round(total_ms / n))


def rgb565(im):
    raw = im.tobytes()
    return b"".join(
        struct.pack(">H", (raw[i] & 0xF8) << 8 | (raw[i + 1] & 0xFC) << 3 | raw[i + 2] >> 3) for i in range(0, len(raw), 3)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image", nargs="?")
    parser.add_argument("--size", type=int, default=96, help="longest side in pixels (default 96, at most 128)")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not 16 <= args.size <= 128:
        parser.error("--size must be from 16 to 128")

    frames, frame_ms = load_frames(args.image) if args.image else default_frames()
    # A still image still drifts, so it needs a frame rate too.
    if len(frames) == 1:
        frame_ms = 81  # The logo moves 1 pixel per frame: about 11.5 pixels a second with loop delays.
    inner = args.size - 2 * BORDER
    frames = [ImageOps.expand(ImageOps.contain(f, (inner, inner), Image.LANCZOS), BORDER, "black") for f in frames]
    w, h = frames[0].size
    args.out.write_bytes(struct.pack("<HHHH", w, h, len(frames), frame_ms) + b"".join(map(rgb565, frames)))
    print(f"{args.out}: {w}x{h}, {len(frames)} frames, {frame_ms} ms each, {args.out.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()

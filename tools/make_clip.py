# /// script
# requires-python = ">=3.9"
# dependencies = ["pillow"]
# ///
"""Encode a 160x128 GIF as independent zlib frames with a shared RGB565 palette."""

import argparse
from pathlib import Path
import struct
import zlib

from PIL import Image, ImageSequence


def encode(source, output):
    palette = {}
    frames = []
    durations = set()
    with Image.open(source) as gif:
        if gif.size != (160, 128):
            raise ValueError("Expected a 160x128 GIF")
        for frame in ImageSequence.Iterator(gif):
            durations.add(frame.info.get("duration", 0))
            indices = bytearray()
            rgb = frame.convert("RGB").tobytes()
            for r, g, b in struct.iter_unpack("BBB", rgb):
                color = (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)
                index = palette.setdefault(color, len(palette))
                if index >= 256:
                    raise ValueError("Use a GIF with at most 256 colors across all frames")
                indices.append(index)
            compressor = zlib.compressobj(9, wbits=12)
            frames.append(compressor.compress(indices) + compressor.flush())

    if len(durations) != 1 or not 50 <= min(durations) <= 1000:
        raise ValueError("Use a constant frame duration of 50 to 1000 ms")
    # Header, 256 big-endian display colors, compressed frame lengths, then payloads.
    header = struct.pack("<4sHH", b"LSC1", len(frames), durations.pop())
    colors = b"".join(struct.pack(">H", value) for value in palette).ljust(512, b"\0")
    lengths = b"".join(struct.pack("<H", len(frame)) for frame in frames)
    output.write_bytes(header + colors + lengths + b"".join(frames))
    print(f"{output}: {len(frames)} frames, {len(palette)} colors, {output.stat().st_size} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gif", type=Path)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "timemachine/clip.bin")
    args = parser.parse_args()
    encode(args.gif, args.out)

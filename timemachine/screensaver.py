"""
litestream
Copyright (C) 2023  spertilo.net

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.
"""

import struct
import time

import board as tm

IDLE_MS = 30_000  # Longer than the 20 seconds after which livemusic resets the knobs.
MIN_AUDIO_LEVEL = 0.25  # Below this, skip drawing and leave the time to the audio.
USE_BOUNCING_LOGO = False  # Legacy mode also requires packaging logo.bin instead of clip.bin.
CLIP_PATH = __file__.rsplit("/", 1)[0] + "/clip.bin" if "/" in __file__ else "clip.bin"
LOGO_PATH = __file__.rsplit("/", 1)[0] + "/logo.bin" if "/" in __file__ else "logo.bin"


def read_inputs():
    """All the buttons and knobs, packed into one int so that polling allocates no memory."""
    bits = tm.y.value()
    bits = (bits << 4) | tm.m.value()
    bits = (bits << 5) | tm.d.value()
    bits = (bits << 1) | tm.pPower.value()
    bits = (bits << 1) | tm.pSelect.value()
    bits = (bits << 1) | tm.pPlayPause.value()
    bits = (bits << 1) | tm.pStop.value()
    bits = (bits << 1) | tm.pRewind.value()
    bits = (bits << 1) | tm.pFFwd.value()
    bits = (bits << 1) | tm.pYSw.value()
    bits = (bits << 1) | tm.pMSw.value()
    bits = (bits << 1) | tm.pDSw.value()
    return bits


class BouncingLogo:
    def __init__(self, path=LOGO_PATH):
        self.active = False
        self.frames = []
        self.inputs = None
        self.last_input = self.last_frame = time.ticks_ms()
        self.i_frame = 0
        self.x = self.y = 0
        self.dx = self.dy = 1
        try:
            with open(path, "rb") as f:
                self.width, self.height, n_frames, self.frame_ms = struct.unpack("<HHHH", f.read(8))
                data = memoryview(f.read())
            size = self.width * self.height * 2
            if len(data) != size * n_frames:
                raise ValueError("wrong file size")
            if self.width > tm.SCREEN_WIDTH or self.height > tm.SCREEN_HEIGHT:
                raise ValueError("logo is larger than the screen")
            self.frames = [data[i * size : (i + 1) * size] for i in range(n_frames)]
        except Exception as e:  # The player must work without a logo.
            print(f"No screensaver. {path}: {e}")

    def touch(self):
        """Restart the idle countdown."""
        self.last_input = time.ticks_ms()

    def update(self, player):
        """Call often. Returns True when the logo was just dismissed, and the screen needs redrawing."""
        if not self.frames:
            return False
        now = time.ticks_ms()
        inputs = read_inputs()
        if inputs != self.inputs or not (player.is_playing() and tm.power() and tm.screen_state()):
            self.inputs = inputs
            self.last_input = now
            was_active = self.active
            self.active = False
            return was_active

        if not self.active:
            if time.ticks_diff(now, self.last_input) < IDLE_MS:
                return False
            self.active = True
            tm.clear_screen()
            self.x = (tm.SCREEN_WIDTH - self.width) // 2
            self.y = (tm.SCREEN_HEIGHT - self.height) // 2
        elif time.ticks_diff(now, self.last_frame) < self.frame_ms:
            return False

        if player.OutBuffer.buffer_level() >= MIN_AUDIO_LEVEL:
            self.last_frame = now
            self.draw()
        return False

    def draw(self):
        # The logo has a black border, so each frame erases the edge of the one before it.
        if not 0 <= self.x + self.dx <= tm.SCREEN_WIDTH - self.width:
            self.dx = -self.dx
        if not 0 <= self.y + self.dy <= tm.SCREEN_HEIGHT - self.height:
            self.dy = -self.dy
        self.x = min(max(self.x + self.dx, 0), tm.SCREEN_WIDTH - self.width)
        self.y = min(max(self.y + self.dy, 0), tm.SCREEN_HEIGHT - self.height)
        tm.init_screen()
        tm.tft.blit_buffer(self.frames[self.i_frame], self.x, self.y, self.width, self.height)
        self.i_frame = (self.i_frame + 1) % len(self.frames)


class Clip:
    """Stream tools/make_clip.py frames only while the player is idle."""

    def __init__(self, path=CLIP_PATH):
        self.path = path
        self.active = False
        self.inputs = None
        self.file = None
        self.enabled = tm.SCREEN_WIDTH == 160 and tm.SCREEN_HEIGHT == 128
        self.touch()

    def touch(self):
        self.last_input = time.ticks_ms()

    def start(self):
        import framebuf

        self.file = f = open(self.path, "rb")
        magic, count, self.frame_ms = struct.unpack("<4sHH", f.read(8))
        if magic != b"LSC1" or not 1 <= count <= 1000 or not 50 <= self.frame_ms <= 1000:
            raise ValueError("invalid clip header")
        colors = bytearray(f.read(512))
        self.palette = framebuf.FrameBuffer(colors, 256, 1, framebuf.RGB565)
        self.offsets = [520 + count * 2]
        for _ in range(count):
            size = struct.unpack("<H", f.read(2))[0]
            if not 0 < size <= 21000:
                raise ValueError("invalid frame length")
            self.offsets.append(self.offsets[-1] + size)
        f.seek(0, 2)
        if f.tell() != self.offsets[-1]:
            raise ValueError("wrong clip size")
        # One extra byte lets inflate reach the checksum and detects oversized frames.
        self.indices = bytearray(160 * 128 + 1)
        self.pixels = bytearray(160 * 128 * 2)
        self.source = framebuf.FrameBuffer(self.indices, 160, 128, framebuf.GS8)
        self.display = framebuf.FrameBuffer(self.pixels, 160, 128, framebuf.RGB565)
        self.period = count * self.frame_ms
        self.epoch = time.ticks_ms()
        self.i_frame = -1
        self.active = True

    def stop(self):
        if self.file is not None:
            self.file.close()
            self.file = None
        self.palette = self.source = self.display = None
        self.indices = self.pixels = self.offsets = None
        self.active = False

    def draw(self, i):
        import deflate
        import io

        start = self.offsets[i]
        self.file.seek(start)
        # Buffer compressed bytes so inflate doesn't read flash one byte at a time.
        data = self.file.read(self.offsets[i + 1] - start)
        with deflate.DeflateIO(io.BytesIO(data), deflate.ZLIB, 12) as decoder:
            if decoder.readinto(self.indices) != 160 * 128:
                raise ValueError("bad frame")
        # Native palette expansion preserves the byte order required by blit_buffer.
        self.display.blit(self.source, 0, 0, -1, self.palette)
        tm.init_screen()
        tm.tft.blit_buffer(self.pixels, 0, 0, 160, 128)
        self.i_frame = i

    def update(self, player):
        if not self.enabled:
            return False
        now = time.ticks_ms()
        inputs = read_inputs()
        if inputs != self.inputs or not (player.is_playing() and tm.power() and tm.screen_state()):
            self.inputs = inputs
            self.last_input = now
            if self.active:
                self.stop()
                return True
            return False

        try:
            if not self.active:
                if time.ticks_diff(now, self.last_input) < IDLE_MS or player.OutBuffer.buffer_level() < MIN_AUDIO_LEVEL:
                    return False
                self.start()
                now = self.epoch
            # Skip missed frames instead of slowing the animation or catching up in bursts.
            elapsed = time.ticks_diff(now, self.epoch)
            if elapsed >= self.period:
                elapsed %= self.period
                self.epoch = time.ticks_add(now, -elapsed)
            i = elapsed // self.frame_ms
            if i != self.i_frame and player.OutBuffer.buffer_level() >= MIN_AUDIO_LEVEL:
                self.draw(i)
        except Exception as e:
            self.enabled = False
            self.stop()
            print(f"Clip disabled. {self.path}: {e}")
            return True
        return False


Screensaver = BouncingLogo if USE_BOUNCING_LOGO else Clip

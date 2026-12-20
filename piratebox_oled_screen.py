#!/usr/bin/env python3
"""From a picture to the glass of a 128x64 OLED: only what changed, in small
pieces (docs/OLED-FLAIR.md, section 7).

Measured on I2C bus 1 of this Pi 3B+ (2026-12-20): 98 kbit/s in pieces of up to
128 bytes, 62 kbit/s in one piece of 1024. The battery monitor and the clock
share this bus; between two pieces they get their turn.

Knows no sizes of glass and no start-up sequence: SSD1306 and SSD1309 have the
same memory and the same two addressing commands. Opening the display stays with
luma.oled. Drawing (piratebox_oled_art.py) knows nothing of this file.
"""
import time

from PIL import Image

COLUMNS, PAGES = 0x21, 0x22         # "address window" commands of SSD1306 and SSD1309
PIECE = 128
JOIN = 9                            # unchanged columns that cost less to send than a new window
WHOLE_S = 60.0                      # everything again now and then: heals a disturbed byte
MIRROR = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


def pack(img):
    """A 1-bit picture -> the controller's memory: rows of eight dots, lowest bit on top."""
    raw = img.transpose(Image.Transpose.TRANSPOSE).tobytes().translate(MIRROR)
    pages = img.size[1] // 8
    return b"".join(raw[p::pages] for p in range(pages))


def runs(old, new, width=128):
    """What differs -> [(page, first column, bytes)]"""
    out = []
    for at in range(0, len(new), width):
        a, b = old[at:at + width], new[at:at + width]
        if a == b:
            continue
        first = last = None
        for x in range(width):
            if a[x] != b[x]:
                if first is None:
                    first = x
                elif x - last > JOIN:
                    out.append((at // width, first, b[first:last + 1]))
                    first = x
                last = x
        out.append((at // width, first, b[first:last + 1]))
    return [(p, x + i, part[i:i + PIECE]) for p, x, part in out for i in range(0, len(part), PIECE)]


class Glass:
    """One display. `device` is luma's; anything without its I2C inside is
    written the ordinary way (then every picture costs a whole one)."""

    def __init__(self, device, clock=time.monotonic):
        self.device, self.clock = device, clock
        self.width = device.size[0]
        self.left = getattr(device, "_colstart", 0)
        self.seen, self.whole_at = None, -1e9
        self.bytes = self.pictures = 0
        self.seconds = 0.0
        port = getattr(device, "_serial_interface", None)
        self.port = port if getattr(port, "_managed", False) and callable(getattr(port, "_i2c_msg_write", None)) else None

    def forget(self):
        """Somebody else drew, or the display was away."""
        self.seen = None

    def _send(self, page, x, data):
        x += self.left
        window = [COLUMNS, x, x + len(data) - 1, PAGES, page, page]
        if self.port is None:
            self.device.command(*window)
            self.device.data(list(data))
        else:                                    # window and data in one go: nothing can come between
            p = self.port
            p._bus.i2c_rdwr(p._i2c_msg_write(p._addr, [0x00] + window), p._i2c_msg_write(p._addr, [0x40] + list(data)))
        self.bytes += len(data) + 10

    def show(self, img):
        """-> seconds it took. Raises what the bus raises; then the picture counts as unknown."""
        begin, new = self.clock(), pack(img)
        old = self.seen
        if old is None or begin - self.whole_at >= WHOLE_S:
            old, self.whole_at = bytes(b ^ 255 for b in new), begin
        self.seen = None
        for part in runs(old, new, self.width):
            self._send(*part)
        self.seen = new
        self.pictures += 1
        took = self.clock() - begin
        self.seconds += took
        return took


class SimChip:
    """The controller's memory and its addressing, for tests and measurements."""

    def __init__(self, width=128, height=64, spend=None):
        self.ram, self.width, self.pages = bytearray(width * height // 8), width, height // 8
        self.window, self.at = (0, width - 1, 0, self.pages - 1), (0, 0)
        self.spend, self.messages, self.largest = spend, 0, 0
        self.contrasts = []

    def i2c_rdwr(self, *messages):
        for m in messages:
            m = bytes(m)
            self.messages, self.largest = self.messages + 1, max(self.largest, len(m))
            if self.spend:
                self.spend(9 * (len(m) + 1) / (98e3 if len(m) <= 140 else 62e3))
            (self._command if m[0] == 0 else self._data)(m[1:])

    def _command(self, c):
        i = 0
        while i < len(c):
            n = {0x21: 3, 0x22: 3, 0x81: 2, 0xA8: 2, 0xD3: 2, 0xD5: 2, 0xD9: 2, 0xDA: 2, 0xDB: 2, 0x8D: 2, 0x20: 2}.get(c[i], 1)
            x0, x1, p0, p1 = self.window
            if c[i] == 0x21:
                self.window, self.at = (c[i + 1], c[i + 2], p0, p1), (c[i + 1], p0)
            elif c[i] == 0x22:
                self.window, self.at = (x0, x1, c[i + 1], c[i + 2]), (x0, c[i + 1])
            elif c[i] == 0x81:
                self.contrasts.append(c[i + 1])
            i += n

    def _data(self, data):
        x0, x1, p0, p1 = self.window
        x, p = self.at
        for b in data:
            self.ram[p * self.width + x] = b
            x += 1
            if x > x1:
                x, p = x0, p + 1 if p < p1 else p0
        self.at = x, p

    def picture(self):
        img = Image.new("1", (self.width, self.pages * 8))
        img.putdata([255 if self.ram[(y // 8) * self.width + x] >> (y % 8) & 1 else 0 for y in range(self.pages * 8) for x in range(self.width)])
        return img


def sim_device(spend=None, kind="ssd1306"):
    """luma's own driver on a simulated chip."""
    import luma.oled.device
    from luma.core.interface.serial import i2c
    chip = SimChip(spend=spend)
    chip.write_i2c_block_data = lambda addr, mode, data: chip.i2c_rdwr([mode] + list(data))
    port = i2c(bus=chip, address=0x3C)
    port._managed, port._i2c_msg_write = True, lambda addr, data: data
    chip.close = lambda: None
    device = getattr(luma.oled.device, kind)(port, width=128, height=64)
    device.persist = True
    return device, chip

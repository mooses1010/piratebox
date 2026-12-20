#!/usr/bin/env python3
"""The 20x4 character LCD itself (docs/LCD-20X4.md): what a frame is, how it
becomes bytes on the bus, and a simulated panel that turns those bytes back
into a picture.

Nothing here knows about PirateBox data. Nothing here opens a bus unless
open_bus() is called, which only the daemon and the operator's own commands do.

  Frame    four rows of exactly 20 characters. Special characters are single
           characters from SYMBOLS or a drawing's own; at most 8 different
           ones, because the HD44780 has room for 8.
  Screen   keeps track of what the panel shows and sends only differences.
  SimPanel an HD44780 behind a PCF8574. It sees nothing but the bytes Screen
           sends, so the preview shows what those bytes really produce.
"""
import time
import unicodedata

COLS, ROWS = 20, 4
ROW_ADDRESS = (0x00, 0x40, 0x14, 0x54)
GLYPHS = 8


def art(text):
    """'01110 11111 ...' (8 rows of 5 dots) -> 8 numbers."""
    rows = [int(r, 2) for r in text.split()]
    if len(rows) != 8 or any(len(r) != 5 for r in text.split()):
        raise ValueError("a character is 8 rows of 5 dots")
    return tuple(rows)


def mirrored(rows):
    return tuple(int(f"{r:05b}"[::-1], 2) for r in rows)


# Characters the two common ROM versions do not share, so PirateBox draws them.
SYMBOLS = {
    "°": art("01100 10010 10010 01100 00000 00000 00000 00000"),
    "♥": art("00000 01010 11111 11111 01110 00100 00000 00000"),
    "▲": art("00100 01110 11111 00100 00100 00100 00100 00000"),
    "▼": art("00100 00100 00100 00100 11111 01110 00100 00000"),
    "▶": art("10000 11000 11100 11110 11100 11000 10000 00000"),
    "◀": art("00001 00011 00111 01111 00111 00011 00001 00000"),
    "⚡": art("00010 00100 01000 11111 00010 00100 01000 00000"),
    "♪": art("00100 00110 00101 00101 00100 11100 11100 00000"),   # a little shanty
    "⚓": art("00100 01010 00100 11111 00100 10101 01110 00000"),
    # A bar: full cell, empty cell, and 1-4 filled columns.
    "█": art("11111 11111 11111 11111 11111 11111 11111 00000"),
    "▁": art("11111 00000 00000 00000 00000 00000 11111 00000"),
    "▏": art("11111 10000 10000 10000 10000 10000 11111 00000"),
    "▎": art("11111 11000 11000 11000 11000 11000 11111 00000"),
    "▌": art("11111 11100 11100 11100 11100 11100 11111 00000"),
    "▊": art("11111 11110 11110 11110 11110 11110 11111 00000"),
}
# In both ROM versions these two codes are a yen sign and an arrow, or differ.
NOT_IN_ROM = {"\\": "/", "~": "-"}


def bar(fraction, cells):
    """A horizontal bar `cells` wide, in steps of one dot column."""
    dots = round(max(0.0, min(1.0, fraction)) * cells * 5)
    full, rest = divmod(dots, 5)
    return ("█" * full + ("" if not rest else "▏▎▌▊"[rest - 1])).ljust(cells, "▁")


def clean(text, extra=()):
    """Any text -> characters the panel can show. Accents are dropped."""
    out = []
    for ch in str(text):
        if ch in SYMBOLS or ch in extra:
            out.append(ch)
            continue
        ch = NOT_IN_ROM.get(ch, ch)
        if " " <= ch <= "}":
            out.append(ch)
            continue
        ch = {"–": "-", "—": "-", "’": "'", "‘": "'", "“": '"', "”": '"', "…": "..."}.get(ch) or \
            unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode()
        out.append("".join(NOT_IN_ROM.get(c, c) for c in ch if " " <= c <= "~") or ("" if unicodedata.combining(ch[:1] or "a") else "?"))
    return "".join(out)


class Frame:
    """Four rows of exactly 20 characters. Refuses anything that cannot be shown."""
    __slots__ = ("rows", "glyphs")

    def __init__(self, rows, glyphs=None):
        own = glyphs or {}
        self.rows = tuple(rows)
        if len(self.rows) != ROWS or any(len(r) != COLS for r in self.rows):
            raise ValueError(f"not 20x4: {[len(r) for r in self.rows]}")
        used = []
        for ch in "".join(self.rows):
            if ch in own or ch in SYMBOLS:
                if ch not in used:
                    used.append(ch)
            elif not " " <= ch <= "}" or ch in NOT_IN_ROM:
                raise ValueError(f"character {ch!r} is not in the LCD's ROM")
        if len(used) > GLYPHS:
            raise ValueError(f"{len(used)} special characters, the LCD holds {GLYPHS}")
        self.glyphs = {ch: own.get(ch) or SYMBOLS[ch] for ch in used}

    def __eq__(self, other):
        return isinstance(other, Frame) and self.rows == other.rows and self.glyphs == other.glyphs

    __hash__ = None


BLANK = Frame([" " * COLS] * ROWS)


def cut(text, width):
    """Shortened to `width`, visibly ('..') and never inside a number: half a
    number would be a wrong reading that looks right."""
    if len(text) <= width:
        return text
    head = text[:max(0, width - 2)]
    if head and head[-1] != " " and any(c.isdigit() for c in head.split(" ")[-1]):
        head = head[:len(head) - len(head.split(" ")[-1])]
    return (head.rstrip() + "..")[:width]


def lines(*rows, glyphs=None):
    """Up to four texts -> Frame: cleaned, cut at 20, filled with spaces."""
    rows = [cut(clean(r, glyphs or ()), COLS).ljust(COLS) for r in rows]
    return Frame(rows + [" " * COLS] * (ROWS - len(rows)), glyphs)


def pair(left, right, width=COLS):
    """Left and right aligned in one row; the left side gives way."""
    left, right = clean(left), cut(clean(right), width)
    room = width - len(right) - (1 if right else 0)
    return cut(left, max(0, room)).ljust(width - len(right)) + right


def centre(text):
    return cut(clean(text), COLS).center(COLS)


# --- Bytes -------------------------------------------------------------------

# PCF8574 output bit of every LCD pin. Most backpacks are "common"; the other
# two exist. Which one a board has is found with `piratebox_lcd.py identify`.
PINMAPS = {
    "common": dict(rs=0, rw=1, e=2, bl=3, d4=4, d5=5, d6=6, d7=7),
    "mjkdz": dict(rs=6, rw=5, e=4, bl=7, d4=0, d5=1, d6=2, d7=3),
    "lcdxxxx": dict(rs=4, rw=5, e=6, bl=7, d4=0, d5=1, d6=2, d7=3),
}


def pinmap(text):
    """A name from PINMAPS, or 'rs=0,rw=1,e=2,bl=3,d4=4,d5=5,d6=6,d7=7'."""
    if text in PINMAPS:
        return PINMAPS[text]
    try:
        pins = {k.strip(): int(v) for k, v in (p.split("=") for p in text.split(","))}
    except ValueError:
        pins = {}
    if set(pins) != set(PINMAPS["common"]) or sorted(pins.values()) != list(range(8)):
        raise ValueError("pinmap must be one of " + ", ".join(PINMAPS) + " or name rs,rw,e,bl,d4,d5,d6,d7 with bits 0-7, each once")
    return pins


class Screen:
    """Drives one panel through `port` (send(bytes), read() -> int or None).
    Any OSError from the port leaves `ready` False; start() begins afresh."""

    def __init__(self, port, pins=None, backlight_active_high=True, sleep=time.sleep):
        self.port, self.pins, self.sleep = port, pins or PINMAPS["common"], sleep
        self.bl_high = backlight_active_high
        self.light = False
        self.ready = False
        self.bytes_sent = 0
        self.can_verify = True
        self._forget()

    def _forget(self):
        self.ready = False
        self.cells = None              # 80 character codes as shown, None = unknown
        self.slots = [None] * GLYPHS   # which special character owns a slot
        self.cgram = [None] * GLYPHS   # its dots as sent
        self.latch = None

    # expander bytes
    def _byte(self, nibble, rs, e):
        p = self.pins
        v = (rs << p["rs"]) | (e << p["e"]) | (int(self.light == self.bl_high) << p["bl"])
        for i in range(4):
            v |= (nibble >> i & 1) << p[f"d{4 + i}"]
        return v

    def _encode(self, ops):
        """[(rs, value), ...] -> bytes. Three rules of the HD44780 are kept: RS
        settles before E rises, data is stable when E falls, one command has
        finished before the next arrives (a byte on the bus takes longer)."""
        out, last_rs = bytearray(), None
        for rs, value in ops:
            for nibble in (value >> 4, value & 15):
                if rs != last_rs:
                    out.append(self._byte(nibble, rs, 0))
                    last_rs = rs
                out += bytes((self._byte(nibble, rs, 1), self._byte(nibble, rs, 0)))
        return bytes(out)

    def _send(self, data):
        if data:
            try:
                self.port.send(data)
            except OSError:
                self._forget()
                raise
            self.bytes_sent += len(data)
            self.latch = data[-1]

    def start(self, light=True, clear=True):
        """Initialise from any state. Without `clear` the text stays while the
        panel is put back in step (nothing visible happens if all was well)."""
        if clear:
            self._forget()
        self.light = light
        one = lambda nibble: bytes((self._byte(nibble, 0, 1), self._byte(nibble, 0, 0)))  # noqa: E731
        self._send(bytes((self._byte(0, 0, 0),)))
        if clear:
            self.sleep(0.05)
        for pause in (0.005, 0.001, 0.001):
            self._send(one(3))
            self.sleep(pause)
        self._send(one(2))
        self.sleep(0.001)
        if clear:
            self._send(self._encode([(0, 0x28), (0, 0x08), (0, 0x01)]))
            self.sleep(0.003)
            self._send(self._encode([(0, 0x06), (0, 0x0C)]))
            self.cells = [32] * (COLS * ROWS)
        else:
            self._send(self._encode([(0, 0x28), (0, 0x06), (0, 0x0C)]))
            self.cells = [None] * (COLS * ROWS)
            self.cgram = [None] * GLYPHS
        self.ready = True

    def backlight(self, on):
        if on != self.light:
            self.light = on
            self._send(bytes((self._byte(0, 0, 0),)))

    def in_step(self):
        """Does the expander still hold the last byte? After a loss of power it
        reads 0xFF, although it answers as if nothing had happened. The light's
        pin does not count: its transistor holds it low whatever was sent
        (measured on the real backpack). E and RW, low after every byte of
        ours, still tell a restart."""
        if not self.ready or not self.can_verify:
            return self.ready
        try:
            got = self.port.read()
        except OSError:
            self._forget()
            raise
        return got is None or not (got ^ self.latch) & ~(1 << self.pins["bl"])

    # frames
    def _assign(self, frame):
        """A slot for each special character; one that has a slot keeps it."""
        slots = [c if c in frame.glyphs else None for c in self.slots]
        taken_over = set()
        visible = set(self.cells)
        for ch in frame.glyphs:
            if ch in slots:
                continue
            free = [i for i, c in enumerate(slots) if c is None]
            i = min(free, key=lambda n: (n in visible, self.slots[n] is not None, n))
            slots[i] = ch
            if self.slots[i] != ch:
                taken_over.add(i)
        # a free slot keeps its old owner, so a symbol that returns costs nothing
        return [c if c is not None else (old if old not in frame.glyphs else None) for c, old in zip(slots, self.slots)], taken_over

    def _put(self, ops, cells, want):
        """Append writes that turn `cells` into `want`."""
        for r in range(ROWS):
            c, end = r * COLS, (r + 1) * COLS
            while c < end:
                if cells[c] == want[c]:
                    c += 1
                    continue
                ops.append((0, 0x80 | (ROW_ADDRESS[r] + c - r * COLS)))
                # one unchanged character in between is cheaper than a new address
                while c < end and (cells[c] != want[c] or (c + 1 < end and cells[c + 1] != want[c + 1])):
                    ops.append((1, want[c]))
                    cells[c] = want[c]
                    c += 1

    def show(self, frame):
        """Send what differs. A character that changes its dots in place (the
        heart) is redrawn without touching any cell. A slot that gets a new
        meaning is taken off the screen first, so no wrong character shows."""
        if not self.ready:
            raise OSError("display not started")
        slots, taken_over = self._assign(frame)
        code = {ch: slots.index(ch) for ch in frame.glyphs}
        want = [code[ch] if ch in code else ord(ch) for ch in "".join(frame.rows)]
        ops, cells = [], list(self.cells)
        hidden = [c if c not in taken_over else (32 if w in taken_over else w) for c, w in zip(cells, want)]
        self._put(ops, cells, hidden)
        cgram = list(self.cgram)
        for i, ch in enumerate(slots):
            dots = frame.glyphs.get(ch)
            if dots is None or cgram[i] == dots:
                continue
            old, at = cgram[i] or (None,) * 8, None
            for y in range(8):
                if old[y] != dots[y]:
                    if at != y:
                        ops.append((0, 0x40 | i << 3 | y))
                    ops.append((1, dots[y]))
                    at = y + 1
            cgram[i] = dots
        self._put(ops, cells, want)
        self._send(self._encode(ops))
        self.cells, self.slots, self.cgram = cells, slots, cgram
        return len(ops)

    def stop(self):
        """Blank and dark: a panel keeps its last text for as long as it has power."""
        if self.ready:
            self.show(BLANK)
            self.backlight(False)
        self.ready = False


def open_bus(bus, address):
    """The real thing. One write per call, never a reset, never another address."""
    from smbus2 import SMBus, i2c_msg

    class Port:
        def __init__(self):
            self.bus = SMBus(bus)

        def send(self, data):
            for i in range(0, len(data), 256):           # short transfers: others may need the bus
                self.bus.i2c_rdwr(i2c_msg.write(address, data[i:i + 256]))

        def read(self):
            m = i2c_msg.read(address, 1)
            self.bus.i2c_rdwr(m)
            return list(m)[0]

        def close(self):
            self.bus.close()
    return Port()


# --- Simulated panel ----------------------------------------------------------

class SimPanel:
    """An HD44780 with its PCF8574, as a port. Keeps its own clock: `faults`
    lists every command that came while the controller was still busy."""

    def __init__(self, pins=None, backlight_active_high=True, bus_hz=100_000):
        self.p, self.bl_high = pins or PINMAPS["common"], backlight_active_high
        self.byte_us = 9e6 / bus_hz
        self.now_us, self.faults = 0.0, []
        self.fail = False                    # unplugged
        self.light_reads_low = False         # as the real backpack does
        self.power_on()

    def power_on(self):
        self.port = 0xFF
        self.four_bit, self.half = False, None
        self.ddram = [0x20] * 128
        self.cgram = [0b10101, 0b01010] * 32      # undefined after power-on: make that visible
        self.addr, self.in_cgram = 0, False
        self.display = False
        self.increment = True
        self.busy_until = self.now_us + 40_000

    def sleep(self, seconds):
        self.now_us += seconds * 1e6

    def send(self, data):
        if self.fail:
            raise OSError(121, "Remote I/O error")
        self.now_us += self.byte_us               # address byte
        for v in data:
            self.now_us += self.byte_us
            e = self.p["e"]
            if self.port >> e & 1 and not v >> e & 1:      # E falls: the latched nibble counts
                if not self.port >> self.p["rw"] & 1:
                    self._nibble(sum((self.port >> self.p[f"d{4 + i}"] & 1) << i for i in range(4)), self.port >> self.p["rs"] & 1)
            self.port = v

    def read(self):
        if self.fail:
            raise OSError(121, "Remote I/O error")
        return self.port & ~(self.light_reads_low << self.p["bl"])

    @property
    def backlight(self):
        return bool(self.port >> self.p["bl"] & 1) == self.bl_high

    def _nibble(self, n, rs):
        if not self.four_bit:
            self._take(n << 4, rs)
        elif self.half is None:
            self.half = n
        else:
            n, self.half = self.half << 4 | n, None
            self._take(n, rs)

    def _take(self, v, rs):
        if self.now_us < self.busy_until:
            self.faults.append((round(self.now_us), v, rs))
        self.busy_until = self.now_us + 41
        if rs:
            if self.in_cgram:
                self.cgram[self.addr & 63] = v & 31
                self.addr = (self.addr + 1) & 63
            else:
                self.ddram[self.addr] = v
                self.addr = {0x27: 0x40, 0x67: 0x00}.get(self.addr, self.addr + 1)
        elif v & 0x80:
            self.addr, self.in_cgram = v & 0x7F, False
        elif v & 0x40:
            self.addr, self.in_cgram = v & 0x3F, True
        elif v & 0x20:
            four = not v & 0x10
            if four != self.four_bit:
                self.four_bit, self.half = four, None
        elif v & 0x10:
            pass
        elif v & 0x08:
            self.display = bool(v & 4)
        elif v & 0x04:
            self.increment = bool(v & 2)
        elif v & 0x03:
            if v & 1:
                self.ddram = [0x20] * 128
            self.addr, self.in_cgram = 0, False
            self.busy_until = self.now_us + 1600

    # what one sees
    def codes(self):
        return [self.ddram[ROW_ADDRESS[r] + c] if self.display else 32 for r in range(ROWS) for c in range(COLS)]

    def dots(self, code):
        if code < 16:
            return tuple(self.cgram[(code & 7) * 8:(code & 7) * 8 + 8])
        return rom(code)

    def picture(self):
        """What a web page needs to draw this panel: nothing is re-rendered there."""
        codes = self.codes()
        return {"cells": codes, "cgram": [list(self.dots(i)) for i in range(GLYPHS)], "light": self.backlight}

    def text(self):
        """Readable rows; special characters as digits 0-7."""
        return ["".join(str(c & 7) if c < 16 else chr(c) for c in self.codes()[r * COLS:(r + 1) * COLS]) for r in range(ROWS)]


# 5x7 letters of the ROM, as columns (bit 0 = top), for the simulated panel only.
# A real panel has its own; details such as the shape of a 'g' differ a little.
_ROM = bytes.fromhex(
    "0000000000" "00005f0000" "0007000700" "147f147f14" "242a7f2a12" "2313086462" "3649552250" "0005030000"
    "001c224100" "0041221c00" "14083e0814" "08083e0808" "0050300000" "0808080808" "0060600000" "2010080402"
    "3e5149453e" "00427f4000" "4261514946" "2141454b31" "1814127f10" "2745454539" "3c4a494930" "0171090503"
    "3649494936" "064949291e" "0036360000" "0056360000" "0814224100" "1414141414" "0041221408" "0201510906"
    "324979413e" "7e1111117e" "7f49494936" "3e41414122" "7f4141221c" "7f49494941" "7f09090901" "3e4149497a"
    "7f0808087f" "00417f4100" "2040413f01" "7f08142241" "7f40404040" "7f020c027f" "7f0408107f" "3e4141413e"
    "7f09090906" "3e4151215e" "7f09192946" "4649494931" "01017f0101" "3f4040403f" "1f2040201f" "3f4038403f"
    "6314081463" "0708700807" "6151494543" "007f414100" "0204081020" "0041417f00" "0402010204" "4040404040"
    "0001020400" "2054545478" "7f48444438" "3844444420" "384444487f" "3854545418" "087e090102" "0c5252523e"
    "7f08040478" "00447d4000" "2040443d00" "7f10284400" "00417f4000" "7c04180478" "7c08040478" "3844444438"
    "7c14141408" "081414187c" "7c08040408" "4854545420" "043f444020" "3c4040207c" "1c2040201c" "3c4030403c"
    "4428102844" "0c5050503c" "4464544c44" "0008364100" "00007f0000" "0041360800")


def rom(code):
    i = (code - 32) * 5
    if not 0 <= i < len(_ROM):
        return (31,) * 8 if code == 255 else (0,) * 8
    cols = _ROM[i:i + 5]
    return tuple(sum((cols[x] >> y & 1) << (4 - x) for x in range(5)) for y in range(8))

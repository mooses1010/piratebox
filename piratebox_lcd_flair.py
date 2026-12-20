#!/usr/bin/env python3
"""Flair: the 20x4 LCD's optional animated presentation (docs/LCD-FLAIR.md).

  Grid         80 cells. A cell is a ROM character or eight rows of dots.
  Composer     cells -> Frame, sharing out the controller's eight characters.
  big text     fonts of half blocks: any big word or number costs 3 characters.
  EFFECTS      transitions: (old cells, new cells) -> steps.
  Reel         plays steps by the clock; late pictures are skipped, never queued.
  Flair        the Director's helper: pages with stages, events, ambient shows.

Nothing here waits, opens a bus or knows about warnings: the Director asks for a
picture only while all is well, and drops Flair the moment it is not. The pages
are in piratebox_lcd_gauges.py, the full-screen shows in piratebox_lcd_shows.py.
"""
import collections
import math
import random

from piratebox_lcd_panel import COLS, ROWS, GLYPHS, SYMBOLS, Frame, art, clean

LEVELS = ("normal", "flair", "max")
SPEED = {"slow": 1.5, "normal": 1.0, "fast": 0.75}
STEP = {"flair": 0.16, "max": 0.12}              # seconds per picture; the glass itself needs 0.1 to 0.3
NONE = (0,) * 8
FULL = (31,) * 8
UPPER, LOWER = (31,) * 4 + (0,) * 4, (0,) * 4 + (31,) * 4


# --- Cells ----------------------------------------------------------------------

class Grid(list):
    """80 cells, row by row. Writing outside the glass is allowed and ignored,
    so things can sail in and out."""

    def __init__(self, cells=None):
        super().__init__(cells if cells is not None else [" "] * (COLS * ROWS))

    def put(self, r, c, cell):
        if 0 <= r < ROWS and 0 <= c < COLS:
            self[r * COLS + c] = cell
        return self

    def text(self, r, c, words, over=True):
        """`over=False`: spaces let what is below show through."""
        for i, ch in enumerate(clean(words)):
            if over or ch != " ":
                self.put(r, c + i, SYMBOLS.get(ch, ch))
        return self

    def centre(self, r, words):
        words = clean(words)[:COLS]
        return self.text(r, (COLS - len(words)) // 2, words)

    def right(self, r, words):
        words = clean(words)[:COLS]
        return self.text(r, COLS - len(words), words)

    def stamp(self, r, c, sprite):
        """Rows of cells; None is transparent."""
        for y, row in enumerate(sprite):
            for x, cell in enumerate(row):
                if cell is not None:
                    self.put(r + y, c + x, cell)
        return self

    def copy(self):
        return Grid(self)


def cells_of(rows):
    """Four rows of text -> Grid."""
    g = Grid()
    for r, row in enumerate(list(rows)[:ROWS]):
        g.text(r, 0, clean(row)[:COLS])
    return g


def frame_cells(frame):
    return Grid([frame.glyphs.get(ch, ch) for ch in "".join(frame.rows)])


class Composer:
    """Gives every picture its eight characters so that nothing wrong is ever
    visible: dots that stay keep their character; dots that change in the very
    same cells are redrawn in place (smooth, and only a few bytes); everything
    else gets a fresh one, which Screen takes off the glass before redefining."""
    POOL = [chr(0xE100 + i) for i in range(3 * GLYPHS)]

    def __init__(self):
        self.now = {}                            # character -> (dots, cells it stands in)
        self.overflow = 0                        # pictures that wanted more than eight

    def frame(self, cells):
        where = {}
        for i, c in enumerate(cells):
            if type(c) is tuple and c != NONE:
                where.setdefault(c, []).append(i)
        gone = ()
        if len(where) > GLYPHS:                  # blank is honest, a wrong shape is not
            self.overflow += 1
            gone = sorted(where, key=lambda d: -len(where[d]))[GLYPHS:]
            for d in gone:
                del where[d]
        place = {d: tuple(v) for d, v in where.items()}
        by_dots = {d: ch for ch, (d, _) in self.now.items()}
        by_place = {p: ch for ch, (_, p) in self.now.items()}
        got = {d: by_dots[d] for d in place if d in by_dots}
        used = set(got.values())
        for d, p in place.items():
            if d not in got and by_place.get(p) not in used | {None}:
                got[d] = by_place[p]
                used.add(got[d])
        fresh = (ch for ch in self.POOL if ch not in self.now and ch not in used)
        for d in place:
            if d not in got:
                got[d] = next(fresh)
        self.now = {got[d]: (d, p) for d, p in place.items()}
        out = "".join(c if type(c) is str else got.get(c, " ") for c in cells)
        return Frame([out[i:i + COLS] for i in range(0, COLS * ROWS, COLS)], {ch: d for d, ch in got.items()})


# --- Dots -----------------------------------------------------------------------

def sprite(*rows, flip=False):
    """Drawn dots ('#' on) -> cells; 5 wide, 8 high each. Empty cells are transparent."""
    h, w = len(rows), len(rows[0])
    if h % 8 or w % 5 or any(len(r) != w for r in rows):
        raise ValueError(f"a sprite is made of 5x8 cells, not {w}x{h}")
    if flip:
        rows = [r[::-1] for r in rows]
    out = []
    for y in range(0, h, 8):
        line = []
        for x in range(0, w, 5):
            d = tuple(sum((rows[y + j][x + i] == "#") << (4 - i) for i in range(5)) for j in range(8))
            line.append(None if d == NONE else d)
        out.append(line)
    return out


def paint(w, h, f):
    """f(x, y) -> on?, over w x h cells, in true distances: there is one dot of
    space between two characters, so circles stay round. Empty is transparent."""
    out = []
    for r in range(h):
        line = []
        for c in range(w):
            d = tuple(sum(bool(f(c * 6 + x, r * 9 + y)) << (4 - x) for x in range(5)) for y in range(8))
            line.append(None if d == NONE else d)
        out.append(line)
    return out


def shifted(dots, down):
    """One character's dots moved down (or up, negative)."""
    return tuple(dots[y - down] if 0 <= y - down < 8 else 0 for y in range(8))


def column(fraction):
    """Filled from below, in eight steps."""
    n = max(0, min(8, round(fraction * 8)))
    return " " if not n else (0,) * (8 - n) + (31,) * n


def wave(phase, period=2, height=2.0, level=3):
    """A sea as `period` characters that repeat along a row; `phase` 0..1 moves it."""
    w = 6 * period
    top = [level + height * math.sin(2 * math.pi * (x / w + phase)) for x in range(w)]
    return [tuple(sum((y >= round(top[c * 6 + x])) << (4 - x) for x in range(5)) for y in range(8)) for c in range(period)]


def sea(g, phase, r=3, period=2, height=2.0, level=3):
    tiles = wave(phase, period, height, level)
    for c in range(COLS):
        g.put(r, c, tiles[c % period])
    return g


# --- Big text ---------------------------------------------------------------------
# Big dots are half a cell high and a cell wide, nearly square on the glass. Three
# characters of our own (upper, lower, both halves) draw any of it, so five are
# left for the rest of the picture.

FONT3 = {                                        # 3 wide, 5 high: two and a half rows
    "0": "###,#.#,#.#,#.#,###", "1": ".#.,##.,.#.,.#.,###", "2": "###,..#,###,#..,###", "3": "###,..#,.##,..#,###", "4": "#.#,#.#,###,..#,..#",
    "5": "###,#..,###,..#,###", "6": "###,#..,###,#.#,###", "7": "###,..#,..#,.#.,.#.", "8": "###,#.#,###,#.#,###", "9": "###,#.#,###,..#,###",
    "A": ".#.,#.#,###,#.#,#.#", "B": "##.,#.#,##.,#.#,##.", "C": "###,#..,#..,#..,###", "D": "##.,#.#,#.#,#.#,##.", "E": "###,#..,##.,#..,###",
    "F": "###,#..,##.,#..,#..", "G": "###,#..,#.#,#.#,###", "H": "#.#,#.#,###,#.#,#.#", "I": "#,#,#,#,#", "J": "..#,..#,..#,#.#,###",
    "K": "#.#,#.#,##.,#.#,#.#", "L": "#..,#..,#..,#..,###", "M": "#...#,##.##,#.#.#,#...#,#...#", "N": "#..#,##.#,#.##,#..#,#..#", "O": "###,#.#,#.#,#.#,###",
    "P": "###,#.#,###,#..,#..", "Q": "###,#.#,#.#,###,..#", "R": "##.,#.#,##.,#.#,#.#", "S": "###,#..,###,..#,###", "T": "###,.#.,.#.,.#.,.#.",
    "U": "#.#,#.#,#.#,#.#,###", "V": "#.#,#.#,#.#,#.#,.#.", "W": "#...#,#...#,#.#.#,##.##,#...#", "X": "#.#,#.#,.#.,#.#,#.#", "Y": "#.#,#.#,.#.,.#.,.#.",
    "Z": "###,..#,.#.,#..,###", " ": ".,.,.,.,.", "!": "#,#,#,.,#", "?": "###,..#,.#.,...,.#.", ".": ".,.,.,.,#", ":": ".,#,.,#,.", "-": "..,..,##,..,..",
    "+": "...,.#.,###,.#.,...", "/": "..#,..#,.#.,#..,#..", "'": "#,#,.,.,.", "%": "#.#,..#,.#.,#..,#.#",
}
FONT7 = {ch: ",".join(rows.split(",")[i] for i in (0, 1, 1, 2, 3, 3, 4)) for ch, rows in FONT3.items()}     # the same, 7 high: the whole glass
FONT7[":"] = ".,.,#,.,#,.,."


def bitmap(text, font=FONT3, gap=1):
    """Text -> big dots, as rows of 0 and 1. Letters the font lacks are left out."""
    h = len(next(iter(font.values())).split(","))
    rows = [[] for _ in range(h)]
    for ch in text.upper():
        if ch not in font:
            continue
        for y, row in enumerate(font[ch].split(",")):
            rows[y] += ([0] * gap if rows[y] else []) + [int(x == "#") for x in row]
    return rows


def wide(text, font=FONT3):
    return len(bitmap(text, font)[0])


HALVES = {(1, 1): FULL, (1, 0): UPPER, (0, 1): LOWER}


def blocks(g, r, c, rows, half=0):
    """Big dots onto the grid; `half` moves them down by half rows (negative: up)."""
    at = lambda y, x: rows[y][x] if 0 <= y < len(rows) else 0  # noqa: E731
    for x in range(len(rows[0]) if rows else 0):
        for rr in range(ROWS):
            y = (rr - r) * 2 - half
            pairing = at(y, x), at(y + 1, x)
            if pairing != (0, 0):
                g.put(rr, c + x, HALVES[pairing])
    return g


def big(g, r, c, text, font=FONT3, half=0):
    return blocks(g, r, c, bitmap(text, font), half)


def banner(g, text, r=0, half=0, font=FONT3):
    """A big word in the middle; False if it is too wide."""
    b = bitmap(text, font)
    if not b[0] or len(b[0]) > COLS:
        return False
    blocks(g, r, (COLS - len(b[0])) // 2, b, half)
    return True


def rolled(old, new, part, font=FONT3):
    """Digits that changed roll upwards, the others stand still. part 0..1"""
    old = old.rjust(len(new))[-len(new):]
    h = len(next(iter(font.values())).split(","))
    move = round(part * (h + 1))
    out = [[] for _ in range(h)]
    for a, b in zip(old, new):
        one, two = bitmap(a, font), bitmap(b, font)
        w = max(len(one[0]), len(two[0]))
        strip = [row + [0] * (w - len(row)) for row in one + [[]] + two]
        at = h + 1 if a == b else move
        for y in range(h):
            out[y] += ([0] if out[y] else []) + strip[y + at]
    return out


# --- Transitions --------------------------------------------------------------------
# Each takes (old, new, random, step) and yields (cells, seconds). The new picture
# itself is not among them: whoever plays a transition shows it next.

BLOCK = FULL
SCRAMBLE = "#$%&*+=<>/?X0123456789ABCDEF"


def _reveal(old, new, order, n):
    """order(r, c) -> when a cell turns, 0..1"""
    when = [order(r, c) for r in range(ROWS) for c in range(COLS)]
    for i in range(1, n):
        yield Grid([b if w <= i / n else a for a, b, w in zip(old, new, when)]), i / n, when


def fx_wipe(old, new, rng, step):
    """A bright edge passes from one side to the other."""
    back = rng.random() < 0.5
    for i in range(0, COLS + 1, 2):
        g = Grid()
        for k in range(COLS * ROWS):
            c = k % COLS if not back else COLS - 1 - k % COLS
            g[k] = new[k] if c < i else BLOCK if c == i else old[k]
        yield g, step * 0.7


def fx_curtain(old, new, rng, step):
    """Two halves part, or close."""
    close = rng.random() < 0.5
    for i in range(1, 10):
        g = Grid()
        for k in range(COLS * ROWS):
            d = abs(k % COLS - 9.5)                     # 0.5 in the middle, 9.5 at the edge
            g[k] = (new[k] if d > 10 - i else "|" if d > 9 - i else old[k]) if close else (new[k] if d < i else "|" if d < i + 1 else old[k])
        yield g, step * 0.8


def fx_slide(old, new, rng, step):
    """The new page pushes the old one aside."""
    way = rng.choice((-1, 1))
    for i in range(3, COLS, 3):
        g = Grid()
        for r in range(ROWS):
            row = old[r * COLS:(r + 1) * COLS] + new[r * COLS:(r + 1) * COLS] if way < 0 else new[r * COLS:(r + 1) * COLS] + old[r * COLS:(r + 1) * COLS]
            at = i if way < 0 else COLS - i
            g[r * COLS:(r + 1) * COLS] = row[at:at + COLS]
        yield g, step


def fx_scroll(old, new, rng, step):
    """Rows move up, as on a terminal, or down."""
    up = rng.random() < 0.7
    both = old + new if up else new + old
    for i in range(1, ROWS):
        at = (i if up else ROWS - i) * COLS
        yield Grid(both[at:at + COLS * ROWS]), step * 1.5


def fx_shutters(old, new, rng, step):
    """Rows slide away in opposite directions."""
    for i in range(3, COLS, 3):
        g = Grid()
        for r in range(ROWS):
            a, b = old[r * COLS:(r + 1) * COLS], new[r * COLS:(r + 1) * COLS]
            g[r * COLS:(r + 1) * COLS] = (a + b)[i:i + COLS] if r % 2 else (b + a)[COLS - i:2 * COLS - i]
        yield g, step


def fx_typewriter(old, new, rng, step):
    """An empty page is typed, a few letters at a time, behind a cursor."""
    cells = [k for k in range(COLS * ROWS) if new[k] != " "]
    g = Grid()
    yield g.copy(), step
    n = max(3, len(cells) // 14 + 1)
    for i in range(0, len(cells), n):
        for k in cells[i:i + n]:
            g[k] = new[k]
        at, h = cells[min(i + n, len(cells)) - 1] + 1, g.copy()
        if at < COLS * ROWS and new[at] == " ":
            h[at] = "_"
        yield h, step * 0.8


def fx_assemble(old, new, rng, step):
    """Characters come in one by one, in no order."""
    when = [rng.random() for _ in range(COLS * ROWS)]
    for g, _, _ in _reveal(old, new, lambda r, c: when[r * COLS + c], 9):
        yield g, step


def fx_scramble(old, new, rng, step):
    """Noise that settles into readable text, from left to right."""
    n = 9
    for i in range(n):
        g = Grid()
        for k in range(COLS * ROWS):
            done = (k % COLS) / COLS * 0.6 + rng.random() * 0.25 < i / n
            g[k] = new[k] if done or (new[k] == " " and (i or old[k] == " ")) else rng.choice(SCRAMBLE)
        yield g, step


def fx_scanline(old, new, rng, step):
    """A line runs down the glass and leaves the new page behind."""
    for half in range(1, ROWS * 2):
        g = Grid()
        for r in range(ROWS):
            for c in range(COLS):
                k = r * COLS + c
                g[k] = (UPPER if half % 2 == 0 else LOWER) if r == half // 2 else new[k] if r < half // 2 else old[k]
        yield g, step


def fx_iris(old, new, rng, step):
    """A framed window opens from the middle."""
    for i in range(1, 8):
        w, h = i * 1.45, i * 0.32
        g = Grid()
        for r in range(ROWS):
            for c in range(COLS):
                k, x, y = r * COLS + c, abs(c - 9.5), abs(r - 1.5)
                inside, edge = x < w and y < h, x < w + 1 and y < h + 0.7
                g[k] = new[k] if inside else ("|" if x >= w else "-") if edge else old[k]
        yield g, step


def fx_cascade(old, new, rng, step):
    """The old letters drop out, the new ones fall into place."""
    late = [rng.randrange(4) for _ in range(COLS)]
    for i in range(1, 9):
        g = Grid()
        for c in range(COLS):
            t = i - late[c]
            for r in range(ROWS):
                a = r - max(0, t)                       # the old column has fallen by t
                if a >= 0:
                    g[r * COLS + c] = old[a * COLS + c]
                b = r + max(0, ROWS - t)                # the new one is on its way from above
                if t > 0 and b < ROWS:
                    g[r * COLS + c] = new[b * COLS + c]
        yield g, step


FLAPS = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:.%"


def fx_splitflap(old, new, rng, step):
    """A railway departure board: every place clacks through a few letters."""
    stop = [2 + (k % COLS) // 4 + rng.randrange(3) for k in range(COLS * ROWS)]
    for i in range(1, 9):
        g = Grid()
        for k in range(COLS * ROWS):
            if i >= stop[k] or old[k] == new[k] == " ":
                g[k] = new[k]
            else:
                at = FLAPS.find(new[k].upper()) if type(new[k]) is str else 0
                g[k] = FLAPS[(max(0, at) - (stop[k] - i)) % len(FLAPS)]
        yield g, step


def fx_radar(old, new, rng, step):
    """A beam turns round once; behind it the new page."""
    n = 14
    for i in range(1, n):
        g = Grid()
        for r in range(ROWS):
            for c in range(COLS):
                k, a = r * COLS + c, math.atan2(c - 9.5, 2.2 * (1.5 - r)) / (2 * math.pi) % 1
                d = i / n - a
                g[k] = ("/" if (c > 9.5) == (r < 1.5) else "|") if 0 <= d < 1 / n else new[k] if d > 0 else old[k]
        yield g, step * 0.8


def fx_ripple(old, new, rng, step):
    """Rings spread from one point."""
    y, x = rng.randrange(ROWS), rng.randrange(4, 16)
    for i in range(0, 17, 2):
        g = Grid()
        for r in range(ROWS):
            for c in range(COLS):
                k, d = r * COLS + c, math.hypot(c - x, 2 * (r - y))
                g[k] = new[k] if d < i else "o" if d < i + 1.3 else old[k]
        yield g, step


def fx_surf(old, new, rng, step):
    """The page is washed in along a wavy front."""
    a = rng.random() * 6
    for g, at, when in _reveal(old, new, lambda r, c: (c + 2.5 * math.sin(a + r * 1.9) + 2.5) / 25, 10):
        for k, w in enumerate(when):
            if 0 <= w - at < 0.07:
                g[k] = ")"
        yield g, step


def fx_checker(old, new, rng, step):
    """Squares turn over, first the black ones."""
    for g, _, _ in _reveal(old, new, lambda r, c: ((c // 2 + r) % 2) * 0.5 + c / COLS * 0.45, 8):
        yield g, step


def fx_interlace(old, new, rng, step):
    """Like an old television: odd and even columns arrive separately."""
    for g, _, _ in _reveal(old, new, lambda r, c: (c % 4) * 0.25 + 0.05, 5):
        yield g, step * 1.6


def fx_border(old, new, rng, step):
    """A frame is drawn round the glass, then the page appears inside."""
    ring = [c for c in range(COLS)] + [COLS * r + COLS - 1 for r in (1, 2)] + [3 * COLS + c for c in reversed(range(COLS))] + [COLS * r for r in (2, 1)]
    g = Grid([" " if k in ring else old[k] for k in range(COLS * ROWS)])
    for i in range(0, len(ring), 8):
        for k in ring[i:i + 8]:
            g[k] = "+" if k in (0, 19, 60, 79) else "|" if 20 <= k < 60 else "-"
        yield g.copy(), step * 0.7
    for i in range(2):
        for r in (1, 2):
            for c in range(1, COLS - 1):
                if i or (c + r) % 2:
                    g[r * COLS + c] = new[r * COLS + c]
        yield g.copy(), step


def fx_terminal(old, new, rng, step):
    """Cleared, a prompt, and the answer line by line."""
    ask = rng.choice(("> next page", "> ls /sea", "> look around", "> report", "> cat log", "> ahoy"))
    for i in (1, 4, 8, len(ask)):
        yield Grid().text(0, 0, ask[:i] + "_"), step
    for r in range(1, ROWS):
        yield Grid(new[:r * COLS] + [" "] * ((ROWS - r) * COLS)).text(r, 0, "_"), step


def fx_melt(old, new, rng, step):
    """Every character is squashed to its base line, then the new ones grow."""
    from piratebox_lcd_panel import rom
    dots = lambda c: c if type(c) is tuple else rom(ord(c))  # noqa: E731
    for page, parts in ((old, (1,)), (new, (2, 1))):
        # only a few different characters may be bent at once; the rest simply waits
        often = [c for c, _ in collections.Counter(c for c in page if c != " ").most_common(GLYPHS)]
        for part in parts:
            bent = {c: tuple(dots(c)[(y - part * 2)] if y >= part * 2 else 0 for y in range(8)) for c in often}
            yield Grid([bent.get(c, " ") for c in page]), step


def fx_signal(old, new, rng, step):
    """Waves run out from a mast: something was received."""
    for i in range(0, 12, 2):
        g = new.copy() if i > 8 else Grid()
        if i <= 8:
            for r in range(ROWS):
                for c in range(COLS):
                    d = abs(c - 9.5) - abs(r - 1.5) * 0.4
                    k = r * COLS + c
                    if d < i - 3:
                        g[k] = new[k]
                    elif (d - i) % 3 < 1 and d < i + 1:
                        g[k] = "(" if c < 9.5 else ")"
                    elif d > i + 1:
                        g[k] = old[k]
        yield g, step


def fx_tide(old, new, rng, step):
    """Water rises over the old page and runs off the new one."""
    for i, level in enumerate((4, 3, 2, 1, 0, 1, 2, 3, 4)):
        page, tiles, g = old if i < 4 else new, wave(i / 5), Grid()
        for r in range(ROWS):
            for c in range(COLS):
                k = r * COLS + c
                # under water; above it only letters: the wave needs three of the eight characters
                g[k] = tiles[c % 2] if r == level else FULL if r > level else page[k] if type(page[k]) is str else " "
        yield g, step


EFFECTS = {
    "wipe": ("Wipe", fx_wipe), "curtain": ("Curtain", fx_curtain), "slide": ("Slide", fx_slide), "scroll": ("Scroll", fx_scroll),
    "shutters": ("Shutters", fx_shutters), "typewriter": ("Typewriter", fx_typewriter), "assemble": ("Assembly", fx_assemble),
    "scramble": ("Decoding", fx_scramble), "scanline": ("Scan line", fx_scanline), "iris": ("Opening window", fx_iris), "tide": ("High tide", fx_tide),
    "cascade": ("Cascade", fx_cascade), "splitflap": ("Departure board", fx_splitflap), "radar": ("Radar sweep", fx_radar), "ripple": ("Ripples", fx_ripple),
    "surf": ("Surf", fx_surf), "checker": ("Squares", fx_checker), "interlace": ("Interlace", fx_interlace), "border": ("Drawn frame", fx_border),
    "terminal": ("Terminal", fx_terminal), "melt": ("Grow from below", fx_melt), "signal": ("Signal", fx_signal),
}
# What suits a page. Maximum Flair mixes in anything, now and then.
FITTING = {
    "overview": ("curtain", "surf", "wipe", "border"), "time": ("splitflap", "scroll", "interlace"), "power": ("wipe", "scanline", "melt"),
    "environment": ("surf", "melt", "cascade"), "probes": ("scanline", "cascade", "melt"), "navigation": ("radar", "iris", "ripple"),
    "voyage": ("tide", "surf", "slide"), "trip": ("slide", "tide", "shutters"), "mesh": ("ripple", "radar", "interlace"),
    "network": ("shutters", "assemble", "slide"), "health": ("scanline", "terminal", "scramble"), "captain": ("border", "typewriter", "curtain"),
    "weather": ("cascade", "surf", "checker"),
}
QUIET = ("wipe", "slide", "scroll", "curtain", "typewriter")


# --- Playing --------------------------------------------------------------------------

class Reel:
    """Steps (cells, seconds[, (face, text)]) by the clock. Looks like the
    Director's list of (end, frame), but makes a picture only when it is shown."""

    def __init__(self, steps, composer, now, react=None):
        self.steps, self.composer, self.react = iter(steps), composer, react
        self.end, self.cells, self.made = now, None, None
        self.pop()

    def pop(self, _=0):
        self.made = None
        step = next(self.steps, None)
        if step is None:
            self.cells = None
            return
        self.cells, self.end = step[0], self.end + step[1]
        if len(step) > 2 and step[2] and self.react:
            self.react(*step[2])

    def __bool__(self):
        return self.cells is not None

    def __getitem__(self, _):
        if self.made is None:
            self.made = self.cells if isinstance(self.cells, Frame) else self.composer.frame(self.cells)
        return self.end, self.made


def paced(steps, factor):
    for s in steps:
        yield (s[0], s[1] * factor, *s[2:])


class Flair:
    """One per Director. Holds no settings of its own: `s` comes with every call."""
    PLAIN, BIG = 0.75, 1.0                       # how long the plain page and the picture stay, of the page's time

    def __init__(self, rng=None, react=None):
        self.rng = rng or random.Random()
        self.react = react or (lambda face, text="", seconds=3.0: None)
        self.drew = None                         # the last frame that came from here
        self.skim = False                        # the preview passes over old times without drawing
        self.composer = Composer()
        self.trace = None                        # histories, refreshed by the daemon
        self.watch = None                        # what events are recognised by
        self.queue = collections.deque(maxlen=4)
        self.next_show = None
        self.bag, self.recent = [], collections.deque(maxlen=3)
        self.last = {}                           # event -> when last played
        self.reset()

    def reset(self):
        """Something else took the glass."""
        self.cells, self.stages, self.reel, self.page, self.turn_no = None, [], None, None, None

    # -- rules

    @staticmethod
    def level(d, s):
        """What may be shown now: "normal" while PirateBox has to save its strength."""
        if s["flair"] == "normal":
            return "normal"
        from piratebox_lcd_pages import battery, get
        pct, _, flow = battery(d)
        hot = get(d["sys"], "cpu_c", kind=float)
        if (pct is not None and pct < 25 and flow == "discharging") or (hot is not None and hot >= 78):
            return "normal"
        return s["flair"]

    @staticmethod
    def step(s, level):
        return max(0.1, STEP[level] * SPEED[s["fl_speed"]])

    # -- transitions

    def effect(self, page, level):
        fit = FITTING.get(page, QUIET)
        pool = [e for e in (fit if level == "max" else fit[:2] + QUIET[:3]) if e not in self.recent]
        if level == "max" and self.rng.random() < 0.35:
            pool = [e for e in EFFECTS if e not in self.recent]
        name = self.rng.choice(pool or list(EFFECTS))
        self.recent.append(name)
        return name

    def change(self, old, new, page, s, level, now, name=None):
        """A Reel from one picture to the next, or None."""
        if not s["fl_turns"] or s["fl_still"] or old is None or old == new:
            return None
        name = name or self.effect(page, level)
        steps = EFFECTS[name][1](old, new, random.Random(self.rng.random()), self.step(s, level))
        return Reel(steps, self.composer, now)

    # -- pages

    def turn(self, page, rows, d, s, level, now, seconds):
        """A new page: first its picture, then the familiar rows with every
        figure. -> how long it stays."""
        from piratebox_lcd_gauges import GAUGES, Look
        self.page, self.stages, self.reel = page, [], None
        makers = GAUGES.get(page, ()) if s["fl_big"] else ()
        look = Look(self, d, s, level)
        able = [m for m in makers if m(look) is not None]
        total = 0.0
        if able:
            many = able if level == "max" else able[:2]
            n = self.last.get("turn " + page, 0)
            self.last["turn " + page] = n + 1
            look.make = many[n % len(many)]
            total = max(6.0, seconds * self.BIG)
            self.stages.append((look, now + total))
        rest = max(4.0, seconds * self.PLAIN) if able else seconds
        self.stages.append((None, now + total + rest))
        first = self.stages[0][0]
        self.reel = self.change(self.cells, first.draw(0.0) if first else cells_of(rows), page, s, level, now, "signal" if self._heard(page) else None)
        return total + rest

    def _heard(self, page):
        """New mesh packets: the next page turn is a wave going out. Nothing is interrupted."""
        new, self.packets_new = getattr(self, "packets_new", False), False
        return new and page != "mesh" and self.rng.random() < 0.5

    def show(self, rows, d, s, level, now):
        """-> (frame, seconds until the next one)"""
        step = self.step(s, level)
        while self.reel and now >= self.reel[0][0]:
            self.reel.pop()
        if self.reel:
            self.cells = self.reel.cells
            return None if self.skim else self.reel[0][1], self.reel[0][0] - now
        if len(self.stages) > 1 and now >= self.stages[0][1]:
            self.stages.pop(0)
            self.reel = self.change(self.cells, cells_of(rows), self.page, s, level, now)
            if self.reel:
                return self.show(rows, d, s, level, now)
        look, until = self.stages[0] if self.stages else (None, now + 1)
        if self.skim:
            if look is not None and look.began is None:
                look.began = now
            self.cells = cells_of(rows) if look is None else look.draw(9.0)
            return None, until - now
        if look is None:
            cells, wait = cells_of(rows), 1.0
        else:
            look.d = d
            if look.began is None:
                look.began = now
            cells, wait = look.draw(9.0 if s["fl_still"] else now - look.began), 1.0 if s["fl_still"] else step
        self.cells = cells
        return self.composer.frame(cells), min(wait, until - now)

    # -- events and shows

    COOL = {"charger": 900, "fix": 1800, "trip": 5, "sync": 4 * 3600, "sunrise": 3600, "sunset": 3600, "days": 3600, "guest": 1200}

    def notice(self, d, now):
        """Compares with the last look; what was so before is no event."""
        from piratebox_lcd_pages import battery, get
        flow = battery(d)[2]
        g = get(d["esp"], "sensors", "gnss", kind=dict) or {}
        packets = get(d["prog"], "mesh_radio", "packets_1h", kind=float)
        up = get(d["sys"], "uptime_s", kind=float)
        sun = d.get("sun") or {}
        new = {"flow": flow, "fix": g.get("state") == "fix" if g.get("ok") is True else None, "trip": isinstance(d["trips"].get("trip"), dict) if d.get("trips_shown", True) else None,
               "sync": get(d["field"], "last_session", "ended_at", kind=float), "packets": packets, "days": None if up is None else int(up // 86400),
               "guests": get(d["status"], "wifi_clients", kind=float),
               **{k: None if sun.get(k) is None else d["now"] >= sun[k] for k in ("sunrise", "sunset")}}
        was, self.watch = self.watch, dict(self.watch or {}, **{k: v for k, v in new.items() if v is not None})
        if was is None:
            return
        seen = lambda k: was.get(k) is not None and new[k] is not None and was[k] != new[k]  # noqa: E731
        if seen("flow") and was["flow"] == "discharging":
            self._event("charger", now, d)
        if seen("fix"):
            if new["fix"]:
                if now - self.last.get("fix lost", -1e9) >= 60:
                    self._event("fix", now, d)
            else:
                self.last["fix lost"] = now
        if seen("trip"):
            self._event("trip", now, d, "trip-begins" if new["trip"] else "trip-ends")
        if seen("sync") and get(d["field"], "last_session", "result") == "complete" and (get(d["field"], "last_session", "bytes", kind=float) or 0) >= 1e5:
            self._event("sync", now, d)
        for k in ("sunrise", "sunset"):
            if seen(k) and new[k] and d["now"] - sun[k] < 900:
                self._event(k, now, d)
        if seen("days") and new["days"] in (1, 7, 30, 50, 100, 200, 365, 500, 730, 1000):
            self._event("days", now, d)
        if seen("guests") and was["guests"] == 0 and new["guests"] > 0:
            self._event("guest", now, d)
        if seen("packets"):
            self.packets_new = True

    def _event(self, kind, now, d, show=None):
        if now - self.last.get(kind, -1e9) < self.COOL[kind]:
            return
        self.last[kind] = now
        self.queue.append((now, show or kind))

    def due(self, d, s, level, now):
        """At a page change: (name, steps) of a show, or None."""
        from piratebox_lcd_shows import OFTEN, SHOWS, choose
        while self.queue and now - self.queue[0][0] > 600:
            self.queue.popleft()
        if not s["fl_events"] or s["fl_still"]:
            self.queue.clear()
        if self.queue:
            return self.make(self.queue.popleft()[1], d, s, level)
        span = OFTEN[level][s["fl_often"]]
        if self.next_show is None or self.next_show[1] != span:
            self.next_show = now + self.rng.uniform(*span), span
        if not s["fl_shows"] or s["fl_still"] or now < self.next_show[0]:
            return None
        self.next_show = now + self.rng.uniform(*span), span
        name = choose(self, d, level)
        return self.make(name, d, s, level) if name in SHOWS else None

    def pressing(self, s, now):
        """Trips were just started or ended by the operator: shown without waiting for the page to end."""
        return bool(self.queue) and s["fl_events"] and not s["fl_still"] and self.queue[0][1].startswith("trip") and now - self.queue[0][0] < 60

    def make(self, name, d, s, level, **more):
        from piratebox_lcd_shows import SHOWS
        level = level if level in STEP else "max"
        rng = random.Random(self.rng.random())
        return name, paced(SHOWS[name][2](d, rng, level == "max", **more), STEP[level] / STEP["max"] * SPEED[s["fl_speed"]])

    def pictures(self, page, d, s, seconds=6.0):
        """Every animated picture of a page, one after the other, or None."""
        from piratebox_lcd_gauges import GAUGES, Look
        d = {"sun": {}, "trace": {}} | d
        level = s["flair"] if s["flair"] in STEP else "flair"
        able = [m for m in GAUGES.get(page, ()) if m(Look(self, d, s, level)) is not None]
        if not able:
            return None
        step = self.step(s, level)

        def play():
            for make in able:
                look, t = Look(self, d, s, level), 0.0
                look.make = make
                while t < seconds:
                    yield look.draw(9.0 if s["fl_still"] else t), step
                    t += step
        return play()

    def dress(self, name, d, s, level, **more):
        """The bigger version of a familiar moment, or None."""
        show = {"hello": "boot" if s["fl_startup"] else None, "voyage": "voyage-ends" if more.get("ends") else "voyage-begins",
                "level-up": "level-up", "achievement": "achievement", "order": "achievement"}.get(name)
        if name == "heart" and level == "max" and s["fl_shows"] and self.rng.random() < 0.35:
            show = self.rng.choice(("hearts", "heartline"))         # the beating heart itself stays the rule
        if s["fl_still"] or show is None or (name != "hello" and not s["fl_events"]):
            return None
        more.pop("ends", None)
        return self.make(show, d, s, level, **more)[1]

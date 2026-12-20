#!/usr/bin/env python3
"""Drawing for the OLED's Flair (docs/OLED-FLAIR.md): a canvas, a face made of
numbers so that every expression can flow into every other, things to wear, and
ships, waves and creatures. Pure: pictures in, pictures out. No display, no files
but the font, no clock, no dice of its own.
"""
import math

from PIL import Image, ImageChops, ImageDraw, ImageFont

W, H = 128, 64
ON, OFF = 255, 0
FONTS = "/usr/share/fonts/truetype/dejavu/"
_fonts = {}


def font(size, bold=False):
    key = size, bold
    if key not in _fonts:
        try:
            _fonts[key] = ImageFont.truetype(FONTS + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSansMono.ttf"), size)
        except OSError:
            _fonts[key] = ImageFont.load_default()
    return _fonts[key]


def _pattern(test):
    img = Image.new("1", (W, H))
    img.putdata([ON if test(x, y) else OFF for y in range(H) for x in range(W)])
    return img


# Shades: how many dots are lit.
TONE = {1: _pattern(lambda x, y: x % 4 == (y % 2) * 2 and y % 2 == 0), 2: _pattern(lambda x, y: (x + (y // 2) * 2) % 4 == 0 and y % 2 == 0 or (x + 2 + (y // 2) * 2) % 4 == 1 and y % 2),
        4: _pattern(lambda x, y: (x + y) % 2 == 0)}


def mix(a, b, k):
    return a + (b - a) * k


def smooth(k):
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


def spring(k):
    """0 to 1 with a small overshoot."""
    k = max(0.0, min(1.0, k))
    return 1 - math.cos(k * math.pi * 2.2) * (1 - k) ** 2 if k < 1 else 1.0


def wobble(t, period=1.0, size=1.0, phase=0.0):
    return size * math.sin(2 * math.pi * (t / period + phase))


def place(points, x=0.0, y=0.0, size=1.0, turn=0.0, flip=False):
    """Points round (0, 0) -> turned (degrees, clockwise), sized, moved."""
    s, c = math.sin(math.radians(turn)), math.cos(math.radians(turn))
    out = []
    for px, py in points:
        px = (-px if flip else px) * size
        py *= size
        out.append((x + px * c - py * s, y + px * s + py * c))
    return out


class Canvas:
    def __init__(self, img=None):
        self.img = img or Image.new("1", (W, H))
        self.d = ImageDraw.Draw(self.img)

    def line(self, points, w=1, on=ON):
        self.d.line([tuple(p) for p in points], fill=on, width=w)
        return self

    def poly(self, points, fill=ON, edge=None):
        self.d.polygon([tuple(p) for p in points], fill=fill, outline=edge)
        return self

    def disc(self, x, y, r, on=ON, ry=None):
        ry = r if ry is None else ry
        if r >= 0.5:
            self.d.ellipse((x - r, y - ry, x + r, y + ry), fill=on)
        else:
            self.dot(x, y, on)
        return self

    def ring(self, x, y, r, w=1, on=ON, ry=None, inside=None):
        ry = r if ry is None else ry
        if r >= 1:
            self.d.ellipse((x - r, y - ry, x + r, y + ry), outline=on, width=w, fill=inside)
        else:
            self.dot(x, y, on)
        return self

    def arc(self, x, y, r, a, b, w=1, on=ON, ry=None):
        """Degrees, clockwise from three o'clock."""
        ry = r if ry is None else ry
        if r >= 1:
            self.d.arc((x - r, y - ry, x + r, y + ry), a, b, fill=on, width=w)
        return self

    def box(self, x, y, w, h, fill=None, edge=ON, r=0):
        if w > 0 and h > 0:
            box = (x, y, max(x, x + w - 1), max(y, y + h - 1))
            if r and w > 2 * r and h > 2 * r:
                self.d.rounded_rectangle(box, r, fill=fill, outline=edge)
            else:
                self.d.rectangle(box, fill=fill, outline=edge)
        return self

    def dot(self, x, y, on=ON):
        self.d.point((x, y), fill=on)
        return self

    def star(self, x, y, size=1):
        """0 a dot, 1 a small cross, 2 a twinkle"""
        self.dot(x, y)
        for i in range(1, size + 1):
            for a, b in ((i, 0), (-i, 0), (0, i), (0, -i)):
                self.dot(x + a, y + b)
        return self

    def text(self, x, y, words, size=9, anchor="la", on=ON, bold=False):
        self.d.text((x, y), words, font=font(size, bold), fill=on, anchor=anchor)
        return self

    def width(self, words, size=9, bold=False):
        return self.d.textlength(words, font=font(size, bold))

    def fit(self, x, y, words, sizes=(9,), room=W - 4, anchor="ma", bold=False):
        """The largest size that fits; the last one is cut."""
        for s in sizes:
            if self.width(words, s, bold) <= room:
                break
        while len(words) > 1 and self.width(words, s, bold) > room:
            words = words[:-1]
        return self.text(x, y, words, s, anchor, bold=bold)

    def shade(self, tone, draw, through=False):
        """What draw(canvas) covers, in grey. `through`: what is below stays visible."""
        mask = Canvas()
        draw(mask)
        if through:
            self.img.paste(ON, (0, 0), ImageChops.logical_and(mask.img, TONE[tone]))
        else:
            self.img.paste(TONE[tone], (0, 0), mask.img)
        return self

    def only(self, draw):
        """Keeps only what draw(canvas) covers."""
        mask = Canvas()
        draw(mask)
        self.img.paste(ImageChops.logical_and(self.img, mask.img))
        return self

    def sprite(self, rows, x, y, flip=False, black=True):
        """'#' lit, '.' black, ' ' see-through."""
        x, y = round(x), round(y)
        on, off = [], []
        for j, row in enumerate(rows):
            for i, ch in enumerate(row[::-1] if flip else row):
                if ch == "#":
                    on.append((x + i, y + j))
                elif ch == "." and black:
                    off.append((x + i, y + j))
        if off:
            self.d.point(off, fill=OFF)
        if on:
            self.d.point(on, fill=ON)
        return self


# --- The face ------------------------------------------------------------------------
# All numbers flow; words change half way. Measures in dots.
#   x y       the whole face        gap      between the eyes
#   ew eh     width, height of an eye        sq   2 round ... 6 square
#   ol or_    how far open, left and right   tilt  lids: + angry, - sad
#   cheek     lower lids: 1 = laughing       px py  gaze -1..1     pr  pupil
#   bl br     brow left, right: 0 none, else height above the eye; ba  + angry, - worried
#   mw mc mo  mouth: width, curve (+ smile), open; ms skew; mx my place
#   tongue teeth blush  0..1                 eye: ring solid robot bead     pupil: dot slit heart star swirl cross coin note
BASE = {"x": 0.0, "y": 0.0, "gap": 36.0, "ew": 20.0, "eh": 22.0, "sq": 2.0, "ol": 1.0, "or_": 1.0, "tilt": 0.0, "cheek": 0.0, "px": 0.0, "py": 0.0, "pr": 4.0,
        "bl": 0.0, "br": 0.0, "ba": 0.0, "mw": 20.0, "mc": 0.35, "mo": 0.0, "ms": 0.0, "mx": 0.0, "my": 0.0, "tongue": 0.0, "teeth": 0.0, "blush": 0.0, "wave": 0.0,
        "eye": "ring", "pupil": "dot"}
# Proportions: whole families of looks for the same expressions.
LOOKS = {
    "classic": {},
    "bright": {"eye": "solid", "ew": 19.0, "eh": 23.0, "pr": 5.0},
    "robot": {"eye": "robot", "ew": 22.0, "eh": 20.0, "sq": 6.0, "gap": 38.0},
    "bead": {"eye": "bead", "ew": 8.0, "eh": 13.0, "gap": 34.0, "mw": 13.0, "pr": 1.5},
    "tall": {"eye": "solid", "ew": 14.0, "eh": 29.0, "gap": 26.0, "pr": 4.0, "mw": 15.0},
    "wide": {"eye": "ring", "ew": 27.0, "eh": 20.0, "gap": 48.0, "pr": 5.0, "mw": 28.0},
    "owl": {"eye": "ring", "ew": 27.0, "eh": 28.0, "gap": 31.0, "pr": 7.0, "mw": 9.0},
    "visor": {"eye": "robot", "ew": 27.0, "eh": 11.0, "sq": 5.0, "gap": 33.0, "mw": 16.0},
    "cat": {"eye": "solid", "ew": 23.0, "eh": 19.0, "gap": 42.0, "pupil": "slit", "pr": 4.0, "mw": 14.0, "mshape": "cat"},
}
EXP = {
    "neutral": {"mc": 0.05}, "idle": {"mc": 0.4}, "blink": {"ol": 0.0, "or_": 0.0}, "look_left": {"px": -0.9}, "look_right": {"px": 0.9},
    "sleeping": {"ol": 0.0, "or_": 0.0, "mc": 0.1, "mw": 10}, "waking": {"ol": 0.45, "or_": 0.3, "bl": 6, "br": 7, "mo": 0.5, "mw": 10, "mc": 0},
    "happy": {"cheek": 0.45, "mc": 0.9, "mw": 28}, "excited": {"ol": 1.1, "or_": 1.1, "pr": 6, "bl": 6, "br": 6, "mo": 0.9, "mw": 20, "mc": 0.7},
    "surprised": {"ol": 1.15, "or_": 1.15, "pr": 3, "bl": 7, "br": 7, "mo": 0.7, "mw": 9, "mc": 0}, "confused": {"bl": 3, "br": 8, "ba": -2, "wave": 1, "mc": 0, "px": 0.3, "py": -0.3},
    "smug": {"ol": 0.5, "or_": 0.5, "bl": 2, "br": 6, "ms": 0.8, "mc": 0.35}, "ssh_watch": {"ol": 0.75, "or_": 0.75, "bl": 3, "br": 3, "ms": 0.6, "mc": 0.2, "px": 0.6},
    "royal_welcome": {"ol": 1.1, "or_": 1.1, "cheek": 0.2, "bl": 5, "br": 5, "mc": 1.0, "mw": 30}, "curious": {"px": -0.7, "py": -0.4, "ol": 1.1, "or_": 0.9, "bl": 7, "br": 3, "mo": 0.3, "mw": 8, "mc": 0},
    "content": {"ol": 0.55, "or_": 0.55, "cheek": 0.2, "mc": 0.5}, "watchful": {"ol": 0.35, "or_": 0.35, "bl": 2, "br": 2, "mc": 0},
    "wistful": {"ol": 0.6, "or_": 0.6, "tilt": -5, "py": 0.4, "mc": -0.2, "mw": 14}, "resolute": {"ol": 0.65, "or_": 0.65, "tilt": 4, "bl": 2, "br": 2, "ba": 3, "mc": 0.15},
    "skeptical": {"ol": 0.4, "or_": 0.95, "bl": 1, "br": 8, "ms": 0.6, "mc": -0.1}, "salty": {"bl": 3, "br": 3, "ba": 2, "ms": 0.9, "mc": 0.3}, "shipshape": {"cheek": 0.3, "bl": 5, "br": 5, "mc": 1.0, "mw": 28},
    "curiouser": {"ol": 0.8, "or_": 1.15, "bl": 2, "br": 8, "mo": 0.35, "mw": 9, "mc": 0, "px": 0.4}, "windswept": {"ol": 0.12, "or_": 0.12, "wave": 1, "mc": 0},
    # new ones
    "laugh": {"cheek": 1.0, "ol": 1.0, "or_": 1.0, "mo": 1.0, "mc": 0.8, "mw": 26, "tongue": 0.6}, "grin": {"cheek": 0.4, "mc": 0.8, "mw": 30, "mo": 0.55, "teeth": 1}, "beam": {"cheek": 0.8, "mc": 1.0, "mw": 24, "blush": 1},
    "love": {"pupil": "heart", "pr": 7, "mc": 0.9, "mw": 18, "blush": 1}, "starstruck": {"pupil": "star", "pr": 7, "mo": 0.8, "mw": 18, "mc": 0.7}, "dizzy": {"pupil": "swirl", "pr": 8, "wave": 1, "mc": 0, "mw": 16},
    "knocked_out": {"pupil": "cross", "pr": 6, "mo": 0.4, "mw": 14, "mc": -0.2, "tongue": 1}, "greedy": {"pupil": "coin", "pr": 7, "mc": 0.8, "mw": 24, "mo": 0.5, "teeth": 1},
    "musical": {"pupil": "note", "pr": 7, "mc": 0.5, "mo": 0.3, "mw": 10}, "bored": {"ol": 0.45, "or_": 0.45, "px": 0.6, "py": -0.6, "mc": -0.1, "mw": 16}, "deadpan": {"ol": 0.5, "or_": 0.5, "mc": 0.0, "mw": 14},
    "sad": {"ol": 0.75, "or_": 0.75, "tilt": -6, "bl": 4, "br": 4, "ba": -4, "mc": -0.6, "mw": 16, "py": 0.4}, "pout": {"tilt": 3, "ol": 0.7, "or_": 0.7, "mc": -0.5, "mw": 10, "blush": 1}, "worried": {"bl": 5, "br": 5, "ba": -4, "pr": 3, "wave": 0.7, "mc": -0.2, "mw": 16},
    "angry": {"ol": 0.75, "or_": 0.75, "tilt": 7, "bl": 1, "br": 1, "ba": 5, "mc": -0.5, "mw": 18, "teeth": 0}, "growl": {"ol": 0.7, "or_": 0.7, "tilt": 7, "bl": 1, "br": 1, "ba": 5, "mo": 0.4, "mw": 22, "mc": -0.2, "teeth": 1},
    "shock": {"ol": 1.2, "or_": 1.2, "pr": 2, "bl": 8, "br": 8, "mo": 1.0, "mw": 16, "mc": 0}, "sleepy": {"ol": 0.28, "or_": 0.22, "mc": 0.05, "mw": 10, "py": 0.5}, "yawn": {"ol": 0.08, "or_": 0.08, "cheek": 0.4, "mo": 1.25, "mw": 16, "mc": 0, "bl": 6, "br": 6, "ba": -2},
    "wink": {"ol": 1.0, "or_": 0.0, "cheek": 0.15, "mc": 0.8, "ms": 0.5, "mw": 22}, "silly": {"ol": 1.1, "or_": 0.6, "px": 0.5, "py": 0.5, "mc": 0.7, "mw": 20, "tongue": 1, "mo": 0.35}, "cross_eyed": {"mc": 0.3, "mo": 0.2, "mw": 12, "tongue": 1, "cross": 1},
    "thinking": {"px": 0.6, "py": -0.8, "bl": 3, "br": 6, "mx": 4, "mw": 10, "mc": -0.1, "ms": 0.5}, "focus": {"ol": 0.6, "or_": 0.6, "pr": 3, "bl": 1, "br": 1, "ba": 2, "mw": 8, "mc": 0}, "determined": {"tilt": 4, "ol": 0.8, "or_": 0.8, "mc": 0.2, "ms": 0.4, "bl": 1, "br": 1, "ba": 3},
    "whistle": {"mo": 0.35, "mw": 6, "mc": 0, "mx": 3, "px": 0.5, "py": -0.5, "ol": 0.85, "or_": 0.85}, "sing": {"ol": 0.1, "or_": 0.1, "cheek": 0.7, "mo": 0.9, "mw": 16, "mc": 0.2}, "dreamy": {"ol": 0.6, "or_": 0.6, "py": -0.7, "px": 0.3, "mc": 0.5, "blush": 1, "mw": 14},
    "sly": {"ol": 0.4, "or_": 0.4, "tilt": 2, "px": 0.9, "ms": 1.0, "mc": 0.5, "mw": 22}, "cool": {"ol": 0.55, "or_": 0.55, "ms": 0.6, "mc": 0.4, "mw": 18}, "awe": {"ol": 1.15, "or_": 1.15, "pr": 7, "mo": 0.6, "mw": 11, "mc": 0, "bl": 5, "br": 5},
    "peaceful": {"ol": 0.0, "or_": 0.0, "cheek": 0.8, "mc": 0.6, "mw": 14}, "tiny": {"ew": 9, "eh": 10, "pr": 2, "mw": 8, "gap": 26}, "gulp": {"pr": 2, "ol": 1.1, "or_": 1.1, "wave": 0.5, "mw": 10, "mc": -0.3, "bl": 6, "br": 6, "ba": -3},
}
NUMBERS = [k for k, v in BASE.items() if isinstance(v, float)] + ["cross"]


def pose(*parts, **more):
    """Names of expressions and dicts, later ones on top -> a complete pose."""
    p = dict(BASE)
    for x in (*parts, more):
        p.update(EXP.get(x, {}) if isinstance(x, str) else x)
    return p


def between(a, b, k):
    if k <= 0:
        return a
    if k >= 1:
        return b
    p = dict(b if k >= 0.5 else a)
    for n in NUMBERS:
        x, y = a.get(n, 0.0), b.get(n, 0.0)
        p[n] = x if x == y else mix(x, y, k)
    return p


def _pupil(c, x, y, r, shape, on):
    if shape == "heart":
        heart(c, x, y, r, on)
    elif shape == "star":
        c.poly([(x + (r if i % 2 == 0 else r * 0.42) * math.sin(i * math.pi / 5), y - (r if i % 2 == 0 else r * 0.42) * math.cos(i * math.pi / 5)) for i in range(10)], on)
    elif shape == "swirl":
        c.line([(x + i / 22 * r * math.cos(i * 0.62), y + i / 22 * r * math.sin(i * 0.62)) for i in range(23)], 1, on)
    elif shape == "cross":
        c.line([(x - r, y - r), (x + r, y + r)], 2, on).line([(x - r, y + r), (x + r, y - r)], 2, on)
    elif shape == "coin":
        c.ring(x, y, r, 1, on).line([(x, y - r + 3), (x, y + r - 3)], 2, on)
    elif shape == "note":
        c.disc(x - 2, y + 4, 2.6, on).line([(x, y + 4), (x, y - 5), (x + 4, y - 3)], 1, on)


SHAPES = ("heart", "star", "swirl", "cross", "coin", "note")


def eyes_at(p):
    """Centres of both eyes, and the top of the head."""
    cy = 27 + p["y"]
    return (64 + p["x"] - p["gap"] / 2, cy), (64 + p["x"] + p["gap"] / 2, cy), cy - p["eh"] / 2


def _eye(c, p, side):
    cx, cy = eyes_at(p)[0 if side < 0 else 1]
    w, h, n = p["ew"] / 2, p["eh"] / 2, p["sq"]
    open_ = p["ol"] if side < 0 else p["or_"]
    kind, cheek, tilt = p["eye"], p["cheek"], p["tilt"]
    px = p["px"] + (-side * 0.8 * p.get("cross", 0.0))
    if open_ > 1:
        w, h = w * (0.5 + open_ / 2), h * (0.4 + open_ * 0.6)
    if w < 1:
        return
    if open_ <= 0.14:                                  # shut: an arch when laughing, else a hanging lid
        bend = h * (0.55 if cheek > 0.5 else -0.3)
        c.line([(cx + u * w / 4, cy + 1 - bend * (1 - (u / 4) ** 2)) for u in range(-4, 5)], 2)
        return
    if kind in ("robot", "bead"):                      # the whole eye looks
        cx, cy = cx + px * 4, cy + p["py"] * 3

    def bounds(u, inset):
        ww, hh = w - inset, h - inset
        a = min(1.0, abs(u) / ww) if ww > 0 else 1.0
        y = hh * (1 - a ** n) ** (1 / n) - 0.2
        lid = cy - h + (1 - min(1.0, open_)) * 2 * h * 0.94 + tilt * (-side * u / w) + (0 if open_ >= 1 and not tilt else inset)
        low = cy + h - cheek * h * (0.75 + 0.65 * (1 - a * a)) - (inset if cheek else 0)
        return max(cy - y, lid), min(cy + y, low)

    def fill(inset, on):
        ww = w - inset
        for i in range(-int(ww), int(ww) + 1):
            a, b = bounds(i, inset)
            if b - a >= 0.5:
                c.d.line((cx + i, a, cx + i, b), fill=on)

    fill(0, ON)
    if kind in ("robot", "bead"):
        if p["pupil"] in SHAPES and open_ > 0.6:
            fill(2, OFF)
            _pupil(c, cx, cy, min(p["pr"], h - 2), p["pupil"], ON)
        elif kind == "bead" and w >= 3.5 and open_ > 0.7:
            c.disc(cx + 1, cy - h * 0.45, 1, OFF)
        return
    solid = kind == "solid"
    if not solid:
        fill(2, OFF)
    r = p["pr"]
    x, y = cx + px * max(0.0, w - r - 1.5), cy + p["py"] * max(0.0, h - r - 2)
    on = OFF if solid else ON
    if p["pupil"] in SHAPES and open_ > 0.6:
        if solid:
            fill(2, OFF)
        _pupil(c, cx, y, min(r, w - 2), p["pupil"], ON)
        return
    rx = r * 0.42 if p["pupil"] == "slit" else r
    ry = r * 1.9 if p["pupil"] == "slit" else r
    for i in range(-int(rx + 0.5), int(rx + 0.5) + 1):  # cut by the lids
        if abs(x + i - cx) > w - 2:
            continue
        a, b = bounds(x + i - cx, 2)
        half = ry * math.sqrt(max(0.0, 1 - (i / (rx + 0.5)) ** 2))
        a, b = max(a, y - half), min(b, y + half)
        if b >= a:
            c.d.line((x + i, a, x + i, b), fill=on)
    if r >= 4.5 and open_ > 0.5:
        c.box(round(x + r * 0.2), round(y - r * 0.6), 2, 2, None, ON if solid else OFF)


def mouth_at(p):
    return 64 + p["x"] + p["mx"], 27 + p["y"] + max(17.0, p["eh"] * 0.5 + 8) + p["my"]


def _mouth(c, p):
    x, y = mouth_at(p)
    w, curve, wide = max(2.0, p["mw"] / 2), p["mc"] * 7, p["mo"] * 13
    if p.get("mshape") == "cat" and wide < 2 and not p["wave"]:
        for s in (-1, 1):
            c.arc(x + s * w / 2, y - 1, w / 2, 0, 180, 2, ry=3 + curve / 3)
        return
    steps = max(4, int(w / 2))
    top, low = [], []
    for i in range(-steps, steps + 1):
        u = i / steps
        yy = y + curve * (1 - u * u) - curve * 0.55 - p["ms"] * 3 * u + p["wave"] * 2.2 * math.sin(u * 7)
        if wide >= 2:
            lift = wide * math.sqrt(max(0.0, 1 - u * u))
            top.append((x + u * w, yy - lift * 0.35 + curve * 0.5 * (u * u - 0.5)))
            low.append((x + u * w, yy + lift * 0.65))
        else:
            top.append((x + u * w, yy))
    if wide < 2:
        c.line(top, 2)
    else:
        c.poly(top + low[::-1], OFF)
        if p["teeth"] > 0.5:
            c.poly(top + low[::-1], ON)
            mid = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(top, low)]
            c.line(mid, 1, OFF)
            for i in range(2, len(top) - 1, 3):
                c.line([top[i], low[i]], 1, OFF)
        elif p["tongue"] > 0.3 and wide > 6:
            c.disc(x, low[steps][1] - 2, w * 0.45, ON, 2.5)
        c.line(top + low[::-1] + top[:1], 2 if w > 5 else 1)
    if p["tongue"] > 0.3 and (wide <= 6):
        ty = (low or top)[steps][1]
        c.poly([(x + 1, ty), (x + 8, ty - 1), (x + 8, ty + 4 * p["tongue"]), (x + 5, ty + 6 * p["tongue"]), (x + 1, ty + 4 * p["tongue"])], ON)
        c.line([(x + 4.5, ty + 1), (x + 4.5, ty + 3)], 1, OFF)


def face(c, p):
    for side in (-1, 1):
        _eye(c, p, side)
        lift = p["bl"] if side < 0 else p["br"]
        if lift > 0.4:
            ex, ey = eyes_at(p)[0 if side < 0 else 1]
            w, y = p["ew"] * 0.46, ey - p["eh"] / 2 - 1 - lift * 0.8
            c.line([(ex - side * w, y + p["ba"]), (ex + side * w, y - p["ba"] * 0.5 + (0 if p["ba"] else 1))], 2)
        if p["blush"] > 0.5:
            ex, ey = eyes_at(p)[0 if side < 0 else 1]
            for i in range(3):
                bx, by = ex + side * p["ew"] * 0.35 + i * 3 - 3, ey + p["eh"] / 2 + 4
                c.line([(bx, by + 2), (bx + 1.5, by - 1)])
    _mouth(c, p)
    return c


# --- Small things ------------------------------------------------------------------------

def heart(c, x, y, r, on=ON):
    h = r / 2
    c.disc(x - h, y - h * 0.6, h + 0.3, on).disc(x + h, y - h * 0.6, h + 0.3, on)
    return c.poly([(x - r, y - h * 0.3), (x + r, y - h * 0.3), (x, y + r)], on)


def note(c, x, y, double=False):
    c.disc(x, y, 1.8)
    c.line([(x + 2, y), (x + 2, y - 8), (x + (8 if double else 5), y - (9 if double else 6))])
    if double:
        c.disc(x + 6, y - 1, 1.8).line([(x + 8, y - 1), (x + 8, y - 9)])
    return c


def zzz(c, x, y, t, n=3):
    for i in range(n):
        k = (t * 0.35 + i / n) % 1
        c.text(x + k * 22 + wobble(t, 2.2, 2, i / 3), y - k * 24, "z" if k < 0.5 else "Z", 9 if k < 0.6 else 11)
    return c


def bubble(c, x, y, w, h, towards=None, dots=True):
    """A thought bubble, black inside."""
    for dx, dy, r in ((-0.3, 0.1, 0.42), (0.3, 0.1, 0.42), (0, -0.2, 0.5), (-0.15, 0.25, 0.4), (0.2, 0.25, 0.4)):
        c.disc(x + dx * w, y + dy * h, r * w * 0.62 + 1, ON, r * h * 0.8 + 1)
    for dx, dy, r in ((-0.3, 0.1, 0.42), (0.3, 0.1, 0.42), (0, -0.2, 0.5), (-0.15, 0.25, 0.4), (0.2, 0.25, 0.4)):
        c.disc(x + dx * w, y + dy * h, r * w * 0.62, OFF, r * h * 0.8)
    if dots and towards:
        for k, r in ((0.45, 2), (0.75, 1)):
            c.ring(mix(x, towards[0], k) , mix(y + h * 0.5, towards[1], k), r)
    return c


def speech(c, words, x, y, size=9, left=None):
    """A speech balloon with its tip at (x, y), above it."""
    w = c.width(words, size) + 7
    x0 = max(1, min(W - w - 1, x - w / 2 if left is None else left))
    h = size + 5
    c.box(x0, y - h - 5, w, h, OFF, ON, 3)
    c.poly([(x - 3, y - 6), (x + 3, y - 6), (x, y)], OFF).line([(x - 3, y - 6), (x, y), (x + 3, y - 6)])
    return c.text(x0 + 4, y - h - 4, words, size)


GULL = (("  ##     ##  ", " #  #   #  # ", "#    # #    #", "      #      "), ("             ", " ###     ### ", "#   ## ##   #", "      #      "), ("      #      ", "  #######    ", " ##  #  ##   ", "#         ## "))
CRAB = (("##     ##", "# #   # #", " ##   ## ", "  #####  ", " #.###.# ", " ####### ", "# # # # #", "#       #"), (" ##   ## ", "# #   # #", " ##   ## ", "  #####  ", " #.###.# ", " ####### ", " # # # # ", "#  # #  #"))
FISH = ("  ####   #", " #   ## ##", "# #   ### ", "#      ## ", " #   ## ##", "  ####   #")
FISH2 = ("   ###    ", " #######  #", "#.###### ##", "########### ", " ####### ##", "   ###    #")
TURTLE = ("     ######      ", "   ##..##..##    ", "  #..####..#### # ", " ################.#", "  ############ ## ", "  ##       ##    ", " ##         ##   ")
ANCHOR = ("    ###    ", "    # #    ", "    ###    ", "     #     ", "  #######  ", "     #     ", "     #     ", "#    #    #", "##   #   ##", "#    #    #", " ##  #  ## ", "   #####   ")
SKULL = ("   #######   ", "  #########  ", " ########### ", " #...###...# ", " #...###...# ", " #...###...# ", " #####.##### ", "  ###...###  ", "   #######   ", "   #.#.#.#   ", "   #.#.#.#   ")
PARROT = ("    ####     ", "   ######    ", "  ###.####   ", " #.######    ", " ## ######   ", "  # #######  ", "    ###.###  ", "    ##.####  ", "    ##.####  ", "     ######  ", "      ####   ", "      # ###  ", "     ## ###  ", "         ##  ", "          ## ", "           # ")
CAT = ("#  #          ", "####          ", "#.#.#       ##", "#####        #", " ##########  #", "  ########## #", "  ###########", "  ##########  ", "  # #    # #  ", "  # #    # #  ")
KEY = (" ###       ", "#   #######", "#   # # # #", " ###    # #")
BOTTLE = ("   ##   ", "   ##   ", "  #..#  ", " #....# ", " #.##.# ", " #.##.# ", " #.##.# ", " #....# ", "  ####  ")


def gull(c, x, y, t, size=0):
    return c.sprite(GULL[int(t * 4) % 3 if int(t / 3) % 2 == 0 else 1], x - 6, y)


def crab(c, x, y, t):
    return c.sprite(CRAB[int(t * 5) % 2], x - 4, y)


def fish(c, x, y, t=0.0, left=True, big=False):
    return c.sprite(FISH2 if big else FISH, x - 5, y - 3 + wobble(t, 1.3, 1), flip=not left)


def skull(c, x, y, bones=True):
    if bones:
        for s in (-1, 1):
            c.line([(x - 12 * s, y + 3), (x + 12 * s, y + 11)], 2)
    return c.sprite(SKULL, x - 6, y - 6)


def coin(c, x, y, r, turn):
    """turn 0..1: edge on at a quarter and three quarters"""
    w = abs(math.cos(turn * 2 * math.pi)) * r
    if w < 1.2:
        return c.line([(x, y - r), (x, y + r)], 2)
    c.ring(x, y, w, 1, ry=r, inside=OFF)
    if w > r * 0.5:
        c.line([(x, y - r * 0.45), (x, y + r * 0.45)], 2 if r > 5 else 1)
    return c


# --- Things to wear ---------------------------------------------------------------------------------
# f(canvas, x, y, t, pose): (x, y) is the middle of the top of the head.

def _tricorne(c, x, y, t, p):
    c.poly([(x - 30, y - 1), (x - 22, y - 9), (x - 11, y - 11), (x, y - 15), (x + 11, y - 11), (x + 22, y - 9), (x + 30, y - 1), (x + 15, y - 4), (x, y - 2), (x - 15, y - 4)], ON)
    c.line([(x - 24, y - 4), (x - 10, y - 8), (x, y - 6), (x + 10, y - 8), (x + 24, y - 4)], 1, OFF)


def _captain(c, x, y, t, p):
    c.poly([(x - 27, y), (x - 20, y - 12), (x, y - 17), (x + 20, y - 12), (x + 27, y)], OFF, ON)
    c.line([(x - 27, y), (x, y - 4), (x + 27, y)], 2)
    c.disc(x, y - 10, 3).dot(x - 1, y - 10, OFF).dot(x + 1, y - 10, OFF).line([(x - 6, y - 7), (x + 6, y - 5)]).line([(x - 6, y - 5), (x + 6, y - 7)])


def _bandana(c, x, y, t, p):
    c.poly([(x - 28, y + 3), (x - 20, y - 8), (x, y - 12), (x + 20, y - 8), (x + 28, y + 3), (x, y - 2)], ON)
    for i in (-16, -6, 5, 15):
        c.disc(x + i, y - 5 + abs(i) / 8, 1, OFF)
    f = wobble(t, 0.9, 2)
    c.poly([(x + 27, y + 1), (x + 37, y - 3 + f), (x + 36, y + 2 + f)], ON).poly([(x + 27, y + 2), (x + 34, y + 9 + f), (x + 30, y + 10)], ON)


def _crown(c, x, y, t, p):
    c.poly([(x - 14, y - 2), (x - 16, y - 13), (x - 8, y - 7), (x, y - 16), (x + 8, y - 7), (x + 16, y - 13), (x + 14, y - 2)], OFF, ON)
    c.line([(x - 14, y - 4), (x + 14, y - 4)])
    for i, dx in enumerate((-16, 0, 16)):
        c.star(x + dx, y - (15 if dx else 18), int(t * 2 + i) % 3 == 0)


def _sailor(c, x, y, t, p):
    c.box(x - 14, y - 8, 29, 7, OFF, ON, 2).poly([(x - 13, y - 8), (x - 17, y - 14), (x, y - 17), (x + 17, y - 14), (x + 13, y - 8)], ON)
    c.line([(x + 14, y - 4), (x + 21, y + 1 + wobble(t, 1, 1)), (x + 24, y + 6)])


def _wool(c, x, y, t, p):
    c.d.pieslice((x - 20, y - 14, x + 20, y + 14), 180, 360, fill=OFF, outline=ON)
    for dx in (-12, -4, 4, 12):
        c.line([(x + dx, y - 10 + abs(dx) / 4), (x + dx, y - 3)])
    c.box(x - 21, y - 2, 43, 5, OFF, ON, 2).disc(x, y - 16 + wobble(t, 1.4, 0.8), 3)


def _tophat(c, x, y, t, p):
    c.box(x - 11, y - 17, 23, 15, ON, ON).line([(x - 11, y - 6), (x + 11, y - 6)], 2, OFF).line([(x - 19, y - 2), (x + 19, y - 2)], 2)


def _santa(c, x, y, t, p):
    f = wobble(t, 1.2, 2)
    c.poly([(x - 18, y - 3), (x - 4, y - 16), (x + 16, y - 13), (x + 28, y - 4 + f), (x + 15, y - 7), (x + 17, y - 3)], OFF, ON)
    c.box(x - 21, y - 3, 42, 5, ON, ON, 2).disc(x + 29, y - 3 + f, 3)


def _witch(c, x, y, t, p):
    c.poly([(x - 11, y - 4), (x - 2, y - 15), (x + 8, y - 18), (x + 5, y - 12), (x + 11, y - 4)], ON).d.ellipse((x - 24, y - 5, x + 24, y + 1), fill=ON)
    c.line([(x - 9, y - 6), (x + 9, y - 6)], 1, OFF)


def _party(c, x, y, t, p):
    c.poly([(x - 8, y - 2), (x + 8, y - 2), (x, y - 17)], OFF, ON).line([(x - 5, y - 6), (x + 6, y - 5)]).line([(x - 3, y - 11), (x + 3, y - 10)])
    c.star(x, y - 18, 1 + int(t * 3) % 2)


def _propeller(c, x, y, t, p):
    c.d.pieslice((x - 17, y - 10, x + 17, y + 10), 180, 360, fill=OFF, outline=ON)
    c.arc(x, y, 6, 180, 360, ry=10).line([(x, y - 10), (x, y - 14)])
    w = abs(math.cos(t * 9)) * 13 + 1
    c.line([(x - w, y - 15), (x + w, y - 15)], 2)


def _headphones(c, x, y, t, p):
    l, r, _ = eyes_at(p)
    wide = p["gap"] / 2 + p["ew"] / 2 + 5
    c.arc(x, y + 8, wide, 180, 360, 2, ry=16)
    for s in (-1, 1):
        c.box(x + s * wide - 3, l[1] - 7, 7, 15, ON, ON, 2)


def _halo(c, x, y, t, p):
    c.ring(x, y - 9 + wobble(t, 2.4, 1.2), 16, 1, ry=3)


def _souwester(c, x, y, t, p):
    c.poly([(x - 28, y + 3), (x - 15, y - 4), (x - 12, y - 13), (x + 12, y - 13), (x + 15, y - 4), (x + 28, y + 3), (x, y - 1)], OFF, ON).line([(x - 15, y - 4), (x + 15, y - 4)])


def _antenna(c, x, y, t, p):
    c.line([(x, y - 2), (x + wobble(t, 1.1, 2), y - 11)], 1)
    top = x + wobble(t, 1.1, 2)
    c.disc(top, y - 12, 2)
    for s in ((-40, 40), (140, 220)):
        c.arc(top, y - 12, 5 + int(t * 3) % 3 * 3, *s)


def _flower(c, x, y, t, p):
    x, y = x + p["gap"] / 2 + 8, y - 1
    for i in range(5):
        a = i * 1.257 + wobble(t, 3, 0.2)
        c.disc(x + 4 * math.cos(a), y + 4 * math.sin(a), 2.4)
    c.disc(x, y, 1.6, OFF)


def _crabhat(c, x, y, t, p):
    crab(c, x + wobble(t, 3, 10), y - 9, t)


def _nightcap(c, x, y, t, p):
    f = wobble(t, 3.2, 1.5)
    c.poly([(x - 17, y - 1), (x - 8, y - 12), (x + 8, y - 13), (x + 25, y - 1 + f), (x + 12, y - 6), (x + 17, y - 1)], OFF, ON).line([(x - 17, y - 1), (x + 17, y - 1)], 2).disc(x + 26, y + f, 2)
    c.line([(x - 8, y - 10), (x - 4, y - 3)]).line([(x + 2, y - 12), (x + 5, y - 3)])


def _feather(c, x, y, t, p):
    _tricorne(c, x, y, t, p)
    f = wobble(t, 1.6, 2)
    c.line([(x + 12, y - 9), (x + 20, y - 14), (x + 30, y - 15 + f)], 2).line([(x + 18, y - 12), (x + 27, y - 10 + f)])


def _helmet(c, x, y, t, p):
    """A diver's: the whole head."""
    c.ring(x, 33 + p["y"], 37, 2, ry=30).line([(x - 8, 2 + p["y"]), (x + 8, 2 + p["y"])], 3)
    for i in range(3):
        k = (t * 0.4 + i / 3) % 1
        c.ring(x + 44 + 3 * math.sin(t * 2 + i), 40 - k * 38, 1 + k * 2)


def _eyepatch(c, x, y, t, p):
    (lx, ly), (rx, ry), _ = eyes_at(p)
    w, h = p["ew"] / 2 + 2, p["eh"] / 2 + 1
    c.box(rx - w - 1, ry - h - 1, 2 * w + 3, 2 * h + 3, OFF, OFF)
    c.poly([(rx - w, ry - h * 0.5), (rx + w, ry - h * 0.5), (rx + w * 0.7, ry + h * 0.6), (rx, ry + h), (rx - w * 0.7, ry + h * 0.6)], ON)
    c.line([(rx - w, ry - h * 0.5), (lx - p["ew"] * 0.6, ly - h - 4)]).line([(rx + w, ry - h * 0.5), (rx + w + 8, ry - h * 0.8)])


def _monocle(c, x, y, t, p):
    _, (rx, ry), _ = eyes_at(p)
    r = max(p["ew"], p["eh"]) / 2 + 3
    c.ring(rx, ry, r).line([(rx + r * 0.7, ry + r * 0.7), (rx + r * 0.9 + wobble(t, 1.8, 1), ry + r + 10)])


def _sunglasses(c, x, y, t, p):
    for ex, ey in eyes_at(p)[:2]:
        w, h = max(11, p["ew"] * 0.55), max(9, p["eh"] * 0.4)
        c.poly([(ex - w, ey - h), (ex + w, ey - h), (ex + w * 0.85, ey + h * 0.5), (ex + w * 0.3, ey + h), (ex - w * 0.3, ey + h), (ex - w * 0.85, ey + h * 0.5)], ON)
        g = (t * 14) % 60 - 8
        if -w < g - 2 and g + 4 < w:
            c.line([(ex + g, ey - h + 2), (ex + g - 5, ey + h - 3)], 2, OFF)
    (lx, ly), (rx, _), _ = eyes_at(p)
    c.line([(lx, ly - 7), (rx, ly - 7)], 2)


def _glasses(c, x, y, t, p):
    (lx, ly), (rx, ry), _ = eyes_at(p)
    r = min(p["gap"] / 2 - 2, max(p["ew"], p["eh"]) / 2 + 3)
    c.ring(lx, ly, r).ring(rx, ry, r).line([(lx + r, ly), (rx - r, ry)]).line([(lx - r, ly), (lx - r - 6, ly - 3)]).line([(rx + r, ry), (rx + r + 6, ry - 3)])


def _moustache(c, x, y, t, p):
    mx, my = mouth_at(p)
    f = wobble(t, 1.3, 1)
    for s in (-1, 1):
        c.poly([(mx, my - 5), (mx + s * 8, my - 7), (mx + s * 15, my - 3), (mx + s * 21, my - 8 + f), (mx + s * 17, my), (mx + s * 7, my - 1)], ON)


def _beard(c, x, y, t, p):
    mx, my = mouth_at(p)
    pts = [(mx - 26, my - 9), (mx - 22, my + 4), (mx - 12, my + 12), (mx, my + 15), (mx + 12, my + 12), (mx + 22, my + 4), (mx + 26, my - 9), (mx + 12, my - 4), (mx, my - 6), (mx - 12, my - 4)]
    c.shade(4, lambda m: m.poly(pts)).disc(mx, my + 1, 8, OFF, 4)
    _mouth(c, p)


def _earring(c, x, y, t, p):
    (lx, ly), _, _ = eyes_at(p)
    c.ring(lx - p["ew"] / 2 - 7 + wobble(t, 1.5, 1), ly + 11, 4, 2)


def _pipe(c, x, y, t, p):
    mx, my = mouth_at(p)
    c.line([(mx + 6, my + 1), (mx + 17, my + 4)], 2).box(mx + 16, my - 3, 8, 9, ON, ON, 2)
    for i in range(3):
        k = (t * 0.3 + i / 3) % 1
        c.ring(mx + 20 + wobble(t, 2, 3, i / 3), my - 6 - k * 30, 1 + k * 3)


def _scarf(c, x, y, t, p):
    mx, my = mouth_at(p)
    y0 = min(57, my + 9)
    c.box(mx - 28, y0, 56, 6, ON, ON, 3)
    f = wobble(t, 1.1, 2)
    c.poly([(mx + 14, y0 + 3), (mx + 22, y0 + 3), (mx + 27 + f, 66), (mx + 18 + f, 66)], ON)
    for i in range(-24, 25, 6):
        c.line([(mx + i, y0 + 1), (mx + i + 2, y0 + 4)], 1, OFF)


def _shoulder_parrot(c, x, y, t, p):
    c.sprite(PARROT, 112 + p["x"] * 0.5, 44 + (int(t * 1.5) % 4 == 0), flip=False)


def _snorkel(c, x, y, t, p):
    (lx, ly), (rx, ry), _ = eyes_at(p)
    r, h = p["ew"] / 2 + 4, p["eh"] / 2 + 3
    c.box(lx - r, ly - h, rx - lx + 2 * r, 2 * h, None, ON, 6).line([(rx + r + 3, ly - 22), (rx + r + 3, ly + 14), (rx + 4, ly + 22)], 2)


WEAR = {
    "bandana": ("Bandana", _bandana, None), "tricorne": ("Tricorne", _tricorne, None), "eyepatch": ("Eyepatch", _eyepatch, None), "sailor": ("Sailor's cap", _sailor, None),
    "wool": ("Woolly hat", _wool, None), "glasses": ("Reading glasses", _glasses, None), "sunglasses": ("Sunglasses", _sunglasses, None), "flower": ("Flower", _flower, None),
    "headphones": ("Headphones", _headphones, None), "nightcap": ("Nightcap", _nightcap, None), "souwester": ("Sou'wester", _souwester, None), "moustache": ("Moustache", _moustache, None),
    "scarf": ("Scarf", _scarf, None), "party": ("Party hat", _party, None),
    "earring": ("Gold earring", _earring, ("level", 4)), "monocle": ("Monocle", _monocle, ("level", 6)), "propeller": ("Propeller cap", _propeller, ("level", 8)), "antenna": ("Antenna", _antenna, ("mesh", 25)),
    "captain": ("Captain's hat", _captain, ("level", 10)), "pipe": ("Soap bubble pipe", _pipe, ("orders", 5)), "parrot": ("Parrot on the shoulder", _shoulder_parrot, ("voyages", 3)),
    "snorkel": ("Snorkel", _snorkel, ("level", 14)), "beard": ("Sea beard", _beard, ("days", 45)), "tophat": ("Top hat", _tophat, ("level", 18)), "feather": ("Feathered hat", _feather, ("level", 22)),
    "crabhat": ("Crab as a hat", _crabhat, ("voyages", 12)), "helmet": ("Diving helmet", _helmet, ("level", 26)), "crown": ("Crown", _crown, ("level", 30)), "halo": ("Halo", _halo, ("days", 180)),
    "santa": ("Red and white hat", _santa, ("season", "christmas")), "witch": ("Witch's hat", _witch, ("season", "spooks")),
}
TALL = ("captain", "tricorne", "feather", "crown", "sailor", "wool", "tophat", "santa", "witch", "party", "propeller", "antenna", "halo", "crabhat", "nightcap", "souwester", "bandana")


def wear(c, names, p, t):
    for n in names:
        if n in WEAR:
            _, _, top = eyes_at(p)
            WEAR[n][1](c, 64 + p["x"], top - (2 if p["bl"] < 0.4 else 4), t, p)
    return c


# --- The sea and what is on it ------------------------------------------------------------------------

def sea(c, t, y=46, height=2.5, length=32, speed=12.0, fill=True, flecks=True, w=1):
    pts = [(x, y + height * math.sin((x + t * speed) * 2 * math.pi / length) + height * 0.4 * math.sin((x - t * speed * 0.6) * 2 * math.pi / (length * 0.61))) for x in range(-4, W + 5, 4)]
    if fill:
        c.poly(pts + [(W + 4, H), (-4, H)], OFF)
    c.line(pts, w)
    if flecks:
        for i in range(9):
            fx = (i * 47 - t * speed * (0.5 + i % 3 * 0.25)) % (W + 16) - 8
            fy = y + 5 + (i * 7) % max(1, int(H - y - 4))
            if fy < H:
                c.line([(fx, fy), (fx + 3 + i % 4, fy)])
    return c


def wave_y(x, t, y=46, height=2.5, length=32, speed=12.0):
    return y + height * math.sin((x + t * speed) * 2 * math.pi / length)


def ship(c, x, y, t=0.0, size=1.0, turn=0.0, flip=False, sails=True, flag=True, dark=False):
    """(x, y): middle of the waterline. 40 wide, 36 high."""
    at = lambda pts: place(pts, x, y, size, turn, flip)  # noqa: E731
    c.poly(at([(-19, -8), (-15, 1), (14, 1), (21, -11), (12, -8), (-12, -8), (-14, -12), (-20, -12)]), OFF if dark else ON, ON)
    if not dark:
        for px in (-8, -1, 6):
            c.dot(*at([(px, -4)])[0], OFF)
    for mx, h in ((-7, 30), (6, 33)):
        c.line(at([(mx, -8), (mx, -h)]))
        if sails:
            b = 3 + wobble(t, 2.5, 0.8, mx / 9)
            for top, low, half in ((-h + 3, -h + 11, 5), (-h + 13, -12, 7)):
                c.poly(at([(mx - half, top), (mx + half, top), (mx + half + b, (top + low) / 2), (mx + half, low), (mx - half, low), (mx - half + b, (top + low) / 2)]), OFF if dark else ON, ON)
        else:
            c.line(at([(mx - 6, -h + 4), (mx + 6, -h + 4)]))
    c.line(at([(20, -11), (28, -16)])).line(at([(28, -16), (6, -32)]))
    if flag:
        f = wobble(t, 0.8, 1.5)
        c.poly(at([(6, -38), (-1, -38 + f), (-1, -34 + f), (6, -34)]), ON).line(at([(6, -33), (6, -38)]))
    return c


def rowboat(c, x, y, t, turn=0.0):
    at = lambda pts: place(pts, x, y, 1, turn)  # noqa: E731
    return c.poly(at([(-16, -5), (-11, 3), (11, 3), (16, -5)]), OFF, ON).line(at([(-14, -3), (14, -3)]))


def island(c, x, y, t, palm=True):
    c.d.pieslice((x - 26, y - 8, x + 26, y + 10), 180, 360, fill=OFF, outline=ON)
    c.shade(1, lambda m: m.d.pieslice((x - 24, y - 6, x + 24, y + 10), 180, 360, fill=ON), True)
    if palm:
        sway = wobble(t, 4, 2)
        top = (x + 8 + sway, y - 31)
        c.line([(x + 2, y - 7), (x + 3, y - 18), top], 2)
        for a, n in ((-160, 13), (-115, 9), (-60, 10), (-15, 13), (165, 10), (25, 9)):
            a = math.radians(a + sway)
            mid = top[0] + n * 0.6 * math.cos(a), top[1] + n * 0.6 * math.sin(a) - 2
            end = top[0] + n * math.cos(a), top[1] + n * math.sin(a) + 4
            c.line([top, mid, end], 2)
        c.disc(top[0] + 1, top[1] + 3, 1.5)
    return c


def moon(c, x, y, r, phase):
    """phase 0 new .. 0.5 full .. 1 new, as seen from the north"""
    c.ring(x, y, r) if phase < 0.03 or phase > 0.97 else None
    k = math.cos(2 * math.pi * phase)
    for j in range(-int(r), int(r) + 1):
        half = math.sqrt(max(0, r * r - j * j))
        a, b = (half * k, half) if phase < 0.5 else (-half, -half * k)
        if b - a >= 1:
            c.d.line((x + a, y + j, x + b, y + j), fill=ON)
    if 0.2 < phase < 0.8 and r > 6:
        s = 1 if phase < 0.5 else -1
        for dx, dy, q in ((0.45, -0.3, 0.14), (0.3, 0.35, 0.18), (0.65, 0.1, 0.09)):
            c.disc(x + s * dx * r, y + dy * r, q * r, OFF)
    return c


def sun(c, x, y, r, t, rays=8, reach=5):
    c.disc(x, y, r)
    for i in range(rays):
        a = i * 2 * math.pi / rays + t * 0.25
        n = reach + (i % 2) * 2 + wobble(t, 2, 1, i / rays)
        c.line([(x + (r + 2) * math.cos(a), y + (r + 2) * math.sin(a)), (x + (r + 2 + n) * math.cos(a), y + (r + 2 + n) * math.sin(a))])
    return c


def cloud(c, x, y, size=1.0, dark=False):
    parts = ((-9, 2, 6), (0, -1, 8), (9, 2, 6))
    for dx, dy, r in parts:
        c.disc(x + dx * size, y + dy * size, r * size)
    if not dark:
        for dx, dy, r in parts:
            c.disc(x + dx * size, y + dy * size, r * size - 1, OFF)
        c.box(x - 14 * size, y + 4 * size, 28 * size, 5 * size, OFF, OFF).line([(x - 13 * size, y + 4 * size), (x + 13 * size, y + 4 * size)])
    else:
        c.box(x - 16 * size, y + 5 * size, 32 * size, 5 * size, OFF, OFF)
    return c


def rain(c, t, n=24, slant=3, below=None, seed=0):
    for i in range(n):
        x = (i * 53 + seed * 17) % (W + 20) - 4
        y = (i * 29 + t * (70 + i % 5 * 9)) % ((below or H) + 8) - 8
        c.line([(x - y * slant / 12, y), (x - (y + 5) * slant / 12, y + 5)])
    return c


def snow(c, t, n=22):
    for i in range(n):
        x = (i * 41 + wobble(t, 4 + i % 3, 4, i / 7)) % W
        y = (i * 23 + t * (7 + i % 4 * 2)) % (H + 4) - 2
        c.star(x, y, 1 if i % 4 == 0 else 0)
    return c


def stars(c, t, n=20, below=40, seed=1, skip=None):
    for i in range(n):
        x, y = (i * 61 + seed * 37) % W, (i * i * 7 + i * 13 + seed * 11) % below
        if skip and skip(x, y):
            continue
        k = (t * 0.5 + i * 0.37) % 1
        if k > 0.12:
            c.star(x, y, 1 if i % 6 == 0 and k > 0.6 else 0)
    return c


def chest(c, x, y, lid=0.0, t=0.0):
    """lid 0 shut .. 1 open"""
    c.box(x - 16, y - 12, 33, 13, OFF, ON).line([(x - 16, y - 8), (x + 16, y - 8)])
    for dx in (-10, 10):
        c.line([(x + dx, y - 12), (x + dx, y)], 2)
    if lid < 0.15:
        c.d.pieslice((x - 16, y - 22, x + 16, y - 2), 180, 360, fill=OFF, outline=ON)
        c.box(x - 2, y - 14, 5, 6, ON, ON)
    else:
        h = 8 + 9 * lid
        c.poly([(x - 16, y - 12), (x - 18, y - 12 - h), (x - 12, y - 16 - h), (x + 12, y - 16 - h), (x + 18, y - 12 - h), (x + 16, y - 12)], OFF, ON)
        for i in range(7):
            c.disc(x - 12 + i * 4, y - 12 - (i % 3), 2.3).dot(x - 12 + i * 4, y - 12 - i % 3, OFF)
    return c


def tentacle(c, x, y, height, t, side=1, w=7):
    pts = []
    for i in range(13):
        k = i / 12
        pts.append((x + side * (wobble(t, 2.4, 7 * k, k * 0.8) + 11 * k * k), y - height * k))
    for (x0, y0), k in zip(pts, range(13)):
        c.disc(x0, y0, max(1, w * (1 - k / 13) * 0.6))
    for (x0, y0), k in list(zip(pts, range(13)))[1:10:2]:
        c.dot(x0 - side, y0, OFF)
    return c

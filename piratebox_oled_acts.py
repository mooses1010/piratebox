#!/usr/bin/env python3
"""What the OLED's character does with its time (docs/OLED-FLAIR.md, sections 3-4):
little activities with the face, full-screen scenes, and answers to real events.

Everything is a Show: a length in seconds and functions of the time since it
began. A late picture is therefore never queued, only skipped. A new one needs a
function and its decorator; choice, gallery, preview and tests find it there.

`a` in every maker: a.rng (dice), a.big (Maximum Flair), a.f (facts, see
piratebox_oled_flair.Senses; None = not known, and then nothing pretends to be).
"""
import math

import piratebox_oled_art as art
from piratebox_oled_art import H, OFF, ON, W, WEAR, Canvas, between, coin, crab, eyes_at, face, fish, gull, heart, mix, mouth_at, note, place, pose, sea, ship, smooth, spring, stars, wobble


class Show:
    """Either draw(c, t) for the whole glass, or a face: pose(t) -> dict, with
    under(c, t, p) and over(c, t, p) around it, and things worn."""

    def __init__(self, secs, draw=None, pose=None, under=None, over=None, worn=(), life=True, look=None):
        self.secs, self.draw, self.pose, self.under, self.over = secs, draw, pose, under, over
        self.worn, self.life, self.look = tuple(worn), life, look


def film(beats, under=None, over=None, worn=(), life=True, look=None):
    """beats: (seconds, expression name | dict | function of the beat's own time | list of those[, seconds to get there])"""
    def made(what, t):
        parts = what if isinstance(what, list) else [what]
        return [x(t) if callable(x) else x for x in parts]
    ends, t = [], 0.0
    for b in beats:
        t += b[0]
        ends.append(t)

    def at(t):
        i = next((i for i, e in enumerate(ends) if t < e), len(ends) - 1)
        begin = ends[i] - beats[i][0]
        now = made(beats[i][1], t - begin)
        ease = beats[i][2] if len(beats[i]) > 2 else 0.28
        if i and t - begin < ease:
            return made(beats[i - 1][1], beats[i - 1][0]), now, smooth((t - begin) / ease)
        return now
    return Show(ends[-1], None, at, under, over, worn, life, look)


def pose_of(show, t, look):
    """The complete pose at a moment."""
    got = show.pose(t)
    if isinstance(got, tuple):
        a, b, k = got
        return between(pose(look, *a), pose(look, *b), k)
    return pose(look, *got)


class Item:
    def __init__(self, key, title, group, make, need, when, rare):
        self.key, self.title, self.group, self.make, self.need, self.when, self.rare = key, title, group, make, need, when, rare


ACTS, SCENES, EVENTS, FOUND, PAIRS = {}, {}, {}, {}, {}


def _into(shelf):
    def decorator(key, title, group="", need=None, when=None, rare=1.0):
        def keep(make):
            shelf[key] = Item(key, title, group, make, need, when, rare)
            return make
        return keep
    return decorator


act, scene, event, found = _into(ACTS), _into(SCENES), _into(EVENTS), _into(FOUND)


def caption(c, words, y=53):
    if words:
        c.fit(64, y, words, (9,))


def part(t, a, b):
    """0 before a, 1 after b"""
    return max(0.0, min(1.0, (t - a) / (b - a)))


# Weights by the moment. None of them invents a moment: unknown counts as "no".
def night(f): return 2.5 if f["night"] else 0.25
def day(f): return 0.4 if f["night"] else 1.0
def sleepy(f): return 4.0 if f["late"] else 0.6 if f["part"] in ("morning", "evening") else 0.15
def cold(f): return 3.0 if f["temp"] is not None and f["temp"] < 3 else 0.0
def hot(f): return 3.0 if f["temp"] is not None and f["temp"] > 27 else 0.0
def wet(f): return 4.0 if f["sky"] in ("rain", "storm") else 0.0
def white(f): return 4.0 if f["sky"] == "snow" else 0.0
def wind(f): return 3.0 if f["windy"] else 0.0
def alone(f): return 1.6 if not f["guests"] else 0.5
def radio(f): return 2.0 if (f["mesh"] or 0) > 0 else 0.0
def sunny(f): return 2.5 if f["sky"] == "clear" and not f["night"] else 0.5 if not f["night"] else 0.0
def under_way(f): return 3.0 if f["moving"] else 0.0
def morning(f): return 3.0 if f["part"] == "morning" else 0.3
def evening(f): return 2.5 if f["part"] == "evening" else 0.3


# === Little activities ==========================================================================

@act("look-around", "Looks around", "Curious")
def look_around(a):
    r = a.rng
    beats = []
    for _ in range(r.randint(4, 6)):
        beats.append((r.uniform(0.7, 1.6), [r.choice(("neutral", "curious", "idle", "focus")), {"px": r.uniform(-1, 1), "py": r.uniform(-0.8, 0.7), "x": r.uniform(-7, 7)}], 0.18))
    return film(beats + [(1.0, r.choice(("idle", "content", "smug")))])


@act("peekaboo", "Peekaboo", "Games")
def peekaboo(a):
    side = a.rng.choice((-1, 1))
    return film([(0.6, "sly"), (1.1, ["neutral", {"y": 52}], 0.5), (1.0, ["curious", {"y": 33, "px": 0, "py": -0.6}], 0.6), (0.7, ["surprised", {"y": 52}], 0.2),
                 (1.0, ["curious", {"y": 0, "x": side * 78, "px": -side}], 0.01), (1.2, ["sly", {"x": side * 40, "px": -side}], 0.5), (0.5, ["neutral", {"x": side * 80}], 0.25), (1.8, "laugh", 0.35)])


@act("yawn", "A big yawn", "Sleepy", when=sleepy)
def yawn(a):
    return film([(0.8, "sleepy"), (1.6, lambda t: art.EXP["yawn"] | {"mo": 0.4 + 0.9 * smooth(t), "y": -2 * smooth(t)}, 0.5), (0.5, "blink"), (0.8, "sleepy"), (0.8, ["neutral", "waking"]), (1.0, "content")])


@act("whistle", "Whistles a tune", "Music")
def whistle(a):
    def over(c, t, p):
        x, y = mouth_at(p)
        for i in range(4):
            k = (t * 0.45 + i / 4) % 1
            if t * 0.45 + i / 4 > 1:
                note(c, x + 10 + k * 42, y - k * 34 + wobble(t, 1.5, 3, i / 4), i % 2)
    return film([(7.0, lambda t: art.EXP["whistle"] | {"x": wobble(t, 2.0, 4) - 10, "y": abs(wobble(t, 1.0, 2))})], over=over)


@act("gum", "Bubble gum", "Games")
def gum(a):
    n = a.rng.uniform(2.6, 3.6)

    def over(c, t, p):
        if 1 < t < 1 + n:
            x, y = mouth_at(p)
            r = 2 + 19 * smooth((t - 1) / n) + wobble(t, 0.5, 0.6)
            c.ring(x, y + min(3, r * 0.2), r, inside=OFF).arc(x, y + min(3, r * 0.2), r - 4, 200, 250)
        elif 1 + n <= t < 1.35 + n:
            x, y = mouth_at(p)
            for i in range(12):
                v = i * math.pi / 6
                q = 14 + (t - 1 - n) * 60
                c.line([(x + q * math.cos(v), y + q * math.sin(v)), (x + (q + 5) * math.cos(v), y + (q + 5) * math.sin(v))])
    return film([(1.0, lambda t: {"mw": 10 + wobble(t, 0.35, 4), "mc": 0.2}), (n, ["focus", {"py": 0.8, "mw": 5, "cross": 0.8}]), (0.9, "shock", 0.05), (1.6, "laugh")], over=over)


@act("eyeroll", "Rolls its eyes", "Moods")
def eyeroll(a):
    return film([(0.7, "deadpan"), (1.5, lambda t: {"px": math.sin(t * 4.2), "py": -math.cos(t * 4.2), "mc": -0.2, "ol": 0.85, "or_": 0.85, "bl": 4, "br": 4}), (1.2, "bored"), (1.0, "smug")])


@act("fly", "A fly", "Visitors", when=day)
def fly(a):
    side, eaten = a.rng.choice((-1, 1)), a.rng.random() < 0.35

    def at(t):
        k = part(t, 5.2, 5.8)
        x, y = 64 + side * 48 * math.sin(t * 1.9) * math.cos(t * 0.7), 24 + 18 * math.sin(t * 3.1)
        return (mix(x, 64, k), mix(y, 46, k)) if eaten else (x + side * 120 * part(t, 5.4, 6.2), y)

    def look(t):
        x, y = at(t)
        return {"px": (x - 64) / 45, "py": (y - 27) / 25, "mc": 0.05, "bl": 3, "br": 3}

    def over(c, t, p):
        if t < (5.8 if eaten else 6.2):
            x, y = at(t)
            c.disc(x, y, 1.4).line([(x - 3, y - 3 - int(t * 20) % 2), (x, y), (x + 3, y - 3 - int(t * 20) % 2)])
    return film([(5.2, look), (0.6, ["awe", {"mo": 1.1, "cross": 1}] if eaten else look), (0.3, "blink"), (1.4, "gulp" if eaten else "idle"), (1.4, "smug" if eaten else "curious")], over=over)


@act("sneeze", "Sneezes", "Moods")
def sneeze(a):
    def over(c, t, p):
        if 2.3 < t < 2.9:
            x, y = mouth_at(p)
            k = (t - 2.3) / 0.6
            for i in range(14):
                v = 0.3 + i * 0.19
                c.dot(x + (10 + 50 * k) * math.cos(v) * (1 if i % 2 else 0.7), y + (4 + 24 * k) * math.sin(v))
        if t > 4.2:
            caption(c, "Excuse me.")
    return film([(0.8, ["worried", {"py": 0.8, "cross": 1}]), (0.7, ["yawn", {"mo": 0.5, "y": -4}]), (0.8, ["yawn", {"mo": 0.9, "y": -8}]), (0.5, ["blink", {"y": 9, "mo": 0.9, "mw": 26, "tilt": 4}], 0.06), (1.0, "dizzy"), (2.2, ["beam", {"y": -5}])], over=over)


@act("hiccups", "Hiccups", "Moods", rare=0.6)
def hiccups(a):
    beats = [(0.6, "idle")]
    for _ in range(a.rng.randint(3, 4)):
        beats += [(0.16, ["shock", {"y": -8}], 0.05), (a.rng.uniform(0.7, 1.3), "gulp", 0.15)]
    return film(beats + [(0.9, ["focus", {"mw": 4, "blush": 1}]), (1.5, "content")])


@act("dance", "Dances", "Music")
def dance(a):
    beat = a.rng.choice((0.45, 0.5, 0.6))
    styles = [lambda t: {"x": wobble(t, beat * 4, 16), "y": -abs(wobble(t, beat * 2, 7))}, lambda t: {"gap": 36 + wobble(t, beat * 2, 7), "y": -abs(wobble(t, beat * 2, 4))},
              lambda t: {"ol": 0.5 + 0.5 * (int(t / beat) % 2), "or_": 1 - 0.5 * (int(t / beat) % 2), "y": -4 * (int(t / beat) % 2), "x": 8 * (int(t / beat / 2) % 2 * 2 - 1)}]
    a.rng.shuffle(styles)

    def over(c, t, p):
        for i in range(4):
            note(c, (i * 37 + t * 9) % 140 - 6, 12 + (i * 19) % 40 + wobble(t, beat * 2, 3, i / 4), i % 2) if (i * 37 + t * 9) % 140 < 26 or (i * 37 + t * 9) % 140 > 98 else None
        for x in (6, 116):
            for j in range(3):
                h = 3 + abs(wobble(t, beat * (2 + j), 14, j / 3))
                c.box(x + j * 3 - 3, 63 - h, 2, h, ON)
    return film([(2.6, [styles[0], "happy"], 0.3), (2.6, [styles[1], "sing"]), (2.6, [styles[2], {"cheek": 0.4, "mc": 0.9, "mw": 26}]), (0.8, "wink")], over=over, life=False)


@act("hats", "Tries on hats", "Dressing up")
def hats(a):
    pool = [k for k in a.able(WEAR) if k in art.TALL or k in ("sunglasses", "glasses", "monocle", "flower", "headphones", "moustache")]
    a.rng.shuffle(pool)
    pool = pool[:4 if a.big else 3]
    each, best = 1.9, a.rng.randrange(len(pool))

    def over(c, t, p):
        i = int(t / each)
        if i < len(pool):
            k = t - i * each
            drop = -30 * (1 - spring(k / 0.45)) if k < 0.45 else -60 * part(k, each - 0.25, each) if i != len(pool) - 1 else 0
            q = dict(p)
            c2 = Canvas()
            art.wear(c2, [pool[i]], q, t)
            c.img.paste(ON, (0, round(drop)), c2.img)
        else:
            art.wear(c, [pool[best]], p, t)
    faces = a.rng.sample(("skeptical", "smug", "awe", "silly", "confused", "pout", "cool", "curious"), len(pool))
    beats = [(each, [f, {"y": 5, "py": -0.7}]) for f in faces] + [(2.4, ["grin", {"y": 5}])]
    return film(beats, over=over)


@act("tea", "A hot drink", "Cosy", when=lambda f: 3.0 if f["part"] == "morning" or (f["temp"] is not None and f["temp"] < 8) else 1.0)
def tea(a):
    def over(c, t, p):
        up = smooth(part(t, 2.4, 3.0)) * (1 - smooth(part(t, 4.2, 4.8)))
        x, y = mix(104, 78, up), mix(52, 44, up)
        c.box(x - 9, y - 7, 17, 15, OFF, ON, 3).arc(x + 10, y, 5, 270, 90, 2)
        if up < 0.5:
            for i in range(3):
                for j in range(5):
                    c.dot(x - 6 + i * 5 + wobble(t + j * 0.2, 1.2, 1.5), y - 10 - j * 2 - int(t * 4) % 2)
    return film([(2.4, ["dreamy", {"x": -14, "px": 0.9, "py": 0.6, "blush": 0}]), (2.2, ["peaceful", {"x": -6, "mo": 0.2, "mw": 8}]), (0.7, ["awe", {"x": -12}]), (2.4, ["beam", {"x": -14}])], over=over)


@act("book", "Reads a book", "Cosy")
def book(a):
    title = a.rng.choice(("KNOTS", "TIDES", "MAPS", "WHALES", "RUM?"))

    def over(c, t, p):
        c.poly([(34, 46), (64, 50), (94, 46), (94, 66), (34, 66)], OFF).line([(34, 64), (34, 46), (64, 50), (94, 46), (94, 64)]).line([(64, 50), (64, 64)])
        c.text(49, 53, title[:3], 9, "ma").text(79, 53, title[3:], 9, "ma") if len(title) > 3 else None
        k = (t % 2.6) / 0.5
        if k < 1:
            x = mix(92, 36, k)
            c.line([(64, 50), (x, 44 - 8 * math.sin(k * math.pi)), (x, 60 - 8 * math.sin(k * math.pi))])
    read = lambda t: {"px": -0.8 + (t * 0.9 % 1) * 1.6, "py": 0.9, "y": -5, "ol": 0.7, "or_": 0.7, "mw": 8, "mc": 0}  # noqa: E731
    return film([(5.0, read), (0.9, ["shock", {"y": -6, "py": 0.9}], 0.1), (2.4, read), (1.6, ["awe", {"y": -6}])], over=over, worn=("glasses",) if a.rng.random() < 0.6 else ())


@act("yoyo", "Yo-yo", "Games")
def yoyo(a):
    def down(t):
        return 12 + 38 * abs(math.sin(t * 2.3)) if t < 5.4 else 12 + 60 * part(t, 5.4, 5.8)

    def over(c, t, p):
        y = down(t)
        c.line([(110, 2), (110, y - 5)]) if t < 5.4 else None
        if y < 68:
            c.ring(110, y, 6, inside=OFF).line([(110 - 4 * math.cos(t * 12), y - 4 * math.sin(t * 12)), (110 + 4 * math.cos(t * 12), y + 4 * math.sin(t * 12))])
    return film([(5.4, lambda t: {"x": -12, "px": 1, "py": (down(t) - 30) / 22, "mc": 0.6}), (0.8, ["surprised", {"x": -12, "px": 1, "py": 1}], 0.1), (1.6, ["sad", {"x": -8}])], over=over)


@act("ball", "Juggles a ball", "Games")
def ball(a):
    step, n = 0.85, a.rng.randint(5, 8)

    def at(t):
        i, k = int(t / step), t / step % 1
        s = lambda j: 64 + 26 * math.sin(j * 2.4)  # noqa: E731
        return mix(s(i), s(i + 1), k), 12 - 30 * 4 * k * (1 - k) * 0.35 + 2

    def look(t):
        x, _ = at(min(t, n * step))
        k = t / step % 1
        return {"x": (x - 64) * 0.8, "y": 8 + (5 if k < 0.12 else 0), "py": -1, "px": 0, "mc": 0.4, "ew": 18, "eh": 18}

    def over(c, t, p):
        x, y = at(t) if t < n * step else (at(n * step)[0] + 60 * (t - n * step), 12 + 90 * (t - n * step) ** 2)
        if y < 70:
            c.ring(x, y, 6, inside=OFF).arc(x - 3, y, 6, 300, 60).arc(x + 3, y, 6, 120, 240)
    return film([(n * step, look), (0.7, ["shock", {"y": 6, "px": 1, "py": 0.8}], 0.1), (1.6, a.rng.choice(("laugh", "pout", "smug")))], over=over, life=False)


@act("idea", "Has an idea", "Moods")
def idea(a):
    def over(c, t, p):
        if t < 2.4:
            for i in range(int(t * 1.6) % 4):
                c.disc(94 + i * 7, 12 - i * 2, 1.5)
        else:
            y = 13 - 2 * spring(part(t, 2.4, 2.8))
            c.ring(64, y, 7, inside=OFF).box(61, y + 6, 7, 4, ON).line([(62, y + 4), (62, y), (64, y + 2), (66, y), (66, y + 4)])
            if int(t * 4) % 3:
                for i in range(7):
                    v = math.pi + i * math.pi / 6
                    c.line([(64 + 10 * math.cos(v), y + 10 * math.sin(v)), (64 + 14 * math.cos(v), y + 14 * math.sin(v))])
    return film([(2.4, ["thinking", {"y": 6}]), (1.5, ["awe", {"y": 10, "py": -0.8}], 0.1), (1.6, ["grin", {"y": 10}]), (1.2, ["skeptical", {"y": 10}])], over=over)


@act("glass", "Looks out at you", "Curious")
def glass(a):
    """One huge eye at the window."""
    way = a.rng.choice((-1, 1))

    def draw(c, t):
        k = smooth(part(t, 0, 0.8)) * (1 - smooth(part(t, 5.6, 6.2)))
        r = mix(12, 46, k)
        if 4.4 < t < 4.65:
            c.line([(10, 34), (40, 40), (88, 40), (118, 34)], 3)
            return
        c.ring(64, 32, r * 1.5, 2, ry=r * 0.95)
        x = 64 + way * 26 * (smooth(part(t, 1.2, 1.6)) - 2 * smooth(part(t, 2.4, 2.8)) + smooth(part(t, 3.6, 3.9))) * k
        c.disc(x, 32, r * 0.42).disc(x + r * 0.13, 32 - r * 0.15, r * 0.12, OFF)
        for i in range(16):
            v = i * math.pi / 8
            c.line([(x + r * 0.5 * math.cos(v), 32 + r * 0.5 * math.sin(v)), (x + r * 0.62 * math.cos(v), 32 + r * 0.62 * math.sin(v))])
    return Show(6.2, draw)


@act("nod", "Nods off", "Sleepy", when=sleepy)
def nod(a):
    return film([(1.2, "sleepy"), (1.6, lambda t: {"ol": 0.2 - t * 0.12, "or_": 0.2 - t * 0.12, "y": t * 7, "mc": 0, "mw": 10}, 0.4), (0.7, ["shock", {"y": -3}], 0.08), (1.1, ["watchful", {"px": -0.6}]), (0.9, "sleepy"),
                 (1.8, lambda t: {"ol": 0.2 - t * 0.1, "or_": 0.2 - t * 0.1, "y": t * 8, "mc": 0, "mw": 10}, 0.4), (0.9, ["surprised", {"y": -2}], 0.08), (1.4, ["beam", {"cheek": 0.5}])], life=False)


@act("coins", "Counts doubloons", "Treasure")
def coins(a):
    n = a.rng.randint(5, 9)

    def over(c, t, p):
        for i in range(n):
            k = part(t, 0.5 + i * 0.5, 0.8 + i * 0.5)
            if k > 0:
                y = mix(-6, 60 - i * 4, k * k)
                c.d.ellipse((100, y - 2, 116, y + 2), fill=OFF, outline=ON)
        m = sum(t > 0.8 + i * 0.5 for i in range(n))
        c.text(108, 2, str(m), 11, "ma", bold=True) if m and t < 0.5 + n * 0.5 + 2 else None
    return film([(0.5 + n * 0.5, lambda t: {"x": -16, "px": 1, "py": -0.8 + (t * 2 % 1) * 1.6, "mc": 0.5, "mw": 14}), (2.2, ["greedy", {"x": -16}]), (0.8, ["sly", {"x": -16}])], over=over)


@act("butterfly", "A butterfly", "Visitors", when=sunny)
def butterfly(a):
    def at(t):
        k = smooth(part(t, 3.6, 4.6)) * (1 - smooth(part(t, 6.6, 7.4)))
        return mix(64 + 52 * math.cos(t * 1.1), 64, k) + 80 * part(t, 7, 8.4), mix(22 + 12 * math.sin(t * 2.3), 41, k) - 40 * part(t, 7, 8.4)

    def over(c, t, p):
        x, y = at(t)
        w = 1 + 5 * abs(math.sin(t * (4 if 4.6 < t < 6.6 else 11)))
        for s in (-1, 1):
            c.poly([(x, y), (x + s * w, y - 6), (x + s * (w + 1), y - 1)], ON).poly([(x, y + 1), (x + s * w * 0.8, y + 5), (x + s, y + 3)], ON)
        c.line([(x, y - 3), (x, y + 4)])
    return film([(4.0, lambda t: {"px": (at(t)[0] - 64) / 50, "py": (at(t)[1] - 27) / 22, "mc": 0.5, "y": 3}), (2.8, ["awe", {"cross": 1, "py": 0.7, "y": 3, "mo": 0.2}]), (1.8, lambda t: {"px": 0.9, "py": -0.8, "mc": 0.7, "y": 3, "blush": 1})], over=over)


@act("parrot-visit", "The parrot drops by", "Visitors")
def parrot_visit(a):
    words = a.rng.choice(("Ahoy!", "Squawk!", "Pieces of 8!", "Pretty box!", "Cracker?", "Land ho!"))

    def over(c, t, p):
        k = smooth(part(t, 0.3, 1.2)) * (1 - smooth(part(t, 6.4, 7.2)))
        x, y = mix(136, 106, k), mix(-14, 34, k) + (wobble(t, 0.3, 2) if k < 1 else 0)
        c.sprite(art.PARROT, x, y)
        if k < 1:
            c.poly([(x + 8, y + 6), (x + 16, y - 4 + wobble(t, 0.2, 6)), (x + 12, y + 9)], ON)
        if 2 < t < 4.6:
            art.speech(c, words, x + 1, y + 2, 9, 60)
    return film([(1.2, ["curious", {"px": 0.9, "py": -0.8, "x": -12}]), (0.8, ["happy", {"px": 0.9, "x": -14, "y": 6}]), (2.6, ["surprised", {"px": 0.9, "x": -14, "y": 6, "bl": 0, "br": 0}]), (1.8, ["laugh", {"x": -14, "y": 6}]), (1.4, ["wistful", {"px": 0.9, "x": -8}])], over=over)


@act("crab-walk", "A crab on the head", "Visitors", need=("level", 3))
def crab_walk(a):
    def over(c, t, p):
        _, _, top = eyes_at(p)
        x = -10 + t * 21
        crab(c, x, (top - 9 if 34 < x < 94 else mix(54, top - 9, part(x, 18, 34)) if x < 34 else mix(top - 9, 54, part(x, 94, 110))), t)
    return film([(6.8, lambda t: {"px": max(-1, min(1, (t * 21 - 74) / 40)), "py": -0.9 if 1.8 < t < 5 else 0.5, "y": 6, "mw": 10, "wave": 0.8, "mc": 0}), (1.4, "confused")], over=over)


@act("thief", "The gull and the hat", "Visitors", when=day)
def thief(a):
    hat = a.rng.choice([k for k in a.able(WEAR) if k in ("tricorne", "sailor", "wool", "bandana", "captain", "tophat")])

    def over(c, t, p):
        if t < 2.4:
            art.wear(c, [hat], p, t)
        if t > 1.2:
            k = part(t, 1.2, 2.4)
            x, y = (mix(-10, 64, k), mix(0, 6, k)) if t < 2.4 else (64 + (t - 2.4) * 45, 6 - (t - 2.4) * 8)
            gull(c, x, y - 4, t)
            if t >= 2.4:
                c2 = Canvas()
                art.wear(c2, [hat], pose(y=5), t)
                c.img.paste(ON, (round(x - 64), round(y - 2)), c2.img)
    return film([(1.4, ["smug", {"y": 6}]), (1.0, ["curious", {"y": 6, "px": -0.5, "py": -1}]), (1.2, ["shock", {"y": 6, "py": -1}], 0.1), (1.0, ["angry", {"px": 1, "py": -0.8}]), (1.6, "pout")], over=over)


@act("shanty", "Sings a shanty", "Music")
def shanty(a):
    lines = a.rng.choice((("Yo ho, yo ho,", "a box I'll be..."), ("What shall we do", "with a sunken router?"), ("Heave away,", "haul away!"), ("Fifteen files on", "a dead man's disk"), ("Oh, the sea is wide,", "the bandwidth ain't.")))

    def over(c, t, p):
        for i in range(3):
            k = (t * 0.4 + i / 3) % 1
            note(c, 100 + i * 8, 36 - k * 30, i % 2)
        caption(c, lines[0] if t < 3.2 else lines[1] if t < 6.4 else "")
    return film([(6.4, lambda t: {"ol": 0.1, "or_": 0.1, "cheek": 0.7, "mo": 0.25 + 0.6 * abs(math.sin(t * 5)), "mw": 16, "x": wobble(t, 2.4, 7) - 8, "y": -6}), (1.6, ["beam", {"y": -2}])], over=over)


@act("map-look", "Studies a map", "Treasure")
def map_look(a):
    def over(c, t, p):
        c.box(30, 42, 68, 24, OFF, ON)
        for x in (52, 75):
            c.line([(x, 42), (x, 64)])
        k = part(t, 0.6, 3.6)
        for i in range(int(k * 14)):
            c.dot(36 + i * 4, 56 + 4 * math.sin(i * 0.9)).dot(37 + i * 4, 56 + 4 * math.sin(i * 0.9))
        if t > 3.6:
            c.line([(90, 52), (95, 57)], 2).line([(95, 52), (90, 57)], 2)
    return film([(3.6, lambda t: {"y": -7, "py": 1, "px": -0.8 + t * 0.45, "ol": 0.75, "or_": 0.75, "mw": 10, "mc": 0}), (1.0, ["awe", {"y": -7, "py": 1, "px": 0.7}]), (1.4, ["greedy", {"y": -7}]), (1.3, ["confused", {"y": -7}] if a.rng.random() < 0.4 else ["determined", {"y": -7}])], over=over)


@act("stretch", "Stretches", "Sleepy", when=morning)
def stretch(a):
    return film([(0.9, "sleepy"), (1.5, lambda t: {"eh": 22 + 14 * smooth(t), "ew": 20 - 6 * smooth(t), "ol": 0.1, "or_": 0.1, "cheek": 0.7, "y": -4 * smooth(t), "mo": 0.4, "mw": 12}, 0.4),
                 (1.5, lambda t: {"gap": 36 + 24 * smooth(t), "ew": 20 + 8 * smooth(t), "eh": 14, "mw": 20 + 20 * smooth(t), "mc": 0.3, "ol": 0.7, "or_": 0.7}, 0.4), (0.4, ["shock", {"gap": 30}], 0.1), (1.8, ["happy"])], life=False)


@act("shiver", "Shivers", "Weather", when=cold)
def shiver(a):
    worn = ["scarf", "wool"]

    def over(c, t, p):
        for i in range(2):
            k = (t * 0.5 + i / 2) % 1
            if k < 0.6:
                c.ring(86 + k * 26, 46 - k * 8, 2 + k * 6)
    return film([(3.0, lambda t: {"x": (int(t * 14) % 2) * 2, "y": 6, "wave": 1, "mc": 0, "mw": 16, "bl": 3, "br": 3, "ba": -3}), (2.2, ["peaceful", {"y": 6, "blush": 1}]), (1.8, lambda t: {"x": (int(t * 14) % 2) * 2, "y": 6, "wave": 0.6, "mc": 0.4})], over=over, worn=worn, life=False)


@act("too-hot", "Too warm", "Weather", when=hot)
def too_hot(a):
    def over(c, t, p):
        for i, x in enumerate((24, 104)):
            y = 12 + (t * 16 + i * 20) % 40
            c.poly([(x, y - 4), (x + 2.5, y + 1), (x - 2.5, y + 1)], ON).disc(x, y + 1, 2.5)
        v = 25 * math.sin(t * 9)
        c.poly(place([(0, 0), (-9, -14), (0, -17), (9, -14)], 112, 60, 1, v), ON)
    return film([(5.0, ["sleepy", {"mo": 0.35, "tongue": 1, "mw": 14, "ol": 0.45, "or_": 0.45}]), (1.8, ["content", {"blush": 1}])], over=over)


@act("shades", "Puts on sunglasses", "Dressing up", when=lambda f: 3.0 if f["sky"] == "clear" and f["part"] == "day" else 0.7 * day(f))
def shades(a):
    def over(c, t, p):
        if t > 1:
            k = part(t, 1, 1.5)
            c2 = Canvas()
            art.wear(c2, ["sunglasses"], p, t)
            if k < 1:
                c.img.paste(ON, (0, round(-34 * (1 - k))), c2.img)
            else:
                art.wear(c, ["sunglasses"], p, t)
        if 2.4 < t < 5:
            caption(c, a.words)
    a.words = a.rng.choice(("Deal with it.", "Too cool for port.", "Incognito.", "Captain Suave."))
    return film([(1.4, "smug"), (2.6, ["cool", {"ms": 1, "mc": 0.6, "y": -4}]), (1.6, lambda t: art.EXP["cool"] | {"x": wobble(t, 0.8, 6), "y": -4}), (1.0, ["grin", {"y": -3}])], over=over)


@act("dizzy-spin", "Spins too fast", "Games")
def dizzy_spin(a):
    spin = lambda t: {"x": 60 * math.sin(t * (3 + t * 2.2)), "gap": 12 + 26 * abs(math.cos(t * (3 + t * 2.2))), "mo": 0.5, "mw": 12}  # noqa: E731
    return film([(0.5, "silly"), (2.4, spin, 0.2), (2.6, lambda t: art.EXP["dizzy"] | {"x": wobble(t, 1.4, 9), "y": wobble(t, 0.9, 3)}, 0.1), (1.0, "gulp"), (1.2, "laugh")], life=False)


@act("swap", "The eyes change places", "Odd", need=("level", 2), rare=0.6)
def swap(a):
    return film([(0.8, "idle"), (1.1, lambda t: {"gap": 36 * math.cos(math.pi * smooth(t / 1.1)), "ew": 20, "mc": 0}, 0.01), (1.0, ["confused", {"gap": -36}], 0.01), (0.9, lambda t: {"gap": -36 * math.cos(math.pi * smooth(t / 0.9)), "mc": 0}, 0.01), (1.2, "smug", 0.2)], life=False)


@act("cyclops", "One eye too few", "Odd", need=("level", 7), rare=0.5)
def cyclops(a):
    return film([(0.9, ["focus", {"cross": 1}]), (1.0, ["neutral", {"gap": 4, "ew": 24, "eh": 26}], 0.8), (2.6, lambda t: {"gap": 0, "ew": 30, "eh": 30, "pr": 7, "px": math.sin(t * 3), "mw": 10, "mc": -0.1}), (0.6, ["shock", {"gap": 0, "ew": 32, "eh": 32}]), (0.9, ["neutral", {"gap": 60}], 0.15), (1.2, "laugh")])


@act("glitch", "Bad reception", "Odd", need=("level", 5), rare=0.5)
def glitch(a):
    cuts = [(a.rng.uniform(0.8, 4.6), a.rng.randint(4, 50), a.rng.randint(4, 14), a.rng.randint(-24, 24)) for _ in range(16)]

    def over(c, t, p):
        for at, y, h, dx in cuts:
            if at < t < at + 0.35:
                strip = c.img.crop((0, y, W, y + h))
                c.box(0, y, W, h, OFF, OFF)
                c.img.paste(strip, (dx, y))
        if 2.4 < t < 3.1:
            for i in range(7):  # bands of noise that drift; nothing here may flicker over the whole glass
                c.shade(2, lambda m: m.box(0, (i * 11 + t * 30) % 70 - 4, W, 2 + i % 3, ON), True)
        if 4.8 < t < 6.4:
            caption(c, "...as I was saying.")
    return film([(1.2, "idle"), (1.2, "confused"), (1.0, "shock", 0.01), (1.2, "dizzy", 0.01), (2.2, ["deadpan", {"y": -4}])], over=over)


@act("umbrella", "Umbrella up", "Weather", when=wet)
def umbrella(a):
    def over(c, t, p):
        k = spring(part(t, 1.0, 1.4))
        art.rain(c, t, 22)
        if k > 0:
            w = 46 * k
            c.d.pieslice((64 - w, 1, 64 + w, 37), 180, 360, fill=OFF, outline=ON)
            for dx in (-0.5, 0, 0.5):
                c.line([(64, 1), (64 + dx * w, 19)])
    show = film([(1.0, ["worried", {"py": -1, "y": 6}]), (2.4, ["peaceful", {"y": 11}]), (2.0, ["content", {"y": 11, "py": -0.8}]), (1.6, ["beam", {"y": 11}])], under=over)
    return show


@act("snowflake", "Catches snowflakes", "Weather", when=white)
def snowflake(a):
    return film([(5.0, lambda t: {"py": -1, "px": wobble(t, 3, 0.8), "x": wobble(t, 3, 14), "mo": 0.35, "tongue": 1, "mw": 14}), (1.8, "beam")], under=lambda c, t, p: art.snow(c, t), worn=("scarf",))


@act("windy", "Holds on to its hat", "Weather", when=wind)
def windy(a):
    def over(c, t, p):
        for i in range(6):
            x = (t * 130 + i * 43) % 190 - 40
            c.arc(x, 8 + i * 10, 16, 200, 330, ry=4)
    return film([(5.2, lambda t: {"x": 5 + wobble(t, 0.5, 2), "ol": 0.35, "or_": 0.25, "wave": 0.8, "mc": 0, "y": 5}), (1.4, ["gulp", {"y": 5}])], under=over, worn=("bandana",))


@act("polish", "Polishes the glass", "Curious")
def polish(a):
    def at(t):
        return 64 + 46 * math.sin(t * 3.4), 30 + 18 * math.sin(t * 1.7 + 1)

    def over(c, t, p):
        if t < 4.4:
            x, y = at(t)
            c.shade(2, lambda m: m.disc(x, y, 15, ON, 12)).ring(x, y, 15, ry=12)
            for i in range(3):
                c.line([(x - 8 + i * 6, y - 5), (x - 5 + i * 6, y + 5)])
        elif t < 6:
            for x, y in ((20, 14), (106, 20), (98, 50), (24, 46)):
                c.star(x, y, int(t * 6 + x) % 4)
    return film([(4.4, lambda t: {"px": math.sin(t * 3.4) * 0.8, "py": math.sin(t * 1.7 + 1) * 0.7, "ol": 0.8, "or_": 0.8, "ms": 0.4, "tongue": 1, "mw": 10}), (1.8, "beam")], over=over)


@act("lantern", "Finds the lantern", "Night", when=night)
def lantern(a):
    def draw(c, t):
        p = pose(a.look, {"px": -0.6 if t < 2 else 0.6 if t < 4 else 0, "py": 0.2, "mc": 0.1 if t < 4 else 0.7}, "surprised" if 2.2 < t < 3 else {})
        face(c, p)
        x, y = 64 + 44 * math.sin(t * 1.3 - 1.8) * (1 - smooth(part(t, 4, 5))), 30 + 5 * math.sin(t * 2.1)
        r = mix(13, 70, smooth(part(t, 4.6, 6.0)))
        c.only(lambda m: m.disc(x, y, r))
        if r < 60:
            c.ring(x, y, r)
    return Show(7.4, draw)


@act("sheep", "Counts fish", "Night", when=sleepy)
def sheep(a):
    def over(c, t, p):
        n = int(t / 1.7)
        k = t / 1.7 % 1
        x = mix(132, -6, k)
        c.line([(64, 64), (64, 52)]).line([(58, 55), (70, 55)])
        fish(c, x, 56 - 22 * math.sin(k * math.pi), 0)
        c.text(120, 2, str(n + 1), 9, "ra")
    return film([(8.4, lambda t: {"ol": max(0.1, 0.6 - t * 0.06), "or_": max(0.1, 0.55 - t * 0.06), "y": -6, "px": 1 - (t / 1.7 % 1) * 2, "py": 0.8, "mc": 0.2, "mw": 12})], over=over, worn=("nightcap",) if a.rng.random() < 0.5 else ())


@act("radio", "Listens to the mesh", "Radio", when=radio)
def radio_act(a):
    n = a.f["mesh"]

    def over(c, t, p):
        y = 58
        c.line([(x, y - (9 * math.exp(-((x - (t * 46 % 150)) / 9) ** 2) * math.sin(x * 0.9) if t < 5 else 0)) for x in range(0, 129, 2)])
        if t > 5:
            c.box(0, 50, W, 14, OFF, OFF)
            caption(c, f"{n:.0f} packets this hour" if n is not None else "")
    return film([(2.0, ["focus", {"px": -0.8, "y": -2}]), (1.6, ["awe", {"px": 0.8, "y": -2}]), (1.4, ["musical", {"y": -2}]), (2.6, ["happy", {"y": -4}])], over=over, worn=("headphones",))


@act("ghost", "Pretends to be a ghost", "Night", when=night, need=("level", 9), rare=0.5)
def ghost(a):
    def draw(c, t):
        x, y = 64 + wobble(t, 4, 26), 30 + wobble(t, 1.6, 4)
        pts = [(x - 22, y + 30)] + [(x + 22 * math.cos(math.radians(v)), y - 4 + 22 * math.sin(math.radians(v))) for v in range(180, 361, 15)] + [(x + 22, y + 30)]
        c.poly(pts + [(x + 22 - i * 5.5, y + 30 - (6 if i % 2 else 0) + wobble(t, 0.8, 1.5, i / 8)) for i in range(1, 8)], OFF, ON)
        boo = 3.2 < t < 4.6
        for s in (-1, 1):
            c.disc(x + s * 8, y - 4, 4 if boo else 2.6, ON, 6 if boo else 4)
        c.ring(x, y + 8, 5 if boo else 2)
        if boo:
            c.text(104, 4, "BOO!", 11, "ma", bold=True)
        if t > 5:
            face(c, pose(a.look, "laugh")) if t > 5.8 else None
    return Show(5.8, draw)


@act("daydream", "Daydreams", "Cosy", when=alone)
def daydream(a):
    about = a.rng.choice(("ship", "fish", "heart", "coin", "palm", "moon", "storm"))

    def over(c, t, p):
        k = spring(part(t, 1.2, 1.7)) * (1 - part(t, 7.6, 7.9))
        if k <= 0.05:
            return
        x, y = 92, 22
        art.bubble(c, x, y, 62 * k, 36 * k, eyes_at(p)[1])
        if k < 0.9:
            return
        if about == "ship":
            ship(c, x, y + 11, t, 0.65, wobble(t, 2, 5))
        elif about == "fish":
            fish(c, x + wobble(t, 4, 10), y, t, math.cos(t * 1.57) < 0, True)
        elif about == "heart":
            heart(c, x, y, 8 + wobble(t, 0.9, 1.5))
        elif about == "coin":
            coin(c, x, y, 10, t * 0.5)
        elif about == "palm":
            c.line([(x - 14, y + 9), (x + 14, y + 9)]).line([(x, y + 9), (x + 3, y - 4)], 2)
            for v in (-150, -100, -40, 10):
                c.line([(x + 3, y - 4), (x + 3 + 10 * math.cos(math.radians(v)), y - 4 + 8 * math.sin(math.radians(v)) + 2)], 2)
        elif about == "moon":
            art.moon(c, x, y, 10, 0.3)
        else:
            art.cloud(c, x, y - 4, 0.9)
            c.line([(x, y + 3), (x - 4, y + 9), (x + 1, y + 9), (x - 3, y + 15)]) if int(t * 3) % 3 == 0 else None
    return film([(7.6, ["dreamy", {"x": -30, "y": 9, "gap": 30, "ew": 17, "eh": 18, "px": 0.8, "py": -0.9}], 0.6), (0.8, ["surprised", {"x": -20, "y": 5}], 0.1), (1.6, "idle")], over=over, look={"gap": 30.0})


@act("fiddle", "Plays the squeezebox", "Music", need=("level", 4))
def fiddle(a):
    def over(c, t, p):
        w = 22 + 12 * math.sin(t * 3)
        for s in (-1, 1):
            c.box(64 + s * w - (9 if s < 0 else 0), 46, 10, 17, ON, ON, 2)
        n = 7
        for i in range(n + 1):
            x = 64 - w + i * 2 * w / n
            c.line([(x, 48 + i % 2 * 2), (x, 60 - i % 2 * 2)])
        for s in (-1, 1):
            k = (t * 0.5 + (s + 1) / 4) % 1
            note(c, 64 + s * (44 + k * 14), 40 - k * 34, s > 0)
    return film([(7.0, lambda t: {"y": -7, "x": wobble(t, 2.1, 5), "ol": 0.1, "or_": 0.1, "cheek": 0.8, "mw": 14, "mc": 0.7, "my": -3}), (1.0, ["grin", {"y": -8, "my": -2}])], over=over)


@act("moustaches", "Curls its moustache", "Dressing up")
def moustaches(a):
    return film([(1.4, "smug"), (2.2, lambda t: {"px": -0.6, "py": 0.6, "ms": 0.4, "bl": 2, "br": 6, "ol": 0.6, "or_": 0.8}), (1.6, ["wink"]), (1.4, "salty")], worn=("moustache", a.rng.choice(("monocle", "tophat", "tricorne"))) if "monocle" in a.able(WEAR) else ("moustache",))


@act("pong", "Plays with its eyes", "Games", need=("level", 6))
def pong(a):
    def ball(t):
        k = t * 0.62
        return 14 + 100 * abs((k % 2) - 1), 8 + 46 * abs((k * 1.37 % 2) - 1)

    def draw(c, t):
        if t > 8:
            face(c, pose(a.look, a.end))
            return
        x, y = ball(t)
        for side, px in ((-1, 5), (1, 115)):
            lead = y if (x < 64) == (side < 0) else mix(y, 32, 0.6)
            yy = max(1, min(45, lead - 9))
            c.box(px, yy, 8, 18, ON, ON, 3).box(px + (4 if side < 0 else 2), yy + 6 + (y - yy - 9) * 0.2, 2, 5, OFF, OFF)
        for yy in range(2, 64, 8):
            c.line([(64, yy), (64, yy + 3)])
        c.disc(x, y, 2.2)
    a.end = a.rng.choice(("laugh", "grin", "knocked_out", "smug"))
    return Show(9.8, draw)


@act("balloon", "Gets a balloon", "Games", need=("level", 11))
def balloon(a):
    up = lambda t: -20 * smooth(part(t, 2, 5)) + 4 * math.sin(t * 2)  # noqa: E731

    def over(c, t, p):
        x, y = 104 + wobble(t, 2.4, 2), 18 + (up(t) * 0.5 if t < 5.6 else 0)
        if t < 5.6:
            c.ring(x, y, 10, inside=OFF, ry=12).arc(x - 2, y - 3, 5, 180, 260).line([(x, y + 12), (x - 3, y + 24), (84, 50 + p["y"])])
        elif t < 5.9:
            for i in range(10):
                v = i * 0.628
                c.line([(x + 8 * math.cos(v), y + 8 * math.sin(v)), (x + 14 * math.cos(v), y + 14 * math.sin(v))])
    return film([(2.0, ["happy", {"x": -14, "px": 0.9, "py": -0.6}]), (3.6, lambda t: art.EXP["awe"] | {"x": -14, "y": up(t + 2), "py": 0.8}), (0.6, ["shock", {"x": -14, "y": 0}], 0.06), (1.8, ["sad", {"x": -8}])], over=over)


@act("compass-check", "Checks the compass", "Under way", when=lambda f: under_way(f) or 0.6)
def compass_check(a):
    course = a.f["course"] if a.f["moving"] else None

    def over(c, t, p):
        x, y = 102, 40
        c.ring(x, y, 17, 2, inside=OFF).text(x, y - 15, "N", 9, "ma")
        v = (course if course is not None else 0) + 60 * math.exp(-t * 0.7) * math.cos(t * 5)
        c.poly(place([(0, -11), (3, 0), (-3, 0)], x, y, 1, v), ON).poly(place([(0, 11), (3, 0), (-3, 0)], x, y, 1, v), OFF, ON)
    return film([(2.6, ["focus", {"x": -20, "px": 0.9, "py": 0.5}]), (1.6, ["thinking", {"x": -20}]), (1.8, ["determined", {"x": -20}])], over=over)


@act("stargaze", "Counts the stars", "Night", when=night)
def stargaze(a):
    return film([(2.6, ["dreamy", {"y": 14, "py": -1, "px": -0.6}]), (2.4, ["awe", {"y": 14, "py": -1, "px": 0.6}]), (2.0, ["dreamy", {"y": 14, "py": -1, "px": 0}]), (1.6, ["peaceful", {"y": 14}])], under=lambda c, t, p: stars(c, t, 22, 22))


@act("soap", "Soap bubbles", "Games")
def soap(a):
    def over(c, t, p):
        for i in range(7):
            b = i * 0.8
            if t > b:
                k = (t - b) / 4
                if k < 1:
                    x, y, r = 84 + wobble(t, 2.4, 6, i / 7) + (i % 3) * 8 - k * 30 * (i % 2), 50 - k * 56, 2 + (i % 3) * 2 + k * 2
                    c.ring(x, y, r).dot(x - r * 0.4, y - r * 0.4)
    return film([(5.6, lambda t: {"mw": 6, "mo": 0.3, "px": 0.6, "py": 0.4 - t * 0.25, "mx": 4, "mc": 0}), (1.8, "awe"), (1.0, "beam")], over=over)


@act("juggle-eyes", "Googly eyes", "Odd")
def juggle_eyes(a):
    drop = lambda t: {"px": 0.9 * math.sin(t * 9) * math.exp(-t * 0.5), "py": 0.95 - 1.2 * abs(math.cos(t * 5)) * math.exp(-t * 0.8), "pr": 5, "ol": 1.1, "or_": 1.1, "x": wobble(t, 0.25, 4) * math.exp(-t)}  # noqa: E731
    return film([(0.5, "silly"), (3.0, [drop, {"mc": 0.6}], 0.1), (2.4, [drop, "silly"], 0.1), (0.9, "wink")], life=False)


@act("writing", "Writes in the log", "Cosy", when=evening)
def writing(a):
    words = a.rng.choice(("Dear diary. Waves.", "Saw a gull. Twice.", "Nobody stole my hat.", "All files on board.", "The sea: still wet."))

    def over(c, t, p):
        c.box(0, 46, W, 18, OFF, OFF).line([(6, 61), (122, 61)])
        n = int(max(0, t - 0.6) * 7)
        c.text(8, 50, words[:n], 9)
        x = 8 + c.width(words[:n], 9)
        if n < len(words):
            c.line([(x + 1, 59), (x + 8, 48 + wobble(t, 0.3, 2)), (x + 13, 42)], 2)
    n = len(words) / 7 + 0.8
    return film([(n, lambda t: {"y": -9, "py": 1, "px": -0.8 + 1.6 * t / n, "ol": 0.7, "or_": 0.7, "mw": 8, "mc": 0.1}), (1.8, ["content", {"y": -9}])], over=over)


@act("fishbowl", "Meets a fish", "Visitors", need=("level", 13))
def fishbowl(a):
    def over(c, t, p):
        x = 100
        c.arc(x, 44, 19, -60, 240, 2).line([(x - 10, 28), (x + 10, 28)])
        sea_y = 34 + wobble(t, 1.4, 0.8)
        c.line([(x - 15, sea_y), (x + 15, sea_y)])
        k = math.sin(t * 1.2)
        fish(c, x + 9 * k, 46, t, math.cos(t * 1.2) < 0)
    return film([(2.8, lambda t: {"x": -20, "px": 0.6 + 0.3 * math.sin(t * 1.2), "py": 0.5, "mc": 0.3}), (2.2, ["beam", {"x": -20}]), (1.6, ["awe", {"x": -18, "px": 0.9, "mo": 0.4}])], over=over)


@act("spyglass", "Looks through the spyglass", "Curious")
def spyglass(a):
    sees = a.rng.choice(("ship", "gull", "island", "you") + (("serpent",) if a.f["level"] >= 8 else ()))

    def draw(c, t):
        if t < 1.8:
            p = pose(a.look, "focus", {"or_": 0.0, "x": 12})
            face(c, p)
            (x, y), _, _ = eyes_at(p)
            k = spring(t / 0.8)
            for i, r in enumerate((7, 9, 11)):
                c.box(x - 12 - i * 13 * k, y - r, 14, 2 * r, OFF, ON, 2)
            return
        s = t - 1.8
        x0 = 64 + wobble(s, 5, 8)
        if sees == "ship":
            ship(c, mix(120, 40, s / 5.2), 45, s, 0.8, wobble(s, 2, 4))
        elif sees == "gull":
            gull(c, mix(20, 100, s / 5), 24 + wobble(s, 2, 5), s)
        elif sees == "island":
            art.island(c, mix(90, 60, s / 5), 48, s)
        elif sees == "serpent":
            for i in range(4):
                c.arc(mix(100, 30, s / 5) + i * 13, 48, 6, 180, 360, 3, ry=9 + wobble(s, 1.2, 3, i / 4))
            x = mix(100, 30, s / 5) - 12
            c.line([(x, 48), (x - 2, 34), (x - 9, 34)], 3)
        else:
            c.disc(x0, 26, 9).d.pieslice((x0 - 17, 38, x0 + 17, 70), 180, 360, fill=ON)
            c.text(64, 2, "?", 11, "ma") if s > 2 else None
        if sees != "you":
            sea(c, s, 47, 1.5)
        c.only(lambda m: m.disc(x0, 32, 30))
        c.ring(x0, 32, 30, 2).line([(x0 - 30, 32), (x0 - 24, 32)]).line([(x0 + 24, 32), (x0 + 30, 32)])
    return Show(7.2, draw)


# --- Asleep: a quiet programme of its own ----------------------------------------------------------------

SLEEPING = {}
asleep = _into(SLEEPING)


def _breath(t, deep=2.0):
    return {"ol": 0.0, "or_": 0.0, "y": 3 + wobble(t, 4.6, deep), "mw": 9 + wobble(t, 4.6, 2), "mc": 0.15}


@asleep("doze", "Sleeps", "Asleep")
def doze(a):
    worn = ("nightcap",) if a.rng.random() < 0.5 else ()
    return film([(16.0, lambda t: _breath(t))], over=lambda c, t, p: art.zzz(c, 88, 24, t), worn=worn, life=False)


@asleep("snore", "Snores", "Asleep", rare=0.7)
def snore(a):
    def over(c, t, p):
        x, y = mouth_at(p)
        k = 0.5 - 0.5 * math.cos(t * 2 * math.pi / 4.6)
        if t < 13:
            c.ring(x + 8 + 6 * k, y - 3, 1 + 9 * k, inside=OFF)
        elif t < 13.3:
            for i in range(8):
                v = i * 0.785
                c.line([(x + 14 + 9 * math.cos(v), y - 3 + 9 * math.sin(v)), (x + 14 + 13 * math.cos(v), y - 3 + 13 * math.sin(v))])
    return film([(13.0, lambda t: _breath(t)), (1.2, ["shock"], 0.06), (1.4, "sleepy"), (1.4, lambda t: _breath(t))], over=over, life=False)


@asleep("dream", "Dreams", "Asleep", rare=1.4)
def dream(a):
    about = a.rng.choice(("ship", "fish", "coins", "heart", "fly", "chase"))

    def over(c, t, p):
        k = smooth(part(t, 1.5, 2.6)) * (1 - smooth(part(t, 13.5, 14.5)))
        if k < 0.05:
            return
        art.bubble(c, 90, 21, 68 * k, 36 * k, eyes_at(p)[1])
        if k < 0.95:
            return
        s = t - 2.6
        if about == "ship":
            ship(c, 90 + wobble(s, 7, 12), 33, s, 0.6, wobble(s, 2.6, 6))
        elif about == "fish":
            for i in range(2):
                fish(c, 78 + (s * 6 + i * 14) % 30, 14 + i * 12, s + i, False)
        elif about == "coins":
            for i in range(4):
                coin(c, 72 + i * 12, 14 + (s * 14 + i * 9) % 18, 4, s * 0.6 + i / 4)
        elif about == "heart":
            heart(c, 90, 21, 8 + wobble(s, 1.2, 2))
        elif about == "fly":
            face(c, pose(x=26, y=-7, gap=14, ew=8, eh=8, pr=2, mw=8, my=-9, mc=0.8))
            c.line([(76, 24), (66, 14 + wobble(s, 0.5, 6))], 2).line([(104, 24), (114, 14 + wobble(s, 0.5, 6))], 2)
        else:
            crab(c, 74 + (s * 9) % 34, 20, s)
            coin(c, 88 + (s * 9) % 34, 22, 4, 0)
    return film([(15.0, lambda t: _breath(t) | {"x": -34, "y": 13 + wobble(t, 4.6, 1.5), "gap": 28, "mc": 0.5}, 0.6)], over=over, life=False)


@asleep("stir", "Opens one eye", "Asleep", rare=0.6)
def stir(a):
    return film([(5.0, lambda t: _breath(t)), (1.8, ["sleepy", {"ol": 0.0, "or_": 0.5, "px": 0.4, "y": 3}]), (1.2, ["sleepy", {"or_": 0.5, "ol": 0.0, "px": -0.6, "y": 3}]), (6.0, lambda t: _breath(t), 0.8)], life=False)


@asleep("moonlight", "Sleeps by moonlight", "Asleep", when=lambda f: 1.2 if f["night"] and f["moon"] is not None else 0.0)
def moonlight(a):
    def under(c, t, p):
        stars(c, t * 0.4, 14, 30, 4, lambda x, y: x < 44)
        art.moon(c, 18, 16, 11, a.f["moon"])
    return film([(16.0, lambda t: _breath(t) | {"x": 18, "y": 9 + wobble(t, 4.6, 1.5)})], under=under, life=False)


@asleep("drift", "Adrift at night", "Asleep", need=("level", 2), when=lambda f: 1.0 if f["night"] else 0.3)
def drift(a):
    def draw(c, t):
        stars(c, t * 0.4, 16, 28, 7)
        y = art.wave_y(64, t * 0.6, 46, 2)
        art.rowboat(c, 64, y, t, wobble(t, 4, 4))
        c.line([(58, y - 5), (58, y - 8), (70, y - 8), (70, y - 5)])
        art.zzz(c, 72, y - 10, t, 2)
        sea(c, t * 0.6, 48, 2, speed=8)
    return Show(15.0, draw)


# === Scenes: the whole glass ===========================================================================

@scene("sail", "Under full sail", "At sea", when=lambda f: 2.0 if f["moving"] else 1.0)
def sail(a):
    way = a.rng.choice((False, True))

    def draw(c, t):
        x = mix(-30, 158, t / 15) if not way else mix(158, -30, t / 15)
        c.ring(104 if way else 24, 14, 7) if not a.f["night"] else art.moon(c, 104 if way else 24, 14, 8, a.f["moon"] if a.f["moon"] is not None else 0.3)
        for i in range(2):
            gull(c, (i * 60 + t * 11) % 160 - 14, 8 + i * 9 + wobble(t, 3, 2, i / 2), t + i)
        sea(c, t * 0.7, 42, 1.5, 44, 6, flecks=False)
        ship(c, x, art.wave_y(x, t, 47, 3), t, 1, wobble(t, 2.6, 5), way)
        sea(c, t, 50, 3)
    return Show(15.0, draw)


@scene("storm", "Caught in a storm", "At sea", when=lambda f: 3.0 if f["sky"] in ("storm", "rain") else 0.5)
def storm(a):
    bolts = sorted(a.rng.uniform(1, 13) for _ in range(5 if a.big else 3))
    xs = [a.rng.randint(16, 112) for _ in bolts]

    def draw(c, t):
        x = 64 + wobble(t, 7, 18)
        for i in range(5):
            art.cloud(c, (i * 34 + t * 5) % 170 - 20, 2 + i % 2 * 3, 1.1, True)
        for b, bx in zip(bolts, xs):
            if 0 <= t - b < 0.32 and int((t - b) * 16) % 3 != 1:
                pts = [(bx, 8), (bx - 7, 20), (bx + 1, 22), (bx - 6, 36)]
                c.line(pts, 2)
        ship(c, x, art.wave_y(x, t * 1.5, 46, 7, 70, 22), t, 0.95, 16 * math.sin(t * 1.9), sails=False)
        sea(c, t * 1.5, 49, 7, 70, 22, w=2)
        art.rain(c, t, 26 if a.big else 16, 5, 50)
    return Show(14.0, draw)


@scene("aquarium", "Under water", "Below", when=lambda f: 1.0)
def aquarium(a):
    r = a.rng
    crowd = [(r.uniform(0, 160), 8 + i * 8 + r.uniform(-2, 2), r.choice((-1, 1)) * r.uniform(7, 18), r.random() < 0.3) for i in range(6 if a.big else 4)]

    def draw(c, t):
        c.line([(x, 61 + 1.5 * math.sin(x * 0.13)) for x in range(0, 130, 4)])
        for i, x in enumerate((12, 18, 96, 104, 112)):
            n = 5 + i % 3 * 2
            c.line([(x + wobble(t, 3.2, j * 0.6, j * 0.12), 62 - j * 4) for j in range(n)], 2)
        for x, y, v, large in crowd:
            fish(c, (x + v * t) % 160 - 16, y, t, v < 0, large)
        for i in range(5):
            k = (t * 0.25 + i / 5) % 1
            c.ring(58 + wobble(t, 2, 3, i / 5) + i * 3, 60 - k * 62, 1 + i % 3)
        if 6 < t < 12:
            crab(c, mix(-6, 60, (t - 6) / 6), 53, t)
    return Show(14.0, draw)


@scene("jellyfish", "Jellyfish", "Below")
def jellyfish(a):
    swarm = [(22, 0.0, 1.0), (66, 0.4, 1.35), (106, 0.75, 0.85)][: 3 if a.big else 2]

    def draw(c, t):
        for x, ph, s in swarm:
            k = (t / 3.2 + ph) % 1
            squeeze = math.sin(k * 2 * math.pi)
            y = 70 - ((t * 6 + ph * 80 - squeeze * 4) % 96)
            w, h = (11 - 2 * squeeze) * s, (9 + 2 * squeeze) * s
            c.d.pieslice((x - w, y - h, x + w, y + h), 180, 360, fill=OFF, outline=ON)
            c.shade(1, lambda m: m.d.pieslice((x - w + 2, y - h + 2, x + w - 2, y + h), 180, 360, fill=ON), True)
            for i in range(5):
                tx = x - w * 0.8 + i * w * 0.4
                c.line([(tx + wobble(t - j * 0.12, 1.6, j * 0.5, i / 9), y + j * 3 * s) for j in range(7)])
    return Show(13.0, draw)


@scene("octopus", "An octopus says hello", "Below", need=("level", 3))
def octopus(a):
    def draw(c, t):
        up = smooth(part(t, 0, 1.6)) * (1 - smooth(part(t, 10.6, 12)))
        x, y = 64 + wobble(t, 5, 5), 88 - 54 * up + wobble(t, 2.4, 1.5)
        for i, s in enumerate((-3, -2, -1, 1, 2, 3)):
            c.line([(x + s * 5 + s * j * 2.6 + wobble(t - j * 0.14, 1.8, 2.5, i / 6), y + 10 + j * 4 - (j * j * 0.5 if abs(s) == 3 else 0)) for j in range(8)], 3)
        c.disc(x, y, 17, ON, 15)
        look = math.sin(t * 1.1)
        for s in (-1, 1):
            if t % 3.4 < 0.15:
                c.line([(x + s * 7 - 4, y + 2), (x + s * 7 + 4, y + 2)], 2, OFF)
            else:
                c.disc(x + s * 7, y + 1, 4.5, OFF).disc(x + s * 7 + 2 * look, y + 1, 2)
        c.arc(x, y + 7, 4, 20, 160, 1, OFF)
        if 4 < t < 8:
            v = wobble(t, 0.7, 24)
            c.line(place([(0, 0), (8, -12), (6, -24), (12, -30)], x + 20, y + 4, 1, v), 3)
    return Show(12.0, draw)


@scene("dolphins", "Dolphins", "At sea", when=day)
def dolphins(a):
    def jump(c, t, x0, way):
        if not 0 < t < 1.8:
            return
        k = t / 1.8
        x, y = x0 + way * 56 * k, 52 - 44 * math.sin(k * math.pi)
        v = math.degrees(math.atan2(-44 * math.pi * math.cos(k * math.pi), way * 56)) if way > 0 else math.degrees(math.atan2(-44 * math.pi * math.cos(k * math.pi), 56)) * -1
        body = [(-15, 1), (-8, -4), (0, -5), (8, -4), (13, -1), (18, 1), (12, 3), (4, 4), (-8, 3)]
        c.poly(place(body, x, y, 1, v if way > 0 else v, way < 0), ON)
        c.poly(place([(-1, -4), (-5, -10), (4, -5)], x, y, 1, v, way < 0), ON).poly(place([(-14, 1), (-21, -4), (-19, 1), (-21, 6)], x, y, 1, v, way < 0), ON)
        c.dot(*place([(11, -1)], x, y, 1, v, way < 0)[0], OFF)

    def draw(c, t):
        c.ring(106, 13, 8)
        for i in range(7):
            jump(c, t - 0.4 - i * 1.45, 8 + (i * 41) % 62, 1)
        sea(c, t, 49, 2.5)
        for i in range(7):
            for at, dx in ((0.4, 0), (2.1, 56)):
                s = t - i * 1.45 - at
                if 0 < s < 0.5:
                    for j in range(-2, 3):
                        c.dot(8 + (i * 41) % 62 + dx + j * (3 + s * 8), 47 - 10 * s * (2 - abs(j)) + 20 * s * s)
    return Show(12.0, draw)


@scene("chest", "The treasure chest", "Treasure")
def chest_scene(a):
    inside = a.rng.choice(("gold", "gold", "gold", "duck", "crab", "chest", "socks"))

    def draw(c, t):
        lid = smooth(part(t, 3.2, 4.2))
        shake = wobble(t, 0.14, 1.5) if 1.2 < t < 1.8 or 2.3 < t < 3.0 else 0
        x, y = 64 + shake, 56
        if lid > 0.3 and inside == "gold":
            for i in range(9):
                v = math.radians(200 + i * 17.5 + wobble(t, 4, 5))
                r = 34 + 8 * (i % 2)
                c.line([(x + 20 * math.cos(v), y - 14 + 12 * math.sin(v)), (x + r * lid * math.cos(v), y - 14 + r * lid * math.sin(v))]) if int(t * 3 + i) % 3 else None
        if lid > 0.5 and inside != "gold":
            up = spring(part(t, 4.2, 4.8)) * 14
            if inside == "duck":
                c.disc(x - 2, y - 12 - up, 8, ry=6).disc(x + 6, y - 20 - up, 5).poly([(x + 10, y - 21 - up), (x + 16, y - 19 - up), (x + 10, y - 17 - up)], ON).disc(x + 7, y - 21 - up, 1, OFF)
            elif inside == "crab":
                crab(c, x, y - 18 - up, t)
            elif inside == "chest":
                c.box(x - 8, y - 22 - up, 17, 11, OFF, ON).line([(x - 8, y - 18 - up), (x + 8, y - 18 - up)]).box(x - 1, y - 19 - up, 3, 3, ON)
            else:
                for s in (-1, 1):
                    c.line([(x + s * 7, y - 28 - up), (x + s * 7, y - 18 - up), (x + s * 7 + 5, y - 16 - up)], 4)
        art.chest(c, x, y, lid, t)
        c.line([(0, 57), (W, 57)])
        if inside == "gold" and t > 4.5:
            for i in range(6):
                c.star(30 + i * 14, 16 + (i * 17) % 22, int(t * 4 + i) % 3)
        if t > 5.6:
            caption(c, {"gold": "", "duck": "Quack.", "crab": "Occupied!", "chest": "...another chest.", "socks": "Somebody's socks."}[inside], 1)
    return Show(9.5, draw)


@scene("palm-island", "The little island", "Places", when=lambda f: 1.4 if f["part"] in ("evening", "day") else 0.6)
def palm_island(a):
    def draw(c, t):
        down = t / 14
        y = 20 + 34 * down
        c.disc(34, y, 11)
        for i in range(4):
            c.line([(22, y + 2 + i * 3), (46, y + 2 + i * 3)], 1, OFF) if y + 2 + i * 3 > 38 else None
        c.box(0, 45, W, 20, OFF, OFF).line([(0, 45), (W, 45)])
        for i in range(6):
            w = 3 + (i * 5) % 8 + wobble(t, 1.4, 2, i / 6)
            c.line([(34 - w, 48 + i * 3), (34 + w, 48 + i * 3)])
        art.island(c, 88, 51, t)
        if t > 5:
            gull(c, mix(130, 20, (t - 5) / 9), 10 + wobble(t, 3, 3), t)
        c.sprite(art.TURTLE, mix(128, 96, part(t, 2, 12)), 55)
    return Show(14.0, draw)


CATCH = {"fish": 5, "big one": 2, "boot": 3, "crab": 2, "bottle": 1, "old key": 1, "nothing": 2}


@scene("fishing", "Gone fishing", "At sea", when=lambda f: 1.4 * (0.7 if f["night"] else 1))
def fishing(a):
    what = a.rng.choices(list(CATCH), list(CATCH.values()))[0]

    def draw(c, t):
        pull = part(t, 8, 9.4)
        y = art.wave_y(46, t, 45, 1.5)
        turn = wobble(t, 3, 3) + (6 * math.sin(t * 22) if 7 < t < 8 else 0)
        art.rowboat(c, 46, y, t, turn)
        c.disc(43, y - 15, 5).poly([(38, y - 4), (48, y - 4), (46, y - 11), (40, y - 11)], ON).line([(36, y - 18), (51, y - 18)], 2).dot(45, y - 15, OFF)
        tip = (82, y - 26 + (8 if 7 < t < 8 else 0) - 4 * pull)
        c.line([(48, y - 8), tip])
        fy = mix(48, y - 12, pull) + (3 * math.sin(t * 18) if 7 < t < 8 else 0)
        c.line([tip, (86, fy)])
        if pull == 0:
            c.disc(86, fy - 2, 2)
        elif what in ("fish", "big one"):
            fish(c, 86, fy + 6, t * 6, big=what == "big one")
        elif what == "boot":
            c.line([(84, fy), (84, fy + 9), (91, fy + 10)], 4)
        elif what == "crab":
            crab(c, 86, fy, t)
        elif what == "bottle":
            c.sprite(art.BOTTLE, 82, fy)
        elif what == "old key":
            c.sprite(art.KEY, 81, fy)
        sea(c, t, 49, 1.5, flecks=True)
        if t > 9.6:
            caption(c, {"fish": "Got one!", "big one": "What a catch!", "boot": "A boot. Size 44.", "crab": "Ow. Ow. Ow.", "bottle": "Empty, sadly.", "old key": "A key! To what?", "nothing": "It got away..."}[what], 1)
        elif int(t) % 4 == 2 and t < 7:
            fish(c, 110 - (t % 4) * 8, 58, t)
    return Show(12.5, draw)


@scene("kraken", "Something below", "At sea", need=("level", 5), rare=0.7)
def kraken(a):
    def draw(c, t):
        up = smooth(part(t, 2.6, 4.5)) * (1 - smooth(part(t, 10, 11.5)))
        lift = -10 * smooth(part(t, 5, 6)) * (1 - smooth(part(t, 8.4, 9.2)))
        ship(c, 64, art.wave_y(64, t, 47, 2) + lift, t, 0.9, (14 * math.sin(t * 5) if up > 0.5 else wobble(t, 3, 4)))
        for i, (x, s, h) in enumerate(((26, 1, 40), (40, 1, 52), (88, -1, 50), (104, -1, 38), (116, -1, 24))[: 5 if a.big else 4]):
            if up > 0.03:
                art.tentacle(c, x, 64, h * up, t + i * 0.4, s, 8)
        sea(c, t, 50, 2.5 + 2 * up)
        if 0.8 < t < 2.6:
            for i in range(5):
                c.ring(54 + i * 6, 58 - (t * 9 + i * 5) % 10, 1 + i % 2)
        if t > 11.6:
            caption(c, "It only wanted a hug.", 1)
    return Show(13.5, draw)


@scene("battle", "A sea battle", "At sea", need=("level", 4), rare=0.8)
def battle(a):
    shots = [(1.2 + i * 1.5, i % 2) for i in range(6)]

    def draw(c, t):
        ship(c, 24, art.wave_y(24, t, 48, 2), t, 0.85, wobble(t, 2.4, 4))
        sunk = part(t, 10.2, 13)
        ship(c, 104, art.wave_y(104, t + 1, 48, 2) + 34 * sunk, t, 0.85, wobble(t, 2.8, 4) + 40 * sunk, True, dark=True)
        for at, who in shots:
            s = t - at
            if 0 <= s < 1:
                x = mix(36, 100, s) if who == 0 else mix(92, 28, s)
                c.disc(x, 42 - 60 * s * (1 - s), 2)
                if s < 0.3:
                    for i in range(4):
                        c.ring((38 if who == 0 else 90) + (i * 3 if who == 0 else -i * 3), 40 - i * 2, 2 + s * 8)
            elif 1 <= s < 1.5:
                x, hit = (100 if who == 0 else 28), at > 8
                for i in range(7):
                    v = math.radians(200 + i * 23)
                    c.line([(x + 4 * math.cos(v), (36 if hit else 50) + 4 * math.sin(v)), (x + (6 + 16 * (s - 1)) * math.cos(v), (36 if hit else 50) + (6 + 16 * (s - 1)) * math.sin(v))])
        sea(c, t, 51, 2)
        if t > 12:
            c.text(64, 2, "VICTORY!", 14, "ma", bold=True)
    return Show(14.0, draw)


@scene("flag", "The Jolly Roger", "Big pictures")
def flag(a):
    def draw(c, t):
        src = Canvas()
        src.box(0, 0, 84, 46, OFF, ON)
        for s in (-1, 1):
            src.line([(42 - 19 * s, 28), (42 + 19 * s, 42)], 3)
        for x, y in ((24, 25), (22, 29), (60, 25), (62, 29), (24, 44), (60, 44)):
            src.disc(x, y, 2.4)
        big = src.img
        sk = Canvas()
        sk.sprite(art.SKULL, 1, 1)
        k = sk.img.crop((0, 0, 15, 13)).resize((30, 26))
        src.box(27, 6, 30, 24, OFF, OFF)
        big.paste(ON, (27, 5), k)
        c.line([(16, 0), (16, 64)], 3)
        for x in range(0, 84, 2):
            dy = 3.2 * (x / 84) ** 0.6 * math.sin(x * 0.085 - t * 5) * (1.4 if a.f["windy"] else 1)
            c.img.paste(big.crop((x, 0, x + 2, 46)), (20 + x, round(9 + dy)))
    return Show(9.0, draw)


@scene("bottle-ship", "A ship in a bottle", "Big pictures", need=("level", 8))
def bottle_ship(a):
    def draw(c, t):
        turn = wobble(t, 5, 7)
        c.box(18, 16, 74, 36, None, ON, 14).line([(91, 26), (104, 28), (104, 40), (91, 42)]).box(104, 27, 7, 15, ON, ON, 2)
        inner = Canvas()
        ship(inner, 54, 44, t, 0.72, turn)
        sea(inner, t, 44, 1.5, 26, 8)
        inner.only(lambda m: m.box(20, 18, 70, 32, ON, ON, 12))
        c.img.paste(ON, (0, 0), inner.img)
        c.arc(34, 30, 10, 190, 260)
        c.line([(30, 56), (86, 56)], 2).line([(38, 52), (34, 56)]).line([(78, 52), (82, 56)])
    return Show(10.0, draw)


@scene("submarine", "The submarine", "Below", need=("level", 7))
def submarine(a):
    def draw(c, t):
        x, y = mix(-34, 160, t / 14), 36 + wobble(t, 5, 5)
        for i in range(7):
            k = (t * 0.7 + i / 7) % 1
            c.ring(x - 28 - k * 34, y - k * 14 + i % 3 * 2, 1 + k * 2)
        c.disc(x, y, 24, OFF, 10).ring(x, y, 24, 1, ry=10).box(x - 6, y - 17, 14, 8, OFF, ON, 2).line([(x + 2, y - 17), (x + 2, y - 23), (x + 7, y - 23)], 2)
        for i in (-10, 2, 14):
            c.ring(x + i, y, 3.4)
        p = abs(math.cos(t * 10)) * 7
        c.line([(x - 26, y - p), (x - 26, y + p)], 2)
        for i in range(12):
            v = i * 3
            c.dot(x + 28 + v, y - v * 0.25).dot(x + 28 + v, y + v * 0.25)
        fx = mix(150, -14, part(t, 3, 10))
        fish(c, fx, 14, t, True, True)
        c.line([(i, 62 - 2 * math.sin(i * 0.11 + t * 0.4)) for i in range(0, 130, 4)])
        for i in (20, 70, 110):
            gx = (i - t * 6) % 140
            c.line([(gx + wobble(t, 3, j * 0.5), 62 - j * 4) for j in range(4)], 2)
    return Show(14.0, draw)


@scene("deep", "Down where it is dark", "Below", need=("level", 12), rare=0.6)
def deep(a):
    def draw(c, t):
        x, y = 64 + 30 * math.sin(t * 0.5), 32 + 8 * math.sin(t * 0.9)
        near = smooth(part(t, 8, 9))
        lx, ly = x - 20, y - 12 + wobble(t, 1.7, 2)
        c.disc(lx, ly, 2.4)
        for i in range(8):
            v = i * 0.785 + t * 0.4
            c.dot(lx + 6 * math.cos(v), ly + 6 * math.sin(v)).dot(lx + 9 * math.cos(v + 0.4), ly + 9 * math.sin(v + 0.4))
        c.line([(lx + 2, ly - 1), (x - 8, y - 18), (x, y - 11)])
        if near > 0 or t % 4 > 3.2:
            c.disc(x + 4, y, 17, OFF, 12).ring(x + 4, y, 17, ry=12).disc(x - 3, y - 3, 3).disc(x - 4, y - 3, 1, OFF)
            c.line([(x - 12 + i * 3, y + 3 + (i % 2) * 4) for i in range(8)]).poly([(x + 20, y), (x + 30, y - 8), (x + 30, y + 8)], OFF, ON)
        for i in range(10):
            if (t * 0.4 + i * 0.31) % 1 < 0.2:
                c.dot((i * 37 + 11) % W, (i * 23 + 5) % H)
    return Show(12.0, draw)


@scene("moon-sea", "Moon over the water", "Sky", when=lambda f: 3.0 if f["night"] and f["moon"] is not None else 0.0)
def moon_sea(a):
    def draw(c, t):
        stars(c, t, 20, 36, 3, lambda x, y: math.hypot(x - 92, y - 18) < 17)
        art.moon(c, 92, 18, 12, a.f["moon"])
        x = mix(-24, 60, t / 15)
        ship(c, x, 45, t, 0.6, wobble(t, 3, 4))
        sea(c, t * 0.5, 46, 1.2, 40, 7, flecks=False)
        for i in range(6):
            w = 2 + i * 1.6 + wobble(t, 1.3, 2, i / 6)
            c.line([(92 - w, 49 + i * 3), (92 + w, 49 + i * 3)])
    return Show(15.0, draw)


FIGURES = {"The Anchor": [(64, 10), (64, 22), (64, 46), (48, 38), (64, 46), (80, 38), (64, 22), (54, 22), (74, 22)], "The Fish": [(38, 30), (56, 18), (76, 24), (92, 14), (90, 40), (76, 34), (56, 42), (38, 30)],
           "The Ship": [(40, 36), (48, 46), (80, 46), (90, 36), (40, 36), (64, 36), (64, 10), (84, 30), (64, 30)], "The Box": [(44, 20), (84, 20), (84, 46), (44, 46), (44, 20), (54, 10), (94, 10), (84, 20), (94, 10), (94, 36), (84, 46)]}


@scene("constellation", "Constellations", "Sky", when=night)
def constellation(a):
    name = a.rng.choice(list(FIGURES))
    pts = FIGURES[name]

    def draw(c, t):
        stars(c, t, 14, 50, 9)
        for i, p in enumerate(pts):
            c.star(*p, 1 + (int(t * 2 + i) % 5 == 0))
        k = part(t, 1.6, 6.5) * (len(pts) - 1)
        for i in range(len(pts) - 1):
            if k > i:
                q = min(1, k - i)
                c.line([pts[i], (mix(pts[i][0], pts[i + 1][0], q), mix(pts[i][1], pts[i + 1][1], q))])
        if t > 6.8:
            caption(c, name, 54)
    return Show(10.5, draw)


@scene("clouds", "Clouds go by", "Sky", when=lambda f: 1.5 if f["sky"] == "cloud" else 0.8 * day(f))
def clouds(a):
    shape = a.rng.choice(("whale", "ship", "duck"))

    def draw(c, t):
        c.line([(0, 60), (30, 54), (52, 58), (84, 50), (112, 57), (128, 54)])
        for i, (y, s, v) in enumerate(((12, 1.0, 7), (30, 0.7, 4), (20, 1.3, 10))):
            art.cloud(c, (i * 55 + t * v) % 176 - 22, y, s)
        x, y = mix(-30, 154, t / 13), 22
        if shape == "duck":
            c.disc(x, y + 4, 12, OFF, 8).ring(x, y + 4, 12, ry=8).ring(x + 12, y - 5, 6, inside=OFF).line([(x + 18, y - 5), (x + 24, y - 3), (x + 18, y - 2)]).dot(x + 13, y - 7)
        elif shape == "ship":
            ship(c, x, y + 14, t, 0.7, 0, dark=True)
        else:
            c.disc(x, y + 3, 15, OFF, 9).ring(x, y + 3, 15, ry=9).line([(x - 14, y), (x - 23, y - 8), (x - 25, y - 1), (x - 14, y + 4)]).dot(x + 9, y)
    return Show(13.0, draw)


@scene("rain-window", "Rain on the window", "Sky", when=wet)
def rain_window(a):
    drops = [(a.rng.randint(4, 124), a.rng.uniform(0, 8), a.rng.uniform(8, 26), a.rng.uniform(1.4, 2.8)) for _ in range(13)]

    def draw(c, t):
        art.rain(c, t, 14, 2)
        for x, at, v, r in drops:
            y = ((t + at) * v) % 84 - 10
            y += 2 * math.sin(y * 0.4)
            c.disc(x, y, r).line([(x, y - 3 - r * 2), (x, y)])
        c.box(0, 0, W, H, None, ON).line([(64, 0), (64, 64)], 3).line([(0, 31), (W, 31)], 3)
    return Show(11.0, draw)


@scene("snowfall", "Snow", "Sky", when=white)
def snowfall(a):
    def draw(c, t):
        art.snow(c, t, 26)
        h = 2 + t * 0.6
        c.poly([(0, 64), (0, 62 - h * 0.6), (40, 60 - h), (90, 62 - h * 0.5), (128, 60 - h), (128, 64)], ON)
        c.disc(96, 50, 8, OFF).ring(96, 50, 8).disc(96, 38, 6, OFF).ring(96, 38, 6).dot(94, 37).dot(98, 37).line([(102, 39), (106, 40)], 2).box(91, 28, 11, 5, ON)
        c.line([(88, 48), (80, 42 + wobble(t, 1.4, 2))])
    return Show(12.0, draw)


@scene("campfire", "A fire on the beach", "Places", when=lambda f: 2.2 if f["part"] == "evening" or f["night"] else 0.4)
def campfire(a):
    def draw(c, t):
        stars(c, t, 14, 26, 5)
        c.line([(0, 57), (W, 57)]).line([(50, 56), (76, 50)], 3).line([(52, 50), (78, 56)], 3)
        for i, (dx, h) in enumerate(((-7, 14), (0, 24), (7, 16), (3, 12))):
            f = h + wobble(t, 0.31 + i * 0.07, 4, i / 4)
            c.poly([(64 + dx - 5, 50), (64 + dx + wobble(t, 0.5, 2, i / 3), 50 - f), (64 + dx + 5, 50)], OFF if i == 3 else ON, ON)
        for i in range(5):
            k = (t * 0.4 + i / 5) % 1
            c.dot(64 + wobble(t, 1.8, 7 * k, i / 5), 32 - k * 30)
        for x, s in ((26, 1), (102, -1)):
            c.disc(x, 44, 5).poly([(x - 6, 57), (x + 6, 57), (x + 3, 48), (x - 3, 48)], ON).dot(x + s * 2, 43, OFF)
        c.line([(34, 50), (52, 42)]).disc(53, 41, 2)
    return Show(11.0, draw)


@scene("turtle", "A very old turtle", "Below", need=("days", 10))
def turtle(a):
    def draw(c, t):
        x, y = mix(150, -30, t / 15), 30 + wobble(t, 4, 5)
        f = wobble(t, 1.8, 7)
        for dx, s in ((-10, 1), (10, -1)):
            c.poly([(x + dx - 4, y + 4), (x + dx + 4, y + 4), (x + dx + 8 * s, y + 15 + f), (x + dx + 2 * s, y + 13 + f)], ON)
        c.disc(x - 24, y - 2, 6, OFF, 5).ring(x - 24, y - 2, 6, ry=5).dot(x - 27, y - 3).line([(x - 19, y), (x - 16, y)], 3)
        c.disc(x, y, 18, OFF, 11).ring(x, y, 18, 2, ry=11)
        for dx in (-9, 0, 9):
            c.poly([(x + dx - 4, y), (x + dx - 2, y - 5), (x + dx + 2, y - 5), (x + dx + 4, y), (x + dx + 2, y + 5), (x + dx - 2, y + 5)], OFF, ON)
        for i in range(5):
            k = (t * 0.3 + i / 5) % 1
            c.ring((i * 31 + 10) % W, 64 - k * 70, 1 + i % 2)
        for i in range(3):
            fish(c, x + 34 + i * 12, y - 10 + i * 8, t + i)
    return Show(15.0, draw)


@scene("hourglass", "The sands of time", "Big pictures", when=alone)
def hourglass(a):
    def draw(c, t):
        flip = smooth(part(t, 8, 9))
        k = part(t, 0, 8)
        cx, cy, v = 64, 32, 180 * flip
        at = lambda pts: place(pts, cx, cy, 1, v)  # noqa: E731
        c.line(at([(-16, -27), (16, -27)]), 3).line(at([(-16, 27), (16, 27)]), 3)
        c.line(at([(-13, -26), (-13, -18), (-2, 0), (-13, 18), (-13, 26)])).line(at([(13, -26), (13, -18), (2, 0), (13, 18), (13, 26)]))
        top = -20 + 18 * k
        w = 11 * (1 - k) + 0.5
        c.poly(at([(-w, top), (w, top), (0, -1)]), ON) if k < 0.97 else None
        h = 14 * k + 1
        c.poly(at([(-12, 25), (12, 25), (0, 25 - h)]), ON)
        if k < 0.97 and flip == 0:
            for i in range(5):
                c.dot(64 + (i % 2), 33 + (t * 30 + i * 5) % 22)
    return Show(10.5, draw)


@scene("warp", "Faster than the wind", "Odd")
def warp(a):
    n = 44 if a.big else 30
    rays = [(a.rng.uniform(0, 6.283), a.rng.random()) for _ in range(n)]

    def draw(c, t):
        v = 0.25 + 0.9 * smooth(part(t, 1, 3)) * (1 - smooth(part(t, 7, 8.5)))
        for ang, at in rays:
            z = 1 - ((at + t * 0.5) % 1)
            r = 5 / (z + 0.06)
            r2 = 5 / (z + 0.06 + v * 0.07)
            p, q = (64 + r * math.cos(ang) * 1.3, 32 + r * math.sin(ang)), (64 + r2 * math.cos(ang) * 1.3, 32 + r2 * math.sin(ang))
            c.line([q, p], 2 if z < 0.15 else 1)
    return Show(9.5, draw)


SOLIDS = {"cube": ([(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)]),
          "gem": ([(0, -1.5, 0), (0, 1.5, 0), (1.2, 0, 0), (0, 0, 1.2), (-1.2, 0, 0), (0, 0, -1.2)], [(0, 2), (0, 3), (0, 4), (0, 5), (1, 2), (1, 3), (1, 4), (1, 5), (2, 3), (3, 4), (4, 5), (5, 2)])}


@scene("solid", "A thing that turns", "Odd", need=("level", 9))
def solid(a):
    points, edges = SOLIDS[a.rng.choice(list(SOLIDS))]

    def draw(c, t):
        s = 17 * spring(part(t, 0, 0.8)) + 3 * math.sin(t * 1.3)
        u, v = t * 0.9, t * 0.6
        out = []
        for x, y, z in points:
            x, z = x * math.cos(u) - z * math.sin(u), x * math.sin(u) + z * math.cos(u)
            y, z = y * math.cos(v) - z * math.sin(v), y * math.sin(v) + z * math.cos(v)
            k = 4 / (4 + z)
            out.append((64 + x * s * k, 32 + y * s * k, z))
        for i, j in edges:
            c.line([out[i][:2], out[j][:2]], 2 if out[i][2] + out[j][2] < -0.6 else 1)
    return Show(10.0, draw)


@scene("knot", "Ropework", "Odd", need=("level", 6))
def knot(a):
    p, q = a.rng.choice(((3, 2), (5, 4), (3, 4), (5, 2)))

    def draw(c, t):
        n = int(160 * smooth(part(t, 0, 4.5)))
        ph = t * 0.35
        pts = [(64 + 54 * math.sin(p * i * 2 * math.pi / 160 + ph), 32 + 28 * math.sin(q * i * 2 * math.pi / 160)) for i in range(n + 1)]
        if len(pts) > 1:
            c.line(pts, 2 if a.big else 1)
            c.disc(*pts[-1], 3)
    return Show(10.5, draw)


@scene("gears", "The engine room", "Machines")
def gears(a):
    def gear(c, x, y, r, n, v):
        pts = []
        for i in range(n * 4):
            w = v + i * 2 * math.pi / (n * 4)
            rr = r if i % 4 < 2 else r - 4
            pts.append((x + rr * math.cos(w), y + rr * math.sin(w)))
        c.poly(pts, OFF, ON).ring(x, y, r * 0.3, 2)
        for i in range(3):
            w = v + i * 2.094
            c.line([(x + r * 0.35 * math.cos(w), y + r * 0.35 * math.sin(w)), (x + (r - 6) * math.cos(w), y + (r - 6) * math.sin(w))])

    def draw(c, t):
        v = t * 0.9
        gear(c, 38, 36, 25, 12, v)
        gear(c, 80, 24, 17, 8, -v * 1.5 + 0.2)
        gear(c, 108, 44, 15, 7, v * 1.72)
        for i in range(3):
            k = (t * 0.5 + i / 3) % 1
            c.ring(64 + wobble(t, 2, 4, i / 3), 60 - k * 24, 1 + k * 4) if k > 0.1 else None
    return Show(9.0, draw)


@scene("lanterns", "Paper lanterns", "Sky", when=night, need=("level", 10))
def lanterns(a):
    lot = [(a.rng.uniform(4, 120), a.rng.uniform(0, 80), a.rng.uniform(4, 8), a.rng.uniform(0.7, 1.4)) for _ in range(8)]

    def draw(c, t):
        stars(c, t, 10, 40, 6)
        for x, y0, v, s in lot:
            y = 78 - (y0 + t * v) % 92
            x += wobble(t, 5, 4, y0 / 80)
            c.poly([(x - 5 * s, y - 7 * s), (x + 5 * s, y - 7 * s), (x + 4 * s, y + 4 * s), (x - 4 * s, y + 4 * s)], OFF, ON)
            c.disc(x, y + 1, 1.6 + wobble(t, 0.4, 0.5, y0))
    return Show(13.0, draw)


@scene("radar", "The radar", "Machines", when=lambda f: 1.5 if (f["mesh"] or 0) > 0 else 0.5)
def radar(a):
    spots = [(a.rng.uniform(0, 6.28), a.rng.uniform(8, 26)) for _ in range(4)]

    def draw(c, t):
        for r in (10, 20, 30):
            c.ring(64, 32, r) if r == 30 else c.arc(64, 32, r, 0, 360)
        v = t * 1.6
        for i in range(8):
            w = v - i * 0.05
            if i in (0, 2, 5):
                c.line([(64, 32), (64 + 29 * math.cos(w), 32 + 29 * math.sin(w))], 2 if i == 0 else 1)
        for w, r in spots:
            if (v - w) % 6.283 < 2.2:
                c.disc(64 + r * math.cos(w), 32 + r * math.sin(w), 2)
        c.text(2, 2, "SCAN", 9).text(126, 52, "ALL", 9, "ra").text(126, 2, "CLEAR"[: int(t * 2) % 6], 9, "ra")
    return Show(9.0, draw)


# === Found by the progression's own dice (piratebox_progression.EVENT_FAMILIES) =========================
# They keep their rarity: the gallery names one only after it has been seen.

@found("shooting_star", "Shooting star", "Found")
def shooting_star(a):
    def draw(c, t):
        stars(c, t, 24, 44, 2)
        for at, y in ((1.2, 6), (4.6, 14)):
            k = (t - at) / 0.9
            if 0 < k < 1.3:
                x, yy = mix(8, 120, k), y + 26 * k
                for i in range(16):
                    if i % 3 != 2 or i < 6:
                        c.line([(x - i * 2.4, yy - i * 0.56), (x - i * 2.4 - 1.5, yy - i * 0.56)], 2 if i < 5 else 1)
                c.star(x, yy, 3)
        if t > 2.4:
            face(c, pose(a.look, "awe" if t < 6 else "peaceful", {"y": 14, "gap": 28, "ew": 14, "eh": 14, "pr": 4, "py": -0.8, "my": -4, "mw": 8, "bl": 0, "br": 0}))
    return Show(10.0, draw)


@found("message_bottle", "Message in a bottle", "Found")
def message_bottle(a):
    def draw(c, t):
        if t < 5.5:
            x = mix(132, 64, smooth(t / 5))
            y = art.wave_y(x, t, 42, 3)
            at = lambda p: place(p, x, y, 1.1, 62 + wobble(t, 2.2, 10))  # noqa: E731
            c.poly(at([(-3, -16), (3, -16), (3, -9), (7, -4), (7, 12), (-7, 12), (-7, -4), (-3, -9)]), OFF, ON).poly(at([(-3, -2), (3, -2), (3, 9), (-3, 9)]), ON).line(at([(-3, -17), (3, -17)]), 3)
            sea(c, t, 47, 3)
        else:
            k = spring(part(t, 5.5, 6.2))
            c.box(64 - 50 * k, 6, 100 * k, 50, OFF, ON, 3)
            if k > 0.9:
                for i, w in enumerate((62, 74, 50, 70)):
                    n = part(t, 6.3 + i * 0.5, 6.8 + i * 0.5)
                    c.line([(22 + j * 5 + j % 3, 16 + i * 8) for j in range(int(w * n / 5))]) if n > 0.1 else None
                heart(c, 100, 46, 5) if t > 8.4 else None
    return Show(11.0, draw)


@found("treasure_glimmer", "Glimmer", "Found")
def treasure_glimmer(a):
    def draw(c, t):
        c.poly([(0, 64), (0, 50), (30, 44), (64, 52), (100, 44), (128, 52), (128, 64)], OFF, ON)
        art.chest(c, 64, 54, smooth(part(t, 2, 4)) * 0.8, t)
        for i in range(12):
            v, r = i * 2.4 + t * 0.3, 18 + (i * 7) % 26
            c.star(64 + r * 1.5 * math.cos(v), 28 + r * 0.8 * math.sin(v), int(t * 3 + i) % 4) if t > 2 + i * 0.15 else None
    return Show(10.0, draw)


@found("reunion", "Reunion", "Found")
def reunion(a):
    def over(c, t, p):
        for i in range(10):
            k = (t * 0.35 + i * 0.137) % 1
            heart(c, (i * 37 + 9) % W, 66 - k * 74, 3 + i % 3) if abs((i * 37 + 9) % W - 64) > 34 else None
    return film([(1.2, "shock"), (1.2, "sad"), (3.4, lambda t: art.EXP["beam"] | {"x": wobble(t, 0.7, 5), "y": -abs(wobble(t, 0.7, 5))}), (3.2, ["love", {"y": -4}])], over=over)


@found("logbook", "The logbook", "Found")
def logbook(a):
    f = a.f
    rows = [x for x in (f["name"], f"Level {f['level']}, {f['title']}" if f["title"] else None, None if f["days"] is None else f"{f['days']:.0f} days on watch", None if not f["voyages"] else f"{f['voyages']:.0f} voyages") if x][:4]

    def draw(c, t):
        k = smooth(part(t, 0.3, 1.2))
        c.box(64 - 60 * k, 3, 120 * k, 58, OFF, ON, 2)
        if k == 1:
            c.line([(12, 3), (12, 60)])
            for i, row in enumerate(rows):
                n = int(max(0, t - 1.3 - i * 1.3) * 18)
                s = row
                while c.width(s, 9) > 106:
                    s = s[:-1]
                c.text(16, 8 + i * 13, s[:n], 9)
    return Show(10.0, draw)


@found("compass_spin", "The compass", "Found")
def compass_spin(a):
    def draw(c, t):
        c.ring(64, 32, 30, 2).ring(64, 32, 25)
        for i, w in enumerate("NESW"):
            v = i * math.pi / 2
            c.text(64 + 19 * math.sin(v), 32 - 19 * math.cos(v) - 5, w, 9, "ma")
        v = 720 * math.exp(-t * 0.55) * math.cos(t * 1.4) + 41
        c.poly(place([(0, -20), (4, 0), (-4, 0)], 64, 32, 1, v), ON).poly(place([(0, 20), (4, 0), (-4, 0)], 64, 32, 1, v), OFF, ON)
    return Show(9.0, draw)


@found("night_watch", "The night watch", "Found")
def night_watch(a):
    def draw(c, t):
        stars(c, t * 0.5, 18, 36, 8, lambda x, y: x < 40)
        art.moon(c, 20, 18, 12, 0.18 if a.f["moon"] is None else a.f["moon"])
        x = mix(44, 110, 0.5 - 0.5 * math.cos(t * 0.45))
        c.line([(34, 58), (124, 58)], 2)
        for i in range(36, 124, 10):
            c.line([(i, 58), (i, 52)])
        c.line([(34, 52), (124, 52)]).disc(x, 36, 4).poly([(x - 5, 52), (x + 5, 52), (x + 3, 41), (x - 3, 41)], ON)
        s = 1 if math.sin(t * 0.45) > 0 else -1
        c.line([(x, 42), (x + s * 8, 44)]).box(x + s * 8 - 2, 44, 5, 6, OFF, ON)
        for i in range(6):
            v = i * 1.047 + t * 0.2
            c.dot(x + s * 8 + 7 * math.cos(v), 47 + 6 * math.sin(v))
    return Show(13.0, draw)


@found("whale", "The whale", "Found")
def whale(a):
    def draw(c, t):
        c.ring(112, 12, 6)
        up = smooth(part(t, 1, 3)) * (1 - smooth(part(t, 7.4, 8.6)))
        x, y = mix(86, 50, part(t, 0, 9)), 78 - 34 * up
        c.disc(x, y, 34, OFF, 19).ring(x, y, 34, 2, ry=19).disc(x - 22, y - 5, 2).line([(x - 33, y + 3), (x - 16, y + 5)])
        for i in range(5):
            c.line([(x - 26 + i * 5, y + 9), (x - 22 + i * 5, y + 14)])
        if 3.2 < t < 6.8:
            h = 22 * spring(part(t, 3.2, 3.8))
            for s in (-1, 1):
                for j in range(2):
                    c.line([(x - 6, y - 19), (x - 6 + s * (3 + j * 3), y - 19 - h * (0.9 - j * 0.2)), (x - 6 + s * (9 + j * 4), y - 17 - h * 0.45 + wobble(t, 0.4, 2))])
        tail = smooth(part(t, 8.6, 9.6)) * (1 - smooth(part(t, 11, 12)))
        if tail > 0.02:
            c.poly(place([(-3, 26), (-4, 8), (-22, -6), (-18, -13), (-4, -7), (0, -2), (4, -7), (18, -13), (22, -6), (4, 8), (3, 26)], 46, 66 - 34 * tail, 1, wobble(t, 2, 8)), ON)
        sea(c, t, 46, 2.5)
    return Show(13.0, draw)


@found("lighthouse", "The lighthouse", "Found")
def lighthouse(a):
    def draw(c, t):
        stars(c, t, 14, 30, 3, lambda x, y: x < 46)
        v = t * 1.1
        reach = math.cos(v)
        if abs(reach) > 0.08:
            x = 28 + 120 * reach
            c.shade(2 if reach > 0.4 else 1, lambda m: m.poly([(28, 15), (x, 15 - 11 * abs(reach) - 3), (x, 15 + 11 * abs(reach) + 3)], ON), True)
        c.poly([(20, 52), (23, 21), (33, 21), (36, 52)], OFF, ON)
        for y in (28, 38):
            c.poly([(22.4, y), (33.8, y), (34.6, y + 5), (21.8, y + 5)], ON)
        c.box(22, 11, 13, 10, OFF, ON).disc(28, 16, 3).poly([(21, 11), (35, 11), (28, 5)], ON)
        c.poly([(4, 64), (12, 53), (44, 52), (56, 64)], OFF, ON)
        ship(c, mix(140, 84, t / 14), 49, t, 0.55, wobble(t, 2.6, 5), True)
        sea(c, t, 54, 1.8)
    return Show(14.0, draw)


@found("ghost_ship", "The ghost ship", "Found")
def ghost_ship(a):
    def draw(c, t):
        s = Canvas()
        ship(s, mix(140, -20, t / 14), 46 + wobble(t, 3.4, 2), t, 1.1, wobble(t, 3.4, 4), True, dark=True)
        seen = math.sin(t * 0.9) * 0.5 + 0.5
        if seen > 0.75:
            c.img.paste(ON, (0, 0), s.img)
        else:
            c.img.paste(ON, (0, 0), art.ImageChops.logical_and(s.img, art.TONE[4 if seen > 0.3 else 2]))
        for i in range(4):
            c.line([(x, 50 + i * 4 + 1.5 * math.sin(x * 0.05 + t * 0.5 + i)) for x in range((i * 13) % 20, 128, 6)][:: 1 + i % 2])
    return Show(14.0, draw)


# === Answers to events ======================================================================================

@event("level-up", "A new level")
def level_up(a, level=12, title="Quartermaster", **_):
    def draw(c, t):
        if t < 1.6:
            k = t / 1.6
            for i in range(14):
                v = i * 0.449
                r = 8 + 60 * k
                c.line([(64 + r * math.cos(v), 32 + r * 0.6 * math.sin(v)), (64 + (r + 10) * math.cos(v), 32 + (r + 10) * 0.6 * math.sin(v))], 2)
            c.text(64, 32 - 6, "LEVEL UP!", 14, "ma", bold=True) if k > 0.3 else None
            return
        c.box(0, 0, W, H, None, ON, 4)
        k = spring(part(t, 1.6, 2.3))
        c.text(64, 2 + 20 * (1 - k), str(level), 32, "ma", bold=True)
        for s in (-1, 1):
            c.star(64 + s * 46, 20 + wobble(t, 1.5, 3), 2 + int(t * 4) % 2)
            art.skull(c, 64 + s * 46, 20, False) if t > 3 else None
        c.fit(64, 45, title, (12, 11, 9), W - 8, bold=False) if t > 2.6 else None
    return Show(7.0, draw)


@event("achievement", "An achievement")
def achievement(a, name="Example medal", heading="ACHIEVEMENT", **_):
    def draw(c, t):
        c.text(64, 1, heading, 9, "ma")
        k = spring(part(t, 0.2, 1.0))
        y = 27 - 34 * (1 - k)
        w = abs(math.cos(min(t, 2.4) * 4)) if t < 2.35 else 1
        c.ring(64, y + 2, 14 * max(0.08, w), 2, ry=14)
        if w > 0.6:
            art.skull(c, 64, y + 2, False)
        for i in range(8):
            v = i * 0.785 + t * 0.5
            c.line([(64 + 18 * math.cos(v), y + 2 + 16 * math.sin(v)), (64 + 24 * math.cos(v), y + 2 + 20 * math.sin(v))]) if t > 2.2 and (i + int(t * 3)) % 2 else None
        c.fit(64, 50, name, (11, 9), W - 4) if t > 1.2 else None
    return Show(6.5, draw)


@event("charger", "Charger connected")
def charger(a, percent=None, **_):
    def over(c, t, p):
        k = smooth(part(t, 0.2, 1.0))
        x = mix(140, 92, k)
        c.box(x, 24, 14, 14, ON, ON, 2).line([(x - 6, 27), (x, 27)], 2).line([(x - 6, 34), (x, 34)], 2).line([(x + 14, 31), (140, 31)], 2)
        if 1.0 < t < 1.6:
            for i in range(6):
                v = 2.2 + i * 0.35
                c.line([(84 + 4 * math.cos(v), 31 + 5 * math.sin(v)), (84 + 11 * math.cos(v), 31 + 12 * math.sin(v))])
        if t > 2.4 and percent is not None:
            caption(c, f"Charging at ~{percent:.0f}%", 54)
    return film([(1.0, ["curious", {"x": -18, "px": 0.9}]), (0.6, ["shock", {"x": -18}], 0.06), (1.6, ["starstruck", {"x": -18, "y": -4}]), (2.4, ["beam", {"x": -18, "y": -4}])], over=over)


@event("unplugged", "On battery")
def unplugged(a, percent=None, **_):
    def over(c, t, p):
        x = mix(92, 150, smooth(part(t, 0.5, 1.4)))
        c.box(x, 24, 14, 14, ON, ON, 2).line([(x - 6, 27), (x, 27)], 2).line([(x - 6, 34), (x, 34)], 2).line([(x + 14, 31), (150, 31)], 2)
        if t > 1.8 and percent is not None:
            caption(c, f"On battery, ~{percent:.0f}%", 54)
    return film([(0.8, ["idle", {"x": -18, "px": 0.9}]), (1.0, ["surprised", {"x": -12, "px": 0.9}]), (2.6, ["determined", {"y": -4}])], over=over)


@event("fix", "Satellites found")
def fix(a, sats=None, **_):
    def draw(c, t):
        c.ring(64, 74, 44)
        c.line([(20, 63), (108, 63)])
        n = int(min(sats or 4, 8))
        for i in range(n):
            v = math.radians(205 + i * 130 / max(1, n - 1) + wobble(t, 6, 3))
            x, y = 64 + 56 * math.cos(v), 64 + 52 * math.sin(v)
            if t > i * 0.25:
                c.box(x - 2, y - 2, 5, 5, ON).line([(x - 7, y), (x + 7, y)])
            if t > 0.6 + i * 0.25:
                k = (t * 1.5 + i * 0.3) % 1
                c.disc(mix(x, 64, k), mix(y, 44, k), 1)
        c.disc(64, 40, 4).poly([(60, 41), (68, 41), (64, 50)], ON).disc(64, 40, 1.5, OFF)
        if t > 2:
            c.box(24, 52, 80, 12, OFF, OFF)
            caption(c, "Found me!" if sats is None else f"{sats:.0f} satellites", 53)
    return Show(5.5, draw)


@event("cast-off", "Under way")
def cast_off(a, words="Under way!", **_):
    def draw(c, t):
        x = mix(34, 150, smooth(part(t, 1.2, 6.5)))
        c.line([(0, 44), (18, 44)], 3).line([(6, 44), (6, 60)], 2).line([(14, 44), (14, 60)], 2)
        if t < 1.6:
            c.line([(14, 42), (x - 18, 40)])
        ship(c, x, art.wave_y(x, t, 47, 2), t, 1, wobble(t, 2.4, 4))
        sea(c, t, 50, 2)
        if t > 2:
            c.text(2, 2, words, 9)
    return Show(7.0, draw)


@event("anchored", "Anchor down")
def anchored(a, words="Anchor down.", **_):
    def draw(c, t):
        ship(c, 64, art.wave_y(64, t, 26, 1.5), t, 0.75, wobble(t, 3, 3), sails=False)
        y = min(50, 30 + t * 12)
        c.line([(80 - 12, 22), (72, y)])
        c.sprite(art.ANCHOR, 67, y)
        c.line([(x, 28 + 1.5 * math.sin((x + t * 9) / 5)) for x in range(0, 130, 4)]).line([(0, 62), (W, 62)])
        if y >= 50 and t < 3:
            c.ring(60, 60, 2).ring(86, 59, 3)
        c.text(2, 40, words, 9) if t > 2 else None
    return Show(6.0, draw)


@event("sunrise", "Sunrise")
def sunrise(a, rising=True, **_):
    def draw(c, t):
        k = smooth(part(t, 0.3, 8))
        y = mix(58, 22, k) if rising else mix(22, 60, k)
        r = 13
        c.disc(64, y, r)
        for i in range(12):
            v = i * 0.5236 + t * 0.1
            n = 6 + 3 * (i % 2)
            c.line([(64 + (r + 4) * math.cos(v), y + (r + 4) * math.sin(v)), (64 + (r + 4 + n) * math.cos(v), y + (r + 4 + n) * math.sin(v))])
        c.box(0, 45, W, 19, OFF, OFF)
        sea(c, t * 0.6, 46, 1.2, 40, 8, flecks=False)
        for i in range(5):
            w = 4 + i * 2 + wobble(t, 1.5, 2, i / 5)
            c.line([(64 - w, 49 + i * 3), (64 + w, 49 + i * 3)])
        gull(c, mix(-10, 138, t / 9), 10, t) if rising else stars(c, t, int(14 * k), 34, 2, lambda x, yy: math.hypot(x - 64, yy - y) < 26)
    return Show(9.0, draw)


@event("sunset", "Sunset")
def sunset(a, **_):
    return sunrise(a, False)


@event("guest", "A guest")
def guest(a, n=1, **_):
    def over(c, t, p):
        if t > 1:
            caption(c, "Welcome aboard!" if n == 1 else f"{n:.0f} aboard!", 54)
        for i in range(3):
            k = part(t, 0.8 + i * 0.4, 2.4 + i * 0.4)
            heart(c, 104 + i * 6, 44 - 36 * k, 3) if 0 < k < 1 else None
    return film([(0.7, "surprised", 0.1), (1.0, ["excited", {"y": -5}]), (2.0, lambda t: art.EXP["laugh"] | {"y": -6 - abs(wobble(t, 0.6, 4)), "x": -6}), (1.6, ["wink", {"y": -5}])], over=over, worn=a.dress)


@event("farewell", "A guest leaves")
def farewell(a, **_):
    return film([(1.2, ["wistful", {"px": 0.8}]), (1.4, lambda t: {"x": wobble(t, 0.7, 4), "px": 0.8, "mc": 0.3}), (1.4, "content")])


@event("sync", "Supplies from shore")
def sync(a, **_):
    def draw(c, t):
        c.line([(74, 57), (W, 57)], 2)
        n = 5
        for i in range(n):
            k = part(t, 0.6 + i * 0.8, 1.4 + i * 0.8)
            if k > 0:
                x, y = 86 + (i % 3) * 13 - (6 if i > 2 else 0), 46 - (11 if i > 2 else 0)
                c.box(mix(30, x, k), mix(34, y, k) - 14 * math.sin(k * math.pi), 11, 11, OFF, ON).line([(mix(30, x, k) + 1, mix(34, y, k) - 14 * math.sin(k * math.pi) + 5), (mix(30, x, k) + 10, mix(34, y, k) - 14 * math.sin(k * math.pi) + 5)])
        ship(c, 32, art.wave_y(32, t, 50, 1.5), t, 0.9, wobble(t, 3, 2), sails=False)
        c.line([(x, 54 + 1.5 * math.sin((x + t * 8) / 5)) for x in range(0, 74, 4)])
        c.text(2, 2, "Fresh supplies!", 9) if t > 2 else None
    return Show(6.5, draw)


@event("low-supply", "The supply dips")
def low_supply(a, **_):
    def over(c, t, p):
        c.poly([(16, 10), (9, 24), (15, 24), (11, 36), (22, 20), (16, 20), (20, 10)], ON if int(t * 4) % 2 else OFF, ON)
        caption(c, "5 V supply is low", 54)
    return film([(0.8, ["shock", {"y": -4}], 0.1), (3.0, ["worried", {"y": -4}])], over=over)


@event("bell", "The ship's bell")
def bell(a, strokes=1, **_):
    """Eight bells to a watch, one more every half hour."""
    def draw(c, t):
        hit = t < strokes * 0.7 + 0.3 and t % 0.7 < 0.35
        v = wobble(t, 0.7, 13) * (1 if t < strokes * 0.7 + 0.6 else math.exp(-(t - strokes * 0.7)))
        c.line([(40, 4), (88, 4)], 3)
        c.poly(place([(-6, 6), (-9, 20), (-13, 34), (-18, 38), (18, 38), (13, 34), (9, 20), (6, 6)], 64, 4, 1, v), OFF, ON).line(place([(-15, 33), (15, 33)], 64, 4, 1, v)).disc(*place([(0, 42)], 64, 4, 1, v * 1.5)[0], 3)
        if hit:
            for s in ((-35, 35), (145, 215)):
                c.arc(64, 26, 30, *s).arc(64, 26, 38, *s)
        n = min(strokes, int(t / 0.7) + 1)
        for i in range(n):
            c.disc(64 - (strokes - 1) * 4 + i * 8 + (i // 2) * 2 - (strokes // 2), 58, 2)
    return Show(strokes * 0.7 + 1.6, draw)


@event("hello", "Good morning")
def hello(a, words="Ahoy!", **_):
    return film([(0.6, ["neutral", {"y": 50}]), (1.0, ["curious", {"y": 22, "px": 0}], 0.4), (2.6, ["laugh", {"y": -5}], 0.3), (1.4, ["wink", {"y": -5}])], over=lambda c, t, p: caption(c, words, 54) if t > 1.7 else None, worn=a.dress)


@event("quip", "A thought")
def quip(a, words="", anim=None, **_):
    """The familiar flourish, alive: the joke is typed under a face that means it."""
    looks = a.rng.sample(("smug", "grin", "wink", "sly", "thinking", "salty", "deadpan", "cool"), 2)
    n = len(words) / 16 + 0.4

    def over(c, t, p):
        if words:
            s = words[: int(max(0, t - 0.3) * 16)]
            c.fit(64, 53, words, (9,)) if len(s) >= len(words) else c.text(64 - min(124, c.width(words, 9)) / 2, 53, s, 9)
    return film([(n, [looks[0], {"y": -6}]), (3.0, [looks[1], {"y": -6}]), (1.2, ["content", {"y": -5}])], over=over, worn=a.dress or ("bandana",))


# === Answers to what the LCD is playing (docs/LCD-FLAIR.md) ==================================================
# LCD animation -> what the OLED does meanwhile. f(a, seconds) -> Show

def watching(*names, worn=(), words=None, under=None):
    """The face looks down at the other display, where something happens."""
    def make(a, secs):
        beats, t = [], 0.0
        while t < secs:
            n = a.rng.uniform(1.4, 2.8)
            beats.append((n, [a.rng.choice(names), {"py": 0.95, "px": a.rng.uniform(-0.8, 0.8), "y": 2, "bl": 0, "br": 0}]))
            t += n
        return film(beats, over=(lambda c, t, p: caption(c, words, 54)) if words else None, under=under, worn=worn)
    return make


def as_scene(name, shelf=None):
    def make(a, secs):
        s = (shelf or SCENES)[name].make(a)
        return s
    return make


PAIRS = {
    "ship": as_scene("sail"), "whale": watching("awe", "surprised", "excited", words="Did you see that?"), "kraken": as_scene("kraken"), "storm": as_scene("storm"),
    "fish": watching("curious", "greedy", "focus", worn=("snorkel",)), "bubbles": lambda a, s: ACTS["soap"].make(a), "lighthouse": watching("dreamy", "content", under=lambda c, t, p: stars(c, t, 16, 22)),
    "treasure": watching("greedy", "starstruck", "grin"), "bottle": watching("curious", "thinking"), "cannon": as_scene("battle"), "flag": watching("salty", "determined", worn=("tricorne",)), "parrot": lambda a, s: ACTS["parrot-visit"].make(a),
    "cat": watching("love", "beam", words="Good kitty."), "crabs": lambda a, s: ACTS["crab-walk"].make(a), "anchor": lambda a, s: EVENTS["anchored"].make(a), "star": watching("awe", "peaceful", under=lambda c, t, p: stars(c, t, 20, 20)),
    "night": lambda a, s: ACTS["stargaze"].make(a), "doubloon": watching("greedy", "awe", "sly"), "compass": watching("focus", "thinking"), "invaders": watching("determined", "gulp", "grin"), "pong": lambda a, s: ACTS["pong"].make(a),
    "snake": watching("focus", "worried", "cross_eyed"), "matrix": watching("cool", "deadpan", worn=("sunglasses",)), "plasma": watching("dizzy", "awe"), "warp": as_scene("warp"), "gears": as_scene("gears"), "equalizer": lambda a, s: ACTS["dance"].make(a),
    "hearts": watching("love", "beam"), "heartline": watching("love", "content"), "fireworks": watching("awe", "starstruck", "laugh"), "countdown": watching("gulp", "excited", "worried"), "christmas": watching("beam", "awe", worn=("santa",)),
    "spooks": lambda a, s: ACTS["ghost"].make(a), "pirate-day": watching("salty", "grin", worn=("tricorne", "eyepatch")), "new-year": watching("laugh", "starstruck", worn=("party",)),
}

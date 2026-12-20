#!/usr/bin/env python3
"""Flair's full-screen shows (docs/LCD-FLAIR.md). Ornaments: they measure
nothing, earn nothing and end by themselves.

A show is a generator (data, random, big) -> steps (cells, seconds[, (face, text,
seconds)]); the third part is the OLED's answer at that moment. `big` is Maximum
Flair. Eight characters of our own is all the glass has, so every show is built
from one of four tricks:
  in place   a drawing of up to 8 cells whose dots change, cells never
  tiles      a few characters repeated over the whole glass, all moving at once
  cut-outs   drawings that travel from cell to cell
  letters    plain ROM characters, which cost nothing
"""
import math
import time

from piratebox_lcd_flair import COLS, FULL, LOWER, NONE, ROWS, UPPER, Grid, banner, bitmap, blocks, cells_of, column, paint, rolled, sea, shifted, sprite, wave, wide
from piratebox_lcd_gauges import BOAT, flowing
from piratebox_lcd_pages import battery, clean, get, hhmm, hardware_faults, piratebox_trip, visitors, wrap
from piratebox_lcd_panel import SYMBOLS, art

T = 0.12
HEART = SYMBOLS["♥"]

# --- Drawings (one dot is one '#') ---------------------------------------------------

SHIP = sprite(
    ".......#.......", "......##.......", ".....###.##....", "....####.###...", "...#####.####..", "..######.#####.", ".#######.######", ".......#.......",
    ".......#.......", ".......#.......", "###############", ".#############.", "..#.##.##.##...", "..###########..", "...#########...", "...............")
GHOST_SHIP = sprite(
    ".......#.......", "......#........", ".....#.#.#.....", "....#..#..#....", "...#...#...#...", "..#.#..#.#..#..", ".#######.######", ".......#.......",
    "...............", ".......#.......", "#.#.#.#.#.#.#.#", ".#...........#.", "..#.#..#..#.#..", "..#.........#..", "...#.#.#.#.#...", "...............")
CHEST = [sprite(*rows) for rows in (
    ("....................", "....................", "....................", "...##############...", "..#..............#..", ".#................#.", ".#......####......#.", ".##################.",
     ".#......#..#......#.", ".#......####......#.", ".#................#.", ".#................#.", ".##################.", "....................", "....................", "...................."),
    ("....................", "...##############...", "..#..............#..", ".#................#.", ".##################.", "....................", ".....#..#...#..#....", ".##################.",
     ".#......#..#......#.", ".#......####......#.", ".#................#.", ".#................#.", ".##################.", "....................", "....................", "...................."),
    ("..################..", ".#................#.", ".#................#.", ".##################.", "......#...#...#.....", "....###.###.###.#...", "...##############...", ".##################.",
     ".#......#..#......#.", ".#......####......#.", ".#................#.", ".#................#.", ".##################.", "....................", "....................", "...................."))]
PARROT = [sprite(*rows) for rows in (
    (".....####...........", "....######..........", "...##.#####.........", "..########..........", ".##.######..........", ".#..#######.........", "....########........", "....##.######.......",
     "....##..######......", "....###..#####......", ".....####.####......", "......#########.....", ".......#...#.####...", ".......#...#..####..", "####################", "...................."),
    (".....####......###..", "....######...#####..", "...##.#####.######..", "..###############...", ".##.############....", ".#..###########.....", "....#########.......", "....########........",
     "....########........", "....#########.......", ".....#########......", "......#########.....", ".......#...#.####...", ".......#...#..####..", "####################", "...................."))]
PARROT_TALK = sprite(
    ".....####...........", "....######..........", ".####.#####.........", "##########..........", "....######..........", "###.#######.........", "....########........", "....##.######.......",
    "....##..######......", "....###..#####......", ".....####.####......", "......#########.....", ".......#...#.####...", ".......#...#..####..", "####################", "....................")
WHALE = sprite(
    "....................", "....................", "#..#................", "##.#....#######.....", ".###..############..", "..##.##############.", "..#################.", "..##############.###",
    "...#################", "....###########.....", ".....#############..", ".......##########...", "....................", "....................", "....................", "....................")
CAT = [sprite(*rows) for rows in (
    ("#.........#...#", ".#........##.##", ".#........#####", ".#........#.#.#", "..#########.###", "..#############", "...##########..", "...##########..",
     "...##########..", "...##.##.##.#..", "...#..#...#.#..", "..##.##..##.##.", "...............", "...............", "...............", "..............."),
    ("..........#...#", "##........##.##", "..#.......#####", "..#.......#.#.#", "..#########.###", "..#############", "...##########..", "...##########..",
     "...##########..", "...#.##..##.#..", "....##....##...", "....##....##...", "...............", "...............", "...............", "..............."))]
FISH = [sprite("...#####...#...", ".########.##...", "##.########....", "###########....", ".##########....", "..#######.##...", "....###....#...", "..............."),
        sprite("...#####.......", ".########..#...", "##.#########...", "###########....", ".###########...", "..#######..#...", "....###........", "...............")]
CRAB = [
    sprite("##.......##....", "##..#.#..##....", ".#..#.#..#.....", "..#######......", ".#########.....", "..#######......", ".#.#...#.#.....", "#..#...#..#...."),
    sprite("...............", "##..#.#..##....", "##..#.#..##....", ".#########.....", ".#########.....", "..#######......", "..#.#.#.#......", ".#..#.#..#.....")]
INVADER = [sprite("..#....#..", "...#..#...", "..######..", ".##.##.##.", "##########", "#.######.#", "#.#....#.#", "...#..#..."),
           sprite("..#....#..", "#..#..#..#", "#.######.#", "###.##.###", "##########", ".########.", "..#....#..", ".#......#.")]
SKULL = ("...##########.......", "..############......", ".##############.....", ".##..####..####.....", ".#....##....###.....", ".##..####..####.....", ".######..######.....", "..############......",
         "...#.##.##.#........", "...#.##.##.#...#....", "##..........###.....", "..###....###........", ".....####...........", "..###....###........", "##..........###.....", "....................")
BOTTLE = sprite("..............#", ".#######....###", "#.......#####.#", "#..####.......#", "#..####.......#", "#.......#####.#", ".#######....###", "..............#")
TREE = sprite("....#.....", "...###....", "....#.....", "...###....", "..#####...", "...###....", "..#####...", ".#######..",
              "..#####...", ".#######..", "#########.", "...###....", "...###....", "..........", "..........", "..........")
SPOOK = [sprite("..######..", ".########.", "##..##..##", "##..##..##", "##########", "##########", "##########", "#.##..##.#"),
         sprite("..######..", ".########.", "#..##..###", "#..##..###", "##########", "##########", "##########", ".##.##.##.")]
ANCHOR = sprite("......###......", ".....#...#.....", "......###......", ".......#.......", "...#########...", ".......#.......", ".......#.......", ".......#.......",
                "#......#......#", "##.....#.....##", "###....#....###", ".##....#....##.", "..###..#..###..", "....#######....", "......###......", ".......#.......")
LOCK = [sprite("....#####......", "...##...##.....", "...#.....#.....", "...#.....#.....", "...#.....#.....", "..#########....", "..#########....", "..####.####....",
               "..###...###....", "..####.####....", "..####.####....", "..#########....", "..#########....", "...............", "...............", "..............."),
        sprite(".........#####.", "........##...##", "........#.....#", "........#......", "........#......", "..#########....", "..#########....", "..####.####....",
               "..###...###....", "..####.####....", "..####.####....", "..#########....", "..#########....", "...............", "...............", "...............")]
PLUG = sprite("..........####......", "..........######....", "......##########....", "......###########...", "..........######....", "..........#######...", "..........#########.", "..........##########",
              "..........##########", "..........#########.", "..........#######...", "..........######....", "......###########...", "......##########....", "..........######....", "..........####......")
BOLT = art("00011 00110 01100 11111 00110 01100 11000 10000")
CRATE = art("11111 10001 11011 10101 10101 11011 10001 11111")
SAT = sprite("###..........##", "#.#.#.###.#.#.#", "###.#.###.#.###", "#.#.#######.#.#", "###.#.###.#.###", "#.#.#.###.#.#.#", "###....#....###", ".......#.......")
CROSS = art("00100 00100 00000 11011 00000 00100 00100 00000")


# --- Helpers ---------------------------------------------------------------------------------------

def hold(g, seconds, face=None):
    return (g, seconds, face) if face else (g, seconds)


def starry(rng, n, rows=ROWS):
    return [(rng.randrange(rows), rng.randrange(COLS), rng.randrange(9)) for _ in range(n)]


def stars(g, sky, i):
    for r, c, p in sky:
        g.text(r, c, "*" if (i // 2 + p) % 9 == 0 else "+" if (i // 2 + p) % 9 == 1 else ".")
    return g


def ship_name(d):
    return clean(get(d["prog"], "device", "name", kind=str) or "PirateBox")


def reveal(text, r=0, steps=6, seconds=T):
    """A big word grows out of its middle row."""
    b = bitmap(text)
    for i in range(1, steps + 1):
        part = [row if abs(y - 2) < i * 3 / steps else [0] * len(row) for y, row in enumerate(b)]
        yield blocks(Grid(), r, (COLS - len(b[0])) // 2, part), seconds


# --- At sea --------------------------------------------------------------------------------------------

def ship(d, rng, big):
    """A ship sails by. Seldom it is another one."""
    ghost, left = rng.random() < 0.08, rng.random() < 0.5
    hull, sky = GHOST_SHIP if ghost else SHIP, starry(rng, 7, 2) if ghost or d["local"].tm_hour >= 21 or d["local"].tm_hour < 5 else []
    gull = rng.randrange(3, 12)
    look = ("look_right", "look_left") if left else ("look_left", "look_right")
    n = 46
    for i in range(n):
        g = Grid()
        stars(g, sky, i)
        if not sky:
            x = gull + i // 5
            g.text(0, x, "v" if i % 6 < 3 else "-").text(0, x + 3, "-" if i % 6 < 3 else "v")
        sea(g, i / 11 if left else -i / 11)
        x = round(-3 + i * 26 / n) if left else round(20 - i * 26 / n)
        if not (ghost and i % 9 in (4, 5)):
            g.stamp(1, x, hull)
            if not ghost and i % 4 < 2:
                g.text(2, x - 1 if left else x + 3, "'")
        face = (look[0], "Sail ho!" if not ghost else "Wait...", 2.0) if i == 1 else ("surprised", "A ghost ship?!" if ghost else "", 2.0) if i == n // 2 else (look[1], "Fair winds!" if not ghost else "", 2.0) if i == n - 14 else None
        yield hold(g, T, face)


def lighthouse(d, rng, big):
    """The beam sweeps over the water."""
    tower = sprite(".........#", "........##", ".......###", ".......#.#", ".......###", "........##", "........##", "........##",
                   "........##", ".......###", ".......###", ".......###", ".......###", "......####", "......####", "......####")
    tower = [a + b for a, b in zip(tower, sprite("#.........", "##........", "###.......", "#.#.......", "###.......", "##........", "##........", "##........",
                                                 "##........", "###.......", "###.......", "###.......", "###.......", "####......", "####......", "####......"))]
    tower = [[c for c in row[1:3]] for row in tower]
    sky = starry(rng, 8, 2)
    for i in range(48 if big else 36):
        g = stars(Grid(), sky, i)
        a = i / 12 * 2 * math.pi
        reach = round(9 * math.cos(a))
        for k in range(1, abs(reach) + 1):
            x = 9 - k if reach < 0 else 10 + k
            g.text(1, x, "=" if k < 4 else "-")
            if k > 4:
                g.text(0, x, "-" if k % 2 else " ").text(2, x, "-" if k % 2 else " ")
        sea(g, i / 14)
        g.stamp(1, 9, tower)
        yield hold(g, T, ("look_left", "", 1.5) if i == 2 else ("look_right", "", 1.5) if i == 18 else ("content", "Safe harbour", 2.5) if i == 30 else None)


def treasure(d, rng, big, title=None, lines=None):
    """A chest opens. With a title: an achievement, by the name Progression gave it."""
    empty = title is None and rng.random() < 0.1
    for i in range(8):                                     # it rattles first
        yield hold(Grid().stamp(1, 8 + (i % 2 if i > 2 else 0), CHEST[0]), T, ("curious", "What's in there?", 2.0) if i == 1 else None)
    yield Grid().stamp(1, 8, CHEST[1]), T * 2
    coins = [(rng.uniform(-1, 1), rng.uniform(1.2, 2.4)) for _ in range(0 if empty else 14 if big else 8)]
    for i in range(14):
        g = Grid()
        for vx, vy in coins:
            t = i * 0.3
            y, x = 1 - vy * t + 0.55 * t * t, 9.5 + vx * 2.6 * t
            if i and 0 <= y < ROWS:
                g.text(int(y), round(x), "*" if (i + int(vx * 9)) % 3 else "o")
        g.stamp(1, 8, CHEST[2])
        if empty and i > 6:
            g.text(0, 5, "...a sock?")
        yield hold(g, T, ("confused", "A sock?", 2.5) if empty and i == 7 else ("surprised", "Treasure!", 2.5) if i == 1 and not empty else None)
    if title:
        rows = [f"* {title} *"] + (wrap(lines[0], rows=2) if lines else [])
        g = Grid().centre(0, rows[0][:COLS])
        yield g.copy(), 0.5
        for r, row in enumerate(rows[1:], 1):
            for n in range(2, len(row) + 2, 2):
                yield g.copy().text(r, (COLS - len(row)) // 2, row[:n] + "_"), T * 0.7
            g.centre(r, row)
        for i in range(18 if big else 12):
            h = g.copy()
            for c in range(COLS):
                h.text(3, c, "*" if (c - i) % 6 == 0 else "." if (c - i) % 3 == 0 else " ")
            yield hold(h, 0.2, ("happy", "Well earned!", 3.5) if i == 0 else None)


def anchor(d, rng, big, word="ANCHORED", line=""):
    """Down it goes, chain and all."""
    x = 3
    for i in range(-2, 3):
        g = Grid()
        for r in range(max(0, i)):
            g.text(r, x + 1, "8")
        g.stamp(i, x, ANCHOR)
        yield hold(g, T * 1.8, ("look_left", "Let go!", 2.0) if i == -2 else None)
    for i in range(6):
        g = Grid().text(0, x + 1, "8").text(1, x + 1, "8").stamp(2, x, ANCHOR)
        for k in range(1, 4):
            if i >= k:
                g.text(3, x - k, "." if i - k else "'").text(3, x + 2 + k, "." if i - k else "'")
        g.text(1, 8, word[:i * 2 + 2])
        if i > 2:
            g.text(2, 8, line[:12])
        yield g, T * 1.5
    yield hold(g, 2.5, ("happy", "Solid ground.", 3.0))


def whale(d, rng, big):
    """There she blows."""
    for i in range(40):
        up = 5 <= i <= 34
        g = Grid()
        if up:                                              # the whale needs all eight characters
            g.text(3, 0, "".join("-="[(c + i) % 4 == 0] for c in range(COLS)))
        else:
            sea(g, i / 12)
        x = 12 - i // 8
        if up:
            g.stamp(1, x, WHALE)
            s = (i - 5) % 15
            if s < 8:
                for k, row in enumerate(("' . '", " ':' ")):
                    g.text(0, x + 1, (row if s % 2 else row[::-1])[:5])
        yield hold(g, T * 1.2, ("surprised", "There she blows!", 3.0) if i == 6 else ("wistful", "Bye, whale.", 2.0) if i == 33 else None)


def fishes(d, rng, big):
    """One swims by; sometimes something larger comes after it."""
    shark = rng.random() < 0.2
    school = [(rng.randrange(4), k * 4 + rng.randrange(3)) for k in range(4 if big else 2)]
    bubbles = [(rng.randrange(COLS), rng.randrange(8)) for _ in range(5)]
    for i in range(44):
        g = Grid()
        for c, p in bubbles:
            g.text(3 - (i // 3 + p) % 5, c, "o" if p % 2 else ".")
        for r, off in school:
            g.stamp(r, 20 - i * (1 if not shark or i < 22 else 2) // 1 + off - (0 if i < 22 or not shark else -22), FISH[i // 2 % 2])
        if shark and i > 20:
            x = 20 - (i - 20)
            g.text(1, x, "/|").text(2, x - 2, "<=____><")
        yield hold(g, T, ("look_right", "Dinner?", 2.0) if i == 2 else ("surprised", "Swim!", 2.5) if shark and i == 22 else ("look_left", "", 2.0) if i == 30 else None)


def bubbles(d, rng, big):
    """The whole glass rises, dot by dot, with two characters."""
    ring = (0, 14, 17, 17, 17, 14, 0, 0)
    small = (0, 0, 4, 10, 4, 0, 0, 0)
    at = [(rng.randrange(COLS), rng.randrange(6)) for _ in range(13 if big else 8)]
    tiny = [(rng.randrange(COLS), rng.randrange(6)) for _ in range(9 if big else 5)]
    for i in range(52):
        g, y = Grid(), i % 8
        for dots, where in ((small, tiny), (ring, at)):
            tall = dots + NONE
            low = tuple(tall[(k + y)] if k + y < 8 else 0 for k in range(8))
            high = tuple(dots[k + y - 8] if 0 <= k + y - 8 < 8 else 0 for k in range(8))
            for c, r in where:
                row = (r - i // 8) % 6
                g.put(row, c, low if low != NONE else " ")
                if row and high != NONE:
                    g.put(row - 1, c, high)
        yield hold(g, T, ("content", "Blub.", 3.0) if i == 4 else None)


def kraken(d, rng, big):
    """Arms out of the deep."""
    at = [2, 5, 8, 12, 15, 18] if big else [3, 8, 13, 17]
    for i in range(44):
        rise = min(3, i // 4) if i < 34 else max(0, 3 - (i - 34) // 3)
        p, g = i / 10, Grid()
        arms = []
        for k in range(2):                                 # the two halves of one long S, repeated upwards
            rows = []
            for y in range(8):
                x = 2 + 1.6 * math.sin((y + 8 * k) / 16 * 2 * math.pi + p * 4)
                rows.append(sum((abs(q - x) < 1.1) << (4 - q) for q in range(5)))
            arms.append(tuple(rows))
        tip = tuple(r if y > 2 else 0 for y, r in enumerate(arms[0]))
        for k, c in enumerate(at):
            h = max(0, rise - (k * 7 + i // 9) % 2)
            for r in range(h):
                g.put(2 - r, c, tip if r == h - 1 else arms[r % 2])
        sea(g, i / 9, 3)
        if 14 < i < 30:
            g.text(1, at[1] + 1, "R" + "O" * min(2, (i - 14) // 2) + "AR"[:max(0, (i - 18) // 2)])
        yield hold(g, T, ("surprised", "KRAKEN!", 3.0) if i == 8 else ("content", "Phew.", 2.0) if i == 40 else None)


def bottle(d, rng, big):
    """A message in a bottle; PirateBox's own collection wrote it."""
    for i in range(26):
        x = round(19 - i * 0.5)
        bob = [[shifted(c, round(1 + math.sin(i / 3))) if c else None for c in row] for row in BOTTLE]
        g = sea(Grid(), i / 10)
        yield hold(g.stamp(2, x, bob), T, ("curious", "Hm?", 2.0) if i == 4 else None)
    from piratebox_quips import ANY
    line = wrap(rng.choice(ANY), rows=2)
    g = Grid().centre(0, "." + "-" * 18 + ".").centre(3, "'" + "-" * 18 + "'")
    for n in range(0, max(len(r) for r in line) + 1, 2):
        h = g.copy()
        for r, row in enumerate(line):
            h.text(1 + r, (COLS - len(row)) // 2, row[:n])
        yield h, T * 0.8
    yield hold(g.centre(1, line[0]).centre(2, line[1]), 3.0, ("smug", "Wise words.", 3.0))


def cannon(d, rng, big):
    """Two ships, one argument."""
    hit = rng.random() < 0.6
    for shot in range(2):
        last = shot == 1
        for i in range(13):
            g = sea(Grid(), (shot * 13 + i) / 10)
            g.stamp(1, 0, SHIP)
            if not (last and hit and i > 11):
                g.stamp(1, 16, SHIP)
            if i == 0:
                g.text(2, 3, "*")
            x = 4 + i
            y = round(2 - 2.4 * math.sin(math.pi * i / (11 if last else 8)))
            if i and x < (16 if last else 12):
                g.text(max(0, y), x, "o")
            elif not last and i < 11:
                g.text(2, 12, "'|'" if i % 2 else ".:.")
            elif last and x >= 16:
                g.text(1, 15, "*#*#" if hit else "    ").text(2, 15, "#*#*" if hit else "    ")
            yield hold(g, T, ("excited", "Fire!", 1.5) if i == 0 else None)
    for i in range(12):
        g = sea(Grid(), i / 8).stamp(1, 0, SHIP)
        if hit:
            g.stamp(1 + i // 3, 16, SHIP) if i < 9 else g.text(2, 16, "o .")
            sea(g, i / 8)
        else:
            g.stamp(1, 16, SHIP)
        yield hold(g.centre(0, "A HIT!" if hit else "MISSED. PARLEY?"), 0.2, ("shipshape" if hit else "confused", "Direct hit!" if hit else "Parley?", 3.0) if i == 0 else None)


def flag(d, rng, big):
    """The Jolly Roger in the wind: eight characters, every dot of them moving."""
    for i in range(54):
        rows = [[0] * 20 for _ in range(16)]
        for x in range(20):
            lift = round(1.5 * math.sin(x / 3.2 - i / 2.2) * (x + 4) / 18)
            for y in range(16):
                if 0 <= y - lift < 16 and SKULL[y - lift][x] == "#":
                    rows[y][x] = 1
        g = Grid()
        for r in range(ROWS):
            g.text(r, 5, "|")
        g.stamp(0, 7, sprite(*("".join("#" if v else "." for v in row) for row in rows)))
        wind = "-" * 3
        for r, c in ((0, 0), (2, 1)):
            g.text(r, (c + i // 2) % 5 - 1, wind[:2]).text(r, 5, "|")
        yield hold(g.text(3, 7, "Yarr!" if i > 12 else ""), T, ("salty", "Our colours.", 3.5) if i == 3 else None)


def cat(d, rng, big):
    """The ship's cat makes its round."""
    stop = rng.randrange(6, 13)
    i = 0
    for x in list(range(-3, stop)) + [stop] * 18 + list(range(stop, 21)):
        g = Grid()
        resting = x == stop
        g.stamp(1, x, CAT[0 if resting else i % 2])
        g.text(3, 0, "=" * COLS)
        if resting and i - stop > 6:
            g.text(0, max(0, x - 4), rng.choice(("purr", "prrr")) if i % 3 else "purr")
        yield hold(g, T * 1.1, ("look_left", "Psst, cat!", 2.0) if i == 1 else ("happy", "Good cat.", 2.5) if i == stop + 9 else None)
        i += 1


def crabs(d, rng, big):
    """A dance in one row, or in four."""
    rows = (0, 1, 2, 3) if big else (1, 2)
    for i in range(40):
        g = Grid()
        for r in rows:
            side = (0, 1, 2, 1)[(i // 3 + r) % 4]
            for k in range(5):
                g.stamp(r, k * 4 + side - (1 if r % 2 else 0), CRAB[(i // 2) % 2])
        yield hold(g, T, ("excited", "Crab rave!", 3.5) if i == 2 else ("happy", "", 2.0) if i == 32 else None)


# --- Sky and weather ---------------------------------------------------------------------------------------

def shooting_star(d, rng, big):
    sky = starry(rng, 16 if big else 10)
    for s in range(3 if big and rng.random() < 0.3 else 1):
        r0, c0 = rng.randrange(2), rng.randrange(10, 19)
        for i in range(8):
            yield stars(Grid(), sky, i + s * 24), T
        for i in range(11):
            g = stars(Grid(), sky, i + 8 + s * 24)
            for k in range(4):
                c, r = c0 - (i - k) * 2, r0 + (i - k) // 3
                if i >= k:
                    g.text(r, c, "O*+."[k]).text(r, c + 1, "-" if k else "*")
            yield hold(g, T * 0.8, ("look_right", "Make a wish!", 3.0) if i == 1 else None)
    for i in range(10):
        yield stars(Grid(), sky, i), T


def moon_phase(now):
    """(part of the cycle 0..1, its name): the real one, from the calendar."""
    part = ((now - 947182440) / 86400 / 29.530588853) % 1
    return part, ("New moon", "Waxing crescent", "First quarter", "Waxing gibbous", "Full moon", "Waning gibbous", "Last quarter", "Waning crescent")[int(part * 8 + 0.5) % 8]


def night(d, rng, big):
    """Stars wander, and the moon as it is tonight."""
    part, name = moon_phase(d["now"])
    sky = starry(rng, 18 if big else 11, 3)

    def disc(x, y):
        x, y = x - 11, (y - 8.5)
        if math.hypot(x, y) > 8.3:
            return False
        edge = math.sqrt(max(0.0, 8.3 ** 2 - y * y)) * math.cos(2 * math.pi * part)
        return x > edge if part < 0.5 else x < -edge
    moon = paint(4, 2, disc)
    for i in range(60 if big else 44):
        g = Grid()
        for r, c, p in sky:
            g.text(r, (c - i // 12) % COLS, "*" if (i // 3 + p) % 9 == 0 else ".")
        for r in range(2):
            for c in range(4):
                g.put(r, 13 + c, " ")
        g.stamp(0, 13, moon)
        yield hold(g.centre(3, name if i > 10 else ""), T * 1.2, ("sleeping", "Zzz", 5.0) if i == 12 else None)


def _sun(up):
    def show(d, rng, big):
        sun = d.get("sun") or {}
        at = sun.get("sunrise" if up else "sunset")
        n = 30 if big else 22
        for i in range(n):
            f = i / (n - 1) if up else 1 - i / (n - 1)
            cy = 17 + 9 - f * 17
            g = Grid()
            for k in range(1, 5 if f > 0.45 else 1):
                far = k * 2 + i % 2
                g.text(1, 7 - far, "-").text(1, 12 + far, "-").text(0, 7 - far, "." if k % 2 else " ").text(0, 12 + far, "." if k % 2 else " ")
            g.stamp(0, 8, paint(4, 2, lambda x, y: math.hypot(x - 11, y - cy) <= 8.6))
            for c in range(COLS):
                g.text(2, c, "=" if (c + i) % 5 < 2 and abs(c - 9.5) < 2 + f * 5 else "-")
            if i > n // 2:
                g.centre(3, ("Sunrise " if up else "Sunset ") + (hhmm(time.localtime(at)) if at else ""))
            yield hold(g, T * 1.5, (("waking", "Good morning!", 4.0) if up else ("wistful", "Good night, sun", 4.0)) if i == 6 else None)
        yield g, 1.5
    return show


def storm(d, rng, big):
    """Rain in letters, lightning in one character. The light stays as it is."""
    drops = [(rng.randrange(COLS), rng.randrange(4), rng.choice("/',.")) for _ in range(34 if big else 20)]
    strike = {10: rng.randrange(3, 17), 11: 0, 24: rng.randrange(3, 17), 25: 0}
    strike[11], strike[25] = strike[10], strike[24]
    for i in range(38):
        g = Grid()
        for c, p, ch in drops:
            g.text(1 + (i + p) % 3, (c - (i + p) // 2) % COLS, ch)
        g.text(0, 0, "".join("#%&@"[(c * 7 + i // 5) % 4] for c in range(COLS)))
        if i in strike:
            for r in range(1, 4):
                g.put(r, strike[i] + (1 - r), BOLT)
        if 12 <= i < 17 or 26 <= i < 31:
            g.centre(2, " RUMBLE " if i < 20 else " KRAKOOM! ")
        yield hold(g, T, ("surprised", "Eek!", 2.0) if i == 10 else ("confused", "All hatches shut?", 3.0) if i == 25 else None)


# --- Machines and games ----------------------------------------------------------------------------------------

def doubloon(d, rng, big):
    """Solid gold, honestly. One in many lands on its edge."""
    turns = 40 if big else 28
    for i in range(turns):
        w = math.cos(i / 2.6)
        k = max(0.09, abs(w))

        def coin(x, y, k=k, back=w < 0):
            u, v = (x - 11) / k, y - 8
            q = math.hypot(u, v)
            if q > 8.4:
                return False
            return q > 6.9 or k < 0.2 or (abs(u) < 1.2 and abs(v) < 4.6 or (abs(v + 1.5) < 0.9 and abs(u) < 3.2) or (v > 2 and 3 < q < 5)) if not back else q > 6.9 or k < 0.2 or q < 2.2
        g = Grid().stamp(1, 8, paint(4, 2, coin))
        s = (i // 2) % 8
        for r, c in ((0, 6), (1, 14), (2, 5), (0, 12)):
            g.text(r, c, "*" if (s + c) % 8 == 0 else "+" if (s + c) % 8 == 1 else " ")
        yield hold(g, T, ("excited", "Shiny!", 2.5) if i == 4 else None)
    yield g.centre(3, rng.choice(("PIECE OF EIGHT BITS", "IN CODE WE TRUST", "1 DOUBLOON"))), 2.0


def compass(d, rng, big):
    """An ornament that looks for north and finds lunch. No measurement."""
    goal, n = rng.uniform(-0.5, 0.5), 46
    for i in range(n):
        a = goal + (3.5 + goal) * math.exp(-i / 13) * math.cos(i / 3.4)
        dx, dy = math.sin(a), -math.cos(a)

        def rose(x, y):
            u, v = x - 11, y - 8.2
            q = math.hypot(u, v)
            along, off = u * dx + v * dy, abs(u * dy - v * dx)
            return 7.3 < q < 8.6 or (0 < along < 6.4 and off < 1.6 - along / 5) or (-5.4 < along <= 0 and off < 0.6)
        g = Grid().text(0, 9, "N").text(3, 9, "S").text(1, 6, "W").text(1, 13, "E").stamp(1, 8, paint(4, 2, rose))
        if i > 34:
            g.text(3, 11, "lunch?")
        yield hold(g, T, ("curiouser", "Which way?", 3.0) if i == 3 else ("smug", "That way. Surely.", 2.5) if i == 36 else None)


def invaders(d, rng, big):
    """Older than PirateBox, and still coming."""
    alive = {(r, k) for r in range(2) for k in range(4)}
    x, way, gun, shot, i = 0, 1, 9, None, 0
    while alive and i < 110:
        if i % 3 == 0:
            x += way
            if x in (0, 6):
                way = -way
        g = Grid()
        for r, k in alive:
            g.stamp(r, x + k * 4, INVADER[(i // 3) % 2])
        goal = min(alive, key=lambda a: (-a[0], abs(x + a[1] * 4 - gun)))
        want = x + goal[1] * 4 + (way if i % 3 else 0)
        gun += (want > gun) - (want < gun)
        if shot is None and abs(want - gun) <= 1:
            shot = [2, gun]
        elif shot:
            hit = next(((r, k) for r, k in alive if r == shot[0] and shot[1] - 1 <= x + k * 4 <= shot[1] + 0), None)
            if hit:
                alive.discard(hit)
                g.text(hit[0], x + hit[1] * 4, "**")
                shot = None
            else:
                g.text(shot[0], shot[1], "|")
                shot[0] -= 1
                if shot[0] < 0:
                    shot = None
        yield hold(g.text(3, gun, "^"), T, ("look_right", "To the guns!", 2.5) if i == 1 else None)
        i += 1
    for n in range(8):
        yield hold(Grid().centre(1, "SECTOR CLEAR" if n % 2 == 0 else "").centre(2, f"score {800 + i}"), 0.25, ("shipshape", "We won!", 3.0) if n == 0 else None)


def pong(d, rng, big):
    """The box plays against itself and loses."""
    y, x, vy, vx, a, b, sa, sb = 1.5, 9.0, 0.5, 1.4, 1.0, 1.0, 0, 0
    for i in range(96 if big else 66):
        x, y = x + vx, y + vy
        if y < 0 or y > 3:
            vy, y = -vy, max(0.0, min(3.0, y))
        if vx < 0:
            a += max(-0.45, min(0.45, y - a))
        else:
            b += max(-0.4, min(0.4, y - b))
        if x <= 1 or x >= 18:
            pad = a if x <= 1 else b
            if abs(pad - y) < 0.9:
                vx, vy, x = -vx, rng.uniform(-0.6, 0.6), max(1.0, min(18.0, x))
            else:
                sa, sb = sa + (x >= 18), sb + (x <= 1)
                x, y, vy = 9.0, 1.5, rng.uniform(-0.5, 0.5)
        g = Grid().text(0, 7, f"{sa} : {sb}")
        g.put(max(0, min(3, round(a))), 0, FULL).put(max(0, min(3, round(b))), 19, FULL).text(max(0, min(3, round(y))), round(x), "o")
        yield hold(g, T, ("look_left" if vx < 0 else "look_right", "", 1.0) if i % 12 == 3 else None)


def snake(d, rng, big):
    """Eats crumbs, grows, bites nobody."""
    body, food = [(1, 4), (1, 3), (1, 2)], (2, 12)
    for i in range(96 if big else 64):
        y, x = body[0]
        ways = [(y + dy, x + dx) for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)) if 0 <= y + dy < ROWS and 0 <= x + dx < COLS and (y + dy, x + dx) not in body[:-1]]
        if not ways:
            break
        body.insert(0, min(ways, key=lambda p: (abs(p[0] - food[0]) * 1.2 + abs(p[1] - food[1]), rng.random())))
        if body[0] == food:
            food = rng.choice([(r, c) for r in range(ROWS) for c in range(1, COLS - 1) if (r, c) not in body])
        else:
            body.pop()
        g = Grid().text(*food, "*")
        for k, (r, c) in enumerate(body):
            g.text(r, c, "o" if k else "O")
        yield hold(g, T, ("curious", "Crumbs!", 2.5) if i == 4 else None)
    yield hold(g.centre(1, " BURP "), 1.5, ("surprised", "Manners!", 2.5))


def matrix(d, rng, big):
    """Green rain, in blue or whatever your panel is."""
    fall = [(rng.randrange(-9, 0), rng.choice((1, 1, 2))) for _ in range(COLS)]
    name = ship_name(d)
    x0 = (COLS - len(name[:COLS])) // 2
    for i in range(48):
        g = Grid()
        for c, (start, speed) in enumerate(fall):
            head = (start + i * speed // 2) % 9
            for k in range(4):
                g.text(head - k, c, rng.choice("01ABCDEF$#%&") if k < 2 else ":." [k - 2])
            if i > 22 and x0 <= c < x0 + len(name) and (c * 5 + 3) % 17 < (i - 22):
                g.text(1, c, name[c - x0]).text(2, c, " ")
        yield hold(g, T, ("curiouser", "I know kung foo", 3.0) if i == 6 else None)
    yield Grid().centre(1, name), 1.5


def plasma(d, rng, big):
    """Eight characters, the whole glass: every cell is one of them, all in motion."""
    a, b = rng.uniform(1, 2.2), rng.uniform(0.6, 1.6)
    for i in range(44 if big else 30):
        t, tiles = i / 6, []
        for r in range(2):
            for c in range(4):
                dots = []
                for y in range(8):
                    v = 0
                    for x in range(5):
                        u, w = (c * 6 + x) / 24 * 2 * math.pi, (r * 9 + y) / 18 * 2 * math.pi
                        s = math.sin(u * 1 + a * math.sin(t * 0.7) + t) + math.sin(w + b * t) + math.sin(u + w - t * 0.8)
                        v |= (s > 0.55) << (4 - x)
                    dots.append(v)
                tiles.append(tuple(dots))
        g = Grid([tiles[(k // COLS % 2) * 4 + k % 4] for k in range(COLS * ROWS)])
        yield hold(g, T * 1.1, ("excited", "Whoooa.", 4.0) if i == 4 else None)


def warp(d, rng, big):
    """Straight ahead, very fast."""
    points = [(rng.uniform(0, 2 * math.pi), rng.uniform(0, 10)) for _ in range(26 if big else 16)]
    for i in range(50):
        speed = min(2.2, 0.2 + i / 16)
        g = Grid()
        for k, (a, q) in enumerate(points):
            q = (q + speed * 0.5) if q < 12 else rng.uniform(0.3, 2)
            points[k] = (a, q)
            r, c = 1.5 + math.sin(a) * q * 0.3, 9.5 + math.cos(a) * q
            g.text(round(r), round(c), "." if q < 3 else "+" if q < 6 else "*" if speed < 1.6 else "-")
        if i > 40:
            g.centre(1, " HERE WE ARE ").centre(2, " (same desk) " if not d["moving"] else " (nearly) ")
        yield hold(g, T, ("windswept", "Full sail!", 4.0) if i == 10 else None)


def gears(d, rng, big):
    """The engine room: two wheels that really mesh."""
    for i in range(44):
        a = i / 9

        def wheel(x, y):
            for cx, turn in ((5.2, a), (17.6, -a + math.pi / 8)):
                u, v = x - cx, y - 8.2
                q = math.hypot(u, v)
                if q < 5.2 + 1.5 * (math.cos(8 * (math.atan2(v, u) - turn)) > 0):
                    return q > 1.7 and not (2.6 < q < 4 and math.cos(4 * (math.atan2(v, u) - turn)) < 0.1)
            return False
        g = Grid().stamp(1, 8, paint(4, 2, wheel))
        puff = i // 3 % 5
        g.text(0, 3, "ENGINE ROOM").text(2, 2, "chug" if i % 6 < 3 else "").text(1, 14, "chug" if i % 6 >= 3 else "")
        g.text(3, 2 + puff, "o").text(3, 12 + (puff + 2) % 5, "o")
        yield hold(g, T, ("resolute", "Steady as she goes", 3.0) if i == 4 else None)


def equalizer(d, rng, big):
    """A shanty PirateBox hums to itself. It hears nothing: there is no microphone."""
    h = [0.0] * COLS
    for i in range(56 if big else 40):
        g = Grid()
        beat = 1.0 if i % 6 < 2 else 0.55
        for c in range(COLS):
            goal = beat * (0.45 + 0.4 * math.sin(c * 0.8 + i * 0.5) + 0.3 * rng.random()) * (1.15 - c / 34)
            h[c] = max(goal, h[c] - 0.16)
            v = max(0.0, min(1.0, h[c])) * 3
            for k in range(3):
                g.put(3 - k, c, column(min(1.0, max(0.0, v - k))))
        yield hold(g.centre(0, "- sea shanty no. 7 -"), T, ("happy", "Hum hum hum", 4.0) if i == 4 else None)


def heartline(d, rng, big):
    """The heart again, as a ship's doctor sees it."""
    beat = [0, 0, 0, 0, 0, 1, 0, -1, 6, -4, 0, 0, 2, 2, 0, 0, 0, 0]
    trace = [0] * COLS
    for i in range(50):
        trace[i % COLS] = beat[i % len(beat)]
        g = Grid()
        for c in range(COLS):
            v = trace[c]
            r, ch = (0, "^") if v > 4 else (1, "-") if v > 1 else (2, "_") if v == 1 else (3, "v") if v < -2 else (2, ".") if v < 0 else (2, "-")
            g.text(r, c, ch)
        g.text(0, i % COLS + 1, " ").text(1, i % COLS + 1, " ").text(2, i % COLS + 1, " ").text(3, i % COLS + 1, " ")
        near = beat[i % len(beat)] > 4 or beat[(i - 1) % len(beat)] > 4
        g.put(0, 0, HEART if near else " ")
        yield hold(g, T, ("heart", "", 5.0) if i == 2 else None)
    yield Grid().centre(1, "HEART OF OAK: FINE").put(0, 9, HEART), 1.8


def hearts(d, rng, big):
    """Small ones rise, dot by dot."""
    at = [(rng.randrange(COLS), rng.randrange(6)) for _ in range(16 if big else 9)]
    for i in range(48):
        g, y = Grid(), i % 8
        low = tuple(HEART[k + y] if k + y < 8 else 0 for k in range(8))
        high = tuple(HEART[k + y - 8] if 0 <= k + y - 8 < 8 else 0 for k in range(8))
        for c, r in at:
            row = (r - i // 8) % 6
            if low != NONE:
                g.put(row, c, low)
            if row and high != NONE:
                g.put(row - 1, c, high)
        yield hold(g, T, ("heart", "", 5.0) if i == 2 else None)


# --- Words --------------------------------------------------------------------------------------------------------

def _word(text, face, below=""):
    def show(d, rng, big):
        yield from reveal(text)
        b, x = bitmap(text), (COLS - wide(text)) // 2
        for i in range(26 if big else 14):                  # a gleam runs through the letters
            g = blocks(Grid(), 0, x, b)
            at = i * 2 - 2
            for r in range(3):
                c = at - r
                if 0 <= c < COLS and g[r * COLS + c] != " ":
                    g.text(r, c, "/")
            yield hold(g.centre(3, below or ship_name(d)), T, face if i == 0 else None)
        yield g, 1.0
    return show


def scroller(d, rng, big, text=None):
    """Big letters on their way past, riding a swell."""
    text = text or rng.choice(("AHOY SAILOR!  ", "NO ADS AT SEA  ", "SMALL BOX. BIG OCEAN.  ", "I AM THE CLOUD NOW  "))
    b = bitmap(text)
    n = len(b[0])
    for i in range(-COLS, n, 1):
        g = Grid()
        for c in range(COLS):
            x = i + c
            if 0 <= x < n:
                lift = round(1.4 * math.sin((c + i) / 5)) + 1
                for r in range(ROWS):
                    y = r * 2 - lift
                    pairing = tuple(b[q][x] if 0 <= q < 5 else 0 for q in (y, y + 1))
                    if pairing != (0, 0):
                        g.put(r, c, {(1, 1): FULL, (1, 0): UPPER, (0, 1): LOWER}[pairing])
        yield hold(g, T, ("look_right", "Hear, hear!", 3.0) if i == 0 else None)


def countdown(d, rng, big):
    """Five big seconds. Then: confetti."""
    old = " "
    for n in "54321":
        for k in range(6):
            b = rolled(old, n, k / 5)
            g = blocks(Grid(), 0, 8, b)
            ring = (k * 4 + 2) if k else 0
            g.text(3, 0, "." * min(COLS, ring)).text(0, 2, "-" if k % 2 else "=").text(0, 17, "-" if k % 2 else "=")
            yield hold(g, 0.15, ("watchful", n, 1.0) if k == 0 else None)
        old = n
    yield from confetti(d, rng, big)


def confetti(d, rng, big):
    bits = [(rng.randrange(COLS), rng.randrange(-5, 1), rng.choice("*+.o'")) for _ in range(44 if big else 26)]
    for i in range(16):
        g = Grid()
        for c, r, ch in bits:
            g.text(r + i // 2, c + (i + r) % 2, ch)
        yield hold(g, T, ("excited", "Hooray!", 2.5) if i == 0 else None)


def fireworks(d, rng, big, word=None):
    """Each rocket its own colour. (The colour is on or off.)"""
    for n in range(5 if big else 3):
        x, top = rng.randrange(4, 16), rng.randrange(2)
        for r in range(3, top, -1):
            yield Grid().text(r, x, "|").text(r + 1, x, "."), T
        for q in (0, 1, 2, 3, 4):
            g = Grid()
            for k in range(12):
                a = k / 12 * 2 * math.pi
                g.text(round(top + math.sin(a) * q * 0.6 + q * q * 0.05), round(x + math.cos(a) * q * 1.6), "O" if not q else "*" if q < 3 else "+" if q < 4 else ".")
            if word:
                g.centre(3, word)
            yield hold(g, T * 1.2, ("surprised", "Ooh!", 1.5) if q == 0 and n % 2 == 0 else ("happy", "Aah!", 1.5) if q == 0 else None)


# --- Moments of PirateBox's life ------------------------------------------------------------------------------------

def boot(d, rng, big):
    """The start, as computers used to do it. Every line says what is so."""
    lines = ["PIRATE BIOS  v20x4", f"Memory  {'ok' if get(d['sys'], 'mem_used', kind=float) is not None else '--'}"]
    pct, volts, _ = battery(d)
    lines.append("Battery " + ("--" if volts is None else f"{volts:.2f} V"))
    bad = hardware_faults(d)
    lines.append("Sensors " + ("--" if not d["esp"].get("connected") else "check " + bad[0] if bad else "ok"))
    n = visitors(d)
    lines.append("Crew    " + ("--" if n is None else f"{n:.0f} aboard"))
    lines.append("Charts  " + ("rolled out" if get(d["field"], "phase") is not None or d["field"] else "--"))
    shown = []
    for k, line in enumerate(lines):
        shown.append("")
        for i in range(3, len(line) + 3, 4):
            shown[-1] = line[:i]
            yield hold(cells_of(shown[-4:]), T * 0.6, ("waking", "", 3.0) if k == 1 and i == 3 else None)
        yield cells_of(shown[-4:]), T * 1.5
    for i in range(0, 11):
        yield flowing(Grid().centre(1, "Hoisting sails"), 2, i / 10, 0), T * 0.7
    yield from reveal("AHOY")
    g = banner_grid("AHOY").centre(3, ship_name(d))
    yield hold(g, 2.4, ("happy", "Ahoy, Captain!", 4.0))


def banner_grid(text):
    g = Grid()
    banner(g, text)
    return g


def voyage_begins(d, rng, big, n=None):
    yield from reveal("SET")
    yield from reveal("SAIL!")
    yield hold(banner_grid("SAIL!").centre(3, f"Voyage {n}" if n else "Fair winds!"), 1.2, ("shipshape", "Cast off!", 3.0))
    yield from ship(d, rng, big)


def voyage_ends(d, rng, big, n=None):
    yield from anchor(d, rng, big, "MADE PORT", f"Voyage {n}" if n else "Welcome back")
    yield from fireworks(d, rng, big, "WELCOME BACK")


def trip_begins(d, rng, big):
    yield from countdown_short(d, rng)
    for i in range(24):
        g = sea(Grid(), i / 8).stamp(1, i - 4, SHIP)
        yield hold(g.text(0, 0, "TRIP STARTED" if i > 3 else ""), T, ("shipshape", "Onward!", 3.0) if i == 1 else None)


def countdown_short(d, rng):
    for w in ("3", "2", "1", "GO!"):
        yield banner_grid(w), 0.45


def trip_ends(d, rng, big):
    """"Saved" only if it is in the log: very short trips are not kept."""
    last = (get(d, "trip_log", "trips", kind=list) or [None])[0]
    ended = (get(last, "started", kind=float) or 0) + (get(last, "elapsed", kind=float) or 0) if isinstance(last, dict) else 0
    kept = d.get("trips_shown", True) and 0 <= d["now"] - ended < 900
    yield from anchor(d, rng, big, "TRIP ENDED", "Saved" if kept else "")
    metres = get(last, "dist", kind=float) if kept else None
    if metres:
        yield Grid().centre(0, "That was").centre(1, piratebox_trip.distance_text(metres, d["travel"])).centre(2, "Well sailed."), 3.0


def charger(d, rng, big):
    """The plug finds the socket."""
    pct, _, _ = battery(d)
    for i in range(8):
        yield hold(Grid().stamp(1, i - 4 if i < 7 else 3, PLUG).text(1, 8, "[").text(2, 8, "["), T, ("look_left", "Is that...?", 2.0) if i == 1 else None)
    for i in range(6):
        g = Grid().stamp(1, 3, PLUG).text(1, 8, "[").text(2, 8, "[")
        yield g.text(0, 7, "*" if i % 2 else " ").text(3, 8, " " if i % 2 else "*").text(1, 10, "CLICK!" if i > 1 else ""), T
    for i in range(22 if big else 15):
        g = flowing(Grid().centre(0, "SHORE POWER"), 2, (pct or 50) / 100 * min(1.0, i / 9), i * T, 1)
        yield hold(g.centre(3, "" if pct is None else f"est {pct:.0f}%"), T * 1.2, ("happy", "Yum, electrons.", 3.5) if i == 1 else None)


def fix(d, rng, big):
    """A satellite comes by and the cross hairs close."""
    used = get(d["esp"], "sensors", "gnss", "used", kind=float)
    for i in range(16):
        g = Grid().stamp(0, i - 3 if i < 12 else 8, SAT)
        for r in range(1, 4):
            if (i + r) % 3 == 0:
                g.text(r, (i - 3 if i < 12 else 8) + 1, ":")
        yield hold(g.text(3, 0, "_" * COLS), T, ("look_right", "Hello up there!", 2.5) if i == 2 else None)
    for i in range(9, 0, -2):
        yield Grid().put(1, 9, CROSS).text(1, 9 - i, ">").text(1, 9 + i, "<").centre(3, "locking..."), T * 1.3
    yield from reveal("FIX!")
    yield hold(banner_grid("FIX!").centre(3, "" if used is None else f"{used:.0f} satellites"), 2.0, ("smug", "Found myself.", 3.0))


def supplies(d, rng, big):
    """Crates from shore."""
    s = get(d["field"], "last_session", kind=dict) or {}
    size, n = get(s, "bytes", kind=float) or 0, 4
    stack = 0
    for k in range(n):
        for i in range(0, 12, 2):
            g = Grid().text(3, 0, "=" * COLS)
            for j in range(stack):
                g.put(2 - j // 4 % 3, 14 + j % 4, CRATE)
            g.text(2, i - 1, "o").put(2, i, CRATE)
            yield hold(g.text(0, 0, "FROM SHORE"), T, ("look_left", "Fresh supplies!", 3.0) if not k and i == 2 else None)
        stack += 1
    unit = f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{size / 1e3:.0f} KB"
    yield hold(Grid().text(3, 0, "=" * COLS).text(0, 0, "SUPPLIES STOWED").text(1, 0, unit + " of news")
               .put(2, 14, CRATE).put(2, 15, CRATE).put(2, 16, CRATE).put(2, 17, CRATE), 2.6, ("content", "Larder's full.", 3.0))


def achievement(d, rng, big, title="ACHIEVEMENT", label=None):
    yield from treasure(d, rng, big, title, [label or "Example medal"])


def level_up(d, rng, big):
    """The number rolls over."""
    level = int(get(d["prog"], "xp", "level", kind=float) or 1)
    old, new = str(level - 1), str(level)
    for i in range(4):
        yield Grid().centre(1 if i % 2 else 0, "R A N K   U P"), T * 2
    for k in range(9):
        b = rolled(old, new, k / 8) if len(old) == len(new) else bitmap(new)
        g = blocks(Grid(), 0, 13 - len(b[0]), b).text(1, 14, "LEVEL")
        yield hold(g, T * 1.6, ("surprised", "Up, up!", 2.0) if k == 0 else None)
    title = clean(get(d["prog"], "title", kind=str) or "")[:COLS]
    for i in range(14):
        h = g.copy().centre(3, title)
        for c in (0, 1, 18, 19):
            h.text((i + c) % 3, c, "*" if (i + c) % 2 else "+")
        yield hold(h, 0.2, ("royal_welcome", title[:20], 4.0) if i == 0 else None)
    yield from fireworks(d, rng, big, title)


def days(d, rng, big):
    n = int((get(d["sys"], "uptime_s", kind=float) or 0) // 86400)
    yield from reveal(str(n))
    yield hold(banner_grid(str(n)).centre(3, "days without a rest" if n != 1 else "day without a rest"), 3.0, ("smug", "Still afloat.", 3.5))
    yield from confetti(d, rng, big)


def guest(d, rng, big):
    """Somebody came aboard. Who, is nobody's business."""
    for i in range(14):
        g = Grid().text(3, 0, "=" * 12).text(2, 12, "|").text(3, 12, "|_______").text(2, min(16, i + 1), "o" if i % 2 else "O")
        yield hold(g.centre(0, "WELCOME ABOARD!" if i > 5 else ""), T * 1.3, ("happy", "A guest!", 3.0) if i == 3 else None)
    yield g, 1.2


def locked(d, rng, big):
    for i in range(6):
        yield Grid().stamp(1, 2, LOCK[1 if i < 3 else 0]).text(1, 8, "LOCKED" if i > 2 else "").text(0, 0, "* click *" if i == 3 else ""), T * 1.3
    yield Grid().stamp(1, 2, LOCK[0]).text(0, 7, "LOCKED").text(1, 7, "Touch a button").text(2, 7, "to see how to").text(3, 7, "open"), 2.2


def unlocked(d, rng, big):
    for i in range(6):
        yield Grid().stamp(1, 2, LOCK[0 if i < 3 else 1]).text(1, 8, "OPEN" if i > 2 else "").text(0, 0, "* click *" if i == 3 else ""), T * 1.3
    yield Grid().stamp(1, 2, LOCK[1]).text(1, 8, "OPEN").text(2, 8, "Welcome,").text(3, 8, "Captain"), 1.5


def parrot(d, rng, big):
    """Flaps, talks, never both."""
    say = rng.choice(("Squawk!", "8 bits!", "Who's a", "Cracker", "Polly 2.0"))
    for i in range(34 if big else 24):
        g = Grid().stamp(1, 3, PARROT[(i // 2) % 2] if i < 14 else PARROT_TALK if i % 4 < 2 else PARROT[0])
        if i >= 14:
            g.text(0, 9, "." + "-" * 9).text(1, 9, "(" + say[:9]).text(2, 9, "'" + "-" * 9)
            if say == "Who's a":
                g.text(1, 9, "(Good box?" if i > 24 else "(Who's a")
        yield hold(g, T, ("look_left", "Hello, bird.", 2.5) if i == 2 else ("excited", "It talks!", 3.0) if i == 15 else None)


# --- In season ----------------------------------------------------------------------------------------------------------

def christmas(d, rng, big):
    """Snow falls dot by dot on two trees."""
    flake = (0, 4, 14, 4, 0, 0, 0, 0)
    at = [(c, rng.randrange(6)) for c in range(COLS) if c not in (3, 4, 15, 16) and rng.random() < 0.8]
    for i in range(56):
        g, y = Grid(), i % 8
        for c, r in at:
            row = (r + i // 8) % 6 - 1
            low, high = shifted(flake, y), tuple(flake[k - y + 8] if 0 <= k - y + 8 < 8 else 0 for k in range(8))
            if low != NONE:
                g.put(row, c, low)
            if high != NONE:
                g.put(row + 1, c, high)
        g.stamp(1, 3, TREE).stamp(1, 15, TREE)
        if i > 16:
            g.centre(3, "Merry Christmas" if d["local"].tm_mday >= 18 else "Season's greetings")
        yield hold(g, T, ("happy", "Ho ho ho-ist!", 4.0) if i == 6 else None)


def spooks(d, rng, big):
    at = [(rng.randrange(3), rng.randrange(COLS), rng.choice((-1, 1))) for _ in range(5 if big else 3)]
    for i in range(44):
        g = Grid()
        for r, c, w in at:
            g.stamp(r + (i // 6 + c) % 2, (c + w * i // 2) % 23 - 2, SPOOK[i // 4 % 2])
        yield hold(g.centre(3, "B" + "o" * min(12, i // 3) + "!" if i > 8 else ""), T, ("surprised", "Boo yourself!", 3.0) if i == 10 else None)


def new_year(d, rng, big):
    yield from countdown_short(d, rng)
    yield from reveal(str(d["local"].tm_year))
    yield hold(banner_grid(str(d["local"].tm_year)).centre(3, "Happy New Year!"), 2.0, ("excited", "Happy New Year!", 4.0))
    yield from fireworks(d, rng, big, "Happy New Year!")


def pirate_day(d, rng, big):
    yield from _word("YARR!", ("salty", "Yarr!", 4.0), "Talk like a pirate")(d, rng, big)
    yield from flag(d, rng, big)


SHOWS = {
    # id: (title, group, steps)
    "ship": ("A ship sails by", "At sea", ship), "lighthouse": ("Lighthouse", "At sea", lighthouse), "treasure": ("Treasure chest", "At sea", treasure),
    "anchor": ("Anchor", "At sea", anchor), "whale": ("Whale", "At sea", whale), "fish": ("Fish", "At sea", fishes), "bubbles": ("Bubbles", "At sea", bubbles),
    "kraken": ("Kraken", "At sea", kraken), "bottle": ("Message in a bottle", "At sea", bottle), "cannon": ("Sea battle", "At sea", cannon),
    "flag": ("Jolly Roger", "At sea", flag), "parrot": ("Parrot", "At sea", parrot), "cat": ("Ship's cat", "At sea", cat), "crabs": ("Crab dance", "At sea", crabs),
    "star": ("Shooting star", "Sky", shooting_star), "night": ("Night sky and moon", "Sky", night), "sunrise": ("Sunrise", "Sky", _sun(True)),
    "sunset": ("Sunset", "Sky", _sun(False)), "storm": ("Thunderstorm", "Sky", storm),
    "doubloon": ("Spinning doubloon", "Machines and games", doubloon), "compass": ("Compass", "Machines and games", compass), "invaders": ("Invaders", "Machines and games", invaders),
    "pong": ("Two paddles", "Machines and games", pong), "snake": ("Snake", "Machines and games", snake), "matrix": ("Letter rain", "Machines and games", matrix),
    "plasma": ("Plasma", "Machines and games", plasma), "warp": ("Warp", "Machines and games", warp), "gears": ("Engine room", "Machines and games", gears),
    "equalizer": ("Sea shanty", "Machines and games", equalizer), "heartline": ("Heart, on paper", "Heart", heartline), "hearts": ("Hearts rising", "Heart", hearts),
    "big-hello": ("HELLO", "Big words", _word("HELLO", ("happy", "Hello!", 3.0))), "big-ahoy": ("AHOY", "Big words", _word("AHOY", ("salty", "Ahoy!", 3.0))),
    "big-ready": ("READY", "Big words", _word("READY", ("resolute", "Ready.", 3.0))), "scroller": ("Big letters sail past", "Big words", scroller),
    "online": ("ONLINE", "Big words", lambda d, rng, big: scroller(d, rng, big, "ONLINE  ")), "countdown": ("Countdown", "Big words", countdown),
    "fireworks": ("Fireworks", "Big words", fireworks),
    "boot": ("Start-up", "Events", boot), "voyage-begins": ("Voyage begins", "Events", voyage_begins), "voyage-ends": ("Voyage ends", "Events", voyage_ends),
    "trip-begins": ("Trip begins", "Events", trip_begins), "trip-ends": ("Trip ends", "Events", trip_ends), "charger": ("Charger connected", "Events", charger),
    "fix": ("Satellite fix", "Events", fix), "sync": ("FieldSync done", "Events", supplies), "achievement": ("Achievement", "Events", achievement),
    "level-up": ("Level up", "Events", level_up), "days": ("Days without a rest", "Events", days), "guest": ("First guest", "Events", guest),
    "locked": ("Buttons locked", "Events", locked), "unlocked": ("Buttons open", "Events", unlocked),
    "christmas": ("Christmas", "In season", christmas), "spooks": ("Halloween", "In season", spooks), "new-year": ("New Year", "In season", new_year),
    "pirate-day": ("Talk Like a Pirate Day", "In season", pirate_day),
}
# Seconds between two ornaments, by level and by the operator's choice.
OFTEN = {"flair": {"rare": (2400, 5400), "sometimes": (900, 1800), "often": (360, 720)}, "max": {"rare": (600, 1200), "sometimes": (150, 420), "often": (60, 150)}}
FOR_ALL = [k for k, (_, group, _) in SHOWS.items() if group in ("At sea", "Machines and games", "Heart") or k in ("star", "scroller", "big-ahoy", "countdown", "fireworks")]
CALM = [k for k in FOR_ALL if k in ("ship", "lighthouse", "fish", "bubbles", "parrot", "cat", "star", "doubloon", "compass", "flag", "bottle", "heartline", "whale", "treasure", "anchor", "gears")]
RARE = {"kraken": 0.35, "plasma": 0.6, "cannon": 0.6, "countdown": 0.4, "fireworks": 0.3, "heartline": 0.6}


def season(t):
    """Shows of the day, by PirateBox's own calendar."""
    md = t.tm_mon, t.tm_mday
    return "new-year" if md == (1, 1) else "pirate-day" if md == (9, 19) else "spooks" if t.tm_mon == 10 and t.tm_mday >= 25 else \
        "christmas" if t.tm_mon == 12 and t.tm_mday <= 26 else "fireworks" if md == (12, 31) else None


def choose(flair, d, level):
    """The next ornament: no repeats until the bag is empty, some fitting the hour."""
    rng, hour = flair.rng, d["local"].tm_hour
    special = season(d["local"])
    if special and rng.random() < 0.2:
        return special
    if (hour >= 21 or hour < 5) and rng.random() < 0.35:
        return rng.choice(("night", "star", "lighthouse"))
    text = (get(d["weather"], "observation", "text", kind=str) or "").lower()
    if any(k in text for k in ("thunder", "rain")) and rng.random() < 0.2:
        return "storm"
    if not flair.bag:
        flair.bag = [k for k in (FOR_ALL if level == "max" else CALM) if rng.random() < RARE.get(k, 1.0)]
        rng.shuffle(flair.bag)
    return flair.bag.pop()


def groups():
    out = {}
    for k, (title, group, _) in SHOWS.items():
        out.setdefault(group, {})[k] = title
    return out

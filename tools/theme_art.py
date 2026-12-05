#!/usr/bin/env python3
"""
Readable sources for the inline SVG decorations of the 2026-12-04 (PM)
specialty themes: Midnight Sakura, Mariner, Neo Tokyo, Cascadia, MAGI,
plus the seasonal Christmas Harbor theme.

All artwork here is original, drawn for PirateBox. styles.css carries the
encoded data: URIs (no external files, fonts or requests, so the site stays
fully offline). To change a decoration, edit the SVG below and run:

    python3 tools/theme_art.py NAME      # prints url("data:...") for NAME
    python3 tools/theme_art.py --check   # every NAME's URI is in styles.css

and paste the printed value into styles.css. Generated forest/skyline
shapes use a fixed seed, so output is reproducible.
"""
import os
import random
import sys


def enc(svg):
    svg = " ".join(svg.split())
    for a, b in (("%", "%25"), ("#", "%23"), ("<", "%3C"), (">", "%3E"), ('"', "'")):
        svg = svg.replace(a, b)
    return 'url("data:image/svg+xml,' + svg + '")'


SVG = "<svg xmlns='http://www.w3.org/2000/svg' "


def blossom(x, y, s=1.0, rot=0, fill=None, center=None):
    f = f" fill='{fill}'" if fill else ""
    petals = "".join(
        f"<ellipse cy='-6' rx='4.5' ry='6.5' transform='rotate({a})'/>" for a in (0, 72, 144, 216, 288))
    c = f"<circle r='2.2' fill='{center}'/>" if center else ""
    return f"<g transform='translate({x} {y}) scale({s}) rotate({rot})'{f}>{petals}{c}</g>"


# ---------------------------------------------------------------- Midnight Sakura
def nightsakura_texture():
    stars = [(18, 30, .8, .55), (96, 12, .6, .4), (160, 54, 1.0, .5), (204, 118, .7, .35),
             (60, 98, .6, .35), (130, 150, .9, .45), (30, 186, .7, .4), (186, 200, .6, .35),
             (112, 210, .5, .3), (8, 120, .5, .3)]
    dots = "".join(f"<circle cx='{x}' cy='{y}' r='{r}' fill-opacity='{o}'/>" for x, y, r, o in stars)
    return (SVG + "width='220' height='220' viewBox='0 0 220 220'>"
            f"<g fill='#fff3f8'>{dots}</g>"
            f"<g fill='#c46f97' fill-opacity='.09'>{blossom(84, 64, .9, 10)}{blossom(170, 160, .6, 40)}</g></svg>")


def nightsakura_moon():
    return (SVG + "viewBox='0 0 260 260'><defs>"
            "<radialGradient id='h'><stop offset='0' stop-color='#ffe3ef' stop-opacity='.20'/>"
            "<stop offset='.32' stop-color='#f3b6d0' stop-opacity='.07'/>"
            "<stop offset='1' stop-color='#f3b6d0' stop-opacity='0'/></radialGradient>"
            "<radialGradient id='m' cx='.38' cy='.36'><stop offset='0' stop-color='#fff8fb'/>"
            "<stop offset='1' stop-color='#e9c6d8'/></radialGradient></defs>"
            "<circle cx='130' cy='130' r='130' fill='url(#h)'/>"
            "<circle cx='130' cy='130' r='34' fill='url(#m)'/>"
            "<g fill='#d9b3c6' fill-opacity='.45'><circle cx='118' cy='122' r='6'/>"
            "<circle cx='143' cy='145' r='4.5'/><circle cx='141' cy='115' r='2.6'/>"
            "<circle cx='124' cy='147' r='2'/></g></svg>")


def nightsakura_branch():
    glow = ("<radialGradient id='g'><stop offset='0' stop-color='#ff9cc2' stop-opacity='.55'/>"
            "<stop offset='1' stop-color='#ff9cc2' stop-opacity='0'/></radialGradient>")
    spots = [(86, 42, 1.0), (124, 18, .8), (48, 72, .9), (104, 70, .7), (148, 40, .6)]
    halos = "".join(f"<circle cx='{x}' cy='{y}' r='{17 * s}' fill='url(#g)'/>" for x, y, s in spots)
    flowers = "".join(blossom(x, y, s, (x * 7) % 72, None, "#ff6fa3") for x, y, s in spots)
    return (SVG + f"viewBox='0 0 170 110'><defs>{glow}</defs>"
            "<path d='M170 6C134 10 108 24 88 44S56 78 30 84' fill='none' stroke='#5c3b4e' stroke-width='3.2' stroke-linecap='round'/>"
            "<path d='M104 30c6 14 4 28-2 40M130 14c4 10 2 22-4 30M150 22c-2 8 0 14 0 20' fill='none' stroke='#5c3b4e' stroke-width='1.8' stroke-linecap='round'/>"
            f"{halos}<g fill='#fbd0e0'>{flowers}</g>"
            "<g fill='#ffe4ee'><circle cx='96' cy='60' r='3.2'/><circle cx='112' cy='26' r='2.8'/><circle cx='64' cy='60' r='2.4'/></g></svg>")


def nightsakura_petals():
    p = [(40, 60, 4, 6.5, 30, '#ffb3cf'), (300, 120, 3.5, 6, -40, '#ffd6e5'), (180, 260, 4, 6.5, 70, '#ffb3cf'),
         (380, 360, 3.2, 5.5, 15, '#ffc7da'), (90, 440, 3.6, 6, -60, '#ffd6e5'), (250, 470, 2.8, 4.8, 50, '#ffb3cf')]
    e = "".join(f"<ellipse cx='{x}' cy='{y}' rx='{rx}' ry='{ry}' transform='rotate({r} {x} {y})' fill='{c}'/>"
                for x, y, rx, ry, r, c in p)
    return SVG + f"width='420' height='520' viewBox='0 0 420 520'>{e}</svg>"


# ---------------------------------------------------------------- Mariner
def compass_rose(size=300, light="#d4a94f", dark="#8a6a2a", ring="#d4a94f"):
    c = size / 2
    r = c - 4
    out = [SVG + f"viewBox='0 0 {size} {size}'>",
           f"<g fill='none' stroke='{ring}'>",
           f"<circle cx='{c}' cy='{c}' r='{r}' stroke-width='1.4'/>",
           f"<circle cx='{c}' cy='{c}' r='{r - 7}' stroke-width='.8'/>",
           # 128 ticks around the bezel
           f"<circle cx='{c}' cy='{c}' r='{r - 3.5}' stroke-width='6' stroke-dasharray='.7 {2 * 3.14159 * (r - 3.5) / 128 - .7:.3f}'/>",
           f"<circle cx='{c}' cy='{c}' r='{r * .42:.1f}' stroke-width='.8'/>",
           "</g>"]
    # rhumb lines
    out.append(f"<g stroke='{ring}' stroke-width='.5' stroke-opacity='.6'>")
    for k in range(16):
        out.append(f"<path d='M{c} {c}V{c - r + 8}' transform='rotate({k * 22.5} {c} {c})'/>")
    out.append("</g>")

    def point(length, width, angle):
        tip = c - length
        return (f"<g transform='rotate({angle} {c} {c})'>"
                f"<path d='M{c} {tip}L{c + width} {c}H{c}Z' fill='{light}'/>"
                f"<path d='M{c} {tip}L{c - width} {c}H{c}Z' fill='{dark}'/></g>")
    for a in (45, 135, 225, 315):
        out.append(point(r * .62, r * .09, a))
    for a in (0, 90, 180, 270):
        out.append(point(r - 10, r * .13, a))
    out.append(f"<circle cx='{c}' cy='{c}' r='{r * .05:.1f}' fill='{dark}' stroke='{light}'/>")
    out.append("</svg>")
    return "".join(out)


def mariner_texture():
    soundings = [(30, 52, "12"), (178, 30, "18"), (96, 120, "9"), (204, 168, "23"), (52, 206, "15"), (150, 222, "7")]
    nums = "".join(f"<text x='{x}' y='{y}'>{t}</text>" for x, y, t in soundings)
    return (SVG + "width='240' height='240' viewBox='0 0 240 240'>"
            "<g fill='none' stroke='#d4a94f' stroke-opacity='.07'><path d='M0 .5H240M.5 0V240' stroke-width='1'/>"
            "<path d='M0 120.5H240M120.5 0V240' stroke-width='.6' stroke-dasharray='2 4'/></g>"
            "<path d='M-10 150C40 130 70 176 120 160S200 110 250 130' fill='none' stroke='#8fb4d8' stroke-opacity='.06' stroke-width='1' stroke-dasharray='6 3 1 3'/>"
            f"<g font-family='Georgia,serif' font-style='italic' font-size='8' fill='#c9d6e3' fill-opacity='.08'>{nums}</g></svg>")


def mariner_waves():
    return (SVG + "width='400' height='64' viewBox='0 0 400 64'>"
            "<path d='M0 26C50 14 100 14 150 26S250 38 300 26 350 14 400 26V64H0Z' fill='#13304f' fill-opacity='.55'/>"
            "<path d='M0 40C66 30 133 30 200 40S333 50 400 40V64H0Z' fill='#0d2440' fill-opacity='.7'/>"
            "<path d='M0 26C50 14 100 14 150 26S250 38 300 26 350 14 400 26' fill='none' stroke='#9fc0dd' stroke-opacity='.22' stroke-width='1.2'/></svg>")


def mariner_rule():
    return (SVG + "viewBox='0 0 140 10'>"
            "<path d='M0 5H58M82 5H140' stroke='#d4a94f' stroke-width='1'/>"
            "<path d='M70 0L76 5L70 10L64 5Z' fill='#d4a94f'/><circle cx='58' cy='5' r='1.6' fill='#d4a94f'/>"
            "<circle cx='82' cy='5' r='1.6' fill='#d4a94f'/></svg>")


# ---------------------------------------------------------------- Neo Tokyo
def neotokyo_skyline():
    rnd = random.Random(1987)
    w, h = 800, 170
    parts = [SVG + f"width='{w}' height='{h}' viewBox='0 0 {w} {h}'>"]
    back, front, wins = [], [], []
    x = 0
    while x < w:
        bw = rnd.randint(26, 60)
        bh = rnd.randint(50, 125)
        back.append(f"M{x} {h}V{h - bh}h{bw}V{h}")
        x += bw + rnd.randint(-6, 4)
    x = 10
    while x < w:
        bw = rnd.randint(22, 46)
        bh = rnd.randint(30, 90)
        front.append(f"M{x} {h}V{h - bh}h{bw}V{h}")
        for _ in range(rnd.randint(2, 6)):
            wx = x + rnd.randint(3, max(4, bw - 6))
            wy = h - bh + rnd.randint(6, max(7, bh - 8))
            col = rnd.choice(["#2ee6ff", "#2ee6ff", "#ff3ea5", "#ffd23f"])
            wins.append(f"<rect x='{wx}' y='{wy}' width='3' height='2' fill='{col}' fill-opacity='.55'/>")
        x += bw + rnd.randint(8, 30)
    parts.append(f"<path d='{' '.join(back)}' fill='#110e24'/>")
    # broadcast tower
    parts.append("<path d='M512 170L520 40L528 170Z M519 40V18h2V40' fill='#110e24' stroke='#110e24'/>"
                 "<circle cx='520' cy='17' r='2.2' fill='#ff4f6d'/>")
    parts.append(f"<path d='{' '.join(front)}' fill='#0a0818'/>")
    parts.append("".join(wins))
    # vertical neon signs
    parts.append("<rect x='214' y='88' width='4' height='30' fill='#ff3ea5' fill-opacity='.7'/>"
                 "<rect x='636' y='70' width='4' height='36' fill='#2ee6ff' fill-opacity='.7'/>"
                 "<rect x='388' y='96' width='22' height='3' fill='#2ee6ff' fill-opacity='.6'/></svg>")
    return "".join(parts)


def neotokyo_rain():
    rnd = random.Random(2049)
    lines = []
    for col in range(0, 300, 15):
        y = rnd.randint(0, 380)
        for _ in range(rnd.randint(1, 2)):
            ln = rnd.randint(18, 60)
            lines.append(f"<path d='M{col + 7} {y}v{ln}' stroke-dasharray='2 3'/>")
            y = (y + ln + rnd.randint(60, 160)) % 400
    return (SVG + "width='300' height='400' viewBox='0 0 300 400'>"
            f"<g stroke='#2ee6ff' stroke-width='1.6'>{''.join(lines)}</g></svg>")


# ---------------------------------------------------------------- Cascadia
def fir(x, base, h, w):
    t = base - h
    pts = [(x, t), (x + w * .26, t + h * .32), (x + w * .13, t + h * .32), (x + w * .38, t + h * .62),
           (x + w * .2, t + h * .62), (x + w * .5, t + h * .92), (x + w * .06, t + h * .92), (x + w * .06, base),
           (x - w * .06, base), (x - w * .06, t + h * .92), (x - w * .5, t + h * .92), (x - w * .2, t + h * .62),
           (x - w * .38, t + h * .62), (x - w * .13, t + h * .32), (x - w * .26, t + h * .32)]
    return "M" + "L".join(f"{px:.0f} {py:.0f}" for px, py in pts) + "Z"


def cascadia_forest():
    rnd = random.Random(1859)
    W, H = 1200, 190
    out = [SVG + f"width='{W}' height='{H}' viewBox='0 0 {W} {H}'>"]
    # distant volcanic peak with a snowfield
    out.append("<path d='M560 190L742 44Q760 30 778 44L990 190Z' fill='#1b2a27'/>"
               "<path d='M712 70L742 44Q760 30 778 44L812 72L792 66L776 78L760 64L744 76L730 66Z' fill='#cfd8d2' fill-opacity='.22'/>")
    for layer, (col, hmin, hmax, step, base) in enumerate(
            [("#16241f", 50, 85, 28, 172), ("#111c18", 60, 110, 38, 182), ("#0a120f", 80, 140, 54, 194)]):
        paths = []
        x = rnd.randint(-10, 10)
        while x < W + 20:
            hh = rnd.randint(hmin, hmax)
            paths.append(fir(x, base, hh, hh * .42))
            x += step + rnd.randint(-8, 12)
        ground = f"M0 {H}V{base - 8}H{W}V{H}Z"
        out.append(f"<path d='{ground} {' '.join(paths)}' fill='{col}'/>")
    out.append("</svg>")
    return "".join(out)


def cascadia_texture():
    return (SVG + "width='360' height='360' viewBox='0 0 360 360'>"
            "<g fill='none' stroke='#cfe0c4' stroke-opacity='.045' stroke-width='1'>"
            "<path d='M-10 70C60 40 120 100 190 76S310 20 370 60'/>"
            "<path d='M-10 96C70 70 120 126 196 104S300 52 370 88'/>"
            "<path d='M-10 122C80 100 130 150 200 132S290 86 370 116'/>"
            "<path d='M250 250c40-10 70 14 64 40s-50 40-84 26-30-58 20-66z'/>"
            "<path d='M256 266c22-4 40 8 36 24s-30 24-48 14-14-34 12-38z'/>"
            "<path d='M-10 300C60 280 110 320 170 300S280 250 370 280'/>"
            "<path d='M-10 330C70 310 120 350 180 332S300 284 370 310'/></g></svg>")


def cascadia_fir_icon():
    return (SVG + "viewBox='0 0 20 24'>"
            f"<path d='{fir(10, 24, 24, 16)}' fill='#a9d18e'/></svg>")


# ---------------------------------------------------------------- MAGI
def magi_hex_texture():
    # pointy-top hex lattice: one hex plus the shared vertical edge below it
    # tiles seamlessly at 56 x 97 (r = 32.33: width sqrt(3) r, height 3 r)
    return (SVG + "width='56' height='97' viewBox='0 0 56 97'>"
            "<path d='M28 0L56 16.17V48.5L28 64.67L0 48.5V16.17Z M28 64.67V97' "
            "fill='none' stroke='#ff8a1f' stroke-opacity='.05' stroke-width='1'/></svg>")


def hexagon(cx, cy, r):
    import math
    pts = [(cx + r * math.cos(math.radians(60 * k - 30)), cy + r * math.sin(math.radians(60 * k - 30))) for k in range(6)]
    return "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in pts) + "Z"


def magi_hex_cluster():
    r = 15
    import math
    dx = r * math.sqrt(3)
    cells = [(0, 0), (1, 0), (2, 0), (.5, 1), (1.5, 1), (1, 2)]
    out = [SVG + "viewBox='0 0 120 100'>"]
    for i, (cx, cy) in enumerate(cells):
        x = 22 + cx * dx
        y = 20 + cy * r * 1.5
        fill = "#ff4b3e" if i == 4 else "none"
        op = ".85" if i == 4 else "1"
        out.append(f"<path d='{hexagon(x, y, r - 1.5)}' fill='{fill}' fill-opacity='{op}' stroke='#ff8a1f' stroke-width='1.6'/>")
    out.append("<path d='M8 92H112' stroke='#ff8a1f' stroke-width='1'/><path d='M8 88v8M112 88v8' stroke='#ff8a1f' stroke-width='1'/>")
    out.append("</svg>")
    return "".join(out)


def magi_gauge():
    out = [SVG + "viewBox='0 0 300 300'><g fill='none' stroke='#ff8a1f'>"]
    for r, sw, dash in ((280, 1.2, None), (262, 10, "1 6"), (230, .8, "14 6"), (190, 1, None), (150, .8, "2 4")):
        d = f" stroke-dasharray='{dash}'" if dash else ""
        out.append(f"<circle cx='0' cy='300' r='{r}' stroke-width='{sw}'{d}/>")
    out.append("<path d='M0 300L262 140' stroke-width='1.4'/><path d='M0 300L120 30' stroke-width='.6' stroke-dasharray='3 3'/>")
    out.append("</g></svg>")
    return "".join(out)


# ---------------------------------------------------------------- Christmas Harbor
# A harbour on a winter night: a lighthouse, a schooner "dressed" with a
# tree of masthead lights, snow, evergreen garland, cranberry and gold.
GOLD, CRAN, PINE, IVORY = "#e8c26a", "#b3203a", "#1f5a44", "#f7f0e1"


def christmas_texture():
    # faint six-armed snowflakes and tiny stars on the page
    def flake(x, y, s, o):
        arms = "".join(f"<path d='M0 0V-{6*s}M0 -{3.6*s}l{1.6*s} -{1.4*s}M0 -{3.6*s}l-{1.6*s} -{1.4*s}' transform='rotate({a})'/>" for a in range(0, 360, 60))
        return f"<g transform='translate({x} {y})' stroke-opacity='{o}'>{arms}</g>"
    flakes = flake(40, 50, 1.1, .16) + flake(170, 120, .8, .12) + flake(90, 190, .9, .14)
    stars = "".join(f"<circle cx='{x}' cy='{y}' r='{r}' fill-opacity='{o}'/>" for x, y, r, o in
                    [(130, 26, .8, .5), (206, 60, .6, .4), (20, 140, .7, .4), (220, 200, .6, .35), (120, 236, .5, .3), (66, 96, .5, .35)])
    return (SVG + "width='240' height='240' viewBox='0 0 240 240'>"
            f"<g fill='none' stroke='{IVORY}' stroke-width='.9' stroke-linecap='round'>{flakes}</g>"
            f"<g fill='#fff6dc'>{stars}</g></svg>")


def christmas_harbor():
    # Bottom-of-screen harbour silhouette, 1200 x 170. Static.
    random.seed(1225)
    hills = "M0 120 " + " ".join(f"L{x} {100 - 18 * abs(((x / 300) % 2) - 1) + random.uniform(-4, 4):.0f}" for x in range(0, 1201, 60)) + " L1200 170 L0 170Z"
    snowcap = "M0 118 " + " ".join(f"L{x} {98 - 18 * abs(((x / 300) % 2) - 1):.0f}" for x in range(0, 1201, 60)) + " L1200 104"
    # lighthouse at x=1030
    lh = ("<g transform='translate(1030 0)'>"
          "<path d='M-14 140 L-9 72 L9 72 L14 140Z' fill='#0d2226'/>"
          f"<path d='M-11 112 L11 112 L12 122 L-12 122Z M-9.6 90 L9.6 90 L10.4 98 L-10.4 98Z' fill='{CRAN}' fill-opacity='.8'/>"
          "<rect x='-10' y='64' width='20' height='8' fill='#0d2226'/>"
          f"<rect x='-6' y='54' width='12' height='10' fill='{GOLD}'/>"
          "<path d='M-8 54 L0 46 L8 54Z' fill='#0d2226'/>"
          f"<path d='M0 59 L-160 40 L-160 74Z' fill='url(#beam)'/>"
          "</g>")
    # schooner with a light-tree from masthead to bow/stern at x=300
    lights = []
    for side, (x0, y0) in (("l", (230, 132)), ("r", (380, 132))):
        for k in range(1, 12):
            t = k / 12
            x = 300 + (x0 - 300) * t
            y = 40 + (y0 - 40) * t
            col = (GOLD, CRAN, "#7fd1a0", "#fff1c4")[(k + (side == "r")) % 4]
            lights.append(f"<circle cx='{x:.1f}' cy='{y:.1f}' r='2.1' fill='{col}'/>")
    ship = ("<g>"
            "<path d='M222 132 Q300 150 390 132 L380 146 Q300 158 232 146Z' fill='#0d2226'/>"
            "<path d='M300 132V36M336 132V58' stroke='#0d2226' stroke-width='3'/>"
            "<path d='M230 132 L300 40 L380 132' fill='none' stroke='#0d2226' stroke-width='.8'/>"
            f"<path d='M296 36 l4 -7 l4 7 l-7 -4.5 h6Z' fill='{GOLD}'/>"
            + "".join(lights) + "</g>")
    # small harbour houses with warm windows, snowy roofs
    houses = ""
    for i, x in enumerate((560, 600, 646, 700, 744)):
        h = 22 + (i % 3) * 6
        houses += (f"<rect x='{x}' y='{140 - h}' width='34' height='{h}' fill='#0e2629'/>"
                   f"<path d='M{x - 3} {140 - h} L{x + 17} {124 - h} L{x + 37} {140 - h}Z' fill='#132f33'/>"
                   f"<path d='M{x - 3} {140 - h} L{x + 17} {124 - h} L{x + 37} {140 - h}' fill='none' stroke='{IVORY}' stroke-opacity='.7' stroke-width='2'/>"
                   f"<rect x='{x + 7}' y='{146 - h}' width='6' height='7' fill='{GOLD}' fill-opacity='.85'/>"
                   f"<rect x='{x + 21}' y='{146 - h}' width='6' height='7' fill='{GOLD}' fill-opacity='.6'/>")
    water = "".join(f"<path d='M{x} {154 + (x % 7)} h{18 + x % 13}' stroke='{GOLD}' stroke-opacity='.22' stroke-width='1.2'/>" for x in range(20, 1200, 47))
    return (SVG + "viewBox='0 0 1200 170' preserveAspectRatio='xMidYMax slice'><defs>"
            f"<linearGradient id='beam' x1='1' x2='0'><stop offset='0' stop-color='#ffe7a8' stop-opacity='.45'/><stop offset='1' stop-color='#ffe7a8' stop-opacity='0'/></linearGradient></defs>"
            f"<path d='{hills}' fill='#0f2a2c'/>"
            f"<path d='{snowcap}' fill='none' stroke='{IVORY}' stroke-opacity='.35' stroke-width='3'/>"
            f"<rect y='140' width='1200' height='30' fill='#081517'/>{water}{houses}{ship}{lh}</svg>")


def christmas_snow():
    random.seed(24)
    dots = []
    for _ in range(26):
        x, y, r = random.uniform(0, 420), random.uniform(0, 520), random.choice((1.2, 1.6, 2.0, 2.6))
        dots.append(f"<circle cx='{x:.0f}' cy='{y:.0f}' r='{r}' fill-opacity='{random.uniform(.55, .95):.2f}'/>")
    return SVG + f"width='420' height='520' viewBox='0 0 420 520'><g fill='#ffffff'>{''.join(dots)}</g></svg>"


def christmas_garland():
    # Corner swag for hero cards: evergreen garland, ornaments and a bow. 220 x 90.
    needles = []
    random.seed(7)
    for k in range(0, 34):
        t = k / 33
        x = 220 - 210 * t
        y = 8 + 46 * (4 * t * (1 - t))
        for a in (-50, 0, 50):
            l = random.uniform(7, 11)
            needles.append(f"<path d='M{x:.0f} {y:.0f}l{l:.0f} 0' transform='rotate({a + random.uniform(-12, 12) + 90:.0f} {x:.0f} {y:.0f})'/>")
    orn = ""
    for x, y, c in ((176, 44, CRAN), (120, 60, GOLD), (66, 50, CRAN), (150, 58, "#2d7d5e"), (94, 60, GOLD)):
        orn += (f"<path d='M{x} {y - 6}V{y - 14}' stroke='{GOLD}' stroke-width='.8'/>"
                f"<circle cx='{x}' cy='{y}' r='6.5' fill='{c}'/>"
                f"<circle cx='{x - 2.2}' cy='{y - 2.2}' r='1.8' fill='#fff' fill-opacity='.55'/>")
    bow = (f"<g transform='translate(206 14)' fill='{CRAN}'>"
           "<path d='M0 0 C-14 -12 -20 4 -4 4Z M0 0 C14 -12 20 4 4 4Z'/>"
           "<path d='M-2 3 L-8 20 L-3 17 Z M2 3 L8 20 L3 17Z'/><circle r='3' fill='#8e1830'/></g>")
    return (SVG + "viewBox='0 0 220 90'>"
            f"<g stroke='{PINE}' stroke-width='2.2' stroke-linecap='round'>{''.join(needles)}</g>"
            f"<g stroke='#2d7d5e' stroke-width='1.2' stroke-linecap='round' opacity='.8'>{''.join(needles[::3])}</g>"
            f"{orn}{bow}</svg>")


def christmas_lights():
    # One repeating segment of a light string for the navbar edge: 96 x 18.
    cols = (GOLD, CRAN, "#7fd1a0", "#fff1c4")
    bulbs = "".join(
        f"<g transform='translate({12 + 24 * i} 9)'><path d='M0 -6v3' stroke='#4b5a52' stroke-width='1.4'/>"
        f"<ellipse cy='2' rx='3.2' ry='4.6' fill='{c}'/><ellipse cy='2' rx='6' ry='7' fill='{c}' fill-opacity='.18'/></g>"
        for i, c in enumerate(cols))
    return (SVG + "width='96' height='18' viewBox='0 0 96 18'>"
            "<path d='M0 3 Q12 7 24 3 T48 3 T72 3 T96 3' fill='none' stroke='#4b5a52' stroke-width='1.2'/>"
            f"{bulbs}</svg>")


def christmas_wreath():
    # Live Display clock wreath: 400 x 400 ring of evergreen, berries, gold bells-free bow.
    random.seed(1224)
    c, R = 200, 186
    import math
    parts = []
    for k in range(110):
        a = 2 * math.pi * k / 110
        rr = R + random.uniform(-9, 9)
        x, y = c + rr * math.cos(a), c + rr * math.sin(a)
        d = math.degrees(a) + 90 + random.uniform(-50, 50)
        col = random.choice((PINE, "#2d7d5e", "#184a39"))
        parts.append(f"<path d='M{x:.0f} {y:.0f}l{random.uniform(11, 17):.0f} 0' stroke='{col}' transform='rotate({d:.0f} {x:.0f} {y:.0f})'/>")
    berries = ""
    for k in range(14):
        a = 2 * math.pi * (k + .5) / 14 - math.pi / 2
        x, y = c + R * math.cos(a), c + R * math.sin(a)
        if y > 340:   # leave room for the bow at the bottom
            continue
        berries += "".join(f"<circle cx='{x + dx:.1f}' cy='{y + dy:.1f}' r='4' fill='{CRAN}'/>" for dx, dy in ((0, 0), (5, 3), (-3, 5)))
        berries += f"<circle cx='{x - 1:.1f}' cy='{y - 1:.1f}' r='1.2' fill='#fff' fill-opacity='.6'/>"
    bow = (f"<g transform='translate(200 386)'><g fill='{CRAN}'>"
           "<path d='M0 0 C-34 -26 -46 10 -8 8Z M0 0 C34 -26 46 10 8 8Z'/>"
           "<path d='M-4 6 L-20 44 L-10 38 L-6 46 Z M4 6 L20 44 L10 38 L6 46Z'/></g>"
           f"<circle r='7' fill='#8e1830' stroke='{GOLD}' stroke-width='1.5'/></g>")
    return (SVG + "viewBox='0 0 400 440'>"
            f"<g stroke-width='3' stroke-linecap='round' fill='none'>{''.join(parts)}</g>{berries}{bow}</svg>")


ART = {
    "nightsakura-texture": nightsakura_texture,
    "nightsakura-moon": nightsakura_moon,
    "nightsakura-branch": nightsakura_branch,
    "nightsakura-petals": nightsakura_petals,
    "mariner-texture": mariner_texture,
    "mariner-rose": lambda: compass_rose(300),
    "mariner-rose-small": lambda: compass_rose(120, light="#e2bd6a", dark="#8a6a2a", ring="#d4a94f"),
    "mariner-waves": mariner_waves,
    "mariner-rule": mariner_rule,
    "neotokyo-skyline": neotokyo_skyline,
    "neotokyo-rain": neotokyo_rain,
    "cascadia-forest": cascadia_forest,
    "cascadia-texture": cascadia_texture,
    "cascadia-fir": cascadia_fir_icon,
    "magi-hex": magi_hex_texture,
    "magi-cluster": magi_hex_cluster,
    "magi-gauge": magi_gauge,
    "christmas-texture": christmas_texture,
    "christmas-harbor": christmas_harbor,
    "christmas-snow": christmas_snow,
    "christmas-garland": christmas_garland,
    "christmas-lights": christmas_lights,
    "christmas-wreath": christmas_wreath,
}


def main(argv):
    if argv[:1] == ["--check"]:
        root = os.path.join(os.path.dirname(__file__), "..", "var/www/html/public")
        css = open(os.path.join(root, "assets/styles.css")).read() + open(os.path.join(root, "display/display.css")).read()
        bad = [n for n, f in ART.items() if enc(f()) not in css]
        print("all art in styles.css" if not bad else "out of date: " + ", ".join(bad))
        return 1 if bad else 0
    for name in argv or ART:
        print(f"{name}: {enc(ART[name]())}" if not argv else enc(ART[name]()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

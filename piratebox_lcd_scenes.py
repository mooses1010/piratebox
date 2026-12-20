#!/usr/bin/env python3
"""The 20x4 LCD's personality (docs/LCD-20X4.md): the beating heart and a few
short moments. A scene is a list of (frame, seconds). Nothing here decides
when to play; that is piratebox_lcd.Director, which also cuts scenes short."""
from piratebox_lcd_panel import BLANK, art, centre, clean, lines, mirrored
from piratebox_lcd_pages import battery, get, wrap

# --- The heart ----------------------------------------------------------------
# Six cells wide, four high: 35 by 35 dots counting the gaps between cells, so
# it looks as wide as it is high. Only eight characters exist for 18 cells:
#   A/a  a lobe's outer and inner flank      E/e  the widest part's outer edge
#   T    a lobe's top                        D/d  the long diagonal (used twice)
#   F    full                                (small letters: mirrored)
# All frames use the same cells. A beat only changes dots inside characters,
# never a cell, so nothing is erased and nothing flickers.
MAP = ("ATaATa",
       "EFFFFe",
       " DFFd ",
       "  Dd  ")
POSES = {
    "small": dict(A="00000 00000 00000 00001 00011 00111 01111 01111", T="00000 00000 00000 01110 11111 11111 11111 11111",
                  E="01111 01111 01111 01111 00111 00111 00011 00001", D="01111 00111 00111 00011 00011 00001 00001 00000"),
    "half": dict(A="00000 00001 00011 00111 01111 01111 11111 11111", T="00000 01110 11111 11111 11111 11111 11111 11111",
                 E="11111 11111 11111 01111 01111 00111 00111 00011", D="01111 01111 00111 00111 00011 00011 00001 00001"),
    "full": dict(A="00001 00011 00111 01111 01111 11111 11111 11111", T="01110 11111 11111 11111 11111 11111 11111 11111",
                 E="11111 11111 11111 11111 01111 01111 00111 00011", D="11111 01111 01111 00111 00111 00011 00011 00001"),
}
# Private characters, so they can never be mistaken for text.
CELL = {c: chr(0xE000 + i) for i, c in enumerate("ATaEeDdF")}
# lub - dub - rest, about 56 beats a minute. No step is shorter than a slow
# LCD needs to follow (docs/LCD-20X4.md, "The heart").
BEAT = (("full", 0.17), ("half", 0.14), ("full", 0.17), ("half", 0.11), ("small", 0.48))


def heart(pose):
    g = {k: art(v) for k, v in POSES[pose].items()}
    g |= {k.lower(): mirrored(g[k]) for k in "AED"} | {"F": (31,) * 8}
    rows = [" " * 7 + "".join(CELL.get(c, c) for c in row) + " " * 7 for row in MAP]
    return lines(*rows, glyphs={CELL[k]: v for k, v in g.items()})


def heartbeat(beats=7):
    """Fades in by appearing small, beats, rests, leaves."""
    return [(heart("small"), 0.7)] + [(heart(p), s) for _ in range(beats) for p, s in BEAT] + [(heart("small"), 0.9), (BLANK, 0.25)]


# --- Moments ------------------------------------------------------------------

def _card(rows, seconds=5.0):
    return [(lines(*[centre(r) for r in rows]), seconds), (BLANK, 0.2)]


def ship(d):
    return get(d["prog"], "device", "name", kind=str) or "PirateBox"


def part_of_day(hour):
    return "Good morning" if 5 <= hour < 12 else "Good afternoon" if 12 <= hour < 18 else "Good evening"


def hello(d):
    name = clean(ship(d))
    return _card([f"♥ {name} ♥" if len(name) <= 16 else name, "", part_of_day(d["local"].tm_hour) + ",", "Captain."], 4.0) + heartbeat(2)


def switch_off(low=False, waits=False):
    """The last text of the LCD program. Files are still open: no word of "safe"
    or "done". `waits`: the last stage will tell when (piratebox_shutdown.py)."""
    if low:
        return lines("BATTERY EMPTY", "Wait 2 minutes. Then", "set UPS switch OFF", "and plug in charger.")
    if waits:
        return lines("SHUTTING DOWN", "Saving everything.", "Keep the power on", "until I go dark.")
    return lines("SHUTTING DOWN", "Wait 2 minutes. Then", "set the UPS switch", "to OFF.")


def restarting(d):
    return _card([ship(d), "", "Restarting.", "Back in a minute."], 1.5)


def voyage_begins(d, n=None):
    return _card(["⚓ CASTING OFF ⚓", "", f"Voyage {n}" if n else "A new voyage", "Fair winds!"]) + heartbeat(3)


def voyage_ends(d, n=None):
    return _card(["⚓ MADE PORT ⚓", "", f"Voyage {n} is over" if n else "The voyage is over", "Welcome back."]) + heartbeat(3)


def level_up(d):
    xp = get(d["prog"], "xp", kind=dict) or {}
    return _card(["♪ LEVEL UP ♪", "", f"Level {xp.get('level', '--')}", get(d["prog"], "title", kind=str) or ""]) + heartbeat(4)


def milestone(heading, label):
    """An achievement or an order carried out, by the name Progression gave it."""
    return _card([heading, ""] + wrap(label)) + heartbeat(3)


def quip(d, chooser):
    """A line from PirateBox's own collection (piratebox_quips.py), never one
    that needs a fact the LCD does not have."""
    hour, on = d["local"].tm_hour, []
    pct, _, flow = battery(d)
    if flow == "discharging":
        on.append("battery")
    sails = get(d["prog"], "mesh_counts", "heard_1h", kind=float)
    if sails:
        on.append("mesh")
    if get(d["field"], "uplink", "state") == "internet":
        on.append("online")
    guests = get(d["status"], "wifi_clients", kind=float)
    if guests is not None:
        on.append("guests" if guests else "alone")
    on.append("night" if hour >= 22 or hour < 5 else "dawn" if hour < 9 else "day" if hour < 17 else "evening")
    text = chooser.choose(on, {"percent": pct and int(pct), "sails": sails and int(sails), "guests": guests and int(guests),
                               "title": get(d["prog"], "title", kind=str)})
    return _card([""] + wrap(text) + [f"- {ship(d)}"[:20]], 6.0)


GREETINGS = {                 # for the preview: id -> (title, steps from data)
    "heart": ("The heart", lambda d, q: heartbeat()),
    "hello": ("Startup greeting", lambda d, q: hello(d)),
    "farewell": ("Shutting down", lambda d, q: [(switch_off(False, True), 4.0)]),
    "voyage-begins": ("Voyage begins", lambda d, q: voyage_begins(d, 13)),
    "voyage-ends": ("Voyage ends", lambda d, q: voyage_ends(d, 13)),
    "level-up": ("Level up", lambda d, q: level_up(d)),
    "achievement": ("Achievement", lambda d, q: milestone("♪ ACHIEVEMENT ♪", "Small Crowd")),
    "order": ("Order carried out", lambda d, q: milestone("ORDER CARRIED OUT", "Fresh Tidings")),
    "quip": ("A short message", lambda d, q: quip(d, q)),
}

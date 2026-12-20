#!/usr/bin/env python3
"""Flair's instrument pictures (docs/LCD-FLAIR.md): the same reports as
piratebox_lcd_pages.py, drawn large and moving.

A picture is a function (look, t) -> Grid, or None if its figures are missing;
t counts seconds since it came up. Rules:
  - every figure is a report's; what moves either follows a figure or is plainly
    an ornament, and nothing suggests a measurement PirateBox does not make;
  - estimates say "est"; speed, course, height and trips appear only if the
    operator's privacy setting let them into the data;
  - the familiar page with every figure always follows (Flair.turn).
"""
import math
import re
import time

import piratebox_lcd_pages as pages
from piratebox_lcd_flair import FONT3, FONT7, FULL, Grid, bitmap, blocks, cells_of, column, paint, rolled, sea, sprite, wide
from piratebox_lcd_pages import clean, get, hhmm, pair
from piratebox_lcd_panel import COLS, bar, rom

BOAT = sprite("..#..", "..##.", "..###", "..##.", "..#..", "#####", ".###.", ".....")
CLOUD = sprite("......####..........", "....########...###..", "...##########.#####.", "..##################", ".###################", "####################", ".##################.", "....................")


class Look:
    """One picture while it is on the glass, with a small memory for its numbers."""

    def __init__(self, flair, d, s, level):
        self.flair, self.d, self.s, self.level = flair, d, s, level
        self.began = self.make = None
        self.texts = {}

    def draw(self, t):
        return self.make(self, t) or cells_of(["", pages.centre("No figures now")])

    def rise(self, value, t, seconds=0.9):
        """A bar fills when the picture opens (Maximum Flair). Figures never
        run up: a number on the glass is always the reported one."""
        if self.level != "max" or t >= seconds:
            return value
        x = t / seconds
        return value * (1 - (1 - x) ** 2)

    def digits(self, text, t, font=FONT3):
        """Big dots of a text; digits that changed since the last look roll."""
        was = self.texts.get("now")
        if was is None or len(was[1]) != len(text):
            was = self.texts["now"] = (None, text, t)
        elif was[1] != text:
            was = self.texts["now"] = (was[1], text, t)
        old, new, at = was
        if old is None or self.s["fl_still"] or t - at >= 0.7:
            return bitmap(new, font)
        return rolled(old, new, (t - at) / 0.7, font)


def spark(g, r, values, rows=2, t=9.0):
    """Columns from a list, drawn from left to right. None is a gap, not zero."""
    have = [v for v in values if v is not None]
    low, high = min(have), max(have)
    span = (high - low) or 1
    for c, v in enumerate(values[-COLS:]):
        if v is None or c > t * 22:
            continue
        f = 0.12 + 0.88 * (v - low) / span
        for k in range(rows):
            g.put(r + rows - 1 - k, c + COLS - len(values[-COLS:]), column(min(1.0, max(0.0, f * rows - k))))
    return g


def flowing(g, r, fraction, t, way=0, left=0, width=COLS):
    """A filled bar whose filling runs forward (1), back (-1) or rests (0)."""
    inner = width - 2
    n = round(max(0.0, min(1.0, fraction)) * inner)
    g.text(r, left, "[").text(r, left + width - 1, "]")
    for i in range(n):
        g.put(r, left + 1 + i, FULL)
    if way and n:
        at = int(t * 9) % (n + 4)
        i = at if way > 0 else n - 1 - at
        if 0 <= i < n:
            g.put(r, left + 1 + i, ">" if way > 0 else "<")
    return g


def trace(look, name, least=6):
    v = get(look.d, "trace", name, kind=list)
    return v if v and sum(x is not None for x in v) >= least else None


# --- Power ------------------------------------------------------------------------

def power_charge(look, t=0.0):
    pct, volts, flow = pages.battery(look.d)
    if pct is None or volts is None:
        return None
    g = Grid()
    b = look.digits(f"{pct:.0f}", t)
    blocks(g, 0, 0, b)
    watts = get(pages.ups(look.d), "derived", "battery_power_w", kind=float)
    g.text(0, 12, "% est").text(1, 12, f"{volts:.2f}V")
    if watts is not None and flow in ("charging", "discharging"):
        g.text(2, 12, f"{'in' if flow == 'charging' else 'out'} {abs(watts):.{0 if abs(watts) >= 9.95 else 1}f}W")
    elif flow == "idle":
        g.text(2, 12, "resting")
    return flowing(g, 3, look.rise(pct, t) / 100, t, {"charging": 1, "discharging": -1}.get(flow, 0))


def power_left(look, t=0.0):
    u = pages.ups(look.d)
    r = get(u, "estimated", "runtime_range_hours", kind=list)
    if not pages.runtime(u) or pages.battery(look.d)[2] != "discharging" or r[1] <= 1:
        return None
    g = Grid()
    b = bitmap(f"{math.floor(r[0])}-{math.ceil(r[1])}")
    blocks(g, 0, 0, b)
    x = len(b[0]) + 1
    if x <= 14:
        g.text(0, x, "hours").text(1, x, "left,").text(2, x, "est")
    return flowing(g, 3, (pages.battery(look.d)[0] or 0) / 100, t, -1)     # the charge: hours have no full scale


def power_trend(look, t=0.0):
    v, now = trace(look, "volts"), pages.battery(look.d)[1]
    if v is None or now is None:
        return None
    have = [x for x in v if x is not None]
    g = cells_of([pair("BATTERY, 20 hours", ""), "", "", pair(f"{min(have):.2f}-{max(have):.2f}V", f"now {now:.2f}")])
    return spark(g, 1, v, 2, t)


# --- Time ---------------------------------------------------------------------------

def time_clock(look, t=0.0):
    n, g = look.d["local"], Grid()
    b = look.digits(hhmm(n), t)
    if n.tm_sec % 2:                                        # the colon breathes
        for row in b:
            row[8] = 0
    blocks(g, 0, 0, b)
    g.text(0, 18, f"{n.tm_sec:02d}")
    return g.text(3, 0, pair(pages.today(look.d), look.d["zone"] if len(look.d["zone"]) <= 5 else ""))


def time_tall(look, t=0.0):
    n, g = look.d["local"], Grid()
    b = look.digits(hhmm(n), t, FONT7)
    if n.tm_sec % 2:
        for row in b:
            row[8] = 0
    blocks(g, 0, 0, b)
    for i in range(4):                                      # a minute fills the edge
        g.put(3 - i, 19, column(n.tm_sec / 15 - i) if n.tm_sec / 15 > i else " ")
    return g


def time_sun(look, t=0.0):
    sun = look.d.get("sun") or {}
    rise, sets, now = sun.get("sunrise"), sun.get("sunset"), look.d["now"]
    if rise is None or sets is None or sets <= rise:
        return None
    g = Grid()
    for c in range(COLS):
        g.put(2 - round(2 * math.sin(math.pi * c / 19)), c, ".")
    part = (now - rise) / (sets - rise)
    at = lambda x: hhmm(time.localtime(x))  # noqa: E731
    if 0 <= part <= 1:
        c = round(look.rise(part, t, 2.0) * 19)
        g.put(2 - round(2 * math.sin(math.pi * c / 19)), c, "O" if int(t * 2) % 2 else "*")
        word = "Sun is up"
    else:
        word = "Sun is down"
    return g.centre(2, word).text(3, 0, pair(f"▲{at(rise)}", f"▼{at(sets)}"))


# --- Climate ----------------------------------------------------------------------------

def climate_warmth(look, t=0.0):
    c = pages.esp32.current_climate(look.d["esp"]) or {}
    temp = get(c, "temp_c", kind=float)
    if temp is None:
        return None
    unit, g = look.d["temp_unit"], Grid()
    part = max(0.04, min(1.0, (look.rise(temp, t) + 10) / 55))            # -10 to 45 degrees C
    for r in range(4):
        g.put(3 - r, 1, column(min(1.0, part * 4 - r))).text(r, 0, "|").text(r, 2, "|")
    text = f"{pages.piratebox_temp_unit.convert_c(temp, unit):.0f}"
    blocks(g, 0, 4, look.digits(text, t))
    x = 5 + wide(text)
    g.text(0, x, f"°{unit}")
    if x <= 14:
        g.text(1, x, "in the").text(2, x, "case")
    hum, hpa = get(c, "humidity_pct", kind=float), get(c, "pressure_hpa", kind=float)
    return g.text(3, 4, pair("" if hum is None else f"{hum:.0f}% hum", "" if hpa is None else f"{hpa:.0f} hPa", 16))


def climate_pressure(look, t=0.0):
    v = trace(look, "pressure")
    now = get(pages.esp32.current_climate(look.d["esp"]) or {}, "pressure_hpa", kind=float)
    if v is None or now is None:
        return None
    first = next(x for x in v if x is not None)
    move = now - first
    word = "steady" if abs(move) < 1 else "rising" if move > 0 else "falling"
    return spark(cells_of([pair("PRESSURE", f"{now:.0f} hPa"), "", "", pair(f"20h {move:+.1f}", word)]), 1, v, 2, t)


def climate_light(look, t=0.0):
    b = get(look.d["esp"], "sensors", "bh1750", kind=dict) or {}
    lux = get(b, "value", kind=float) if b.get("ok") is True and look.d["esp"].get("connected") and not look.d["esp"].get("stale") else None
    if lux is None or not 0 <= lux < 99999:
        return None
    g = Grid()
    blocks(g, 0, 0, look.digits(f"{lux:.0f}", t))
    g.text(0 if wide(f"{lux:.0f}") <= 16 else 3, 17, "lux")
    n = round(math.log10(1 + look.rise(lux, t)) / 5 * 16)                   # each step brighter by the same factor
    for i in range(n):
        g.put(3, i, "*" if (i + int(t * 6)) % 4 else "+")
    return g


def probes_bars(look, t=0.0):
    rows = []
    for screen in pages.page_probes(look.d):
        rows += [r for r in screen[1:] if r]
    out = []
    for r in rows[:8]:
        name, _, value = r.rpartition(" ")
        try:
            v = float(value.split("°")[0])
        except ValueError:
            out.append(pair(name[:13], "--"))
            continue
        c = (v - 32) / 1.8 if value.endswith("F") else v
        out.append(pair(name.strip()[:11].ljust(11) + bar(look.rise(max(0.0, min(1.0, (c + 10) / 70)), t), 4), f"{v:.0f}°"))
    if not out:
        return None
    n = (len(out) + 3) // 4
    at = int(t // 5) % n
    return cells_of(out[at * 4:at * 4 + 4])


# --- Navigation ----------------------------------------------------------------------------

def _fix(look):
    g = pages.esp32.current_gnss(look.d["esp"])
    return g if g is not None and g.get("ok") is True else None


TAPE = "".join(("N ", "NE", "E ", "SE", "S ", "SW", "W ", "NW")[i // 6] if i % 6 == 0 else "" if i % 6 == 1 else "." if i % 2 == 0 else " " for i in range(48))


def nav_speed(look, t=0.0):
    f, d = look.d["fix"], look.d
    speed, course = get(f, "speed_ms", kind=float), get(f, "course_deg", kind=float)
    fix = _fix(look)
    if not d["motion"] or fix is None or fix.get("state") != "fix" or speed is None or speed < pages.MOVING_MS:
        return None
    _, (unit, per), _ = pages.piratebox_trip.UNITS[d["travel"]]
    g = Grid()
    text = f"{speed * per:.0f}"
    blocks(g, 0, 0, look.digits(text, t))
    g.text(0, 12, unit)
    if course is not None:
        g.text(1, 12, f"{course % 360:03.0f}° {pages.heading(course)}")
        at = round(course / 7.5)
        tape = "".join(TAPE[(at - 10 + i) % 48] for i in range(COLS))
        g.text(3, 0, tape)
        g.text(2, 12, f"{get(fix, 'used', kind=float) or 0:.0f} sats")
        if tape[8] in ". " and tape[12] in ". ":
            g.text(3, 8, "[").text(3, 12, "]")
    return g


def nav_tape(look, t=0.0):
    """The compass tape, dot by dot: it swings to the course and follows it."""
    f, fix = look.d["fix"], _fix(look)
    speed, course = get(f, "speed_ms", kind=float), get(f, "course_deg", kind=float)
    if look.level != "max" or not look.d["motion"] or fix is None or fix.get("state") != "fix" or None in (speed, course) or speed < pages.MOVING_MS:
        return None
    goal = course % 360
    was = look.texts.get("course", (goal + 70) % 360)
    goal_way = (goal - was + 180) % 360 - 180
    was = look.texts["course"] = (was + goal_way * (0.25 if t else 0)) % 360
    off = was / 7.5 * 6 - 4 * 6 + 3
    g = Grid()
    for c in range(8):
        dots = [0] * 8
        for x in range(5):
            at = round(off) + c * 6 + x
            ch, col = TAPE[at // 6 % 48], at % 6
            if col < 5:
                for y, row in enumerate(rom(ord(ch))):
                    dots[y] |= (row >> (4 - col) & 1) << (4 - x)
        g.put(1, 6 + c, tuple(dots))
    g.text(0, 9, "vv").text(1, 4, "<").text(1, 15, ">")
    _, (unit, per), _ = pages.piratebox_trip.UNITS[look.d["travel"]]
    return g.centre(2, f"{course % 360:03.0f} deg  {pages.heading(course)}").centre(3, f"{speed * per:.0f} {unit}")


def nav_sats(look, t=0.0):
    fix = _fix(look)
    if fix is None:
        return None
    used, seen = int(get(fix, "used", kind=float) or 0), int(get(fix, "in_view", kind=float) or 0)
    g = Grid()
    if fix.get("state") != "fix":
        at = int(t * 12) % 24
        for c in range(COLS):
            back = at - c
            g.put(1, c, "|" if back == 0 else ":" if back == 1 else "." if 1 < back < 5 else " ")
        return g.centre(0, "SEARCHING THE SKY").centre(2, f"{seen} satellites seen").centre(3, "no fix yet")
    if not seen:
        return None
    g.text(0, 0, pair("SATELLITES", "FIX"))
    for i in range(min(40, seen, int(t * 25) + 1)):           # a tally, not a map of the sky
        lit = "*" if i < used else "."
        g.put(1 + i // COLS, i % COLS, "+" if lit == "*" and (int(t * 5) + i * 7) % 23 == 0 else lit)
    return g.text(3, 0, pair(f"*{used} in use", f".{max(0, seen - used)} more"))


# --- Voyage and trip ----------------------------------------------------------------------------

def _log(kind):
    def picture(look, t=0.0):
        d = look.d
        m = d["trips"].get(kind)
        if not isinstance(m, dict) or (kind == "voyage" and not pages.page_voyage(d)):
            return None
        metres = get(m, "dist", kind=float) or 0.0
        value, unit = re.match(r"([\d.]+)(.*)", pages.piratebox_trip.distance_text(metres, d["travel"])).groups()
        if wide(value) > 15:
            value = value.split(".")[0]
        g = Grid()
        if wide(value) <= COLS - 4:
            blocks(g, 0, 0, look.digits(value, t))
            g.text(0, 16, unit).text(1, 16, "TRIP" if kind == "trip" else "VOY.").text(2, 16, "stop" if m.get("paused") or not d["moving"] else "sail")
        else:
            g.centre(0, kind.upper()).centre(1, f"{value} {unit}")
        going = d["moving"] and not m.get("paused")
        sea(g, t * 0.7 if going else 0.0)
        x = int(t * 2.5) % 22 - 1 if going else 9
        return g.stamp(2, x, BOAT) if x < wide(value) and wide(value) > 15 else g.stamp(3, x, BOAT)
    return picture


def height_profile(look, t=0.0):
    d = look.d
    alt = get(d["fix"], "alt_m", kind=float)
    v = (d.get("alts") or []) + ([] if alt is None else [alt])
    if not d["motion"] or alt is None or len(v) < 8 or max(v) - min(v) < 8:
        return None
    _, _, (unit, per) = pages.piratebox_trip.UNITS[d["travel"]]
    n = max(1, math.ceil(len(v) / COLS))
    few = [sum(v[i:i + n]) / len(v[i:i + n]) for i in range(0, len(v), n)]
    return spark(cells_of([pair("HEIGHT", f"now {alt * per:.0f}{unit}"), "", "", pair(f"▼{min(v) * per:.0f}", f"▲{max(v) * per:.0f}{unit}") if len(set(few)) < 5
                           else pair(f"low {min(v) * per:.0f}", f"high {max(v) * per:.0f}")]), 1, few, 2, t)


# --- Radio --------------------------------------------------------------------------------------

def _mesh(look):
    d = look.d
    r, c = get(d["prog"], "mesh_radio", kind=dict) or {}, get(d["prog"], "mesh_counts", kind=dict) or {}
    at = get(d["prog"], "mesh_counts_at", kind=float)
    return (None, None) if at is None or abs(d["now"] - at) > pages.STATUS_STALE_S else (r, c)


def mesh_waves(look, t=0.0):
    """The last hour's packets again, sixty times as fast: one ring each."""
    r, c = _mesh(look)
    heard, packets = get(c, "heard_1h", kind=float), get(r, "packets_1h", kind=float)
    if heard is None or r.get("state") != "connected":
        return None
    g = Grid()
    text = f"{heard:.0f}"
    blocks(g, 0, 0, look.digits(text, t))
    x = wide(f"{heard:.0f}") + 1
    g.text(0, x, "heard").text(1, x, "in 1h")
    mast = 17
    g.text(2, mast, "|").text(1, mast, "|").text(0, mast, "Y")
    if packets:
        every = max(0.35, 60.0 / packets)
        for k in range(3):
            age = t % every + k * every
            if age < 1.0 and t >= k * every:
                i = int(age * 3)
                g.text(i if i < 3 else 2, mast - 1 - i, "(").text(i if i < 3 else 2, min(19, mast + 1 + i), ")")
    return g.text(3, 0, "1h in 1min" if packets else "quiet").right(3, f"{packets or 0:.0f} pkt")


def mesh_hours(look, t=0.0):
    _, c = _mesh(look)
    hours = [h for h in get(c, "hours", kind=list) or [] if isinstance(h, list) and len(h) >= 2 and isinstance(h[1], (int, float))]
    if len(hours) < 6:
        return None
    last = int(look.d["now"] // 3600)
    by = {int(h[0] // 3600): h[1] for h in hours}
    v = [by.get(last - i) for i in range(COLS, 0, -1)]
    if sum(x is not None for x in v) < 4:
        return None
    have = [x for x in v if x is not None]
    return spark(cells_of([pair("MESH", "packets an hour"), "", "", pair("20 hours", f"most {max(have):.0f}")]), 1, v, 2, t)


def network_flow(look, t=0.0):
    d = look.d
    up = get(d["field"], "uplink", "state", kind=str)
    ap = get(d["status"], "ap_health", "state", kind=str)
    if d["status"] is None:
        return None
    n, g = pages.visitors(d), Grid()
    g.text(0, 0, "SHORE    SHIP   CREW").text(1, 9, "⚓")
    for i in range(6):
        if up == "internet":
            g.put(1, 2 + i, ">" if (i - int(t * 6)) % 4 == 0 else "-")
        else:
            g.put(1, 2 + i, "x" if i in (2, 3) else " ")
        if ap == "ok":
            g.put(1, 11 + i, ")" if (i - int(t * 5)) % 3 == 0 else " ")
    g.text(2, 0, pages.pick({"internet": "online", "captive": "login?"}, up, "no link")).text(2, 9, {"ok": "up", "down": "DOWN"}.get(ap, "--"))
    g.right(2, "--" if n is None else f"{n:.0f}")
    if n:
        for i in range(min(3, int(n))):
            g.put(1, 19 - i, "o" if (int(t * 3) + i) % 4 else "O")
    return g.centre(3, clean(d["ssid"] or "")[:COLS])


# --- The ship herself -----------------------------------------------------------------------------

def health_sweep(look, t=0.0):
    s, d = look.d["sys"], look.d
    cpu, mem, disk = get(s, "cpu_c", kind=float), get(s, "mem_used", kind=float), get(s, "disk_free", kind=float)
    if None in (cpu, mem, disk):
        return None
    k = lambda i: max(0.0, min(1.0, t * 1.6 - i * 0.6))  # noqa: E731 - one gauge after the other
    g = cells_of([pair("CPU  " + bar((cpu - 20) / 65 * k(0), 9), pages.degrees(cpu, d["temp_unit"], 0)), pair("RAM  " + bar(mem * k(1), 9), f"{mem * 100:.0f}%"),
                  pair("DISK " + bar((1 - disk) * k(2), 9), f"{100 - disk * 100:.0f}%")])
    if t < 1.8:
        return g.text(3, 0, ("checking" + "." * (int(t * 5) % 4)))
    word = pages.condition(d)
    return g.centre(3, f"* {word.upper()} *" if word == "All's well" else word)


def captain_rank(look, t=0.0):
    xp = get(look.d["prog"], "xp", kind=dict)
    level, part, total = (get(xp, k, kind=float) for k in ("level", "progress_fraction", "total"))
    if level is None or part is None:
        return None
    g = Grid()
    text = f"{level:.0f}"
    blocks(g, 0, 0, bitmap(text))
    x = 1 + wide(text)
    g.text(0, x, "LEVEL")
    g.text(2, x, f"{pages.count(total)} XP"[:COLS - x])
    title = clean(get(look.d["prog"], "title", kind=str) or "")
    if title and t % 7 > 4.5:
        return g.centre(3, title)
    g.text(3, 0, bar(part * min(1.0, 0.1 + t / 1.6), 15)).right(3, f"{part * 100:.0f}%")
    n = int(part * 15)
    at = int(t * 8) % 24
    if t > 1.6 and at < n:
        g.put(3, at, "*")
    return g


def weather_sky(look, t=0.0):
    d, w = look.d, look.d["weather"]
    items, _ = pages.active_alerts(d)
    obs = get(w, "observation", kind=dict) or {}
    at, temp, text = get(obs, "at", kind=float), get(obs, "temp_c", kind=float), get(obs, "text", kind=str) or ""
    if items or temp is None or at is None or d["now"] - at > pages.WEATHER_OLD_S:
        return None
    g, low = Grid(), text.lower()
    n = f"{pages.piratebox_temp_unit.convert_c(temp, d['temp_unit']):.0f}"
    blocks(g, 0, 0, look.digits(n, t))
    g.text(0, wide(n), f"°{d['temp_unit']}")
    sun = d.get("sun") or {}
    dark = sun.get("sunrise") is not None and not sun["sunrise"] <= d["now"] < sun["sunset"]
    if any(k in low for k in ("cloud", "overcast", "rain", "drizzle", "shower", "snow", "storm", "fog", "mist")):
        g.stamp(0, 15 + (int(t) % 8 in (3, 4)), CLOUD)
        fall = "*" if "snow" in low else "'" if any(k in low for k in ("rain", "drizzle", "shower", "storm")) else ""
        for i in range(4 if fall else 0):
            g.put(1 + (int(t * 4) + i * 3) % 2, 15 + i, fall)
    elif any(k in low for k in ("clear", "fair", "sunny")):
        disc = (lambda x, y: math.hypot(x - 5.5, y - 8) <= 5.4 and not math.hypot(x - 8, y - 6.5) < 4.6) if dark else (lambda x, y: math.hypot(x - 5.5, y - 8) <= 5.4)
        g.stamp(0, 16, paint(2, 2, disc))
        if not dark:
            g.put(0 if int(t * 2) % 2 else 1, 15, "-").put(1 if int(t * 2) % 2 else 0, 18, "-")
    return g.text(3, 0, pages.fits(text, text.split(" and ")[0]))


def overview_bridge(look, t=0.0):
    d, g = look.d, Grid()
    pct, _, _ = pages.battery(d)
    n = pages.visitors(d)
    name = clean(get(d["prog"], "device", "name", kind=str) or "PirateBox")[:COLS]
    g.centre(0, name)
    g.text(1, 0, pair(hhmm(d["local"]), pages.fits(*[" ".join(x for x in parts if x) for parts in (
        ("" if n is None or int(t // 3) % 2 == 0 else f"{n:.0f} aboard",), ("" if pct is None else f"est {pct:.0f}%",)) if any(parts)] or [""], width=14)))
    sea(g, t * 0.4)
    x = int(t * 1.5) % 24 - 2
    return g.stamp(2, x, BOAT)


# --- What only Flair needs to know -------------------------------------------------------------------

HISTORY = "/var/lib/piratebox-history/"
_cache = {}


def sun_times(lat, lon, now):
    """Today's sunrise and sunset (NOAA's short formulas, good to a minute or
    two), or {} where the sun does not rise or set."""
    noon = time.mktime((*time.localtime(now)[:3], 12, 0, 0, 0, 0, -1))
    g = 2 * math.pi / 365 * (time.gmtime(noon).tm_yday - 1 + (time.gmtime(noon).tm_hour - 12) / 24)
    eq = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dec = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
           - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    la = math.radians(lat)
    x = math.cos(math.radians(90.833)) / (math.cos(la) * math.cos(dec)) - math.tan(la) * math.tan(dec)
    if not -1 <= x <= 1:
        return {}
    half = math.degrees(math.acos(x)) * 4
    top = round((noon - (720 - 4 * lon - eq) * 60) / 86400) * 86400 + (720 - 4 * lon - eq) * 60      # true noon nearest to ours
    return {"sunrise": top - half * 60, "sunset": top + half * 60}


def hourly(name, now, hours=20):
    """One recorded reading per hour, the newest last; None where there was none."""
    h = pages._json(f"{HISTORY}{name}.json") or {}
    by = {}
    for x in get(h, "hourly", kind=list) or []:
        if isinstance(x, dict) and get(x, "t", kind=float) is not None and get(x, "avg", kind=float) is not None:
            by[int(x["t"] // 3600)] = x["avg"]
    late = {}
    for x in get(h, "raw", kind=list) or []:
        if isinstance(x, dict) and get(x, "t", kind=float) is not None and get(x, "v", kind=float) is not None:
            late.setdefault(int(x["t"] // 3600), []).append(x["v"])
    by |= {k: sum(v) / len(v) for k, v in late.items()}
    return [by.get(int(now // 3600) - i) for i in reversed(range(hours))]


def extras(d):
    """Sun and recorded history for the pictures. The place (the one the operator
    chose for the weather) is used here and goes no further."""
    now = d["now"]
    if now - _cache.get("at", -1e9) > 120 or now < _cache["at"]:
        lat, lon = get(d["field"], "location", "lat", kind=float), get(d["field"], "location", "lon", kind=float)
        ok = lat is not None and lon is not None and abs(lat) <= 89 and abs(lon) <= 180
        _cache.update(at=now, sun=sun_times(lat, lon, now) if ok else {}, trace={"volts": hourly("ups_battery_voltage", now), "pressure": hourly("bme280_pressure", now)})
    return {"sun": _cache["sun"], "trace": _cache["trace"]}


GAUGES = {
    "overview": (overview_bridge,), "time": (time_clock, time_sun, time_tall), "power": (power_charge, power_left, power_trend),
    "environment": (climate_warmth, climate_pressure, climate_light), "probes": (probes_bars,), "navigation": (nav_speed, nav_sats, nav_tape),
    "voyage": (_log("voyage"), height_profile), "trip": (_log("trip"), height_profile), "mesh": (mesh_waves, mesh_hours), "network": (network_flow,),
    "health": (health_sweep,), "captain": (captain_rank,), "weather": (weather_sky,),
}

#!/usr/bin/env python3
"""The OLED's information pages with pictures (docs/OLED-FLAIR.md, section 5).

Every page here shows every figure of its plain counterpart in
piratebox_oled_daemon.py / piratebox_glance.py, formatted by the same functions,
from the first picture on: nothing counts up, nothing is covered. What moves
stands beside the figures. No filled title bars: the same dots would glow all day.

A page is draw(c, t, v); v is what the daemon gathered (page_facts) and, for the
cards, piratebox_oled_flair.Senses. None means "not known" and is said so.
"""
import math
import time

import piratebox_oled_art as art
from piratebox_glance import _classify_ambient_light_label, _compass8, _fmt_lux, _fmt_pct, _fmt_temp
from piratebox_oled_art import OFF, ON, W, sea, ship, wobble


def head(c, title, t):
    """Title and a thin line with a spark running along it: the sign of life."""
    c.text(0, -1, title, 9)
    c.line([(0, 10), (W, 10)])
    x = (t * 30) % 150 - 10
    c.box(x, 9, 7, 3, ON, ON)


def big(c, x, y, words, sizes=(30, 26, 22, 18, 14, 11), room=74, anchor="ma"):
    return c.fit(x, y, words, sizes, room, anchor, bold=False)


def bar(c, x, y, w, h, part, t):
    c.box(x, y, w, h, None, ON, 2)
    n = (w - 4) * max(0.0, min(1.0, part or 0))
    if n >= 1:
        c.box(x + 2, y + 2, n, h - 4, ON, ON)
        k = (t * 24) % (w + 20)
        if k < n - 2:
            c.line([(x + 2 + k, y + 2), (x + 2 + k, y + h - 3)], 1, OFF)


def person(c, x, y, s=1.0):
    c.disc(x, y - 8 * s, 3 * s).d.pieslice((x - 6 * s, y - 4 * s, x + 6 * s, y + 8 * s), 180, 360, fill=ON)


# --- The serious pages ------------------------------------------------------------------------------

def status(c, t, v):
    head(c, "PIRATEBOX", t)
    c.text(0, 11, "Mode: " + ("EMERGENCY" if v["mode"] == "emergency" else "NORMAL"), 11)
    c.text(0, 23, v["ssid"][:12], 11)
    n = v["clients"]
    words = "Clients: " + ("unknown" if n is None else str(n))
    if v["pulse"]:
        c.box(-1, 36, c.width(words, 11) + 4, 13, ON, ON, 2)
    c.text(0, 35, words, 11, on=OFF if v["pulse"] else ON)
    if n is None or n < 100:
        ship(c, 108, 50, t, 0.62, wobble(t, 3, 5))
        for x in range(82, 128, 2):
            c.dot(x, 51 + 1.5 * math.sin((x + t * 9) / 4))
    for i in range(min(n or 0, 8)):
        person(c, 6 + i * 11, 59 - abs(wobble(t, 2, 1.5, i / 5)), 0.6)


def time_page(c, t, v):
    now, utc = v["local"], v["utc"]
    x, y, r = 20, 24, 19
    c.ring(x, y, r)
    for i in range(12):
        a = i * math.pi / 6
        c.line([(x + (r - 3) * math.sin(a), y - (r - 3) * math.cos(a)), (x + (r - 1) * math.sin(a), y - (r - 1) * math.cos(a))])
    for turn, n, w in (((now.tm_hour % 12 + now.tm_min / 60) / 12, 10, 3), ((now.tm_min + now.tm_sec / 60) / 60, 16, 2), (now.tm_sec / 60, 18, 1)):
        a = turn * 2 * math.pi
        c.line([(x, y), (x + n * math.sin(a), y - n * math.cos(a))], w)
    c.text(45, 0, f"{(now.tm_hour - 1) % 12 + 1:02d}:{now.tm_min:02d}:{now.tm_sec:02d} {'AM' if now.tm_hour < 12 else 'PM'}", 11)
    c.text(45, 15, f"{now.tm_year}-{now.tm_mon:02d}-{now.tm_mday:02d}", 11)
    c.text(45, 30, f"UTC {utc.tm_hour:02d}:{utc.tm_min:02d}:{utc.tm_sec:02d}", 11)
    c.text(1, 52, v["clock_source"], 9)


def network(c, t, v):
    head(c, "NETWORK", t)
    c.text(0, 12, f"SSID: {v['ssid']}"[:17], 11)
    c.text(0, 25, f"IP:   {v['ip']}", 11)
    x, y = 116, 34
    c.line([(x - 5, 37), (x, 20), (x + 5, 37)]).line([(x - 3, 31), (x + 3, 31)]).disc(x, 18, 1.5)
    k = int(t * 2) % 4
    for i in range(k):
        c.arc(x, 18, 4 + i * 3, -50, 50).arc(x, 18, 4 + i * 3, 130, 230)
    if v["services"] is None:
        c.text(0, 43, "Services: unknown", 11)
        return
    for i, (name, ok) in enumerate(list(v["services"].items())[:4]):
        sx = 1 + i * 32
        (c.disc(sx + 12, 45, 3) if ok is True else c.ring(sx + 12, 45, 3))
        if ok is True and int(t * 3) % 8 == i:
            c.ring(sx + 12, 45, 5)
        elif ok is not True:
            c.line([(sx + 8, 41), (sx + 16, 49)], 2)
        c.text(sx + 12, 52, name[:4], 9, "ma")


def health(c, t, v):
    c.text(0, -1, "HEALTH", 9)
    pts = []
    for x in range(40, 129):
        k = ((x - 40) / 44 - t * 0.6) % 1
        pts.append((x, 6 - (5 if 0.45 < k < 0.49 else -4 if 0.49 <= k < 0.54 else 1.5 if 0.3 < k < 0.37 else 0)))
    c.line(pts)
    c.text(0, 12, f"Uptime: {v['uptime']}", 11)
    c.text(0, 25, "Storage:", 11)
    bar(c, 60, 27, 67, 9, v["disk_used"], t)
    c.fit(0, 38, f"CPU: {v['cpu_text']} Emerg: {v['emergency']}", (11, 9), 127, "la")
    if v["warning"]:
        c.box(0, 51, W, 13, None, ON).text(3, 52, f"! {v['warning']}", 9)
    elif v["ups_line"]:
        c.text(3, 53, v["ups_line"], 9)


SERIOUS = {"status": status, "time": time_page, "network": network, "health": health}


# --- One big figure ---------------------------------------------------------------------------------

def dial(c, x, y, r, part, t):
    c.arc(x, y, r, 150, 390, 2)
    for i in range(9):
        a = math.radians(150 + i * 30)
        c.line([(x + (r - 5) * math.cos(a), y + (r - 5) * math.sin(a)), (x + (r - 2) * math.cos(a), y + (r - 2) * math.sin(a))])
    if part is not None:
        a = math.radians(150 + 240 * max(0, min(1, part)) + wobble(t, 0.7, 1.2))
        c.line([(x, y), (x + (r - 6) * math.cos(a), y + (r - 6) * math.sin(a))], 2)
    c.disc(x, y, 3)


def cpu(c, t, v):
    p = v["cpu_percent"]
    dial(c, 27, 34, 25, None if p is None else p / 100, t)
    c.text(27, 50, "CPU", 11, "ma")
    big(c, 92, 2, _fmt_pct(p), (26, 22), 72)
    big(c, 92, 34, _fmt_temp(v["cpu_temp_c"], v["temp_unit"]), (26, 22), 72)


def ram(c, t, v):
    p = v["ram_percent"]
    for i in range(4):
        y = 6 + i * 14
        for x in (2, 46):
            c.line([(x, y + 4), (x + 5, y + 4)], 2)
        c.box(8, y, 37, 11, None, ON, 1)
    n = 0 if p is None else round(16 * p / 100)
    for i in range(16):
        x, y = 10 + (i % 4) * 9, 50 - (i // 4) * 14
        if i < n:
            c.box(x, y, 6, 7, ON if (i + int(t * 4)) % 16 else None, ON)
    c.text(92, 1, "RAM", 14, "ma")
    big(c, 92, 22, _fmt_pct(p), room=72)


def disk(c, t, v):
    p = v["disk_percent"]
    x, w, top, low = 26, 20, 12, 54
    y = low - (low - top) * (p or 0) / 100
    c.shade(2, lambda m: m.box(x - w, y, 2 * w, low - y, ON, ON).disc(x, low, w, ON, 6), True)
    c.disc(x, y, w, OFF, 6).ring(x, y, w, ry=6).line([(x - w, top), (x - w, low)]).line([(x + w, top), (x + w, low)]).arc(x, low, w, 0, 180, ry=6).ring(x, top, w, ry=6)
    a = t * 2
    c.dot(x + 0.7 * w * math.cos(a), y + 4 * math.sin(a))
    c.text(92, 1, "DISK", 14, "ma")
    big(c, 92, 22, _fmt_pct(p), room=72)


def clients(c, t, v):
    n = v["clients"]
    c.text(64, -1, "CLIENTS", 14, "ma")
    many = min(n or 0, 4)
    big(c, 92 if many else 64, 20, "--" if n is None else str(n), room=60)
    for i in range(many):
        person(c, 14 + i * 14, 48 - 4 * (i % 2) - abs(wobble(t, 1.6, 4, i / 4)), 1.1)
    sea(c, t, 59, 1.5, flecks=False)


def uptime(c, t, v):
    c.text(64, -1, "UPTIME", 14, "ma")
    big(c, 64, 18, v["uptime_str"] or "--", (26, 22, 18), 124)
    x = (t * 14) % 170 - 20
    ship(c, x, 59, t, 0.45, wobble(t, 2.5, 5))
    sea(c, t, 60, 1.2, flecks=False)


def clock(c, t, v):
    words = v["time_str"] or "--:--"
    c.fit(64, -2, words, (40, 36), 126)
    sun = v.get("sun") or {}
    now = v["now"]
    up, down = sun.get("sunrise"), sun.get("sunset")
    if up and down and up <= now <= down:
        k = (now - up) / (down - up)
        art.sun(c, 8 + 112 * k, 57 - 8 * math.sin(k * math.pi), 3, t)
    elif up and down and v.get("moon") is not None:
        k = ((now - down) % 86400) / (86400 - (down - up))
        art.moon(c, 8 + 112 * min(1, k), 57 - 7 * math.sin(min(1, k) * math.pi), 5, v["moon"])
    sea(c, t, 60, 1.2, flecks=False)


def power_warning(c, t, v):
    c.poly([(26, 6), (10, 36), (24, 36), (16, 60), (44, 26), (29, 26), (38, 6)], ON if int(t * 2) % 2 else OFF, ON)
    c.text(90, 1, "POWER", 18, "ma")
    c.text(89, 28, "LOW", 26, "ma", bold=True)


def ambient(c, t, v):
    lux = v["ambient_lux"]
    k = 0 if lux is None else max(0.0, min(1.0, math.log10(max(1, lux)) / 4))
    c.ring(26, 32, 9, 2) if k < 0.4 else c.disc(26, 32, 9)
    n = round(12 * k)
    for i in range(12):
        a = i * math.pi / 6 - math.pi / 2
        r = 22 + wobble(t, 2, 1.5, i / 6)
        if i < n:
            c.line([(26 + 13 * math.cos(a), 32 + 13 * math.sin(a)), (26 + r * math.cos(a), 32 + r * math.sin(a))], 2)
        else:
            c.dot(26 + 13 * math.cos(a), 32 + 13 * math.sin(a))
    c.text(90, 1, "AMBIENT", 11, "ma")
    big(c, 90, 16, _fmt_lux(lux), (18, 16, 14, 12), 72)
    big(c, 90, 40, "--" if lux is None else _classify_ambient_light_label(lux), (20, 16, 14), 72)


def thermometer(c, x, celsius, t, low=-10, high=45):
    c.box(x - 4, 3, 9, 46, OFF, ON, 4).disc(x, 53, 8, OFF).ring(x, 53, 8).disc(x, 53, 5)
    k = 0 if celsius is None else max(0.02, min(1, (celsius - low) / (high - low)))
    c.box(x - 1, 49 - 43 * k, 3, 43 * k + 4, ON, ON)
    for i in range(6):
        c.line([(x + 7, 8 + i * 7), (x + 10, 8 + i * 7)])
    if celsius is not None:
        c.dot(x, 47 - (t * 10) % max(1, 43 * k), OFF)


def climate(c, t, v):
    thermometer(c, 12, v["climate_temp_c"], t)
    c.text(82, -1, "IN CASE", 11, "ma")
    big(c, 60, 13, _fmt_temp(v["climate_temp_c"], v["temp_unit"]), (20, 18), 56)
    y = 24 + wobble(t, 2, 1)
    c.poly([(89, y - 8), (93, y), (85, y)], ON).disc(89, y + 1, 4)
    big(c, 109, 13, _fmt_pct(v["climate_humidity_pct"]), (18, 16), 34)
    p = v["climate_pressure_hpa"]
    big(c, 80, 40, "--" if p is None else f"{round(p)}hPa", (20, 18), 92)


def gnss(c, t, v):
    state, us = v["gnss_state"], v["temp_unit"] == "F"
    speed, course, alt = v["gnss_speed_ms"], v["gnss_course_deg"], v["gnss_alt_m"]
    x, y = 27, 33
    c.text(27, -1, "GPS", 9, "ma")
    if state == "fix" and speed is not None and speed >= 1.0:
        c.ring(x, y, 22)
        for i, w in enumerate("NESW"):
            a = math.radians(i * 90 - (course or 0))
            c.text(x + 15 * math.sin(a), y - 15 * math.cos(a) - 5, w, 9, "ma") if course is not None else None
        c.poly([(x, y - 9), (x + 5, y + 7), (x, y + 3), (x - 5, y + 7)], ON)
        big(c, 90, 2, f"{round(speed * (2.23694 if us else 3.6))}{'mph' if us else 'km/h'}", (22, 18, 16), 74)
        c.text(90, 26, _compass8(course) if course is not None else "MOVING", 16, "ma")
        if alt is not None:
            big(c, 90, 46, f"{round(alt * 3.28084) if us else round(alt)}{'ft' if us else 'm'}", (16, 14), 74)
        return
    c.ring(x, y + 8, 12)
    c.arc(x, y + 8, 12, 0, 360, ry=4).line([(x, y - 4), (x, y + 20)])
    n = (v["gnss_used"] if state == "fix" else v["gnss_in_view"] if state == "acquiring" else 0) or 0
    for i in range(min(int(n), 8)):
        a = t * 0.35 + i * 2 * math.pi / min(int(n), 8)
        sx, sy = x + 22 * math.cos(a), y + 8 + 13 * math.sin(a)
        c.box(sx - 1, sy - 1, 3, 3, ON).line([(sx - 3, sy), (sx + 3, sy)])
    if state == "fix":
        top, low = "3D FIX" if v["gnss_dim"] == 3 else "2D FIX", f"{v['gnss_used'] or 0} SATS"
    elif state == "stale":
        lost = v["gnss_lost_s"] or 0
        top, low = "FIX LOST", f"{lost}s AGO" if lost < 60 else f"{lost // 60}m AGO"
    elif state == "acquiring":
        top, low = "SEARCHING", f"{v['gnss_in_view'] or 0} SEEN"
    else:
        top, low = "--", "NO DATA"
    big(c, 92, 12, top, (20, 16, 14, 12), 70)
    big(c, 92, 38, low, (20, 16, 14, 12), 70)


def trip(c, t, v):
    tr = v["trip"]
    if not tr:
        c.text(64, 0, "TRIP", 14, "ma").text(64, 24, "NONE", 22, "ma")
        return
    c.text(2, -1, "VOYAGE" if tr["voyage"] else "TRIP", 11)
    big(c, 126, -2, "PAUSED" if tr["paused"] else f"{tr['time']} h", (14, 11), 80, "ra")
    big(c, 64, 13, tr["distance"], (24, 20, 18), 124)
    for x in range(0, W, 6):
        c.line([((x - t * (0 if tr["paused"] else 12)) % 132 - 3, 61), ((x - t * (0 if tr["paused"] else 12)) % 132, 61)])
    ship(c, 64, 58, t, 0.5, 0 if tr["paused"] else wobble(t, 2.2, 6))


def probe(c, t, v):
    thermometer(c, 14, v["probe_temp_c"], t)
    c.fit(82, 0, (v["probe_name"] or "PROBE").upper(), (14, 11, 9), 88)
    big(c, 82, 22, _fmt_temp(v["probe_temp_c"], v["temp_unit"]), (32, 28), 88)


def battery(c, t, v):
    alert, pct = v["ups_alert"], v["ups_percent"]
    c.text(64, -2, "ON BATT" if v["ups_on_battery"] else "BATTERY", 14, "ma")
    c.box(2, 20, 46, 28, None, ON, 3).box(48, 28, 5, 12, ON, ON)
    n = 0 if pct is None else 40 * pct / 100
    if n >= 1:
        c.shade(2, lambda m: m.box(5, 23, n, 22, ON, ON), True).line([(5 + n, 23), (5 + n, 44)], 2)
    if v.get("flow") == "charging":
        x = 5 + (t * 16) % 34
        c.line([(x, 27), (x + 6, 34), (x, 41)], 2)
    elif v["ups_on_battery"]:
        c.disc(5 + n - (t * 9) % max(4, n), 34, 1.5, OFF)
    big(c, 92, 18, {"critical": "CRIT", "low": "LOW"}.get(alert) or ("--" if pct is None else f"~{pct}%"), (26, 22), 72)


def battery_runtime(c, t, v):
    c.text(64, -2, "RUNTIME", 14, "ma")
    k = (t * 0.05) % 1
    c.line([(4, 18), (26, 18)], 2).line([(4, 60), (26, 60)], 2).line([(6, 19), (6, 26), (14, 39), (6, 52), (6, 59)]).line([(24, 19), (24, 26), (16, 39), (24, 52), (24, 59)])
    c.poly([(8, 22 + 12 * k), (22, 22 + 12 * k), (15, 38)], ON).poly([(7, 59), (23, 59), (15, 58 - 12 * k)], ON).dot(15, 40 + (t * 20) % 16)
    big(c, 80, 24, v["ups_runtime_short"] or "--", (28, 24, 20, 16), 92)


GLANCE = {"cpu": cpu, "ram": ram, "disk": disk, "clients": clients, "uptime": uptime, "time": clock, "power_warning": power_warning, "ambient": ambient, "climate": climate, "gnss": gnss,
          "trip": trip, "probe": probe, "battery": battery, "battery_runtime": battery_runtime}


# --- Cards: pages the plain display never had. Each needs its facts, or stays away. ----------------------

def rank(c, t, f):
    c.box(0, 0, W, 64, None, ON, 4)
    art.skull(c, 22, 16)
    c.text(22, 31, str(f["level"]), 24, "ma", bold=True)
    c.fit(84, 3, f["title"], (14, 12, 11, 9), 80)
    c.text(84, 21, f"{f['xp']} XP", 11, "ma")
    bar(c, 46, 35, 76, 9, f["to_next"], t)
    if f["xp_left"] is not None:
        c.text(84, 47, f"{f['xp_left']} to go", 9, "ma")


def orders(c, t, f):
    o = f["orders"][int(f["now"] // 60) % len(f["orders"])]
    c.poly([(3, 2), (124, 2), (124, 61), (3, 61)], OFF, ON)
    for y in (2, 61):
        c.disc(4, y, 3, OFF).ring(4, y, 3).disc(123, y, 3, OFF).ring(123, y, 3)
    c.fit(64, 4, o["name"], (11, 9), 112)
    words, row, rows = o["text"].split(), "", []
    for w in words:
        if c.width(f"{row} {w}".strip(), 9) > 112:
            rows.append(row)
            row = w
        else:
            row = f"{row} {w}".strip()
    for i, r in enumerate((rows + [row])[:2]):
        c.text(64, 18 + i * 11, r, 9, "ma")
    if o.get("target") and o.get("done") is not None:
        c.text(119, 47, f"{o['done']:,}/{o['target']:,}{o.get('unit') or ''}", 9, "ra")
        w = 110 - c.width(f"{o['done']:,}/{o['target']:,}{o.get('unit') or ''}", 9) - 4
        if w > 16:
            bar(c, 9, 48, w, 8, o["done"] / o["target"], t)


def _hm(at):
    s = time.localtime(at)
    return f"{s.tm_hour:02d}:{s.tm_min:02d}"


def sun_card(c, t, f):
    up, down, now = f["sunrise"], f["sunset"], f["now"]
    c.line([(0, 44), (W, 44)]).arc(64, 44, 46, 180, 360, ry=36)
    k = (now - up) / (down - up)
    if 0 <= k <= 1:
        a = math.pi * (1 - k)
        x, y = 64 + 46 * math.cos(a), 44 - 36 * math.sin(a)
        c.disc(x, y, 9, OFF)
        art.sun(c, x, y, 5, t)
        left = int(down - now) // 60
        c.text(64, 24, f"{left // 60}h{left % 60:02d} left", 9, "ma")
    else:
        if f["moon"] is not None:
            art.moon(c, 64, 28, 9, f["moon"])
        for x, y in ((40, 24), (88, 20), (78, 34), (48, 36)):
            c.star(x, y, int(t * 2 + x) % 3 == 0)
    c.text(2, 49, "Up " + _hm(up), 9).text(126, 49, "Down " + _hm(down), 9, "ra")


def moon_card(c, t, f):
    art.stars(c, t, 14, 60, 5, lambda x, y: x > 58 or math.hypot(x - 29, y - 31) < 27)
    art.moon(c, 29, 31, 23, f["moon"])
    lit = (1 - math.cos(2 * math.pi * f["moon"])) / 2
    words = f["moon_name"].split()
    for i, w in enumerate(words):
        c.fit(92, 8 + i * 15, w, (14, 12, 11), 68)
    c.text(92, 12 + len(words) * 15, f"{lit * 100:.0f}% lit", 11, "ma")


def weather_card(c, t, f):
    sky = f["sky"]
    if sky == "clear":
        (art.moon(c, 24, 22, 13, f["moon"] if f["moon"] is not None else 0.3) if f["night"] else art.sun(c, 24, 22, 9, t))
    else:
        art.cloud(c, 25 + wobble(t, 4, 3), 18, 1.1, sky == "storm")
        if sky in ("rain", "storm"):
            for i in range(6):
                y = 26 + (t * 26 + i * 7) % 18
                c.line([(10 + i * 6, y), (9 + i * 6, y + 3)])
            if sky == "storm" and int(t * 2) % 5 == 0:
                c.line([(26, 24), (21, 33), (28, 33), (22, 44)], 2)
        elif sky == "snow":
            for i in range(6):
                c.star(8 + i * 7 + wobble(t, 2, 1.5, i / 3), 26 + (t * 8 + i * 5) % 18, 0)
        elif sky == "fog":
            for i in range(3):
                c.line([(8 + wobble(t, 3, 3, i / 3), 30 + i * 5), (42 + wobble(t, 3, 3, i / 3), 30 + i * 5)])
    c.text(90, -1, "OUTSIDE", 9, "ma")
    big(c, 90, 10, _fmt_temp(f["temp"], f["unit"]), (30, 26), 74)
    c.fit(64, 47, f["sky_words"], (11, 9), 126)
    if f["weather_at"]:
        c.text(90, 39, "at " + _hm(f["weather_at"]), 9, "ma") if len(f["sky_words"]) < 24 else None


def mesh_card(c, t, f):
    c.text(0, -1, "MESH", 11)
    x, y = 20, 40
    c.line([(x, y - 10), (x, y + 20)], 2).line([(x - 7, y + 20), (x + 7, y + 20)], 2).disc(x, y - 11, 2)
    for i in range(3):
        r = (t * 12 + i * 9) % 27
        c.arc(x, y - 11, r, -45, 45).arc(x, y - 11, r, 135, 225) if r > 3 else None
    big(c, 86, 0, f"{f['mesh']:.0f}", (28, 24, 20), 80)
    c.text(86, 31, "packets / 1h", 9, "ma")
    if f["heard"] is not None:
        c.text(86, 46, f"{f['heard']:.0f} seen / 24h", 9, "ma")


CARDS = {
    "rank": ("Rank and XP", rank, lambda f: f["xp"] is not None and bool(f["title"])),
    "orders": ("Captain's Orders", orders, lambda f: bool(f["orders"])),
    "sun": ("Sun today", sun_card, lambda f: bool(f["sunrise"] and f["sunset"])),
    "moon": ("The moon tonight", moon_card, lambda f: f["moon"] is not None and (f["night"] or f["part"] == "evening")),
    "weather": ("Weather outside", weather_card, lambda f: f["temp"] is not None and bool(f["sky_words"])),
    "mesh": ("Mesh traffic", mesh_card, lambda f: bool(f["mesh"])),
}

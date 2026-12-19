#!/usr/bin/env python3
"""What the 20x4 LCD says (docs/LCD-20X4.md): reading PirateBox's existing
reports, and laying out the instrument pages.

Rules:
  - Nothing is measured here. Every figure comes from a file another PirateBox
    service already keeps (and /proc), and is shown only while it is current.
  - Missing is shown as "--" or "no data", or the page stays away. Estimates
    say "est".
  - No coordinates: they are dropped in gather(), before any page sees them.
    No messages, node names, addresses or visitor details either.
A page is a function data -> list of screens, each four rows. One screen is
shown per visit, the next one at the next visit.
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import piratebox_esp32_client as esp32  # noqa: E402
import piratebox_hardware_health as health  # noqa: E402
import piratebox_temp_unit  # noqa: E402
import piratebox_trip  # noqa: E402
from piratebox_lcd_panel import COLS, bar, centre, clean, pair  # noqa: E402

STATUS = "/run/piratebox/status.json"
PROGRESSION = "/run/piratebox/progression-public.json"
FIELDSYNC = "/run/piratebox-fieldsync/status.json"
WEATHER_DIR = "/var/lib/piratebox-fieldsync/data/"
MODE = "/tmp/piratebox/mode"
HOSTAPD = "/etc/hostapd/hostapd.conf"
GNSS_POLICY = "/var/www/html/data/gnss-policy.json"
STATUS_STALE_S = 300.0        # as the OLED and the web pages
WEATHER_OLD_S = 3 * 3600.0
ALERTS_OLD_S = 2 * 3600.0
MOVING_MS = 1.0               # as the OLED's glance pages
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# --- Reading ------------------------------------------------------------------

_cache = {}


def _json(path, limit=2 * 1024 * 1024):
    """A JSON object, parsed again only when the file changed; None if unusable."""
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_ino, st.st_size)
        if _cache.get(path, (None,))[0] != key:
            with open(path, "rb") as f:
                _cache[path] = key, json.loads(f.read(limit))
        got = _cache[path][1]
        return got if isinstance(got, dict) else None
    except (OSError, ValueError):
        _cache.pop(path, None)
        return None


def _text(path):
    try:
        with open(path) as f:
            return f.read(4096)
    except (OSError, ValueError):
        return ""


def get(d, *path, kind=None):
    """d[a][b]... or None; with `kind` only a value of that type (no bool as number)."""
    for p in path:
        d = d.get(p) if isinstance(d, dict) else None
    if kind is float:
        return d if isinstance(d, (int, float)) and not isinstance(d, bool) and abs(d) < 1e15 else None
    return d if kind is None or isinstance(d, kind) else None


def pick(words, key, default=None):
    """words[key] if key is one of them, whatever type a broken report has there."""
    return words.get(key, default) if isinstance(key, str) else default


def _system():
    out = {}
    try:
        out["uptime_s"] = float(_text("/proc/uptime").split()[0])
    except (ValueError, IndexError):
        pass
    try:
        out["cpu_c"] = int(_text("/sys/class/thermal/thermal_zone0/temp")) / 1000
    except ValueError:
        pass
    mem = {m[1]: int(m[2]) for m in re.finditer(r"(?m)^(MemTotal|MemAvailable):\s+(\d+)", _text("/proc/meminfo"))}
    if len(mem) == 2 and mem["MemTotal"]:
        out["mem_used"] = 1 - mem["MemAvailable"] / mem["MemTotal"]
    try:
        st = os.statvfs("/")
        out["disk_free"] = st.f_bavail / st.f_blocks
        out["disk_free_gb"] = st.f_bavail * st.f_frsize / 1e9
    except (OSError, ZeroDivisionError):
        pass
    return out


def tidy(diag):
    """The shared hardware functions expect the supervisor's shapes: anything of
    another type counts as absent."""
    sensors = {k: dict(v) for k, v in (get(diag, "sensors", kind=dict) or {}).items() if isinstance(v, dict)}
    for s in sensors.values():
        for k in ("probes", "commissioned"):
            if k in s and not isinstance(s[k], dict):
                s[k] = {}
    out = dict(diag) | {"sensors": sensors}
    for k in ("capabilities", "known_capabilities"):
        out[k] = [c for c in get(diag, k, kind=list) or [] if isinstance(c, str)]
    return out


def gather(now=None, motion="show"):
    """Everything the pages may use, position already left out. `motion` is
    "show", "visitors" (only what website visitors may see) or "hide"."""
    now = time.time() if now is None else now
    status = _json(STATUS)
    fresh = status is not None and abs(now - (get(status, "generated_at", kind=float) or 0)) <= STATUS_STALE_S
    prog = _json(PROGRESSION)
    if prog is not None and (prog.get("available") is not True or abs(now - (get(prog, "generated_at", kind=float) or 0)) > 600):
        prog = None
    diag = tidy(esp32.get_diagnostics())
    diag["usb_unusable"] = (_json(esp32.EXPORT_FILE) or {}).get("usb_unusable") is True
    fs = _json(FIELDSYNC)
    if fs is not None and abs(now - (get(fs, "updated_at", kind=float) or 0)) > 180:
        fs = None
    private = esp32.read_gnss_private(now)
    fix = private.get("fix") if isinstance(private.get("fix"), dict) else {}
    trips = private.get("trips") if isinstance(private.get("trips"), dict) else {}
    allow = {"show": (True, True), "hide": (False, False)}.get(motion)
    if allow is None:
        pol = _json(GNSS_POLICY) or {}
        allow = (pol.get("motion") is True, pol.get("trip") is True)
    speed = get(fix, "speed_ms", kind=float)
    temp_unit = piratebox_temp_unit.read_temp_unit()
    ssid = re.search(r"(?m)^\s*ssid\s*=\s*(.+?)\s*$", _text(HOSTAPD))
    return {
        "now": now, "local": time.localtime(now), "utc": time.gmtime(now), "zone": time.strftime("%Z", time.localtime(now)),
        "status": status if fresh else None, "status_known": status is not None,
        "mode": "emergency" if _text(MODE).strip().lower() == "emergency" else "normal",
        "prog": prog, "field": fs, "esp": diag,
        "moving": speed is not None and speed >= MOVING_MS,
        "fix": {k: get(fix, k, kind=float) for k in ("speed_ms", "course_deg", "alt_m")} if allow[0] else {},
        "trips": trips if allow[1] else {}, "motion": allow[0],
        # for the touch panel: finished trips, and whether the supervisor takes its commands
        "trip_log": get(private, "trip_log", kind=dict) or {} if allow[1] else {}, "trips_shown": allow[1],
        "trip_panel": trips.get("panel") is True, "trip_ack": trips.get("ack"),
        "alerts": _json(WEATHER_DIR + "nws_alerts_local.json"), "weather": _json(WEATHER_DIR + "nws_forecast.json"),
        "ssid": ssid[1] if ssid else None, "sys": _system(),
        "temp_unit": temp_unit, "travel": piratebox_trip.units(temp_unit),
        "probe_roms": tuple(get(diag, "sensors", "ds18b20", "commissioned", kind=dict) or ()),
    }


# --- Words --------------------------------------------------------------------

def degrees(celsius, unit, digits=1):
    if celsius is None:
        return "--"
    return f"{piratebox_temp_unit.convert_c(celsius, unit):.{digits}f}°{unit}"


def span(seconds):
    """'45m', '3h 05m', '12d 4h'."""
    if seconds is None:
        return "--"
    m = int(max(0, seconds) // 60)
    return f"{m}m" if m < 60 else f"{m // 60}h {m % 60:02d}m" if m < 2880 else f"{m // 1440}d {m % 1440 // 60}h"


def number(v, suffix="", digits=0):
    return "--" if v is None else f"{v:.{digits}f}{suffix}"


def count(v):
    return "--" if v is None else str(int(v)) if v < 100000 else f"{v / 1000:.0f}k"


def heading(deg):
    return ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[int((deg + 22.5) % 360 // 45)]


def wrap(text, width=COLS, rows=2):
    """Words over `rows` rows; what does not fit ends in '..'."""
    out, words = [""], clean(text).split()
    for i, w in enumerate(words):
        w = w[:width]
        if len(out[-1]) + len(w) + bool(out[-1]) <= width:
            out[-1] = f"{out[-1]} {w}".strip()
        elif len(out) < rows:
            out.append(w)
        else:
            out[-1] = out[-1][:width - 2].rstrip() + ".."
            break
    return out + [""] * (rows - len(out))


def fits(*options, width=COLS):
    """The first text that fits, else the last one cut."""
    return next((o for o in options if len(clean(o)) <= width), clean(options[-1])[:width])


def clock_source(ts):
    """What keeps the time, in at most 20 characters (docs/TIMEKEEPING.md)."""
    clock = get(ts, "clock", kind=dict)
    if clock is None:
        return "Time source unknown"
    src, since = clock.get("source"), get(clock, "since_verified_s", kind=float)
    if src == "holdover":
        return f"Holding time {span(since)}" if since is not None else "Holding time"
    return pick({"network": "Network time, synced", "satellite": "Satellite time", "rtc": "RTC, unconfirmed"}, src, "TIME UNCONFIRMED")


def ups(d):
    return get(d["status"], "ups", kind=dict)


def battery(d):
    """(percent, volts, flow) - None for whatever is not being measured now."""
    u = ups(d) or {}
    if u.get("monitor") not in ("AVAILABLE", "DEGRADED"):
        return None, None, None
    return get(u, "estimated", "percent", kind=float), get(u, "measured", "battery_voltage_v", kind=float), get(u, "inferred", "flow", kind=str)


FLOW = {"charging": "charging", "idle": "shore power", "discharging": "on battery"}


def runtime(u):
    """'3-4.5h' from the published range, or None. Never a single figure."""
    r = get(u, "estimated", "runtime_range_hours", kind=list)
    if not r or len(r) != 2 or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in r) or not 0 <= r[0] < r[1] <= 48:
        return None
    return "under 1h" if r[1] <= 1 else f"{r[0]:.1f}".rstrip("0").rstrip(".") + "-" + f"{r[1]:.1f}".rstrip("0").rstrip(".") + "h"


def visitors(d):
    return get(d["status"], "wifi_clients", kind=float)


def services_down(d):
    s = get(d["status"], "services", kind=dict) or {}
    return [k for k, v in s.items() if v is not True]


def hardware_faults(d):
    """Short names of hardware that this PirateBox has and that does not work."""
    diag, out = d["esp"], []
    link = health.classify_esp32_supervisor(diag)
    if link in ("DEGRADED", "UNAVAILABLE"):
        return ["ESP32"]
    if link != "AVAILABLE":
        return []
    for cap, name in (("bh1750", "light"), ("bme280", "climate"), ("gnss", "GNSS")):
        if health.classify_simple_sensor(diag, cap) in ("DEGRADED", "UNAVAILABLE"):
            out.append(name)
    bus = health.classify_ds18b20_bus(diag, d["probe_roms"])
    if bus["state"] in ("DEGRADED", "UNAVAILABLE") and bus["seen_since_boot"]:
        out.append("probes")
    return out


def active_alerts(d):
    """(current official local alerts, worst first; age of the last check or None).
    An alert past its end is not active (as includes/fieldsync.php)."""
    p = get(d["field"], "providers", "nws_alerts_local", kind=dict)
    data = d["alerts"]
    if data is None or p is None or p.get("enabled") is False:
        return [], None
    checked = get(p, "last_success", kind=float)
    rank = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3}
    items = []
    for a in get(data, "items", kind=list) or []:
        end = get(a, "ends", kind=float) or get(a, "expires", kind=float)
        if isinstance(a, dict) and a.get("event") and end is not None and end > d["now"] and a.get("msg_type") != "Cancel":
            items.append(a)
    items.sort(key=lambda a: (pick(rank, a.get("severity"), 4), -(get(a, "published", kind=float) or 0)))
    return items, None if checked is None else max(0.0, d["now"] - checked)


def hhmm(t):
    return f"{t.tm_hour:02d}:{t.tm_min:02d}"


def today(d):
    return f"{DAYS[d['local'].tm_wday]} {d['local'].tm_mday} {MONTHS[d['local'].tm_mon - 1]}"


def condition(d):
    """One honest word or two about PirateBox as a whole."""
    if d["status"] is None:
        return "No status"
    if services_down(d):
        return "Service down"
    if get(d["status"], "power", "undervoltage_now") is True:
        return "5V low"
    bad = hardware_faults(d)
    return "All's well" if not bad else f"Check {bad[0]}"


# --- Pages --------------------------------------------------------------------

def page_overview(d):
    name = get(d["prog"], "device", "name", kind=str) or "PirateBox"
    pct, _, flow = battery(d)
    n = visitors(d)
    power = "" if ups(d) is None else "Battery --" if pct is None else f"{'⚡' if flow == 'charging' else '▼' if flow == 'discharging' else ''}est {pct:.0f}%"
    return [[centre(f"♥ {clean(name)} ♥" if len(clean(name)) <= 16 else name), pair(today(d), hhmm(d["local"])),
             pair(power, "-- aboard" if n is None else f"{n:.0f} aboard"),
             pair(condition(d), "EMERGENCY" if d["mode"] == "emergency" else "Normal")]]


def page_time(d):
    t, u = d["local"], d["utc"]
    day = "" if (t.tm_mday, t.tm_mon) == (u.tm_mday, u.tm_mon) else f"{DAYS[u.tm_wday]} {u.tm_mday}"
    ts = get(d["status"], "time_source", kind=dict)
    return [[pair(f"{hhmm(t)}:{t.tm_sec:02d}", d["zone"] if len(d["zone"]) <= 5 else ""),
             f"{DAYS[t.tm_wday]} {t.tm_mday} {MONTHS[t.tm_mon - 1]} {t.tm_year}",
             pair(f"UTC {hhmm(u)}", day), clock_source(ts)]]


def page_power(d):
    u = ups(d)
    if u is None:
        return []
    pct, volts, flow = battery(d)
    if volts is None:
        return [["POWER", "", "Battery monitor:", "no data"]]
    watts = get(u, "derived", "battery_power_w", kind=float)
    left = runtime(u)
    first = [pair("POWER", pick(FLOW, flow, "")),
             pair(bar((pct or 0) / 100, 10) if pct is not None else "", "--%" if pct is None else f"est {pct:.0f}%"),
             pair(f"{volts:.2f}V", "" if watts is None or flow not in ("charging", "discharging") else f"est {abs(watts):.1f}W {'in' if flow == 'charging' else 'out'}"),
             f"Left: est {left}" if left else "Left: no est yet" if flow == "discharging" else "Not using battery"]
    a = get(u, "autoshutdown", kind=dict) or {}
    limit = get(a, "threshold_v", kind=float)
    guard = "dry run only" if a.get("dry_run") else pick({"enabled": "armed", "disabled": "OFF"}, a.get("mode"), "unknown")
    low = get(d["status"], "power", "undervoltage_now")
    since = get(d["status"], "power", "undervoltage_since_boot")
    second = [pair("BATTERY GUARD", guard if len(guard) < 7 else ""), guard.capitalize() if len(guard) >= 7 else "Shuts down safely" if guard == "armed" else "No safe shutdown",
              f"below {limit:.2f}V" if limit is not None and guard == "armed" else "",
              "5V supply: LOW NOW" if low is True else "5V: dips since boot" if since is True else "5V supply: steady" if low is False else "5V supply: --"]
    return [first, second]


def page_environment(d):
    c = esp32.current_climate(d["esp"])
    lux = get(d["esp"], "sensors", "bh1750", kind=dict) or {}
    light = get(lux, "value", kind=float) if lux.get("ok") is True and d["esp"].get("connected") and not d["esp"].get("stale") else None
    if c is None and light is None:
        return []
    c, u = c or {}, d["temp_unit"]
    dew = get(c, "dew_point_c", kind=float)
    return [[pair("CLIMATE", "in the case"),
             pair(degrees(get(c, "temp_c", kind=float), u), number(get(c, "humidity_pct", kind=float), "% humid")),
             pair(number(get(c, "pressure_hpa", kind=float), " hPa"), "" if dew is None else "dew " + degrees(dew, u, 0)),
             pair("Light", number(light, " lux", 1 if light is not None and light < 10 else 0))]]


def page_probes(d):
    bus = health.classify_ds18b20_bus(d["esp"], d["probe_roms"])
    probes = get(d["esp"], "sensors", "ds18b20", "probes", kind=dict)
    if not probes or not bus["seen_since_boot"]:
        return []                                  # unplugged all along: nothing to say
    known = get(d["esp"], "sensors", "ds18b20", "commissioned", kind=dict) or {}
    rows = []
    for rom in sorted(set(probes) | set(known), key=lambda r: (get(known, r, "physical_index", kind=float) or 99, r)):
        p = probes.get(rom) if isinstance(probes.get(rom), dict) else {}
        i = get(known, rom, "physical_index", kind=float) or get(p, "physical_index", kind=float)
        name = get(known, rom, "name", kind=str) or get(p, "name", kind=str) or (f"Probe {i:.0f}" if i else "New probe")
        v = get(p, "value", kind=float) if p.get("ok") is True else None
        rows.append(pair(name.replace("_", " "), degrees(v, d["temp_unit"]) if v is not None else "no data"))
    n = (len(rows) + 2) // 3
    return [[pair("PROBES", f"{i + 1}/{n}" if n > 1 else "")] + (rows[i * 3:i * 3 + 3] + ["", ""])[:3] for i in range(n)]


def page_navigation(d):
    g = esp32.current_gnss(d["esp"])
    if g is None or g.get("ok") is not True:
        return []
    used, seen = get(g, "used", kind=float), get(g, "in_view", kind=float)
    if g.get("state") != "fix":
        lost = get(g, "lost_fix_s", kind=float)
        return [[pair("NAVIGATION", "no fix"), "Searching the sky", pair("Satellites seen", count(seen)),
                 f"Last fix {span(lost)} ago" if lost is not None else ""]]
    head = pair(f"NAV {get(g, 'dim', kind=float) or 2:.0f}D fix", f"{count(used)} sats")
    (_, _), (sname, sper), (hname, hper) = piratebox_trip.UNITS[d["travel"]]
    err = get(g, "err_h_m", kind=float)
    good = "" if err is None else f"+/-{err * hper:.0f}{hname}"
    if not d["motion"]:
        return [[head, pair("Satellites seen", count(seen)), pair("Accuracy", good and "est " + good), "Speed kept private"]]
    f = d["fix"]
    speed, course, alt = (get(f, k, kind=float) for k in ("speed_ms", "course_deg", "alt_m"))
    still = speed is not None and speed < MOVING_MS
    return [[head, pair("Speed", "--" if speed is None else "at rest" if still else f"{speed * sper:.0f} {sname}"),
             pair("Course", "--" if course is None or speed is None or still else f"{heading(course)} {course % 360:03.0f}°"),
             pair("Alt " + ("--" if alt is None else f"{alt * hper:.0f}{hname}"), good)]]


def _meter(d, m, title):
    unit = d["travel"]
    (_, _), (sname, sper), (hname, hper) = piratebox_trip.UNITS[unit]
    n = lambda k: get(m, k, kind=float) or 0.0  # noqa: E731
    dist = piratebox_trip.distance_text(n("dist"), unit)
    avg = n("dist") / n("moving") * sper if n("moving") >= 60 else None
    t, mv = piratebox_trip.clock_text(n("elapsed")), piratebox_trip.clock_text(n("moving"))
    state = "paused" if m.get("paused") else "moving" if d["moving"] else "stopped"
    first = [pair(title, state), pair("Distance", dist),
             pair(f"Time {t}", f"mov {mv}") if len(t + mv) <= 10 else fits(f"{t} mov {mv}", f"Moving {mv}"),
             pair("Avg " + number(avg), f"top {n('top') * sper:.0f} {sname}")]
    wh = n("wh")
    hi, lo = get(m, "hi", kind=float), get(m, "lo", kind=float)
    mesh = get(m, "mesh", kind=float)
    second = [pair(title, dist), pair(f"▲{n('up') * hper:.0f}{hname}", f"▼{n('down') * hper:.0f}{hname}"),
              fits(f"High {hi * hper:.0f} low {lo * hper:.0f}{hname}", f"{hi * hper:.0f}-{lo * hper:.0f}{hname}") if hi is not None and lo is not None else "Height: no data",
              pair(f"est {wh:.{0 if wh >= 1000 else 1}f}Wh", "" if mesh is None else f"{mesh:.0f} heard" if wh < 1000 else f"{mesh:.0f} stn")]
    return [first, second]


def page_voyage(d):
    v = d["trips"].get("voyage")
    if not isinstance(v, dict) or not (v.get("n") or (get(v, "dist", kind=float) or 0) >= 100):
        return []
    n = get(v, "n", kind=float)
    return _meter(d, v, f"⚓VOYAGE {n:.0f}" if n else "⚓CASTING OFF")


def page_trip(d):
    t = d["trips"].get("trip")
    return _meter(d, t, "TRIP") if isinstance(t, dict) else []


def page_mesh(d):
    r = get(d["prog"], "mesh_radio", kind=dict)
    c = get(d["prog"], "mesh_counts", kind=dict) or {}
    at = get(d["prog"], "mesh_counts_at", kind=float)
    if at is None or abs(d["now"] - at) > STATUS_STALE_S or not (r or c):
        return []
    r = r or {}
    link = pick({"connected": "connected", "connecting": "connecting", "no_radio": "no radio"}, r.get("state"), "not connected" if r.get("state") else "")
    if link == "no radio" and not c.get("heard_24h"):
        return []
    util = get(r, "channel_util", kind=float)
    return [[pair("MESH", link), pair(f"Seen 1h {count(get(c, 'heard_1h', kind=float))}", f"24h {count(get(c, 'heard_24h', kind=float))}"),
             pair("Packets in 1h", count(get(r, "packets_1h", kind=float))),
             pair("Channel in use", "--" if util is None or link != "connected" else f"{util:.0f}%")]]


def page_network(d):
    ap = get(d["status"], "ap_health", "state", kind=str)
    # "up" is all that can be known until a device has joined (piratebox_ap_health.py).
    air = pick({"ok": "up, in use" if get(d["status"], "ap_health", "confirmed_by_client") is True else "up", "degraded": "degraded", "down": "DOWN"}, ap, "--")
    up = get(d["field"], "uplink", kind=dict) or {}
    shore = pick({"internet": "internet", "captive": "login needed", "local_only": "no internet", "no_gateway": "no internet",
             "no_address": "no address", "no_link": "unplugged"}, up.get("state"), "--")
    kind = "Wi-Fi link" if up.get("kind") == "wifi" else "Ethernet"
    peak = get(d["status"], "connections", "current_hour_peak", kind=float)
    return [[pair("NETWORK", clean(d["ssid"] or "")[:11]), pair("Wi-Fi", air[:13]),
             pair(f"Aboard {count(visitors(d))}", "" if peak is None else f"peak {count(peak)}"), pair(kind, shore)]]


def page_health(d):
    s, bad, down = d["sys"], hardware_faults(d), services_down(d)
    link = health.classify_esp32_supervisor(d["esp"])
    hw = "Check " + ", ".join(bad) if bad else "All hardware present" if link == "AVAILABLE" else "Sensors: no data"
    disk, mem = get(s, "disk_free_gb", kind=float), get(s, "mem_used", kind=float)
    return [[pair("SYSTEM", "up " + span(get(s, "uptime_s", kind=float))),
             pair("CPU " + degrees(get(s, "cpu_c", kind=float), d["temp_unit"], 0), "RAM " + number(None if mem is None else mem * 100, "%")),
             pair("Storage free", "--" if disk is None else f"{disk:.0f} GB" if disk >= 10 else f"{disk:.1f} GB"),
             "Down: " + ", ".join(down) if down else hw]]


def page_captain(d):
    p = d["prog"]
    xp = get(p, "xp", kind=dict)
    if xp is None:
        return []
    total, nxt = get(xp, "total", kind=float), get(xp, "next_level_at", kind=float)
    earned = sum(1 for a in get(p, "achievements", kind=list) or [] if isinstance(a, dict) and a.get("earned"))
    out = [[pair("⚓" + clean(get(p, "title", kind=str) or "Sailor"), f"Lv {count(get(xp, 'level', kind=float))}"),
            pair(bar(get(xp, "progress_fraction", kind=float) or 0, 12), f"{(get(xp, 'progress_fraction', kind=float) or 0) * 100:.0f}%"),
            pair(f"{count(total)} XP", "" if None in (total, nxt) else f"{count(nxt - total)} to go"), pair("Achievements", str(earned))]]
    for o in (get(p, "ship", "orders", kind=list) or [])[:3]:
        done, target = get(o, "done", kind=float), get(o, "target", kind=float)
        if not isinstance(o, dict) or not o.get("text") or not target:
            continue
        tally = f"{count(done)}/{count(target)}{clean(str(o.get('unit') or ''))[:3]}"
        out.append([clean(f"⚓{o.get('name') or 'Standing order'}")] + wrap(o["text"]) + [pair(bar((done or 0) / target, COLS - len(tally) - 1), tally)])
    return out


def page_weather(d):
    out = []
    items, age = active_alerts(d)
    for a in items[:2]:
        end = get(a, "ends", kind=float) or get(a, "expires", kind=float)
        t = time.localtime(end)
        # A moderate or unrated notice gets no capitals and no exclamation marks.
        head = "!! WEATHER ALERT !!" if a.get("severity") in ("Extreme", "Severe") else "Weather notice"
        out.append([head] + wrap(a["event"]) + [f"until {DAYS[t.tm_wday]} {hhmm(t)}" if age is not None and age <= ALERTS_OLD_S
                                               else f"Checked {span(age)} ago"])
    w = d["weather"]
    if w is not None:
        obs = get(w, "observation", kind=dict) or {}
        at = get(obs, "at", kind=float)
        now_row, now_text = "Now: no reading", ""
        if at is not None and d["now"] - at <= WEATHER_OLD_S:
            now_row = pair(degrees(get(obs, "temp_c", kind=float), d["temp_unit"], 0), f"at {hhmm(time.localtime(at))}")
            now_text = get(obs, "text", kind=str) or ""
        nxt = next((p for p in get(w, "periods", kind=list) or [] if isinstance(p, dict) and (get(p, "end", kind=float) or 0) > d["now"] + 1800), None)
        later = ""
        if nxt is not None and d["now"] - (get(w, "updated", kind=float) or 0) <= 24 * 3600:
            t = get(nxt, "temp", kind=float)
            c = None if t is None else (t - 32) / 1.8 if nxt.get("unit") == "F" else t
            pop = get(nxt, "pop", kind=float)
            day = clean(nxt.get("name") or "").replace("This ", "")
            later = pair(("Tonight" if day == "Overnight" else day)[:9] + " " + degrees(c, d["temp_unit"], 0), "" if pop is None else f"{pop:.0f}% wet")
        if now_text or later:
            # "no alerts" only if the alert service was really asked a short while ago
            alerts = "" if items else "alerts ?" if age is None else "no alerts" if age <= ALERTS_OLD_S else "alerts old"
            out.append([pair("WEATHER", alerts), now_row, now_text or "--", later])
    return out


PAGES = {
    # id: (title for the admin page, function)
    "overview": ("System overview", page_overview),
    "time": ("Time and date", page_time),
    "power": ("Power and endurance", page_power),
    "environment": ("Climate and light", page_environment),
    "probes": ("Temperature probes", page_probes),
    "navigation": ("Navigation", page_navigation),
    "voyage": ("Voyage Computer", page_voyage),
    "trip": ("Manual trip", page_trip),
    "mesh": ("Mesh", page_mesh),
    "network": ("Network", page_network),
    "health": ("System health", page_health),
    "captain": ("Captain's Log and orders", page_captain),
    "weather": ("Weather and alerts", page_weather),
}


# --- What outranks the pages ---------------------------------------------------

def urgent(d):
    """(level, rows) of the most important thing, or (None, None).
      "shutdown", "critical"  alone on the screen
      "warning"               alternates with the pages
    Wording and order follow the OLED (compute_ups_warning_text and
    compute_hardware_warning_text); test_lcd.py compares the two."""
    u = ups(d) or {}
    pct, volts, _ = battery(d)
    level = "" if volts is None else f"{volts:.2f}V" + ("" if pct is None else f"  est {pct:.0f}%")
    auto = get(u, "autoshutdown", kind=dict) or {}
    real = not auto.get("dry_run") and auto.get("mode") == "enabled"
    if auto.get("state") == "triggered" and (real or auto.get("trigger_kind") == "test"):
        return "shutdown", [centre("SHUTTING DOWN"), "", centre("Battery too low" if real else "Shutdown test"), centre("Connect a charger" if real else "")]
    if auto.get("state") == "pending" and real:
        return "critical", [centre("!! LOW BATTERY !!"), centre("Shutting down soon"), centre(level), centre("Connect a charger")]
    alert = get(u, "alert", "level")
    if alert == "critical":
        return "critical", [centre("!! BATTERY !!"), centre("CRITICALLY LOW"), centre(level), centre("Connect a charger")]
    if d["status"] is None:
        return "warning", [centre("! STATUS UNKNOWN !"), "", centre("No system report"), centre("for 5 minutes")]
    down = services_down(d)
    if down:
        return "warning", [centre("! SERVICE DOWN !"), ""] + [centre(x) for x in wrap(", ".join(down))]
    if alert == "low":
        return "warning", [centre("! BATTERY LOW !"), "", centre(level), centre("Connect a charger")]
    link = health.classify_esp32_supervisor(d["esp"])
    if link in ("DEGRADED", "UNAVAILABLE"):
        if d["esp"].get("usb_unusable"):
            return "warning", [centre("! SENSOR BOARD !"), "Unplug its USB cable", centre("for 10 seconds, then"), centre("push it in firmly")]
        return "warning", [centre("! SENSOR BOARD !"), "", centre("ESP32 not answering"), centre("Check its USB cable")]
    if link == "AVAILABLE":
        bus = health.classify_ds18b20_bus(d["esp"], d["probe_roms"])
        if bus["state"] in ("DEGRADED", "UNAVAILABLE") and bus["seen_since_boot"]:
            return "warning", [centre("! TEMP PROBES !"), "", centre(f"{bus['probes_ok']} of {bus['probes_expected']} answer"), centre("Check the wiring")]
    items, age = active_alerts(d)
    worst = items[0] if items and items[0].get("severity") in ("Extreme", "Severe") and age is not None and age <= ALERTS_OLD_S else None
    if worst is not None:
        t = time.localtime(get(worst, "ends", kind=float) or worst["expires"])
        return "warning", [centre("!! WEATHER ALERT !!")] + [centre(x) for x in wrap(worst["event"])] + [centre(f"until {DAYS[t.tm_wday]} {hhmm(t)}")]
    return None, None


def emergency_page(d):
    pct, volts, flow = battery(d)
    power = "" if ups(d) is None else "Battery --" if pct is None else f"Battery est {pct:.0f}%"
    return [centre("** EMERGENCY MODE **"), pair(today(d), hhmm(d["local"])),
            power, f"Wi-Fi: {d['ssid']}" if d["ssid"] else "Join the open Wi-Fi"]

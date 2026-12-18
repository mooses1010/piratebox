#!/usr/bin/env python3
"""GNSS on the Pi side (2026-12-17, docs/GNSS-DESIGN.md).

Used only by piratebox_esp32_supervisor.py. Pure logic plus one file writer:
validates the firmware's "gnss"/"gnss_sky" messages, splits them into a
PUBLIC part (receiver health, satellite counts, signal, time, PPS - nothing
that says where the box is) and a PRIVATE part (position, altitude, speed,
course, sky positions), and measures distance travelled.

PRIVACY
  - The public part goes into esp32-public.json (world-readable). It is built
    from an allow-list, so a new firmware field cannot leak by itself.
  - The private part goes into gnss-private.json, 0640, group www-data, in
    /run (RAM): gone at power-off, never in a backup, never in a log.
  - Satellite directions are private too: with the time they give the
    position to within tens of kilometres.
  - Only the CURRENT fix and the last valid one exist. There is no track.
  - The odometer leaves this process as two totals, metres and climb.
"""
import collections
import grp
import json
import math
import os
import re
import statistics

SYSTEMS = {1: "GPS", 2: "GLONASS", 3: "Galileo", 4: "BeiDou", 5: "QZSS", 6: "SBAS"}
STATES = ("disconnected", "invalid", "acquiring", "fix", "stale")
TALKING = ("acquiring", "fix", "stale")
MESSAGE_FRESH_S = 8.0      # sent every 2 s
KNOT_MS = 0.514444
COURSE_MIN_MS = 0.8        # slower than this, course over ground is noise
PRIVATE_FILE_NAME = "gnss-private.json"
PRIVATE_GROUP = "www-data"


def _num(v, lo, hi):
    """A finite number in range, or None. bool is not a number here."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        return None
    return v


def _int(v, lo, hi):
    v = _num(v, lo, hi)
    return None if v is None else int(v)


def clean_fix(raw):
    """The message's fix block, checked again and in SI units, or None."""
    if not isinstance(raw, dict):
        return None
    lat, lon = _num(raw.get("lat"), -90, 90), _num(raw.get("lon"), -180, 180)
    q = _int(raw.get("q"), 1, 5)
    if lat is None or lon is None or q is None or (lat == 0 and lon == 0):
        return None
    kn = _num(raw.get("kn"), 0, 2000)
    speed = None if kn is None else round(kn * KNOT_MS, 2)
    course = _num(raw.get("cog"), 0, 360)
    return {
        "lat": lat, "lon": lon, "quality": q, "dim": 3 if raw.get("dim") == 3 else 2,
        # A 2D fix assumes an altitude, it does not measure one.
        "alt_m": _num(raw.get("alt_m"), -1000, 100000) if raw.get("dim") == 3 else None,
        "speed_ms": speed,
        "course_deg": course if speed is not None and speed >= COURSE_MIN_MS else None,
        "pdop": _num(raw.get("pdop"), 0, 100), "hdop": _num(raw.get("hdop"), 0, 100),
        "vdop": _num(raw.get("vdop"), 0, 100),
        "err_h_m": _num(raw.get("err_h"), 0, 1e5), "err_v_m": _num(raw.get("err_v"), 0, 1e5),
    }


def clean_sky(raw):
    """[[system, id, elevation|None, azimuth|None, C/N0, used], ...]"""
    out = []
    for s in raw if isinstance(raw, list) else []:
        if not isinstance(s, list) or len(s) != 6:
            continue
        sys_, sid = _int(s[0], 1, 6), _int(s[1], 1, 255)
        if sys_ is None or sid is None:
            continue
        out.append([SYSTEMS[sys_], sid, _int(s[2], 0, 90), _int(s[3], 0, 359), _int(s[4], 0, 99) or 0, bool(s[5])])
    return out[:64]


def clean_pps(raw):
    """PPS health. "ok" needs a recent pulse one second (+-1 ms) after the
    previous one; the receiver only sends pulses while it has a fix."""
    raw = raw if isinstance(raw, dict) else {}
    count, age, gap = _int(raw.get("n"), 0, 2**32), _num(raw.get("age_ms"), 0, 1e12), _int(raw.get("int_us"), 0, 2**32)
    if raw.get("noisy") is True:
        state = "noisy"
    elif not count:
        state = "none"
    elif age is None or age > 3000:
        state = "stopped"
    else:
        state = "ok" if gap is not None and abs(gap - 1_000_000) <= 1000 else "irregular"
    return {"state": state, "count": count or 0, "interval_us": gap if state in ("ok", "irregular") else None}


def public_block(msg, fresh):
    """Allow-listed, position-free. Never add position, altitude, speed,
    course or satellite directions here."""
    msg = msg if isinstance(msg, dict) else {}
    state = msg.get("state") if fresh and msg.get("state") in STATES else "disconnected"
    talking = state in TALKING
    systems = {}
    raw = msg.get("sys") if talking and isinstance(msg.get("sys"), dict) else {}
    for key, v in raw.items():
        sid = _int(int(key), 1, 6) if isinstance(key, str) and key.isdigit() else None
        if sid and isinstance(v, list) and len(v) == 5 and all(_int(x, 0, 99) is not None for x in v):
            systems[SYSTEMS[sid]] = dict(zip(("in_view", "tracked", "used", "cn0_avg", "cn0_max"), v))
    utc = msg.get("utc") if talking else None
    if not (isinstance(utc, str) and re.fullmatch(r"20\d\d-[01]\d-[0-3]\dT[0-2]\d:[0-5]\d:[0-6]\dZ", utc)):
        utc = None
    search = msg.get("search")
    search = ([n for n, on in zip(SYSTEMS.values(), search) if on == "1"]
              if isinstance(search, str) and re.fullmatch(r"[01]{4,5}", search) else None)
    block = {
        "ok": talking, "state": state,
        "systems": systems, "in_view": sum(s["in_view"] for s in systems.values()),
        "tracked": sum(s["tracked"] for s in systems.values()),
        "used": (_int(msg.get("used"), 0, 99) or 0) if state == "fix" else 0,
        "utc": utc, "utc_confirmed": utc is not None and msg.get("utc_ok") is True,
        "pps": clean_pps(msg.get("pps")) if talking else {"state": "none", "count": 0, "interval_us": None},
        "searching": search,
        "link": {"baud": _int(msg.get("baud"), 1, 10**7), "config": msg.get("cfg") if msg.get("cfg") in ("ok", "partial", "pending", "no_reply") else None,
                 # first command of the last setup pass that failed: "752:3" (reply code) or "752:-" (no answer)
                 "config_failed": msg["cfg_bad"] if isinstance(msg.get("cfg_bad"), str) and re.fullmatch(r"[0-9]{3}:[0-9-]", msg["cfg_bad"]) else None,
                 "bytes": _int(msg.get("bytes"), 0, 2**32), "sentences": _int(msg.get("ok"), 0, 2**32),
                 "bad_checksum": _int(msg.get("bad_sum"), 0, 2**32), "malformed": _int(msg.get("bad_fmt"), 0, 2**32)},
        "lost_fix_s": _int(msg.get("lost_s"), 0, 2**32) if talking and state != "fix" else None,
    }
    if not talking:
        block["err"] = "invalid_data" if state == "invalid" else "disconnected"
    fix = clean_fix(msg.get("fix")) if state == "fix" else None
    if fix:      # quality of the fix, not the fix
        block.update(dim=fix["dim"], quality=fix["quality"], hdop=fix["hdop"], pdop=fix["pdop"], err_h_m=fix["err_h_m"])
    return block


def distance_m(a, b):
    r = math.pi / 180
    h = (math.sin((b[0] - a[0]) * r / 2) ** 2
         + math.cos(a[0] * r) * math.cos(b[0] * r) * math.sin((b[1] - a[1]) * r / 2) ** 2)
    return 2 * 6371000 * math.asin(min(1.0, math.sqrt(h)))


class Odometer:
    """Distance really travelled, from good fixes only.

    A stationary receiver's position wanders by tens of metres and would add
    kilometres a day. So distance counts only when the receiver's Doppler
    speed (which does not come from the position) says it has been moving for
    about ten seconds AND the position has left the last counted point by
    STEP_M. Jumps the speed cannot explain, and gaps without a good fix, are
    not counted: it errs short, never long."""
    STEP_M = 25.0
    MOVING_MS = 1.0
    GAP_S = 30.0
    CLIMB_M = 15.0

    def __init__(self, run):
        self.run, self.metres, self.climb, self.jumps = run, 0.0, 0.0, 0
        self.moving = False
        self._anchor = None                    # (lat, lon, t)
        self._vmax = 0.0
        self._last = None
        self._speeds = collections.deque(maxlen=5)
        self._alts = collections.deque(maxlen=5)
        self._low = None
        self._still_since = None

    @staticmethod
    def good(fix, used):
        return bool(fix and fix["dim"] == 3 and used >= 5 and fix["speed_ms"] is not None
                    and fix["hdop"] is not None and fix["hdop"] <= 2.5
                    and (fix["err_h_m"] is None or fix["err_h_m"] <= 15))

    def _restart(self):
        self._anchor, self._vmax, self._low = None, 0.0, None
        self._speeds.clear()
        self._alts.clear()
        self.moving = False

    def update(self, fix, used, t):
        if not self.good(fix, used):
            if self._last is not None and t - self._last > self.GAP_S:
                self._restart()
            return
        if self._last is not None and t - self._last > self.GAP_S:
            self._restart()
        self._last = t
        here = (fix["lat"], fix["lon"])
        self._speeds.append(fix["speed_ms"])
        self._vmax = max(self._vmax, fix["speed_ms"])
        self.moving = len(self._speeds) == 5 and sum(v >= self.MOVING_MS for v in self._speeds) >= 4
        if self._anchor is None:
            self._anchor = (*here, t)
            return
        d = distance_m(self._anchor, here)
        if d > 50 + 1.5 * self._vmax * (t - self._anchor[2]):
            self.jumps += 1
            self._restart()
            self._anchor = (*here, t)
            return
        if d >= self.STEP_M:
            if self.moving:
                self.metres += d
            self._anchor, self._vmax = (*here, t), fix["speed_ms"]
        self._climb(fix, t)

    def _climb(self, fix, t):
        if not self.moving:
            if self._still_since is None:
                self._still_since = t
            if t - self._still_since > 60:     # altitude wanders while parked: start afresh
                self._low = None
                self._alts.clear()
            return
        self._still_since = None
        if fix["alt_m"] is None or fix["vdop"] is None or fix["vdop"] > 4:
            return
        self._alts.append(fix["alt_m"])
        if len(self._alts) < 5:
            return
        alt = statistics.median(self._alts)
        if self._low is None or alt < self._low:
            self._low = alt
        elif alt - self._low >= self.CLIMB_M:
            self.climb += alt - self._low
            self._low = alt


class Tracker:
    """Lives as long as the daemon. Holds the latest message, the last valid
    fix and the odometer - never a list of positions."""

    def __init__(self, run):
        self.msg, self.at, self.sky, self.sky_at = None, None, [], None
        self.last_fix = None
        self.odometer = Odometer(run)

    def message(self, msg, mono, wall):
        self.msg, self.at = msg, mono
        fix = clean_fix(msg.get("fix")) if msg.get("state") == "fix" else None
        if fix:
            self.last_fix = {**fix, "at": int(wall), "used": _int(msg.get("used"), 0, 99) or 0}
        self.odometer.update(fix, _int(msg.get("used"), 0, 99) or 0, mono)

    def sky_message(self, msg, mono):
        self.sky, self.sky_at = clean_sky(msg.get("sats")), mono

    def fresh(self, mono, link_ok):
        return bool(link_ok and self.at is not None and mono - self.at <= MESSAGE_FRESH_S)

    def public(self, mono, link_ok):
        return public_block(self.msg, self.fresh(mono, link_ok))

    def private(self, mono, wall, link_ok):
        state = self.public(mono, link_ok)["state"]
        o = self.odometer
        return {
            "generated_at": int(wall), "state": state,
            "fix": self.last_fix if state == "fix" else None,
            "last_fix": self.last_fix,
            "sky": self.sky if state in TALKING and self.sky_at is not None and mono - self.sky_at <= 30 else [],
            "odometer": {"run": o.run, "metres": round(o.metres), "climb_m": round(o.climb), "moving": o.moving and state == "fix"},
        }


def write_private(directory, data):
    """0640 for the web server's group if the service belongs to it, else
    readable by the service's own account only. Never wider, not even briefly."""
    path = os.path.join(directory, PRIVATE_FILE_NAME)
    tmp = f"{path}.tmp.{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
        try:
            os.fchown(f.fileno(), -1, grp.getgrnam(PRIVATE_GROUP).gr_gid)
            os.fchmod(f.fileno(), 0o640)
        except (OSError, KeyError):
            os.fchmod(f.fileno(), 0o600)
    os.replace(tmp, path)

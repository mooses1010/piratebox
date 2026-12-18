#!/usr/bin/env python3
"""GNSS on the Pi side (2026-12-17, docs/GNSS-DESIGN.md).

Used only by piratebox_esp32_supervisor.py. Pure logic plus one file writer:
validates the firmware's "gnss"/"gnss_sky" messages, splits them into a
PUBLIC part (receiver health, satellite counts, signal, time, PPS - nothing
that says where the box is) and a PRIVATE part (position, altitude, speed,
course, sky positions), and measures movement (distance, time, speed, climb).

PRIVACY
  - The public part goes into esp32-public.json (world-readable). It is built
    from an allow-list, so a new firmware field cannot leak by itself.
  - The private part goes into gnss-private.json, 0640, group www-data, in
    /run (RAM): gone at power-off, never in a backup, never in a log.
  - Satellite directions are private too: with the time they give the
    position to within tens of kilometres.
  - Only the CURRENT fix and the last valid one exist. There is no track.
  - The odometer leaves this process as two totals, metres and climb. Trips
    (piratebox_trip.py) are sums of its steps and contain no place either.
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


class Step:
    """What one receiver message added. Everything that counts travel (the
    odometer, the trip, the voyage, the lifetime totals) adds up these."""
    __slots__ = ("dist", "up", "down", "moving_s", "stopped_s", "top_ms", "alt_m")

    def __init__(self):
        self.dist = self.up = self.down = self.moving_s = self.stopped_s = 0.0
        self.top_ms = self.alt_m = None


def pressure_height_m(hpa):
    """Height in the standard atmosphere. Only its short-term CHANGES are used."""
    return 44330.8 * (1 - (hpa / 1013.25) ** 0.190263)


class Altimeter:
    """Satellite altitude steadied by air pressure.

    Satellite altitude is right on average but wanders by 5-15 m over minutes.
    Pressure follows a hill to within a metre, but the weather moves it too
    (14 m in 2.7 h was measured on this box while it stood still), and so do
    doors and fans. So pressure supplies the quick changes and the satellites
    slowly (TAU_S) pull the result back. Without pressure: a median of the
    satellite altitude and a coarser threshold.

    Climb and descent count from turning points, only while moving, and only
    once a change exceeds the threshold."""
    TAU_S = 600.0
    SETTLE = 6                   # samples before anything is counted
    FUSED_M, GNSS_M = 6.0, 20.0
    JUMP_M = 25.0                # between two pressure samples: a door, not a hill
    PRESSURE_OLD_S = 30.0

    def __init__(self):
        self.fused = False
        self.alt = None
        self._heights = collections.deque(maxlen=12)      # (t, satellite altitude)
        self._clear()
        self._still_since = None

    def _clear(self):
        self._n, self._offset, self._baro, self._off_since = 0, None, None, None
        self.unreference()

    def unreference(self):
        self._low = self._high = None
        self._rising = None

    def gap(self):
        """No good fix for a while: nothing is known about what happened."""
        self._heights.clear()
        self.unreference()

    def update(self, gnss_alt, pressure, t, moving, step):
        if gnss_alt is not None:
            self._heights.append((t, gnss_alt))
        if not moving:
            self._still_since = t if self._still_since is None else self._still_since
            if t - self._still_since > 60:                # parked: whatever moves now is not a hill
                self.unreference()
        else:
            self._still_since = None
        fresh = pressure is not None and t - pressure[1] <= self.PRESSURE_OLD_S
        if fresh != self.fused:
            self.fused = fresh
            self._clear()
        alt = self._fuse(pressure, t) if fresh else self._median()
        if alt is None:
            return
        self.alt = alt
        if self._n < self.SETTLE:
            return
        step.alt_m = alt
        if moving:
            self._count(alt, self.FUSED_M if fresh else self.GNSS_M, step)

    def _median(self):
        if len(self._heights) < 5:
            return None
        self._n += 1
        return statistics.median(h for _, h in list(self._heights)[-5:])

    def _fuse(self, pressure, t):
        hpa, at = pressure
        if self._baro is not None and at - self._baro[0] < 1:
            return None                                   # same sample as last time
        height = pressure_height_m(hpa)
        last, self._baro = self._baro, (at, height)
        if last is not None and self._offset is not None and abs(height - last[1]) > self.JUMP_M:
            self._offset -= height - last[1]
        near = min(self._heights, key=lambda x: abs(x[0] - at), default=None)
        if near is not None and abs(near[0] - at) <= 4:
            error = near[1] - height - (self._offset or 0)
            if self._offset is None:
                self._offset = error
            elif self._n >= self.SETTLE and abs(error) > 60:
                # The two disagree badly for a minute: start again, count nothing.
                self._off_since = self._off_since if self._off_since is not None else at
                if at - self._off_since > 60:
                    self._clear()
                    return None
            else:
                self._off_since = None
                dt = min(60.0, at - last[0]) if last is not None else 0.0
                self._offset += error * max(1 / (self._n + 1), dt / self.TAU_S)
            self._n += 1
        return None if self._offset is None else height + self._offset

    def _count(self, alt, threshold, step):
        if self._low is None:
            self._low = self._high = alt
            return
        if self._rising is True and alt > self._high:
            step.up += alt - self._high
        elif self._rising is False and alt < self._low:
            step.down += self._low - alt
        self._low, self._high = min(self._low, alt), max(self._high, alt)
        if self._rising is not True and alt - self._low >= threshold:
            step.up += alt - self._low
            self._rising, self._high = True, alt
        elif self._rising is not False and self._high - alt >= threshold:
            step.down += self._high - alt
            self._rising, self._low = False, alt
        if self._rising is True:
            self._low = self._high                        # the next descent starts at the top
        elif self._rising is False:
            self._high = self._low


class Odometer:
    """Distance, moving time, speed and climb, from good fixes only.

    A stationary receiver's position wanders by tens of metres and would add
    kilometres a day. So distance counts only once the receiver's Doppler
    speed (which does not come from the position) has said "moving" for about
    ten seconds AND the position really has shifted to match. What was covered
    during those ten seconds is then added. Jumps the speed cannot explain,
    and gaps without a good fix, are not counted: it errs short, never long."""
    STEP_M = 25.0
    MOVING_MS = 1.0
    STOPPED_MS = 0.7
    GAP_S = 30.0
    TOP_MS = 340.0

    def __init__(self, run):
        self.run, self.metres, self.climb, self.jumps = run, 0.0, 0.0, 0
        self.moving = False
        self.altimeter = Altimeter()
        self._last = None
        self._restart()

    @staticmethod
    def good(fix, used):
        return bool(fix and fix["dim"] == 3 and used >= 5 and fix["speed_ms"] is not None
                    and fix["hdop"] is not None and fix["hdop"] <= 2.5
                    and (fix["err_h_m"] is None or fix["err_h_m"] <= 15))

    def _restart(self):
        self._anchor, self._path, self._pending = None, 0.0, 0.0
        self._recent = collections.deque(maxlen=5)        # (t, position, speed)
        self.moving = False

    def _shift_matches(self, first):
        """Has the position shifted as far as the speed claims (a bend allowed)?"""
        r = list(self._recent)[first:]
        path = sum((b[0] - a[0]) * (a[2] + b[2]) / 2 for a, b in zip(r, r[1:]))
        return distance_m(r[0][1], r[-1][1]) >= 0.4 * path

    def update(self, fix, used, t, pressure=None):
        step = Step()
        if self._last is not None and t - self._last > self.GAP_S:
            self._last = None
            self._restart()
            self.altimeter.gap()
        if not self.good(fix, used):
            return step
        here, speed, err = (fix["lat"], fix["lon"]), fix["speed_ms"], fix["err_h_m"] or 0.0
        dt = 0.0 if self._last is None else t - self._last
        self._path += dt * max(speed, self._recent[-1][2] if self._recent else speed)
        self._last = t
        if self._anchor is None:
            self._anchor = here
        d = distance_m(self._anchor, here)
        if d > 50 + 1.5 * self._path:
            self.jumps += 1
            self._restart()
            self._anchor = here
            self._recent.append((t, here, speed))
            return step
        self._recent.append((t, here, speed))
        was, speeds = self.moving, [r[2] for r in self._recent]
        if not was:
            self.moving = len(speeds) == 5 and sum(v >= self.MOVING_MS for v in speeds) >= 4 and self._shift_matches(0)
        elif all(v < self.STOPPED_MS for v in speeds[-3:]) or (max(speeds) < 3 and not self._shift_matches(0)):
            self.moving = False
        if self.moving:
            step.moving_s = dt
        else:
            step.stopped_s = dt
        # The decision comes a few readings late; put that time where it belongs.
        if self.moving and not was:
            late = t - dt - next(r[0] for r in self._recent if r[2] >= self.MOVING_MS)
            step.moving_s, step.stopped_s = step.moving_s + max(0, late), step.stopped_s - max(0, late)
        elif was and not self.moving and len(self._recent) >= 3:
            late = t - dt - self._recent[-3][0]
            step.stopped_s, step.moving_s = step.stopped_s + late, step.moving_s - late

        if d >= max(self.STEP_M, 2 * err):
            if (self.moving or was) and d < 0.5 * self._path:
                self.moving = False                       # wandered here, did not travel
                self._recent.clear()
            elif self.moving or was:
                step.dist += d
            elif speed >= self.MOVING_MS:
                self._pending += d                        # perhaps setting off: kept until that is sure
            self._anchor, self._path = here, 0.0
        elif was and not self.moving and d >= max(5.0, err):
            step.dist += d                                # the last stretch before stopping
            self._anchor, self._path = here, 0.0
        if self.moving:
            step.dist, self._pending = step.dist + self._pending, 0.0
        elif speed < self.MOVING_MS:
            self._pending = 0.0

        # A top speed must hold for three readings and show in the position.
        if self.moving and was and max(speeds[-3:]) <= self.TOP_MS and self._shift_matches(-3):
            step.top_ms = min(speeds[-3:])
        vdop = fix["vdop"]
        self.altimeter.update(fix["alt_m"] if vdop is not None and vdop <= 4 else None, pressure, t, self.moving, step)
        self.metres += step.dist
        self.climb += step.up
        return step


class Tracker:
    """Lives as long as the daemon. Holds the latest message, the last valid
    fix and the odometer - never a list of positions."""

    def __init__(self, run):
        self.msg, self.at, self.sky, self.sky_at = None, None, [], None
        self.last_fix = None
        self.pressure = None                              # (hPa, monotonic time measured)
        self.odometer = Odometer(run)

    def climate(self, reading, received):
        """The newest BME280 reading; `received` is when its message came."""
        ok = isinstance(reading, dict) and reading.get("ok") is True
        hpa, age = (_num(reading.get("pressure_hpa"), 300, 1100), _num(reading.get("age_s"), 0, 60)) if ok else (None, None)
        self.pressure = None if hpa is None or received is None else (hpa, received - (age or 0))

    def message(self, msg, mono, wall):
        """Returns the Step this message added."""
        self.msg, self.at = msg, mono
        fix = clean_fix(msg.get("fix")) if msg.get("state") == "fix" else None
        if fix:
            self.last_fix = {**fix, "at": int(wall), "used": _int(msg.get("used"), 0, 99) or 0}
        return self.odometer.update(fix, _int(msg.get("used"), 0, 99) or 0, mono, self.pressure)

    def sky_message(self, msg, mono):
        self.sky, self.sky_at = clean_sky(msg.get("sats")), mono

    def fresh(self, mono, link_ok):
        return bool(link_ok and self.at is not None and mono - self.at <= MESSAGE_FRESH_S)

    def public(self, mono, link_ok):
        return public_block(self.msg, self.fresh(mono, link_ok))

    def instruments(self, state):
        """Speed, course and altitude as a traveller wants them: standing still
        reads 0 without a course, and the altitude is the steadied one."""
        fix, o = self.last_fix if state == "fix" else None, self.odometer
        if not fix:
            return None
        speed, moving = fix["speed_ms"], o.moving
        steady = o.altimeter.alt if fix["alt_m"] is not None else None
        return {"moving": moving, "speed_ms": 0.0 if speed is not None and speed < Odometer.MOVING_MS and not moving else speed,
                "course_deg": fix["course_deg"] if moving else None,
                "alt_m": steady if steady is not None else fix["alt_m"],
                "alt_by": None if fix["alt_m"] is None else "satellites and pressure" if steady is not None and o.altimeter.fused else "satellites"}

    def private(self, mono, wall, link_ok, trips=None):
        state = self.public(mono, link_ok)["state"]
        o = self.odometer
        return {
            **({"trips": {**trips, "now": self.instruments(state), "filter": {
                "moving": o.moving, "jumps": o.jumps, "pressure": o.altimeter.fused, "altitude_ready": o.altimeter.alt is not None}}} if trips is not None else {}),
            "generated_at": int(wall), "state": state,
            "fix": self.last_fix if state == "fix" else None,
            "last_fix": self.last_fix,
            "sky": self.sky if state in TALKING and self.sky_at is not None and mono - self.sky_at <= 30 else [],
            "odometer": {"run": o.run, "metres": round(o.metres), "climb_m": round(o.climb), "moving": o.moving and state == "fix"},
        }


def write_private(directory, data, log_json=None):
    """`log_json`: the finished trips, already text (they rarely change).
    0640 for the web server's group if the service belongs to it, else
    readable by the service's own account only. Never wider, not even briefly."""
    path = os.path.join(directory, PRIVATE_FILE_NAME)
    tmp = f"{path}.tmp.{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        text = json.dumps(data)
        f.write(text if log_json is None else f'{text[:-1]}, "trip_log": {log_json}}}')
        try:
            os.fchown(f.fileno(), -1, grp.getgrnam(PRIVATE_GROUP).gr_gid)
            os.fchmod(f.fileno(), 0o640)
        except (OSError, KeyError):
            os.fchmod(f.fileno(), 0o600)
    os.replace(tmp, path)

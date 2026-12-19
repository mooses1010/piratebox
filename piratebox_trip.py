#!/usr/bin/env python3
"""Voyage Computer: trip accounting (2026-12-18, docs/VOYAGE-COMPUTER.md).

Runs inside piratebox_esp32_supervisor.py, which owns the receiver. All
measuring and filtering is piratebox_gnss.Odometer; this module only adds up
its steps, so every figure here shares one idea of what "moving" means.

Two meters may run at once and never feed each other:
  trip    started, paused and ended by the operator (admin page)
  voyage  follows the voyage Progression has in progress (its rules, its
          number), read from a small file the OLED daemon writes
Progression gets nothing from here. Its distance still comes from the
odometer alone, so starting or repeating trips earns nothing.

PRIVACY: no latitude, longitude, course history or place ever enters this
module. Kept are sums, extremes and an altitude-over-distance profile. The
file is 0640; what visitors may see is decided in includes/trip.php.
"""
import json
import logging
import os
import re

STATE_FILE = "/var/lib/piratebox-esp32/trips.json"
REQUEST_FILE = "/var/www/html/data/trip-request.json"        # written by the admin page
PANEL_FILE = "/run/piratebox-lcd/trip-request.json"          # written by the LCD program for its touch panel
PANEL_ACTIONS = ("start", "pause", "resume", "end")          # never "reset" or "clear"
VOYAGE_FILE = "/run/piratebox-sensors/voyage.json"           # written by the OLED daemon
STATUS_FILE = "/run/piratebox/status.json"                   # power, every 30 s
COUNTS_FILE = "/run/piratebox/progression-public.json"       # mesh node counts, every 30 s

ACTIONS = ("start", "pause", "resume", "end", "reset", "clear")
REQUEST_MAX_AGE_S = 120
LAYOVER_MAX_S = 12 * 3600      # switched off longer than this: the trip is over (same as voyages)
SAVE_MOVING_S, SAVE_STILL_S = 60, 600
PROFILE_POINTS, PROFILE_KEPT, PROFILE_STEP_M = 120, 40, 50.0
TRIPS_KEPT, VOYAGES_KEPT = 25, 25
TRIP_MIN_S = 60                # a shorter one is a mis-tap, not a record

log = logging.getLogger("piratebox_esp32_supervisor")


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def new_meter(mid, kind, wall):
    return {
        "id": mid, "kind": kind, "n": None, "started": int(wall), "ended": None, "how": None, "paused": False,
        "elapsed": 0.0, "moving": 0.0, "stopped": 0.0, "dist": 0.0, "up": 0.0, "down": 0.0, "top": 0.0,
        "hi": None, "lo": None, "profile": {"step": PROFILE_STEP_M, "points": []},
        "wh": 0.0, "battery_s": 0.0, "external_s": 0.0, "provisional": False,
        "env": {}, "mesh": None, "interruptions": 0,
    }


def add_step(m, step, warm):
    m["moving"] = max(0.0, m["moving"] + step.moving_s)
    m["stopped"] = max(0.0, m["stopped"] + step.stopped_s)
    m["dist"] += step.dist
    m["up"] += step.up
    m["down"] += step.down
    m["top"] = max(m["top"], step.top_ms or 0.0)
    if step.alt_m is None or not warm:
        return
    alt = round(step.alt_m, 1)
    m["hi"] = alt if m["hi"] is None else max(m["hi"], alt)
    m["lo"] = alt if m["lo"] is None else min(m["lo"], alt)
    p = m["profile"]
    if not p["points"] or m["dist"] - p["points"][-1][0] >= p["step"]:
        p["points"].append([round(m["dist"]), alt])
        if len(p["points"]) > PROFILE_POINTS:
            p["points"], p["step"] = p["points"][::2], p["step"] * 2


def finished(m, wall, how):
    """The record kept of a meter: rounded, with a coarser profile."""
    pts = m["profile"]["points"]
    while len(pts) > PROFILE_KEPT:
        pts = pts[:-1:2] + pts[-1:]
    out = {k: (round(v, 1) if isinstance(v, float) else v) for k, v in m.items() if k not in ("paused", "last", "profile")}
    return {**out, "ended": int(wall), "how": how, "profile": {"points": pts}}


def _read(path, limit=262144):
    try:
        with open(path, "rb") as f:
            d = json.loads(f.read(limit))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


class _Watched:
    """A small JSON file, parsed again only after it changed."""
    def __init__(self, path):
        self.path, self.key, self.data = path, None, None

    def changed(self):
        try:
            st = os.stat(self.path)
            key = (st.st_mtime_ns, st.st_ino)
        except OSError:
            key = None
        if key == self.key:
            return False
        self.key, self.data = key, _read(self.path) if key else None
        return True


def default_state():
    return {"v": 1, "next": 1, "trip": None, "voyage": None, "trips": [], "voyages": [], "voyage_at": None,
            "life": {"dist": 0.0, "up": 0.0, "down": 0.0, "moving": 0.0, "since": None},
            "records": {}, "last_request": None, "last": None}


METER_NUMBERS = ("id", "started", "elapsed", "moving", "stopped", "dist", "up", "down", "top", "wh", "battery_s", "external_s", "interruptions")


def valid(s):
    def meter(m):
        return (isinstance(m, dict) and all(_num(m.get(k)) for k in METER_NUMBERS) and isinstance(m.get("env"), dict)
                and all(isinstance(x, list) and len(x) == 2 and _num(x[0]) and _num(x[1]) for x in m["env"].values())
                and all(m.get(k) is None or _num(m[k]) for k in ("hi", "lo", "n", "mesh"))
                and isinstance(m.get("profile"), dict) and isinstance(m["profile"].get("points"), list)
                and all(isinstance(p, list) and len(p) == 2 and _num(p[0]) and _num(p[1]) for p in m["profile"]["points"]))
    return (isinstance(s, dict) and s.get("v") == 1 and _num(s.get("next"))
            and all(s.get(k) is None or (meter(s[k]) and _num(s[k]["profile"].get("step"))) for k in ("trip", "voyage"))
            and all(isinstance(s.get(k), list) and all(meter(m) for m in s[k]) for k in ("trips", "voyages"))
            and isinstance(s.get("life"), dict) and all(_num(s["life"].get(k)) for k in ("dist", "up", "down", "moving"))
            and isinstance(s.get("records"), dict) and all(isinstance(r, dict) and _num(r.get("v")) for r in s["records"].values())
            and (s.get("last") is None or (isinstance(s["last"], dict) and _num(s["last"].get("wall")) and _num(s["last"].get("mono")))))


class Computer:
    def __init__(self, boot, mono, wall, path=STATE_FILE, request=REQUEST_FILE, voyage=VOYAGE_FILE, status=STATUS_FILE, counts=COUNTS_FILE, panel=PANEL_FILE):
        self.path, self.boot = path, boot
        self.request, self.voyage_file = _Watched(request), _Watched(voyage)
        self.status, self.counts = _Watched(status), _Watched(counts)
        self.panel, self.panel_last = _Watched(panel), None
        self.ack = None
        self.warm_at = None                # altitude extremes wait for a steady reading
        self._power_at = None              # generated_at of the last power reading used
        self._moved_at = None
        self._log_json = None
        self.dirty = False
        self.state = self._load()
        self._resume(mono, wall)
        self.saved_at = mono
        self.mono = mono

    # -- keeping it

    def _load(self):
        for p in (self.path, self.path + ".previous"):
            if not os.path.exists(p):
                continue
            s = _read(p, 4 * 1024 * 1024)
            if valid(s):
                return {**default_state(), **s}
            log.warning("Trip file %s is damaged - set aside.", p)
            try:
                os.replace(p, p + ".damaged")
            except OSError:
                pass
        return default_state()

    def save(self, mono, wall):
        s = self.state
        s["last"] = {"wall": int(wall), "mono": round(mono, 1), "boot": self.boot}
        tmp = f"{self.path}.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
            with os.fdopen(fd, "w") as f:
                json.dump(s, f, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            if os.path.exists(self.path):
                os.replace(self.path, self.path + ".previous")
            os.replace(tmp, self.path)
            self.dirty = False
        except OSError as exc:
            log.warning("Could not save trips: %s", exc)
        self.saved_at = mono               # a full disk must not mean a write every second

    def _resume(self, mono, wall):
        """After a restart. Same boot: the missing time passed, unmeasured.
        New boot: the box was off; that time is not part of the trip."""
        last = self.state["last"]
        if last is None:
            return
        same = last.get("boot") == self.boot and mono >= last["mono"]
        for kind in ("trip", "voyage"):
            m = self.state[kind]
            if m is None:
                continue
            if same:
                if not m["paused"]:
                    m["elapsed"] += mono - last["mono"]
            else:
                m["interruptions"] += 1
                if kind == "trip" and wall - last["wall"] > LAYOVER_MAX_S:
                    self._finish("trip", last["wall"], "switched off")
        self.dirty = True

    # -- beginning and ending

    def _begin(self, kind, wall):
        m = new_meter(self.state["next"], kind, wall)
        self.state["next"] += 1
        self.state[kind] = m
        return m

    def _finish(self, kind, wall, how):
        m, self.state[kind] = self.state[kind], None
        rec = finished(m, wall, how)
        kept, limit = ("trips", TRIPS_KEPT) if kind == "trip" else ("voyages", VOYAGES_KEPT)
        self.state[kept] = (self.state[kept] + [rec])[-limit:]
        for name in ("dist", "moving", "up"):
            self._record(name, rec[name], wall)
        self._log_json = None
        self.dirty = True
        return rec

    def _record(self, name, value, wall):
        old = self.state["records"].get(name)
        if value is not None and (value > 0 or name == "hi") and (old is None or value > old["v"]):
            self.state["records"][name] = {"v": round(value, 1), "t": int(wall)}
            self._log_json = None

    def command(self, action, mono, wall):
        """Returns (done, what to tell the operator)."""
        t = self.state["trip"]
        if action == "start":
            if t is not None:
                return False, "A trip is already in progress."
            self._begin("trip", wall)
            answer = "Trip started."
        elif action == "clear":
            self.state.update(trips=[], voyages=[], records={})
            self.state["life"] = {**default_state()["life"], "since": int(wall)}
            self._log_json = None
            for p in (self.path + ".previous", self.path + ".damaged", self.path + ".previous.damaged"):
                try:
                    os.unlink(p)
                except OSError:
                    pass
            self.save(mono, wall)          # twice, so that no old copy is left behind
            answer = "Trip history deleted."
        elif action not in ACTIONS:
            return False, "Unknown request."
        elif t is None:
            return False, "No trip is in progress."
        elif action == "pause":
            if t["paused"]:
                return False, "The trip is already paused."
            t["paused"] = True
            answer = "Trip paused."
        elif action == "resume":
            if not t["paused"]:
                return False, "The trip is not paused."
            t["paused"] = False
            answer = "Trip resumed."
        elif action == "reset":
            paused = t["paused"]
            self._begin("trip", wall)["paused"] = paused
            answer = "Trip set back to zero."
        else:
            if t["elapsed"] < TRIP_MIN_S:
                self.state["trip"] = None
                answer = "Trip ended. It lasted less than a minute, so it was not kept."
            else:
                self._finish("trip", wall, "ended")
                answer = "Trip ended and saved."
        self.save(mono, wall)
        return True, answer

    def _requests(self, mono, wall):
        return self._panel_request(mono, wall) | self._web_request(mono, wall)

    def _panel_request(self, mono, wall):
        """From the buttons on the box. The LCD program waits eight seconds for
        the answer, so anything older than ten is not carried out any more."""
        if not self.panel.changed() or not self.panel.data:
            return False
        r = self.panel.data
        rid, action = r.get("id"), r.get("action")
        if not (isinstance(rid, str) and re.fullmatch(r"[0-9a-f]{8,32}", rid)) or rid == self.panel_last:
            return False
        if not _num(r.get("at")) or abs(wall - r["at"]) > 10:
            return False
        self.panel_last = rid
        ok, text = self.command(action, mono, wall) if action in PANEL_ACTIONS else (False, "Not from this panel.")
        self.ack = {"id": rid, "ok": ok, "text": text}
        return True

    def _web_request(self, mono, wall):
        if not self.request.changed() or not self.request.data:
            return False
        r = self.request.data
        rid = r.get("id")
        if not (isinstance(rid, str) and re.fullmatch(r"[0-9a-f]{8,32}", rid)) or rid == self.state["last_request"]:
            return False
        if not _num(r.get("at")) or abs(wall - r["at"]) > REQUEST_MAX_AGE_S:
            return False                   # left over from earlier: never act on it later
        self.state["last_request"] = rid
        ok, text = self.command(r.get("action"), mono, wall)
        self.ack = {"id": rid, "ok": ok, "text": text}
        return True

    def _follow_voyage(self, wall):
        """Progression decides what a voyage is. A missing file means its
        daemon is not running: hold the meter, decide nothing."""
        self.voyage_file.changed()
        v = self.voyage_file.data
        m = self.state["voyage"]
        if v is None:
            if m is not None:
                m["paused"] = True
            return
        at = v.get("at") if _num(v.get("at")) else None
        if m is not None and at != self.state["voyage_at"]:
            if m["n"] is None:             # never became a voyage
                self.state["voyage"] = None
                self.dirty = True
            else:
                self._finish("voyage", wall, "ended")
            m = None
        if at is None:
            return
        if m is None:
            m, self.state["voyage_at"] = self._begin("voyage", wall), at
            self.dirty = True
        if _num(v.get("n")):
            m["n"] = int(v["n"])
        m["paused"] = v.get("sailing") is not True

    # -- each second

    def tick(self, mono, wall, steps, climate=None):
        """`steps`: what the odometer added since the last call. True when
        the operator asked for something, so the answer is published at once."""
        dt, self.mono = max(0.0, mono - self.mono), mono
        s = self.state
        s["life"]["since"] = s["life"]["since"] or int(wall)
        self._follow_voyage(wall)
        running = [m for m in (s["trip"], s["voyage"]) if m is not None and not m["paused"]]
        for m in running:
            m["elapsed"] += dt
        for step in steps:
            if step.alt_m is not None:
                self.warm_at = self.warm_at if self.warm_at is not None else mono + 60
            warm = self.warm_at is not None and mono >= self.warm_at
            for m in running:
                add_step(m, step, warm)
            life = s["life"]
            for k, v in (("dist", step.dist), ("up", step.up), ("down", step.down), ("moving", step.moving_s)):
                life[k] = max(0.0, life[k] + v)
            if step.dist:
                self._moved_at, self.dirty = mono, True
                if warm:
                    self._record("hi", step.alt_m, wall)
            self._record("top", step.top_ms, wall)
        if running:
            self._power(running)
            self._environment(running, climate)
            self._mesh(running)
            self.dirty = True
        asked = self._requests(mono, wall)
        every = SAVE_MOVING_S if self._moved_at is not None and mono - self._moved_at < 120 else SAVE_STILL_S
        if self.dirty and mono - self.saved_at >= every:
            self.save(mono, wall)
        return asked

    def _power(self, running):
        """Energy out of the battery, from the UPS HAT's calculated power. Its
        current sensor is not calibrated against a meter, so this is an
        estimate wherever it is shown."""
        if not self.status.changed() or not self.status.data:
            return
        d = self.status.data
        ups, at = d.get("ups") or {}, d.get("generated_at")
        if not _num(at) or ups.get("monitor") != "AVAILABLE":
            self._power_at = None
            return
        dt = at - self._power_at if self._power_at is not None and 0 < at - self._power_at <= 90 else 0
        self._power_at = at
        source = (ups.get("inferred") or {}).get("power_source")
        watts = (ups.get("derived") or {}).get("battery_power_w")
        for m in running:
            part = min(dt, m["elapsed"])
            if source == "battery" and _num(watts):
                m["battery_s"] += part
                m["wh"] += abs(watts) * part / 3600
                m["provisional"] = m["provisional"] or (ups.get("calibration") or {}).get("provisional") is not False
            elif source == "external":
                m["external_s"] += part

    @staticmethod
    def _environment(running, climate):
        if not isinstance(climate, dict) or climate.get("ok") is not True:
            return
        for key, name in (("t", "temp_c"), ("h", "humidity_pct"), ("p", "pressure_hpa")):
            v = climate.get(name)
            if _num(v):
                for m in running:
                    old = m["env"].get(key)
                    m["env"][key] = [v, v] if old is None else [min(old[0], v), max(old[1], v)]

    def _mesh(self, running):
        if not self.counts.changed() or not self.counts.data:
            return
        counts = self.counts.data.get("trip_nodes")
        for m in running if isinstance(counts, dict) else ():
            n = counts.get(str(m["id"]))
            if _num(n):
                m["mesh"] = max(int(n), m["mesh"] or 0)

    # -- what others read

    def view(self):
        """For gnss-private.json, together with log_json()."""
        s = self.state
        tidy = lambda m: None if m is None else {k: (round(v, 1) if isinstance(v, float) else v) for k, v in m.items()}  # noqa: E731
        return {"trip": tidy(s["trip"]), "voyage": tidy(s["voyage"]), "life": tidy(s["life"]), "ack": self.ack, "panel": True,
                "saved_at": (s["last"] or {}).get("wall")}

    def log_json(self):
        """Finished trips and records, newest first; text, rebuilt only on change."""
        if self._log_json is None:
            s = self.state
            self._log_json = json.dumps({"trips": s["trips"][::-1], "voyages": s["voyages"][::-1], "records": s["records"]})
        return self._log_json


# --- For small displays -------------------------------------------------------

UNITS_FILE = "/var/www/html/data/travel-units.json"
UNITS = {       # distance: name, metres; speed: name, per m/s; height: name, per metre
    "metric": (("km", 1000.0), ("km/h", 3.6), ("m", 1.0)),
    "imperial": (("mi", 1609.344), ("mph", 2.236936), ("ft", 3.28084)),
    "nautical": (("nmi", 1852.0), ("kn", 1.943844), ("ft", 3.28084)),
}


def units(temp_unit="C", path=None):
    """The operator's travel units; without a choice they go with C or F."""
    u = (_read(path or UNITS_FILE) or {}).get("unit")
    return u if u in UNITS else "imperial" if temp_unit == "F" else "metric"


def current(trips):
    """The meter worth showing: the operator's own trip, else a voyage."""
    trips = trips if isinstance(trips, dict) else {}
    if isinstance(trips.get("trip"), dict):
        return trips["trip"]
    v = trips.get("voyage")
    return v if isinstance(v, dict) and (v.get("n") or v.get("dist", 0) >= 100) else None


def distance_text(metres, unit):
    name, per = UNITS[unit][0]
    v = metres / per
    return f"{v:.2f}{name}" if v < 10 else f"{v:.1f}{name}" if v < 1000 else f"{v:.0f}{name}"


def clock_text(seconds):
    m = int(seconds // 60)
    return f"{m // 60}:{m % 60:02d}"


def lcd_lines(trips, unit="metric"):
    """Four lines of exactly 20 plain characters for a 20x4 character LCD.
    None is installed (2026-12-18); see docs/VOYAGE-COMPUTER.md. No place."""
    now = (trips or {}).get("now") or {}
    m = current(trips)
    (_, _), (sname, sper), (hname, hper) = UNITS[unit]
    speed, course, alt = now.get("speed_ms"), now.get("course_deg"), now.get("alt_m")
    points = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    left = "--" if speed is None else f"{speed * sper:.0f} {sname}"
    right = "" if course is None else f"{points[int((course + 22.5) % 360 // 45)]} {course:03.0f}"
    lines = [f"{left:<12}{right:>8}"]
    if m is None:
        lines += ["No trip running", "", f"Alt {alt * hper:.0f} {hname}" if alt is not None else ""]
    else:
        title = "VOYAGE" if m["kind"] == "voyage" else "TRIP"
        if m["paused"]:
            title += " PAUSED"
        lines += [f"{title:<12}{distance_text(m['dist'], unit):>8}",
                  f"{'Time ' + clock_text(m['elapsed']):<11}{'Mov ' + clock_text(m['moving']):>9}",
                  f"{'Alt ' + (f'{alt * hper:.0f}{hname}' if alt is not None else '--'):<11}{'Up ' + f'{m["up"] * hper:.0f}{hname}':>9}"]
    return [x[:20].ljust(20) for x in lines]

#!/usr/bin/env python3
"""Flair for the OLED (docs/OLED-FLAIR.md): what plays when.

piratebox_oled_daemon.py goes on deciding what the OLED is FOR at any moment, by
its own unchanged rules: emergency, fault, warnings, status pages, character. A
Stage only decides how that looks, and may let a short show finish first. With
the level "normal" a Stage does nothing at all.

Nothing here gives XP, rolls the dice of the progression or writes its files.
"""
import base64
import collections
import json
import logging
import math
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageChops  # noqa: E402

import piratebox_oled_acts as acts  # noqa: E402
import piratebox_oled_art as art  # noqa: E402
import piratebox_oled_pages as pages  # noqa: E402
from piratebox_oled_art import H, ON, W, Canvas, mix, pose, smooth  # noqa: E402
from piratebox_oled_screen import Glass, pack  # noqa: E402

log = logging.getLogger("piratebox-oled.flair")
SETTINGS = "/var/www/html/data/oled.json"
ASK = "/var/www/html/data/oled-ask.json"            # {"at": time, "play": key}: the admin page
KEPT = "/var/lib/piratebox-oled/flair.json"         # choice made at the keypad, and what has been seen
STATE = "/run/piratebox-sensors/oled-flair.json"
MIRROR = "/run/piratebox-sensors/oled-now"          # the 1024 bytes on the glass
ASKED_FOR_S = 20.0
KEEP_EVERY_S = 1800.0
LEVELS = ("normal", "flair", "max")
CHOICES = {"level": LEVELS, "often": ("rare", "sometimes", "often"), "speed": ("slow", "normal", "fast"), "light": ("auto", "soft", "full")}
SWITCHES = ("acts", "scenes", "events", "props", "pages", "turns", "duet", "quiet", "calm", "saver")
DEFAULTS = {"level": "normal", "often": "sometimes", "speed": "normal", "light": "auto", **{k: True for k in SWITCHES}, "at": ""}
ONBOARD = ("level", "often")                        # what the keypad may change
FPS = {"flair": 8.0, "max": 12.0}
SPEED = {"slow": 0.75, "normal": 1.0, "fast": 1.35}
REST = {"flair": (8.0, 16.0), "max": (2.5, 6.0)}    # the living face between two activities
OFTEN = {"rare": 2.2, "sometimes": 1.0, "often": 0.5}
MIXED = {"flair": {"act": 60, "scene": 24, "card": 16}, "max": {"act": 48, "scene": 38, "card": 14}}
BUS_SHARE = 0.35                                    # of I2C bus 1: the battery monitor and the clock live there too
PLAIN_ONLY = ("mode_transition", "silly_toggle_banner", "status_check_banner")


def read_json(path, limit=256 * 1024):
    try:
        with open(path, "rb") as f:
            d = json.loads(f.read(limit))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def write_json(path, data, mode=0o644):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def settings(raw):
    """The admin page's file, every value checked again. Missing or broken means Normal."""
    s, raw = dict(DEFAULTS), raw if isinstance(raw, dict) else {}
    for k, allowed in CHOICES.items():
        if isinstance(raw.get(k), str) and raw[k] in allowed:
            s[k] = raw[k]
    for k in SWITCHES:
        if isinstance(raw.get(k), bool):
            s[k] = raw[k]
    at = raw.get("at")
    if isinstance(at, str) and len(at) <= 32 and all(c in "0123456789abcdef" for c in at):
        s["at"] = at
    return s


# --- Facts ----------------------------------------------------------------------------------------------

NOTHING = {"now": 0.0, "night": False, "late": False, "part": "day", "temp": None, "unit": "C", "sky": None, "sky_words": "", "windy": False, "weather_at": None, "guests": None,
           "mesh": None, "heard": None, "stations": 0, "moving": False, "course": None, "moon": None, "moon_name": "", "level": 1, "title": "", "name": "", "xp": None, "to_next": 0.0, "xp_left": None,
           "days": None, "voyages": 0, "orders": [], "orders_done": 0, "traits": {}, "sunrise": None, "sunset": None, "season": None, "lux": None, "flow": None, "percent": None, "low": False,
           "fix": None, "sats": None, "trip": None, "voyage": None, "sync": None, "sleeping": False, "sleeping_now": False, "cpu_c": None}


def sky_of(words):
    w = (words or "").lower()
    for sky, keys in (("storm", ("thunder", "squall")), ("snow", ("snow", "sleet", "flurr", "blizzard", "ice pellet")), ("rain", ("rain", "drizzle", "shower")), ("fog", ("fog", "mist", "haze", "smoke")),
                      ("cloud", ("cloud", "overcast")), ("clear", ("clear", "sunny", "fair"))):
        if any(k in w for k in keys):
            return sky
    return None


class Senses:
    """What the character may know. Real reports only, the same ones the LCD
    reads; old or missing means None. The place is used for sunrise and sunset
    and goes no further."""

    def __init__(self, gather=None, wall=time.time):
        self.wall, self._gather, self.d, self.at = wall, gather, None, -1e9
        self.sun, self.sun_at = {}, -1e9

    def look(self, now):
        if abs(now - self.at) < 9:
            return self.d
        self.at = now
        try:
            if self._gather is None:
                import piratebox_lcd_pages
                self._gather = piratebox_lcd_pages.gather
            self.d = self._gather()
        except Exception as exc:  # noqa: BLE001 - a missing report or module is no reason to stop
            if self.d is not None or self._gather is None:
                log.warning("Reports for Flair not readable (%s): the character knows less.", exc)
            self.d, self._gather = None, self._gather or (lambda: None)
        return self.d

    def facts(self, **daemon):
        """`daemon`: what the OLED program already knows itself."""
        now = self.wall()
        f = NOTHING | {"now": now}
        d = self.look(now)
        if d is not None:
            try:
                f |= self._read(d, now)
            except Exception as exc:  # noqa: BLE001 - one odd report must not silence the rest for good
                log.warning("A report could not be understood (%s).", exc)
        try:
            from piratebox_lcd_shows import moon_phase, season
            f["moon"], f["moon_name"] = moon_phase(now)
            f["season"] = season(time.localtime(now))
        except Exception:  # noqa: BLE001
            pass
        f |= {k: v for k, v in daemon.items() if v is not None}
        hour = time.localtime(now).tm_hour
        f["part"] = "morning" if 5 <= hour < 11 else "day" if hour < 17 and hour >= 11 else "evening" if 17 <= hour < 22 else "night"
        f["late"] = hour >= 22 or hour < 6
        f["night"] = not f["sunrise"] <= now < f["sunset"] if f["sunrise"] and f["sunset"] else hour >= 20 or hour < 6
        return f

    def _read(self, d, now):
        from piratebox_lcd_pages import STATUS_STALE_S, WEATHER_OLD_S, battery, get
        num = lambda src, *path: get(src, *path, kind=float)  # noqa: E731
        pct, _, flow = battery(d)
        out = {"unit": d["temp_unit"], "moving": d["moving"], "course": num(d["fix"], "course_deg"), "flow": flow, "percent": pct, "cpu_c": num(d["sys"], "cpu_c"),
               "guests": num(d["status"], "wifi_clients"), "low": get(d["status"], "power", "undervoltage_now") is True}
        g = get(d["esp"], "sensors", "gnss", kind=dict) or {}
        if g.get("ok") is True:
            out |= {"fix": g.get("state") == "fix", "sats": num(g, "used")}
        if now - self.sun_at > 1800 or now < self.sun_at:
            from piratebox_lcd_gauges import sun_times
            lat, lon = num(d["field"], "location", "lat"), num(d["field"], "location", "lon")
            if lat is not None and lon is not None and abs(lat) <= 89 and abs(lon) <= 180:
                self.sun, self.sun_at = sun_times(lat, lon, now), now
        if self.sun and time.localtime(self.sun["sunrise"])[:3] == time.localtime(now)[:3]:
            out |= self.sun
        trips = d["trips"] if isinstance(d.get("trips"), dict) else {}
        if trips:                                               # the Voyage Computer is there and reporting
            out |= {"trip": isinstance(trips.get("trip"), dict), "voyage": isinstance(trips.get("voyage"), dict)}
        obs = get(d["weather"], "observation", kind=dict) or {}
        at = num(obs, "at")
        if at is not None and 0 <= now - at + 600 <= WEATHER_OLD_S:
            words = get(obs, "text", kind=str) or ""
            speed = num(obs, "wind_kmh") or (num(obs, "wind_ms") or 0) * 3.6 or (num(obs, "wind_mph") or 0) * 1.609
            out |= {"temp": num(obs, "temp_c"), "sky": sky_of(words), "sky_words": words[:40], "weather_at": at, "windy": "wind" in words.lower() or "breezy" in words.lower() or speed >= 35}
        last = get(d["field"], "last_session", kind=dict) or {}
        if last.get("result") == "complete" and (num(last, "bytes") or 0) >= 1e5:
            out["sync"] = num(last, "ended_at")
        p = d["prog"]
        if p is not None:
            ship, counted = get(p, "ship", kind=dict) or {}, num(p, "mesh_counts_at")
            fresh = counted is not None and abs(now - counted) <= STATUS_STALE_S
            xp, nxt = num(p, "xp", "total"), num(p, "xp", "next_level_at")
            heard = num(p, "mesh_counts", "heard_24h") if fresh else None
            out |= {"level": int(num(p, "xp", "level") or 1), "title": get(p, "title", kind=str) or "", "name": get(p, "device", "name", kind=str) or "", "xp": None if xp is None else int(xp),
                    "to_next": num(p, "xp", "progress_fraction") or 0.0, "xp_left": None if None in (xp, nxt) else int(nxt - xp), "days": (num(p, "stats", "lifetime_uptime_seconds") or 0) / 86400,
                    "voyages": num(ship, "voyage_count") or 0, "orders_done": num(ship, "orders_done") or 0, "heard": heard, "stations": max(heard or 0, num(ship, "records", "stations", "v") or 0),
                    "mesh": num(p, "mesh_radio", "packets_1h") if fresh else None,
                    "orders": [o for o in get(ship, "orders", kind=list) or [] if isinstance(o, dict) and o.get("name") and o.get("text")]}
        return out


def free(need, f):
    """Is an item unlocked? Earned by what PirateBox really did; nothing to farm."""
    if need is None:
        return True
    kind, n = need
    if kind == "season":
        return f["season"] == n
    return (f[{"level": "level", "mesh": "stations", "orders": "orders_done", "voyages": "voyages", "days": "days"}[kind]] or 0) >= n


NEEDS = {"level": "level {}", "mesh": "{} stations heard", "orders": "{} orders done", "voyages": "{} voyages", "days": "{} days on watch", "season": "in season"}


# --- From one picture to the next ---------------------------------------------------------------------------

_order = random.Random(7)
_GRAIN = Image.new("L", (W, H))
_GRAIN.putdata([_order.randrange(1, 255) for _ in range(W * H)])
_LEAN = Image.new("L", (W, H))
_LEAN.putdata([1 + int((x + y * 0.9) / (W + H * 0.9) * 250) for y in range(H) for x in range(W)])


def _mask(shape):
    """New where the shape is lit."""
    def turn(old, new, k):
        m = Canvas()
        shape(m, k)
        return Image.composite(new, old, m.img)
    return turn


def _threshold(table):
    return lambda old, new, k: Image.composite(new, old, table.point(lambda v, n=int(k * 256): 255 if v <= n else 0).convert("1"))


def _slide(dx, dy):
    def turn(old, new, k):
        k, out = smooth(k), Image.new("1", (W, H))
        out.paste(old, (round(-dx * W * k), round(-dy * H * k)))
        out.paste(new, (round(dx * W * (1 - k)), round(dy * H * (1 - k))))
        return out
    return turn


def _wave(old, new, k):
    m = Canvas()
    edge = mix(-14, W + 14, k)
    pts = [(edge + 7 * math.sin(y * 0.2 + k * 9), y) for y in range(0, H + 4, 4)]
    m.poly([(-20, 0)] + pts + [(-20, H)], ON)
    img = Image.composite(new, old, m.img)
    Canvas(img).line(pts, 2)
    return img


def _lids(old, new, k):
    """The OLED itself blinks."""
    a = abs(2 * k - 1)
    img = (old if k < 0.5 else new).copy()
    c, h = Canvas(img), H / 2 * (1 - a)
    c.box(0, 0, W, h, art.OFF, art.OFF).box(0, H - h, W, h + 1, art.OFF, art.OFF)
    if 0.04 < a < 0.96:
        c.line([(0, h), (W, h)]).line([(0, H - h), (W, H - h)])
    return img


def _curtain(old, new, k):
    k = smooth(k)
    out = new.copy()
    half = round(64 * k)
    out.paste(old.crop((0, 0, 64, H)), (-half, 0))
    out.paste(old.crop((64, 0, W, H)), (64 + half, 0))
    if 0 < half < 64:
        Image.Image.paste(out, new.crop((64 - half, 0, 64 + half, H)), (64 - half, 0))
    return out


TURNS = {
    "iris": ("Iris", _mask(lambda m, k: m.disc(64, 32, 74 * smooth(k)))), "porthole": ("Porthole", lambda old, new, k: _ring(old, new, k)), "wave": ("A wave", _wave), "left": ("Slide", _slide(1, 0)), "up": ("Rising tide", _slide(0, 1)),
    "down": ("Sinking", _slide(0, -1)), "blinds": ("Shutters", _mask(lambda m, k: [m.box(0, y, W, 8 * k, ON, ON) for y in range(0, H, 8) if k > 0.1])), "planks": ("Planks", _mask(lambda m, k: [m.box(0 if i % 2 else W * (1 - k), i * 8, W * k, 8, ON, ON) for i in range(8) if k > 0.02])),
    "dissolve": ("Dissolve", _threshold(_GRAIN)), "diagonal": ("Diagonal", _threshold(_LEAN)), "curtain": ("Curtain", _curtain), "clock": ("Clock hand", _mask(lambda m, k: m.d.pieslice((-40, -72, 168, 136), -90, -90 + 360 * min(0.999, k), fill=ON))), "lids": ("Eyelids", _lids),
}
CALM_TURNS = ("left", "up", "iris", "lids", "curtain", "wave")


def _ring(old, new, k):
    r = 74 * (1 - smooth(k))
    m = Canvas()
    m.disc(64, 32, r)
    img = Image.composite(old, new, m.img)
    if 3 < r < 70:
        Canvas(img).ring(64, 32, r, 2)
    return img


# --- One show on the glass ------------------------------------------------------------------------------------

MOODS = {"morning": ("sleepy", "waking", "content", "beam", "curious"), "day": ("idle", "content", "curious", "smug", "focus", "thinking"), "evening": ("content", "peaceful", "wistful", "dreamy", "idle", "smug"),
         "night": ("watchful", "sleepy", "dreamy", "peaceful", "idle")}
TRAITS = {"sociability": ("beam", "wink"), "vigilance": ("watchful", "focus"), "resilience": ("determined", "salty"), "wanderlust": ("dreamy", "curious"), "attunement": ("thinking", "skeptical")}


def moods(f):
    """Expressions that suit this hour. The everyday smile is one of many."""
    out = list(MOODS[f["part"]])
    out += ["beam", "happy", "grin", "excited"] if f["guests"] else ["bored", "curious", "wistful", "whistle"]
    if f["moving"]:
        out += ["determined", "awe", "excited"]
    if f["flow"] == "discharging":
        out += ["determined", "watchful"]
    elif f["flow"] == "charging":
        out += ["content", "peaceful"]
    if f["low"]:
        out += ["worried", "gulp"]
    if f["temp"] is not None and f["temp"] < 3:
        out += ["gulp"]
    if f["sky"] in ("rain", "storm"):
        out += ["wistful", "skeptical"]
    for k, v in (f["traits"] or {}).items():
        if k in TRAITS and isinstance(v, (int, float)) and v >= 0.6:
            out += TRAITS[k]
    return out


class Cast:
    """What a maker of shows is handed."""

    def __init__(self, rng, big, f, look, dress=()):
        self.rng, self.big, self.f, self.look, self.dress = rng, big, f, look, dress

    def able(self, shelf):
        need = lambda v: v[2] if isinstance(v, tuple) else v.need  # noqa: E731
        return [k for k, v in shelf.items() if free(need(v), self.f)]


def resting(a, secs):
    """Nothing in particular: the face as it lives, its mood wandering."""
    beats, t, last = [], 0.0, None
    while t < secs:
        n = a.rng.uniform(2.0, 4.5)
        what = a.rng.choice([m for m in moods(a.f) if m != last and m in art.EXP])
        last = what
        beats.append((n, [what, {"px": a.rng.uniform(-0.5, 0.5), "x": a.rng.uniform(-5, 5)}], 0.45))
        t += n
    return acts.film(beats, worn=a.dress)


def reply(face, text=""):
    """An answer to a button or to the LCD."""
    def over(c, t, p):
        if face == "heart":
            for s in (-1, 1):
                art.heart(c, 64 + s * 52, 26, 7 + art.wobble(t, 0.9, 1.5))
        if text:
            c.fit(64, 53, text, (9,))
    name = "love" if face == "heart" else face if face in art.EXP else "idle"
    return acts.Show(15.0, None, lambda t: [name, {"y": -5 if text else 0}], None, over)


class Running:
    """A show or a page, begun."""

    def __init__(self, key, show, begin, look=None, whole=False):
        self.key, self.show, self.begin, self.look, self.whole = key, show, begin, look, whole
        self.asked = False                          # by the operator, from the gallery or a menu

    def over(self, now, speed):
        return (now - self.begin) * speed >= self.show.secs


class Stage:
    def __init__(self, clock=time.monotonic, rng=None, senses=None, files=True):
        self.clock, self.rng, self.senses, self.files = clock, rng or random.Random(), senses or Senses(), files
        self.glass = None
        self.s = settings(None)
        self.choice, self.over_at, self.kept_dirty, self.kept_at = {}, None, False, clock()
        self.seen = {}                              # key -> day first seen
        self.settings_at = self.ask_at = None
        self.f = dict(NOTHING)
        self.level, self.why = "normal", ""
        self.tier, self.alert_until, self.alerted = "ok", -1e9, -1e9
        self.cur = None                             # Running
        self.turn = None                            # (name, old picture, begin, length)
        self.last_pose = self.from_pose = None
        self.image = None
        self.queue = collections.deque(maxlen=6)    # (time, key, make(a) -> Show): real events, in order
        self.asked = None                           # (key, make): play now, whatever the level
        self.duet = None                            # (name, until)
        self.fresh = []                             # just unlocked: shown next
        self.recent, self.turned = collections.deque(maxlen=24), collections.deque(maxlen=5)
        self.rested = False
        self.done = collections.deque(maxlen=12)    # daemon renders already turned into a show
        self.watch, self.cool, self.bell = None, {}, None
        self.blink_at, self.gaze, self.gaze_until = 0.0, (0, 0), 0.0
        self.look_key, self.look_until = "classic", -1e9
        self.dress, self.dress_until = (), -1e9
        self.waits = False                          # a show is still running although a page is due
        self.interlude_until = None
        self.broken = set()
        self.drawn_s = self.drawn = self.late = 0
        self.began, self.mirrored, self.reported = clock(), -1e9, -1e9
        self.window = (clock(), 0, 0, 0.0, 0.0)     # for "pictures per second" and the like
        self.rates = {}
        if files:
            kept = read_json(KEPT) or {}
            self.kept = kept
            if isinstance(kept.get("seen"), dict):
                self.seen = {k: v for k, v in kept["seen"].items() if isinstance(k, str) and isinstance(v, str)}

    # -- settings, level

    def configure(self):
        """Once per tick: the admin page's file, the keypad's choice, a request to play."""
        s = settings(read_json(SETTINGS)) if self.files else self.s
        if self.files and s["at"] != self.over_at:          # saved since: the admin page counts again
            first, self.over_at = self.over_at is None, s["at"]
            kept = self.kept if first and self.kept.get("over") == s["at"] else {}
            self.choice = self._valid(kept.get("choice"))
            self.kept_dirty |= not first
        self.s = s | self.choice
        ask = read_json(ASK) if self.files else None
        at = ask.get("at") if ask else None
        if isinstance(at, (int, float)) and at != self.ask_at:
            if abs(time.time() - at) < ASKED_FOR_S:
                self.play(ask.get("play"))
            self.ask_at = at

    @staticmethod
    def _valid(choice):
        return {k: v for k, v in (choice if isinstance(choice, dict) else {}).items() if k in ONBOARD and v in CHOICES[k]}

    def choose(self, choice):
        """From the keypad; holds over restarts, until the admin page is saved again."""
        self.choice = self.choice | self._valid(choice)
        self.s = self.s | self.choice
        self.kept_dirty, self.kept_at, self.reported = True, -1e9, -1e9
        self.keep()

    def keep(self, last=False):
        if not (self.files and self.kept_dirty) or (not last and self.clock() - self.kept_at < KEEP_EVERY_S):
            return
        self.kept_at, self.kept_dirty = self.clock(), False
        try:
            write_json(KEPT, {"over": self.over_at or "", "choice": self.choice, "seen": self.seen}, 0o640)
        except OSError as exc:
            log.warning("Flair's small memory could not be written (%s).", exc)

    def _level(self, tier, alert):
        """(what may be shown now, why not more)"""
        f, want = self.f, self.s["level"]
        if tier in ("emergency", "fault"):
            return "normal", "emergency" if tier == "emergency" else "a service or the status report is missing"
        if alert or (f["percent"] is not None and f["percent"] < 25 and f["flow"] == "discharging"):
            return "normal", "low battery"
        if f["cpu_c"] is not None and f["cpu_c"] >= 80:
            return "normal", "the Pi is hot"
        return want, ""

    # -- one tick of the daemon

    def tick(self, tier, silly, sleeping, alert=False, **known):
        """Before the daemon chooses its page. -> may the Stage draw?"""
        now = self.clock()
        self.configure()
        self.silly, self.f = silly, self.senses.facts(sleeping=sleeping, **known)
        before, was_tier = self.level, self.tier
        self.level, self.why = self._level(tier, alert)
        self.tier = tier
        if tier in ("emergency", "fault") or alert:
            self.clear()
        elif tier == "warning" and was_tier != "warning":       # decoration ends at once, the warning is read first
            self.cur = None if self.cur and not self.cur.whole else self.cur
            if now - self.alerted > 600:
                self.alert_until, self.alerted = now + 7, now
        if before == "normal" and self.level != "normal":
            self.clear()
            self.greet = True
        self.notice(now)
        self.keep()
        return self.on

    greet = False
    silly = False

    @property
    def on(self):
        """Normal gives the glass away only for something played by hand, as long as that lasts."""
        playing = self.cur is not None and self.cur.asked and not self.cur.over(self.clock(), SPEED[self.s["speed"]])
        return self.level != "normal" or ((self.asked is not None or playing) and self.tier in ("ok", "warning") and self.why == "")

    def clear(self):
        """Something else has the glass."""
        self.cur = self.turn = self.asked = self.duet = self.interlude_until = None
        self.queue.clear()
        self.waits = False

    def pace(self, seconds, phase):
        """How much of a tick counts for the daemon's page cadence."""
        if not self.on or self.level == "normal":
            return seconds
        if self.waits:
            return 0.0
        return seconds * {"personality": {"flair": 0.75, "max": 0.5}, "rotation": {"flair": 1.0, "max": 1.6}}.get(phase, {}).get(self.level, 1.0)

    def interlude(self, begins):
        """With Silly Mode off: the character's turn after a round of pages."""
        if self.level == "normal" or not self.s["quiet"] or not (self.s["acts"] or self.s["scenes"]):
            self.interlude_until = None
        elif begins:
            self.interlude_until = self.clock() + {"flair": 24.0, "max": 42.0}[self.level]
        elif self.interlude_until is not None and self.clock() >= self.interlude_until:
            self.interlude_until = None
        return self.interlude_until is not None

    def contrast(self, target, tier, base=None):
        """The light setting on top of the room-light rule; a warning or emergency keeps its own."""
        if tier != "ok" or self.s["light"] == "auto":
            return min(target, 170) if tier == "ok" and self.level != "normal" and self.s["saver"] and self.f["flow"] == "discharging" else target
        return 255 if self.s["light"] == "full" else max(10, min(target, 90))

    # -- what happened

    COOL = {"charger": 600, "unplugged": 600, "fix": 1800, "cast-off": 60, "anchored": 60, "sync": 3 * 3600, "sunrise": 3600, "sunset": 3600, "guest": 180, "farewell": 600, "low-supply": 4 * 3600, "bell": 1500, "hello": 6 * 3600}

    def notice(self, now):
        """Compares with the last look. Frequent events get a pause, what was so before is no event."""
        f, was = self.f, self.watch
        new = {k: f[k] for k in ("flow", "fix", "trip", "voyage", "sync", "guests", "low", "level", "part")}
        new |= {k: None if f[k] is None else f["now"] >= f[k] for k in ("sunrise", "sunset")}
        self.watch = dict(was or {}, **{k: v for k, v in new.items() if v is not None})
        t = time.localtime(f["now"])
        bell = (t.tm_hour * 60 + t.tm_min) // 30
        rung, self.bell = self.bell, bell
        if self.level == "normal" or not self.s["events"]:
            return
        if self.greet:
            self.greet = False
            self.event("hello", now)
        if was is None:
            return
        seen = lambda k: was.get(k) is not None and new[k] is not None and was[k] != new[k]  # noqa: E731
        if seen("flow"):
            if was["flow"] == "discharging":
                self.event("charger", now, percent=f["percent"])
            elif new["flow"] == "discharging":
                self.event("unplugged", now, percent=f["percent"])
        if seen("fix") and new["fix"]:
            self.event("fix", now, sats=f["sats"])
        for k, go, stop in (("voyage", "The voyage begins!", "Home from the sea."), ("trip", "Trip begins!", "Trip saved.")):
            if seen(k):
                self.event("cast-off" if new[k] else "anchored", now, words=go if new[k] else stop)
                break
        if seen("sync"):
            self.event("sync", now)
        for k in ("sunrise", "sunset"):
            if seen(k) and new[k] and f["now"] - f[k] < 900:
                self.event(k, now)
        if seen("guests") and not self.silly:               # with Silly Mode on the daemon reports them itself
            self.event("guest" if new["guests"] > was["guests"] else "farewell", now, n=new["guests"]) if new["guests"] > was["guests"] or new["guests"] == 0 else None
        if seen("low") and new["low"]:
            self.event("low-supply", now)
        if seen("part") and new["part"] == "morning":
            self.event("hello", now, words="Good morning!")
        if seen("level") and new["level"] > was["level"]:
            self.fresh += [(g, k) for g, shelf in (("act", acts.ACTS), ("scene", acts.SCENES)) for k, i in shelf.items() if i.need and i.need[0] == "level" and was["level"] < i.need[1] <= new["level"]]
        if rung is not None and rung != bell and not f["late"] and (self.level == "max" or bell % 2 == 0):
            self.event("bell", now, strokes=(bell - 1) % 8 + 1)

    def event(self, key, now, **more):
        if now - self.cool.get(key, -1e9) < self.COOL.get(key, 0):
            return False
        self.cool[key] = now
        self.queue.append((now, "event:" + key, lambda a: acts.EVENTS[key].make(a, **more)))
        return True

    def hear(self, m):
        """A message the panel did not know. -> may the picture change?"""
        if isinstance(m.get("flair"), dict):
            self.choose(m["flair"])
        elif isinstance(m.get("play"), str):
            self.play(m["play"])
        elif isinstance(m.get("duet"), str) and m["duet"] in acts.PAIRS:
            n = m.get("seconds")
            n = n if isinstance(n, (int, float)) and not isinstance(n, bool) and 2 <= n <= 30 else 12.0
            if self.s["duet"] and self.level != "normal" and (self.silly or self.s["quiet"]) and not self.f["sleeping_now"]:
                self.duet = m["duet"], self.clock() + n
        else:
            return False
        return True

    # -- shelves

    def unlocked(self, key):
        group, _, name = key.partition(":")
        shelf = SHELVES.get(group)
        if shelf is None or name not in shelf:
            return False
        if group == "found":
            return key in self.seen
        item = shelf[name]
        return free(item.need if isinstance(item, acts.Item) else item[2] if group == "wear" else None, self.f)

    def play(self, key):
        """One item of the gallery, now. Also in Normal; never over a warning page."""
        if key == "rotation" or not isinstance(key, str) or not self.unlocked(key):
            return False
        self.asked = key, lambda a: exhibit(key, a, self.f)
        return True

    def cast(self):
        return Cast(random.Random(self.rng.random()), self.level == "max", self.f, art.LOOKS[self.look_key], self.dress)

    def wardrobe(self, now):
        big = self.level == "max"
        if now >= self.look_until:
            if self.look_until > 0:
                self.look_key = self.rng.choice([k for k in art.LOOKS if k != self.look_key])
            self.look_until = now + self.rng.uniform(*((150, 330) if big else (600, 1200)))
        if now >= self.dress_until or not self.s["props"]:
            self.dress_until = now + self.rng.uniform(*((90, 240) if big else (400, 900)))
            able = [k for k, v in art.WEAR.items() if free(v[2], self.f) and k not in ("nightcap",)]
            festive = [k for k in able if art.WEAR[k][2] and art.WEAR[k][2][0] == "season"]
            self.dress = () if not self.s["props"] or not able or self.rng.random() > (0.6 if big else 0.4) else (self.rng.choice(festive if festive and self.rng.random() < 0.5 else able),)

    def pick(self, group, shelf):
        """One item that fits the moment and was not on lately."""
        able = [(k, i) for k, i in shelf.items() if f"{group}:{k}" not in self.broken and free(i.need, self.f)]
        late = set(list(self.recent)[-max(2, min(20, len(able) * 2 // 3)):])
        weights = [0.0 if f"{group}:{k}" in late else i.rare * (i.when(self.f) if i.when else 1.0) for k, i in able]
        if not able or sum(weights) <= 0:
            weights = [i.rare * (i.when(self.f) if i.when else 1.0) for _, i in able]
            if not able or sum(weights) <= 0:
                return None
        k, i = self.rng.choices(able, weights)[0]
        return f"{group}:{k}", i.make

    def asleep(self):
        f = self.f
        dark = f["late"] or (f["night"] and f["lux"] is not None and f["lux"] < 3)
        return bool(self.s["calm"] and f["sleeping"] and dark and not f["guests"])

    def idle(self, now):
        """What the character does next, of its own accord. -> (key, make)"""
        if self.asleep():
            return self.pick("sleep", acts.SLEEPING)
        if self.fresh and (self.s["acts"] and self.s["scenes"]):
            g, k = self.fresh.pop(0)
            return f"{g}:{k}", SHELVES[g][k].make
        if not self.rested:
            self.rested = True
            low, high = REST[self.level if self.level in REST else "flair"]
            n = self.rng.uniform(low, high) * OFTEN[self.s["often"]]
            return "rest", lambda a: resting(a, n)
        self.rested = False
        share = MIXED[self.level if self.level in MIXED else "flair"]
        cards = {k: acts.Item(k, v[0], "", lambda a, d=v[1]: acts.Show(7.0, lambda c, t: d(c, t, a.f)), None, lambda f, w=v[2]: 1.0 if w(f) else 0.0, 1.0) for k, v in pages.CARDS.items()}
        pool = [(g, shelf, share[g]) for g, shelf, on in (("act", acts.ACTS, self.s["acts"]), ("scene", acts.SCENES, self.s["scenes"]), ("card", cards, self.s["pages"])) if on]
        while pool:
            at = self.rng.choices(range(len(pool)), [p[2] for p in pool])[0]
            got = self.pick(*pool.pop(at)[:2])
            if got:
                return got
        return "rest", lambda a: resting(a, 8.0)

    def special(self, render):
        """The daemon's own one-time reactions and finds (its dice, its rarity), as shows."""
        expression, scene, quip = render.get("expression"), render.get("scene"), render.get("quip") or ""
        n = self.f["guests"] or 1
        if scene in acts.FOUND:
            return "found:" + scene, acts.FOUND[scene].make
        if expression == "pirate_flourish":
            return "event:quip", lambda a: acts.EVENTS["quip"].make(a, words=quip)
        if expression in ("excited", "surprised") and not quip:
            return "event:guest", lambda a: acts.EVENTS["guest"].make(a, n=n)
        if expression == "confused" and not quip:
            return "event:farewell", acts.EVENTS["farewell"].make
        if expression == "waking" and not quip:
            return "act:stretch", acts.ACTS["stretch"].make
        if expression in art.EXP:
            return "event:quip", lambda a: acts.film([(1.1, "surprised" if render.get("anim") else "curious"), (4.4, [expression, {"y": -6 if quip else 0}]), (1.0, "content")],
                                                     over=lambda c, t, p: c.fit(64, 53, quip, (9,)) if quip and t > 0.8 else None, worn=a.dress)
        return None

    # -- choosing and drawing

    def _start(self, key, show, now, whole=False):
        """From the picture that is on now to another: face to face it flows, otherwise it turns."""
        old, self.turn, self.from_pose = self.cur, None, None
        face_now = show.draw is None
        if old is not None and old.show.draw is None and face_now and self.last_pose is not None:
            self.from_pose = self.last_pose
        elif self.image is not None and self.s["turns"] and not whole:
            calm = self.level != "max" or self.asleep()
            names = [n for n in (CALM_TURNS if calm else TURNS) if n not in self.turned]
            self.turn = self.rng.choice(names or list(TURNS)), self.image, now, 0.45 if calm else 0.55
            self.turned.append(self.turn[0])
        self.cur = Running(key, show, now, art.LOOKS[self.look_key] | (show.look or {}), whole)

    def _show(self, key, make, now):
        show = make(self.cast())
        group, _, name = key.partition(":")
        item = SHELVES.get(group, {}).get(name)
        if group == "act" and not show.worn and show.draw is None and item.group in ("Moods", "Curious") and key not in ("act:idea", "act:polish", "act:glass", "act:spyglass"):
            show.worn = tuple(k for k in self.dress if k in art.TALL)
        self._start(key, show, now)
        if key != "rest":
            self.recent.append(key)
        if key != "rest" and key not in self.seen and group in SHELVES:
            self.seen[key] = time.strftime("%Y-%m-%d", time.localtime(self.f["now"]))
            self.kept_dirty = True
        return show

    def direct(self, page, extra, plain, view, by_hand, now):
        """Decides what is on the glass at this moment. Leaves it in self.cur."""
        self.wardrobe(now)
        speed, running = SPEED[self.s["speed"]], self.cur
        show_on = running is not None and not running.whole and not isinstance(running.key, tuple) and not running.over(now, speed)
        self.waits = False
        self.f["sleeping_now"] = self.asleep()

        def still(key, draw, whole=False):
            if self.cur is None or self.cur.key != key:
                self._start(key, acts.Show(1e9, draw), now, whole)
            else:
                self.cur.show.draw = draw

        # 1. What the operator or the panel asked for, and what is said once: at once.
        if page in PLAIN_ONLY or (page == "panel" and "locked" in (extra or {})):
            img = plain(page, extra)
            return still(("plain", page), lambda c, t: c.img.paste(img), True)
        if page == "panel" and extra.get("show") and (self.duet or (show_on and str(running.key).startswith("duet:"))):
            by_hand = False                                             # the OLED already has its own part in this
        elif page == "panel":
            face, text = extra["face"]
            if self.cur is None or self.cur.key != ("reply", face, text):
                self._start(("reply", face, text), reply(face, text), now)
            return None
        # 2. A warning that has just come up.
        if now < self.alert_until and page in ("silly", "panel", "level_up", "achievement"):
            return still(("page", "health"), lambda c, t: pages.health(c, t, view("status")))
        if self.asked is not None:
            (key, make), self.asked = self.asked, None
            self._show(key, make, now)
            self.cur.asked = True
            return None
        # 3. New one-time moments join the queue. An event that came meanwhile is never lost.
        if page in ("level_up", "achievement") and not any(extra is x for x in self.done):
            self.done.append(extra)
            if self.s["events"]:
                which = "level-up" if page == "level_up" else "achievement"
                self.queue.append((now, "event:" + which, lambda a: acts.EVENTS[which].make(a, **extra)))
        render = extra.get("render") if page == "silly" else None
        if render is not None and render.get("special") and not any(render is x for x in self.done):
            self.done.append(render)
            got = self.special(render)
            if got and (self.s["events"] or got[0].startswith("found")) and now - self.cool.get("special " + got[0], -1e9) >= self.COOL.get(got[0][6:], 0):
                self.cool["special " + got[0]] = now
                self.queue.append((now, *got))
        while self.queue and now - self.queue[0][0] > 240:
            self.queue.popleft()
        character = page in ("silly", "level_up", "achievement", "panel")
        if by_hand and not character:
            self.duet = None
            show_on = False
        elif show_on and (character or running.show.secs <= 30):
            if character and self.duet and not running.asked and str(running.key).partition(":")[0] in ("rest", "act", "scene", "card"):
                pass                                                    # the LCD plays something now: only now does the pair belong together
            elif character and self.queue and running.key == "rest":
                pass
            else:
                self.waits = not character
                return None
        if self.queue and not by_hand and (self.silly or self.s["quiet"] or self.level == "normal"):
            _, key, make = self.queue.popleft()
            if key not in self.broken:
                self.waits = not character
                self._show(key, make, now)
                return None
        if character:
            if page in ("level_up", "achievement") and not self.s["events"]:
                img = plain(page, extra)
                return still(("plain", page), lambda c, t: c.img.paste(img), True)
            if by_hand and render is not None:                          # piratebox-silly preview
                if self.cur is None or self.cur.key != ("preview", id(render)):
                    got = self.special(render) or ("", lambda a: reply(render.get("expression", "idle")))
                    self._start(("preview", id(render)), got[1](self.cast()), now)
                return None
            if self.duet:
                (name, until), self.duet = self.duet, None
                if until > now + 2 and "duet:" + name not in self.broken:
                    show = acts.PAIRS[name](self.cast(), until - now)
                    show.secs = min(show.secs, max(3.0, (until - now) * speed))
                    self._start("duet:" + name, show, now)
                    return None
            key, make = self.idle(now) or ("rest", lambda a: resting(a, 8.0))
            self._show(key, make, now)
            return None
        # 4. Information.
        kind = extra["page_id"] if page == "glance" else page
        shelf = pages.GLANCE if page == "glance" else pages.SERIOUS
        if self.s["pages"] and kind in shelf and "page:" + kind not in self.broken:
            def draw(c, t):
                shelf[kind](c, t, view(page, extra))
            return still(("page", kind), draw)
        img = plain(page, extra)
        return still(("page", kind, "plain"), lambda c, t: c.img.paste(img))

    def alive(self, p, now):
        """Blinking, small looks to the side, breathing: on top of any face."""
        if now >= self.blink_at + 0.16:
            self.blink_at = now + self.rng.choice((0.28, self.rng.uniform(1.8, 6.0), self.rng.uniform(1.8, 6.0), self.rng.uniform(1.8, 6.0)))
        if now >= self.gaze_until:
            self.gaze, self.gaze_until = (self.rng.uniform(-0.22, 0.22), self.rng.uniform(-0.16, 0.16)), now + self.rng.uniform(0.7, 2.6)
        if now >= self.blink_at:
            k = abs((now - self.blink_at) / 0.08 - 1)
            p["ol"], p["or_"] = p["ol"] * k, p["or_"] * k
        p["px"], p["py"] = p["px"] + self.gaze[0], p["py"] + self.gaze[1]
        p["y"] += art.wobble(now, 4.2, 0.9)
        return p

    def draw(self, now):
        """The picture of self.cur at this moment."""
        run, c = self.cur, Canvas()
        t = (now - run.begin) * (1.0 if isinstance(run.key, tuple) and run.key[0] in ("page", "plain") else SPEED[self.s["speed"]])
        if run.show.draw is not None:
            run.show.draw(c, t)
            self.last_pose = None
        else:
            p = acts.pose_of(run.show, min(t, run.show.secs), run.look)
            if any(w in art.TALL for w in run.show.worn):
                p["y"] += 5
            if run.show.life:
                self.alive(p, now)
            if self.from_pose is not None:
                k = (now - run.begin) / 0.35
                if k < 1:
                    p = art.between(self.from_pose, p, smooth(k))
                else:
                    self.from_pose = None
            self.last_pose = p
            if run.show.under:
                run.show.under(c, t, p)
            art.face(c, p)
            art.wear(c, run.show.worn, p, t)
            if run.show.over:
                run.show.over(c, t, p)
        if self.tier == "warning" and not (isinstance(run.key, tuple) and run.key[0] in ("page", "plain")):
            c.box(0, 0, 13, 13, art.OFF, art.OFF).box(1, 1, 11, 11, None, ON).text(4, 0, "!", 9, bold=True)
        img = c.img
        if self.turn is not None:
            name, old, begin, length = self.turn
            k = (now - begin) / length
            if k < 1:
                img = TURNS[name][1](old, img, max(0.0, k))
            else:
                self.turn = None
        return img

    def gap(self, now):
        """Seconds until the next picture."""
        fps = FPS.get(self.level, FPS["flair"])
        key = self.cur.key if self.cur else None
        if self.turn is None and not (self.from_pose is not None):
            if isinstance(key, tuple) and key[0] == "plain":
                return 1.0
            if isinstance(key, tuple) and key[0] == "page":
                fps = 1.0 if key[-1] == "plain" else fps / 2
            elif self.asleep():
                fps = 4.0
        f = self.f
        if self.s["saver"] and f["flow"] == "discharging":
            fps *= 0.5 if (f["percent"] or 100) < 50 else 0.75
        if f["low"] or (f["cpu_c"] or 0) >= 74:
            fps *= 0.7
        return 1.0 / fps

    # -- on the glass

    def attach(self, device):
        """A display has come, or gone (None)."""
        self.glass = None if device is None else Glass(device, self.clock)
        self.image = None

    def perform(self, seconds, stopping, panel, choose, plain, view, urgent, silly_asked=lambda: False):
        """One tick of the daemon, as moving pictures. Ends early when `urgent()`
        says that a warning, a mode change or a fault wants the glass. Raises only
        what the bus raises."""
        end, checked = self.clock() + seconds, self.clock()
        while not stopping.is_set():
            now = self.clock()
            if now >= end or not self.on:
                return
            page, extra, by_hand = choose()
            try:
                self.direct(page, extra, plain, view, by_hand, now)
                img = self.draw(now)
            except Exception as exc:  # noqa: BLE001 - a drawing with a fault is left out, the display goes on
                key = self.cur.key if self.cur else page
                key = ":".join(str(k) for k in key[:2]) if isinstance(key, tuple) else str(key)
                if key not in self.broken:
                    log.exception("Flair could not draw %s (%s); it is left out from now on.", key, exc)
                self.broken.add(key)
                self.cur = self.turn = self.from_pose = None
                img = plain(page, extra)
            drawn = self.clock()
            took = self.glass.show(img)
            self.image = img
            self.drawn, self.drawn_s = self.drawn + 1, self.drawn_s + drawn - now
            self.mirror(now)
            self.report(now)
            pause = max(self.gap(now) - (self.clock() - now), took / BUS_SHARE - took, 0.004)
            pause = min(pause, max(0.0, end - self.clock()))
            if panel is None:
                stopping.wait(pause)
            else:
                heard = [panel.hear(m) for m in panel.inbox.take(pause)]
                if any(heard) and silly_asked():
                    return
            if self.clock() - checked >= 0.4:
                checked = self.clock()
                if urgent():
                    return

    def mirror(self, now, img=None):
        """The admin page's live picture: in memory, twice a second at most."""
        if not self.files or now - self.mirrored < 0.45:
            return
        self.mirrored = now
        try:
            with open(MIRROR + ".tmp", "wb") as f:
                f.write(pack(img) if img is not None else self.glass.seen or b"")
            os.replace(MIRROR + ".tmp", MIRROR)
        except OSError:
            pass

    def report(self, now):
        if now - self.reported < 10:
            return
        self.reported = now
        at, n, sent, bus, drew = self.window
        g, span = self.glass, max(0.001, now - at)
        if g is not None:
            if span > 30 and g.pictures >= n:
                self.rates = {"fps": round((g.pictures - n) / span, 1), "bytes_s": round((g.bytes - sent) / span), "bus": round((g.seconds - bus) / span, 3), "draw_ms": round(1000 * (self.drawn_s - drew) / max(1, g.pictures - n), 1)}
            if span > 30 or g.pictures < n:
                self.window = now, g.pictures, g.bytes, g.seconds, self.drawn_s
        if not self.files:
            return
        key = self.cur.key if self.cur else None
        try:
            write_json(STATE, {"at": time.time(), "level": self.s["level"], "now": self.level, "why": self.why, "often": self.s["often"], "onboard": bool(self.choice), "display": g is not None,
                               "playing": ":".join(str(k) for k in key[:2]) if isinstance(key, tuple) else key, "asleep": self.asleep() if self.level != "normal" else None, "broken": sorted(self.broken),
                               "seen": sorted(self.seen), "facts": {k: self.f[k] for k in ("level", "stations", "orders_done", "voyages", "days", "season")}} | self.rates)
        except OSError:
            pass


# --- Gallery and preview (admin page) -----------------------------------------------------------------------------

SHELVES = {"act": acts.ACTS, "scene": acts.SCENES, "sleep": acts.SLEEPING, "event": acts.EVENTS, "found": acts.FOUND, "card": pages.CARDS, "face": art.EXP, "look": art.LOOKS, "wear": art.WEAR, "turn": TURNS}
TITLES = {"act": "Little activities", "scene": "Scenes", "event": "Events", "sleep": "Asleep", "found": "Found", "card": "Extra pages", "face": "Expressions", "look": "Kinds of eyes", "wear": "Things to wear", "turn": "Page turns"}


def exhibit(key, a, f):
    """One item of the gallery as a show."""
    group, _, name = key.partition(":")
    if group in ("act", "scene", "sleep", "found", "event"):
        return SHELVES[group][name].make(a)
    if group == "card":
        if not pages.CARDS[name][2](f):
            return acts.Show(3.0, lambda c, t: c.text(64, 20, "Nothing to", 11, "ma").text(64, 34, "report now", 11, "ma"))
        return acts.Show(7.0, lambda c, t: pages.CARDS[name][1](c, t, f))
    if group == "face":
        return acts.film([(0.8, "idle"), (3.4, name), (0.6, "idle")])
    if group == "look":
        return acts.film([(1.2, "idle"), (1.2, "curious"), (1.2, "surprised"), (1.2, "smug"), (1.2, "sad"), (1.4, "laugh")], look=art.LOOKS[name])
    if group == "wear":
        return acts.film([(1.6, "smug"), (1.6, "curious"), (1.8, "grin")], worn=(name,))
    if group == "turn":
        two = []
        for what in (lambda c: art.ship(c, 64, 50, 0, 1.2), lambda c: art.skull(c, 64, 30)):
            c = Canvas()
            what(c)
            two.append(c.img)

        def draw(c, t):
            i, k = int(t / 1.6), (t % 1.6 - 0.9) / 0.6
            old, new = two[i % 2], two[(i + 1) % 2]
            c.img.paste(old if k <= 0 else new if k >= 1 else TURNS[name][1](old, new, k))
        return acts.Show(4.8, draw)
    raise ValueError("unknown item")


def gallery(f, seen):
    """{group: [{key, title, group, locked}]}: what is locked says what it takes, what was never met is only counted."""
    out, hidden = {}, 0
    for group, shelf in SHELVES.items():
        rows = []
        for name, item in shelf.items():
            key = f"{group}:{name}"
            if group == "found" and key not in seen:
                hidden += 1
                continue
            title, need, sort = (item.title, item.need, item.group) if isinstance(item, acts.Item) else (item[0], item[2] if group == "wear" else None, "") if isinstance(item, tuple) else (name.replace("_", " "), None, "")
            locked = not free(need, f)
            rows.append({"key": key, "title": title, "sort": sort, "seen": key in seen, "locked": NEEDS[need[0]].format(need[1]) if locked else None})
        out[TITLES[group]] = rows
    return out, hidden


def film_of(key, s, f, seed=None, seconds=45.0, fps=None):
    """-> list of 1024-byte pictures at an even pace: one item, or "rotation": the character as it lives."""
    now = [1000.0]
    stage = Stage(lambda: now[0], random.Random(seed), type("Given", (), {"facts": lambda self, **k: dict(f)})(), files=False)
    stage.s = settings(s | {"level": s["level"] if s.get("level") in ("flair", "max") else "max"})
    stage.silly = True
    stage.f, stage.level = dict(f), stage.s["level"]
    fps = fps or FPS[stage.level]
    if key != "rotation":
        stage.look_until = 1e9
        stage.asked = key, lambda a: exhibit(key, a, f)
        seconds = None
    else:
        stage.look_key, stage.look_until = stage.rng.choice(list(art.LOOKS)), now[0] + 20
    out, begin = [], now[0]
    while len(out) < 60 * fps:
        stage.direct("silly", {"render": {"expression": "idle"}}, None, None, False, now[0])
        if seconds is None:
            seconds = stage.cur.show.secs / SPEED[stage.s["speed"]]
        if now[0] - begin >= seconds:
            break
        out.append(pack(stage.draw(now[0])))
        now[0] += 1.0 / fps
    return out, fps


def answer(request):
    """One question from the admin page. Reads reports, opens no bus, changes nothing."""
    what = request.get("what")
    if what == "now":
        try:
            with open(MIRROR, "rb") as fh:
                raw = fh.read(1024)
            fresh = abs(time.time() - os.stat(MIRROR).st_mtime) < 15
        except OSError:
            raw, fresh = b"", False
        return {"ok": fresh and len(raw) == 1024, "p": base64.b64encode(raw).decode() if fresh else ""}
    state = read_json(STATE)
    fresh = state is not None and abs(time.time() - (state.get("at") or 0)) < 40
    if what == "state":
        return {"ok": True, "daemon": state if fresh else None}
    f = Senses().facts()
    kept = (read_json(KEPT) or {}).get("seen")
    seen = set(kept if isinstance(kept, dict) else {}) | set(state.get("seen") or [] if state else [])
    if what == "gallery":
        rows, hidden = gallery(f, seen)
        return {"ok": True, "gallery": rows, "hidden": hidden, "seen": len(seen)}
    if not isinstance(what, str) or len(what) > 40:
        return {"ok": False, "error": "unknown item"}
    group, _, name = what.partition(":")
    if what != "rotation":
        probe = Stage(files=False, senses=type("Given", (), {"facts": lambda self, **k: f})())
        probe.f, probe.seen = f, {k: "" for k in seen}
        if not probe.unlocked(what):
            return {"ok": False, "error": "not unlocked yet"}
    seed = request.get("seed")
    frames, fps = film_of(what, settings(request.get("settings")), f, seed if isinstance(seed, int) else None)
    return {"ok": True, "what": what, "fps": fps, "frames": len(frames), "p": base64.b64encode(b"".join(frames)).decode()}


def main(argv=None):
    """`answer`: one question on standard input (piratebox-oled-preview.socket)."""
    argv = sys.argv[1:] if argv is None else argv
    if argv != ["answer"]:
        print("Used by the OLED service and the admin page; see docs/OLED-FLAIR.md.")
        return 2
    try:
        request = json.loads(sys.stdin.readline(20_000))
        out = answer(request if isinstance(request, dict) else {})
    except Exception as exc:  # noqa: BLE001 - say so instead of hanging up
        out = {"ok": False, "error": type(exc).__name__}
    json.dump(out, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())

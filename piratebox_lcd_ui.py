#!/usr/bin/env python3
"""PirateBox's onboard interface: what the touch panel does on the 20x4 LCD.
Guide: docs/TOUCH-PANEL.md.

  twelve keys   BACK  up  MENU      five buttons   1 up / previous   2 select
                left  OK  right                    3 down / next     4 back
                NO   down  YES                     5 main menu
                TALK DISPLAY LOCK (a choice)

Both use the same menus, views, questions and actions. `pad` says which is there.

Pure logic: button numbers, the pages' data and a clock in, four rows out. The
LCD service, the OLED fallback, the admin page's preview and the tests all use
this same code. Whatever changes something goes through an Actions object:
the real one knows four trip commands, Silly Mode, how things look, and "good
night", the safe shutdown (docs/SAFE-SHUTDOWN.md): two questions, the second
answered with two different buttons, then a countdown that any touch ends. The
real one only passes the wish on; the preview's one only pretends.

Never here, on purpose: restart, Emergency Mode, deleting trips, switching off
a warning or a protection. No XP for anything.

Rules that keep a touch from doing the wrong thing:
  - a tap counts only if it began after the present screen was really shown;
  - Select acts on the entry that was drawn, not on what has moved there since;
  - questions are answered with 1 (yes) and 2 (no), or with YES and NO, which
    never open one, so that no double tap can ever confirm;
  - a warning throws an open question away.
"""
import collections
import json
import math
import os
import random
import time

import piratebox_lcd_pages as pages
import piratebox_lcd_scenes as scenes
from piratebox_lcd_pages import get, wrap
from piratebox_lcd_panel import COLS, bar, centre, clean, pair
from piratebox_quips import Quips
from piratebox_touch import CHOICES, KEYS, UNLOCK, settings as touch_settings

UP, SELECT, DOWN, BACK, HOME = 1, 2, 3, 4, 5         # the five buttons, by number
LEFT, RIGHT, NO, YES = 6, 7, 8, 9                    # only the keypad has these
KEYPAD = {1: BACK, 2: UP, 3: HOME, 4: LEFT, 5: SELECT, 6: RIGHT, 7: NO, 8: DOWN, 9: YES}    # and 10 to 12 are shortcuts
SHORTCUTS = {"talk": ("menu", "talk"), "display": ("menu", "display"), "lock": ("ask", "lock"), "shows": ("menu", "shows"), "trips": ("menu", "trips"),
             "power": ("page", "power"), "weather": ("page", "weather"), "mesh": ("page", "mesh"), "time": ("page", "time")}
LEAP = 3                     # entries that NO and YES go up and down in a menu
# What is below an instrument page on the keypad: down goes on into these.
DEEPER = {"overview": ("services",), "power": ("battery",), "health": ("services", "hardware"), "navigation": ("records",), "voyage": ("records",),
          "trip": ("records",), "captain": ("orders", "logbook", "traits")}
HINT_S = 2.5                 # the key to the buttons on the last row of a page
NOTE_S = 2.2
ANSWER_S = 8.0               # for the Voyage Computer to carry a command out
OFF_S = 5.0                  # any touch stops the shutdown for so long
OFF_ASK_S = 20.0             # its questions do not wait for longer
OFF_ANSWER_S = 15.0          # then it has not worked
LOCK_HELP_S = 10.0
LOCK_GAP_S = 5.0             # between two taps of the unlock sequence
LOCK_TRIES = (6, 120.0, 60.0)   # this many failed starts in so many seconds: deaf for so long,
LOCK_DEAF_MAX_S = 600.0         # twice as long each time, at most this,
LOCK_CALM_S = 1800.0            # until nothing was touched for so long
PAGE_SECONDS = (5, 8, 15, 30)
FLAIR = ("flair", "fl_often", "fl_still")       # what the onboard menu may choose (docs/LCD-FLAIR.md)
LEVELS = {"normal": "Normal", "flair": "Flair", "max": "Maximum Flair"}
OFTEN = ("rare", "sometimes", "often")


def label(key, opts=None):
    """The word on the lid for one of the twelve keys."""
    name, word, _ = KEYS[key]
    return word or (CHOICES[opts[name]] if opts else "")


# --- The lock ------------------------------------------------------------------------

class Lock:
    """Keeps accidental touches out. Not a security feature: the sequence is
    shown on the display. `store` is a file kept over restarts, or None."""

    def __init__(self, store=None, wall=time.time):
        self.store, self.wall = store, wall
        self.locked, self.request, self.since, self.by = False, None, None, None
        self.code, self.got, self.last = tuple(int(c) for c in UNLOCK), 0, -1e9      # the keys, by number
        self.words = {}
        self.map = False                     # show the place of the next key instead of all numbers
        self.help_until = self.deaf_until = -1e9
        self.fails = collections.deque(maxlen=LOCK_TRIES[0])
        self.storms, self.touched = 0, -1e9
        self.fresh = True
        if store and os.path.exists(store):
            self.fresh = False
            try:
                with open(store) as f:
                    d = json.load(f)
                self.locked, self.request = d["locked"] is True, d.get("request")
                self.since, self.by = d.get("at"), d.get("by")
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                self.locked, self.by = True, "unreadable lock file"     # in doubt the careful way

    def set(self, locked, by):
        self.locked, self.since, self.by = locked, self.wall(), by
        self.got, self.help_until, self.deaf_until = 0, -1e9, -1e9
        self.fails.clear()
        self.storms = 0
        self.save()

    def save(self):
        if not self.store:
            return
        try:
            tmp = self.store + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"locked": self.locked, "at": self.since, "by": self.by, "request": self.request}, f)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.store)
        except OSError:
            pass                     # it still holds until the next restart

    def ask(self, request):
        """The admin page's request {"id", "at", "locked"}: each one once."""
        if not isinstance(request, dict) or not isinstance(request.get("locked"), bool) or not isinstance(request.get("id"), str):
            return False
        if request["id"] == self.request:
            return False
        self.request = request["id"]
        at = request.get("at")
        if self.fresh and not (isinstance(at, (int, float)) and abs(self.wall() - at) < 600):
            self.save()              # left over from before this lock existed
            return False
        self.fresh = False
        self.set(request["locked"], "admin page")
        return True

    def _failed(self, now):
        self.got = 0
        self.fails.append(now)
        n, within, deaf = LOCK_TRIES
        if len(self.fails) == n and now - self.fails[0] < within:
            self.fails.clear()
            self.deaf_until, self.help_until = now + min(LOCK_DEAF_MAX_S, deaf * 2 ** self.storms), -1e9
            self.storms = min(self.storms + 1, 10)

    def refused(self, now):
        """Anything but a clean tap spoils a sequence that was begun."""
        if self.locked and self.got:
            self._failed(now)

    def press(self, b, now):
        """True when this tap opened the lock."""
        if now - self.touched > LOCK_CALM_S:
            self.storms = 0
        self.touched = now
        if now < self.deaf_until:
            return False
        if now >= self.help_until:           # the first touch only shows how
            self.got = 0
            self._failed(now)
        elif now - self.last > LOCK_GAP_S and self.got:
            self._failed(now)
        elif b == self.code[self.got]:
            self.got += 1
            if self.got == len(self.code):
                self.set(False, "panel")
                return True
        else:
            self._failed(now)
        self.last = now
        if now >= self.deaf_until:
            self.help_until = now + LOCK_HELP_S
        return False

    def tick(self, now):
        if self.got and now - self.last > LOCK_GAP_S:
            self._failed(now)

    def use(self, code, on_map):
        """Another sequence or another panel: what was begun is void."""
        if (code, on_map) != (self.code, self.map):
            self.code, self.map, self.got = code, on_map, 0

    def rows(self):
        if self.map:
            # The keypad itself, with the key to touch. One at a time: nothing to remember, nothing to read ahead.
            want = self.code[self.got]
            left = ["CONTROLS", "LOCKED", f"Tap {self.words.get(want) or 'key ' + str(want)}", f"{self.got + 1} of {len(self.code)}"]
            return [f"{left[r]:<14} " + " ".join("█" if r * 3 + c + 1 == want else "." for c in range(3)) for r in range(4)]
        return [centre("CONTROLS LOCKED"), centre("Tap in this order:"), centre(" ".join(map(str, self.code))),
                centre(" ".join("█" if i < self.got else "▲" if i == self.got else " " for i in range(len(self.code))))]


# --- What the interface may do --------------------------------------------------------

class Actions:
    """Interface for the real and the pretended actions."""

    def trip(self, action):
        """-> an id whose answer will appear in the data, or None."""
        raise NotImplementedError

    def good_night(self):
        """The safe shutdown, confirmed. -> was the wish passed on?"""
        raise NotImplementedError

    def silly(self):
        """Toggles Silly Mode; -> the new state or None."""
        raise NotImplementedError

    def silly_on(self):
        return False

    def status(self):
        """Asks the OLED for its plain status pages for a moment."""

    def react(self, face, text="", seconds=3.0, asked=False):
        """A face on the OLED. `asked`: wanted, so also with Silly Mode off."""

    def face(self, face, text="", seconds=3.0):
        """The OLED plays along with a Flair show."""

    def flair(self, choice):
        """Keep the onboard choice of presentation."""

    def duet(self, name):
        """A Flair show begins; the OLED may answer with a scene of its own."""

    def oled_flair(self):
        """{"level", "often", "facts"} of the OLED's own Flair (docs/OLED-FLAIR.md), or None."""

    def oled_tell(self, message):
        """{"flair": {...}} or {"play": key} for the OLED. -> was it sent?"""

    def elsewhere(self, message):
        """For the OLED while the LCD cannot be used: {"nav": b} or {"locked": ...}."""


TRIP_WORDS = {"start": ("Trip started.", "Fair winds!"), "pause": ("Trip paused.", "Nothing is counted."),
              "resume": ("Trip resumed.", "Onward!"), "end": ("Trip ended", "and saved.")}


# --- Small texts --------------------------------------------------------------------------

def shorter(text, width):
    return pages.fits(clean(text), width=width)


def day(ts):
    t = time.localtime(ts)
    return f"{t.tm_mday} {pages.MONTHS[t.tm_mon - 1]}"


def part_of_day(d):
    return scenes.part_of_day(d["local"].tm_hour)


def book(title, rows):
    """Any number of rows below a title -> screens of three."""
    rows = rows or ["Nothing here yet"]
    chunks = [rows[i:i + 3] for i in range(0, len(rows), 3)]
    n = len(chunks)
    return [[pair(title, "" if n == 1 else f"{i + 1}/{n}" + ("▼" if i < n - 1 else "▲"))] + (c + ["", ""])[:3] for i, c in enumerate(chunks)]


# --- Views: more than the instrument pages say ------------------------------------------------

def view_help(d, ui):
    if ui.pad == 12 and not ui.locked_out:
        return [["◀ ▶  other page", "▲ ▼  more, or less", "OK   what can I do", "BACK one step   1/4▼"],
                ["On a page:", "NO  keeps it here", "YES shows a picture", "                2/4▼"],
                ["On a question:", "YES does it. NO and", "BACK leave it.", "                3/4▼"],
                ["Tap, then let go.", "Left alone, pages", "turn by themselves.", "                4/4▲"]]
    return [["1▲ up      2 select", "3▼ down    4 back", "5 main menu", "Tap, then let go.  ▼"],
            ["Question: 1 is yes,", "2 is no, 4 is back.", "Wait a little and the", "pages turn again.  ▲"]] if not ui.locked_out else \
        [["Controls are locked.", "Touch any button to", "see how to open", "them."]]


def view_trips(kind):
    def rows(d, ui):
        log = [t for t in get(d, "trip_log", "trips" if kind == "trip" else "voyages", kind=list) or [] if isinstance(t, dict)]
        return log
    return rows


def finished_trip(d, t):
    title = "TRIP" if t.get("kind") == "trip" else f"⚓VOYAGE {get(t, 'n', kind=float) or 0:.0f}"
    out = pages._meter(dict(d, moving=False), t, title)
    at = get(t, "started", kind=float)
    out[0][0] = pair(title, day(at) if at else "")
    return out


def view_records(d, ui):
    (dn, dper), (sn, sper), (hn, hper) = pages.piratebox_trip.UNITS[d["travel"]]
    r = get(d, "trip_log", "records", kind=dict) or {}
    v = lambda k: get(r, k, "v", kind=float)  # noqa: E731
    out = []
    if v("dist") is not None:
        out.append(pair("Longest", pages.piratebox_trip.distance_text(v("dist"), d["travel"])))
    if v("moving") is not None:
        out.append(pair("Most under way", pages.piratebox_trip.clock_text(v("moving"))))
    if v("top") is not None:
        out.append(pair("Fastest", f"{v('top') * sper:.0f} {sn}"))
    if v("up") is not None:
        out.append(pair("Most climb", f"{v('up') * hper:.0f} {hn}"))
    if v("hi") is not None:
        out.append(pair("Highest", f"{v('hi') * hper:.0f} {hn}"))
    life = d["trips"].get("life")
    if isinstance(life, dict):
        out += [pair("In all", pages.piratebox_trip.distance_text(get(life, "dist", kind=float) or 0, d["travel"])),
                pair("Moving in all", pages.piratebox_trip.clock_text(get(life, "moving", kind=float) or 0))]
    return book("TRAVEL RECORDS", out)


def view_battery(d, ui):
    u = pages.ups(d)
    if u is None:
        return book("BATTERY", ["No battery monitor"])
    pct, volts, flow = pages.battery(d)
    amps = get(u, "derived", "battery_current_a", kind=float)
    watts = get(u, "derived", "battery_power_w", kind=float)
    power = get(d["status"], "power", kind=dict) or {}
    a = get(u, "autoshutdown", kind=dict) or {}
    yes = lambda v: "yes" if v is True else "no" if v is False else "--"  # noqa: E731
    return book("BATTERY", [
        pair("Voltage", pages.number(volts, " V", 2)), pair("Charge, est", pages.number(pct, "%")),
        pair("State", pages.pick(pages.FLOW, flow, "--")),
        pair("Current, est", pages.number(None if amps is None else abs(amps), " A", 2)),
        pair("Power, est", pages.number(None if watts is None else abs(watts), " W", 1)),
        pair("Time left", f"est {pages.runtime(u)}" if pages.runtime(u) else "--"),
        pair("5V low now", yes(power.get("undervoltage_now"))), pair("5V low since boot", yes(power.get("undervoltage_since_boot"))),
        pair("Safe shutdown", pages.number(get(a, "threshold_v", kind=float), " V", 2) if a.get("mode") == "enabled" else "off")])


def view_services(d, ui):
    s = get(d["status"], "services", kind=dict) or {}
    return book("SERVICES", [pair(clean(k), "running" if v is True else "DOWN") for k, v in sorted(s.items())] or ["No status report"])


def view_hardware(d, ui):
    link = pages.health.classify_esp32_supervisor(d["esp"])
    words = {"AVAILABLE": "good", "DEGRADED": "trouble", "UNAVAILABLE": "missing", "NOT_INSTALLED": "none"}
    out = [pair("Sensor board", words.get(link, "--"))]
    if link == "AVAILABLE":
        bad = pages.hardware_faults(d)
        known = get(d["esp"], "known_capabilities", kind=list) or []
        for cap, name in (("bh1750", "light"), ("bme280", "climate"), ("gnss", "GNSS")):
            if cap in known:
                out.append(pair(name[0].upper() + name[1:], "trouble" if name in bad else "good"))
    out += [pair("Battery monitor", "good" if get(pages.ups(d), "monitor") == "AVAILABLE" else "--"),
            pair("Hardware clock", {True: "good", False: "missing"}.get(get(d["status"], "time_source", "rtc_detected"), "--"))]
    return book("HARDWARE", out)


def view_traits(d, ui):
    t = get(d["prog"], "traits", kind=dict) or {}
    return book("PERSONALITY", [shorter(f"{clean(str(k)).capitalize()}: {v}", COLS) if len(f"{k}: {v}") <= COLS else shorter(str(v), COLS)
                                for k, v in t.items() if isinstance(v, str)])


def achievements(d, ui):
    return [a for a in get(d["prog"], "achievements", kind=list) or [] if isinstance(a, dict) and a.get("earned") and isinstance(a.get("name"), str)]


def view_orders(d, ui):
    out = []
    orders = [o for o in get(d["prog"], "ship", "orders", kind=list) or [] if isinstance(o, dict)]
    for i, o in enumerate(orders):
        done, target = get(o, "done", kind=float), get(o, "target", kind=float)
        last = "Sealed" if not target else None
        if target:
            tally = f"{pages.count(done)}/{pages.count(target)}{clean(str(o.get('unit') or ''))[:3]}"
            last = pair(bar((done or 0) / target, COLS - len(tally) - 1), tally)
        mark = "" if len(orders) == 1 else f"{i + 1}/{len(orders)}" + ("▼" if i < len(orders) - 1 else "▲")
        out.append([pair("⚓" + clean(str(o.get("name") or "Order")), mark)] + wrap(str(o.get("text") or "")) + [last])
    return out or book("ORDERS", ["No orders now"])


def view_history(d, ui):
    h = [x for x in get(d["prog"], "history", kind=list) or [] if isinstance(x, dict) and isinstance(x.get("label"), str) and get(x, "ts", kind=float)]
    h.sort(key=lambda x: -x["ts"])
    n = min(10, len(h))
    return [[pair("LOG " + day(x["ts"]), f"{i + 1}/{n}" + ("▼" if i < n - 1 else "▲"))] + wrap(x["label"], rows=3) for i, x in enumerate(h[:n])] or book("LOG", [])


def view_logbook(d, ui):
    p = d["prog"]
    s = get(p, "stats", kind=dict) or {}
    up = get(s, "lifetime_uptime_seconds", kind=float)
    return book("SO FAR", [
        pair("Hours afloat", pages.count(None if up is None else up / 3600)), pair("Boots", pages.count(get(s, "boots_observed", kind=float))),
        pair("Visitors met", pages.count(get(s, "total_client_encounters", kind=float))),
        pair("Voyages", pages.count(get(p, "ship", "voyage_count", kind=float))), pair("Orders done", pages.count(get(p, "ship", "orders_done", kind=float))),
        pair("Rare moments", pages.count(get(s, "rare_events_witnessed", kind=float)))])


VIEWS = {"help": view_help, "records": view_records, "battery": view_battery, "services": view_services, "hardware": view_hardware,
         "traits": view_traits, "orders": view_orders, "history": view_history, "logbook": view_logbook}


# --- Menus ------------------------------------------------------------------------------------
# An entry is (key, label, value, what it does). What it does is a tuple:
#   menu NAME | page NAME | view NAME | trip N | voyage N | medal N | ask NAME | do NAME

def menu_main(d, ui):
    out = []
    t, v = d["trips"].get("trip"), d["trips"].get("voyage")
    items, age = pages.active_alerts(d)
    if any(a.get("severity") in ("Extreme", "Severe") for a in items) and age is not None and age <= pages.ALERTS_OLD_S:
        out.append(("alert", "!Weather alert", "", ("page", "weather")))
    if isinstance(t, dict):
        out.append(("now", "Trip", "paused" if t.get("paused") else pages.piratebox_trip.distance_text(get(t, "dist", kind=float) or 0, d["travel"]), ("page", "trip")))
    elif isinstance(v, dict) and pages.page_voyage(d):
        out.append(("now", "Voyage", pages.piratebox_trip.distance_text(get(v, "dist", kind=float) or 0, d["travel"]), ("page", "voyage")))
    pct = pages.battery(d)[0]
    return out + [
        ("trips", "Trips & voyages", "", ("menu", "trips")),
        ("power", "Power", "" if pct is None else f"est {pct:.0f}%", ("menu", "power")),
        ("around", "Around me", "", ("menu", "around")),
        ("radio", "Mesh & network", "", ("menu", "radio")),
        ("system", "Ship's systems", "", ("menu", "system")),
        ("captain", "Captain's Log", "", ("menu", "captain"))] + ([
            ("talk", "Talk to me ♥", "", ("menu", "talk"))] if ui.opts["play"] else []) + [
        ("display", "Display", "", ("menu", "display")),
        ("lock", "Lock controls", "", ("ask", "lock")),
        ("help", "How to use this", "", ("view", "help"))]


def menu_trips(d, ui):
    if not d.get("trips_shown", True):
        return [("private", "Kept private", "", ("say", "Speed and trips", "are hidden by the", "LCD's settings.")), ("nav", "Navigation", "", ("page", "navigation"))]
    t = d["trips"].get("trip")
    can = d.get("trip_panel") is True and ui.opts["trips"]
    out = []
    if isinstance(t, dict):
        out.append(("view", "Show the trip", "", ("page", "trip")))
        if can:
            out += [("pause", "Resume trip", "", ("ask", "resume")) if t.get("paused") else ("pause", "Pause trip", "", ("ask", "pause")),
                    ("end", "End trip", "", ("ask", "end"))]
    elif can:
        out.append(("start", "Start a trip", "", ("ask", "start")))
    if not can:
        out.append(("how", "Start or end a trip", "", ("say", "Trips are started", "and ended on the", "admin page here.")))
    if pages.page_voyage(d):
        out.append(("voyage", "Voyage under way", "", ("page", "voyage")))
    trips, voyages = view_trips("trip")(d, ui), view_trips("voyage")(d, ui)
    return out + [("past", "Past trips", str(len(trips)), ("menu", "past-trips")), ("sailed", "Past voyages", str(len(voyages)), ("menu", "past-voyages")),
                  ("records", "Travel records", "", ("view", "records")), ("nav", "Navigation", "", ("page", "navigation"))]


def menu_past(kind):
    def items(d, ui):
        out = []
        for t in view_trips(kind)(d, ui):
            at = get(t, "started", kind=float)
            name = day(at) if at else "--"
            if kind == "voyage":
                name = f"#{get(t, 'n', kind=float) or 0:.0f} {name}"
            out.append((str(t.get("id")), name, pages.piratebox_trip.distance_text(get(t, "dist", kind=float) or 0, d["travel"]), (kind, t.get("id"))))
        return out or [("none", "None yet", "", ("back",))]
    return items


def menu_medals(d, ui):
    return [(a["name"], a["name"], "", ("medal", a["name"])) for a in achievements(d, ui)] or [("none", "None yet", "", ("back",))]


def menu_talk(d, ui):
    return [("hello", "Say hello", "", ("do", "hello")), ("heart", "Show your heart ♥", "", ("do", "heart")),
            ("how", "How are you?", "", ("do", "how")), ("quip", "Tell me something", "", ("do", "quip")),
            ("who", "Who are you?", "", ("do", "who")), ("coin", "Toss a doubloon", "", ("do", "coin")),
            ("parrot", "Pet the parrot", "", ("do", "parrot")),
            ("shows", "Animations", "", ("menu", "shows")),
            ("silly", "Silly Mode", "on" if ui.actions.silly_on() else "off", ("do", "silly"))]


def menu_flair(d, ui):
    f = ui.flair | ui.choice
    return [("level-" + k, LEVELS[k], "*" if f["flair"] == k else "", ("do", "flair", "flair", k)) for k in LEVELS] + [
        ("often", "Shows", f["fl_often"], ("do", "flair", "fl_often", OFTEN[(OFTEN.index(f["fl_often"]) + 1) % len(OFTEN)])),
        ("still", "Calm pictures", "on" if f["fl_still"] else "off", ("do", "flair", "fl_still", not f["fl_still"])),
        ("try", "Try an animation", "", ("menu", "shows"))]


GROUPS = {"sea": "At sea", "sky": "Sky", "games": "Machines and games", "heart": "Heart", "words": "Big words", "events": "Events", "season": "In season"}
GROUP_NAMES = {"games": "Machines & games"}


def menu_shows(d, ui):
    return [("any", "Surprise me", "", ("do", "show"))] + [(k, GROUP_NAMES.get(k, g), "", ("menu", "shows-" + k)) for k, g in GROUPS.items()]


def menu_group(group):
    def items(d, ui):
        from piratebox_lcd_shows import SHOWS
        return [(k, shorter(t, COLS - 2), "", ("do", "show", k)) for k, (t, g, _) in SHOWS.items() if g == group]
    return items


def menu_oled(d, ui):
    f = ui.actions.oled_flair()
    status = [("oled", "Status on the OLED", "", ("do", "oled"))]
    if f is None:
        return status + [("away", "No Flair to set", "", ("back",))]
    often = f.get("often") if f.get("often") in OFTEN else "sometimes"
    return [("level-" + k, LEVELS[k], "*" if f.get("level") == k else "", ("do", "oledflair", "level", k)) for k in LEVELS] + [
        ("often", "Shows", often, ("do", "oledflair", "often", OFTEN[(OFTEN.index(often) + 1) % len(OFTEN)])),
        ("acts", "Play: antics", "", ("menu", "oled-act")), ("scenes", "Play: scenes", "", ("menu", "oled-scene"))] + status


def menu_oled_play(group):
    """What is unlocked, by its own level; the OLED checks again."""
    def items(d, ui):
        try:
            import piratebox_oled_flair as oled
        except Exception:  # noqa: BLE001 - older or no OLED software
            return []
        known = oled.NOTHING | {k: v for k, v in ((ui.actions.oled_flair() or {}).get("facts") or {}).items() if k in oled.NOTHING}
        return [(k, shorter(i.title, COLS - 2), "", ("do", "oledplay", f"{group}:{k}")) for k, i in oled.SHELVES[group].items() if oled.free(i.need, known)]
    return items


MENUS = {
    "oled": ("THE OLED", menu_oled),
    "oled-act": ("OLED ANTICS", menu_oled_play("act")),
    "oled-scene": ("OLED SCENES", menu_oled_play("scene")),
    "flair": ("PRESENTATION", menu_flair),
    "shows": ("ANIMATIONS", menu_shows),
    **{"shows-" + k: (shorter(g.upper(), 16), menu_group(g)) for k, g in GROUPS.items()},
    "main": ("MENU", menu_main),
    "trips": ("TRIPS", menu_trips),
    "past-trips": ("PAST TRIPS", menu_past("trip")),
    "past-voyages": ("PAST VOYAGES", menu_past("voyage")),
    "power": ("POWER", lambda d, ui: [("page", "Charge & time left", "", ("page", "power")), ("more", "Battery in detail", "", ("view", "battery"))]
              + ([("off", "Shut down safely", "", ("ask", "off"))] if ui.opts["off"] else [])),
    "around": ("AROUND ME", lambda d, ui: [("climate", "Climate & light", "", ("page", "environment")), ("weather", "Weather & alerts", "", ("page", "weather")),
                                          ("nav", "Navigation", "", ("page", "navigation")), ("probes", "Temp probes", "", ("page", "probes")),
                                          ("time", "Time & date", "", ("page", "time"))]),
    "radio": ("RADIO", lambda d, ui: [("mesh", "Mesh radio", "", ("page", "mesh")), ("net", "Wi-Fi & network", "", ("page", "network"))]),
    "system": ("SYSTEMS", lambda d, ui: [("overview", "Overview", "", ("page", "overview")), ("health", "Health", "", ("page", "health")),
                                        ("services", "Services", "", ("view", "services")), ("hardware", "Hardware", "", ("view", "hardware"))]),
    "captain": ("CAPTAIN'S LOG", lambda d, ui: [("rank", "Rank & XP", "", ("page", "captain")), ("orders", "Standing orders", "", ("view", "orders")),
                                               ("medals", "Achievements", str(len(achievements(d, ui))), ("menu", "medals")),
                                               ("traits", "Personality", "", ("view", "traits")), ("history", "Latest entries", "", ("view", "history")),
                                               ("logbook", "So far", "", ("view", "logbook"))]),
    "medals": ("ACHIEVEMENTS", menu_medals),
    "talk": ("TALK TO ME", menu_talk),
    "display": ("DISPLAY", lambda d, ui: [("hold", "Turn pages again", "", ("do", "release")) if ui.held else ("hold", "Keep one page", "", ("menu", "hold")),
                                         ("flair", "Flair", LEVELS[(ui.flair | ui.choice)["flair"]].split()[0], ("menu", "flair")),
                                         ("small", "OLED", LEVELS.get((ui.actions.oled_flair() or {}).get("level"), "").split(" ")[0], ("menu", "oled")),
                                         ("pace", "Page time", f"{ui.seconds}s" if ui.seconds else "normal", ("do", "pace")),
                                         ("dark", "Light off", "", ("do", "dark")), ("oled", "Status on the OLED", "", ("do", "oled"))]),
    "hold": ("KEEP ON SCREEN", lambda d, ui: [(k, SHORT[k], "", ("hold", k)) for k in ui.able(d)]),
}
SHORT = {"overview": "Overview", "time": "Time & date", "power": "Power", "environment": "Climate & light", "probes": "Temp probes", "navigation": "Navigation",
         "voyage": "Voyage", "trip": "Trip", "mesh": "Mesh radio", "network": "Network", "health": "Health", "captain": "Captain's Log", "weather": "Weather"}
# Select on an instrument page: what belongs to it, without a way through the menu.
RELATED = {"overview": "system", "time": "around", "power": "power", "environment": "around", "probes": "around", "navigation": "trips", "voyage": "trips",
           "trip": "trips", "mesh": "radio", "network": "radio", "health": "system", "captain": "captain", "weather": "around"}

QUESTIONS = {"start": ["Start a new trip?", ""], "pause": ["Pause this trip?", "Nothing is counted."], "resume": ["Resume this trip?", ""],
             "end": ["End this trip?", "It will be saved."], "lock": ["Lock the buttons?", "Opening takes {n} taps"],
             "off": ["Shut PirateBox down?", "Wi-Fi and site stop."]}
OFF_SURE = {12: (UP, YES), 5: (DOWN, UP)}        # the second question: two different buttons, in this order


def menu_page(d, ui, name):
    out = [("hold", "Turn pages again", "", ("do", "release")) if ui.held == name else ("hold", "Keep on screen", "", ("hold", name))]
    extra = [e for e in MENUS[RELATED[name]][1](d, ui) if e[3] != ("page", name)]
    return out + extra + [("main", "Main menu", "", ("menu", "main"))]


# --- Personality ---------------------------------------------------------------------------------

HELLOS = ("Ahoy, Captain!", "There you are!", "Good to see you.", "Welcome to the helm.", "Aye? I'm listening.", "Hello yourself!")
AGAIN = ("Hello again!", "Yes, still here.", "That tickles!", "You again? Lovely.", "My panel is blushing.", "Any more and I purr.")
PARROT = ("Squawk! Pieces of eight bits!", "It leans into your finger.", "It bit the cursor.", "Squawk! Who's a good box?", "There is no parrot. Shh.",
          "It is asleep. Mostly.", "It says you smell of sea.", "Feather found in the fan.")
COIN = (("Heads!", "The captain smiles."), ("Tails!", "The ship sails on."))
RARE_COIN = ("It landed on edge!", "Nobody move.")


class Interface:
    def __init__(self, actions, lock=None, rng=None):
        self.actions, self.lock, self.rng = actions, lock or Lock(), rng or random.Random()
        self.quips = Quips(self.rng)
        self.opts = touch_settings(None)
        self.pad = 5                    # keys on the panel: 5 or 12
        self.stack = []                 # what is open, the deepest last; empty: the pages rotate
        self.note = None                # (rows, until): a short message over everything
        self.held = None                # a page that stays
        self.seconds = None             # page time chosen here, until the next restart
        self.dark = False               # light off, chosen here
        self.flair = {"flair": "normal", "fl_often": "sometimes", "fl_still": False}   # as set on the admin page
        self.choice = {}                # chosen here instead
        self.play = None                # (name, steps) for the Director
        self.touched = -1e9
        self.woken = -1e9               # a touch that only switched the light on
        self.hint_until = -1e9
        self.drawn = None               # (what kind of screen, when it was shown or None)
        self.picked = None              # the entry under the cursor as drawn
        self.pending = None             # (action, id, until): waiting for the Voyage Computer
        self.leaving = None             # (begin, last time it was on the screen): the countdown to the shutdown
        self.gone = None                # the shutdown was asked for, at this time
        self.hellos = collections.deque(maxlen=4)
        self.locked_out = False

    # -- state

    def configure(self, opts):
        self.opts = opts
        self._code()
        if not opts["enabled"]:
            self.close()
            self.held, self.seconds, self.dark = None, None, False

    def use(self, pad):
        """Which panel there is. Another one than before begins from the start."""
        if pad in (5, 12) and pad != self.pad:
            self.pad = pad
            self.close()
            self._code()

    def _code(self):
        if self.pad == 12:
            self.lock.use(tuple(int(k) for k in self.opts["unlock12"].split()), True)
            self.lock.words = {k: label(k, self.opts) for k in KEYS}
        else:
            self.lock.use(tuple(int(k) for k in self.opts["unlock"]), False)

    def close(self):
        self.stack, self.note, self.play, self.pending, self.leaving = [], None, None, None, None
        self.hint_until = -1e9

    def showing(self, now):
        """Does the interface, not the rotation, own the screen?"""
        return bool(self.stack or self.leaving or self.gone or (self.note and now < self.note[1]) or self.lock_help(now))

    def lock_help(self, now):
        return self.lock.locked and now < self.lock.help_until

    def next_change(self, now):
        """Seconds until something here ends by itself, at most one."""
        if self.leaving:
            return 0.2
        ends = [self.note[1] if self.note else None, self.hint_until, self.lock.help_until, self.pending and self.pending[2]]
        return max(0.05, min([1.0] + [e - now for e in ends if e and e > now]))

    def waiting(self):
        return bool(self.pending or self.leaving or self.gone)

    def able(self, d):
        return [k for k, (_, f) in pages.PAGES.items() if f(d)]

    def interrupted(self):
        """A warning took the screen: nothing half-answered may survive it."""
        self.stack = [x for x in self.stack if x["kind"] != "ask"]
        self.note, self.play, self.leaving = None, None, None
        self.lock.got = 0
        self.drawn = None

    def tick(self, now):
        """Time passes: page rotation returns, the lock closes by itself."""
        self.lock.tick(now)
        if self.stack and now - self.touched >= min(self.opts["timeout"], OFF_ASK_S if self.stack[-1]["name"] == "off" else 1e9) and not self.pending:
            self.close()
        if self.leaving and now - self.leaving[1] > 3.0:
            self.leaving = None                # it was not to be seen: then nobody could have stopped it
        if self.gone and now - self.gone >= OFF_ANSWER_S:
            self.gone = None
            self.say(now, "STILL RUNNING", "Nothing was switched", "off. Use the old", "button: hold it 4 s.", seconds=10.0)
            self.actions.react("confused", "Hm. Still here.", 4.0, True)
        after = self.opts["lock_after"] * 60
        if self.opts["enabled"] and after and not self.lock.locked:
            if self.touched < 0:
                self.touched = now             # counted from the start of the service
            elif now - self.touched >= after:
                self.close()
                self.lock.set(True, "no touch for a while")

    # -- buttons

    def press(self, b, began, now, d, page=None, at=0):
        """One clean tap. `page` is the instrument page on screen, `at` which of its screens."""
        if not self.opts["enabled"]:
            return
        if self.lock.locked:
            self.close()
            if self.lock.press(b, now):
                self.say(now, "CONTROLS OPEN", "", "Welcome back,", "Captain.")
                self.actions.react("happy", "Unlocked", 3.0, True)
                self.touched, self.drawn = now, None      # this tap is spent
            return
        if self.gone:
            return
        if self.stay_up(now):
            return
        if self.drawn is None or self.drawn[1] is None or began <= self.drawn[1]:
            return                                        # meant for an earlier screen
        self.touched = now
        if self.note and now < self.note[1]:
            self.note = None                              # any tap clears a message, and does only that
            self.drawn = None
            return
        if self.pending:
            return
        top = self.stack[-1] if self.stack else None
        if self.pad == 12:
            if b >= 10:
                self._shortcut(self.opts[KEYS[b][0]], now)
                return
            b = KEYPAD[b]
        if b == HOME:
            at_main = top is not None and top["kind"] == "menu" and top["name"] == "main"
            self.close()
            if not at_main:
                self.open(("menu", "main"))
            self.actions.react("blink")
            return
        if top is None:
            self._from_rotation(b, now, d, page, at)
        elif b == BACK:
            self.stack.pop()
        else:
            getattr(self, "_" + top["kind"] + ("12" if self.pad == 12 else ""))(top, b, now, d)

    def stay_up(self, now):
        """Any touch at all during the countdown, a clean tap or not, ends it."""
        if not self.leaving:
            return False
        self.touched, self.drawn, self.leaving = now, None, None
        self.say(now, "Staying up!", "", "Nothing was switched", "off.")
        self.actions.react("happy", "Staying up!", 3.0, True)
        return True

    def _shortcut(self, name, now):
        """One of the keypad's last three keys: opens its thing, again closes it."""
        what = SHORTCUTS.get(name)
        if what is None:
            return
        top = self.stack[-1] if self.stack else None
        again = len(self.stack) == 1 and (top["kind"], top["name"]) == what
        self.close()
        if name in ("talk", "shows") and not self.opts["play"]:
            self.say(now, "Not today.", "", "Switched off on the", "admin page.")
        elif not again:
            self.open(what)
            self.actions.react("blink")

    # The keypad. Sideways: another one of the same kind. Up and down: within it.

    def _page12(self, top, b, now, d):
        name = top["name"]
        if b == SELECT:
            self.stack.append({"kind": "menu", "name": "page:" + name, "at": 0, "key": None})
        elif b in (UP, DOWN):
            top["i"] = max(0, min(len(self.page_screens(name, d)) - 1, top["i"] + (1 if b == DOWN else -1)))
        elif b in (LEFT, RIGHT):
            able = [p for p in pages.PAGES if p in self.able(d) or p == name]
            top["name"], top["i"] = able[(able.index(name) + (1 if b == RIGHT else -1)) % len(able)], 0
            self.actions.react("look_right" if b == RIGHT else "look_left")
        elif b == NO:
            if self.held == name:
                self.do_release(now, d)
            else:
                self.open(("hold", name), now, d)
        elif b == YES:
            self.play = ("picture:" + name, None)         # the Director draws it

    def _menu12(self, top, b, now, d):
        if b in (NO, YES):                                # a leap, but never round the corner
            items = self.entries(top, d)
            at = next((i for i, e in enumerate(items) if e[0] == top["key"]), min(top["at"], len(items) - 1))
            at = max(0, min(len(items) - 1, at + (LEAP if b == YES else -LEAP)))
            top["at"], top["key"] = at, items[at][0]
        elif b == LEFT:
            self.stack.pop()
        else:
            self._menu(top, SELECT if b == RIGHT else b, now, d)

    def _view12(self, top, b, now, d):
        if b in (LEFT, RIGHT) and top["name"] in ("trip", "voyage", "medal"):
            ids = [a["name"] for a in achievements(d, self)] if top["name"] == "medal" else [t.get("id") for t in view_trips(top["name"])(d, self)]
            if top["arg"] in ids:
                to = ids[(ids.index(top["arg"]) + (1 if b == RIGHT else -1)) % len(ids)]
                top["arg"], top["i"] = to, 0
                if len(self.stack) > 1:                   # BACK then lands on this one
                    self.stack[-2]["key"] = str(to)
        elif b not in (NO, YES):
            self._view(top, {LEFT: UP, RIGHT: DOWN}.get(b, b), now, d)

    def _ask12(self, top, b, now, d):
        if top.get("sure") is not None:
            self._sure(top, b, now)
        elif b in (YES, NO):                                # every other key leaves the question standing
            self._ask(top, 1 if b == YES else 2, now, d)

    def page_screens(self, name, d):
        """The screens of an instrument page; on the keypad also what lies below it."""
        screens = pages.PAGES[name][1](d)
        if self.pad != 12 or not screens:
            return screens
        if not d.get("trips_shown", True) and name in ("navigation", "voyage", "trip"):
            return screens
        return list(screens) + [s for v in DEEPER.get(name, ()) for s in VIEWS[v](d, self)]

    def _from_rotation(self, b, now, d, page, at):
        page = page if page in pages.PAGES else self.held or "overview"
        if b == BACK:
            if self.held:
                self.held = None
                self.say(now, "Pages turn again.", "")
            else:
                self.open(("view", "help"))
            return
        self.stack = [{"kind": "page", "name": page, "i": at}]
        if self.opts["hints"]:
            self.hint_until = now + HINT_S
        (self._page12 if self.pad == 12 else self._page)(self.stack[-1], b, now, d)

    def _page(self, top, b, now, d):
        if b == SELECT:
            self.stack.append({"kind": "menu", "name": "page:" + top["name"], "at": 0, "key": None})
            return
        step = 1 if b == DOWN else -1
        n = len(pages.PAGES[top["name"]][1](d))
        if 0 <= top["i"] + step < n:
            top["i"] += step
            return
        able = self.able(d) or ["overview"]
        order = list(pages.PAGES)
        here = order.index(top["name"])
        ring = [order[(here + step * k) % len(order)] for k in range(1, len(order) + 1)]
        top["name"] = next(p for p in ring if p in able)
        top["i"] = 0 if step > 0 else max(0, len(pages.PAGES[top["name"]][1](d)) - 1)
        self.actions.react("look_right" if step > 0 else "look_left")

    def entries(self, top, d):
        name = top["name"]
        return (menu_page(d, self, name[5:]) if name.startswith("page:") else MENUS[name][1](d, self)) or [("none", "Nothing here now", "", ("back",))]

    def _menu(self, top, b, now, d):
        items = self.entries(top, d)
        at = next((i for i, e in enumerate(items) if e[0] == top["key"]), min(top["at"], len(items) - 1))
        if b in (UP, DOWN):
            at = (at + (1 if b == DOWN else -1)) % len(items)
            top["at"], top["key"] = at, items[at][0]
            return
        chosen = next((e for e in items if e[0] == self.picked), None)
        if chosen is not None:                            # else it has just gone: draw again first
            self.open(chosen[3], now, d)

    def _view(self, top, b, now, d):
        n = len(self._screens(top, d))
        if b == SELECT:
            if n > 1:
                top["i"] = (top["i"] + 1) % n
            return
        top["i"] = max(0, min(n - 1, top["i"] + (1 if b == DOWN else -1)))

    def _sure(self, top, b, now):
        """The second question of the shutdown. One wrong button and it is over."""
        want = OFF_SURE[self.pad]
        if b != want[top["sure"]]:
            self.stack.pop()
            self.say(now, "All right.", "Nothing was switched", "off.")
        elif top["sure"] + 1 < len(want):
            top["sure"] += 1
        else:
            self.close()
            self.leaving = (now, now)
            self.actions.react("sleeping", "Good night, Captain!", OFF_S + 2, True)

    def _ask(self, top, b, now, d):
        if top.get("sure") is not None:
            self._sure(top, b, now)
            return
        if b not in (1, 2):
            return
        if top["name"] == "off" and b == 1:
            top["sure"] = 0                               # not the next screen yet: see _draw
            return
        self.stack.pop()
        if b == 2:
            self.say(now, "All right.", "Nothing was changed.")
            return
        if top["name"] == "lock":
            self.close()
            self.lock.set(True, "panel")
            self.say(now, "CONTROLS LOCKED", "", "Touch any button to", "see how to open them")
            self.actions.react("smug", "Locked. Aye.", 3.0, True)
            return
        if top["name"] not in TRIP_WORDS or not self.opts["trips"]:
            return
        rid = self.actions.trip(top["name"])
        if rid is None:
            self.say(now, "That did not work.", "", "Please use the", "admin page.")
            self.actions.react("confused", "Hm. No.", 3.0, True)
        else:
            self.pending = (top["name"], rid, now + ANSWER_S)

    # -- opening things

    def open(self, what, now=None, d=None):
        kind, *arg = what
        if kind == "menu":
            self.stack.append({"kind": "menu", "name": arg[0], "at": 0, "key": None})
        elif kind == "page":
            self.stack.append({"kind": "page", "name": arg[0], "i": 0})
        elif kind in ("view", "trip", "voyage", "medal"):
            self.stack.append({"kind": "view", "name": kind if kind != "view" else arg[0], "arg": arg[0], "i": 0})
        elif kind == "ask":
            self.stack.append({"kind": "ask", "name": arg[0]})
        elif kind == "back":
            self.stack.pop()
        elif kind == "say":
            self.say(now, *arg, seconds=5.0)
        elif kind == "hold":
            self.close()
            self.held = arg[0]
            self.say(now, "This page stays:", SHORT[arg[0]], "", "4 lets pages turn" if self.pad == 5 else "NO lets pages turn")
        elif kind == "do":
            getattr(self, "do_" + arg[0])(now, d, *arg[1:])

    def say(self, now, *rows, seconds=NOTE_S):
        self.note = ([centre(r) for r in rows] + [""] * 4)[:4], now + seconds

    def perform(self, name, steps, face, text="", seconds=6.0):
        self.play = (name, steps)
        self.actions.react(face, text, seconds, True)

    # -- personality, and the display

    def do_hello(self, now, d):
        self.hellos.append(now)
        tired = len(self.hellos) == 4 and now - self.hellos[0] < 180
        line = self.rng.choice(AGAIN if tired else HELLOS)
        name = clean(scenes.ship(d))
        top = f"♥ {name} ♥" if len(name) <= 16 else name
        self.perform("hello", scenes._card([top, "", *wrap(line)] if tired else [top, part_of_day(d) + "!", *wrap(line)], 3.5), "excited" if tired else "happy", "Ahoy!")

    def do_heart(self, now, d):
        self.perform("heart", scenes.heartbeat(), "heart", "", 10.0)

    def do_how(self, now, d):
        """Only what is known to be true."""
        word = pages.condition(d)
        pct, _, flow = pages.battery(d)
        guests = pages.visitors(d)
        c = pages.esp32.current_climate(d["esp"])
        temp = get(c, "temp_c", kind=float)
        if word != "All's well":
            first, face = {"No status": "I can't feel my legs.", "Service down": "Something's broken.", "5V low": "A bit weak just now."}.get(word, word), "confused"
        else:
            first, face = self.rng.choice(("All's well, Captain.", "Shipshape!", "Never better.")), "happy"
        lines = []
        if pct is not None:
            lines.append("Hungry: " + f"est {pct:.0f}%" if pct < 35 and flow == "discharging" else f"Hold est {pct:.0f}% full")
        if temp is not None:
            lines.append(("Warm" if temp >= 38 else "Chilly" if temp < 10 else "Cosy") + " in here: " + pages.degrees(temp, d["temp_unit"], 0))
        if guests is not None:
            lines.append("No guests just now." if not guests else f"{guests:.0f} aboard. Company!")
        self.perform("how", scenes._card([first] + lines[:3], 5.0), face, "How kind!")

    def do_quip(self, now, d):
        self.perform("quip", scenes.quip(d, self.quips), "smug")

    def do_who(self, now, d):
        name, title = clean(scenes.ship(d)), get(d["prog"], "title", kind=str)
        traits = [v for v in (get(d["prog"], "traits", kind=dict) or {}).values() if isinstance(v, str)]
        rows = ["I am", name, clean(title or ""), shorter(self.rng.choice(traits) + " by nature", COLS) if traits else ""]
        self.perform("who", scenes._card(rows, 5.0), "royal_welcome", "At your service")

    def do_coin(self, now, d):
        top, below = RARE_COIN if self.rng.random() < 0.02 else self.rng.choice(COIN)
        spin = [(pages_frame(["", centre("( | )" if i % 2 else "( O )"), "", centre("...")]), 0.25) for i in range(6)]
        self.perform("coin", spin + scenes._card([top, "", below], 3.0), "surprised", "Ooh!")

    def do_parrot(self, now, d):
        self.perform("parrot", scenes._card(["", *wrap(self.rng.choice(PARROT))], 3.5), "excited", "Squawk!")

    def do_show(self, now, d, name=None):
        if name is None:
            from piratebox_lcd_shows import FOR_ALL
            name = self.rng.choice(FOR_ALL)
        self.play = (name, None)                          # the Director makes it, and sends the OLED its part

    def do_flair(self, now, d, key="flair", value="normal"):
        self.choice = self.choice | {key: value}
        self.actions.flair(self.choice)
        if key == "flair":
            self.say(now, LEVELS[value], "", *{"normal": ("Calm and clear.",), "flair": ("Pages come alive.",), "max": ("Hold on to your hat!",)}[value])
            self.actions.face({"normal": "content", "flair": "happy", "max": "excited"}[value], LEVELS[value])

    def do_oledflair(self, now, d, key="level", value="normal"):
        sent = self.actions.oled_tell({"flair": {key: value}})
        if key == "level":
            self.say(now, *(("On the OLED:", LEVELS[value]) if sent else ("That did not work.",)))

    def do_oledplay(self, now, d, key="act:hats"):
        self.say(now, *(("Look at the OLED!",) if self.actions.oled_tell({"play": key}) else ("That did not work.",)))

    def do_silly(self, now, d):
        on = self.actions.silly()
        if on is None:
            self.say(now, "That did not work.")
        else:
            self.say(now, "Silly Mode is " + ("ON" if on else "OFF"), "", "Watch the OLED." if on else "Serious face on.")

    def do_release(self, now, d):
        self.close()
        self.held = None
        self.say(now, "Pages turn again.", "")

    def do_pace(self, now, d):
        self.seconds = PAGE_SECONDS[(PAGE_SECONDS.index(self.seconds) + 1) % len(PAGE_SECONDS)] if self.seconds in PAGE_SECONDS else PAGE_SECONDS[0]

    def do_dark(self, now, d):
        self.close()
        self.dark = True

    def do_oled(self, now, d):
        self.actions.status()
        self.say(now, "Look at the OLED:", "status for a moment.")

    # -- drawing

    def _screens(self, top, d):
        kind, arg = top["name"], top.get("arg")
        if kind in ("trip", "voyage"):
            t = next((t for t in view_trips(kind)(d, self) if t.get("id") == arg), None)
            return finished_trip(d, t) if t else book("TRIP", ["No longer kept"])
        if kind == "medal":
            a = next((a for a in achievements(d, self) if a["name"] == arg), None)
            if a is None:
                return book("ACHIEVEMENT", [])
            text, out = clean(a.get("description") or "No more is written."), []
            rows = wrap(text, rows=12)
            rows = [r for r in rows if r]
            at = get(a, "unlocked_at", kind=float)
            for i in range(0, len(rows), 3):
                out.append([shorter(a["name"], COLS)] + (rows[i:i + 3] + ["", ""])[:3])
            if at:
                out.append([shorter(a["name"], COLS), "", "Earned on", f"{day(at)} {time.localtime(at).tm_year}"])
            for i, s in enumerate(out):
                if len(out) > 1:
                    s[0] = pair(s[0], "▼" if i < len(out) - 1 else "▲")
            return out
        return VIEWS[kind](d, self)

    def frame(self, d, now):
        """-> four rows, or None while the instrument pages rotate."""
        rows, kind = self._draw(d, now)
        if self.drawn is None or self.drawn[0] != kind:
            self.drawn = (kind, None)
        return rows

    def shown(self, now):
        """The service has put the last frame on the panel."""
        if self.drawn is not None and self.drawn[1] is None:
            self.drawn = (self.drawn[0], now)

    def _draw(self, d, now):
        if self.lock_help(now):
            return self.lock.rows(), "lock"
        if self.pending:
            self._answer(d, now)
        if self.note:
            if now < self.note[1]:
                return self.note[0], "note"
            self.note = None
        if self.pending:
            return [centre("One moment..."), "", centre("Asking the Voyage"), centre("Computer")], "wait"
        if self.gone:
            return [centre("SHUTTING DOWN"), "", centre("Saving everything."), centre("Keep the power on!")], "gone"
        if self.leaving:
            self.leaving = (self.leaving[0], now)
            left = OFF_S - (now - self.leaving[0])
            if left > 0:
                return [centre(f"SHUTTING DOWN IN {math.ceil(round(left, 2))}"), "", centre("Any button stops it."), bar(left / OFF_S, COLS)], "leaving"
            self.leaving = None
            if self.drawn is not None and self.drawn[0] == "leaving" and self.drawn[1] is not None and self.actions.good_night():
                self.gone = now
                return self._draw(d, now)
            self.say(now, "That did not work.", "Nothing was switched", "off. Use the old", "button: hold it 4 s.", seconds=8.0)
            return self.note[0], "note"
        if not self.stack:
            return None, "rotation"
        top = self.stack[-1]
        if top["kind"] == "ask" and top.get("sure") is not None:
            first = top["sure"] == 0
            if self.pad == 12:
                return [centre("REALLY SHUT DOWN?"), centre("Tap ▲, then YES" if first else "Now tap YES"), "", "NO: stay up"], f"sure {top['sure']}"
            return [centre("REALLY SHUT DOWN?"), centre("Tap 3, then 1" if first else "Now tap 1"), "", "2: stay up"], f"sure {top['sure']}"
        if top["kind"] == "ask":
            q = QUESTIONS[top["name"]]
            return [centre(q[0]), centre(q[1].format(n=len(self.lock.code))), "", "1:YES  2:NO   4:BACK" if self.pad == 5 else "NO  (tap one)    YES"], "ask " + top["name"]
        if top["kind"] == "menu":
            return self._draw_menu(top, d), "menu " + top["name"]
        if top["kind"] == "view":
            screens = self._screens(top, d)
            top["i"] = min(top["i"], len(screens) - 1)
            return screens[top["i"]], "view " + top["name"]
        screens = self.page_screens(top["name"], d) or [[centre(SHORT[top["name"]]), "", centre("Nothing to show now"), ""]]
        top["i"] = min(top["i"], len(screens) - 1)
        rows = (list(screens[top["i"]]) + [""] * 4)[:4]
        if now < self.hint_until:
            rows[3] = "▲▼page 2:more 5:menu" if self.pad == 5 else hint12(rows)
        return rows, "page"

    def _draw_menu(self, top, d):
        items = self.entries(top, d)
        at = next((i for i, e in enumerate(items) if e[0] == top["key"]), None)
        if at is None:
            at = min(top["at"], len(items) - 1)
        top["at"], top["key"] = at, items[at][0]
        self.picked = items[at][0]
        name = top["name"]
        title = SHORT[name[5:]].upper() if name.startswith("page:") else MENUS[name][0]
        first = max(0, min(at - 1, len(items) - 3))
        out = [pair(title, f"{at + 1}/{len(items)}")]
        for row in range(3):
            i = first + row
            if i >= len(items):
                out.append("")
                continue
            arrow = "▲" if row == 0 and first > 0 else "▼" if row == 2 and i < len(items) - 1 else " "
            out.append(("▶" if i == at else " ") + pair(items[i][1], items[i][2], COLS - 2) + arrow)
        return out

    def _answer(self, d, now):
        action, rid, until = self.pending
        ack = d.get("trip_ack")
        if isinstance(ack, dict) and ack.get("id") == rid:
            self.pending, self.touched = None, now
            text = str(ack.get("text") or "")
            if ack.get("ok") is True:
                short = "not kept" in text
                self.say(now, *(("Trip ended.", "", "Under a minute,", "so it was not kept.") if short else TRIP_WORDS[action]), seconds=3.0)
                self.stack = [{"kind": "menu", "name": "main", "at": 0, "key": None}] + ([{"kind": "page", "name": "trip", "i": 0}] if action != "end" else [])
                self.actions.react("happy" if not short else "idle", {"start": "Cast off!", "end": "Home again."}.get(action, "Aye aye!"), 4.0, True)
            else:
                self.say(now, *wrap(text or "It did not work.", rows=4), seconds=4.0)
                self.actions.react("confused", "Hm.", 3.0, True)
        elif now >= until:
            self.pending = None
            self.say(now, "No answer yet.", "Look at the trip", "before you try", "again.", seconds=5.0)
            self.actions.react("confused", "Hm?", 3.0, True)

    def keys12(self, now, show=None):
        """The same for the keypad. `show`: an animation is running, "gallery" if asked for."""
        o, blank = self.opts, [""] * 12
        if not o["enabled"]:
            return blank
        if self.lock.locked:
            return ["Tap" if self.lock.code[self.lock.got] == k else "" for k in KEYS] if self.lock_help(now) else ["How to open"] * 12
        if show:
            out = ["End it"] * 12
            if show == "gallery":
                out[3], out[5] = "Previous animation", "Next animation"
            return out
        if self.note and now < self.note[1]:
            return ["OK"] * 12
        if self.pending:
            return blank
        if self.leaving or self.gone:
            return ["Stop"] * 12 if self.leaving else blank
        top = self.stack[-1] if self.stack else None
        if top and top.get("sure") is not None:
            want = OFF_SURE[12][top["sure"]]
            return ["Tap" if KEYPAD.get(k) == want else "Stay up" for k in KEYS]
        last = [CHOICES[o[KEYS[k][0]]].capitalize() for k in (10, 11, 12)]
        kind = top["kind"] if top else None
        if kind == "ask":
            return ["Back", "", "Menu", "", "", "", "NO", "", "YES"] + last
        if kind == "menu":
            return ["Back", "Up", "Close menu" if top["name"] == "main" else "Menu", "Back", "Open", "Open", f"{LEAP} up", "Down", f"{LEAP} down"] + last
        if kind == "view":
            return ["Back", "Up", "Menu", "Previous", "Next", "Next", "", "Down", ""] + last
        kept = self.held is not None and (top is None or top["name"] == self.held)
        return ["Back" if top else "Turn pages" if self.held else "Help", "Less", "Menu", "Previous page", "Actions", "Next page",
                "Let pages turn" if kept else "Keep this page", "More", "Picture"] + last

    def keys(self, now):
        """What the five buttons do right now, for the preview and the tests."""
        if not self.opts["enabled"]:
            return ["", "", "", "", ""]
        if self.lock.locked:
            return ["1", "2", "3", "4", "5"] if self.lock_help(now) else ["How to open"] * 5
        if self.note and now < self.note[1]:
            return ["OK"] * 5
        if self.pending:
            return ["", "", "", "", ""]
        if self.leaving or self.gone:
            return ["Stop" if self.leaving else ""] * 5
        top = self.stack[-1] if self.stack else None
        if top and top.get("sure") is not None:
            return ["Tap" if b == OFF_SURE[5][top["sure"]] else "Stay up" for b in (1, 2, 3, 4, 5)]
        if top is None:
            return ["Previous page", "Actions", "Next page", "Turn pages" if self.held else "Help", "Menu"]
        if top["kind"] == "ask":
            return ["YES", "NO", "", "Back", "Menu"]
        if top["kind"] == "page":
            return ["Previous page", "Actions", "Next page", "Back", "Menu"]
        home = "Close menu" if top["kind"] == "menu" and top["name"] == "main" else "Menu"
        return ["Up", "Select" if top["kind"] == "menu" else "Next", "Down", "Back", home]


def hint12(rows):
    """The key to the keypad on a page's last row, with arrows if the display has
    room for them: it knows eight own characters at a time."""
    from piratebox_lcd_panel import SYMBOLS
    own = {c for row in rows[:3] for c in row if c in SYMBOLS} | set("◀▶▲▼")
    return "◀▶page ▲▼more OK:do " if len(own) <= 8 else "</>page ^v more OK"


def pages_frame(rows):
    from piratebox_lcd_panel import lines
    return lines(*rows)

#!/usr/bin/env python3
"""Optional 20x4 character LCD: a second, glanceable instrument panel next to
the OLED. Design, wiring and activation: docs/LCD-20X4.md.

OFF BY DEFAULT, three times over: piratebox-lcd.service is not enabled, the
hardware file /etc/piratebox/lcd.conf says approved=no, and the admin page's
switch is off. Only `daemon`, `identify` and `trial` ever open an I2C bus, and
only bus 7, the LCD's own: battery monitor, clock and OLED live on bus 1.

  piratebox_lcd.py show [page|scene|all] [--demo home|voyage|emergency|bare]
  piratebox_lcd.py html FILE          a preview page to open in any browser
  piratebox_lcd.py check              is the hardware file valid? (opens nothing)
  piratebox_lcd.py identify|trial     with the LCD wired, see the guide
  piratebox_lcd.py heart              shows the heart on the running LCD now
  piratebox_lcd.py daemon | answer    used by systemd
"""
import argparse
import base64
import collections
import copy
import json
import logging
import os
import random
import re
import secrets
import signal
import sys
import threading
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import piratebox_lcd_flair as flair  # noqa: E402
import piratebox_lcd_gauges as gauges  # noqa: E402
import piratebox_lcd_pages as pages  # noqa: E402
import piratebox_lcd_power as power  # noqa: E402
import piratebox_lcd_scenes as scenes  # noqa: E402
import piratebox_lcd_shows as shows  # noqa: E402
import piratebox_lcd_ui as lcd_ui  # noqa: E402
import piratebox_shutdown  # noqa: E402
import piratebox_touch as touch  # noqa: E402
from piratebox_lcd_panel import (COLS, ROWS, SYMBOLS, Screen, SimPanel, centre, lines, open_bus, pinmap, rom)  # noqa: E402
from piratebox_quips import Quips  # noqa: E402

log = logging.getLogger("piratebox-lcd")
HARDWARE = "/etc/piratebox/lcd.conf"
SETTINGS = "/var/www/html/data/lcd.json"
STATE = "/run/piratebox-lcd/state.json"
TRIP_ASK = "/run/piratebox-lcd/trip-request.json"
LOCK_ASKED = "/var/www/html/data/touch-lock.json"   # the admin page's "lock" or "open"
SILLY = "/tmp/piratebox/silly"
ASKED = "/var/www/html/data/lcd-heart.json"      # {"at": time, "show": name or absent = heart}: the admin page's buttons, or `heart`
FLAIR_FILE = "/var/lib/piratebox-panel/flair.json"  # chosen in the onboard menu; holds until the admin page is saved again
OLED_STATE = "/run/piratebox-sensors/oled-flair.json"
ASKED_FOR_S = 20.0                  # older than this is not "now" any more
BUS = 7                             # its own wires (GPIO5/6); not a setting, so it cannot point at bus 1
ADDRESSES = tuple(range(0x20, 0x28)) + tuple(range(0x38, 0x40))     # PCF8574, PCF8574A
RETRY_S = (5, 10, 30, 60, 120, 300)
STILL_FIRST = ("environment", "health", "time", "power")
MOVING_FIRST = ("voyage", "trip", "navigation")
MOVING_HOLD_S = 180.0               # a red light is not the end of the journey
HEART_EVERY = {"rare": (3 * 3600, 6 * 3600), "sometimes": (45 * 60, 100 * 60), "often": (15 * 60, 30 * 60)}
QUIP_EVERY = (35 * 60, 80 * 60)
EVENT_KEEP_S = 1800.0
HOLD_5V = (10, 1800)                # allowed "seconds of healthy 5 V before the light returns"
HOLD_5V_MAX_S = 300.0               # strict mode only: repeated dips lengthen the wait, at most to this (or the setting, if longer)
DIP_AGAIN_S = 120.0                 # strict mode only: a dip this soon after the light returned counts as repeated
RESYNC_S = 600.0
WARN_S, WARN_EVERY_S = 6.0, 30.0     # a warning over the menu: how long, how often


# --- Settings -----------------------------------------------------------------

DEFAULTS = {
    "enabled": False, "mode": "auto", "page": "overview", "pages": list(pages.PAGES), "seconds": 8, "durations": {},
    "personality": True, "heart": "sometimes", "backlight": "auto", "saver": True, "uv_mode": "adaptive", "sustain_5v": 12, "hold_5v": 20, "stealth": False,
    "night": False, "night_from": "22:00", "night_to": "07:00", "motion": "show",
    # Flair (docs/LCD-FLAIR.md); "normal" leaves everything as it was. flair_at marks a save of the admin page.
    "flair": "normal", "fl_turns": True, "fl_big": True, "fl_shows": True, "fl_events": True, "fl_oled": True, "fl_startup": True, "fl_still": False,
    "fl_often": "sometimes", "fl_speed": "normal", "flair_at": "",
}
FLAIR_SWITCHES = ("fl_turns", "fl_big", "fl_shows", "fl_events", "fl_oled", "fl_startup", "fl_still")


def settings(raw):
    """The admin page's file, every value checked again; anything odd becomes
    the default. A missing or broken file means: off."""
    raw = raw if isinstance(raw, dict) else {}
    s = dict(DEFAULTS)
    for k in ("enabled", "personality", "saver", "stealth", "night", *FLAIR_SWITCHES):
        if isinstance(raw.get(k), bool):
            s[k] = raw[k]
    for k, allowed in (("mode", ("auto", "fixed")), ("page", pages.PAGES), ("heart", (*HEART_EVERY, "off")),
                       ("backlight", ("auto", "on", "off")), ("motion", ("show", "visitors", "hide")),
                       ("flair", flair.LEVELS), ("fl_often", lcd_ui.OFTEN), ("fl_speed", tuple(flair.SPEED))):
        if isinstance(raw.get(k), str) and raw[k] in allowed:
            s[k] = raw[k]
    for k in ("night_from", "night_to"):
        if isinstance(raw.get(k), str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", raw[k]):
            s[k] = raw[k]
    if isinstance(raw.get("flair_at"), str) and re.fullmatch(r"[0-9a-f]{0,32}", raw["flair_at"]):
        s["flair_at"] = raw["flair_at"]
    sec = lambda v: isinstance(v, int) and not isinstance(v, bool) and 4 <= v <= 120  # noqa: E731
    if sec(raw.get("seconds")):
        s["seconds"] = raw["seconds"]
    for k, (least, most) in (("hold_5v", HOLD_5V), ("sustain_5v", power.SUSTAIN_5V)):
        v = raw.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and least <= v <= most:
            s[k] = v
    # Before the three modes there was one switch. Who had switched it off, meant it.
    if isinstance(raw.get("uv_mode"), str) and raw["uv_mode"] in power.MODES:
        s["uv_mode"] = raw["uv_mode"]
    elif raw.get("saver_5v") is False:
        s["uv_mode"] = "off"
    if isinstance(raw.get("durations"), dict):
        s["durations"] = {k: v for k, v in raw["durations"].items() if k in pages.PAGES and sec(v)}
    if isinstance(raw.get("pages"), list):
        s["pages"] = list(dict.fromkeys(p for p in raw["pages"] if isinstance(p, str) and p in pages.PAGES)) or ["overview"]
    return s


class Hardware:
    """/etc/piratebox/lcd.conf, owned by root: what is wired, and whether the
    operator approved it. The website can not change any of this."""

    def __init__(self, text):
        v = {"approved": "no", "address": "0x27", "pinmap": "common", "backlight_active": "high"}
        for line in text.splitlines():
            line = line.split("#")[0].strip()
            if not line:
                continue
            k, eq, val = (p.strip() for p in line.partition("="))
            if not eq or k not in v:
                raise ValueError(f"lcd.conf: cannot use '{line}'")
            v[k] = val
        self.approved = v["approved"] == "yes"
        try:
            self.address = int(v["address"], 16)
        except ValueError:
            raise ValueError("lcd.conf: the address looks like 0x27") from None
        self.pins, self.pin_name = pinmap(v["pinmap"]), v["pinmap"]
        if v["approved"] not in ("yes", "no") or v["backlight_active"] not in ("high", "low"):
            raise ValueError("lcd.conf: approved is yes or no, backlight_active is high or low")
        self.bl_high = v["backlight_active"] == "high"
        check_address(self.address)


def check_address(address):
    if address not in ADDRESSES:
        raise ValueError(f"address 0x{address:02x} cannot be an LCD backpack (0x20-0x27 or 0x38-0x3f)")


def read_hardware(path=None):
    try:
        with open(path or HARDWARE) as f:
            return Hardware(f.read())
    except FileNotFoundError:
        return Hardware("")


# --- What is on the screen ----------------------------------------------------

BLANK = lines("", "", "", "")


class Director:
    """Chooses the frame. Pure: data, settings and a clock in, a frame out; the
    daemon and the preview use the same one."""

    def __init__(self, rng=None, greet=True, ui=None, flair_rng=None, guard=None):
        self.rng = rng or random.Random()
        self.flair = flair.Flair(flair_rng, self._face)     # its own dice: Normal rolls as it always did
        self.flair_faces = False
        self.last = None                        # the frame before this one
        self.by_hand = False                    # the scene was asked for, not offered
        self.was_locked = None
        self.flair_fault = False
        self.show_asked = None
        self.ui = ui                            # the touch panel's Interface, or None
        self.warn_until = self.warn_again = -1e9
        self.mode = None
        self.quips = Quips(self.rng)
        self.page, self.page_until, self.turn = None, 0.0, 0
        self.shown, self.visits = {}, collections.Counter()     # page -> last turn / visits
        self.scene, self.events = None, collections.deque(maxlen=4)
        self.scene_name = None
        self.warning, self.warning_since = None, 0.0
        self.moved_at = None
        self.greet = greet
        self.seen_ts = self.voyage = None
        self.baseline = False
        self.next_heart = self.next_quip = None
        self.heart_setting = None
        self.low_5v_at, self.dips = None, 0     # strict: last report of low 5 V; repeated dips so far
        self.guard = guard or power.Guard()     # adaptive, and the figures
        self.dark_because = self.light_in_s = None
        self.weak = False                       # a weak supply that counts, by the chosen mode
        self.heart_asked = False

    # moments worth marking
    def _notice(self, d, now):
        prog = d["prog"]
        if prog is None:
            return
        history = [h for h in prog.get("history") or [] if isinstance(h, dict) and isinstance(h.get("ts"), (int, float))]
        newest = max((h["ts"] for h in history), default=0)
        voyage = pages.get(prog, "ship", "voyage", "n")
        if not self.baseline:                       # what happened before we looked is no news
            self.baseline, self.seen_ts, self.voyage = True, newest, voyage
            return
        for h in history:
            if h["ts"] <= self.seen_ts:
                continue
            kind, label = h.get("kind"), str(h.get("label") or "")
            if kind == "level_up":
                self.events.append((now, "level-up", lambda d: scenes.level_up(d), {}))
            elif kind == "achievement":
                self.events.append((now, "achievement", lambda d, x=label: scenes.milestone("♪ ACHIEVEMENT ♪", x), {"title": "ACHIEVEMENT", "label": label}))
            elif kind == "order":
                self.events.append((now, "order", lambda d, x=label.removeprefix("Order carried out: "): scenes.milestone("ORDER CARRIED OUT", x),
                                    {"title": "ORDER DONE", "label": label.removeprefix("Order carried out: ")}))
        self.seen_ts = max(self.seen_ts, newest)
        if voyage != self.voyage:
            n, begins = (voyage, True) if voyage is not None else (self.voyage, False)
            self.events.append((now, "voyage", lambda d, n=n, b=begins: (scenes.voyage_begins if b else scenes.voyage_ends)(d, n), {"n": n, "ends": not begins}))
            self.voyage = voyage

    def _soon(self, now, span):
        return now + self.rng.uniform(*span)

    def _face(self, face, text="", seconds=3.0):
        """The OLED plays along with a Flair show. It only looks; its own service decides."""
        if self.flair_faces and self.ui is not None:
            self.ui.actions.face(face, text, seconds)

    def _moment(self, name, steps, d, s, now, level, **info):
        """A familiar scene, or with Flair its bigger version."""
        self._play(name, (level != "normal" and self.flair.dress(name, d, s, level, **info)) or steps, now)

    def _maybe_scene(self, d, s, now, light, level="normal"):
        """At a page change only, so no page is torn away for a pleasantry."""
        while self.events and now - self.events[0][0] > EVENT_KEEP_S:
            self.events.popleft()
        if s["heart"] != self.heart_setting:
            self.heart_setting = s["heart"]
            self.next_heart = self._soon(now, HEART_EVERY[s["heart"]]) if s["heart"] in HEART_EVERY else None
        if self.next_quip is None:
            self.next_quip = self._soon(now, QUIP_EVERY)
        if not s["personality"] or not light:
            self.greet = False
            return
        if self.greet:
            self.greet = False
            self._moment("hello", scenes.hello(d), d, s, now, level)
        elif self.events:
            _, name, make, info = self.events.popleft()
            self._moment(name, make(d), d, s, now, level, **info)
        elif self.next_heart is not None and now >= self.next_heart:
            self.next_heart = self._soon(now, HEART_EVERY[s["heart"]])
            self._moment("heart", scenes.heartbeat(), d, s, now, level)
        elif now >= self.next_quip:
            self.next_quip = self._soon(now, QUIP_EVERY)
            self._play("quip", scenes.quip(d, self.quips), now)

    def _play(self, name, steps, now, by_hand=False):
        self.by_hand = by_hand
        if not isinstance(steps, list):                      # a Flair show: made picture by picture
            self.scene, self.scene_name = flair.Reel(steps, self.flair.composer, now, self._face), name
            if self.flair_faces and self.ui is not None:
                self.ui.actions.duet(name)                  # the OLED may have a part of its own in it
            return
        ends, t = [], now
        for frame, seconds in steps:
            t += seconds
            ends.append((t, frame))
        if name == "heart" and self.ui is not None:          # the OLED smiles along
            if self.flair_faces:
                self._face("heart", "", min(15.0, t - now))
            else:
                self.ui.actions.react("heart", "", t - now, self.heart_asked)
        self.scene, self.scene_name = ends, name

    def tap(self, event, now, d, usable=True):
        """What the input service sent: a clean tap, or a touch it refused.
        `usable`: the LCD works. A dark LCD is not used blindly: if a
        protection or the operator keeps the light off, the buttons turn the
        OLED's pages instead, and the light stays off."""
        ui = self.ui
        if not ui.opts["enabled"]:
            return
        b, began = event.get("tap"), pages.get(event, "t0", kind=float)
        if ui.stay_up(now):
            return
        ui.use(event.get("keys", 5))
        if not isinstance(b, int) or isinstance(b, bool) or not 1 <= b <= ui.pad or began is None or not -0.5 <= now - began <= 5:
            ui.lock.refused(now)
            return
        usable = usable and d is not None
        dark = self.dark_because if usable else "no LCD"
        if dark in ("switched off at the panel", "night hours") and (dark != "night hours" or ui.opts["night_wake"]):
            if ui.lock.locked:
                self.touch(b, began, now, d)
            else:                                            # this tap is for the light only
                ui.dark, ui.woken, ui.drawn = False, now, None
        elif not dark:
            self.touch(b, began, now, d)
        elif ui.lock.locked:
            opened = ui.lock.press(b, now)
            if opened:
                ui.touched = now
                ui.actions.elsewhere({"locked": False})
                ui.actions.react("happy", "Unlocked", 3.0, True)
            elif now < ui.lock.help_until:
                ui.actions.elsewhere({"locked": True, "code": "".join(str(k) if ui.pad == 5 else touch.KEYS[k][2] for k in ui.lock.code), "got": ui.lock.got})
        else:
            ui.touched = now
            nav = b if ui.pad == 5 else touch.OLED_KEY.get(b)
            if nav is not None:
                ui.actions.elsewhere({"nav": nav})

    def touch(self, b, began, now, d):
        ui = self.ui
        if self.scene and not ui.lock.locked:                # ends the animation, and does only that
            if ui.drawn is not None:
                return
            offered = isinstance(self.scene, flair.Reel) and not self.by_hand
            if ui.pad == 12 and b in (4, 6) and self.by_hand and self.scene_name in shows.SHOWS:
                names = list(shows.SHOWS)                    # through the gallery, sideways
                ui.play = (names[(names.index(self.scene_name) + (1 if b == 6 else -1)) % len(names)], None)
            self.scene, self.page_until = None, now
            ui.touched = now
            if not offered:
                return
            ui.note, ui.drawn = None, ("rotation", began - 1.0)  # an ornament nobody asked for is no obstacle: the tap counts
        screens = self._screens(d, self.page) if self.page in pages.PAGES else []
        ui.press(b, began, now, d, self.page, (self.visits[self.page] - 1) % len(screens) if screens else 0)

    # light
    def _wait_5v(self, d, s, now):
        """Strict mode, as it was before there were modes: from the half-minute report.
        Seconds until the 5 V supply has been healthy for long enough; 0 = it
        has. Every low report starts the wait again. A dip soon after the light
        came back doubles it, so a fluctuating supply does not make it blink."""
        wait = lambda: min(s["hold_5v"] * 2.0 ** self.dips, max(s["hold_5v"], HOLD_5V_MAX_S))  # noqa: E731
        left = 0.0 if self.low_5v_at is None else max(0.0, self.low_5v_at + wait() - now)
        if pages.get(d["status"], "power", "undervoltage_now") is not True:
            return left
        if not left:                                # a new dip, not the same one
            again = self.low_5v_at is not None and now - (self.low_5v_at + wait()) < DIP_AGAIN_S
            self.dips = min(self.dips + 1, 10) if again else 0
        self.low_5v_at = now
        return wait()

    def light(self, d, s, now, level):
        """(on, why not). Stealth means no light whatever happens."""
        self.light_in_s = None
        wait_5v = self._wait_5v(d, s, now)
        self.guard.look(now, d["status"], s["uv_mode"], s["sustain_5v"], s["hold_5v"])
        if s["uv_mode"] == "strict":
            self.guard.follow_strict(wait_5v > 0, s["hold_5v"])
        else:
            wait_5v = self.guard.left(s["hold_5v"]) if s["uv_mode"] == "adaptive" else 0.0
        self.weak = self.guard.acting or (s["uv_mode"] == "strict" and pages.get(d["status"], "power", "undervoltage_now") is True)
        if s["stealth"]:
            return False, "stealth"
        if s["backlight"] == "off":
            return False, "switched off"
        if level in ("shutdown", "critical") or d["mode"] == "emergency":
            return True, None
        if s["saver"] and pages.get(d["status"], "ups", "alert", "level") == "low":
            return False, "battery low"
        if wait_5v or self.guard.acting:
            self.light_in_s = wait_5v
            return False, "5 V supply was low"
        if self.ui is not None and self.ui.dark and not self.ui.lock_help(now):
            return False, "switched off at the panel"
        if s["night"] and s["backlight"] == "auto" and not self._awake(now):
            t = pages.hhmm(d["local"])
            a, b = s["night_from"], s["night_to"]
            if (a <= t < b) if a <= b else (t >= a or t < b):
                return False, "night hours"
        return True, None

    def _awake(self, now):
        """In night hours the light comes on for whoever uses the buttons."""
        ui = self.ui
        return ui is not None and ui.opts["enabled"] and ui.opts["night_wake"] and (
            ui.lock_help(now) or now - max(ui.woken, -1e9 if ui.lock.locked else ui.touched) < ui.opts["timeout"])

    # pages
    def _screens(self, d, page):
        if page == "emergency":
            return [pages.emergency_page(d)]
        if page == "warning":
            return [self.warning] if self.warning else []
        return pages.PAGES[page][1](d)

    def _choose(self, d, s, now):
        if d["moving"]:
            self.moved_at = now
        moving = self.moved_at is not None and now - self.moved_at < MOVING_HOLD_S
        self.turn += 1
        if self.warning and self.page != "warning":
            # Every other turn at first; after ten minutes every fourth.
            if now - self.warning_since < 600 or self.turn - self.shown.get("warning", 0) >= 4:
                return "warning"
        if d["mode"] == "emergency":
            wanted = ["emergency", "power", "weather", "network", "time"]
        elif self.ui is not None and self.ui.held:
            wanted = [self.ui.held]
        elif s["mode"] == "fixed":
            wanted = [s["page"]]
        else:
            wanted = s["pages"]
        able = [p for p in wanted if self._screens(d, p)] or ["overview"]
        first = ("emergency",) if d["mode"] == "emergency" else MOVING_FIRST if moving else STILL_FIRST
        waited = lambda p: (self.turn - self.shown.get(p, -len(able) + able.index(p))) * (2.0 if p in first else 1.0)  # noqa: E731
        others = [p for p in able if p != self.page] or able
        # Longest wait wins, pages that matter now count double, ties go by order.
        return max(others, key=lambda p: (waited(p), -able.index(p)))

    def next_page(self, now):
        """For a future shared button: leave the page at the next tick."""
        self.page_until, self.scene = now, None

    def tick(self, d, s, now):
        """-> (frame, backlight on, seconds to wait: never over one, so that a
        warning does not have to wait for a long greeting to end)"""
        if self.ui is not None:
            self.ui.flair = {k: s[k] for k in lcd_ui.FLAIR}
            s = s | self.ui.choice
        if self.flair_fault:
            s = s | {"flair": "normal"}
        try:
            frame, on, wait = self._tick(d, s, now)
        except Exception:  # noqa: BLE001 - an ornament may never cost a warning
            if s["flair"] == "normal" and not isinstance(self.scene, flair.Reel):
                raise
            log.exception("Flair failed; the LCD goes on in Normal until its service restarts.")
            self.flair_fault, self.scene, self.page = True, None, None
            frame, on, wait = self._tick(d, s | {"flair": "normal"}, now)
        self.last = frame
        return frame, on, wait

    def _tick(self, d, s, now):
        level, rows = pages.urgent(d)
        ui = self.ui
        if ui is not None:
            ui.tick(now)
            if d["mode"] == "emergency" and self.mode != "emergency":
                ui.close()
                ui.held, ui.dark, ui.drawn, self.page = None, False, None, None
            self.mode = d["mode"]
        on, self.dark_because = self.light(d, s, now, level)
        self._notice(d, now)
        calm = level is None and d["mode"] != "emergency" and not self.weak
        fl = flair.Flair.level(d, s) if calm and on else "normal"
        self.flair_faces = calm and s["fl_oled"] and (fl != "normal" or bool(self.by_hand and self.scene))
        if s["flair"] != "normal":
            self.flair.notice(d, now)
        if not calm:
            self.scene = None                       # at once, mid-beat if need be
            self.greet = False
        elif self.heart_asked:                      # by the operator: now, whatever the personality setting
            self._play("heart", scenes.heartbeat(), now)
        elif self.show_asked in shows.SHOWS:
            self._show(self.show_asked, d, s, now)
        elif fl != "normal" and self.flair.pressing(s, now) and (not self.scene or (isinstance(self.scene, flair.Reel) and not self.by_hand
                                                                                   and not self.scene_name.startswith("trip"))) and not (ui is not None and (ui.waiting() or (ui.note and now < ui.note[1]))):
            self._play(*self.flair.due(d, s, fl, now), now)
        self.heart_asked, self.show_asked = False, None
        if ui is not None:
            was, self.was_locked = self.was_locked, ui.lock.locked
            if was not in (None, ui.lock.locked) and fl != "normal" and s["fl_events"] and not s["fl_still"] and not ui.lock_help(now):
                self._play(*self.flair.make("locked" if ui.lock.locked else "unlocked", d, s, fl), now)
        if ui is not None and ui.play is not None:
            (name, steps), ui.play = ui.play, None
            if calm and steps is None:
                self._show(name, d, s, now)
            elif calm:
                self._play(name, steps, now, True)
            else:
                ui.say(now, "Not just now.", "", "Something else", "comes first.")
        if level in ("shutdown", "critical"):
            if ui is not None:
                ui.interrupted()
            self.page, self.page_until = None, now
            self.warning = None
            return lines(*rows), on, 1.0
        if level == "warning":
            if self.warning is None or rows[0] != self.warning[0]:
                self.warning_since, self.page_until, self.page = now, now, None      # new: interrupt
                self.warn_again = now
            self.warning = rows
        else:
            if self.warning is not None and self.page == "warning":
                self.page_until = now
            self.warning = None
        if ui is not None and (ui.showing(now) or now < self.warn_until):
            # Buttons never keep a warning off the screen: it comes at once, and again every half minute.
            # Only the repetition of a warning already seen waits for the few seconds of the countdown to the shutdown.
            if self.warning and now >= self.warn_again and not (ui.leaving and self.warning_since < now):
                ui.interrupted()
                self.warn_until, self.warn_again = now + WARN_S, now + WARN_EVERY_S
            if self.warning and now < self.warn_until:
                ui.drawn, self.page, self.scene_name = None, None, "warning"
                return lines(*self.warning), on, min(1.0, self.warn_until - now)
            self.warn_until = -1e9
        if ui is not None and ui.lock_help(now):
            self.scene = None
        if self.scene:
            if ui is not None:
                ui.drawn = None
            while self.scene and now >= self.scene[0][0]:
                self.scene.pop(0)
            if self.scene:
                return self.scene[0][1] if not self.flair.skim else BLANK, on, min(1.0, self.scene[0][0] - now)
            self.scene, self.page_until, self.by_hand = None, now, False
        if ui is not None:
            rows = ui.frame(d, now)
            if rows is not None:
                self.page, self.scene_name = None, ui.drawn[0]
                return lines(*rows), on, ui.next_change(now)
        if self.page is None or now >= self.page_until:
            if calm:
                self._maybe_scene(d, s, now, on, fl)
                if not self.scene and fl != "normal":
                    offer = self.flair.due(d, s, fl, now)
                    if offer:
                        self._play(*offer, now)
                        if ui is not None:
                            ui.drawn = None              # a tap during its very first picture counts too
                if self.scene:
                    return self.scene[0][1], on, min(1.0, self.scene[0][0] - now)
            self.page = self._choose(d, s, now)
            self.shown[self.page] = self.turn
            self.visits[self.page] += 1
            self.page_until = now + (6 if self.page == "warning" else (ui is not None and ui.seconds) or s["durations"].get(self.page, s["seconds"]))
        screens = self._screens(d, self.page)
        if not screens:                             # what it showed has just gone
            self.page = "overview"
            screens = self._screens(d, "overview")
        self.scene_name = None
        rows = screens[(self.visits[self.page] - 1) % len(screens)]
        if fl == "normal" or self.page not in pages.PAGES:
            return lines(*rows), on, min(1.0, max(0.05, self.page_until - now))
        if self.flair.turn_no != self.turn:
            self.flair.turn_no = self.turn
            if self.last is not None and self.last is not self.flair.drew:       # a menu, a scene, a warning
                self.flair.cells = flair.frame_cells(self.last)
            seconds = (ui is not None and ui.seconds) or s["durations"].get(self.page, s["seconds"])
            self.page_until = now + self.flair.turn(self.page, rows, d, s, fl, now, seconds)
        frame, wait = self.flair.show(rows, d, s, fl, now)
        self.flair.drew = frame = frame or BLANK
        return frame, on, min(1.0, max(0.002, min(wait, self.page_until - now)))

    def _show(self, name, d, s, now):
        """A show or a page's picture somebody asked for: at any level, also in Normal."""
        if name.startswith("picture:"):
            steps = self.flair.pictures(name[8:], d, s)
            if steps is None:
                self.ui.say(now, "No picture now.", "", "It needs figures", "that are missing.")
            else:
                self._play(name, steps, now, True)
            return
        self.flair_faces = s["fl_oled"]
        self._play(*self.flair.make(name, d, s, s["flair"]), now, True)


# --- Preview: the same frames through the same bytes -----------------------------

def demo(kind="home", now=None):
    """Invented data for layouts, marked as such wherever it is offered."""
    now = time.time() if now is None else now
    d = {
        "now": now, "local": time.localtime(now), "utc": time.gmtime(now), "zone": time.strftime("%Z", time.localtime(now)),
        "status_known": True, "mode": "normal", "moving": False, "fix": {"speed_ms": 0.1, "course_deg": 12.0, "alt_m": 98.0}, "trips": {}, "motion": True, "ssid": "PirateBox",
        "temp_unit": "F", "travel": "imperial", "probe_roms": ("a", "b", "c", "d", "e"),
        "sys": {"uptime_s": 190000, "cpu_c": 52.1, "mem_used": 0.48, "disk_free": 0.8, "disk_free_gb": 91.0},
        "status": {"generated_at": now, "wifi_clients": 2, "services": {"hostapd": True, "nginx": True},
                   "power": {"undervoltage_now": False, "undervoltage_since_boot": False},
                   "connections": {"current_hour_peak": 3}, "ap_health": {"state": "ok", "confirmed_by_client": True},
                   "time_source": {"clock": {"source": "network", "since_verified_s": 0}},
                   "ups": {"monitor": "AVAILABLE", "measured": {"battery_voltage_v": 4.05}, "derived": {"battery_power_w": 3.1},
                           "inferred": {"flow": "charging", "power_source": "external"},
                           "estimated": {"percent": 83, "runtime_range_hours": None}, "alert": {"level": "normal"},
                           "autoshutdown": {"mode": "enabled", "state": "monitoring", "dry_run": False, "threshold_v": 3.4}}},
        "prog": {"device": {"name": "Example Gull"}, "title": "Quartermaster", "history": [],
                 "xp": {"total": 3101, "level": 12, "next_level_at": 3197, "progress_fraction": 0.74},
                 "achievements": [{"earned": True}] * 21, "mesh_counts": {"heard_1h": 12, "heard_24h": 99}, "mesh_counts_at": now,
                 "mesh_radio": {"state": "connected", "channel_util": 12.4, "packets_1h": 67},
                 "ship": {"voyage": None, "orders": [{"name": "The Long Haul", "text": "Put in 120 healthy hours.", "unit": "h", "done": 40, "target": 120}]}},
        "field": {"uplink": {"state": "internet", "kind": "ethernet", "carrier": True},
                  "providers": {"nws_alerts_local": {"enabled": True, "last_success": now - 120}}},
        "alerts": {"items": [{"event": "Wind Advisory", "severity": "Moderate", "expires": now + 9 * 3600, "published": now}]},
        "weather": {"updated": now - 1800, "observation": {"at": now - 1500, "temp_c": 11, "text": "Mostly Cloudy"},
                    "periods": [{"name": "Tonight", "end": now + 30000, "temp": 42, "unit": "F", "pop": 70}]},
        "esp": {"connected": True, "stale": False, "usb_unusable": False, "capabilities": ["bh1750", "bme280", "ds18b20", "gnss"],
                "known_capabilities": ["bh1750", "bme280", "gnss"],
                "sensors": {"bh1750": {"ok": True, "value": 120.0},
                            "bme280": {"ok": True, "temp_c": 27.6, "humidity_pct": 52.0, "pressure_hpa": 1013.2, "dew_point_c": 16.9},
                            "gnss": {"ok": True, "state": "fix", "dim": 3, "used": 13, "in_view": 29, "err_h_m": 4.2},
                            "ds18b20": {"bus_ok": True, "probes": {k: {"ok": True, "value": v} for k, v in zip("abcde", (24.5, 31.0, 38.2, 22.1, 27.9))},
                                        "commissioned": {k: {"name": n, "physical_index": i + 1} for i, (k, n) in enumerate(zip(
                                            "abcde", ("Intake air", "Exhaust air", "Battery", None, None)))}}}},
    }
    past = {"paused": False, "top": 24.0, "up": 310.0, "down": 290.0, "hi": 702.0, "lo": 310.0, "wh": 2.1, "mesh": 14, "n": None, "kind": "trip"}
    d |= {"trips_shown": True, "trip_panel": True, "trip_ack": None, "trip_log": {
        "trips": [past | {"id": 41, "started": now - 3 * 86400, "dist": 41200.0, "elapsed": 4300.0, "moving": 3600.0},
                  past | {"id": 37, "started": now - 9 * 86400, "dist": 6900.0, "elapsed": 5100.0, "moving": 4700.0, "top": 2.4}],
        "voyages": [past | {"id": 40, "kind": "voyage", "n": 12, "started": now - 3 * 86400, "dist": 48800.0, "elapsed": 22000.0, "moving": 5100.0}],
        "records": {"dist": {"v": 41200.0}, "moving": {"v": 4700.0}, "top": {"v": 24.0}, "up": {"v": 310.0}, "hi": {"v": 702.0}}}}
    d["prog"] |= {"achievements": [{"earned": True, "name": f"Example medal {i + 1}", "description": "An invented achievement, so that nothing is given away here.",
                                    "unlocked_at": now - (i + 1) * 86400} for i in range(21)],
                  "history": [{"ts": now - 7200, "kind": "level_up", "label": "Reached level 12"}, {"ts": now - 90000, "kind": "achievement", "label": "Example medal 1"}],
                  "traits": {"sociability": "Good company", "vigilance": "Watchful", "resilience": "Hard to sink"},
                  "stats": {"lifetime_uptime_seconds": 4.1e6, "boots_observed": 37, "total_client_encounters": 112, "rare_events_witnessed": 9}}
    d["sun"] = {"sunrise": time.mktime((*time.localtime(now)[:3], 7, 46, 0, 0, 0, -1)), "sunset": time.mktime((*time.localtime(now)[:3], 16, 35, 0, 0, 0, -1))}
    d["trace"] = {"volts": [3.7 + 0.02 * ((i * 7) % 19) for i in range(20)], "pressure": [1009 + 0.22 * i + ((i * 5) % 3) / 4 for i in range(20)]}
    d["prog"]["mesh_counts"]["hours"] = [[(now // 3600 - i) * 3600, 20 + (i * 13) % 47] for i in range(24, -1, -1)]
    if kind == "voyage":
        d["alts"] = [40 + 18 * i - (i % 7) * 12 for i in range(20)]
        meter = {"kind": "voyage", "n": 13, "dist": 67300.0, "elapsed": 7560.0, "moving": 5200.0, "top": 29.1, "up": 412.0, "down": 388.0,
                 "hi": 611.0, "lo": 12.0, "wh": 6.8, "mesh": 41, "paused": False}
        d |= {"moving": True, "fix": {"speed_ms": 24.1, "course_deg": 47.0, "alt_m": 376.0},
              "trips": {"voyage": meter, "trip": meter | {"kind": "trip", "n": None, "dist": 18200.0, "elapsed": 1500.0, "moving": 1390.0, "wh": 1.4, "mesh": 9}}}
        d["status"]["ups"] |= {"inferred": {"flow": "discharging", "power_source": "battery"}, "measured": {"battery_voltage_v": 3.82},
                               "derived": {"battery_power_w": -3.4}, "estimated": {"percent": 64, "runtime_range_hours": [4.5, 6.5]}}
        d["field"]["uplink"] = {"state": "no_link", "kind": "ethernet", "carrier": False}
        d["status"]["time_source"]["clock"]["source"] = "satellite"
        d["prog"]["ship"]["voyage"] = {"n": 13}
    elif kind == "emergency":
        d["mode"] = "emergency"
        d["alerts"]["items"] = [{"event": "Tornado Warning", "severity": "Extreme", "expires": now + 2400, "published": now}]
    elif kind == "bare":
        d |= {"status": None, "prog": None, "field": None, "alerts": None, "weather": None, "sys": {}, "ssid": None, "probe_roms": (),
              "esp": {"connected": False, "stale": True, "reason": "no_export", "sensors": {}, "capabilities": []}}
    return d


FLAIR_FILM_S = 75                   # a moving film costs the preview's computing time and the browser's memory


class Film:
    """Plays frames into a simulated panel and keeps the pictures."""

    def __init__(self):
        self.panel = SimPanel()
        self.screen = Screen(self.panel, sleep=self.panel.sleep)
        self.screen.start()
        self.steps = []

    def add(self, frame, seconds, light=True):
        self.screen.backlight(light)
        self.screen.show(frame)
        pic = self.panel.picture()
        if self.steps and self.steps[-1]["p"] == pic:
            self.steps[-1]["ms"] += round(seconds * 1000)
        else:
            self.steps.append({"ms": round(seconds * 1000), "p": pic})


def preview(what, d, s=None, seconds=120):
    """-> list of {"ms", "p": picture}: a page, a scene, "rotation", or from the
    gallery "show:NAME", "fx:NAME". With Flair a page comes with its picture."""
    film, quips = Film(), Quips(random.Random())
    s = s or settings({})
    level = flair.Flair.level(d, s) if d["mode"] != "emergency" and pages.urgent(d)[0] is None else "normal"
    kind, _, name = what.partition(":")
    if level != "normal" or kind in ("show", "fx"):
        d |= {"sun": d.get("sun") or {}, "trace": d.get("trace") or {}}
    if kind == "show" and name in shows.SHOWS:
        fl = flair.Flair()
        for cells, sec, *_ in fl.make(name, d, s, s["flair"])[1]:
            film.add(fl.composer.frame(cells), sec)
    elif kind == "fx" and name in flair.EFFECTS:
        fl, step = flair.Flair(), flair.Flair.step(s, s["flair"] if s["flair"] != "normal" else "max")
        two = [flair.cells_of((pages.PAGES[p][1](d) or pages.PAGES["overview"][1](d))[0]) for p in ("overview", "time", "health")]
        for old, new in zip(two, two[1:] + two[:1]):
            film.add(fl.composer.frame(old), 1.2)
            for cells, sec in flair.EFFECTS[name][1](old, new, random.Random(), step):
                film.add(fl.composer.frame(cells), sec)
    elif what in pages.PAGES and level != "normal" and pages.PAGES[what][1](d):
        fl, now, wall = flair.Flair(), 0.0, d["now"]
        fl.cells = flair.Grid()
        for rows in pages.PAGES[what][1](d):
            for _ in range(len(gauges.GAUGES.get(what, ())) or 1):
                end = now + fl.turn(what, rows, d, s, level, now, 7.0)
                while now < end - 0.01:
                    d["now"] = wall + now
                    d["local"], d["utc"] = time.localtime(d["now"]), time.gmtime(d["now"])
                    frame, wait = fl.show(rows, d, s, level, now)
                    film.add(frame, wait)
                    now += max(0.002, wait)
                if now > 40:
                    break
    elif what in pages.PAGES or what == "emergency":
        for rows in ([pages.emergency_page(d)] if what == "emergency" else pages.PAGES[what][1](d)) or [["", centre("Page not shown now:"), centre("nothing to report")]]:
            film.add(lines(*rows), 5.0)
    elif what == "rotation":
        director, now, end = Director(random.Random(4)), 1000.0, 1000.0 + min(300 if level == "normal" else FLAIR_FILM_S, seconds)
        wall = d["now"] - now
        while now < end:
            if level != "normal":
                d["now"] = wall + now
                d["local"], d["utc"] = time.localtime(d["now"]), time.gmtime(d["now"])
            frame, light, wait = director.tick(d, s, now)
            wait = min(max(0.05 if level == "normal" else 0.002, wait), end - now)
            film.add(frame, wait, light)
            now += wait
    elif what in scenes.GREETINGS:
        for frame, sec in scenes.GREETINGS[what][1](d, quips):
            film.add(frame, sec)
    else:
        raise ValueError("unknown preview")
    return film.steps


class Pretend(lcd_ui.Actions):
    """The preview's actions: they change the example on the page, nothing else."""

    def __init__(self, d, silly):
        self.d, self.now, self.faces, self.log, self.is_silly, self.over = d, 0.0, [], [], silly, None
        self.small = {"level": "normal", "often": "sometimes", "facts": {"level": 5}}

    def trip(self, action):
        self.log.append(f"would {action} a trip")
        t, rid = self.d["trips"].get("trip"), f"{len(self.log):08x}"
        ok = {"start": t is None}.get(action, t is not None)
        if ok:
            if action == "start":
                self.d["trips"] = self.d["trips"] | {"trip": {"kind": "trip", "n": None, "dist": 0.0, "elapsed": 0.0, "moving": 0.0, "top": 0.0, "up": 0.0, "down": 0.0,
                                                              "hi": None, "lo": None, "wh": 0.0, "mesh": None, "paused": False}}
            elif action == "end":
                self.d["trips"] = {k: v for k, v in self.d["trips"].items() if k != "trip"}
            else:
                t["paused"] = action == "pause"
        self.d["trip_ack"] = {"id": rid, "ok": ok, "text": "Trip ended and saved." if ok else "No trip is in progress."}
        return rid

    def good_night(self):
        self.log.append("would shut PirateBox down - this preview cannot")
        return True

    def silly_on(self):
        return self.is_silly

    def silly(self):
        self.is_silly = not self.is_silly
        self.log.append("would switch Silly Mode " + ("on" if self.is_silly else "off"))
        return self.is_silly

    def status(self):
        self.log.append("would show the status on the OLED")

    def flair(self, choice):
        self.log.append("would keep this display choice")

    def oled_flair(self):
        return self.small

    def oled_tell(self, message):
        self.small = self.small | message.get("flair", {})
        self.log.append("would play it on the OLED" if "play" in message else "would keep this choice for the OLED")
        return True

    def face(self, face, text="", seconds=3.0):
        self.over = ({"face": (face, text)}, self.now + seconds)

    def react(self, face, text="", seconds=3.0, asked=False):
        if asked or self.is_silly:
            self.over = ({"face": (face, text)}, self.now + seconds)

    def elsewhere(self, message):
        if message.get("locked") is True:
            self.over = ({"locked": (message["code"], message["got"])}, self.now + 10)
        elif "nav" in message:
            self.log.append("the LCD is dark: the OLED turns its pages")

    def oled(self):
        return self.over[0] if self.over and self.now < self.over[1] else None


def play_panel(request, d, s):
    """The panel without one, five buttons or twelve keys: everything that was done since the
    page was opened is played again through the real filter, interface and
    display, then a few seconds more. Keeps nothing between two questions."""
    pad = 12 if request.get("pad") == 12 else 5
    edges = [(e[0] / 1000, e[1], e[2]) for e in request.get("edges") or []
             if isinstance(e, list) and len(e) == 3 and all(isinstance(v, int) for v in e) and 0 <= e[0] <= 900_000 and 1 <= e[1] <= pad and e[2] in (0, 1)][:600]
    edges.sort(key=lambda e: e[0])
    until = request.get("until")
    until = min(900.0, max(0.0, until / 1000 if isinstance(until, int) else 0.0, edges[-1][0] if edges else 0.0))
    opts = touch.settings(request.get("panel")) | {"enabled": True}
    s = s | {"backlight": "on", "stealth": False}           # a dark preview would help nobody
    d = copy.deepcopy(d)
    pretend = Pretend(d, request.get("silly") is True)
    ui = lcd_ui.Interface(pretend, lcd_ui.Lock(), random.Random(7))
    ui.use(pad)
    ui.configure(opts)
    ui.lock.locked = request.get("locked") is True
    base = 1000.0                                           # any clock will do
    director = Director(random.Random(4), greet=False, ui=ui, flair_rng=random.Random(5))
    sieve = touch.Filter(base - 5, opts, pad)
    film, out, report, wall = Film(), [], [], d["now"]
    now, end, todo = base - 1.5, base + until + (14.0 if request.get("ahead") is not False else 0.2), list(edges)
    sieve.tick(now)
    oled = {}
    while now < end:
        while todo and todo[0][0] + base <= now:
            t, b, level = todo.pop(0)
            events = sieve.edge(b - 1, level, t + base)
            for e in events + sieve.tick(now):
                director.tap(e | {"keys": pad}, now, d)
                report.append([round((e["t1"] - base) * 1000), e.get("tap") or e["refused"]])
        for e in sieve.tick(now):
            director.tap(e | {"keys": pad}, now, d)
            report.append([round((e["t1"] - base) * 1000), e.get("tap") or e["refused"]])
        pretend.now = now
        d["now"] = wall + now - base
        d["local"], d["utc"] = time.localtime(d["now"]), time.gmtime(d["now"])
        director.flair.skim = now < base + until - 2.0      # long past: the same course of events, not drawn
        frame, light, wait = director.tick(d, s, now)
        ui.shown(now)
        # the filter needs a closer look while a button is held or has just been let go
        wait = min(wait, 0.02 if sieve.busy() else 1.0, *([todo[0][0] + base - now + 1e-6] if todo else []))
        wait = max(0.01, min(wait, end - now)) if end - now > 0.01 else 0.01
        if now + wait > base + until:
            film.add(frame, 0, light)
            seen = pretend.oled()
            key = repr(seen)
            if seen is not None and key not in oled:
                import piratebox_oled_panel
                oled[key] = piratebox_oled_panel.picture(seen)
            step = {"p": film.steps[-1]["p"], "k": ui.keys(now) if pad == 5 else ui.keys12(now, director.scene and ("gallery" if director.by_hand and director.scene_name in shows.SHOWS else "other")), "o": oled.get(key)}
            ms = round(wait * 1000)
            if out and {k: out[-1][k] for k in ("p", "k", "o")} == step:
                out[-1]["ms"] += ms
            else:
                out.append({"ms": ms} | step)
        now += wait
    return {"steps": out, "log": pretend.log[-8:], "touches": report[-12:], "locked": ui.lock.locked, "silly": pretend.is_silly,
            "code": [str(k) if pad == 5 else touch.KEYS[k][1] or touch.CHOICES[opts[touch.KEYS[k][0]]] or str(k) for k in ui.lock.code]}


def gallery():
    """What can be played one by one: {group: {"show:NAME" or "fx:NAME": title}}"""
    return {**{g: {"show:" + k: t for k, t in of.items()} for g, of in shows.groups().items()}, "Page turns": {"fx:" + k: t for k, (t, _) in flair.EFFECTS.items()}}


def catalogue():
    return {"rotation": "Automatic rotation", **{k: t for k, (t, _) in pages.PAGES.items()}, "emergency": "Emergency Mode",
            **{k: t for k, (t, _) in scenes.GREETINGS.items()}}


def answer(request):
    """One question from the admin page. Reads reports; opens no bus."""
    what, source = request.get("what"), request.get("data")
    if what == "state":
        st = pages._json(STATE)
        try:
            hw = read_hardware()
            hardware = {"approved": hw.approved, "bus": BUS, "address": f"0x{hw.address:02x}", "pinmap": hw.pin_name, "present": os.path.exists(HARDWARE)}
        except (OSError, ValueError) as exc:
            hardware = {"approved": False, "error": str(exc)}
        fresh = st is not None and abs(time.time() - (st.get("at") or 0)) < 40
        try:
            t = touch.read_hardware()
            panel = {"approved": t.approved, "order": t.order, "panel": t.panel, "keys": t.keys, "bus": t.bus, "address": f"0x{t.address:02x}", "electrodes": list(t.electrodes)}
        except (OSError, ValueError) as exc:
            panel = {"approved": False, "error": str(exc)}
        now_is = touch.read_json(touch.STATE)
        panel["state"] = now_is if now_is is not None and abs(time.time() - (pages.get(now_is, "at", kind=float) or 0)) < 40 else None
        return {"ok": True, "daemon": st if fresh else None, "hardware": hardware, "touch": panel}
    if not isinstance(what, str) or (what not in catalogue() and what != "panel" and not any(what in g for g in gallery().values())):
        return {"ok": False, "error": "unknown page"}
    s = settings(request.get("settings"))
    if request.get("level") in flair.LEVELS:
        s["flair"] = request["level"]
    motion = s["motion"] if request.get("motion_allowed") is True else "hide"
    d = demo(source) if source in ("home", "voyage", "emergency", "bare") else pages.gather(motion=motion)
    if d.get("sun") is None:
        d |= gauges.extras(d)
    letters = {str(c): list(rom(c)) for c in range(32, 126)}
    if what == "panel":
        return {"ok": True, "rom": letters} | play_panel(request, d, s)
    return {"ok": True, "catalogue": catalogue(), "gallery": gallery(), "level": s["flair"], "what": what, "demo": source in ("home", "voyage", "emergency", "bare"), "steps": preview(what, d, s), "rom": letters}


# --- Daemon -------------------------------------------------------------------

def write_state(state, path=None):
    path = path or STATE
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(state, f)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError:
        pass


def going_down():
    """"poweroff", "reboot" ... if the whole system is going down, not just this service."""
    return piratebox_shutdown.target()


class PanelActions(lcd_ui.Actions):
    """Everything the buttons can set in motion on the real box."""

    def __init__(self, send=None):
        self.opts = touch.settings(None)
        self.flair_at = ""
        self.oled_said, self.oled_said_at = {}, -1e9
        self.send = send or touch.Sender()._send

    def _oled(self, message):
        return self.send(touch.OLED_SOCKET, message)

    def trip(self, action):
        if action not in ("start", "pause", "resume", "end"):
            return None
        rid = secrets.token_hex(8)
        try:
            touch.write_json(TRIP_ASK, {"id": rid, "action": action, "at": time.time()})
        except OSError:
            return None
        return rid

    def good_night(self):
        """Only the wish, for the button daemon: this service could not switch anything off."""
        return piratebox_shutdown.ask() is not None

    def silly_on(self):
        return pages._text(SILLY).strip().lower() == "on"

    def silly(self):
        want = not self.silly_on()
        return want if self._oled({"silly": want}) else None

    def status(self):
        self._oled({"status": True})

    def react(self, face, text="", seconds=3.0, asked=False):
        if self.opts["enabled"] and self.opts["reply"]:
            self._oled({"face": face, "text": text, "seconds": seconds, "asked": asked})

    def face(self, face, text="", seconds=3.0):
        self._oled({"face": face, "text": text, "seconds": max(0.2, min(15, seconds)), "asked": True, "from": "show"})

    def duet(self, name):
        self._oled({"duet": name})

    def oled_flair(self):
        """What the OLED reports about its own presentation, or None."""
        st = pages._json(OLED_STATE)
        if st is None or abs(time.time() - (pages.get(st, "at", kind=float) or 0)) > 40:
            return None
        return st | (self.oled_said if time.monotonic() - self.oled_said_at < 12 else {})

    def oled_tell(self, message):
        if isinstance(message.get("flair"), dict):
            self.oled_said, self.oled_said_at = self.oled_said | message["flair"], time.monotonic()
        return self._oled(message)

    def flair(self, choice):
        """Kept over restarts, until the admin page is saved again."""
        try:
            touch.write_json(FLAIR_FILE, {"over": self.flair_at, "choice": choice})
        except OSError:
            pass                     # it still holds until the next restart

    def elsewhere(self, message):
        self._oled(message)


class Daemon:
    def __init__(self, hw, port_factory=None, clock=time.monotonic, gather=None, wait=None, sleep=time.sleep, state=None, actions=None, lock=None, inbox=None, pad=5, guard=None):
        self.hw, self.clock, self.sleep = hw, clock, sleep
        self.open = port_factory or (lambda: open_bus(BUS, hw.address))
        self.gather = gather or pages.gather
        self.stop = threading.Event()
        self.wait = wait or self.stop.wait
        self.state_path = state
        self.port = self.screen = None
        self.tries, self.retry_at = 0, 0.0
        self.errors = self.connects = 0
        self.last_error = None
        self.actions = actions or PanelActions()
        self.ui = lcd_ui.Interface(self.actions, lcd_ui.Lock(lock))
        self.ui.use(pad)                        # a guess until the first tap, which says what it came from
        self.director = Director(ui=self.ui, guard=guard or power.Guard(power.Kernel(), power.Usb()))
        self.inbox, self.taps = inbox, []
        self.d, self.d_at, self.settings = None, -1e9, settings(None)
        self.resynced = self.stated = -1e9
        self.asked_at = None
        self.flair_seen = None                  # which save of the admin page the onboard choice was checked against
        self.alts, self.alts_at = collections.deque(maxlen=60), -1e9

    def drop(self, why, now):
        if self.last_error != str(why):
            log.warning("LCD not usable (%s). PirateBox does not need it; trying again, less and less often.", why)
        self.last_error, self.errors = str(why), self.errors + 1
        if self.port is not None:
            try:
                self.port.close()
            except (OSError, AttributeError):
                pass
        self.port = self.screen = None
        if self.connects and not self.tries:    # it worked until now
            self.director.guard.fault(now, "the LCD lost its connection")
        self.retry_at = now + RETRY_S[min(self.tries, len(RETRY_S) - 1)]
        self.tries += 1

    def connect(self, now):
        self.port = self.open()
        self.screen = Screen(self.port, self.hw.pins, self.hw.bl_high, sleep=self.sleep)
        self.screen.start(light=False)
        self.connects += 1
        self.resynced = now
        self.mismatches = 0
        log.info("LCD ready on bus %d, address 0x%02x.", BUS, self.hw.address)

    def asked(self):
        """Has the operator asked for the heart since the last look?"""
        at = pages.get(pages._json(ASKED), "at", kind=float)
        new, self.asked_at = at is not None and at != self.asked_at, at
        return new and abs(time.time() - at) < ASKED_FOR_S and (pages.get(pages._json(ASKED), "show", kind=str) or "heart")

    def choices(self, s):
        """What was chosen in the onboard menu, unless the admin page was saved since."""
        if s["flair_at"] == self.flair_seen:
            return
        first, self.flair_seen, self.actions.flair_at = self.flair_seen is None, s["flair_at"], s["flair_at"]
        kept = pages._json(FLAIR_FILE) if first else None
        kept = kept.get("choice") if kept is not None and kept.get("over") == s["flair_at"] else None
        self.ui.choice = {k: v for k, v in (kept if isinstance(kept, dict) else {}).items() if k in lcd_ui.FLAIR and settings({k: v})[k] == v and type(v) is type(DEFAULTS[k])}

    def collect(self, s, now):
        d = self.gather(motion=s["motion"])
        if (s | self.ui.choice)["flair"] == "normal" and not self.director.by_hand:
            return d
        d |= gauges.extras(d)
        alt = pages.get(d["fix"], "alt_m", kind=float)
        if alt is None:
            self.alts.clear()                   # hidden or lost: nothing is kept
        elif d["moving"] and now - self.alts_at >= 60:
            self.alts.append(alt)
            self.alts_at = now
        d["alts"] = list(self.alts)
        return d

    def step(self):
        """One round; returns the seconds to wait."""
        now = self.clock()
        s = settings(pages._json(SETTINGS))
        asked = self.asked()
        self.choices(s)
        self.ui.configure(touch.settings(pages._json(touch.SETTINGS)))
        self.actions.opts = self.ui.opts
        if self.ui.lock.ask(pages._json(LOCK_ASKED)):
            self.ui.close()
        taps, self.taps = self.taps, []
        usable = s["enabled"] and self.hw.approved and self.screen is not None
        if not usable:
            self.ui.tick(now)
        for event in taps:
            self.director.tap(event, now, self.d, usable)
        watch = (s["uv_mode"], s["sustain_5v"], s["hold_5v"])
        self.director.guard.look(now, self.d["status"] if self.d is not None and now - self.d_at < 10 else None, *watch)      # also without an LCD: the figures go on
        if not (s["enabled"] and self.hw.approved):
            if self.screen is not None:
                self.close()
            self.state("off", now)
            return 5.0
        if self.screen is None and now < self.retry_at:
            self.state("not connected", now)
            return min(5.0, self.retry_at - now)
        # Reports change every few seconds at most; the clock page counts seconds.
        if self.d is None or now - self.d_at >= (0.4 if self.ui.waiting() else 0.9 if self.director.scene or self.director.page == "time" else 2.0) or s != self.settings:
            self.d, self.d_at, self.settings = self.collect(s, now), now, s
        self.director.heart_asked, self.director.show_asked = asked == "heart", asked or None
        if self.ui.play is not None and self.ui.play[0].startswith("picture:"):
            self.d = self.d | gauges.extras(self.d)             # the last day's readings, also in Normal
        frame, light, wait = self.director.tick(self.d, s, now)
        try:
            if self.screen is None:
                self.connect(now)
            else:                                  # every round: the next write would hide the loss
                if not self.screen.in_step():
                    # The expander lost power for a moment, and the LCD with it.
                    self.mismatches += 1
                    self.director.guard.fault(now, "the LCD lost its power for a moment")
                    if self.mismatches >= 3:
                        self.screen.can_verify = False     # a board that cannot be read back
                        log.info("LCD backpack does not read back; it is refreshed every %d minutes only.", RESYNC_S // 60)
                    self.screen.start(light=light)
                    self.resynced = now
                else:
                    self.mismatches = 0
            if now - self.resynced >= RESYNC_S and not self.director.scene:
                self.screen.start(light=light, clear=False)
                self.resynced = now
            self.screen.backlight(light)
            self.screen.show(frame)
            self.ui.shown(self.clock())
            if self.last_error is not None:
                log.info("LCD is back.")
            self.tries, self.last_error = 0, None
        except OSError as exc:
            self.drop(exc, now)
        self.state("showing" if self.screen else "not connected", now)
        return wait

    def state(self, word, now):
        guard = self.director.guard
        is_now = (word, guard.low, guard.acting, self.director.dark_because, self.ui.lock.locked, self.ui.opts["enabled"])
        if now - self.stated < 10 and is_now == getattr(self, "_word", None):
            return
        self.stated, self._word = now, is_now
        write_state({"at": time.time(), "state": word, "page": self.director.scene_name or self.director.page,
                     "dark_because": self.director.dark_because,
                     "light_at": None if self.director.light_in_s is None else time.time() + self.director.light_in_s, "error": self.last_error, "errors": self.errors,
                     "connects": self.connects, "retry_in_s": None if self.screen or word == "off" else max(0, round(self.retry_at - now)),
                     "panel": {"enabled": self.ui.opts["enabled"], "locked": self.ui.lock.locked, "by": self.ui.lock.by, "since": self.ui.lock.since,
                               "held": self.ui.held, "touched_s": None if self.ui.touched < 0 else round(now - self.ui.touched),
                               "screen": self.ui.stack[-1]["name"] if self.ui.stack else None},
                     "flair": {k: (self.settings | self.ui.choice)[k] for k in lcd_ui.FLAIR} | {"onboard": bool(self.ui.choice)},
                     "supply": guard.state(now),
                     "bytes_sent": self.screen.bytes_sent if self.screen else 0}, self.state_path)

    def close(self, down=None):
        """`down`: what the whole system is doing (docs/SAFE-SHUTDOWN.md). A panel
        keeps its last text as long as it has power, so after a switch-off it says
        what is left to do. It never says "done": the files are still open here.
        Only the last stage can tell, which also puts the light out."""
        try:
            if self.screen is not None and self.screen.ready:
                if down in ("poweroff", "halt"):
                    low = piratebox_shutdown.battery_low(self.d and self.d["status"])
                    lit = self.screen.light and not low and piratebox_shutdown.unhurried() and os.path.exists(piratebox_shutdown.HOOK)
                    self.screen.show(scenes.switch_off(low, lit))
                    if lit and self.leave_lit():
                        self.screen.ready = False
                    else:
                        self.screen.backlight(False)
                        self.screen.ready = False
                else:
                    if down == "reboot" and self.d is not None and self.screen.light and self.settings["personality"]:
                        for frame, seconds in scenes.restarting(self.d):
                            self.screen.show(frame)
                            self.sleep(seconds)
                    self.screen.stop()
        except OSError:
            pass
        if self.port is not None:
            try:
                self.port.close()
            except (OSError, AttributeError):
                pass
        self.port = self.screen = None

    def leave_lit(self):
        """Without this note nobody would put the light out: then it goes out now."""
        try:
            touch.write_json(piratebox_shutdown.LIT, {"boot": piratebox_shutdown.boot(), "at": time.time()})
            return True
        except OSError:
            return False

    def run(self):
        while not self.stop.is_set():
            try:
                delay = self.step()
            except Exception:  # noqa: BLE001 - a strange report must not end in a restart loop
                log.exception("LCD: this round failed")
                delay, self.taps = 30.0, []
                self.ui.close()
            if self.inbox is None:
                self.wait(delay)
            else:
                self.taps = self.inbox.take(delay)
        self.close(going_down())


# --- Operator's commands ----------------------------------------------------------

def picture_text(p):
    """A picture as dots, for a terminal or a document: two dot rows per line."""
    out = []
    for r in range(ROWS):
        grid = [[0] * (COLS * 6 - 1) for _ in range(8)]
        for c in range(COLS):
            code = p["cells"][r * COLS + c]
            dots = p["cgram"][code & 7] if code < 16 else rom(code)
            for y in range(8):
                for x in range(5):
                    grid[y][c * 6 + x] = dots[y] >> (4 - x) & 1
        grid.append([0] * len(grid[0]))
        out += grid
    out = out[:-1] + [[0] * len(out[0])] * (len(out) % 2 == 0)
    return ["".join(" ▀▄█"[a + 2 * b] for a, b in zip(out[i], out[i + 1])).rstrip() for i in range(0, len(out) - 1, 2)]


HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PirateBox 20x4 LCD preview</title><style>
body{margin:0;padding:1rem;font:16px/1.5 system-ui,sans-serif;background:#f3efe6;color:#26211a}main{max-width:60rem;margin:auto}
select,button{font:inherit;padding:.5rem;max-width:100%%}@media(prefers-color-scheme:dark){body{background:#17140f;color:#eee5d5}}
%s</style></head><body><main><h1>PirateBox 20x4 LCD preview</h1>
<p><strong>Invented example data.</strong> Every picture was made by the LCD program itself: its bytes went through a simulated
display controller, and this page only draws the resulting dots. A real panel differs in colour, contrast and speed of response.</p>
<div id="lcd-preview"></div></main><script type="text/plain" id="code">%s</script><script type="text/plain" id="films">%s</script><script>
// The pictures are packed, or this file would be fifteen times as large.
(function () {
    var text = function (id) { return document.getElementById(id).textContent; };
    var fail = function () { document.getElementById('lcd-preview').textContent = 'This browser is too old to unpack the preview (it needs one from 2023 or later).'; };
    if (!window.DecompressionStream) { fail(); return; }
    var bytes = Uint8Array.from(atob(text('films')), function (c) { return c.charCodeAt(0); });
    new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate'))).json().then(function (d) {
        window.PIRATEBOX_LCD = d;
        var s = document.createElement('script');
        s.textContent = text('code');
        document.body.appendChild(s);
    }).catch(fail);
})();</script></body></html>
"""


def html(path):
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "var/www/html/public/assets/lcd/")
    if not os.path.isdir(base):
        base = "/var/www/html/public/assets/lcd/"
    now = time.mktime((2026, 12, 18, 17, 16, 42, 0, 0, -1))
    kinds = {"home": "In port", "voyage": "Under way", "emergency": "Emergency", "bare": "Nothing available"}
    films = {f"{k}/{w}": preview(w, demo(k, now)) for k in kinds for w in (catalogue() if k in ("home", "voyage") else ("rotation", "overview"))}
    for level in flair.LEVELS[1:]:
        films |= {f"{level}/{k}/{w}": preview(w, demo(k, now), settings({"flair": level})) for k in ("home", "voyage") for w in ("rotation", *pages.PAGES)}
    films |= {w: preview(w, demo("home", now), settings({"flair": "max"})) for of in gallery().values() for w in of}
    data = {"levels": True, "gallery": gallery(), "what": catalogue(), "kinds": kinds, "films": films, "rom": {str(c): list(rom(c)) for c in range(32, 126)}}
    with open(base + "lcd.css") as c, open(base + "lcd.js") as j, open(path, "w") as f:
        f.write(HTML % (c.read(), j.read(), base64.b64encode(zlib.compress(json.dumps(data, separators=(",", ":")).encode(), 9)).decode()))


def operator_bus(wired):
    if not wired:
        raise ValueError("this talks to the LCD's bus: finish the checks in docs/LCD-20X4.md first, then add --wired")
    if not os.path.exists(f"/dev/i2c-{BUS}"):
        raise ValueError(f"/dev/i2c-{BUS} does not exist: the LCD's own bus is not set up yet")


def main(argv=None):
    ap = argparse.ArgumentParser(description="PirateBox 20x4 LCD (docs/LCD-20X4.md)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("show")
    p.add_argument("what", nargs="?", default="all")
    p.add_argument("--demo", choices=("home", "voyage", "emergency", "bare"))
    p.add_argument("--dots", action="store_true")
    sub.add_parser("html").add_argument("file")
    for name in ("daemon", "answer", "check", "heart"):
        sub.add_parser(name)
    for name in ("identify", "trial"):
        p = sub.add_parser(name)
        p.add_argument("--wired", action="store_true")
        if name == "trial":
            p.add_argument("--address", type=lambda v: int(v, 16), required=True)
            p.add_argument("--pinmap", default="common")
            p.add_argument("--hold", type=int, default=8, help="seconds the text stays, for setting the contrast")
            p.add_argument("--backlight-active", choices=("high", "low"), default="high")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "show":
            d = demo(a.demo) if a.demo else pages.gather()
            names = [k for k in catalogue() if k != "rotation"] if a.what == "all" else [a.what]
            for name in names:
                for i, step in enumerate(preview(name, d)):
                    print(f"{name} {i + 1}  ({step['ms']} ms)")
                    if a.dots:
                        print("\n".join(picture_text(step["p"])))
                    else:
                        own = {tuple(v): k for k, v in SYMBOLS.items()}
                        row = "".join(own.get(tuple(step["p"]["cgram"][c & 7]), "#") if c < 16 else chr(c) for c in step["p"]["cells"])
                        print("\n".join(f"  |{row[r * COLS:(r + 1) * COLS]}|" for r in range(ROWS)))
        elif a.cmd == "html":
            html(a.file)
            print(f"Written: {a.file}")
        elif a.cmd == "answer":
            try:
                reply = answer(json.loads(sys.stdin.buffer.readline(65536)))
            except Exception as exc:  # noqa: BLE001 - always one line of JSON
                reply = {"ok": False, "error": type(exc).__name__}
            sys.stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
            sys.stdout.flush()
        elif a.cmd == "check":
            hw = read_hardware()
            print(f"bus {BUS}, address 0x{hw.address:02x}, pinmap {hw.pin_name}, approved: {'yes' if hw.approved else 'NO'}")
            return 0 if hw.approved else 3
        elif a.cmd == "heart":
            write_state({"at": time.time()}, ASKED)
            if pages.get(pages._json(ASKED), "at", kind=float) is None or time.time() - pages._json(ASKED)["at"] > 5:
                raise ValueError("could not ask; run it with sudo")
            print("Asked. It beats within a second or two, unless the LCD is off or shows a warning.")
        elif a.cmd == "identify":
            operator_bus(a.wired)
            found = []
            for address in ADDRESSES:
                port = open_bus(BUS, address)
                try:
                    found.append((address, port.read()))
                except OSError:
                    pass
                finally:
                    port.close()
            for address, v in found:
                print(f"0x{address:02x}: {'PCF8574' if address < 0x30 else 'PCF8574A'} (pins read 0x{v:02x})")
            print(f"{len(found)} found on bus {BUS}." + ("" if found else " Check power, ground, SDA/SCL and the level shifter."))
        elif a.cmd == "trial":
            operator_bus(a.wired)
            check_address(a.address)
            screen = Screen(open_bus(BUS, a.address), pinmap(a.pinmap), a.backlight_active == "high")
            screen.start()
            screen.show(lines("Row 1: PirateBox LCD", "Row 2: " + a.pinmap[:13], "Row 3: °♥⚓▲▼⚡", "Row 4: 0123456789abc"))
            print("Read the four rows now. The light goes off and on, then the heart beats.")
            time.sleep(max(1, min(600, a.hold)))
            screen.backlight(False)
            time.sleep(2)
            screen.backlight(True)
            time.sleep(1)
            for frame, seconds in scenes.heartbeat():
                screen.show(frame)
                time.sleep(seconds)
            screen.stop()
        elif a.cmd == "daemon":
            logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
            try:
                inbox = touch.Inbox(touch.LCD_SOCKET)
            except OSError as exc:
                log.warning("The touch panel cannot reach the LCD program (%s).", exc)
                inbox = None
            try:
                pad = touch.read_hardware().keys
            except (OSError, ValueError):
                pad = 12
            daemon = Daemon(read_hardware(), lock=touch.LOCK_FILE, inbox=inbox, pad=pad)
            for sig in (signal.SIGTERM, signal.SIGINT):
                signal.signal(sig, lambda *_: (daemon.stop.set(), inbox and inbox.wake()))
            log.info("LCD service started; hardware %s.", "approved" if daemon.hw.approved else "NOT approved, the bus stays closed")
            daemon.run()
    except (ValueError, OSError) as exc:
        print(f"LCD: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

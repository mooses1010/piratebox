#!/usr/bin/env python3
"""Flair on the 20x4 LCD (docs/LCD-FLAIR.md). Everything here is simulated: the
bytes go through a display controller made of software, never to a real bus.
Parts run side by side, two at a time on the Pi:  python3 tools/test_flair.py Shows | Pictures | Course | Rules | Moments | Service"""
import json
import os
import random
import re
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import piratebox_lcd as lcd  # noqa: E402
import piratebox_lcd_flair as flair  # noqa: E402
import piratebox_lcd_gauges as gauges  # noqa: E402
import piratebox_lcd_pages as pages  # noqa: E402
import piratebox_lcd_shows as shows  # noqa: E402
import piratebox_lcd_ui as ui  # noqa: E402
import piratebox_touch as touch  # noqa: E402
from piratebox_lcd_panel import Screen, SimPanel, rom  # noqa: E402

NOW = time.mktime((2026, 12, 18, 14, 16, 42, 0, 0, -1))
KINDS = ("home", "voyage", "emergency", "bare")


def data(kind="home"):
    return lcd.demo(kind, NOW)


def dots(cells):
    return [c if type(c) is tuple else rom(ord(c)) if c != " " else (0,) * 8 for c in cells]


class Glass:
    """A composer, a screen and a simulated panel; says whether the glass shows what was meant."""

    def __init__(self):
        self.sim, self.composer = SimPanel(), flair.Composer()
        self.screen = Screen(self.sim, sleep=self.sim.sleep)
        self.screen.start()

    def show(self, frame):
        before = self.screen.bytes_sent
        self.screen.show(frame)
        return self.screen.bytes_sent - before

    def seen(self):
        p = self.sim.picture()
        return [tuple(p["cgram"][c & 7]) if c < 16 else rom(c) for c in p["cells"]]


class Shows(unittest.TestCase):
    def test_every_show_fits_the_glass(self):
        for name, (title, _, make) in shows.SHOWS.items():
            self.assertLessEqual(len(title), 24)
            for big in (False, True):
                for seed, kind in enumerate(KINDS * 2):
                    c, seconds = flair.Composer(), 0.0
                    for cells, sec, *face in make(data(kind), random.Random(seed), big):
                        self.assertEqual(len(cells), 80, name)
                        frame = c.frame(cells)
                        self.assertLessEqual(len(frame.glyphs), 8)
                        self.assertGreaterEqual(sec, 0.07, name)
                        seconds += sec
                        if face and face[0]:
                            self.assertLessEqual(len(face[0][1]), 22, (name, face))
                            self.assertIn(face[0][0], {"heart", *__import__("piratebox_expressions").EXPRESSIONS}, name)
                    self.assertEqual(c.overflow, 0, (name, kind, big))
                    self.assertTrue(2.0 < seconds < 22, (name, seconds))

    def test_the_glass_shows_exactly_what_was_drawn(self):
        for name in ("ship", "plasma", "bubbles", "flag", "treasure", "kraken", "equalizer", "christmas", "level-up", "whale", "gears"):
            g = Glass()
            for cells, *_ in shows.SHOWS[name][2](data(), random.Random(3), True):
                sent = g.show(g.composer.frame(cells))
                self.assertEqual(g.seen(), dots(cells), name)
                self.assertLess(sent * 9 / 100, 100, f"{name}: {sent} bytes take longer than a step")

    def test_menu_holds_every_show_once(self):
        self.assertEqual(set(ui.GROUPS.values()), set(shows.groups()))
        for group, of in shows.groups().items():
            items = ui.menu_group(group)(data(), None)
            self.assertEqual([i[3][2] for i in items], list(of))
            for _, label, *_ in items:
                self.assertLessEqual(len(label), 18)
        self.assertTrue(set(shows.CALM) <= set(shows.FOR_ALL) <= set(shows.SHOWS))

    def test_seasons_and_the_moon(self):
        at = lambda m, d: shows.season(time.localtime(time.mktime((2026, m, d, 12, 0, 0, 0, 0, -1))))  # noqa: E731
        self.assertEqual((at(12, 24), at(1, 1), at(9, 19), at(10, 31), at(6, 1)), ("christmas", "new-year", "pirate-day", "spooks", None))
        full = time.mktime((2026, 12, 24, 1, 0, 0, 0, 0, 0))            # a known full moon
        self.assertEqual(shows.moon_phase(full)[1], "Full moon")

    def test_nothing_is_claimed_that_is_not_so(self):
        d = data("bare")
        rows = []
        for cells, *_ in shows.SHOWS["boot"][2](d, random.Random(1), True):
            rows.append("".join(c if type(c) is str else "#" for c in cells))
        text = " ".join(rows)
        self.assertIn("Battery --", text)
        self.assertNotIn("Sensors ok", text)
        d = data()                                                      # a trip too short to be kept is not "Saved"
        text = " ".join("".join(c if type(c) is str else "#" for c in cells) for cells, *_ in shows.trip_ends(d, random.Random(1), True))
        self.assertNotIn("Saved", text)
        d["trip_log"]["trips"][0] |= {"started": NOW - 1000, "elapsed": 990.0}
        text = " ".join("".join(c if type(c) is str else "#" for c in cells) for cells, *_ in shows.trip_ends(d, random.Random(1), True))
        self.assertIn("Saved", text)


class Pictures(unittest.TestCase):
    def look(self, kind, make, level="max", **s):
        k = gauges.Look(flair.Flair(), data(kind), lcd.settings({"flair": level} | s), level)
        k.make = make
        return k

    def test_every_picture_at_every_moment(self):
        shown = set()
        for kind in KINDS:
            for level in ("flair", "max"):
                for page, makers in gauges.GAUGES.items():
                    self.assertIn(page, pages.PAGES)
                    for i, make in enumerate(makers):
                        k, c = self.look(kind, make, level), flair.Composer()
                        if make(k) is None:
                            continue
                        shown.add((page, i))
                        for n in range(90):
                            cells = k.draw(n * 0.13)
                            self.assertEqual(len(cells), 80)
                            c.frame(cells)
                        self.assertEqual(c.overflow, 0, (page, i, kind))
        calm = data()
        calm["alerts"] = None
        for word in ("Sunny", "Light Rain", "Snow", "Clear"):
            calm["weather"]["observation"]["text"] = word
            k = gauges.Look(flair.Flair(), calm, lcd.settings({"flair": "max"}), "max")
            self.assertIsNotNone(gauges.weather_sky(k, 1.0), word)
        shown.add(("weather", 0))
        self.assertEqual(shown, {(p, i) for p, m in gauges.GAUGES.items() for i in range(len(m))})

    def big_number(self, cells, width, left=0):
        """Reads a big number back from the glass."""
        half = []
        for r in range(3):
            row = cells[r * 20 + left:r * 20 + left + width]
            half.append([int(c in (flair.FULL, flair.UPPER)) for c in row])
            half.append([int(c in (flair.FULL, flair.LOWER)) for c in row])
        return half[:5]

    def test_figures_are_true_from_the_first_picture(self):
        for level in ("flair", "max"):
            k = self.look("home", gauges.power_charge, level)
            for t in (0.0, 0.1, 0.5, 2.0, 9.0):
                self.assertEqual(self.big_number(k.draw(t), 7), flair.bitmap("83"), (level, t))

    def test_digits_roll_to_the_new_number(self):
        k = self.look("home", gauges.power_charge)
        k.draw(0.0)
        k.draw(1.0)
        k.d["status"]["ups"]["estimated"]["percent"] = 84
        k.draw(2.0)
        mid = self.big_number(k.draw(2.3), 7)
        self.assertNotIn(mid, (flair.bitmap("83"), flair.bitmap("84")))
        self.assertEqual([r[:3] for r in mid], [r[:3] for r in flair.bitmap("84")])     # the 8 stands still
        self.assertEqual(self.big_number(k.draw(2.8), 7), flair.bitmap("84"))
        still = self.look("home", gauges.power_charge, fl_still=True)
        still.draw(9.0)
        still.d["status"]["ups"]["estimated"]["percent"] = 84
        self.assertEqual(self.big_number(still.draw(9.0), 7), flair.bitmap("84"))

    def test_words_fit(self):
        for w in ("HELLO", "AHOY", "READY", "FIX!", "SAIL!", "23:59", "YARR!", "2026"):
            self.assertLessEqual(flair.wide(w), 20, w)
        self.assertFalse(flair.banner(flair.Grid(), "FAR TOO LONG"))
        for font, h in ((flair.FONT3, 5), (flair.FONT7, 7)):
            for ch, rows in font.items():
                rows = rows.split(",")
                self.assertEqual((len(rows), len({len(r) for r in rows})), (h, 1), ch)

    def test_transitions(self):
        old = flair.cells_of(pages.PAGES["overview"][1](data())[0])
        new = self.look("home", gauges.time_clock).draw(1.0)
        for name, (_, fx) in flair.EFFECTS.items():
            for seed in range(6):
                g, seconds = Glass(), 0.0
                g.show(g.composer.frame(old))
                for cells, sec in fx(old, new, random.Random(seed), 0.12):
                    self.assertEqual(len(cells), 80, name)
                    g.show(g.composer.frame(cells))
                    seconds += sec
                g.show(g.composer.frame(new))
                self.assertEqual(g.seen(), dots(new), name)
                self.assertTrue(0.2 < seconds < 2.0, (name, seconds))
        self.assertTrue({e for f in flair.FITTING.values() for e in f} | set(flair.QUIET) <= set(flair.EFFECTS))
        self.assertEqual(set(flair.FITTING), set(pages.PAGES))

    def test_characters_are_shared_out_without_a_wrong_one(self):
        rng, g = random.Random(1), Glass()
        pool = [tuple(rng.randrange(1, 32) for _ in range(8)) for _ in range(40)]
        for _ in range(250):
            some = rng.sample(pool, rng.randrange(1, 9))
            cells = [rng.choice(some) if rng.random() < 0.3 else rng.choice("ab ") for _ in range(80)]
            g.show(g.composer.frame(cells))
            self.assertEqual(g.seen(), dots(cells))
        many = flair.Grid(pool * 2)                                     # too many: blank, never wrong
        g.show(g.composer.frame(many))
        self.assertEqual(g.composer.overflow, 1)
        for a, b in zip(g.seen(), dots(many)):
            self.assertIn(a, (b, (0,) * 8))

    def test_a_change_in_place_costs_little(self):
        g = Glass()
        a, b = flair.Grid(), flair.Grid()
        for k in range(60, 80):
            a[k], b[k] = flair.wave(0.0)[k % 2], flair.wave(0.2)[k % 2]
        g.show(g.composer.frame(a))
        self.assertLess(g.show(g.composer.frame(b)), 120)               # two characters redrawn, no cell written

    def test_the_place_goes_no_further(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gauges, "HISTORY", t + "/"), mock.patch.dict(gauges._cache, clear=True):
            x = gauges.extras({"now": NOW, "field": {"location": {"lat": 47.6, "lon": -122.3}}})
            self.assertEqual((set(x), set(x["sun"])), ({"sun", "trace"}, {"sunrise", "sunset"}))
            self.assertTrue(0 < x["sun"]["sunset"] - x["sun"]["sunrise"] < 86400)
            self.assertNotIn("47.6", json.dumps(x))
            self.assertEqual(gauges.sun_times(89, 0, NOW), {})          # polar night
            gauges._cache.clear()
            self.assertEqual(gauges.extras({"now": NOW, "field": None})["sun"], {})


class Run:
    """The real Director with example data."""

    def __init__(self, kind="home", buttons=False, rng=3, **s):
        self.d = data(kind)
        self.act = lcd.Pretend(self.d, False)
        self.ui = ui.Interface(self.act, ui.Lock(), random.Random(rng))
        self.ui.configure(touch.settings({"enabled": buttons}))
        self.s = lcd.settings({"enabled": True, "flair": "max", "personality": False} | s)
        self.dir = lcd.Director(random.Random(rng), greet=False, ui=self.ui, flair_rng=random.Random(rng))
        self.now, self.frame, self.light, self.wait, self.names = 1000.0, None, None, 0.0, []
        self.faces = []
        self.act.face = lambda *a: self.faces.append(a)
        self.step()

    def step(self):
        self.frame, self.light, self.wait = self.dir.tick(self.d, self.s, self.now)
        assert 0 < self.wait <= 1, self.wait
        assert len(self.frame.glyphs) <= 8
        self.ui.shown(self.now)
        if not self.names or self.names[-1] != self.dir.scene_name:
            self.names.append(self.dir.scene_name)
        self.now += self.wait
        return self

    def go(self, seconds):
        end = self.now + seconds
        while self.now < end:
            self.step()
            self.d["now"] = NOW + self.now - 1000
            self.d["local"] = time.localtime(self.d["now"])
        return self

    def tap(self, b):
        self.now += 0.05
        self.dir.tap({"tap": b, "t0": self.now - 0.01, "t1": self.now}, self.now, self.d)
        return self.step()

    def until_show(self, limit=1500):
        end = self.now + limit
        while self.dir.scene_name is None or not self.dir.scene:
            self.step()
            assert self.now < end, "no show came"
        return self


class Course(unittest.TestCase):
    def test_normal_never_comes_near_flair(self):
        boom = mock.Mock(side_effect=AssertionError("Flair was used"))
        with mock.patch.multiple(flair.Flair, turn=boom, show=boom, due=boom, make=boom, notice=boom, dress=boom, change=boom):
            for kind in KINDS:
                r = Run(kind, flair="normal", personality=True, heart="often").go(900)
                self.assertEqual(r.faces, [])
        self.assertEqual(lcd.settings({})["flair"], "normal")

    def test_every_familiar_page_still_comes(self):
        for level in ("flair", "max"):
            r, seen = Run(flair=level, fl_shows=False), set()
            plain = lambda frame: tuple(dots(flair.frame_cells(frame)))  # noqa: E731
            want = {p: {plain(lcd.lines(*rows)) for rows in f(r.d)} for p, (_, f) in pages.PAGES.items() if f(r.d) and p not in ("time", "overview")}
            for _ in range(9000):
                r.step()                                                # the example's clock stands still here
                seen.add(plain(r.frame))
                if all(v <= seen for v in want.values()):
                    break
            self.assertEqual([p for p, v in want.items() if not v <= seen], [], level)

    def test_warnings_come_at_once(self):
        def critical(d):
            d["status"]["ups"]["alert"]["level"] = "critical"

        def low_5v(d):
            d["status"]["power"]["undervoltage_now"] = True        # strict mode; the others: test_lcd_power.py

        def emergency(d):
            d["mode"] = "emergency"
        for what in (critical, low_5v, emergency):
            r = Run(uv_mode="strict").until_show()
            what(r.d)
            r.step()
            self.assertIsNone(r.dir.scene, what.__name__)
            plain = Run(flair="normal", uv_mode="strict")
            what(plain.d)
            plain.step()
            self.assertEqual(r.light, plain.light)
            names = r.names[:]
            r.go(200)
            self.assertEqual({n for n in r.names[len(names):]} - {None, "warning", "emergency"}, set(), what.__name__)


class Rules(unittest.TestCase):
    def test_light_is_decided_as_before(self):
        """Over the same course of events Flair switches the light exactly as Normal does."""
        course = []
        for level in flair.LEVELS:
            r, lights = Run(flair=level, uv_mode="strict"), []
            for minute in range(40):
                r.d["status"]["power"]["undervoltage_now"] = minute in (5, 6, 20)
                r.d["status"]["ups"]["alert"]["level"] = "low" if 30 <= minute < 33 else "normal"
                end = 1000.0 + (minute + 1) * 60
                while r.now < end:
                    r.wait = 0
                    r.frame, r.light, w = r.dir.tick(r.d, r.s, r.now)
                    r.now = min(end, r.now + w)
                lights.append(r.light)
            course.append(lights)
        self.assertEqual(course[0], course[1])
        self.assertEqual(course[0], course[2])
        self.assertIn(False, course[0])

    def test_saves_its_strength(self):
        for change in ({"percent": 20}, {"cpu": 80.0}, {"stealth": True}):
            r = Run(stealth=change.get("stealth", False))
            if "percent" in change:
                r.d["status"]["ups"]["estimated"]["percent"] = change["percent"]
                r.d["status"]["ups"]["inferred"]["flow"] = "discharging"
            if "cpu" in change:
                r.d["sys"]["cpu_c"] = change["cpu"]
            r.now += 100
            r.go(5)
            n, at = 0, r.now
            while r.now < at + 600:
                r.step()
                n += 1
            self.assertLess(n / 600, 1.2, change)
            self.assertIsNone(r.dir.scene)

    def test_calm_pictures_do_not_move(self):
        r, n = Run(fl_still=True, fl_often="often"), 0
        while r.now < 1600:
            r.step()
            n += 1
        self.assertLess(n, 700)
        self.assertEqual(set(r.names), {None})

    def test_switches(self):
        self.assertEqual(set(Run(fl_shows=False, fl_often="often").go(1500).names), {None})
        self.assertGreater(len(set(Run(fl_often="often").go(1500).names)), 4)
        with mock.patch.object(gauges.Look, "draw", side_effect=AssertionError):
            Run(fl_big=False, fl_shows=False).go(300)
        with mock.patch.object(flair.Flair, "effect", side_effect=AssertionError):
            Run(fl_turns=False).go(300)

    def test_ornaments_vary_and_leave_room(self):
        for level, low, high in (("flair", 1, 4), ("max", 5, 24)):
            r = Run(flair=level).go(2400)
            names = [n for n in r.names if n]
            self.assertTrue(low <= len(names) <= high, (level, names))
            self.assertTrue(all(a != b for a, b in zip(names, names[1:])), names)


class Moments(unittest.TestCase):
    def test_events(self):
        def wait_for(r, name, limit=90):
            end = r.now + limit
            while r.now < end:
                r.step()
                if r.dir.scene_name == name:
                    return True
            return False
        quiet = {"fl_often": "rare", "flair": "flair"}
        r = Run("voyage", **quiet)
        r.go(5)
        self.assertEqual(len(r.dir.flair.queue), 0)                     # what was so before is no news
        r.d["status"]["ups"]["inferred"]["flow"] = "charging"
        self.assertTrue(wait_for(r, "charger"))
        r.go(20)
        r.d["status"]["ups"]["inferred"]["flow"] = "discharging"
        r.step()
        r.d["status"]["ups"]["inferred"]["flow"] = "charging"
        self.assertFalse(wait_for(r, "charger", 200))                   # not again so soon
        g = r.d["esp"]["sensors"]["gnss"]
        g["state"] = "searching"
        r.go(100)
        g["state"] = "fix"
        self.assertTrue(wait_for(r, "fix"))
        r.d["trips"] = {k: v for k, v in r.d["trips"].items() if k != "trip"}
        self.assertTrue(wait_for(r, "trip-ends", 2))                    # by the operator: at once
        r.d["field"]["last_session"] = {"ended_at": NOW - 9, "result": "complete", "bytes": 2e6}
        r.step()
        r.d["field"]["last_session"] = {"ended_at": NOW, "result": "complete", "bytes": 2e6}
        self.assertTrue(wait_for(r, "sync"))
        r.d["prog"]["history"].append({"ts": NOW, "kind": "achievement", "label": "Example medal 2"})
        self.assertFalse(wait_for(r, "achievement", 40))                # greetings are switched off
        hidden = Run(**quiet)
        hidden.d["trips_shown"] = False
        hidden.go(3)
        hidden.d["trips"] = {"trip": {"dist": 1.0}}
        self.assertFalse(wait_for(hidden, "trip-begins", 60))
        off = Run("voyage", fl_events=False, **quiet)
        off.d["status"]["ups"]["inferred"]["flow"] = "charging"
        self.assertFalse(wait_for(off, "charger"))

    def test_familiar_moments_grow(self):
        for level, kind in (("max", flair.Reel), ("normal", list)):
            r = Run(flair=level, personality=True, heart="off")
            r.d["prog"]["history"].append({"ts": NOW, "kind": "level_up", "label": "Reached level 13"})
            while not r.dir.scene:
                r.step()
            self.assertEqual((r.dir.scene_name, type(r.dir.scene)), ("level-up", kind))

    def test_mesh_packets_interrupt_nothing(self):
        r = Run(fl_shows=False)
        for i in range(400):
            r.d["prog"]["mesh_radio"]["packets_1h"] = 60 + i
            r.go(1)
        self.assertEqual(set(r.names), {None})

    def test_buttons_go_first(self):
        r = Run(buttons=True, fl_often="often").until_show()
        self.assertFalse(r.dir.by_hand)
        r.tap(5)                                                        # one tap: show over, menu open
        self.assertEqual((r.dir.scene, r.ui.stack[-1]["name"]), (None, "main"))
        self.assertIn("MENU", r.frame.rows[0])
        n = r.now
        for _ in range(5):
            r.tap(3)
        self.assertLess(r.now - n, 6)
        self.assertEqual(r.ui.stack[-1]["at"], 5)

    def test_onboard_menu(self):
        r = Run(buttons=True, flair="normal")
        r.ui.touched = r.now
        r.ui.open(("menu", "flair"))
        r.step()
        self.assertEqual(r.frame.rows[0].split()[0], "PRESENTATION")
        r.ui.open(("do", "flair", "flair", "max"), r.now, r.d)
        r.ui.touched = r.now
        r.step()
        self.assertEqual(r.ui.choice, {"flair": "max"})
        r.go(60)                                                        # the menu closes, Flair has begun
        self.assertIsNotNone(r.dir.flair.drew)
        r.ui.open(("menu", "shows-sea"))
        r.ui.open(("do", "show", "whale"), r.now, r.d)
        r.ui.touched = r.now
        r.step()
        self.assertEqual((r.dir.scene_name, r.dir.by_hand), ("whale", True))
        r.tap(2)                                                        # asked for: the tap only ends it
        self.assertEqual((r.dir.scene, r.ui.stack[-1]["name"]), (None, "shows-sea"))

    def test_lock_and_open(self):
        r = Run(buttons=True, fl_shows=False)
        r.go(2)
        r.ui.lock.set(True, "panel")
        r.step()
        self.assertEqual(r.dir.scene_name, "locked")
        for b in (3, *map(int, r.ui.lock.code)):                        # the first touch shows how, over the show
            r.tap(b)
        self.assertFalse(r.ui.lock.locked)
        r.step()
        self.assertEqual(r.dir.scene_name, "unlocked")
        r.tap(5)
        self.assertEqual(r.ui.stack[-1]["name"], "main")

    def test_the_oled_plays_along(self):
        r = Run()
        r.dir.show_asked = "ship"
        r.step()
        r.go(5)
        self.assertGreaterEqual(len(r.faces), 2)
        r = Run(fl_oled=False)
        r.dir.show_asked = "ship"
        r.step()
        r.go(5)
        self.assertEqual(r.faces, [])
        r = Run(flair="normal")                                         # picked by hand in Normal: yes; afterwards nothing more
        r.dir.show_asked = "heartline"
        r.step()
        r.go(12)
        n = len(r.faces)
        self.assertGreater(n, 0)
        r.go(300)
        self.assertEqual(len(r.faces), n)

    def test_a_fault_in_flair_ends_in_normal(self):
        def bad(*_):
            raise KeyError("x")
        for where in ((gauges.Look, "draw"), (flair.Composer, "frame"), (flair.Flair, "notice")):
            with mock.patch.object(*where, bad), self.assertLogs("piratebox-lcd", "ERROR") as said:
                r = Run(fl_often="often").go(60)
                self.assertTrue(r.dir.flair_fault)
                self.assertEqual(len(said.records), 1)
                r.d["status"]["ups"]["alert"]["level"] = "critical"
                self.assertEqual(r.step().frame, lcd.lines(*pages.urgent(r.d)[1]))

    def test_load(self):
        """What goes over the wire, and how long a step keeps the bus."""
        for level, most in (("normal", 100), ("flair", 900), ("max", 1200)):
            r, g = Run(flair=level, fl_often="often"), Glass()
            worst = 0
            before = g.screen.bytes_sent
            while r.now < 1500:
                worst = max(worst, g.show(r.frame))
                r.go(0.001)
            self.assertLess((g.screen.bytes_sent - before) / 500, most, level)
            self.assertLess(worst * 9 / 100, 90, level)                 # ms at 100 kHz


class Service(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name
        for name in ("SETTINGS", "ASKED", "FLAIR_FILE", "LOCK_ASKED"):
            p = mock.patch.object(lcd, name, os.path.join(t.name, name))
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(touch, "SETTINGS", os.path.join(t.name, "touch"))
        p.start()
        self.addCleanup(p.stop)
        self.now = 5000.0

    def write(self, name, what):
        with open(os.path.join(self.dir, name), "w") as f:
            json.dump(what, f)

    def daemon(self, sim=None):
        self.sent = []
        sim = sim or SimPanel()
        with open(os.path.join(ROOT, "etc/piratebox/lcd.conf")) as f:
            hw = lcd.Hardware(re.sub(r"approved\s*=\s*no", "approved = yes", f.read()))

        def gather(motion="show"):
            return lcd.demo("home", NOW + self.now)
        d = lcd.Daemon(hw, guard=lcd.power.Guard(), port_factory=lambda: sim, clock=lambda: self.now, gather=gather, wait=lambda s: None, sleep=sim.sleep,
                       state=os.path.join(self.dir, "state"), actions=lcd.PanelActions(send=lambda *a: self.sent.append(a) or True))
        return d

    def run_for(self, d, seconds):
        end = self.now + seconds
        while self.now < end:
            self.now += d.step()

    def test_settings(self):
        s = lcd.settings({"flair": "max", "fl_still": 1, "fl_often": "always", "fl_speed": ["x"], "flair_at": "zz"})
        self.assertEqual((s["flair"], s["fl_still"], s["fl_often"], s["fl_speed"], s["flair_at"]), ("max", False, "sometimes", "normal", ""))

    def test_onboard_choice_lasts_until_the_admin_page_is_saved(self):
        self.write("SETTINGS", {"enabled": True, "flair": "normal", "flair_at": "aa"})
        d = self.daemon()
        self.run_for(d, 3)
        d.ui.do_flair(self.now, d.d, "flair", "max")
        self.run_for(d, 15)
        with open(os.path.join(self.dir, "state")) as f:
            self.assertEqual(json.load(f)["flair"], {"flair": "max", "fl_often": "sometimes", "fl_still": False, "onboard": True})
        again = self.daemon()                                           # a restart, or a reboot
        self.run_for(again, 2)
        self.assertEqual(again.ui.choice, {"flair": "max"})
        self.write("SETTINGS", {"enabled": True, "flair": "flair", "flair_at": "bb"})
        self.run_for(again, 2)
        self.assertEqual(again.ui.choice, {})
        self.run_for(third := self.daemon(), 2)
        self.assertEqual(third.ui.choice, {})
        for junk in ("[", '{"over": "bb", "choice": {"flair": "boo", "enabled": false, "fl_still": 1}}', '{"over": "bb", "choice": 7}'):
            with open(lcd.FLAIR_FILE, "w") as f:
                f.write(junk)
            self.run_for(odd := self.daemon(), 2)
            self.assertEqual(odd.ui.choice, {})

    def test_a_show_asked_for_on_the_admin_page(self):
        self.write("SETTINGS", {"enabled": True, "personality": False})
        d = self.daemon()
        self.run_for(d, 1)
        for name, want in (("kraken", "kraken"), ("rm -rf", None), (7, "heart")):
            d.director.scene = None
            self.write("ASKED", {"at": time.time(), "show": name})
            d.asked_at = None
            self.run_for(d, 0.5)
            self.assertEqual(d.director.scene_name, want, name)
            self.run_for(d, 1)
        self.assertTrue(any(m[1].get("asked") is True and m[0] == touch.OLED_SOCKET for m in self.sent))

    def test_broken_wire_and_deaf_oled(self):
        self.write("SETTINGS", {"enabled": True, "flair": "max", "fl_often": "often"})
        sim = SimPanel()
        d = self.daemon(sim)
        d.actions.send = lambda *a: False
        self.run_for(d, 60)
        with mock.patch.object(d.screen, "show", side_effect=OSError("gone")):
            d.step()
        self.assertIsNone(d.screen)
        self.run_for(d, 60)                                             # it comes back by itself
        self.assertIsNotNone(d.screen)

    def test_strange_data(self):
        for kind in KINDS:
            d = lcd.demo(kind, NOW) | {"trace": {"volts": [None] * 20, "pressure": "x"}, "sun": None, "alts": None}
            r = lcd.Director(random.Random(1), ui=None)
            now = 0.0
            while now < 400:
                _, _, w = r.tick(d, lcd.settings({"enabled": True, "flair": "max", "fl_often": "often"}), now)
                now += w

    def test_preview(self):
        ask = lambda what, **kw: lcd.answer({"what": what, "data": "home", "settings": {}} | kw)  # noqa: E731
        for what in ("show:ship", "fx:radar", "power", "rotation"):
            r = ask(what, level="max")
            self.assertTrue(r["ok"])
            self.assertGreater(len(r["steps"]), 10, what)
            self.assertLess(len(json.dumps(r)), 1_000_000)
        for bad in ("show:nothing", "fx:", "show:", 7, None, "toString"):
            self.assertFalse(ask(bad)["ok"], bad)
        self.assertEqual(ask("power"), ask("power", level="normal"))

    def test_panel_preview_tells_one_story(self):
        """Every question replays the whole session: the past may not change."""
        real = lcd.Director.tick

        def course(until):
            log = []

            def tick(director, d, s, now):
                r = real(director, d, s, now)
                log.append((now, director.scene_name, director.page))
                return r
            with mock.patch.object(lcd.Director, "tick", tick), mock.patch.object(lcd.time, "time", lambda: NOW):
                lcd.answer({"what": "panel", "data": "home", "settings": {"fl_often": "often"}, "level": "max", "edges": [], "until": until})
            return [max((x for x in log if x[0] <= 1000 + t), key=lambda x: x[0])[1:] for t in range(112)]
        short, long = course(100_000), course(300_000)
        self.assertGreater(len(set(short)), 5)
        self.assertEqual(short, long)


if __name__ == "__main__":
    unittest.main()

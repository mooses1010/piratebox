#!/usr/bin/env python3
"""The twelve-key keypad without one (docs/TOUCH-PANEL.md): driver and filter on
a simulated MPR121, the interface, the lock, the service around it. Opens no bus.

  python3 tools/test_keypad.py [Driver|Trouble|Measure|Keys|Guard|Service]
"""
import json
import os
import random
import re
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
import piratebox_lcd as lcd  # noqa: E402
import piratebox_lcd_pages as pages  # noqa: E402
import piratebox_lcd_shows as shows  # noqa: E402
import piratebox_lcd_ui as ui  # noqa: E402
import piratebox_mpr121 as mpr121  # noqa: E402
import piratebox_touch as touch  # noqa: E402
from sim_mpr121 import Desk, Sim  # noqa: E402

NOW = time.mktime((2026, 12, 19, 17, 16, 42, 0, 0, -1))
BACK, UP, MENU, LEFT, OK, RIGHT, NO, DOWN, YES, TALK, DISPLAY, LOCK = range(1, 13)


def desk(**kw):
    return Desk(touch, mpr121, **kw)


class Driver(unittest.TestCase):
    def test_every_key_and_its_place(self):
        d = desk()
        self.assertEqual((d.pad.word, d.f.out), ("working", [None] * 12))
        d.tap(*range(1, 13))
        self.assertEqual((d.taps(), d.refused()), (list(range(1, 13)), []))
        self.assertEqual(mpr121.ELECTRODES, (3, 7, 11, 2, 6, 10, 1, 5, 9, 0, 4, 8))      # as printed on the board, row by row
        hw = touch.Hardware("order=reversed")
        self.assertEqual(hw.electrodes[0], 8)                          # upside down: bottom right is now top left
        d = desk(electrodes=hw.electrodes)
        d.sim.load[8] = 25
        d.run(0.15).lift().run(0.3)
        self.assertEqual(d.taps(), [1])

    def test_looks_before_it_writes(self):
        for three in ([0x10, 0x24, 0x05], [0, 0, 0], [0xFF] * 3, [0x10, 0x20, 0]):
            d = desk(settle=False)
            d.sim.reg[0x5C:0x5F] = three
            d.run(8)
            self.assertEqual(d.sim.writes, [], three)                  # another device stays as it is
            self.assertIn("not an MPR121", d.pad.word)
            self.assertLessEqual(d.sim.opened, 1)                      # and is not asked again for minutes
        d = desk()                                                     # what we set up before a restart of the service is ours
        d.pad.close()
        d.pad.chip, d.pad.retry_at = None, 0
        d.run(6)
        self.assertEqual(d.pad.word, "working")

    def test_settings_reach_the_chip(self):
        d = desk(thresholds=list(range(10, 22)))
        self.assertEqual(d.sim.reg[0x41:0x59:2], list(range(10, 22)))
        self.assertTrue(all(0 < r < t for t, r in zip(d.sim.reg[0x41:0x59:2], d.sim.reg[0x42:0x5A:2])))
        self.assertEqual(d.sim.reg[0x5E], mpr121.RUNNING)
        self.assertEqual(d.sim.reg[0x7B] & 2, 0)                       # no readjusting by itself under a finger
        self.assertEqual(d.sim.reg[0x7B] >> 6, d.sim.reg[0x5C] >> 6)   # the datasheet: both the same
        self.assertEqual(d.sim.reg[0x33:0x36], [0, 0, 0])              # baseline stands still while touched
        d.pad.configure([30] * 12)
        d.run(5).tap(5)
        self.assertEqual((d.sim.reg[0x41], d.taps()), (30, []))        # too weak for the new threshold
        d.tap(5, counts=45)
        self.assertEqual(d.taps(), [5])
        n = d.sim.opened
        d.pad.configure([30] * 12)
        d.run(3)
        self.assertEqual(d.sim.opened, n)                              # nothing new, nothing done

    def test_traffic(self):
        d = desk()
        a, b, t = d.sim.bytes, d.sim.transfers, d.sim.now
        d.run(60)
        self.assertLess((d.sim.bytes - a) / 60, 320)                   # 100 kHz carries about 11000 a second
        self.assertLess((d.sim.transfers - b) / 60, 45)
        self.assertGreater(d.sim.now - t, 59)
        d = desk(present=False, settle=False)
        d.run(3600)
        self.assertLessEqual(d.sim.opened, 4 + 12)                     # a missing keypad is left in peace

    def test_find_reads_only(self):
        sim = Sim()
        there = {(1, 0x5A): sim}

        def port(bus, address):
            if bus == 7:
                raise FileNotFoundError(2, "No such file or directory")
            return there.get((bus, address), Sim(present=True)).port() if (bus, address) in there else Nobody()

        class Nobody:
            def read(self, *_):
                raise OSError(121, "Remote I/O error")

            def close(self):
                pass
        self.assertEqual(mpr121.find(port), ([(1, 0x5A, True)], ["bus 7: No such file or directory"]))
        self.assertEqual(sim.writes, [])
        sim.reg[0x5C] = 7
        self.assertEqual(mpr121.find(port)[0], [(1, 0x5A, False)])


class Trouble(unittest.TestCase):
    def test_missing_then_plugged_in(self):
        d = desk(present=False, settle=False).run(30)
        self.assertIn("no answer", d.pad.word)
        self.assertFalse(d.pad.report(d.sim.now)["working"])
        d.sim.present = True
        d.run(90).tap(7)
        self.assertEqual((d.pad.word, d.taps()), ("working", [7]))

    def test_a_few_failed_transfers_cost_nothing(self):
        d = desk()
        d.press(4).run(0.05)
        d.sim.fail = 2
        d.run(0.1).lift().run(0.4)
        self.assertEqual((d.taps(), d.pad.errors, d.pad.losses), ([4], 2, 0))

    def test_wire_off_while_touched_is_no_tap(self):
        d = desk()
        d.press(4).run(0.1)
        d.sim.dead = True
        d.run(0.5)
        self.assertEqual((d.taps(), d.refused()), ([], ["keypad lost"]))
        self.assertEqual(d.f.raw, [0] * 12)
        d.sim.dead = False
        d.lift().run(15).tap(4)
        self.assertEqual(d.taps(), [4])

    def test_restart_of_the_chip_is_no_tap(self):
        """Its answer 'nothing touched' looks just like a finger leaving."""
        for when in (0.06, 0.1, 0.4):
            d = desk()
            d.press(9).run(when)
            d.sim.power_on()
            d.run(0.3).lift().run(6)
            self.assertEqual((d.taps(), d.pad.resets, d.pad.word), ([], 1, "working"))
            d.tap(9)
            self.assertEqual(d.taps(), [9])

    def test_restart_while_nobody_touches_is_noticed(self):
        d = desk()
        d.sim.power_on()
        d.run(8).tap(2)
        self.assertEqual((d.pad.resets, d.taps()), (1, [2]))

    def test_keeps_restarting_gets_rarer(self):
        d = desk()
        n = d.sim.opened
        for _ in range(600):
            d.sim.power_on()
            d.run(1)
        self.assertLess(d.sim.opened - n, 12)

    def test_overcurrent(self):
        d = desk()
        d.press(1).run(0.1)
        d.sim.overcurrent()
        d.run(0.2)
        self.assertIn("overcurrent", d.pad.word)
        d.lift().run(6).tap(1)
        self.assertEqual(d.taps(), [1])

    def test_garbled_answer(self):
        d = desk()
        real = d.sim.read
        with mock.patch.object(d.sim, "read", lambda reg, n: [0xFF] * n):
            d.run(0.4)
        d.sim.read = real
        self.assertEqual(d.taps(), [])
        d.run(10).tap(3)
        self.assertEqual(d.taps(), [3])

    def test_two_keys_and_a_palm(self):
        d = desk()
        d.press(5).press(6).run(0.2).lift().run(0.5)                   # a finger on the gap
        d.sim.load = [25.0] * 12                                       # a palm
        d.run(0.3).lift().run(0.5)
        for k in (2, 5, 8):                                            # a cloth wiping down
            d.lift().press(k).press(min(12, k + 3)).run(0.08)
        d.lift().run(0.5)
        self.assertEqual((d.taps(), set(d.refused())), ([], {"overlap"}))
        d.press(5, near=0.5).run(0.15).lift().run(0.5)                 # strong influence on neighbours: refused, not guessed
        self.assertEqual(d.taps(), [])

    def test_stuck_key(self):
        d = desk()
        d.sim.load[mpr121.ELECTRODES[0]] = 30                          # a drop on BACK
        d.run(12)
        self.assertEqual((d.f.out[0], d.taps()), ("stuck", []))
        d.press(8).run(0.15)
        d.sim.load[5] = 0
        for e in (1, 4, 6, 9, 0, 2, 8, 10):
            d.sim.load[e] = 0
        d.sim.load[mpr121.ELECTRODES[0]] = 30
        d.run(0.5)
        self.assertEqual(d.taps(), [8])                                # the others go on
        base = d.sim.base[3]
        d.run(60)
        self.assertEqual(d.sim.base[3], base)                          # a long touch does not become the new nothing
        self.assertEqual(d.pad.renewed, 0)
        d.run(330)                                                     # unmoved for five minutes: a changed lid
        self.assertEqual((d.pad.renewed, d.f.out[0]), (1, None))
        d.sim.load[3] = 0                                              # dries: the baseline follows upwards by itself
        d.run(20).tap(1)
        self.assertEqual(d.taps()[-1], 1)

    def test_no_new_baseline_under_a_moving_hand_and_seldom(self):
        d = desk()
        rng = random.Random(4)
        for _ in range(400):
            d.sim.load[3] = 30 + rng.randint(0, 25)
            d.run(1)
        self.assertEqual(d.pad.renewed, 0)
        n = 0
        for _ in range(8):                                             # steady water that grows again and again
            d.sim.load = [x + 30 for x in d.sim.load]
            d.run(330)
            n += 1
        self.assertLessEqual(d.pad.renewed, 3)

    def test_finger_at_the_start(self):
        d = desk(settle=False)
        d.press(6).run(6).lift().run(4)
        self.assertEqual(d.taps(), [])
        d.tap(6)
        self.assertEqual(d.taps(), [6])

    def test_dead_electrode(self):
        d = desk(settle=False)
        d.sim.broken_electrode = 7
        d.run(8)
        self.assertEqual([o for o in d.f.out if o], ["out of range"])
        d.tap(UP, LEFT, OK)
        self.assertEqual(d.taps(), [LEFT, OK])

    def test_slow_drift_is_no_touch(self):
        d = desk()
        for _ in range(400):                                           # forty counts in 400 s, like moisture
            d.sim.load = [x + 0.1 for x in d.sim.load]
            d.run(1)
        self.assertEqual((d.taps(), d.refused()), ([], []))
        d.sim.load = [x + 0 for x in d.sim.load]
        keep = list(d.sim.load)
        d.sim.load[6] += 25
        d.run(0.15)
        d.sim.load = keep
        d.run(0.4)
        self.assertEqual(d.taps(), [OK])


class Measure(unittest.TestCase):
    def run_test(self, strength=22, near=0.2, noise=1, absent=None, broken=None):
        d, said, at = desk(settle=False, noise=noise), [], {}
        d.sim.broken_electrode = broken
        plain = d.sleep

        def sleep(seconds):                                            # somebody doing what the screen says
            plain(seconds)
            if at.get("key"):
                part = (d.clock() - at["t"]) % 0.5
                d.lift()
                if 0.2 < part < 0.35 and at["key"] != absent:
                    d.press(at["key"], counts=strength, near=near)
        d.pad.sleep = sleep

        def out(line="", end=None):
            said.append(line)
            m = re.match(r"Tap key (\d+)", line)
            if m:
                at.update(key=int(m[1]), t=d.clock())
        return touch.measure(d.pad, lambda: False, out, clock=d.clock), said

    def test_good_panel(self):
        for strength in (14, 22, 60):
            code, said = self.run_test(strength)
            self.assertEqual(code, 0, said[-16:])
            good = touch.thresholds(said[-1].strip())
            self.assertEqual(len(good), 12)
            self.assertTrue(all(0.3 * strength < t < 0.8 * strength for t in good), good)

    def test_bad_panels(self):
        self.assertEqual(self.run_test(4)[0], 1)                       # an air gap
        code, said = self.run_test(22, near=0.9)                       # neighbours feel almost as much
        self.assertEqual((code, any("NOT GOOD" in x for x in said)), (1, True))
        code, said = self.run_test(absent=7)
        self.assertTrue(any("key 7 (NO): too weak" in x for x in said))
        code, said = self.run_test(broken=0)
        self.assertIn("out of range", said[-1])
        self.assertEqual(self.run_test(noise=15)[0], 1)

    def test_suggest(self):
        self.assertEqual(mpr121.suggest([2], [20], [5]), [11])
        self.assertEqual(mpr121.suggest([2, 2, 2], [10, 20, None], [12, 14, 0]), [None, None, None])

    def test_report_learns_from_ordinary_taps(self):
        d = desk()
        self.assertIsNone(d.pad.report(d.clock())["suggest"])
        d.run(10)
        for _ in range(3):
            d.tap(*range(1, 13), after=0.5)
        r = d.pad.report(d.clock())
        self.assertEqual(len(r["suggest"]), 12)
        self.assertTrue(all(5 < t < 20 for t in r["suggest"]), r)
        rep = touch.Report(keys=12)
        for e in d.got:
            rep.add(e)
        rows = touch.table(d.f, rep, r)
        self.assertEqual((len(rows), rows[1].split()[:3]), (14, ["1", "E3", "free"]))


class Bench:
    """The real Director and Interface, as in test_touch.py, with the keypad."""

    def __init__(self, kind="home", panel=None, s=None, locked=False, rng=3):
        self.d = lcd.demo(kind, NOW) | {"sun": {}, "trace": {}}
        self.act = lcd.Pretend(self.d, False)
        self.ui = ui.Interface(self.act, ui.Lock(), random.Random(rng))
        self.ui.use(12)
        self.ui.configure(touch.settings({"enabled": True} | (panel or {})))
        self.ui.lock.locked = locked
        self.s = lcd.settings({"enabled": True, "personality": False} | (s or {}))
        self.dir = lcd.Director(random.Random(rng), greet=False, ui=self.ui, flair_rng=random.Random(rng))
        self.now = 1000.0
        self.tick()

    def tick(self, seconds=0.0):
        self.now += seconds
        self.act.now = self.now
        self.frame, self.light, _ = self.dir.tick(self.d, self.s, self.now)
        assert len(self.frame.glyphs) <= 8
        self.ui.shown(self.now)
        return self

    def rest(self, seconds):
        for _ in range(round(seconds)):
            self.tick(1.0)
        return self

    def tap(self, *keys):
        for k in keys:
            self.now += 0.5
            self.dir.tap({"tap": k, "keys": 12, "t0": self.now - 0.15, "t1": self.now - 0.03}, self.now, self.d)
            self.tick()
        return self

    @property
    def text(self):
        return "\n".join(self.frame.rows)

    def pick(self, words):
        for _ in range(40):
            if words in next((r for r in self.frame.rows if r.startswith("▶")), ""):
                return self.tap(OK)
            self.tap(DOWN)
        raise AssertionError(f"no entry {words!r}: {self.text}")

    @property
    def top(self):
        return self.ui.stack[-1] if self.ui.stack else None


class Keys(unittest.TestCase):
    def test_menus(self):
        b = Bench().tap(MENU)
        self.assertIn("▶Trips", b.text)
        self.assertIn("▶Around me", b.tap(DOWN, DOWN).text)
        self.assertIn("▶Captain", b.tap(YES).text)                     # a leap of three
        self.assertIn("▶How to use", b.tap(YES, YES, YES).text)        # stops at the end
        self.assertIn("▶Trips", b.tap(NO, NO, NO, NO).text)
        self.assertEqual(b.tap(RIGHT).top["name"], "trips")
        self.assertEqual(b.tap(LEFT).top["name"], "main")
        self.assertEqual(b.tap(OK).top["name"], "trips")
        self.assertEqual(b.tap(BACK, BACK).ui.stack, [])
        self.assertEqual(b.tap(MENU, MENU).ui.stack, [])

    def test_pages_sideways_and_down(self):
        b = Bench()
        b.tap(RIGHT)
        first = b.top["name"]
        b.rest(4)                                                      # the hint goes
        names = [b.tap(RIGHT).top["name"] for _ in range(len(b.ui.able(b.d)))]
        self.assertEqual((sorted(names), names[-1]), (sorted(b.ui.able(b.d)), first))
        self.assertEqual(b.tap(LEFT).top["name"], names[-2])
        while b.top["name"] != "power":
            b.tap(RIGHT)
        n = len(b.ui.page_screens("power", b.d))
        self.assertGreater(n, len(pages.PAGES["power"][1](b.d)))       # the battery's details lie below
        b.tap(*[DOWN] * 12)
        self.assertEqual((b.top["name"], b.top["i"]), ("power", n - 1))      # ends there, no surprise page
        self.assertIn("BATTERY", b.text)
        b.tap(*[UP] * 12)
        self.assertEqual(b.top["i"], 0)
        self.assertEqual(b.tap(RIGHT).top["i"], 0)
        b.rest(40)
        self.assertEqual(b.ui.stack, [])

    def test_keep_and_picture(self):
        b = Bench().tap(RIGHT)
        while b.top["name"] != "power":
            b.tap(RIGHT)
        self.assertIn("This page stays", b.tap(NO).text)
        self.assertEqual(b.ui.held, "power")
        b.rest(60)
        self.assertEqual(b.dir.page, "power")
        b.tap(NO)
        self.assertIsNone(b.ui.held)
        b.rest(4).tap(RIGHT)
        while b.top["name"] != "power":
            b.tap(RIGHT)
        b.tap(YES)
        self.assertEqual((b.dir.scene_name, b.dir.by_hand), ("picture:power", True))
        seen = set()
        for _ in range(30):
            b.tick(0.2)
            seen.add(b.text)
        self.assertGreater(len(seen), 3)
        b.tap(OK)                                                      # only ends it
        self.assertIsNone(b.dir.scene)
        self.assertEqual(b.top["name"], "power")

    def test_every_picture(self):
        for kind in ("home", "voyage", "bare"):
            for page in pages.PAGES:
                for level in ("normal", "flair", "max"):
                    b = Bench(kind, s={"flair": level})
                    b.ui.stack = [{"kind": "page", "name": page, "i": 0}]
                    b.tick().tap(YES)
                    for _ in range(30):
                        b.tick(0.9)
                    self.assertIsNone(b.dir.scene if b.dir.by_hand else None)
                    self.assertFalse(b.dir.flair_fault)

    def test_finished_trips_sideways(self):
        b = Bench("voyage").tap(MENU).pick("Trips &").pick("Past trips")
        ids = [e[0] for e in b.ui.entries(b.top, b.d)]
        self.assertGreater(len(ids), 1)
        b.tap(OK)
        self.assertEqual(str(b.top["arg"]), ids[0])
        b.tap(RIGHT)
        self.assertEqual(str(b.top["arg"]), ids[1])
        self.assertEqual(b.tap(BACK).top["key"], ids[1])
        self.assertEqual(str(b.tap(OK, LEFT).top["arg"]), ids[0])

    def test_gallery_sideways(self):
        b = Bench().tap(MENU).pick("Talk").pick("Animations").pick("Sky")
        b.tap(OK).tick(0.3)
        first = b.dir.scene_name
        names = list(shows.SHOWS)
        b.tap(RIGHT)
        self.assertEqual(b.dir.scene_name, names[names.index(first) + 1])
        b.tick(0.3).tap(LEFT)
        self.assertEqual(b.dir.scene_name, first)
        b.tick(0.3).tap(OK)
        self.assertIsNone(b.dir.scene)

    def test_shortcuts(self):
        for key, name in ((TALK, "talk"), (DISPLAY, "display")):
            b = Bench().tap(key)
            self.assertEqual(b.top["name"], name)
            self.assertEqual(b.tap(key).ui.stack, [])
            b.tap(MENU, DOWN, OK, key)
            self.assertEqual([x["name"] for x in b.ui.stack], [name])
        b = Bench(panel={"key10": "weather", "key11": "none", "key12": "shows"}).tap(TALK)
        self.assertEqual((b.top["kind"], b.top["name"]), ("page", "weather"))
        b.tap(DISPLAY)
        self.assertEqual(b.top["name"], "weather")
        self.assertEqual(b.tap(LOCK).top["name"], "shows")
        self.assertIn("Not today", Bench(panel={"play": False}).tap(TALK).text)
        for what in touch.CHOICES:
            b = Bench(panel={"key10": what}).tap(TALK)
            self.assertEqual(bool(b.ui.stack), what != "none", what)
            self.assertEqual(b.ui.keys12(b.now)[9], touch.CHOICES[what].capitalize())

    def test_no_key_both_asks_and_confirms(self):
        """However a question was opened: pressing the same key again never answers it."""
        for opener in (OK, RIGHT):
            b = Bench("voyage").tap(MENU).pick("Trips &")
            while "▶End trip" not in b.text:
                b.tap(DOWN)
            b.tap(opener)
            self.assertIn("End this trip?", b.text)
            b.tap(opener, opener, opener)
            self.assertIn("End this trip?", b.text)
            self.assertEqual(b.act.log, [])
        b = Bench("voyage").tap(LOCK, LOCK, LOCK, LOCK)
        self.assertFalse(b.ui.lock.locked)
        for key in range(1, 13):                                       # only YES says yes
            b = Bench("voyage").tap(MENU).pick("Trips &").pick("End trip").tap(key)
            self.assertEqual(b.act.log, ["would end a trip"] if key == YES else [], key)
        for start in (("menu", "main"), ("menu", "trips"), ("page", "trip"), ("view", "help"), ("menu", "page:trip")):
            b = Bench("voyage")                                        # YES alone never opens a question
            b.ui.open(start)
            b.tick().tap(*[YES] * 12)
            self.assertNotIn("ask", [x["kind"] for x in b.ui.stack])
            self.assertEqual(b.act.log, [])

    def test_every_screen_fits(self):
        seen = set()
        for kind in ("home", "voyage", "emergency", "bare"):
            b = Bench(kind)
            b.dir.warn_again = 1e12
            todo, done = [(("menu", "main"),)], set()
            while todo:
                way = todo.pop()
                b.ui.close()
                b.ui.note = b.ui.held = None
                for what in way:
                    b.ui.open(what, b.now, b.d)
                top = b.top
                if top is None:
                    continue
                n = len(b.ui.page_screens(top["name"], b.d) or [1]) if top["kind"] == "page" else len(b.ui._screens(top, b.d)) if top["kind"] == "view" else 1
                for i in range(n):
                    if "i" in top:
                        top["i"] = i
                    for hint in (0, 9):
                        b.ui.touched, b.ui.hint_until = b.now, b.now + hint
                        b.tick(0.1)
                        self.assertTrue(all(len(r) == 20 for r in b.frame.rows), b.text)
                        self.assertEqual(len(b.ui.keys12(b.now)), 12)
                        seen.add(b.text)
                if top["kind"] == "menu" and len(way) < 5:
                    for e in b.ui.entries(top, b.d):
                        if e[3][0] in ("menu", "page", "view", "ask", "trip", "voyage", "medal") and e[3] not in done:
                            done.add(e[3])
                            todo.append(way + (e[3],))
        self.assertGreater(len(seen), 150)

    def test_random_walks(self):
        for n in range(60):
            rng = random.Random(n)
            b = Bench(rng.choice(("home", "voyage", "emergency", "bare")), s={"flair": rng.choice(("normal", "flair", "max")), "personality": True}, rng=n)
            for _ in range(60):
                asking = b.top and b.top["kind"] == "ask"
                before, key = len(b.act.log), rng.randint(1, 12)
                b.tap(key)
                if any(x.startswith("would") and "trip" in x for x in b.act.log[before:]):
                    self.assertTrue(asking and key == YES)
                b.tick(rng.random())
            self.assertFalse(b.dir.flair_fault)

    def test_private_trips_stay_private(self):
        b = Bench("voyage")
        b.d["trips_shown"] = False
        self.assertNotIn("TRAVEL RECORDS", "\n".join(r for s in b.ui.page_screens("navigation", b.d) for r in s))

    def test_five_buttons_do_not_get_the_new_things(self):
        b = Bench()
        b.ui.use(5)
        self.assertEqual(b.ui.page_screens("power", b.d), pages.PAGES["power"][1](b.d))
        self.assertEqual(len(b.ui.keys(b.now)), 5)
        b.dir.tap({"tap": 7, "t0": b.now, "t1": b.now + 0.1}, b.now + 0.2, b.d)      # no such button
        self.assertEqual(b.ui.stack, [])

    def test_preview(self):
        def ask(*keys, **kw):
            edges, t = [], 400
            for k in keys:
                edges += [[t, k, 1], [t + 120, k, 0]]
                t += 700
            return lcd.answer({"what": "panel", "pad": 12, "data": "home", "edges": edges, "until": t, "settings": {}} | kw)
        r = ask(MENU)
        self.assertEqual(r["steps"][0]["k"][:9], ["Back", "Up", "Close menu", "Back", "Open", "Open", "3 up", "Down", "3 down"])
        self.assertEqual(ask(LOCK, YES)["locked"], True)
        r = ask(OK, *[int(k) for k in touch.UNLOCK12.split()], locked=True)
        self.assertEqual((r["locked"], r["code"]), (False, ["BACK", "LOCK", "MENU", "TALK", "RIGHT", "LEFT"]))
        self.assertEqual(ask(OK, locked=True)["steps"][0]["k"], ["Tap"] + [""] * 11)
        self.assertEqual(r["touches"][-1][1], 4)


class Guard(unittest.TestCase):
    CODE = tuple(int(k) for k in touch.UNLOCK12.split())

    def test_shows_the_place_and_opens(self):
        b = Bench(locked=True).tap(OK)
        self.assertEqual(b.text.split("\n"), ["CONTROLS       █ . .", "LOCKED         . . .", "Tap BACK       . . .", "1 of 6         . . ."])
        for i, k in enumerate(self.CODE[:-1]):
            b.tap(k)
            self.assertIn(f"{i + 2} of 6", b.text)
        b.tap(self.CODE[-1])
        self.assertFalse(b.ui.lock.locked)
        self.assertIn("CONTROLS OPEN", b.text)
        b.tap(OK)                                                      # the next tap only clears the message
        self.assertEqual(b.ui.stack, [])

    def test_wrong_slow_refused(self):
        b = Bench(locked=True).tap(OK, *self.CODE[:3], UP)
        self.assertIn("1 of 6", b.text)
        b.tap(*self.CODE[:3]).rest(6)
        self.assertEqual(b.ui.lock.got, 0)
        b = Bench(locked=True).tap(OK, *self.CODE[:5])
        b.dir.tap({"refused": "overlap", "buttons": [1, 2], "keys": 12, "t0": b.now, "t1": b.now}, b.now, b.d)
        b.tap(self.CODE[5])
        self.assertTrue(b.ui.lock.locked)

    def test_which_sequences(self):
        self.assertTrue(touch.good_unlock12(touch.UNLOCK12))
        for bad in ("1 2 3 4 5", "1 12 1 12 1", "1 1 12 3 10", "5 1 12 3 10", "1 12 3", "", None, "1 12 3 10 6 13", "1  12 3 10 6", "1 12 3 10 6 4 "):
            self.assertFalse(touch.good_unlock12(bad), bad)
        for a in range(1, 13):
            self.assertFalse(touch.far(5, a) and a < 10)               # OK has neighbours everywhere but in the last row
            self.assertEqual(touch.far(a, 3), touch.far(3, a))

    def test_locked_keys_do_nothing_else(self):
        for k in range(1, 13):
            b = Bench("voyage", locked=True).tap(k).rest(15).tap(k)
            self.assertEqual((b.ui.stack, b.act.log, b.ui.lock.locked), ([], [], True))

    def test_odds(self):
        """Perfectly clean random taps, day and night, and an hour of water."""
        opened, rng = 0, random.Random(11)
        for _ in range(60):                                            # days
            lock, now = ui.Lock(), 0.0
            lock.locked = True
            lock.use(self.CODE, True)
            while now < 86400:
                now += rng.uniform(0.3, 3)
                if now < lock.deaf_until:
                    now = lock.deaf_until
                if lock.press(rng.randint(1, 12), now):
                    opened += 1
                    break
        self.assertLessEqual(opened, 1)                                # 8400 days in a longer run: once
        for seed in range(6):                                          # ten minutes each of drops and wiping over the lid
            d, rng = desk(seed=seed), random.Random(seed)
            lock = ui.Lock()
            lock.locked = True
            lock.use(self.CODE, True)
            end, told = d.clock() + 600, 0
            while d.clock() < end:
                d.lift()
                for _ in range(rng.choice((1, 1, 1, 2, 3))):
                    d.press(rng.randint(1, 12), counts=rng.uniform(5, 40), near=rng.uniform(0, 0.7))
                d.run(rng.uniform(0.03, 0.4)).lift().run(rng.uniform(0.02, 0.8))
                for e in d.got[told:]:
                    lock.press(e["tap"], e["t1"]) if "tap" in e else lock.refused(e["t1"])
                told = len(d.got)
            self.assertTrue(lock.locked)

    def test_settings(self):
        s = touch.settings({})
        self.assertEqual((s["unlock12"], s["thresholds"], s["key10"], s["key11"], s["key12"]), (touch.UNLOCK12, "", "talk", "display", "lock"))
        s = touch.settings({"unlock12": "1 2 3 4 5", "thresholds": "2", "key10": "reboot", "key12": 5})
        self.assertEqual((s["unlock12"], s["thresholds"], s["key10"], s["key12"]), (touch.UNLOCK12, "", "talk", "lock"))
        self.assertEqual(touch.thresholds(""), [8] * 12)
        self.assertEqual(touch.thresholds("9"), [9] * 12)
        self.assertEqual(touch.thresholds("3 4 5 6 7 8 9 10 11 12 13 60")[-1], 60)
        for bad in ("1", "61", "9 9", "9 9 9 9 9 9 9 9 9 9 9 99", "x", 9, None):
            self.assertIsNone(touch.thresholds(bad), bad)

    def test_hardware_file(self):
        with open(os.path.join(ROOT, "etc/piratebox/touch.conf")) as f:
            hw = touch.Hardware(f.read())
        self.assertEqual((hw.approved, hw.panel, hw.bus, hw.address, hw.electrodes, hw.device()), (False, "mpr121", 7, 0x5A, mpr121.ELECTRODES, "/dev/i2c-7"))
        self.assertEqual(touch.Hardware("bus=1").device(), "/dev/i2c-1")
        self.assertEqual(touch.Hardware("approved=yes\norder=normal").panel, "ttp223")    # an old file was about the modules
        self.assertEqual(touch.Hardware("panel=ttp223").device(), "/dev/gpiochip0")
        for bad in ("bus=2", "address=0x27", "address=x", "panel=mpr", "electrodes=1 2 3", "electrodes=0 0 1 2 3 4 5 6 7 8 9 10"):
            self.assertRaises(ValueError, touch.Hardware, bad)


class Service(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name

    def test_input_daemon(self):
        d, got = desk(settle=False), []
        settings = self.tmp + "/touch.json"
        with open(settings, "w") as f:
            json.dump({"enabled": True, "thresholds": "12"}, f)
        plan = [(6.0, lambda: d.press(9)), (6.15, d.lift), (9.0, None)]

        def stop():
            while plan and d.clock() >= plan[0][0]:
                act = plan.pop(0)[1]
                if act:
                    act()
            return not plan
        report = touch.Report(self.tmp + "/state.json", keys=12)
        touch.daemon(stop, d.pad, d.clock, lambda e: got.append(e) or "LCD", report, settings, touch.Hardware(""))
        self.assertEqual([(e["tap"], e["keys"]) for e in got], [(9, 12)])
        s = touch.read_json(self.tmp + "/state.json")
        self.assertEqual((s["taps"][8], s["panel"], s["bus"], s["pad"]["working"], s["pad"]["touch"]), (1, "mpr121", 7, True, [12] * 12))
        self.assertGreater(s["last"][-1]["peak"], 15)
        self.assertEqual(json.loads(json.dumps(got[0]))["tap"], 9)

    def test_lcd_missing_the_oled_gets_its_five(self):
        sent = []
        s = touch.Sender("/nowhere", "/oled", self.tmp + "/lock.json")
        with mock.patch.object(s, "_send", lambda path, m: path == "/oled" and (sent.append(m) or True)):
            for k in range(1, 13):
                s({"tap": k, "keys": 12, "t0": 1, "t1": 2})
        self.assertEqual([m["nav"] for m in sent], [4, 1, 5, 1, 2, 3, 3])
        s.sock.close()

    def test_locked_on_the_oled(self):
        import piratebox_oled_panel
        b = Bench(locked=True, s={"stealth": True})
        b.tap(OK, BACK)
        shown = b.act.oled()
        self.assertEqual(shown["locked"], ("↩L≡♥▶◀", 1))
        self.assertEqual(len(piratebox_oled_panel.picture(shown)), 2048)

    def test_panel_is_known_from_the_first_tap(self):
        b = Bench()
        b.ui.use(5)
        b.tap(MENU)
        self.assertEqual((b.ui.pad, b.ui.lock.map), (12, True))
        self.assertIn("▶Trips", b.text)

    def test_picture_gets_its_history_also_in_normal(self):
        from piratebox_lcd_panel import SimPanel
        panel, t = SimPanel(), [100.0]
        d = {k: v for k, v in lcd.demo("home", NOW).items()}
        with mock.patch.object(touch, "SETTINGS", self.tmp + "/t"), mock.patch.object(lcd, "SETTINGS", self.tmp + "/l"), mock.patch.object(lcd, "LOCK_ASKED", "/nowhere"), mock.patch.object(lcd, "ASKED", "/nowhere"):
            for p, v in (("/t", {"enabled": True}), ("/l", {"enabled": True, "personality": False})):
                with open(self.tmp + p, "w") as f:
                    json.dump(v, f)
            dm = lcd.Daemon(lcd.Hardware("approved=yes"), lambda: panel, lambda: t[0], lambda motion: dict(d), lambda s: None, panel.sleep, self.tmp + "/s.json",
                            lcd.PanelActions(send=lambda *_: True), self.tmp + "/lock.json", pad=12, guard=lcd.power.Guard())
            dm.step()
            for k in (RIGHT, YES):
                t[0] += 0.5
                dm.taps = [{"tap": k, "keys": 12, "t0": t[0] - 0.2, "t1": t[0] - 0.05}]
                dm.step()
            self.assertIn("trace", dm.d)
            self.assertTrue(dm.director.scene_name.startswith("picture:") or dm.ui.note)

    def test_unit_and_files(self):
        with open(os.path.join(ROOT, "etc/systemd/system/piratebox-touch.service")) as f:
            unit = f.read()
        allowed = re.findall(r"(?m)^DeviceAllow=(\S+)", unit)
        self.assertEqual(sorted(allowed), ["/dev/gpiochip0", "/dev/i2c-7"])        # bus 1 only by a deliberate step
        with open(os.path.join(ROOT, "piratebox_mpr121.py")) as f:
            code = re.sub(r'(?s)""".*?"""|#[^\n]*', "", f.read())
        self.assertIsNone(re.search(r"subprocess|os\.system|sudo|systemctl|poweroff|exec\(|eval\(|open\((?!_)", code.replace("self.open(", "").replace("def open(", "")))


if __name__ == "__main__":
    unittest.main()

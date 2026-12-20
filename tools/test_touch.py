#!/usr/bin/env python3
"""The touch panel without one (docs/TOUCH-PANEL.md): the filter, the lock, every
menu, warnings, the LCD service, the OLED's answers, trips and the preview.
Opens no GPIO pin and no I2C bus; all data invented.

  python3 tools/test_touch.py [Sieve|Lock|Menus|Warnings|Service|Oled|Trips|Preview]
"""
import json
import os
import random
import re
import socket
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, ROOT)
import piratebox_lcd as lcd  # noqa: E402
import piratebox_lcd_pages as pages  # noqa: E402
import piratebox_lcd_panel as glass  # noqa: E402
import piratebox_lcd_ui as ui  # noqa: E402
import piratebox_touch as touch  # noqa: E402

NOW = time.mktime((2026, 12, 18, 17, 16, 42, 0, 0, -1))
ON = {"enabled": True}


# --- The filter ---------------------------------------------------------------------

class Wire:
    """Plays level changes into the filter, with the clock running in between."""

    def __init__(self, opts=None, settle=True):
        self.f, self.t, self.got = touch.Filter(0.0, touch.settings(opts)), 0.0, []
        if settle:
            self.run(4.0)

    def run(self, seconds, step=0.01):
        end = self.t + seconds
        while self.t < end - 1e-9:
            self.t = min(end, self.t + step)
            self.got += self.f.tick(self.t)
        return self

    def set(self, b, level):
        self.got += self.f.edge(b - 1, level, self.t)
        return self

    def tap(self, b, held=0.12, after=0.3):
        return self.set(b, 1).run(held).set(b, 0).run(after)

    def taps(self):
        return [e["tap"] for e in self.got if "tap" in e]

    def refused(self):
        return [e["refused"] for e in self.got if "refused" in e]


class Sieve(unittest.TestCase):
    def test_clean_taps_count_on_release(self):
        w = Wire()
        w.set(3, 1).run(0.2)
        self.assertEqual(w.got, [])                                 # not while the finger is there
        w.set(3, 0).run(0.1)
        self.assertEqual(w.taps(), [3])
        self.assertAlmostEqual(w.got[0]["t1"] - w.got[0]["t0"], 0.2, 2)
        w.run(0.1)
        for b in (1, 2, 4, 5, 5, 1):
            w.tap(b)
        self.assertEqual((w.taps(), w.refused()), ([3, 1, 2, 4, 5, 5, 1], []))

    def test_two_buttons_are_never_a_tap(self):
        for first, second, order in ((2, 3, (2, 3)), (2, 3, (3, 2)), (1, 5, (1, 5))):
            w = Wire().set(first, 1).run(0.1).set(second, 1).run(0.1)
            w.set(order[0], 0).run(0.2).set(order[1], 0).run(0.2)
            self.assertEqual((w.taps(), w.refused()), ([], ["overlap"]))
        w = Wire().set(1, 1).run(0.05)                              # a swipe over the whole strip
        for b in (2, 3, 4, 5):
            w.set(b, 1).run(0.03).set(b - 1, 0).run(0.05)
        w.set(5, 0).run(0.3)
        self.assertEqual((w.taps(), w.refused()), ([], ["overlap"]))

    def test_too_short_too_long_too_soon(self):
        w = Wire().tap(1, held=0.005)
        self.assertEqual(w.got, [])                                 # below the debounce: nothing at all
        w.tap(1, held=0.03).run(1).tap(1, held=2.0)
        self.assertEqual((w.taps(), w.refused()), ([], ["too short", "too long"]))
        w = Wire().tap(1, after=0.05).tap(1)
        self.assertEqual((w.taps(), w.refused()), ([1], ["too soon"]))
        for b in (2, 3, 4):                                         # and going on at that pace works again
            w.tap(b, after=0.2)
        self.assertEqual(w.taps(), [1, 2, 3, 4])

    def test_bounce_is_one_tap(self):
        w = Wire()
        for held in (0.004, 0.006, 0.2, 0.005, 0.004):
            w.set(2, 1).run(held, 0.001).set(2, 0).run(0.004, 0.001)
        w.run(0.3)
        self.assertEqual((w.taps(), w.refused()), ([2], []))

    def test_start_ignores_what_is_already_touched(self):
        w = Wire(settle=False).set(4, 1).run(5).set(4, 0).run(0.5)
        self.assertEqual(w.got, [])
        self.assertEqual(w.f.out[3], "starting")
        w.run(1).tap(4)
        self.assertEqual(w.taps(), [4])
        w = Wire(settle=False).run(1).tap(2).run(3).tap(2)          # the modules are still calibrating
        self.assertEqual(w.taps(), [2])

    def test_stuck_button_is_out_until_it_rests(self):
        w = Wire().set(1, 1).run(10)
        self.assertEqual((w.f.out[0], w.taps(), w.refused()), ("stuck", [], ["stuck"]))
        w.tap(3).tap(5)
        self.assertEqual(w.taps(), [3, 5])                          # the others go on working
        w.set(1, 0).run(0.3).set(1, 1).run(0.1).set(1, 0).run(0.5)  # flickers: still out
        self.assertEqual((w.f.out[0], w.taps()), ("stuck", [3, 5]))
        w.run(1).tap(1)
        self.assertEqual(w.taps(), [3, 5, 1])

    def test_noise_takes_the_line_out(self):
        w = Wire()
        for _ in range(40):
            w.set(2, 1).run(0.02).set(2, 0).run(0.02)
        self.assertEqual((w.f.out[1], w.taps()), ("noisy", []))
        w.run(3).tap(2)
        self.assertEqual(w.taps(), [2])

    def test_two_lines_out_means_wet(self):
        w = Wire().set(1, 1).run(0.1).set(2, 1).run(10).tap(4)
        self.assertEqual((w.taps(), w.refused()[-1]), ([], "panel wet or covered"))

    def test_many_refusals_make_it_pause(self):
        w = Wire()
        for _ in range(6):
            w.set(2, 1).run(0.05).set(3, 1).run(0.05).set(2, 0).set(3, 0).run(0.5)
        w.tap(4)
        self.assertEqual((w.taps(), w.refused()[-1]), ([], "paused"))
        w.run(6).tap(4)
        self.assertEqual(w.taps(), [4])

    def test_random_noise_seldom_looks_like_a_tap_and_never_like_the_unlock(self):
        rng = random.Random(5)
        opened = 0
        for _ in range(6):
            w, lock = Wire(), ui.Lock()
            lock.locked = True
            level = [0] * 5
            for _ in range(2500):                                   # about ten minutes of rain each
                b = rng.randrange(5)
                level[b] ^= 1
                before = len(w.got)
                w.set(b + 1, level[b]).run(rng.choice((0.005, 0.02, 0.1, 0.4, 0.8)), 0.02)
                for e in w.got[before:]:
                    if "tap" in e:
                        opened += lock.press(e["tap"], e["t1"])
                    else:
                        lock.refused(e["t1"])
            self.assertTrue(lock.locked)
        self.assertEqual(opened, 0)

    def test_settings(self):
        s = touch.settings({"enabled": 1, "min_ms": 5, "max_ms": "900", "timeout": True, "unlock": "12345", "trips": False})
        self.assertEqual(s, touch.settings(None) | {"trips": False})
        self.assertFalse(s["enabled"])
        for good in ("514253", "1313135"[:4] + "5", "15241", "53142531"):
            self.assertTrue(touch.good_unlock(good), good)
        for bad in ("", "135", "1313", "11351", "12513", "135135135", "16135", None, 514253, "51425\n"):
            self.assertFalse(touch.good_unlock(bad), bad)

    def test_hardware_file(self):
        with open(os.path.join(ROOT, "etc/piratebox/touch.conf")) as f:
            hw = touch.Hardware(f.read())
        self.assertEqual((hw.approved, hw.pins), (False, (13, 19, 26, 16, 20)))
        self.assertEqual(touch.Hardware("approved=yes\norder=reversed").pins, (20, 16, 26, 19, 13))
        for bad in ("pins=25", "approved=ja", "order=up", "hello"):
            with self.assertRaises(ValueError):
                touch.Hardware(bad)


# --- The lock -------------------------------------------------------------------------

class Lock(unittest.TestCase):
    def locked(self, **kw):
        k = ui.Lock(**kw)
        k.locked = True
        return k

    def enter(self, k, code, t=100.0, gap=0.5):
        out = []
        for b in code:
            out.append(k.press(int(b), t))
            t += gap
        return out, t

    def test_first_touch_explains_then_the_sequence_opens(self):
        k = self.locked()
        self.assertFalse(k.press(5, 100))                          # even if it is the right first button
        self.assertEqual((k.got, k.rows()[2].strip()), (0, "5 1 4 2 5 3"))
        out, _ = self.enter(k, "514253", 101)
        self.assertEqual(out, [False] * 5 + [True])
        self.assertFalse(k.locked)

    def test_wrong_slow_or_refused_starts_again(self):
        for spoil in ("wrong", "slow", "refused"):
            k = self.locked()
            k.press(1, 100)
            self.enter(k, "51425", 101)
            self.assertEqual(k.got, 5)
            if spoil == "wrong":
                k.press(4, 103.8)
            elif spoil == "slow":
                k.tick(109)
            else:
                k.refused(103.8)
            self.assertEqual(k.got, 0, spoil)
            k.press(3, 109.1)
            self.assertTrue(k.locked, spoil)

    def test_goes_deaf_after_many_tries(self):
        k, t = self.locked(), 100.0
        for _ in range(6):
            k.press(2, t)
            t += 1
        self.assertEqual(k.deaf_until, t - 1 + 60)
        self.assertLess(k.help_until, t)                            # and the display rests too
        self.enter(k, "1514253", t)
        self.assertTrue(k.locked)
        self.enter(k, "1514253", t + 70)
        self.assertFalse(k.locked)

    def test_survives_restart_and_damage(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = tmp + "/lock.json"
            ui.Lock(p).set(True, "panel")
            self.assertTrue(ui.Lock(p).locked)
            ui.Lock(p).set(False, "panel")
            self.assertFalse(ui.Lock(p).locked)
            with open(p, "w") as f:
                f.write('{"lock')
            self.assertTrue(ui.Lock(p).locked)                      # in doubt locked; the admin page opens it
            os.unlink(p)
            self.assertFalse(ui.Lock(p).locked)

    def test_admin_page_request_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = tmp + "/lock.json"
            k = ui.Lock(p)
            ask = {"id": "a", "at": time.time(), "locked": True}
            self.assertTrue(k.ask(ask))
            self.assertTrue(k.locked)
            self.enter(k, "1514253")
            self.assertFalse(k.ask(ask))
            self.assertFalse(k.locked)                              # the old request does not lock it again
            self.assertFalse(ui.Lock(p).ask(ask))                   # nor after a restart
            self.assertTrue(k.ask(ask | {"id": "b"}))
            for odd in (None, {}, {"id": 4, "locked": True}, {"id": "c", "locked": "yes"}):
                self.assertFalse(k.ask(odd))
            self.assertFalse(ui.Lock(tmp + "/new").ask({"id": "z", "at": 5, "locked": True}))

    def test_odds(self):
        """The worst case: clean single taps on random buttons, without a pause, day and
        night. Each series opens the lock with a chance of 1 in 15,625 and is followed by
        ever longer deafness; 3 of 120 such days opened it. Real rain
        gives overlaps, which spoil a series (see Sieve)."""
        opened, heard = 0, 0
        for seed in range(30):
            rng, k, t = random.Random(seed), self.locked(), 0.0
            while t < 86400 and k.locked:
                t = max(t, k.deaf_until) + rng.choice((0.4, 1, 2, 4))
                heard += 1
                opened += k.press(rng.randint(1, 5), t)
        self.assertGreater(heard, 20_000)
        self.assertLessEqual(opened, 4)


# --- Menus ------------------------------------------------------------------------------

class Bench:
    """The real Director and Interface with example data and pretended actions."""

    def __init__(self, kind="home", panel=None, s=None, rng=3, locked=False):
        self.d = lcd.demo(kind, NOW)
        self.act = lcd.Pretend(self.d, False)
        self.ui = ui.Interface(self.act, ui.Lock(), random.Random(rng))
        self.ui.configure(touch.settings(ON | (panel or {})))
        self.ui.lock.locked = locked
        self.s = lcd.settings({"enabled": True, "personality": False} | (s or {}))
        self.dir = lcd.Director(random.Random(rng), greet=False, ui=self.ui)
        self.now, self.light, self.frame = 1000.0, None, None
        self.tick()

    def tick(self, seconds=0.0):
        self.now += seconds
        self.act.now = self.now
        self.frame, self.light, wait = self.dir.tick(self.d, self.s, self.now)
        assert 0 < wait <= 1, wait
        self.ui.shown(self.now)
        return self

    def rest(self, seconds):
        for _ in range(round(seconds)):
            self.tick(1.0)
        return self

    def tap(self, *buttons):
        for b in buttons:
            self.now += 0.5
            self.dir.tap({"tap": b, "t0": self.now - 0.15, "t1": self.now - 0.03}, self.now, self.d)
            self.tick()
        return self

    @property
    def text(self):
        return "\n".join(self.frame.rows)

    def pick(self, words):
        """Moves down to an entry and selects it."""
        for _ in range(40):
            row = next((r for r in self.frame.rows if r.startswith("▶")), "")
            if words in row:
                return self.tap(2)
            self.tap(3)
        raise AssertionError(f"no entry {words!r}: {self.text}")


class Menus(unittest.TestCase):
    def test_default_buttons(self):
        b = Bench().tap(5)
        self.assertIn("MENU            1/10", b.text)
        self.assertIn("▶Trips & voyages", b.text)
        self.assertIn("▶Power", b.tap(3).text)
        self.assertIn("▶Trips", b.tap(1).text)
        self.assertIn("▶How to use this", b.tap(1).text)            # wraps
        self.assertIn("▶Charge", b.tap(3, 3, 2).text)
        self.assertIn("▶Power", b.tap(4).text)                      # back to where it was
        b.tap(4)
        self.assertEqual(b.ui.stack, [])
        self.assertEqual(b.tap(5, 5).ui.stack, [])                  # 5 again closes the menu
        self.assertEqual(b.tap(5, 2, 2).ui.stack[-1]["kind"], "ask")
        self.assertEqual(b.tap(5).ui.stack[-1]["name"], "main")

    def test_every_reachable_screen_fits_and_has_a_way_out(self):
        """Walks the whole tree, in every example and unit."""
        seen = set()
        for kind in ("home", "voyage", "emergency", "bare"):
            for travel in ("metric", "nautical"):
                todo = [(("menu", "main"),)]
                done = set()
                while todo:
                    way = todo.pop()
                    b = Bench(kind)
                    b.d["travel"] = travel
                    b.dir.warn_again = 1e12                        # warnings have their own tests
                    for what in way:
                        b.ui.open(what, b.now, b.d)
                    b.ui.touched = b.now
                    b.tick()
                    top = b.ui.stack[-1] if b.ui.stack else None
                    self.look(b, way)
                    if top is None:
                        continue
                    for _ in range(60):                            # every position, every screen
                        before = b.text
                        b.tap(3) if top["kind"] != "ask" else None
                        self.look(b, way)
                        if b.text == before:
                            break
                        if top["kind"] == "page" and b.ui.stack[-1]["name"] == way[-1][1]:
                            break
                    self.assertEqual(len(b.ui.stack), len(way), way)
                    b.tap(4)
                    self.assertEqual(len(b.ui.stack), len(way) - 1, way)
                    b.tap(5)
                    self.assertTrue(not b.ui.stack or b.ui.stack[-1]["name"] == "main", way)
                    if top["kind"] != "menu" or len(way) > 4:
                        continue
                    for e in b.ui.entries(top, b.d):
                        self.assertRegex(e[3][0], "^(menu|page|view|trip|voyage|medal|ask|do|say|hold|back)$")
                        seen.add(e[3])
                        if e[3][0] not in ("do", "hold", "back", "say") and e[3] not in done:
                            done.add(e[3])
                            todo.append((*way, e[3]))
        self.assertTrue({("ask", "start"), ("ask", "end"), ("ask", "pause"), ("ask", "lock"), ("view", "records"), ("page", "weather")} <= seen)

    def look(self, b, way):
        f = b.frame
        self.assertEqual((len(f.rows), {len(r) for r in f.rows}), (4, {20}), way)
        self.assertLessEqual(len(f.glyphs), 8, way)
        for r in f.rows:
            if not r.startswith(("▶", " ")):
                continue
            self.assertNotIn("..", r if way[-1][0] == "menu" and way[-1][1] not in ("medals",) else "", (way, b.text))

    def test_every_do_works_everywhere(self):
        names = [n[3:] for n in dir(ui.Interface) if n.startswith("do_")]
        self.assertEqual(sorted(names), ["coin", "dark", "flair", "heart", "hello", "how", "oled", "oledflair", "oledplay", "pace", "parrot", "quip", "release", "show", "silly", "who"])
        for kind in ("home", "voyage", "emergency", "bare"):
            for n in names:
                b = Bench(kind)
                b.ui.open(("do", n), b.now, b.d)
                b.ui.touched = b.now
                for _ in range(40):
                    b.tick(0.5)
                    self.assertLessEqual(len(b.frame.glyphs), 8)

    def test_no_dangerous_word_in_the_code(self):
        """The interface can ask for four trip commands and Silly Mode. Nothing else exists."""
        for name in ("piratebox_lcd_ui.py", "piratebox_touch.py", "piratebox_oled_panel.py"):
            with open(os.path.join(ROOT, name)) as f:
                code = re.sub(r'(?s)""".*?"""|#[^\n]*', "", f.read())
            self.assertIsNone(re.search(r"subprocess|os\.system|popen|sudo|systemctl|poweroff|reboot|exec\(|eval\(", code, re.I), name)
        with open(os.path.join(ROOT, "piratebox_lcd_ui.py")) as f:
            self.assertNotRegex(f.read(), r'"(reset|clear)"')
        a = lcd.PanelActions(send=lambda *_: True)
        for bad in ("reset", "clear", "reboot", "", None):
            self.assertIsNone(a.trip(bad))

    def test_trip_from_start_to_end(self):
        b = Bench()
        b.tap(5, 2).pick("Start a trip")
        self.assertEqual(b.text.split("\n")[3], "1:YES  2:NO   4:BACK")
        self.assertEqual(b.act.log, [])
        b.tap(1)
        self.assertIn("Trip started.", b.text)
        b.tap(5)                                                    # only clears the message
        self.assertIn("TRIP", b.text)
        for entry, said in (("Pause trip", "Trip paused."), ("Resume trip", "Trip resumed."), ("End trip", "Trip ended")):
            b.tap(2).pick(entry).tap(1)
            self.assertIn(said, b.text)
            b.rest(4)
            if entry != "End trip":
                self.assertEqual(b.ui.stack[-1]["name"], "trip")
        self.assertEqual(b.act.log, ["would start a trip", "would pause a trip", "would resume a trip", "would end a trip"])

    def test_questions_need_the_right_button(self):
        for b_no in (2, 3, 4, 5):
            b = Bench("voyage").tap(5).pick("Trips &").pick("End trip").tap(b_no)
            self.assertEqual(b.act.log, [])
        b = Bench("voyage").tap(5).pick("Trips &").pick("End trip")
        for _ in range(3):
            b.tap(3)
        self.assertEqual((b.ui.stack[-1]["name"], b.act.log), ("end", []))
        b.rest(35)
        self.assertEqual((b.ui.stack, b.act.log), ([], []))         # nobody answered: gone

    def test_a_double_tap_never_confirms(self):
        for start in range(1, 6):
            b = Bench("voyage").tap(5).pick("Trips &").pick("End trip")
            b.tap(2)
            self.assertEqual(b.act.log, [])

    def test_tap_begun_on_an_earlier_screen_is_dropped(self):
        b = Bench("voyage").tap(5).pick("Trips &").pick("End trip")
        b.tap(4).pick("End trip")
        t = b.now
        b.dir.tap({"tap": 1, "t0": t - 0.2, "t1": t + 0.05}, t + 0.1, b.d)      # finger came down before the question appeared
        self.assertEqual(b.act.log, [])
        self.assertEqual(b.ui.stack[-1]["name"], "end")
        # the same before the display was written at all
        b.ui.stack.append({"kind": "menu", "name": "power", "at": 0, "key": None})
        b.dir.tick(b.d, b.s, b.now + 0.1)                           # drawn, not yet shown
        b.dir.tap({"tap": 2, "t0": b.now + 0.15, "t1": b.now + 0.2}, b.now + 0.25, b.d)
        self.assertEqual(b.ui.stack[-1]["name"], "power")
        b.dir.tap({"tap": 5, "t0": b.now - 60, "t1": b.now - 59}, b.now, b.d)   # held up for a minute
        self.assertEqual(b.ui.stack[-1]["name"], "power")

    def test_select_takes_what_was_drawn(self):
        b = Bench("voyage").tap(5).pick("Trips &")
        while "▶Pause trip" not in b.text:
            b.tap(3)
        b.d["trips"].pop("trip")                                    # the trip ended on the admin page meanwhile
        b.tap(2)
        self.assertEqual((b.ui.stack[-1]["name"], b.act.log), ("trips", []))
        self.assertNotIn("Pause", b.text)

    def test_pages_turn_by_hand_and_then_by_themselves(self):
        b = Bench()
        first = b.dir.page
        b.tap(3)
        self.assertEqual((b.ui.stack[-1]["kind"], b.frame.rows[3]), ("page", "▲▼page 2:more 5:menu"))
        self.assertNotEqual(b.ui.stack[-1]["name"], first)
        shown = b.ui.stack[-1]["name"]
        b.rest(20)
        self.assertEqual(b.ui.stack[-1]["name"], shown)             # stays while someone reads
        b.rest(15)
        self.assertEqual(b.ui.stack, [])
        seen = {b.rest(8).dir.page for _ in range(8)}
        self.assertGreater(len(seen), 3)
        ring = [b.tap(3).ui.stack[-1]["name"] for _ in range(40)]
        self.assertEqual(set(ring), set(b.ui.able(b.d)))
        back = [b.tap(1).ui.stack[-1]["name"] for _ in range(40)]
        self.assertEqual(set(back), set(ring))

    def test_hold_a_page(self):
        b = Bench().tap(2).pick("Keep on screen")
        page = b.ui.held
        b.rest(5)
        self.assertEqual({b.rest(9).dir.page for _ in range(6)}, {page})
        b.tap(4)
        self.assertIsNone(b.ui.held)
        b = Bench().tap(5).pick("Display").pick("Page time")
        self.assertEqual(b.ui.seconds, 5)

    def test_lock_from_the_menu(self):
        b = Bench().tap(5, 1, 1, 2)
        self.assertIn("Lock the buttons?", b.text)
        b.tap(1)
        self.assertTrue(b.ui.lock.locked)
        pages_seen = {b.rest(8).dir.page for _ in range(8)}
        self.assertGreater(len(pages_seen), 3)                      # pages go on turning
        b.tap(2)
        self.assertIn("Tap in this order:", b.text)
        b.tap(5, 1, 4, 2, 5)
        self.assertEqual(b.frame.rows[3].strip(), "█ █ █ █ █ ▲")
        b.tap(3)
        self.assertIn("CONTROLS OPEN", b.text)
        self.assertEqual(b.ui.stack, [])                            # the last tap did nothing else
        b.rest(4)
        self.assertIsNotNone(b.dir.page)

    def test_locked_buttons_do_nothing(self):
        rng = random.Random(8)
        b = Bench("voyage", locked=True, s={"personality": True})
        for _ in range(400):
            b.tap(rng.choice((1, 2, 3)))                            # without 4 and 5 it cannot open
            self.assertEqual((b.ui.stack, b.ui.held, b.ui.seconds, b.ui.dark, b.act.log), ([], None, None, False, []))
        self.assertFalse(b.act.is_silly)

    def test_locks_itself(self):
        b = Bench(panel={"lock_after": 2})
        b.tap(5).rest(100)
        self.assertFalse(b.ui.lock.locked)
        b.rest(30)
        self.assertTrue(b.ui.lock.locked)
        self.assertFalse(Bench(panel={"lock_after": 0}).rest(400).ui.lock.locked)

    def test_random_walks_never_break_or_confirm_by_chance(self):
        for seed in range(6):
            rng = random.Random(seed)
            b = Bench(rng.choice(("home", "voyage", "bare")), s={"personality": True}, rng=seed)
            for _ in range(500):
                b.tap(rng.randint(1, 5))
                self.assertLessEqual(len(b.frame.glyphs), 8)
                if rng.random() < 0.1:
                    b.rest(rng.choice((1, 5, 40)))
            for line in b.act.log:
                self.assertRegex(line, r"^would (start|pause|resume|end) a trip$|^would switch Silly Mode (on|off)$|^would show the status on the OLED$")

    def test_switched_off_means_the_lcd_as_before(self):
        b = Bench(panel={"enabled": False})
        plain = lcd.Director(random.Random(3), greet=False)
        plain.tick(b.d, b.s, b.now)
        for i in range(200):
            b.tap(1 + i % 5)
            self.assertEqual(b.frame.rows, plain.tick(b.d, b.s, b.now)[0].rows)
            b.tick(0.5)
            self.assertEqual(b.frame.rows, plain.tick(b.d, b.s, b.now)[0].rows)

    def test_options(self):
        self.assertNotIn("Talk", str(ui.menu_main(lcd.demo("home", NOW), Bench(panel={"play": False}).ui)))
        for limit in ({"trips": False}, None):
            b = Bench("voyage", panel=limit)
            if limit is None:
                b.d["trip_panel"] = False                           # the supervisor is an older one
            items = str(ui.menu_trips(b.d, b.ui))
            self.assertNotIn("ask", items)
            self.assertIn("admin page", items)
        b.d["trips_shown"] = False
        self.assertNotIn("Past", str(ui.menu_trips(b.d, b.ui)))

    def test_no_answer_from_the_voyage_computer(self):
        b = Bench()
        b.act.trip = lambda action: "feed"
        b.tap(5, 2).pick("Start a trip").tap(1)
        self.assertIn("One moment", b.text)
        b.tap(1, 2, 3)                                              # nothing meanwhile
        b.rest(9)
        self.assertIn("No answer yet.", b.text)
        b.act.trip = lambda action: None
        b = Bench()
        b.act.trip = lambda action: None
        b.tap(5, 2).pick("Start a trip").tap(1)
        self.assertIn("did not work", b.text)

    def test_heart_asks_the_oled_to_smile(self):
        b = Bench().tap(5).pick("Talk").pick("Show your heart")
        self.assertEqual(b.act.oled(), {"face": ("heart", "")})
        self.assertEqual(len(b.frame.glyphs) > 0 and b.dir.scene_name, "heart")
        b.tap(3)                                                    # ends it, and does only that
        self.assertEqual((b.dir.scene, b.ui.stack[-1]["name"]), (None, "talk"))
        self.assertIn("▶Show your heart", b.text)


# --- Warnings and light -------------------------------------------------------------------

def bad_power(d, level):
    d["status"]["ups"]["alert"]["level"] = level
    if level == "critical":
        d["status"]["ups"]["estimated"]["percent"] = 3


class Warnings(unittest.TestCase):
    def test_critical_takes_the_screen_and_the_question(self):
        b = Bench("voyage").tap(5).pick("Trips &").pick("End trip")
        bad_power(b.d, "critical")
        b.tick(0.5)
        level, rows = pages.urgent(b.d)
        self.assertEqual(level, "critical")
        want = glass.lines(*rows).rows
        for n in (1, 2, 3, 4, 5, 1, 1):
            b.tap(n)
            self.assertEqual(b.frame.rows, want)                   # no button gets it away
        self.assertEqual(b.act.log, [])
        bad_power(b.d, "normal")
        b.tick(1)
        self.assertNotIn("End this trip?", b.text)
        self.assertEqual(b.act.log, [])

    def warned(self, b):
        b.d["status"]["services"]["nginx"] = False
        b.tick(0.5)
        level, rows = pages.urgent(b.d)
        self.assertEqual(level, "warning")
        return glass.lines(*rows).rows

    def test_warning_comes_over_the_menu_again_and_again(self):
        b = Bench().tap(5)
        want = self.warned(b)
        self.assertEqual(b.frame.rows, want)
        b.tap(3, 3)
        self.assertEqual(b.frame.rows, want)                       # not to be tapped away
        times = 0
        for _ in range(120):
            b.tick(1)
            if b.frame.rows == want:
                times += 1
            else:
                b.ui.touched = b.now
        self.assertGreaterEqual(times, 15)
        self.assertLess(times, 70)                                 # and the menu stays usable
        self.assertEqual(b.ui.stack[-1]["name"], "main")

    def test_warning_ends_an_animation(self):
        b = Bench().tap(5).pick("Talk").pick("Show your heart")
        want = self.warned(b)
        self.assertEqual((b.frame.rows, b.dir.scene), (want, None))

    def test_warnings_reach_a_locked_panel(self):
        b = Bench(locked=True).tap(2)
        want = self.warned(b)
        self.assertEqual(b.frame.rows, want)

    def test_emergency_mode_shows_first(self):
        b = Bench().tap(5, 3, 2)
        b.d["mode"] = "emergency"
        b.tick(0.5)
        self.assertEqual((b.ui.stack, b.dir.page), ([], "emergency"))
        b.tap(5)
        self.assertEqual(b.ui.stack[-1]["name"], "main")           # the menus still help
        b.ui.do_hello(b.now, b.d)
        b.tick(0.1)
        self.assertIn("Not just now.", b.text)
        self.assertIsNone(b.dir.scene)

    def test_dark_for_protection_stays_dark(self):
        for change in ("low", "5v", "stealth", "off"):
            b = Bench()
            if change == "low":
                bad_power(b.d, "low")
            elif change == "5v":
                b.s = b.s | {"uv_mode": "strict"}
                b.d["status"]["power"]["undervoltage_now"] = True
            else:
                b.s = b.s | ({"stealth": True} if change == "stealth" else {"backlight": "off"})
            b.tick(0.5)
            self.assertFalse(b.light, change)
            for n in (5, 3, 2, 1):
                b.tap(n)
                self.assertEqual((b.light, b.ui.stack), (False, []), change)
            self.assertIn("the LCD is dark", b.act.log[0])
            b.ui.lock.locked = True
            b.tap(2, 5, 1, 4, 2, 5, 3)
            self.assertEqual((b.ui.lock.locked, b.light), (False, False), change)   # opens, still dark

    def test_night_light_for_whoever_touches(self):
        b = Bench(s={"night": True, "night_from": "17:00", "night_to": "18:00"})
        self.assertFalse(b.light)
        b.tap(5)
        self.assertEqual((b.light, b.ui.stack), (True, []))        # the first touch is for the light only
        b.tap(5)
        self.assertEqual(b.ui.stack[-1]["name"], "main")
        b.rest(32)
        self.assertFalse(b.light)
        b.ui.configure(touch.settings(ON | {"night_wake": False}))
        b.tap(5, 5)
        self.assertEqual((b.light, b.ui.stack), (False, []))

    def test_light_off_at_the_panel(self):
        b = Bench().tap(5).pick("Display").pick("Light off")
        self.assertFalse(b.light)
        b.rest(20)
        self.assertFalse(b.light)
        b.tap(2)
        self.assertEqual((b.light, b.ui.stack), (True, []))
        b = Bench().tap(5).pick("Display").pick("Light off")
        bad_power(b.d, "critical")
        self.assertTrue(b.tick(1).light)                           # no choice here hides a critical warning


# --- The services -----------------------------------------------------------------------------

class Service(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        for mod, name in ((touch, "SETTINGS"), (lcd, "SETTINGS"), (lcd, "LOCK_ASKED"), (lcd, "TRIP_ASK"), (lcd, "SILLY"), (lcd, "ASKED"), (touch, "OLED_SOCKET"), (touch, "LCD_SOCKET")):
            p = mock.patch.object(mod, name, f"{self.tmp}/{mod.__name__}-{name}")
            p.start()
            self.addCleanup(p.stop)
        self.put(touch.SETTINGS, ON)
        self.put(lcd.SETTINGS, {"enabled": True, "personality": False})

    @staticmethod
    def put(path, data):
        with open(path, "w") as f:
            json.dump(data, f)

    def daemon(self, broken=False, approved="yes"):
        self.sent, self.t = [], 100.0
        panel = glass.SimPanel()

        def port():
            if broken:
                raise OSError("no LCD")
            return panel
        d = lcd.demo("voyage", NOW)
        a = lcd.PanelActions(send=lambda path, m: self.sent.append(m) or True)
        dm = lcd.Daemon(lcd.Hardware(f"approved={approved}"), port, lambda: self.t, lambda motion: d, lambda s: None, panel.sleep, self.tmp + "/state.json", a, self.tmp + "/lock.json", guard=lcd.power.Guard())
        dm.d_example = d
        return dm

    def tap(self, dm, *buttons):
        for b in buttons:
            self.t += 0.5
            dm.taps = [{"tap": b, "t0": self.t - 0.2, "t1": self.t - 0.05}]
            dm.step()

    def test_tap_to_trip_request(self):
        dm = self.daemon()
        dm.step()
        self.tap(dm, 5, 3, 2)
        while dm.ui.picked != "pause":
            self.tap(dm, 3)
        self.tap(dm, 2, 1)
        with open(lcd.TRIP_ASK) as f:
            r = json.load(f)
        self.assertEqual((r["action"], len(r["id"])), ("pause", 16))
        dm.d_example["trip_ack"] = {"id": r["id"], "ok": True, "text": "Trip paused."}
        self.t += 0.5
        dm.step()
        self.assertIn("Trip paused.", dm.ui.note[0][0])
        self.assertIn("Aye aye!", str(self.sent))

    def test_lcd_missing_or_off_the_oled_turns_pages(self):
        for kw in ({"broken": True}, {"approved": "no"}):
            dm = self.daemon(**kw)
            dm.step()
            self.tap(dm, 3, 1)
            self.assertEqual(self.sent, [{"nav": 3}, {"nav": 1}])
            dm.ui.lock.set(True, "test")
            self.tap(dm, 2, 5)
            self.assertEqual(self.sent[2:], [{"locked": True, "code": "514253", "got": 0}, {"locked": True, "code": "514253", "got": 1}])
            self.tap(dm, 1, 4, 2, 5, 3)
            self.assertFalse(dm.ui.lock.locked)
            self.assertEqual(self.sent[-2:][0], {"locked": False})

    def test_admin_page_locks_and_opens(self):
        dm = self.daemon()
        dm.step()
        self.tap(dm, 5)
        self.put(lcd.LOCK_ASKED, {"id": "q1", "at": time.time(), "locked": True})
        self.t += 1
        dm.step()
        self.assertEqual((dm.ui.lock.locked, dm.ui.stack), (True, []))
        self.t += 1
        dm.step()
        st = touch.read_json(self.tmp + "/state.json")["panel"]
        self.assertEqual((st["locked"], st["by"]), (True, "admin page"))
        dm2 = self.daemon()                                         # the service restarts
        dm2.step()
        self.assertTrue(dm2.ui.lock.locked)
        self.put(lcd.LOCK_ASKED, {"id": "q2", "at": time.time(), "locked": False})
        self.t += 1
        dm2.step()
        self.assertFalse(dm2.ui.lock.locked)

    def test_silly_goes_through_the_oled(self):
        self.put(lcd.SILLY, None)
        with open(lcd.SILLY, "w") as f:
            f.write("on\n")
        dm = self.daemon()
        self.assertIs(dm.actions.silly(), False)
        self.assertEqual(self.sent, [{"silly": False}])
        dm.actions.send = lambda *_: False                          # no OLED service
        self.assertIsNone(dm.actions.silly())

    def test_odd_messages_are_harmless(self):
        dm = self.daemon()
        dm.step()
        for m in ({}, {"tap": 9, "t0": 1}, {"tap": True, "t0": self.t}, {"tap": "1"}, {"tap": 1}, {"tap": 1, "t0": None}, {"tap": 1, "t0": 9e99}, {"refused": 4}, {"tap": [1]}):
            dm.taps = [m]
            dm.step()
        self.assertEqual((dm.ui.stack, dm.ui.held), ([], None))

    def test_inbox_wakes_at_once(self):
        box = touch.Inbox(self.tmp + "/in")
        self.addCleanup(box.close)
        self.assertEqual(oct(os.stat(box.path).st_mode & 0o777), "0o660")
        send = touch.Sender()
        threading.Timer(0.1, lambda: send._send(box.path, {"tap": 2})).start()
        a = time.monotonic()
        self.assertEqual(box.take(5), [{"tap": 2}])
        self.assertLess(time.monotonic() - a, 1.5)
        threading.Timer(0.1, box.wake).start()
        self.assertEqual(box.take(5), [])
        self.assertLess(time.monotonic() - a, 3)
        raw = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        raw.sendto(b"\xff{", box.path)
        raw.sendto(b"[1]", box.path)
        raw.close()
        self.assertEqual(box.take(0.1), [])
        send.sock.close()

    def test_sender_falls_back_to_the_oled_but_not_when_locked(self):
        oled = touch.Inbox(touch.OLED_SOCKET)
        self.addCleanup(oled.close)
        s = touch.Sender(touch.LCD_SOCKET, touch.OLED_SOCKET, self.tmp + "/lock.json")
        self.assertEqual(s({"tap": 3, "t0": 1, "t1": 2}), "OLED")
        self.assertIsNone(s({"refused": "overlap", "buttons": [1, 2]}))
        self.put(self.tmp + "/lock.json", {"locked": True})
        s({"tap": 3, "t0": 1, "t1": 2})
        self.assertEqual(oled.take(0.5), [{"nav": 3}, {"locked": True}])
        box = touch.Inbox(touch.LCD_SOCKET)
        self.addCleanup(box.close)
        self.assertEqual(s({"tap": 3, "t0": 1, "t1": 2}), "LCD")
        s.sock.close()

    def test_input_daemon_with_a_pretended_gpio_library(self):
        """Claims exactly five inputs with pull-down, passes a tap on, reports, lets go."""
        claimed, freed, cbs = [], [], {}
        fake = types.ModuleType("lgpio")
        fake.BOTH_EDGES, fake.SET_PULL_DOWN = 3, 64
        fake.gpiochip_open = lambda n: 7
        fake.gpio_claim_alert = lambda h, pin, e, flags: claimed.append((pin, flags))
        fake.gpio_set_debounce_micros = lambda *a: None
        fake.gpio_read = lambda h, pin: level.get(pin, 0)
        fake.gpiochip_close = freed.append
        fake.callback = lambda h, pin, e, f: cbs.__setitem__(pin, f) or types.SimpleNamespace(cancel=lambda: freed.append(pin))
        level, got = {}, []
        with mock.patch.dict(sys.modules, lgpio=fake), mock.patch.object(touch.Filter, "SETTLE_S", 0.1), mock.patch.object(touch.Filter, "QUIET_S", 0.1):
            inputs = touch.Inputs(touch.PINS)
            stop = threading.Event()
            report = touch.Report(self.tmp + "/touch.json")
            th = threading.Thread(target=touch.daemon, args=(stop.is_set, inputs), kwargs={"send": lambda e: got.append(e) or "LCD", "report": report})
            th.start()
            time.sleep(1.4)
            for v, wait in ((1, 0.15), (0, 0.5)):
                level[19] = v
                cbs[19](0, 19, v, 0)
                time.sleep(wait)
            stop.set()
            th.join(5)
            inputs.close()
        self.assertEqual(claimed, [(p, 64) for p in (13, 19, 26, 16, 20)])
        self.assertEqual([e.get("tap") for e in got], [2])
        self.assertEqual(touch.read_json(self.tmp + "/touch.json")["taps"], [0, 1, 0, 0, 0])
        self.assertEqual(freed, [13, 19, 26, 16, 20, 7])

    def test_units_give_no_rights(self):
        with open(os.path.join(ROOT, "etc/systemd/system/piratebox-touch.service")) as f:
            unit = f.read()
        for line in ("DynamicUser=yes", "SupplementaryGroups=gpio i2c", "NoNewPrivileges=yes", "CapabilityBoundingSet=", "DeviceAllow=/dev/gpiochip0 rw", "DevicePolicy=closed"):
            self.assertIn("\n" + line + "\n", unit)
        self.assertNotIn("\nUser=", unit)


# --- The OLED -----------------------------------------------------------------------------------

class Oled(unittest.TestCase):
    def setUp(self):
        import piratebox_oled_panel as op
        self.op, self.t = op, 50.0
        self.p = op.Panel(None, clock=lambda: self.t)
        self.p.pages = ["status", "time", "network"]

    def test_faces_only_when_wanted_and_calm(self):
        self.p.hear({"face": "blink", "seconds": 2})
        self.assertIsNone(self.p.page("status", "ok", False))
        self.assertEqual(self.p.page("silly", "ok", True)[0], "panel")
        self.p.hear({"face": "heart", "seconds": 8, "asked": True})
        self.assertEqual(self.p.page("status", "warning", False)[1]["warning"], True)
        for tier in ("emergency", "fault"):
            self.assertIsNone(self.p.page("status", tier, True))
        for page in ("level_up", "achievement", "mode_transition"):
            self.assertIsNone(self.p.page(page, "ok", True))        # shown once: must not be covered
        self.t += 9
        self.assertIsNone(self.p.page("status", "ok", True))

    def test_page_turning_without_lcd(self):
        got = []
        for b in (3, 3, 3, 1, 5, 1):
            self.p.hear({"nav": b})
            got.append(self.p.page("silly", "emergency", True)[0])
        self.assertEqual(got, ["status", "time", "network", "time", "status", "network"])
        self.p.hear({"nav": 4})
        self.assertIsNone(self.p.page("status", "ok", True))
        self.p.hear({"nav": 5})
        self.t += 31
        self.assertIsNone(self.p.page("status", "ok", True))

    def test_odd_messages(self):
        for m in ({}, {"face": "nobody"}, {"face": 3}, {"nav": 9}, {"nav": True}, {"nav": "1"}, {"silly": "on"}, {"status": 1}):
            self.p.hear(m)
            self.assertIsNone(self.p.page("status", "ok", True), m)
        self.assertEqual((self.p.silly, self.p.status_active()), (None, False))
        self.p.hear({"face": "happy", "seconds": 1e9, "text": "x" * 999})
        self.assertLess(self.p.face[2], self.t + 16)

    def test_smiles_smile(self):
        """Corners higher than the middle. (They were drawn upside down until 2026-12-18.)"""
        from PIL import Image
        for face in ("idle", "happy"):
            img = Image.frombytes("1", (128, 64), bytes.fromhex(self.op.picture({"face": (face, "")})))
            cx, mouth = self.op.FACE_CX, range(self.op.FACE_CY + 10, 54)
            lowest = {x: max(y for y in mouth if img.getpixel((x, y))) for x in (cx - 8, cx, cx + 8)}
            self.assertGreater(lowest[cx], lowest[cx - 8], face)
            self.assertGreater(lowest[cx], lowest[cx + 8], face)

    def test_wait_shows_at_once_and_keeps_the_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = touch.Inbox(tmp + "/s")
            p, shown = self.op.Panel(box), []
            s = touch.Sender()
            threading.Timer(0.1, lambda: s._send(box.path, {"face": "happy", "seconds": 0.3, "asked": True})).start()
            a = time.monotonic()
            p.wait(threading.Event(), 1.0, lambda: shown.append(time.monotonic() - a))
            self.assertAlmostEqual(time.monotonic() - a, 1.0, delta=0.4)
            self.assertEqual(len(shown), 2)                         # the face, and its end
            self.assertLess(shown[0], 0.4)
            stop = threading.Event()
            threading.Timer(0.1, lambda: (stop.set(), box.wake())).start()
            a = time.monotonic()
            p.wait(stop, 5.0, lambda: None)
            self.assertLess(time.monotonic() - a, 1)
            box.close()
            s.sock.close()


# --- Trips ------------------------------------------------------------------------------------------

class Trips(unittest.TestCase):
    def setUp(self):
        import piratebox_trip as trip
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.f = {k: f"{t.name}/{k}" for k in ("path", "request", "voyage", "status", "counts", "panel")}
        self.wall, self.mono, self.trip = NOW, 10.0, trip
        self.c = trip.Computer("boot", self.mono, self.wall, **self.f)

    def ask(self, action, rid, at=0.0, key="panel"):
        with open(self.f[key] + ".n", "w") as f:
            json.dump({"id": rid, "action": action, "at": self.wall + at}, f)
        os.replace(self.f[key] + ".n", self.f[key])
        return self.run_on(1)

    def run_on(self, seconds):
        self.wall += seconds
        self.mono += seconds
        self.c.tick(self.mono, self.wall, [])
        return self.c.view()

    def test_the_four_commands_and_no_other(self):
        v = self.ask("start", "a" * 8)
        self.assertEqual((v["panel"], v["ack"]["id"], v["ack"]["ok"], v["trip"]["paused"]), (True, "a" * 8, True, False))
        self.run_on(100)
        self.assertTrue(self.ask("pause", "b" * 8)["trip"]["paused"])
        self.assertFalse(self.ask("resume", "c" * 8)["trip"]["paused"])
        for i, bad in enumerate(("reset", "clear", "x", None)):
            v = self.ask(bad, f"dddd000{i}")
            self.assertEqual((v["ack"]["ok"], v["trip"] is None), (False, False), bad)
        v = self.ask("end", "e" * 8)
        self.assertIsNone(v["trip"])
        self.assertEqual(len(self.c.state["trips"]), 1)

    def test_once_and_never_late(self):
        self.ask("start", "a" * 8)
        self.ask("end", "b" * 8, at=-11)                            # the panel gave up on it
        self.assertIsNotNone(self.c.view()["trip"])
        self.ask("start", "a" * 8)
        self.assertEqual(self.c.view()["ack"]["id"], "a" * 8)
        c2 = self.trip.Computer("boot", self.mono, self.wall + 60, **self.f)       # restarted a minute later
        c2.tick(self.mono + 1, self.wall + 61, [])
        self.assertIsNone(c2.view()["ack"])

    def test_admin_page_still_works(self):
        v = self.ask("start", "f" * 8, key="request")
        self.assertTrue(v["ack"]["ok"])


# --- Preview ------------------------------------------------------------------------------------------

class Preview(unittest.TestCase):
    def ask(self, *taps, **kw):
        edges, t = [], 400
        for b in taps:
            edges += [[t, b, 1], [t + 120, b, 0]]
            t += 700
        return lcd.answer({"what": "panel", "data": "home", "edges": edges, "until": t, "settings": {}} | kw)

    def rows(self, r, i=0):
        p = r["steps"][i]["p"]
        own = {tuple(v): k for k, v in glass.SYMBOLS.items()}
        return "".join(own.get(tuple(p["cgram"][c & 7]), "#") if c < 16 else chr(c) for c in p["cells"])

    def test_plays_the_real_program(self):
        r = self.ask(5, 2, 2, 1)
        self.assertIn("Trip started.", self.rows(r))
        self.assertEqual((r["log"], r["touches"][-1][1]), (["would start a trip"], 1))
        self.assertEqual(len(r["steps"][0]["o"]), 2048)             # the OLED's answer, 128x64 dots
        self.assertEqual(self.ask(5)["steps"][0]["k"], ["Up", "Select", "Down", "Back", "Close menu"])
        self.assertEqual(json.dumps(self.ask(5, 3)), json.dumps(self.ask(5, 3)))

    def test_lock_and_refusals(self):
        r = self.ask(3, 5, 1, 4, 2, 5, 3, locked=True)
        self.assertEqual((r["locked"], "CONTROLS OPEN" in self.rows(r)), (False, True))
        self.assertTrue(self.ask(3, 5, 1, locked=True)["locked"])
        r = lcd.answer({"what": "panel", "data": "home", "edges": [[500, 2, 1], [500, 3, 1], [700, 2, 0], [700, 3, 0]], "until": 900, "settings": {}})
        self.assertEqual(r["touches"][-1][1], "overlap")

    def test_odd_questions(self):
        for bad in ({"edges": "x"}, {"edges": [[1, 2], [1, 9, 1], ["a", 1, 1], [5, 1, 3], None]}, {"until": "x"}, {"until": -5}, {"panel": [1]}, {"edges": None}):
            self.assertTrue(lcd.answer({"what": "panel", "data": "home", "settings": {}} | bad)["ok"], bad)

    def test_changes_nothing(self):
        with mock.patch.object(lcd.PanelActions, "trip", side_effect=AssertionError), mock.patch.object(touch, "write_json", side_effect=AssertionError):
            self.ask(5, 2, 2, 1, 1, 2, 3, 2, 1)


if __name__ == "__main__":
    unittest.main()

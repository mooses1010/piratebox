#!/usr/bin/env python3
"""Weak 5 V supply and the LCD (docs/LCD-20X4.md): when the light may go off.
Everything simulated; the day of dips at the end was recorded on the real box.

  python3 tools/test_lcd_power.py [Sources|Adaptive|Display|Service]
"""
import copy
import json
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
import piratebox_lcd as lcd  # noqa: E402
import piratebox_lcd_flair as flair  # noqa: E402
import piratebox_lcd_panel as panel  # noqa: E402
import piratebox_lcd_power as power  # noqa: E402
from test_keypad import DOWN, MENU, Bench, NOW  # noqa: E402


class Line:
    """A supply that is low in the given spans (from, to); to=None: no telemetry."""

    def __init__(self, *low, unknown=()):
        self.low, self.unknown = list(low), list(unknown)

    def __call__(self, now):
        if any(a <= now < b for a, b in self.unknown):
            return None
        return any(a <= now < b for a, b in self.low)


def run(line, until, sustain=12, hold=20, mode="adaptive", faults=(), step=1.0):
    """-> (guard, [(second, light)] at every change)"""
    g, out, t, faults = power.Guard(line), [], 0.0, list(faults)
    while t < until:
        while faults and faults[0] <= t:
            g.fault(t, "a USB device lost its connection")
            faults.pop(0)
        g.look(t, None, mode, sustain, hold)
        if not out or out[-1][1] == g.acting:
            out.append((round(t), not g.acting))
        t += step
    return g, out


class Sources(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name

    def put(self, path, text):
        path = os.path.join(self.tmp, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text + "\n")

    def test_kernel_file(self):
        k = power.Kernel(self.tmp)
        self.assertIsNone(k(0))
        self.put("hwmon0/name", "cpu_thermal")
        self.put("hwmon0/in0_lcrit_alarm", "1")                        # somebody else's alarm
        self.put("hwmon3/name", "rpi_volt")
        self.put("hwmon3/in0_lcrit_alarm", "0")
        self.assertIsNone(k(30))                                       # not searched for all the time
        self.assertIs(k(61), False)
        self.put("hwmon3/in0_lcrit_alarm", "1")
        self.assertIs(k(62), True)
        for bad in ("", "x", "-1"):
            self.put("hwmon3/in0_lcrit_alarm", bad)
            self.assertIsNone(k(200))
            self.put("hwmon3/in0_lcrit_alarm", "1")
            k.again = 0
            self.assertIs(k(200), True)
        os.remove(self.tmp + "/hwmon3/in0_lcrit_alarm")
        self.assertIsNone(k(300))

    def dev(self, n, num, ids="10c4:ea60"):
        for k, v in zip(("devnum", "idVendor", "idProduct"), (str(num), *ids.split(":"))):
            self.put(f"{n}/{k}", v)

    def gone(self, n):
        for k in ("devnum", "idVendor", "idProduct"):
            os.remove(f"{self.tmp}/{n}/{k}")

    def course(self, steps, low):
        u, got = power.Usb(self.tmp), [0, 0]
        for t in range(60):
            for f in steps.get(t, ()):
                f()
            back, away = u.look(float(t), low(t))
            got[0] += back
            got[1] += away
        return got

    def test_usb(self):
        self.dev("usb1", 1)
        self.dev("1-1:1.0", 9)
        always, never = lambda t: True, lambda t: False
        radio, hub = lambda n: lambda: self.dev("1-1.3", n), lambda n: lambda: self.dev("1-1", n, "0424:2514")
        hub(2)()
        radio(4)()
        self.assertEqual(self.course({}, always), [0, 0])
        self.assertEqual(self.course({20: [radio(5)]}, always), [1, 0])                          # between two looks
        self.assertEqual(self.course({20: [lambda: self.gone("1-1.3")], 24: [radio(6)]}, always), [1, 0])
        self.assertEqual(self.course({20: [lambda: self.gone("1-1.3")], 24: [radio(7)]}, never), [0, 0])     # nothing to do with the supply
        self.assertEqual(self.course({20: [radio(8)]}, lambda t: t >= 23), [1, 0])               # the report comes later than the dip
        self.assertEqual(self.course({20: [radio(9)]}, lambda t: t >= 40), [0, 0])
        self.assertEqual(self.course({20: [radio(10), hub(11)]}, always), [2, 0])
        self.assertEqual(self.course({20: [lambda: self.gone("1-1.3")]}, always), [0, 1])        # unplugged, perhaps
        self.assertEqual(self.course({20: [radio(12)]}, always), [0, 0])                         # plugged in
        self.assertEqual(self.course({20: [lambda: self.gone("1-1.3")], 50: [radio(13)]}, always), [0, 1])
        self.assertEqual(self.course({20: [lambda: self.dev("1-1.3", 14, "1a86:55d3")]}, always), [0, 1])    # another device in its place
        self.assertEqual(power.Usb(self.tmp + "/nowhere").look(0, True), (0, 0))


class Adaptive(unittest.TestCase):
    def test_one_dip(self):
        for length in (1, 2, 4, 6, 8, 10, 11):
            for step in (0.25, 1.0):
                g, out = run(Line((100, 100 + length)), 300, step=step)
                self.assertEqual((out, g.dips, g.tolerated, g.interventions), ([(0, True)], 1, 1, 0), length)

    def test_recurring_dips(self):
        for length, every in ((4, 10), (6, 12), (4, 30), (10, 40), (6, 90)):
            g, out = run(Line(*((t, t + length) for t in range(50, 3600, every))), 3650)
            self.assertEqual((out, g.tolerated), ([(0, True)], g.dips), (length, every))

    def test_stays_low(self):
        g, out = run(Line((100, 400)), 600)
        self.assertEqual(out, [(0, True), (112, False), (419, True)])
        self.assertEqual((g.dips, g.tolerated, g.interventions, g.state(600)["longest_s"]), (1, 0, 1, 299))
        self.assertEqual(run(Line((100, 400)), 600, sustain=30, hold=60)[1], [(0, True), (130, False), (459, True)])
        g, out = run(Line((100, 10000)), 5000)
        self.assertEqual((len(out), g.interventions), (2, 1))          # still low: still off, counted once
        self.assertEqual(g.left(20), 20)

    def test_low_with_short_breaks(self):
        g, out = run(Line(*((t, t + 10) for t in range(100, 400, 12))), 600)
        self.assertEqual([on for _, on in out], [True, False, True])
        self.assertTrue(140 <= out[1][0] <= 160, out)
        self.assertIn("40 of the last 60", g.why)

    def test_the_way_back(self):
        dips = [(100, 130)] + [(t, t + 4) for t in range(140, 2000, 14)]           # short dips after a long one
        out = run(Line(*dips), 2200)[1]
        self.assertEqual([on for _, on in out], [True, False, True])
        self.assertLess(out[2][0] - 130, 60)                           # they do not keep it dark
        self.assertEqual(run(Line((100, 130), (148, 152)), 400)[1][2][0], 157)      # 18 healthy, 4 off that, 6 more
        for n in range(1, 8):                                          # never longer and longer
            out = run(Line(*((100 + 60 * i, 120 + 60 * i) for i in range(n))), 900)[1]
            self.assertEqual(out[-1], (100 + 60 * n - 60 + 39, True))

    def test_never_a_blink(self):
        rng = random.Random(2)
        for _ in range(150):
            t, dips = 20, []
            while t < 1800:
                n = rng.choice((2, 4, 6, 12, 14, 20, 40))
                dips.append((t, t + n))
                t += n + rng.choice((2, 4, 10, 19, 20, 21, 40))
            out = run(Line(*dips), 1800)[1]
            for (a, on), (b, _) in zip(out, out[1:]):
                self.assertGreaterEqual(b - a, 11 if on else 20)       # lit for 12 s at least, dark for 20

    def test_hardware_fault(self):
        self.assertEqual(run(Line((100, 104)), 300, faults=[101])[1], [(0, True), (101, False), (123, True)])
        self.assertEqual(run(Line((100, 104)), 300, faults=[97])[1][1], (100, False))            # the fault was seen first
        g, out = run(Line((100, 104)), 300, faults=[106])
        self.assertEqual((out[1], g.tolerated, g.interventions), ((106, False), 0, 1))
        self.assertEqual(run(Line((100, 104)), 300, faults=[50, 200])[1], [(0, True)])           # a fault without low supply
        self.assertEqual(run(Line(), 300, faults=[50, 51, 52])[1], [(0, True)])

    def test_no_telemetry(self):
        self.assertEqual(run(Line(unknown=[(0, 999)]), 900)[1], [(0, True)])
        self.assertEqual(run(Line((100, 108), unknown=[(108, 900)]), 900)[1], [(0, True)])       # last word "low": no guess
        self.assertEqual(run(Line((100, 120), unknown=[(120, 900)]), 900)[1], [(0, True), (112, False), (240, True)])
        self.assertEqual(run(Line((100, 130), unknown=[(115, 125)]), 300)[1][-1], (149, True))
        g = power.Guard(Line((0, 1000)))                               # not looked for half a minute: it begins again
        for t in (0, 5, 40, 45):
            g.look(t, None, "adaptive", 12, 20)
        self.assertFalse(g.acting)

    def test_half_minute_report_instead(self):
        def go(lows, stale=False):
            g, out = power.Guard(Line(unknown=[(0, 9999)])), []
            for t in range(400):
                n = t // 30
                st = None if stale else {"generated_at": 1000 + 30 * n, "power": {"throttled_hex": "0x5", "undervoltage_now": n in lows}}
                g.look(float(t), st, "adaptive", 12, 20)
                if not out or out[-1][1] == g.acting:
                    out.append((t, not g.acting))
            return g, out
        self.assertEqual(go({3})[1], [(0, True)])                      # one report is one moment
        g, out = go({3, 4, 5})
        self.assertEqual((out, g.source), ([(0, True), (120, False), (199, True)], "report"))
        self.assertEqual(go({3, 4}, True)[1], [(0, True)])
        g = power.Guard()
        g.look(0.0, {"generated_at": 1, "power": {"throttled_hex": "unavailable", "undervoltage_now": False}}, "adaptive", 12, 20)
        self.assertIsNone(g.low)                                       # "could not ask" is not "healthy"

    def test_disabled_still_counts(self):
        g, out = run(Line((100, 400), (500, 504)), 600, mode="off", faults=[120])
        self.assertEqual((out, g.dips, g.tolerated, g.interventions), ([(0, True)], 2, 2, 0))
        g = power.Guard(Line((0, 500)))
        for t in range(40):
            g.look(float(t), None, "adaptive" if t < 30 else "off", 12, 20)
        self.assertFalse(g.acting)                                     # switched off: at once

    def test_a_real_day(self):
        t, dips = 0, []
        for gap, n in (x.split(":") for x in DAY.split()):
            t += int(gap)
            dips.append((t, t + int(n)))
            t += int(n)
        line, at, got = Line(), 0, {}
        for sustain in (10, 12):
            g, dark, at, acted = power.Guard(), 0, 0, []
            for now in range(t + 300):
                while at < len(dips) and dips[at][1] <= now:
                    at += 1
                low = at < len(dips) and dips[at][0] <= now
                g.kernel = lambda _, low=low: low
                was = g.acting
                g.look(float(now), None, "adaptive", sustain, 20)
                dark += g.acting
                if g.acting and not was:
                    acted.append(now)
            got[sustain] = (g.dips, g.interventions, dark)
            self.assertEqual(g.dips, len(dips))
        self.assertGreater(len(dips), 400)
        self.assertLessEqual(got[12][1], 5)
        self.assertLess(got[12][2], 300)                               # seconds, in 24 hours
        self.assertLess(got[12][1], got[10][1])


class Display(unittest.TestCase):
    """The real Director: what a weak supply does to pages, animations, menus, light."""

    def bench(self, line, **s):
        b = Bench(s=s)
        b.dir.guard.kernel = line
        b.ui.opts["timeout"] = 600
        return b

    def test_short_dips_are_invisible(self):
        """The same pictures with and without dips, in all three presentations."""
        dips = Line(*((t, t + 6) for t in range(1005, 1600, 25)))
        for level in flair.LEVELS:
            seen = []
            for line in (Line(), dips):
                d, r = lcd.demo("home", NOW) | {"sun": {}, "trace": {}}, lcd.Director(random.Random(1), flair_rng=random.Random(2), guard=power.Guard(line))
                s, t, film = lcd.settings({"enabled": True, "flair": level, "fl_often": "often", "heart": "often"}), 1000.0, []
                while t < 1600:
                    r.heart_asked = 1300 <= t < 1300.4 and not film[-1][3]
                    f, light, w = r.tick(d, s, t)
                    film.append((f.rows, f.glyphs, light, r.heart_asked or r.scene_name == "heart"))
                    t += max(0.2, w)
                seen.append(film)
            self.assertEqual(seen[0], seen[1], level)
            self.assertTrue(all(x[2] for x in seen[0]))

    def test_heart_and_gallery_run_through_a_dip(self):
        b = self.bench(Line((1001, 1009)))
        b.dir.heart_asked = True
        b.tick(0.5)
        self.assertIsNotNone(b.dir.scene)
        b.rest(4)
        self.assertEqual((b.dir.scene_name, b.light), ("heart", True))
        b = self.bench(Line((1001, 1100)))                             # sustained: it ends, dark
        b.rest(20)
        self.assertEqual((b.light, b.dir.dark_because), (False, "5 V supply was low"))
        b.dir.heart_asked = True
        self.assertIsNone(b.tick(0.5).dir.scene)

    def test_menus(self):
        b = self.bench(Line((1002, 1010), (1100, 1160)))
        b.tap(MENU).rest(6)
        self.assertIn("Trips", b.tap(DOWN).text)
        self.assertTrue(b.light)
        b.rest(110)
        self.assertFalse(b.light)
        before = b.text
        b.tap(MENU)
        self.assertIn("the LCD is dark", b.act.log[0])                 # not used blindly; the OLED turns its pages
        self.assertFalse(b.light)
        self.assertTrue(before)
        self.assertTrue(b.rest(80).light)

    def test_priorities(self):
        long = Line((1000, 9999))
        def light(change=None, **s):
            b = self.bench(long, **s)
            if change:
                change(b.d)
            return b.rest(20).light, b.dir.dark_because
        self.assertEqual(light(), (False, "5 V supply was low"))
        self.assertEqual(light(uv_mode="off"), (True, None))
        self.assertEqual(light(stealth=True), (False, "stealth"))
        self.assertEqual(light(stealth=True, uv_mode="off"), (False, "stealth"))
        self.assertEqual(light(backlight="off"), (False, "switched off"))
        self.assertEqual(light(lambda d: d["status"]["ups"]["alert"].update(level="critical")), (True, None))
        self.assertEqual(light(lambda d: d.update(mode="emergency")), (True, None))
        self.assertEqual(light(lambda d: d["status"]["ups"]["alert"].update(level="low")), (False, "battery low"))
        self.assertEqual(light(lambda d: d["status"]["ups"]["alert"].update(level="low"), uv_mode="off"), (False, "battery low"))
        self.assertEqual(light(lambda d: d["status"]["ups"]["alert"].update(level="low"), saver=False), (False, "5 V supply was low"))
        self.assertEqual(light(uv_mode="off", night=True, night_from="17:00", night_to="18:00"), (False, "night hours"))
        self.assertEqual(light(lambda d: d["esp"].update(connected=False), uv_mode="off"), (True, None))

    def test_strict_is_the_old_way(self):
        b = self.bench(Line((1001, 1900)), uv_mode="strict", hold_5v=20)
        self.assertTrue(b.rest(30).light)                              # it knows only the half-minute report
        b.d["status"]["power"]["undervoltage_now"] = True
        self.assertFalse(b.tick(1).light)
        b.d["status"]["power"]["undervoltage_now"] = False
        self.assertEqual((b.rest(19).light, b.rest(2).light), (False, True))
        b.d["status"]["power"]["undervoltage_now"] = True
        b.tick(1)
        b.d["status"]["power"]["undervoltage_now"] = False
        self.assertEqual((b.rest(38).light, b.rest(3).light), (False, True))         # doubled
        self.assertEqual(b.dir.guard.state(b.now)["interventions"], 2)


class Service(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp, self.t = t.name, 1000.0
        for name, f in (("SETTINGS", "lcd.json"), ("ASKED", "ask"), ("LOCK_ASKED", "lock"), ("FLAIR_FILE", "flair")):
            p = mock.patch.object(lcd, name, f"{self.tmp}/{f}")
            p.start()
            self.addCleanup(p.stop)
        self.sim, self.data = panel.SimPanel(), lcd.demo("home", NOW)
        self.sim.close = lambda: None
        lcd.log.setLevel("CRITICAL")

    def put(self, **s):
        with open(self.tmp + "/lcd.json", "w") as f:
            json.dump(s, f)

    def daemon(self, line):
        d = lcd.Daemon(lcd.Hardware("approved=yes"), lambda: self.sim, lambda: self.t, lambda motion: copy.deepcopy(self.data), lambda s: None, self.sim.sleep,
                       self.tmp + "/state.json", lcd.PanelActions(send=lambda *_: True), self.tmp + "/l.json", guard=power.Guard(line))
        d.director.greet = False
        return d

    def spin(self, d, seconds):
        end = self.t + seconds
        while self.t < end:
            self.t += max(0.05, d.step())
        with open(self.tmp + "/state.json") as f:
            return json.load(f)

    def test_report(self):
        self.put(enabled=True, personality=False, saver_5v=True, hold_5v=20)       # the real box's file, from before the modes
        d = self.daemon(Line((1010, 1014), (1100, 1140)))
        st = self.spin(d, 12)["supply"]
        self.assertEqual((st["mode"], st["source"], st["low"], st["acting"], st["dips"]), ("adaptive", "kernel", True, False, 1))
        self.assertTrue(self.sim.backlight)
        st = self.spin(d, 110)
        self.assertEqual((st["supply"]["acting"], st["dark_because"], self.sim.backlight), (True, "5 V supply was low", False))
        self.assertIn("12 seconds", st["supply"]["why"])
        st = self.spin(d, 60)["supply"]
        self.assertEqual((st["acting"], st["tolerated"], st["interventions"], st["last_why"] is None), (False, 1, 1, False))
        self.assertTrue(self.sim.backlight)

    def test_restart_while_low(self):
        self.put(enabled=True, personality=False)
        line = Line((1010, 2000))
        self.spin(self.daemon(line), 60)
        self.assertFalse(self.sim.backlight)
        d = self.daemon(line)                                          # a new process knows nothing, and finds it again
        self.assertEqual(self.spin(d, 5)["supply"]["interventions"], 0)
        self.assertTrue(self.spin(d, 15)["supply"]["acting"])

    def test_lcd_trouble_with_low_supply(self):
        self.put(enabled=True, personality=False)
        for low, acts in ((True, True), (False, False)):
            self.t = 1000.0
            d = self.daemon(Line((1020, 1026)) if low else Line())
            self.spin(d, 21)
            self.sim.power_on()                                        # the LCD lost its power for a moment
            self.assertEqual(self.spin(d, 3)["supply"]["acting"], acts)
            self.assertIs(self.sim.backlight, not acts)
        self.t = 1000.0
        self.sim.fail = True                                           # never there: no protection to count
        d = self.daemon(Line(*((t, t + 5) for t in range(1001, 5000, 20))))
        self.assertEqual(self.spin(d, 1200)["supply"]["interventions"], 0)

    def test_counts_while_the_lcd_is_off(self):
        self.put(enabled=False)
        st = self.spin(self.daemon(Line((1010, 1020), (1040, 1050))), 120)
        self.assertEqual((st["state"], st["supply"]["dips"]), ("off", 2))

    def test_settings_from_before(self):
        def got(**raw):
            s = lcd.settings(raw)
            return s["uv_mode"], s["sustain_5v"], s["hold_5v"]
        self.assertEqual(got(), ("adaptive", 12, 20))
        self.assertEqual(got(saver_5v=True, hold_5v=60), ("adaptive", 12, 60))
        self.assertEqual(got(saver_5v=False, hold_5v=300), ("off", 12, 300))
        self.assertEqual(got(saver_5v=False, uv_mode="strict"), ("strict", 12, 20))
        self.assertEqual(got(saver_5v=False, uv_mode="nonsense"), ("off", 12, 20))
        self.assertEqual(got(uv_mode=["off"], sustain_5v=4, hold_5v=9), ("adaptive", 12, 20))
        self.assertEqual(got(sustain_5v=5), ("adaptive", 5, 20))

    def test_cannot_do_more(self):
        """The only program that decides this reads, and nothing else."""
        with open(os.path.join(ROOT, "piratebox_lcd_power.py")) as f:
            code = f.read()
        for word in ("subprocess", "os.system", '"w"', "'w'", ".write(", "ioctl", "authorized", "unbind", "autoshutdown"):
            self.assertNotIn(word, code)


# 24 hours on the real box (2026-12-18/19), from the kernel's log: seconds since the last dip : its length.
DAY = (
    "60:4 10:4 1841:6 528:6 766:4 351:6 26:4 165:4 163:4 593:4 216:6 20:4 232:4 87:4 679:6 512:6 105:4 155:4 14:6 81:6 2:4 56:4 127:6 109:6 383:6 2:4 627:6 "
    "1556:6 196:4 198:4 93:4 58:4 2:4 58:6 58:6 194:6 296:4 60:6 28:4 206:4 20:4 71:4 28:6 8:4 8:4 698:4 294:4 36:4 292:6 113:4 91:4 12:6 42:4 284:4 60:4 "
    "97:4 28:8 20:6 30:4 429:4 36:6 1139:4 689:4 65:6 145:12 6:4 4:12 169:4 2482:6 26:4 71:4 34:6 79:6 16:4 20:14 2:10 194:4 879:6 385:4 77:4 167:4 71:6 "
    "103:4 40:4 149:6 1452:6 683:4 6:4 462:6 24:4 345:6 1548:6 282:6 1254:6 1778:6 28:6 125:6 183:4 63:6 81:6 403:6 321:6 75:4 567:4 161:4 28:4 383:4 216:6 "
    "1288:4 1450:6 208:4 109:4 407:4 629:6 129:6 6:4 250:4 87:6 183:6 264:6 14:4 75:6 125:6 468:6 54:6 397:4 44:4 782:4 806:4 44:4 38:4 403:6 38:6 117:4 "
    "355:4 708:4 252:4 69:4 325:6 131:4 274:6 881:4 58:6 151:4 3439:6 794:4 1464:4 1349:6 375:6 823:6 50:4 179:4 419:6 522:4 609:4 746:4 1141:6 486:6 603:4 "
    "161:4 260:6 649:4 6:4 32:6 276:6 280:6 85:6 240:4 2:4 22:4 26:6 58:6 242:4 38:4 8:4 91:4 65:4 58:6 2524:4 482:6 760:6 651:4 30:4 131:4 190:4 2359:6 "
    "887:6 262:4 60:4 60:4 230:6 125:6 28:6 361:6 63:4 16:6 16:4 4:6 10:6 12:4 2:18 2:8 12:4 10:6 14:6 60:6 60:6 28:4 28:6 30:6 24:6 60:6 38:6 32:6 12:4 "
    "30:4 60:4 159:6 52:6 236:6 28:4 14:4 34:4 40:4 8:4 16:8 89:8 6:4 40:4 2:4 8:6 14:4 42:4 83:6 101:6 16:10 8:4 4:4 42:4 26:8 210:4 12:6 137:4 22:4 60:4 "
    "103:4 6:4 24:6 2:4 10:4 30:4 38:4 18:6 60:6 28:4 95:6 46:4 16:4 24:6 28:6 28:4 32:4 58:6 32:4 26:6 8:4 50:6 16:6 2:6 6:4 85:4 6:4 18:8 16:4 2:12 26:4 "
    "20:4 18:4 4:6 38:6 58:12 24:4 10:6 12:6 26:4 97:4 163:6 28:6 54:4 48:4 40:6 24:6 304:6 93:6 129:6 28:4 389:4 234:6 8:4 46:4 52:4 4:6 2:8 22:10 14:4 "
    "75:4 468:6 167:4 10:6 95:6 63:4 16:4 8:4 89:4 103:6 139:4 6:6 4:10 20:8 131:6 20:10 2:12 10:6 115:4 8:4 4:4 2:8 175:4 123:4 4:4 12:6 8:4 65:10 56:6 "
    "87:6 42:6 54:6 28:4 198:6 1754:4 190:4 423:4 526:4 58:6 26:6 383:4 873:6 371:4 458:6 2:6 81:6 26:6 28:6 28:6 56:6 103:4 58:6 91:6 28:6 52:4 103:6 65:6 "
    "24:6 24:4 153:4 14:6 24:4 26:12 93:6 4:6 83:4 91:4 2:4 276:6 10:4 32:4 236:4 22:6 181:6 2:6 30:4 22:4 32:6 687:4 4:4 89:4 4:12 2:4 4:6 16:6 6:4 4:4 "
    "30:6 2:8 4:10 83:6 36:4 236:6 30:4 30:26 2:12 10:6 4:10 2:4 8:10 2:4 30:6 24:4 129:6 232:6 "
)

if __name__ == "__main__":
    unittest.main()

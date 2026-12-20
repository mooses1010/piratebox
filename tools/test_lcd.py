#!/usr/bin/env python3
"""The optional 20x4 LCD (docs/LCD-20X4.md) without one: layouts, the bytes on
the bus, the heart, priorities, faults. Opens no I2C bus; all data invented."""
import copy
import json
import os
import random
import re
import sys
import tempfile
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, ROOT)
import piratebox_lcd as lcd  # noqa: E402
import piratebox_lcd_pages as pages  # noqa: E402
import piratebox_lcd_panel as panel  # noqa: E402
import piratebox_lcd_scenes as scenes  # noqa: E402

NOW = time.mktime((2026, 12, 18, 17, 16, 42, 0, 0, -1))
KINDS = ("home", "voyage", "emergency", "bare")


def every_screen(d):
    for name, (_, f) in pages.PAGES.items():
        for rows in f(d):
            yield name, rows
    yield "emergency", pages.emergency_page(d)


def shown(frame):
    return "\n".join(frame.rows)


def rig(**kw):
    p = panel.SimPanel(**kw)
    s = panel.Screen(p, kw.get("pins"), kw.get("backlight_active_high", True), sleep=p.sleep)
    s.start()
    return p, s


def expect(test, p, frame):
    """The simulated glass shows exactly this frame, dot for dot."""
    for i, (ch, code) in enumerate(zip("".join(frame.rows), p.codes())):
        want = frame.glyphs.get(ch) or panel.rom(ord(ch))
        test.assertEqual(p.dots(code), tuple(want), f"cell {i} {ch!r}")
    test.assertEqual(p.faults, [])


class Layout(unittest.TestCase):
    def test_every_page_fits_and_is_whole(self):
        for kind in KINDS:
            for name, rows in every_screen(lcd.demo(kind, NOW)):
                f = panel.lines(*rows)          # raises if not 20x4 or over 8 special characters
                self.assertNotIn("..", shown(f), f"{kind}/{name} was cut: {rows}")
                self.assertLessEqual(len(rows), 4)
                self.assertTrue(all(len(panel.clean(r)) <= 20 for r in rows), (kind, name, rows))

    def test_extreme_values(self):
        d = lcd.demo("voyage", NOW)
        d["status"]["wifi_clients"] = 128
        d["status"]["connections"]["current_hour_peak"] = 128
        d["status"]["ups"]["derived"]["battery_power_w"] = -12.4
        d["status"]["ups"]["estimated"] = {"percent": 100, "runtime_range_hours": [11.5, 13.5]}
        d["fix"] = {"speed_ms": 83.0, "course_deg": 359.9, "alt_m": 5895.0}
        d["sys"] = {"uptime_s": 400 * 86400, "cpu_c": 85.0, "mem_used": 1.0, "disk_free_gb": 1900.0}
        for m in d["trips"].values():
            m |= {"dist": 12345678.0, "elapsed": 999 * 3600.0, "moving": 998 * 3600.0, "top": 83.0, "up": 29000.0, "down": 29000.0,
                  "hi": 5895.0, "lo": -420.0, "wh": 1234.5, "mesh": 9999}
        d["trips"]["voyage"]["n"] = 1234
        s = d["esp"]["sensors"]
        s["bme280"] |= {"temp_c": -40.0, "humidity_pct": 100.0, "pressure_hpa": 1084.8, "dew_point_c": -40.0}
        s["bh1750"]["value"] = 54612.5
        s["gnss"] |= {"used": 48, "in_view": 64, "err_h_m": 250.0}
        s["ds18b20"]["probes"] = {k: {"ok": True, "value": -55.0} for k in "abcde"}
        d["prog"]["xp"] = {"total": 98765, "level": 99, "next_level_at": 99999, "progress_fraction": 1.0}
        d["prog"]["mesh_counts"] = {"heard_1h": 999, "heard_24h": 9999}
        d["prog"]["mesh_radio"] |= {"channel_util": 100.0, "packets_1h": 99999}
        for travel, unit in (("metric", "C"), ("imperial", "F"), ("nautical", "F")):
            d["travel"], d["temp_unit"] = travel, unit
            for name, rows in every_screen(d):
                self.assertNotIn("..", shown(panel.lines(*rows)), (travel, name, rows))

    def test_long_names_are_cut_visibly(self):
        d = lcd.demo("home", NOW)
        d["prog"]["device"]["name"] = "The Extraordinarily Long Ship"
        d["prog"]["title"] = "Grand Admiral of the Fleet"
        d["ssid"] = "A network name of 32 characters!"
        d["prog"]["ship"]["orders"][0] |= {"name": "An order with a very long name", "text": "word " * 40}
        d["alerts"]["items"][0]["event"] = "Hazardous Materials And Supercalifragilistic Weather Statement"
        d["esp"]["sensors"]["ds18b20"]["commissioned"]["a"]["name"] = "behind_the_battery_compartment"
        for _, rows in every_screen(d):
            panel.lines(*rows)
        self.assertIn("..", pages.page_captain(d)[0][0])
        self.assertIn("76.1°F", pages.page_probes(d)[0][1])          # the reading stays whole

    def test_a_number_is_never_cut(self):
        self.assertEqual(panel.pair("Alt 1234 ft", "est +/-14 ft"), "Alt..   est +/-14 ft"[:20])
        for width in range(0, 21):
            got = panel.cut("Height 12345 m", width)
            for digits in re.findall(r"\d+", got):
                self.assertEqual(digits, "12345")

    def test_odd_characters(self):
        self.assertEqual(panel.clean("Café – “Öl”\\~"), 'Cafe - "Ol"/-')
        panel.lines("船 🏴‍☠️ \n\t\x00", "ÅÉÎÕÜ ñ ß")
        with self.assertRaises(ValueError):
            panel.Frame(["x" * 21] + [" " * 20] * 3)
        with self.assertRaises(ValueError):
            panel.Frame(["~" * 20] * 4)
        with self.assertRaises(ValueError):                       # nine special characters
            panel.Frame(["°♥▲▼⚡♪⚓█▁".ljust(20)] + [" " * 20] * 3)

    def test_units(self):
        d = lcd.demo("voyage", NOW)
        self.assertIn("54 mph", shown(panel.lines(*pages.page_navigation(d)[0])))
        self.assertIn("81.7°F", pages.page_environment(d)[0][1])
        d |= {"travel": "metric", "temp_unit": "C"}
        self.assertIn("87 km/h", shown(panel.lines(*pages.page_navigation(d)[0])))
        self.assertIn("27.6°C", pages.page_environment(d)[0][1])
        self.assertIn("67.3km", pages.page_voyage(d)[0][1])

    def test_time_and_date(self):
        old = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "America/Los_Angeles"
            time.tzset()
            for t, rows in ((1798790399, ("23:59:59         PST", "Thu 31 Dec 2026", "UTC 07:59      Fri 1")),
                            (1798790400, ("00:00:00         PST", "Fri 1 Jan 2027", "UTC 08:00")),
                            (1793523599, ("01:59:59         PDT", "Sun 1 Nov 2026", "UTC 08:59")),
                            (1793523600, ("01:00:00         PST", "Sun 1 Nov 2026", "UTC 09:00"))):
                got = pages.page_time(lcd.demo("home", t))[0]
                self.assertEqual(tuple(r.rstrip() for r in got[:3]), rows)
        finally:
            os.environ.pop("TZ") if old is None else os.environ.update(TZ=old)
            time.tzset()
        for src in ("network", "satellite", "holdover", "rtc", "unsynchronized", None):
            self.assertLessEqual(len(pages.clock_source({"clock": {"source": src, "since_verified_s": 99 * 86400}})), 20)
        self.assertEqual(pages.clock_source({"clock": {"source": "unsynchronized"}}), "TIME UNCONFIRMED")


class Honesty(unittest.TestCase):
    def test_nothing_is_invented(self):
        for name, rows in every_screen(lcd.demo("bare", NOW)):
            if name in ("time", "emergency"):
                continue
            text = " ".join(rows).replace("Fri 18 Dec", "").replace("17:16", "")
            self.assertFalse(re.search(r"\d", text), (name, rows))

    def test_any_field_may_be_missing_or_wrong(self):
        """Remove or spoil every single field, one at a time."""
        def paths(o, at=()):
            for k in (o if isinstance(o, dict) else range(len(o)) if isinstance(o, list) else ()):
                yield (*at, k)
                yield from paths(o[k], (*at, k))
        n = 0
        for kind in ("home", "voyage"):
            base = lcd.demo(kind, NOW)
            data = {k: base[k] for k in ("status", "prog", "field", "alerts", "weather", "esp", "fix", "trips", "sys")}
            for path in [p for p in paths(data) if len(p) > 1]:
                for bad in (None, "x", -1, [], {}):
                    d = base | copy.deepcopy(data)
                    o = d
                    for k in path[:-1]:
                        o = o[k]
                    o[path[-1]] = bad
                    d["esp"] = pages.tidy(d["esp"])                # as gather() does
                    for _, rows in every_screen(d):
                        panel.lines(*rows)
                    pages.urgent(d)
                    n += 1
        self.assertGreater(n, 1000)

    def test_estimates_say_so(self):
        d = lcd.demo("voyage", NOW)
        text = shown(panel.lines(*pages.page_power(d)[0]))
        self.assertIn("est 64%", text)
        self.assertIn("Left: est 4.5-6.5h", text)
        self.assertIn("est 3.4W out", text)
        d["status"]["ups"]["estimated"]["runtime_range_hours"] = None
        self.assertIn("no est yet", pages.page_power(d)[0][3])

    def test_lost_monitor_and_stale_sensors(self):
        d = lcd.demo("home", NOW)
        d["status"]["ups"]["monitor"] = "UNAVAILABLE"            # its old figures are still in the file
        self.assertNotIn("83", " ".join(sum(pages.page_power(d), [])))
        d["esp"]["stale"] = True
        self.assertEqual(pages.page_environment(d), [])
        self.assertEqual(pages.page_probes(d), [])
        self.assertEqual(pages.page_navigation(d), [])
        d = lcd.demo("home", NOW)
        d["weather"]["observation"]["at"] = NOW - 5 * 3600
        self.assertNotIn("52°F", " ".join(pages.page_weather(d)[-1]))

    def test_alerts(self):
        d = lcd.demo("emergency", NOW)
        self.assertEqual(pages.urgent(d)[0], "warning")
        d["alerts"]["items"][0]["expires"] = NOW - 1
        self.assertIsNone(pages.urgent(d)[0])
        d["alerts"]["items"] = []
        self.assertIn("no alerts", pages.page_weather(d)[0][0])
        d["field"]["providers"]["nws_alerts_local"]["last_success"] = NOW - 9 * 3600      # not checked: never "none"
        self.assertIn("alerts old", pages.page_weather(d)[0][0])
        self.assertNotIn("no alerts", " ".join(pages.page_weather(d)[0]).lower())

    def test_no_place_reaches_a_page(self):
        with tempfile.TemporaryDirectory() as t:
            private, export, policy = (os.path.join(t, n) for n in ("p", "e", "g"))
            json.dump({"generated_at": NOW, "fix": {"lat": 48.117301, "lon": 11.516702, "speed_ms": 9.0, "course_deg": 90.0, "alt_m": 545.0},
                       "last_fix": {"lat": 48.117301, "lon": 11.516702}, "trips": {"trip": {"dist": 1200.0, "elapsed": 100.0, "moving": 90.0}}}, open(private, "w"))
            old = pages.esp32.GNSS_PRIVATE_FILE, pages.GNSS_POLICY, pages.STATUS
            try:
                pages.esp32.GNSS_PRIVATE_FILE, pages.GNSS_POLICY, pages.STATUS = private, policy, export
                d = pages.gather(NOW)
                self.assertEqual(set(d["fix"]), {"speed_ms", "course_deg", "alt_m"})
                self.assertNotIn("48.11", json.dumps(d, default=str))
                self.assertTrue(d["trips"])
                for motion in ("visitors", "hide"):              # no policy file: visitors may see nothing
                    d = pages.gather(NOW, motion)
                    self.assertEqual((d["fix"], d["trips"], d["motion"]), ({}, {}, False))
                json.dump({"motion": True, "trip": False}, open(policy, "w"))
                d = pages.gather(NOW, "visitors")
                self.assertTrue(d["fix"])
                self.assertEqual(d["trips"], {})
            finally:
                pages.esp32.GNSS_PRIVATE_FILE, pages.GNSS_POLICY, pages.STATUS = old


class Bytes(unittest.TestCase):
    def test_all_pages_and_scenes_in_one_go(self):
        """Every transition between every two frames leaves the exact picture."""
        frames = [panel.lines(*rows) for k in KINDS for _, rows in every_screen(lcd.demo(k, NOW))]
        for _, (_, make) in scenes.GREETINGS.items():
            frames += [f for f, _ in make(lcd.demo("home", NOW), lcd.Quips(random.Random(1)))][:6]
        frames.append(panel.lines(*pages.urgent(lcd.demo("emergency", NOW))[1]))
        p, s = rig()
        rng = random.Random(2)
        for _ in range(350):
            f = rng.choice(frames)
            s.show(f)
            expect(self, p, f)
        self.assertGreater(len(frames), 70)

    def test_no_wrong_character_in_between(self):
        """While characters are exchanged, a cell may be old, new or empty - never
        something that belongs to neither picture."""
        a, b = scenes.heart("full"), panel.lines("°♥▲▼⚡♪⚓█" + "x" * 12, "█" * 20)
        for first, second in ((a, b), (b, a), (a, panel.BLANK), (panel.lines("▁" * 20), panel.lines("█" * 20))):
            p, s = rig()
            s.show(first)
            allowed = [{tuple(f.glyphs.get(f.rows[i // 20][i % 20]) or panel.rom(ord(f.rows[i // 20][i % 20]))) for f in (first, second)} | {(0,) * 8}
                       for i in range(80)]
            rows_ok = [{q[y] for q in al} for al in allowed for y in range(8)]
            real = p._take

            def spy(v, rs):
                real(v, rs)
                for i, code in enumerate(p.codes()):
                    for y, row in enumerate(p.dots(code)):
                        self.assertIn(row, rows_ok[i * 8 + y])
            p._take = spy
            s.show(second)

    def test_only_differences_travel(self):
        p, s = rig()
        s.show(panel.lines("17:16:42"))
        n = s.bytes_sent
        s.show(panel.lines("17:16:42"))
        self.assertEqual(s.bytes_sent, n)
        s.show(panel.lines("17:16:43"))
        self.assertLess(s.bytes_sent - n, 14)
        self.assertEqual(p.text()[0], "17:16:43".ljust(20))

    def test_wirings(self):
        for pins in list(panel.PINMAPS.values()) + [panel.pinmap("rs=2,rw=0,e=1,bl=3,d4=7,d5=6,d6=5,d7=4")]:
            for high in (True, False):
                p, s = rig(pins=pins, backlight_active_high=high)
                f = scenes.heart("full")
                s.show(f)
                expect(self, p, f)
                self.assertTrue(p.backlight)
                s.backlight(False)
                self.assertFalse(p.backlight)
                expect(self, p, f)
        for bad in ("nonsense", "rs=0,rw=1", "rs=0,rw=0,e=2,bl=3,d4=4,d5=5,d6=6,d7=7"):
            with self.assertRaises(ValueError):
                panel.pinmap(bad)

    def test_faster_bus(self):
        p, s = rig(bus_hz=400_000)
        for f in (scenes.heart("small"), panel.lines("abc", "def"), scenes.heart("full")):
            s.show(f)
            expect(self, p, f)

    def test_power_dip_is_noticed(self):
        p, s = rig()
        s.show(panel.lines("hello"))
        self.assertTrue(s.in_step())
        p.power_on()
        self.assertFalse(s.in_step())
        s.start()
        s.show(panel.lines("hello"))
        expect(self, p, panel.lines("hello"))

    def test_back_in_step_without_blanking(self):
        p, s = rig()
        f = panel.lines("hello °", "world")
        s.show(f)
        p._nibble(5, 0)                         # a lost half byte: everything after it would be garbage
        s.start(clear=False)
        s.show(f)
        expect(self, p, f)


class Heart(unittest.TestCase):
    def test_shape(self):
        for pose in scenes.POSES:
            f = scenes.heart(pose)
            self.assertEqual(len(f.glyphs), 8)
            grid = []
            for r in range(4):
                for y in range(8):
                    grid.append("".join(f"{f.glyphs[c][y]:05b}" if c in f.glyphs else "00000" for c in f.rows[r]))
            self.assertTrue(all(row == row[::-1] for row in grid), "symmetrical and centred")
            for r in range(4):
                self.assertIn("1", "".join(grid[r * 8:r * 8 + 8]), "uses all four rows")
            widths = [row.count("1") for row in grid]
            self.assertGreater(max(widths[4:12]), 24)                 # broad above, a point below
            self.assertLessEqual(widths[30], 4)
            self.assertIn("0", grid[5 if pose == "small" else 3].strip("0"), "two lobes")
        dots = lambda p: sum(sum(bin(v).count("1") for v in scenes.heart(p).glyphs[c]) for r in scenes.heart(p).rows for c in r if c != " ")  # noqa: E731
        self.assertLess(dots("small") * 1.15, dots("full"))
        self.assertTrue(dots("small") < dots("half") < dots("full"))

    def test_beat_touches_no_cell(self):
        p, s = rig()
        for f, _ in scenes.heartbeat(1)[:1]:
            s.show(f)
        cells, sizes = p.codes(), []
        for f, sec in scenes.heartbeat(2)[1:11]:
            n = s.bytes_sent
            s.show(f)
            expect(self, p, f)
            self.assertEqual(p.codes(), cells)
            sizes.append((s.bytes_sent - n, sec))
        for n, sec in sizes:
            self.assertLess(n * 90e-6, 0.035)               # on the bus for a fraction of the step
            self.assertGreaterEqual(sec, 0.1)
        self.assertTrue(50 <= 60 / sum(s for _, s in scenes.BEAT) <= 65)


class Directing(unittest.TestCase):
    def run_for(self, d, s=None, seconds=600, director=None, change=None, t0=1000.0):
        director = director or lcd.Director(random.Random(3), greet=False)
        now, seen = t0, []
        while now < t0 + seconds:
            if change:
                change(now - t0, d)
            frame, light, wait = director.tick(d, lcd.settings(s or {}), now)
            name = director.scene_name or director.page
            if not seen or seen[-1][1] != name:
                seen.append((now - t0, name, shown(frame), light))
            now += max(0.05, wait)
        return seen, director

    def test_rotation(self):
        seen, _ = self.run_for(lcd.demo("home", NOW), {"personality": False}, 900)
        names = [n for _, n, _, _ in seen]
        self.assertEqual(set(names), set(pages.PAGES) - {"voyage", "trip"})
        self.assertGreater(names.count("environment"), names.count("mesh"))
        moving, _ = self.run_for(lcd.demo("voyage", NOW), {"personality": False}, 900)
        m = [n for _, n, _, _ in moving]
        self.assertGreater(m.count("voyage"), m.count("health"))
        self.assertGreater(m.count("navigation"), names.count("navigation"))
        self.assertTrue(set(pages.PAGES) <= set(m))                            # nothing starves

    def test_settings_are_followed(self):
        seen, _ = self.run_for(lcd.demo("home", NOW), {"personality": False, "pages": ["time", "power"], "seconds": 10, "durations": {"time": 30}}, 200)
        self.assertEqual([(round(b[0] - a[0]), a[1]) for a, b in zip(seen, seen[1:])][:4], [(30, "time"), (10, "power")] * 2)
        seen, _ = self.run_for(lcd.demo("home", NOW), {"personality": False, "mode": "fixed", "page": "power"}, 200)
        self.assertEqual({n for _, n, _, _ in seen}, {"power"})
        seen, _ = self.run_for(lcd.demo("bare", NOW), {"personality": False, "pages": ["voyage"]}, 60)
        self.assertEqual({n for _, n, _, _ in seen}, {"warning", "overview"})
        bad = lcd.settings({"enabled": "yes", "seconds": 1, "pages": ["nope", 3], "night_from": "25:00", "heart": "always", "durations": {"time": 9999, "x": 5}})
        self.assertEqual(bad, dict(lcd.DEFAULTS, pages=["overview"]))
        self.assertFalse(lcd.settings(None)["enabled"])

    def test_heart_is_rare(self):
        for setting, low, high in (("often", 16, 32), ("sometimes", 5, 11), ("rare", 1, 3), ("off", 0, 0)):
            with self.subTest(setting):
                d, hearts = lcd.demo("home", NOW), 0
                director, s = lcd.Director(random.Random(9), greet=False), lcd.settings({"heart": setting, "seconds": 60})
                now, was = 0.0, None
                while now < 8 * 3600:
                    _, _, wait = director.tick(d, s, now)
                    hearts += director.scene_name == "heart" != was
                    was, now = director.scene_name, now + (wait if director.scene else 60.0)
                self.assertTrue(low <= hearts <= high, hearts)

    def beating(self):
        d, director = lcd.demo("home", NOW), lcd.Director(random.Random(1), greet=False)
        director.tick(d, lcd.settings({}), 0.0)
        director.next_heart = 1.0
        frame, *_ = director.tick(d, lcd.settings({}), 50.0)
        self.assertEqual(director.scene_name, "heart")
        return d, director

    def test_everything_serious_interrupts_the_heart(self):
        def ups(**kw):
            return lambda d: d["status"]["ups"].update(kw)
        cases = {
            "EMERGENCY": lambda d: d.update(mode="emergency"), "CRITICALLY": ups(alert={"level": "critical"}), "BATTERY LOW": ups(alert={"level": "low"}),
            "Shutting down soon": ups(autoshutdown={"mode": "enabled", "state": "pending"}),
            "SHUTTING DOWN": ups(autoshutdown={"mode": "enabled", "state": "triggered"}),
            "SENSOR BOARD": lambda d: d["esp"].update(connected=False), "SERVICE DOWN": lambda d: d["status"]["services"].update(nginx=False),
            "STATUS UNKNOWN": lambda d: d.update(status=None),
            "WEATHER ALERT": lambda d: d["alerts"]["items"][0].update(severity="Severe"),
            "TEMP PROBES": lambda d: d["esp"]["sensors"]["ds18b20"]["probes"]["a"].update(ok=False),
        }
        for words, change in cases.items():
            with self.subTest(words):
                d, director = self.beating()
                change(d)
                p, s = rig()
                s.show(scenes.heart("full"))
                frame, light, _ = director.tick(d, lcd.settings({}), 50.3)         # the very next tick
                self.assertIn(words, shown(frame))
                s.show(frame)
                expect(self, p, frame)                                            # and nothing of the heart is left
        d, director = self.beating()
        d["status"]["power"]["undervoltage_now"] = True
        self.assertNotEqual(shown(director.tick(d, lcd.settings({"uv_mode": "strict"}), 50.3)[0]), shown(scenes.heart("small")))
        self.assertIsNone(director.scene)

    def test_critical_holds_the_screen_and_warning_shares_it(self):
        d = lcd.demo("home", NOW)
        d["status"]["ups"]["alert"]["level"] = "critical"
        seen, _ = self.run_for(d, seconds=300)
        self.assertEqual(len(seen), 1)
        d = lcd.demo("home", NOW)
        d["esp"]["connected"] = False
        seen, _ = self.run_for(d, {"personality": True}, 1800)
        names = [n for _, n, _, _ in seen]
        early = [n for t, n, _, _ in seen if t < 500]
        late = [n for t, n, _, _ in seen if t > 800]
        self.assertTrue(0.4 < early.count("warning") / len(early) < 0.6)
        self.assertTrue(0.15 < late.count("warning") / len(late) < 0.35)
        self.assertFalse(set(names) & set(scenes.GREETINGS))

    def test_warning_leaves_when_solved(self):
        def change(t, d):
            d["esp"]["connected"] = not 100 < t < 200
        seen, _ = self.run_for(lcd.demo("home", NOW), {"personality": False}, 400, change=change)
        at = [t for t, n, _, _ in seen if n == "warning"]
        self.assertTrue(100 < at[0] < 102)
        self.assertLess(at[-1], 200)

    def test_wording_and_order_agree_with_the_oled(self):
        try:
            import piratebox_oled_daemon as oled
        except ImportError as exc:
            self.skipTest(str(exc))
        for auto in ({}, *({"mode": m, "state": st, "dry_run": dry, "trigger_kind": k} for m in ("enabled", "disabled") for st in ("monitoring", "pending", "triggered")
                           for dry in (True, False) for k in (None, "test"))):
            for level in ("normal", "low", "critical"):
                d = lcd.demo("home", NOW)
                d["status"]["ups"] |= {"autoshutdown": auto, "alert": {"level": level}}
                a, (kind, rows) = oled.compute_ups_warning_text(d["status"], False), pages.urgent(d)
                want = {None: None, "SHUTTING DOWN": "shutdown", "LOW BATT: SHUTDOWN": "critical", "BATTERY CRITICAL": "critical", "BATTERY LOW": "warning"}[a]
                self.assertEqual(kind, want, (auto, level))
        for change in ({}, {"connected": False}, {"stale": True}, {"reason": "no_export", "connected": False}, {"capabilities": []}):
            for probes in (None, {}, {k: {"ok": True, "value": 1.0} for k in "abcde"}, {k: {"ok": k != "a", "value": 1.0} for k in "abcde"}):
                d = lcd.demo("home", NOW)
                d["esp"] |= change
                d["esp"]["sensors"]["ds18b20"]["probes"] = probes
                got = pages.urgent(d)[1]
                want = oled.compute_hardware_warning_text(d["esp"], d["probe_roms"])
                self.assertEqual(None if got is None else got[0].strip(), {None: None, "ESP32 SUPERVISOR": "! SENSOR BOARD !", "SENSOR BUS": "! TEMP PROBES !"}[want], (change, probes))

    def test_milestones(self):
        d = lcd.demo("home", NOW)
        d["prog"]["history"] = [{"ts": 1, "kind": "level_up", "label": "Reached level 2"}]

        def change(t, d):
            if t > 100 and len(d["prog"]["history"]) == 1:
                d["prog"]["history"] += [{"ts": 2, "kind": "achievement", "label": "Small Crowd"}]
            d["prog"]["ship"]["voyage"] = {"n": 13} if 200 < t < 400 else None
        seen, _ = self.run_for(d, {"heart": "off"}, 600, change=change)
        names = [(round(t), n) for t, n, _, _ in seen if n in ("level-up", "achievement", "voyage")]
        self.assertEqual([n for _, n in names], ["achievement", "voyage", "voyage"])       # old news is no news
        self.assertTrue(100 < names[0][0] < 112 and 200 < names[1][0] < 212 and 400 < names[2][0] < 412)

    def test_light(self):
        at = lambda h, m=0: lcd.demo("home", time.mktime((2026, 12, 18, h, m, 0, 0, 0, -1)))  # noqa: E731
        light = lambda d, s, director=None, now=0.0: (director or lcd.Director()).light(d, lcd.settings(s), now, pages.urgent(d)[0])[0]  # noqa: E731
        night = {"night": True}
        self.assertEqual([light(at(h), night) for h in (21, 22, 3, 7)], [True, False, False, True])
        self.assertTrue(light(at(23), night | {"backlight": "on"}))
        self.assertFalse(light(at(12), {"backlight": "off"}))
        d = at(23)
        d["mode"] = "emergency"
        self.assertTrue(light(d, night))
        self.assertFalse(light(d, {"stealth": True}))
        d = at(12)
        d["status"]["ups"]["alert"]["level"] = "critical"
        self.assertTrue(light(d, {}))
        self.assertFalse(light(d, {"stealth": True}))
        d["status"]["ups"]["alert"]["level"] = "low"
        self.assertFalse(light(d, {}))
        self.assertTrue(light(d, {"saver": False}))
        director, d, old = lcd.Director(), at(12), {"uv_mode": "strict", "hold_5v": 60}
        d["status"]["power"]["undervoltage_now"] = True
        self.assertFalse(light(d, old, director, 0.0))
        d["status"]["power"]["undervoltage_now"] = False
        self.assertFalse(light(d, old, director, 59.0))
        self.assertEqual(director.light_in_s, 1.0)
        self.assertTrue(light(d, old, director, 60.0))
        self.assertIsNone(director.light_in_s)

    def test_light_and_the_5_volts(self):
        def run(dips, until, s=None, level=None, mode="normal"):
            """Strict mode: as it was before there were modes. Dips as (from, to); -> [(second, on), ...] at every change."""
            director, out = lcd.Director(), []
            d = lcd.demo("home", NOW)
            d["mode"], d["status"]["ups"]["alert"]["level"] = mode, level or "normal"
            s, urgent = lcd.settings({"uv_mode": "strict", "hold_5v": 60} | (s or {})), pages.urgent(d)[0]
            for t in range(until):
                d["status"]["power"]["undervoltage_now"] = any(a <= t < b for a, b in dips)
                on = director.light(d, s, float(t), urgent)[0]
                if not out or out[-1][1] != on:
                    out.append((t, on))
            return out
        self.assertEqual(run([(100, 130)], 400), [(0, True), (100, False), (189, True)])      # 60 s after the last low report
        self.assertEqual(run([(100, 130)], 400, {"hold_5v": 20}), [(0, True), (100, False), (149, True)])
        self.assertEqual(run([(100, 130)], 400, {"uv_mode": "off"}), [(0, True)])
        self.assertEqual(run([(100, 130)], 400, {"saver": False})[1], (100, False))           # independent
        self.assertEqual(run([], 10, {"uv_mode": "off"}, "low"), [(0, False)])
        self.assertEqual(run([(100, 130)], 400, {"saver": False, "uv_mode": "off"}, "low"), [(0, True)])
        self.assertEqual(run([(100, 130)], 400, level="critical"), [(0, True)])               # those two outrank it
        self.assertEqual(run([(100, 130)], 400, mode="emergency"), [(0, True)])
        self.assertEqual(run([(100, 130)], 400, {"stealth": True}), [(0, False)])
        self.assertEqual(run([(100, 130), (170, 180)], 400), [(0, True), (100, False), (239, True)])     # healthy means without a break
        blink = run([(t, t + 5) for t in range(0, 3600, 90)], 3600)                           # a dip every 90 s for an hour
        self.assertLessEqual(len(blink), 4, blink)
        calm = run([(t, t + 5) for t in range(100, 3700, 400)], 3700)                         # every 400 s: no lengthening
        self.assertEqual({b[0] - a[0] for a, b in zip(calm[1::2], calm[2::2])}, {64})
        worst = [run([(t, t + 1) for t in range(0, 3600, gap)], 3600) for gap in range(30, 400, 13)]
        self.assertLessEqual(max(len(w) for w in worst), 2 * 3600 // 180 + 2)                 # on and off at most every three minutes
        self.assertEqual(run([(0, 1), (70, 71), (200, 201), (450, 451)], 900, {"hold_5v": 1800}), [(0, False)])

    def test_light_settings(self):
        self.assertEqual([lcd.settings({"hold_5v": v})["hold_5v"] for v in (10, 1800, 9, 1801, "60", True, None, 90.0)], [10, 1800, 20, 20, 20, 20, 20, 20])
        old = lcd.settings({"enabled": True, "saver": True})          # a file from before the two were separate
        self.assertEqual((old["saver"], old["uv_mode"], old["hold_5v"]), (True, "adaptive", 20))


class Service(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.file = os.path.join(self.dir.name, "lcd.json")
        self.state = os.path.join(self.dir.name, "state.json")
        self.asked = os.path.join(self.dir.name, "heart.json")
        for name, value in (("SETTINGS", self.file), ("ASKED", self.asked)):
            self.addCleanup(setattr, lcd, name, getattr(lcd, name))
            setattr(lcd, name, value)
        self.t, self.opened = 1000.0, []
        self.sim = panel.SimPanel()
        self.sim.close = lambda: None
        self.data = lcd.demo("home", NOW)

    def daemon(self, conf="approved=yes"):
        def factory():
            self.opened.append(self.t)
            return self.sim
        lcd.log.setLevel("CRITICAL")
        d = lcd.Daemon(lcd.Hardware(conf), factory, lambda: self.t, lambda motion: self.data, sleep=self.sim.sleep, state=self.state, guard=lcd.power.Guard())
        d.director.greet = False
        return d

    def put(self, **s):
        with open(self.file + "x", "w") as f:
            json.dump(s, f)
        os.replace(self.file + "x", self.file)

    def spin(self, d, seconds):
        end = self.t + seconds
        while self.t < end:
            self.t += max(0.05, d.step())

    def test_off_unless_both_say_yes(self):
        for conf, s in (("", {"enabled": True}), ("approved=no", {"enabled": True}), ("approved=yes", {"enabled": False}), ("approved=yes", None)):
            if s is None:
                os.remove(self.file)
            else:
                self.put(**s)
            self.spin(self.daemon(conf), 60)
        self.assertEqual(self.opened, [])

    def test_absent_lcd_is_asked_less_and_less(self):
        self.put(enabled=True)
        self.sim.fail = True
        d = self.daemon()
        self.spin(d, 3600)
        gaps = [round(b - a) for a, b in zip(self.opened, self.opened[1:])]
        self.assertLessEqual(len(self.opened), 18)
        self.assertEqual(sorted(gaps), gaps)
        self.assertGreaterEqual(gaps[-1], 300)
        self.assertEqual(json.load(open(self.state))["state"], "not connected")

    def test_unplug_and_return(self):
        self.put(enabled=True, personality=False)
        d = self.daemon()
        self.spin(d, 30)
        self.assertTrue(self.sim.display and self.sim.backlight)
        self.sim.fail = True
        self.spin(d, 60)
        self.assertIsNone(d.screen)
        self.sim.fail = False
        self.sim.power_on()
        self.spin(d, 70)
        self.assertEqual(d.connects, 2)
        self.assertEqual(self.sim.faults, [])
        self.assertEqual(json.load(open(self.state))["state"], "showing")
        want = panel.lines(*d.director._screens(self.data, d.director.page)[(d.director.visits[d.director.page] - 1) % len(d.director._screens(self.data, d.director.page))])
        expect(self, self.sim, want)

    def test_short_power_dip(self):
        self.put(enabled=True, personality=False)
        d = self.daemon()
        self.spin(d, 20)
        self.sim.power_on()                      # answers, but shows nonsense
        self.spin(d, 8)
        self.assertTrue(self.sim.display)
        self.assertEqual(d.errors, 0)
        self.assertEqual(self.sim.faults, [])

    def test_the_report_says_when_the_light_returns(self):
        self.put(enabled=True, personality=False, uv_mode="strict", hold_5v=60)
        d = self.daemon()
        self.spin(d, 20)
        self.assertIsNone(json.load(open(self.state))["light_at"])
        self.data = copy.deepcopy(self.data)
        self.data["status"]["power"]["undervoltage_now"] = True
        self.spin(d, 4)
        st = json.load(open(self.state))                             # at once, not at the next ten seconds
        self.assertEqual(st["dark_because"], "5 V supply was low")
        self.assertAlmostEqual(st["light_at"] - time.time(), 60, delta=3)
        self.assertFalse(self.sim.backlight)
        before = d.screen.bytes_sent
        self.data["status"]["power"]["undervoltage_now"] = False
        self.spin(d, 50)
        self.assertFalse(self.sim.backlight)
        self.assertGreater(d.screen.bytes_sent, before)              # dark, but up to date
        self.spin(d, 15)
        self.assertTrue(self.sim.backlight)
        self.assertIsNone(json.load(open(self.state))["dark_because"])

    def test_the_light_pin_reads_low(self):
        """The real backpack (2026-12-18): sent 0x08, read 0x00."""
        self.put(enabled=True, personality=False)
        self.sim.light_reads_low = True
        d = self.daemon()
        starts = []
        self.spin(d, 3)
        start = d.screen.start
        d.screen.start = lambda **k: (starts.append(k), start(**k))
        self.spin(d, 60)
        self.assertEqual((starts, d.screen.can_verify), ([], True))     # nothing was set up again
        self.sim.power_on()
        self.spin(d, 8)
        self.assertEqual(len(starts), 1)                                # a real loss of power still shows
        self.assertTrue(self.sim.display)

    def test_a_board_that_cannot_be_read_back(self):
        self.put(enabled=True, personality=False)
        self.sim.read = lambda: 0x5A
        d = self.daemon()
        self.spin(d, 120)
        self.assertFalse(d.screen.can_verify)
        self.assertEqual(d.errors, 0)

    def test_warning_does_not_wait_for_a_greeting(self):
        self.put(enabled=True)
        d = self.daemon()
        d.director.greet = True                          # a card of 4 seconds, then the heart
        for delay in (0.5, 3.0, 4.6):
            with self.subTest(delay):
                self.data = lcd.demo("home", NOW)
                d.director.greet, d.director.page_until, d.director.scene = True, 0, None
                self.t += 60
                d.d_at = -1e9
                start = self.t
                self.spin(d, delay)
                self.assertEqual(d.director.scene_name, "hello")
                self.data = copy.deepcopy(self.data)
                self.data["status"]["ups"]["alert"]["level"] = "critical"
                changed = self.t
                while "CRITICALLY" not in "".join(self.sim.text()):
                    self.t += d.step()
                    self.assertLessEqual(self.t - changed, 2.0)
                self.assertGreater(self.t, start)

    def test_the_heart_on_request(self):
        self.put(enabled=True, personality=False, heart="off")
        lcd.write_state({"at": time.time() - 3600}, self.asked)     # long ago: not now
        d = self.daemon()
        self.spin(d, 20)
        self.assertNotEqual(d.director.scene_name, "heart")
        self.assertEqual(lcd.main(["heart"]), 0)
        self.spin(d, 2)
        self.assertEqual(d.director.scene_name, "heart")
        self.assertIn(tuple(self.sim.cgram[:8]), [tuple(g) for p in scenes.POSES for g in scenes.heart(p).glyphs.values()])
        self.spin(d, 12)
        self.assertNotEqual(d.director.scene_name, "heart")         # once, then the pages again
        self.spin(d, 60)
        self.assertNotEqual(d.director.scene_name, "heart")
        self.data = copy.deepcopy(self.data)
        self.data["status"]["ups"]["alert"]["level"] = "critical"
        lcd.write_state({"at": time.time()}, self.asked)
        self.spin(d, 4)
        self.assertIn("CRITICALLY", "".join(self.sim.text()))       # a warning goes first
        self.assertEqual(self.sim.faults, [])

    def test_switch_off_leaves_it_dark_and_empty(self):
        self.put(enabled=True)
        d = self.daemon()
        self.spin(d, 20)
        self.put(enabled=False)
        self.spin(d, 10)
        self.assertEqual(self.sim.text(), [" " * 20] * 4)
        self.assertFalse(self.sim.backlight)
        self.put(enabled=True)
        self.spin(d, 10)
        self.assertTrue(self.sim.backlight)
        d.close(farewell=True)
        self.assertEqual(self.sim.text(), [" " * 20] * 4)
        self.assertFalse(self.sim.backlight)

    def test_strange_reports_do_not_stop_the_service(self):
        self.put(enabled=True)
        d, waits = self.daemon(), []
        d.gather = lambda motion: {}

        def wait(s):
            waits.append(s)
            if len(waits) >= 3:
                d.stop.set()
        d.wait = wait
        d.run()
        self.assertEqual(waits, [30.0] * 3)

    def test_hardware_file(self):
        hw = lcd.Hardware("# c\napproved = yes\naddress=0x3F # A type\npinmap=mjkdz\nbacklight_active=low\n")
        self.assertEqual((hw.approved, hw.address, hw.bl_high), (True, 0x3F, False))
        self.assertFalse(lcd.Hardware("").approved)
        for bad in ("approved=maybe", "address=0x43", "address=0x68", "address=27q", "bus=1", "pinmap=x", "hello"):
            with self.assertRaises(ValueError):
                lcd.Hardware(bad)
        self.assertEqual(lcd.BUS, 7)                 # bus 1 carries battery monitor, clock and OLED

    def test_example_files(self):
        with open(os.path.join(ROOT, "etc/piratebox/lcd.conf")) as f:
            self.assertFalse(lcd.Hardware(f.read()).approved)
        with open(os.path.join(ROOT, "etc/systemd/system/piratebox-lcd.service")) as f:
            unit = f.read()
        self.assertIn("DeviceAllow=/dev/i2c-7 rw", unit)
        self.assertNotRegex(unit, r"i2c-1\b|char-i2c")


class Preview(unittest.TestCase):
    def test_answers(self):
        for what in lcd.catalogue():
            for source in KINDS:
                a = lcd.answer({"what": what, "data": source})
                self.assertTrue(a["ok"] and a["demo"] and a["steps"], (what, source))
                for step in a["steps"]:
                    self.assertEqual((len(step["p"]["cells"]), len(step["p"]["cgram"])), (80, 8))
        self.assertFalse(lcd.answer({"what": "../x"})["ok"])
        self.assertTrue(lcd.answer({"what": "state"})["ok"])

    def test_motion_needs_a_private_connection(self):
        asked = []
        old = pages.gather
        pages.gather = lambda motion: asked.append(motion) or lcd.demo("home", NOW)
        try:
            lcd.answer({"what": "navigation", "data": "live", "settings": {"motion": "show"}})
            lcd.answer({"what": "navigation", "data": "live", "settings": {"motion": "show"}, "motion_allowed": True})
        finally:
            pages.gather = old
        self.assertEqual(asked, ["hide", "show"])

    def test_single_file(self):
        with tempfile.TemporaryDirectory() as t:
            lcd.html(t + "/p.html")
            with open(t + "/p.html") as f:
                page = f.read()
        self.assertNotRegex(page, r'(src|href)="')          # needs nothing else


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Voyage Computer accounting (docs/VOYAGE-COMPUTER.md), with simulated
journeys in temporary files only. Run: python3 tools/test_trip.py"""
import json
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
import journey_sim as sim  # noqa: E402
import piratebox_gnss as gnss  # noqa: E402
import piratebox_rpg as rpg  # noqa: E402
import piratebox_trip as trip  # noqa: E402

W0 = 1797500000.0                       # wall clock when the monotonic clock read 0


class Rig:
    """The supervisor's loop in miniature, on temporary files."""
    def __init__(self, case, seed=1, **journey):
        self.dir = tempfile.TemporaryDirectory()
        case.addCleanup(self.dir.cleanup)
        self.p = {k: os.path.join(self.dir.name, k) for k in ("path", "request", "voyage", "status", "counts")}
        self.j = sim.Journey(seed=seed, **journey)
        self.w0, self.boot, self.n = W0, "a", 0
        self.climate = {"ok": True, "temp_c": 21.0, "humidity_pct": 40.0, "pressure_hpa": 1000.0}
        self.watts = None
        self.start()

    def start(self):
        self.odo = gnss.Odometer(1)
        self.c = trip.Computer(self.boot, self.j.t, self.wall, **self.p)

    @property
    def wall(self):
        return self.w0 + self.j.t

    def put(self, key, data):
        self.n += 1
        with open(self.p[key] + ".tmp", "w") as f:
            json.dump(data, f)
        os.replace(self.p[key] + ".tmp", self.p[key])

    def go(self, seconds, speed=0.0, **k):
        for t, fix, used, pressure in self.j.go(seconds, speed, **k):
            if self.watts is not None and int(t) % 30 == 0:
                src, w = self.watts
                self.put("status", {"generated_at": self.wall, "ups": {"monitor": "AVAILABLE", "inferred": {"power_source": src},
                                    "derived": {"battery_power_w": w}, "calibration": {"provisional": True}}})
            self.c.tick(t, self.wall, [self.odo.update(fix, used, t, pressure)], self.climate)

    def do(self, action):
        ok, text = self.c.command(action, self.j.t, self.wall)
        return ok

    def sail(self, at, n=None, sailing=True):
        self.put("voyage", {"at": at, "n": n, "sailing": sailing})

    @property
    def s(self):
        return self.c.state


class Trips(unittest.TestCase):
    def near(self, got, want, share=0.03, plus=0):
        self.assertLessEqual(abs(got - want), want * share + plus, f"{got} is not near {want}")

    def test_drive_with_stops(self):
        r = Rig(self)
        r.go(60)
        r.do("start")
        d0 = r.j.dist
        for _ in range(8):
            r.go(90, 14)
            r.go(40)
        t = r.s["trip"]
        self.near(t["dist"], r.j.dist - d0)
        self.near(t["elapsed"], 1040, 0, 4)
        self.near(t["moving"] + t["stopped"], 1040, 0, 4)
        self.near(t["moving"], r.j.moving, 0.05)
        self.near(t["top"], 14, 0.05)

    def test_parked_trip_stays_at_zero(self):
        r = Rig(self, pos_sd=8, speed_sd=0.4)
        r.do("start")
        r.go(2 * 3600)
        t = r.s["trip"]
        self.assertEqual([t[k] for k in ("dist", "up", "down", "top", "moving")], [0] * 5)
        self.assertEqual(len(t["profile"]["points"]), 1)

    def test_signal_loss_is_time_without_distance(self):
        r = Rig(self)
        r.do("start")
        r.go(300, 20)
        before = r.s["trip"]["dist"]
        r.go(300, 20, bad="lost")
        self.near(r.s["trip"]["dist"], before, 0, 1)
        r.go(300, 20)
        t = r.s["trip"]
        self.near(t["elapsed"] - t["moving"] - t["stopped"], 300, 0, 12)
        self.near(t["dist"], 12000, 0.03)

    def test_pause_resume_reset_end(self):
        r = Rig(self)
        self.assertFalse(r.do("pause") or r.do("resume") or r.do("end") or r.do("reset"))
        r.do("start")
        self.assertFalse(r.do("start"))
        r.go(120, 10)
        r.do("pause")
        held = json.dumps(r.s["trip"])
        r.go(120, 10)
        self.assertEqual(json.dumps(r.s["trip"]), held)
        r.do("resume")
        r.go(120, 10)
        self.near(r.s["trip"]["dist"], 2400, 0.05)
        self.near(r.s["trip"]["elapsed"], 240, 0, 4)
        r.do("reset")
        self.assertEqual((r.s["trip"]["dist"], r.s["trips"]), (0, []))
        r.go(10)
        r.do("end")
        self.assertEqual(r.s["trips"], [])               # a mis-tap is not a record
        r.do("start")
        r.go(120, 10)
        r.do("end")
        self.assertEqual((len(r.s["trips"]), r.s["trip"]), (1, None))

    def test_requests_from_the_admin_page(self):
        r = Rig(self)
        r.put("request", {"id": "ab" * 8, "action": "start", "at": r.wall - 600})
        r.go(4)
        self.assertIsNone(r.s["trip"])                    # old
        for bad in ({"id": "../x", "action": "start"}, {"id": "cd" * 8, "action": "rm"}, {"id": 5}):
            r.put("request", {"at": r.wall, **bad})
            r.go(4)
            self.assertIsNone(r.s["trip"])
        r.put("request", {"id": "ef" * 8, "action": "start", "at": r.wall})
        r.go(4)
        self.assertEqual((r.s["trip"] is not None, r.c.ack["id"], r.c.ack["ok"]), (True, "ef" * 8, True))
        r.do("end")
        r.start()                                         # the same file, seen again after a restart
        r.go(4)
        self.assertIsNone(r.s["trip"])

    def test_service_restart(self):
        r = Rig(self)
        r.do("start")
        r.go(300, 15)
        r.c.save(r.j.t, r.wall)
        before = dict(r.s["trip"])
        r.j.t += 40
        r.start()
        self.assertEqual(r.s["trip"]["dist"], before["dist"])
        self.near(r.s["trip"]["elapsed"], before["elapsed"] + 40, 0, 1)
        self.assertEqual(r.s["trip"]["interruptions"], 0)

    def test_power_off(self):
        for hours, kept in ((2, True), (20, False)):
            r = Rig(self)
            r.do("start")
            r.go(600, 15)
            r.c.save(r.j.t, r.wall)
            before, ended = dict(r.s["trip"]), int(r.wall)
            r.w0, r.j.t, r.j.pressure, r.boot = r.wall + hours * 3600 - 30, 30.0, None, "b"
            r.start()
            t = r.s["trip"] if kept else r.s["trips"][0]
            self.near(t["elapsed"], before["elapsed"], 0, 1)   # time switched off is not travel time
            self.near(t["dist"], before["dist"], 0, 1)
            self.assertEqual(t["interruptions"], 1)
            if not kept:
                self.assertEqual((r.s["trip"], t["ended"], t["how"]), (None, ended, "switched off"))

    def test_damaged_file(self):
        r = Rig(self)
        r.do("start")
        r.go(300, 15)
        r.c.save(r.j.t, r.wall)
        r.c.save(r.j.t, r.wall)
        dist = r.s["trip"]["dist"]
        for junk in ("", "{", "[]", '{"v":1}', json.dumps({**r.s, "trip": {"id": 1}}), json.dumps({**r.s, "life": {"dist": "x"}})):
            with open(r.p["path"], "w") as f:
                f.write(junk)
            with open(r.p["path"] + ".previous", "w") as f:
                json.dump({**r.s, "last": {"wall": 1, "mono": 1, "boot": "a"}}, f)
            r.start()
            self.assertEqual(r.s["trip"]["dist"], dist)
            self.assertTrue(os.path.exists(r.p["path"] + ".damaged"))
        for p in (r.p["path"], r.p["path"] + ".previous"):
            with open(p, "w") as f:
                f.write("junk")
        r.start()
        self.assertIsNone(r.s["trip"])

    def test_private_and_bounded(self):
        r = Rig(self)
        r.do("start")
        r.sail(5, 1)
        r.go(3600, 30, grade=0.005, bend=0.1)
        for m in (r.s["trip"], r.s["voyage"]):
            self.assertLessEqual(len(m["profile"]["points"]), trip.PROFILE_POINTS)
            self.assertGreater(len(m["profile"]["points"]), trip.PROFILE_POINTS / 2 - 2)
        for _ in range(40):
            r.do("end")
            r.do("start")
            r.s["trip"]["elapsed"] = 100.0
            r.s["trip"]["profile"]["points"] = [[i * 50, 1234.5] for i in range(120)]
        self.assertEqual(len(r.s["trips"]), trip.TRIPS_KEPT)
        self.assertLessEqual(len(r.s["trips"][-1]["profile"]["points"]), trip.PROFILE_KEPT + 1)
        self.assertEqual(os.stat(r.p["path"]).st_mode & 0o777, 0o640)
        with open(r.p["path"]) as f:
            text = f.read()
        self.assertLess(len(text), 100_000)
        text += json.dumps(r.c.view()) + r.c.log_json()
        self.assertFalse(re.search(r'"(lat|lon|course|heading|position|anchor)', text))
        # the simulated place is 0 N 20 W
        self.assertFalse(re.search(r"-?(19\.9|20\.0)\d{3}", text))

    def test_writes_are_rare(self):
        r = Rig(self)
        saves = []
        save = r.c.save
        r.c.save = lambda m, w: (saves.append(m), save(m, w))
        r.go(3600)
        self.assertEqual(saves, [])                       # nothing running, nothing moving
        r.do("start")
        saves.clear()
        r.go(3600)
        self.assertLessEqual(len(saves), 7)
        saves.clear()
        r.go(1800, 20)
        self.assertLessEqual(len(saves), 31)

    def test_clear_leaves_nothing_behind(self):
        r = Rig(self)
        r.do("start")
        r.go(300, 15)
        r.do("end")
        r.do("clear")
        self.assertEqual((r.s["trips"], r.s["records"], r.s["life"]["dist"]), ([], {}, 0))
        for p in os.listdir(r.dir.name):
            if p.startswith("path"):
                with open(os.path.join(r.dir.name, p)) as f:
                    self.assertEqual(json.load(f)["trips"], [])

    def test_energy_only_from_the_battery(self):
        r = Rig(self)
        r.watts = ("external", 2.0)
        r.do("start")
        r.go(600)
        self.assertEqual(r.s["trip"]["wh"], 0)
        self.assertGreater(r.s["trip"]["external_s"], 500)
        r.watts = ("battery", -6.0)
        r.go(3600)
        self.near(r.s["trip"]["wh"], 6, 0.03)
        self.assertTrue(r.s["trip"]["provisional"])
        r.watts = None                                    # readings stop: nothing is assumed
        wh = r.s["trip"]["wh"]
        r.go(600)
        self.assertEqual(r.s["trip"]["wh"], wh)

    def test_environment_and_mesh(self):
        r = Rig(self)
        r.do("start")
        r.go(20)
        r.climate = {"ok": True, "temp_c": 30.0, "humidity_pct": 20.0, "pressure_hpa": 900.0}
        r.go(20)
        r.climate = {"ok": False, "temp_c": 99.0}
        r.put("counts", {"trip_nodes": {str(r.s["trip"]["id"]): 4, "999": 50}})
        r.go(20)
        self.assertEqual(r.s["trip"]["env"], {"t": [21, 30], "h": [20, 40], "p": [900, 1000]})
        self.assertEqual(r.s["trip"]["mesh"], 4)
        nodes = [{"heard_live": 50}, {"heard_live": 100}, {"heard_live": None}, {}, {"heard_live": 200}]
        self.assertEqual(rpg.nodes_since(nodes, [{"id": 7, "started": 100}]), {"7": 2})


class Voyages(unittest.TestCase):
    def test_follows_progression(self):
        r = Rig(self)
        r.go(60)
        self.assertIsNone(r.s["voyage"])
        r.sail(500)
        r.go(300, 15)
        r.sail(500, 3)
        r.go(300, 15)
        r.sail(500, 3, sailing=False)                     # in port
        held = r.s["voyage"]["elapsed"]
        r.go(300)
        self.assertLess(r.s["voyage"]["elapsed"] - held, 4)
        r.sail(500, 3)
        r.go(60, 15)
        os.unlink(r.p["voyage"])                          # its daemon restarts
        r.go(60)
        self.assertTrue(r.s["voyage"]["paused"])
        r.sail(500, 3)
        r.go(60)
        r.sail(None)
        r.go(4)
        self.assertEqual((r.s["voyage"], len(r.s["voyages"]), r.s["voyages"][0]["n"]), (None, 1, 3))
        self.assertGreater(r.s["voyages"][0]["dist"], 8500)

    def test_false_start_is_not_kept(self):
        r = Rig(self)
        r.sail(500)
        r.go(120, 15)
        r.sail(None)
        r.go(4)
        self.assertEqual((r.s["voyage"], r.s["voyages"]), (None, []))

    def test_trip_and_voyage_are_separate_and_add_nothing_to_progression(self):
        a, b = Rig(self, seed=4), Rig(self, seed=4)
        b.sail(500, 1)
        for i in range(6):
            a.go(120, 15)
            b.do("start")
            b.go(120, 15)
            b.do("end" if i % 2 else "reset")
        self.assertEqual((a.odo.metres, a.odo.climb), (b.odo.metres, b.odo.climb))   # all Progression ever sees
        self.assertEqual(a.s["life"]["dist"], b.s["life"]["dist"])                   # counted once
        self.near = Trips.near.__get__(self)
        self.near(b.s["voyage"]["dist"], b.odo.metres, 0.02)


class VoyageNote(unittest.TestCase):
    def test_matches_progression(self):
        import itertools
        import piratebox_oled_daemon as oled
        import piratebox_progression as prog
        with tempfile.TemporaryDirectory() as d:
            oled.VOYAGE_FILE = os.path.join(d, "voyage.json")
            state = prog._default_state()
            for voyage in [None] + [{"at": 1234.5, "n": 2, "port": a, "moored": b, "dark": c} for a, b, c in itertools.product((0, 9), repeat=3)]:
                state["rpg"]["voyage"] = voyage
                oled.publish_voyage(state)
                with open(oled.VOYAGE_FILE) as f:
                    note = json.load(f)
                self.assertEqual(note["sailing"], bool(rpg.under_way(state)), voyage)
                self.assertEqual((note["at"], note["n"]), (None, None) if voyage is None else (1234, 2))
            self.assertEqual(os.stat(oled.VOYAGE_FILE).st_mode & 0o777, 0o640)
            written = os.stat(oled.VOYAGE_FILE).st_mtime_ns
            oled.publish_voyage(state)
            self.assertEqual(os.stat(oled.VOYAGE_FILE).st_mtime_ns, written)      # only on change


class Accuracy(unittest.TestCase):
    """The filter against journeys whose truth is known."""
    def drive(self, *legs, **k):
        out = []
        for seed in (11, 12):
            j = sim.Journey(seed=seed, **k)
            o = gnss.Odometer(1)
            out.append((sim.run(o, *[j.go(*a, **kw) for a, kw in legs]), j, o))
        return out

    def test_walk(self):
        for r, j, _ in self.drive(((1200, 1.3), {"bend": 0.3})):
            self.assertAlmostEqual(r["dist"], j.dist, delta=j.dist * 0.03)
            self.assertLess(r["top"], 2)

    def test_stop_and_go_loses_nothing(self):
        for r, j, _ in self.drive(*[leg for _ in range(20) for leg in (((16, 4), {}), ((24, 0), {}))]):
            self.assertAlmostEqual(r["dist"], j.dist, delta=j.dist * 0.05)

    def test_mountain(self):
        for r, j, _ in self.drive(((1200, 14), {"grade": 0.036}), ((300, 0), {}), ((1200, 14), {"grade": -0.036})):
            self.assertAlmostEqual(r["up"], j.up, delta=j.up * 0.1)
            self.assertAlmostEqual(r["down"], j.down, delta=j.down * 0.1)

    def test_flat_road_and_weather_make_no_hills(self):
        for r, _, _ in self.drive(((3600, 20), {}), weather_hpa_h=3):
            self.assertLess(r["up"] + r["down"], 40)

    def test_weather_while_parked(self):
        for r, _, _ in self.drive(((4 * 3600, 0), {}), weather_hpa_h=5):
            self.assertEqual(r["up"] + r["down"] + r["dist"], 0)

    def test_without_pressure(self):
        for r, j, o in self.drive(((1200, 14), {"grade": 0.03}), baro=False):
            self.assertAlmostEqual(r["up"], j.up, delta=j.up * 0.12)
            self.assertFalse(o.altimeter.fused)

    def test_one_wrong_reading_makes_no_record(self):
        bad = ({"speed_ms": 90.0}, {"lat": 0.5}, {"alt_m": 4000.0})
        for b in bad:
            for r, j, _ in self.drive(((200, 10), {}), ((2, 10), {"bad": b}), ((200, 10), {})):
                self.assertLess(r["top"], 11, b)
                self.assertLessEqual(r["dist"], j.dist * 1.02, b)
                self.assertLess(r["up"], 15, b)

    def test_no_course_and_no_speed_at_rest(self):
        t = gnss.Tracker(1)
        j = sim.Journey(seed=3)
        for when, fix, used, p in list(j.go(60)) + list(j.go(60, 10)):
            t.odometer.update(fix, used, when, p)
            t.last_fix = fix
            if when == 1060:
                self.assertEqual((t.instruments("fix")["speed_ms"], t.instruments("fix")["course_deg"]), (0.0, None))
        self.assertAlmostEqual(t.instruments("fix")["speed_ms"], 10, delta=1)
        self.assertIsNotNone(t.instruments("fix")["course_deg"])
        self.assertIsNone(t.instruments("stale"))


class SmallDisplays(unittest.TestCase):
    def test_lcd(self):
        m = {**trip.new_meter(1, "trip", 1), "dist": 1234567.0, "elapsed": 400000.0, "moving": 399000.0, "up": 12345.0}
        for trips in (None, {}, {"trip": m, "now": {"speed_ms": 100.0, "course_deg": 359.9, "alt_m": -430.0}},
                      {"voyage": {**m, "kind": "voyage", "n": 2, "paused": True}}):
            for u in trip.UNITS:
                lines = trip.lcd_lines(trips, u)
                self.assertEqual([len(x) for x in lines], [20] * 4)
                self.assertTrue(all(x.isascii() for x in lines))

    def test_units(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "u")
            self.assertEqual((trip.units("F", p), trip.units("C", p)), ("imperial", "metric"))
            with open(p, "w") as f:
                f.write('{"unit":"nautical"}')
            self.assertEqual(trip.units("F", p), "nautical")


if __name__ == "__main__":
    unittest.main()

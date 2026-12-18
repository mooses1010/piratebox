#!/usr/bin/env python3
"""piratebox_clock.py (docs/TIMEKEEPING.md): satellite measurement, the gate in
front of chronyd, source decision, RTC health - and what a moving system clock
does to trips and XP. Simulated throughout; no clock is ever set."""
import calendar
import json
import os
import random
import shutil
import socket
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import piratebox_clock as pc  # noqa: E402
import piratebox_esp32_supervisor as sup  # noqa: E402
import piratebox_gnss as gnss  # noqa: E402

T0 = calendar.timegm((2027, 3, 14, 9, 59, 50))        # ten seconds before DST starts in Los Angeles


def msg(sat, latency=0.3, **over):
    """As the ESP32 builds it at satellite time `sat`; the sentence follows its pulse by `latency`."""
    s = int(sat // 1)
    named = s if sat - s >= latency else s - 1
    return {"state": "fix", "utc_ok": True, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(named)),
            "utc_age_ms": int((sat - named - latency) * 1000), "pps": {"n": 9, "age_ms": int((sat - s) * 1000), "int_us": 1000002}, **over}


class Second(unittest.TestCase):
    def test_every_phase_gives_the_true_time(self):
        for latency in (0.05, 0.3, 0.8):
            for i in range(400):
                sat = T0 + 3600 * i + i / 400
                got, why = pc.satellite_second(msg(sat, latency))
                if why == "unclear":
                    self.assertLess(min(abs((sat % 1) - latency), 1 - latency), 0.06)
                    continue
                self.assertIsNone(why, (latency, i))
                self.assertLessEqual(abs(got - sat), 0.0011)

    def test_midnight_new_year_and_leap_day(self):
        for when in ((2026, 12, 31, 23, 59, 59), (2028, 2, 28, 23, 59, 59), (2028, 2, 29, 23, 59, 59)):
            sat = calendar.timegm(when) + 1.15
            self.assertAlmostEqual(pc.satellite_second(msg(sat))[0], sat, delta=0.0011)

    def test_refused(self):
        good = msg(T0 + .5)
        for why, over in (("searching", {"state": "search"}), ("searching", {"utc_ok": False}), ("no_pulse", {"pps": {}}),
                          ("no_pulse", {"pps": {"n": 1, "age_ms": 5}}), ("no_pulse", {"pps": {"n": 9, "age_ms": 2500, "int_us": 1000000}}),
                          ("no_pulse", {"pps": {"n": 9, "age_ms": 200, "int_us": 2000000}}), ("no_pulse", {"pps": {**good["pps"], "noisy": True}}),
                          ("no_pulse", {"pps": "x"}), ("no_time", {"utc": None}), ("no_time", {"utc": "2027-02-30T00:00:00Z"}),
                          ("no_time", {"utc": "2026-12-31T23:59:60Z"}), ("no_time", {"utc_age_ms": 4000}),
                          ("bad_date", {"utc": "2007-05-01T00:00:00Z"}), ("bad_date", {"utc": "1980-01-06T00:00:00Z"}), ("bad_date", {"utc": "2079-01-01T00:00:00Z"})):
            with self.subTest(over):
                self.assertEqual(pc.satellite_second({**good, **over}), (None, why))


class Lines(unittest.TestCase):
    def test_round_start_is_found_behind_queued_lines(self):
        t, lt = pc.LineTimer(), 100.0
        self.assertAlmostEqual(t.built(60, lt + 60 * t.byte_s), lt, places=6)
        end = lt + 560 * t.byte_s
        self.assertAlmostEqual(t.built(500, end), lt, places=6)                 # directly behind
        self.assertAlmostEqual(t.built(500, lt + 2 + 500 * t.byte_s), lt + 2, places=6)     # next round


class Gate(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(self.s.close)
        self.s.bind(self.dir + "/s")
        self.s.setblocking(False)
        self.synced = False
        self.st = pc.SatelliteTime(self.dir + "/s", synced=lambda: self.synced)
        self.mono, self.true = 1000.0, T0

    def got(self):
        out = []
        while True:
            try:
                out.append(struct.unpack("@qqdiiii", self.s.recv(100)))
            except BlockingIOError:
                return out

    def run_for(self, n, ahead=0.0, jitter=0.004, **over):
        """`ahead`: satellite time minus system time."""
        rnd = random.Random(1)
        for _ in range(n):
            self.mono += 2.013
            self.true += 2.013
            late = rnd.uniform(0, jitter)
            self.st.message(msg(self.true, **over), self.mono + late, self.true - ahead + 0.05, self.mono + 0.05)

    def test_good_time_is_passed_on(self):
        self.run_for(20, ahead=0.120)
        self.assertEqual(self.st.state, "good")
        self.assertAlmostEqual(self.st.offset, 0.118, delta=0.004)
        out = self.got()
        self.assertGreaterEqual(len(out), 12)
        sec, usec, offset, pulse, leap, pad, magic = out[-1]
        self.assertEqual((pulse, leap, pad, magic), (0, 0, 0, 0x534F434B))
        self.assertTrue(0 <= usec < 10 ** 6)
        self.assertAlmostEqual(sec + usec / 1e6 + offset, self.true, delta=0.01)
        pub = self.st.public(self.mono, True)
        self.assertEqual((pub["state"], pub["feeding"]), ("good", True))
        self.assertGreaterEqual(pub["uncertainty_ms"], 25)
        self.assertEqual(self.st.public(self.mono + 9, True)["state"], "no_receiver")
        self.assertEqual(self.st.public(self.mono, False)["state"], "no_receiver")

    def test_first_fix_may_correct_a_wrong_rtc(self):
        self.run_for(20, ahead=86400 * 400)
        self.assertEqual(self.st.state, "good")
        self.assertTrue(self.got())

    def test_verified_clock_is_not_dragged_away(self):
        self.synced = True
        self.run_for(3)
        self.got()
        self.synced = False
        self.run_for(20, ahead=3.0)
        self.assertEqual(self.st.state, "disagrees")
        self.assertEqual(self.got(), [])
        self.assertAlmostEqual(self.st.public(self.mono, True)["offset_ms"], 3000, delta=10)

    def test_drift_since_last_verified_is_allowed_for(self):
        self.synced = True
        self.run_for(1)
        self.synced = False
        self.mono += 86400 * 3                      # three days coasting
        self.true += 86400 * 3
        self.run_for(20, ahead=3.0)
        self.assertEqual(self.st.state, "good")

    def test_restarted_supervisor_remembers_the_verified_clock(self):
        f = self.dir + "/status.json"
        up = round(time.monotonic() - 5, 1)
        for block, want in (({"clock": {"verified_at_uptime": up}}, up), ({"clock": {"verified_at_uptime": up + 1e6}}, None), ({"clock": None}, None), ({}, None)):
            with open(f, "w") as h:
                json.dump({"time_source": block}, h)
            self.assertEqual(pc.last_verified(f), want)
        self.assertIsNone(pc.last_verified(self.dir + "/none"))

    def test_loss_and_return(self):
        self.run_for(10)
        self.run_for(2, pps={"n": 9, "age_ms": 5000, "int_us": 1000000})
        self.assertEqual((self.st.state, self.st.feeding, self.st.offset), ("no_pulse", False, None))
        self.got()
        self.run_for(3)
        self.assertEqual(self.st.state, "settling")
        self.assertEqual(self.got(), [])
        self.run_for(4)
        self.assertEqual(self.st.state, "good")

    def test_erratic_measurements_are_not_passed_on(self):
        self.run_for(30, jitter=0.5)
        self.assertEqual(self.got(), [])
        self.assertEqual(self.st.state, "settling")

    def test_one_delayed_line_is_dropped(self):
        self.run_for(10)
        self.got()
        self.mono += 2
        self.true += 2
        self.st.message(msg(self.true), self.mono + 0.15, self.true + 0.2, self.mono + 0.2)
        self.assertEqual((self.st.state, self.got()), ("good", []))

    def test_system_clock_step_starts_over(self):
        self.run_for(10)
        self.got()
        self.run_for(2, ahead=0.9)
        self.assertEqual((self.st.state, self.got()), ("settling", []))

    def test_no_chronyd_is_harmless(self):
        self.st.path = self.dir + "/nobody"
        self.run_for(10)
        self.assertEqual((self.st.state, self.st.feeding), ("good", False))

    def test_export_carries_no_position(self):
        tracker = gnss.Tracker(0)
        m = {"v": 1, "t": "gnss", **msg(self.true), "fix": {"q": 1, "dim": 3, "lat": 12.345678, "lon": 98.765432, "age_ms": 1}}
        tracker.message(m, self.mono, self.true)
        self.st.message(m, self.mono, self.true, self.mono)
        state = {**sup.fresh_state(), "connected": True, "caps": ["gnss"]}
        text = json.dumps(sup.build_export(state, self.true, gnss=tracker.public(self.mono, True), clock=self.st.public(self.mono, True)))
        self.assertIn('"clock": {"state"', text)
        for secret in ("12.34", "98.76", '"lat"', '"lon"'):
            self.assertNotIn(secret, text)


NTP = "^,{use},162.159.200.1,3,7,{reach},{last},0.000012,0.000012,0.009\n"
SAT = "#,{use},GNSS,0,4,{reach},{last},-0.0041,-0.0041,0.026\n"
TRACK = "A29FC801,162.159.200.1,4,1797592765.1,-0.000003,0.0001,0.0002,-6.8,0.01,0.3,0.018,0.004,128,Normal\n"
TRACK_SAT = "474E5353,GNSS,1,1797592765.1,0.004,0.0001,0.0002,-6.8,0.01,0.3,0.05,0.004,16,Normal\n"
TRACK_NONE = "00000000,,0,0.000000000,0,0,0,0,0,0,1,1,0,Not synchronised\n"


class Decide(unittest.TestCase):
    def d(self, sources, tracking, rtc=True):
        return pc.decide("chrony", pc.parse_sources(sources), pc.parse_tracking(tracking), True, rtc)

    def test_sources(self):
        n, s = lambda **k: NTP.format(**{"use": "*", "reach": 377, "last": 30, **k}), lambda **k: SAT.format(**{"use": "-", "reach": 377, "last": 12, **k})
        self.assertEqual(self.d(n() + s(), TRACK), "network")
        self.assertEqual(self.d(n(use="?", reach=0, last=4000) + s(use="*"), TRACK_SAT), "satellite")
        self.assertEqual(self.d(n(use="?", reach=0) + s(use="?", reach=0), TRACK_SAT), "holdover")
        self.assertEqual(self.d(n(last=3000) + s(use="?", reach=0), TRACK), "holdover")       # selected, but silent for long
        self.assertEqual(self.d(n(use="x") + s(use="x"), TRACK), "holdover")                  # two sources, no majority
        self.assertEqual(self.d(n(use="?", reach=0), TRACK_NONE), "rtc")
        self.assertEqual(self.d("", TRACK_NONE, rtc=False), "unsynchronized")

    def test_sign_and_units(self):
        self.assertEqual(pc.parse_sources(SAT.format(use="*", reach=377, last=1))[0]["offset_ms"], 4.1)
        t = pc.parse_tracking(TRACK)
        self.assertEqual((t["offset_ms"], t["error_ms"], t["freq_ppm"], t["kind"]), (-0.003, 13.0, -6.8, "network"))

    def test_garbage(self):
        for text in (None, "", "x", "506 Cannot talk to daemon", "^,*,a\n", ",,,,,,,,,,,,,,\n"):
            self.assertEqual(pc.parse_sources(text), [])
        self.assertIsNone(pc.parse_tracking("506 Cannot talk to daemon"))

    def test_before_chrony_timesyncd_is_still_understood(self):
        seen = {"ever": True, "kind": "network"}
        self.assertEqual(pc.decide("timesyncd", [], seen, True, True), "network")
        self.assertEqual(pc.decide("timesyncd", [], seen, False, True), "holdover")
        self.assertEqual(pc.decide("timesyncd", [], {"ever": False}, False, True), "rtc")


class Rtc(unittest.TestCase):
    """A made-up RTC in a temporary directory and a made-up clock."""
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.wall, self.up, self.ahead, self.ticks = float(T0), 60.0, 0.0, True
        os.mkdir(self.dir + "/rtc0")
        self.put("hctosys", "1")
        self.service = ("chrony", [], {"ever": False})
        self.log = "rtc-ds1307 1-0068: registered as rtc0"
        self.boot = "aaaaaaaa-1"
        real = pc._read
        read = lambda p: str(int((self.wall if self.ticks else T0) + self.ahead)) if p.endswith("since_epoch") and os.path.isdir(self.dir + "/rtc0") else real(p)
        for p in (mock.patch.object(pc, "RTC", self.dir + "/rtc0"), mock.patch.object(pc, "_read", read), mock.patch.object(pc, "boot_id", lambda: self.boot),
                  mock.patch.object(pc, "service_state", lambda: self.service), mock.patch.object(pc, "kernel_synchronized", lambda: False),
                  mock.patch.object(pc, "_run", lambda *a: self.log), mock.patch.object(pc.time, "time", lambda: self.wall),
                  mock.patch.object(pc.time, "monotonic", lambda: self.up), mock.patch.object(pc.time, "clock_gettime", lambda c: self.up),
                  mock.patch.object(pc, "measure_rtc", lambda: pc_measure(self.dir + "/rtc0", lambda: self.wall, self.wait))):
            p.start()
            self.addCleanup(p.stop)

    def put(self, name, text):
        with open(f"{self.dir}/rtc0/{name}", "w") as f:
            f.write(text)

    def wait(self, s):
        self.wall += s
        self.up += s

    def status(self):
        return pc.status(self.dir + "/boot.json", self.dir + "/lib/state.json")

    def test_comparison(self):
        for ahead in (0.0, 0.3, -0.3, 12.25, -86400.0):
            self.ahead = ahead
            self.assertAlmostEqual(pc.measure_rtc(), ahead, delta=0.011)
        self.ticks = False
        self.assertIsNone(pc.measure_rtc())

    def test_rtc_boot_then_first_synchronization_reveals_its_error(self):
        true_ahead = 2.5                          # the RTC, and so the clock, starts 2.5 s fast
        pc.mark_boot(self.dir + "/boot.json")
        s = self.status()
        self.assertEqual((s["source"], s["synchronized"], s["rtc"]["boot_error_s"], s["rtc"]["health"]), ("rtc", False, None, "good"))
        self.wait(40)
        self.wall -= true_ahead                   # chronyd steps the clock at boot
        self.service = ("chrony", pc.parse_sources(NTP.format(use="*", reach=17, last=2)), {**pc.parse_tracking(TRACK), "ref_time": self.wall})
        s = self.status()
        self.assertEqual((s["source"], s["rtc"]["boot_error_s"], s["last_sync"]["network"]), ("network", 2.5, int(self.wall)))
        self.service = ("chrony", [], self.service[2])
        self.wait(600)
        s = self.status()
        self.assertEqual((s["source"], s["since_verified_s"]), ("holdover", 600))
        self.boot, self.up = "bbbbbbbb-2", 20.0   # off and on again: last sync is remembered
        self.service = ("chrony", [], {"ever": False})
        s = self.status()
        self.assertEqual((s["source"], s["since_verified_s"], s["rtc"]["boots"], s["rtc"]["worst_boot_error_s"]), ("rtc", None, 2, 2.5))
        self.assertIsNotNone(s["last_sync"]["network"])

    def test_health(self):
        self.assertEqual(self.status()["rtc"]["health"], "good")
        self.boot, self.log = "b-2", "rtc-ds1307 1-0068: SET TIME!\nrtc-ds1307 1-0068: registered as rtc0"
        s = self.status()["rtc"]
        self.assertEqual((s["health"], s["flag_this_boot"], s["flagged_boots"], s["boots"]), ("watch", True, 1, 2))
        self.ahead = -86400 * 365 * 30
        self.boot = "b-3"
        s = self.status()
        self.assertEqual((s["rtc"]["health"], s["source"]), ("wrong", "unsynchronized"))
        shutil.rmtree(self.dir + "/rtc0")
        s = self.status()
        self.assertEqual((s["rtc"]["health"], s["rtc"]["present"], s["source"]), ("absent", False, "unsynchronized"))

    def test_writes_to_the_card_are_rare(self):
        self.service = ("chrony", pc.parse_sources(NTP.format(use="*", reach=377, last=2)), pc.parse_tracking(TRACK))
        saves, real = [], pc._save
        with mock.patch.object(pc, "_save", lambda p, d: (saves.append(p), real(p, d))):
            for _ in range(2880):                  # a day of 30 s runs
                self.wait(30)
                self.service[2]["ref_time"] = self.wall
                with mock.patch.object(pc, "measure_rtc", lambda: 0.0):
                    self.status()
        self.assertLessEqual(sum("/lib/" in p for p in saves), 6)

    def test_power_flag(self):
        self.assertIs(pc.power_flag("rtc-ds1307 1-0068: SET TIME!\nrtc-ds1307 1-0068: registered as rtc0"), True)
        self.assertIs(pc.power_flag("rtc-ds1307 1-0068: registered as rtc0"), False)
        self.assertIsNone(pc.power_flag(""))
        self.assertIsNone(pc.power_flag(None))


pc_measure = pc.measure_rtc


class Readers(unittest.TestCase):
    """Trips and XP while the wall clock is moved about."""
    def test_trip_times_ignore_clock_steps(self):
        import piratebox_trip as trip
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        mono, wall = 5000.0, float(T0)
        c = trip.Computer("boot", mono, wall, path=d + "/t", request=d + "/r", voyage=d + "/v", status=d + "/s", counts=d + "/c")
        c.command("start", mono, wall)
        for i in range(60):
            mono, wall = mono + 10, wall + 10
            wall += {10: 3600, 20: -7200, 30: -0.4, 40: 86400}.get(i, 0)
            c.tick(mono, wall, [])
        m = c.state["trip"]
        self.assertEqual(round(m["elapsed"]), 600)

    def test_satellite_steps_leave_the_odometer_alone(self):
        self.assertNotIn("time.time", open(ROOT + "/piratebox_gnss.py").read())


class Texts(unittest.TestCase):
    def test_oled_line(self):
        import piratebox_oled_daemon as oled
        import piratebox_rpg as rpg
        seen = {}
        for source in ("network", "satellite", "holdover", "rtc", "unsynchronized"):
            for since in (None, 59, 5000, 90000, 9e6):
                for health in ("good", "watch", "wrong"):
                    text = oled.time_source_text({"rtc_detected": True, "clock": {"source": source, "since_verified_s": since, "rtc": {"health": health}}})
                    self.assertLessEqual(len(text), 24, text)
                    seen.setdefault(source, text)
        self.assertEqual(seen, {"network": "Net time, synced", "satellite": "GNSS time, synced", "holdover": "Holdover",
                                "rtc": "RTC, unconfirmed", "unsynchronized": "TIME UNCONFIRMED"})
        self.assertEqual(oled.time_source_text({"rtc_detected": True, "ntp_synchronized": True, "clock": None}), "RTC, NTP-synced")
        for source, known in (("holdover", True), ("rtc", True), ("satellite", True), ("unsynchronized", False)):
            self.assertIs(rpg.time_known({"rtc_detected": True, "clock": {"source": source}}), known)
        self.assertTrue(rpg.time_known({"rtc_detected": True, "clock": None}))


if __name__ == "__main__":
    unittest.main()

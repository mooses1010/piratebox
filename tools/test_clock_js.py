#!/usr/bin/env python3
"""Runs the real clock.js (Time & Date) against the PHP that renders the page:
both must print the same line for the same instant. Also DST, midnight,
year-end. Run: python3 tools/test_clock_js.py"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import jsdom_lite  # noqa: E402

KEYS = ["local24", "local12", "utc", "isoLocal", "isoUtc", "date", "weekday", "doy", "unix", "zone", "uptime", "sat"]
PHP = """require '%s/var/www/html/includes/clock.php'; $o = [];
foreach (json_decode($argv[1]) as [$t, $z]) { $s = piratebox_fieldtools_now_snapshot($t, $z);
$o[] = ['offsets' => piratebox_clock_offsets($z, $t - 5), 'want' => ['local24' => $s['local_24h'], 'local12' => $s['local_12h'], 'utc' => $s['utc_24h'], 'isoLocal' => $s['iso8601_local'],
'isoUtc' => $s['iso8601_utc'], 'date' => $s['date_long'], 'weekday' => $s['weekday'], 'doy' => $s['day_of_year'] . ' of ' . $s['days_in_year'], 'unix' => (string) $s['unix'], 'zone' => $s['tz_abbr'] . ', ' . $s['offset_str']]]; }
echo json_encode($o);""" % ROOT
LA = "America/Los_Angeles"
CASES = [(1797593000, LA), (1805018399, LA), (1805018400, LA), (1793523599, LA), (1793523600, LA), (1798790399, LA), (1798790400, LA), (1798761600, "UTC"),
         (1835452800, "Asia/Kolkata"), (1798700000, "Australia/Lord_Howe"), (1798700000, "America/St_Johns"), (1867000000, "Pacific/Kiritimati")]


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class Ticking(unittest.TestCase):
    def page(self, base):
        js = jsdom_lite.JS()
        js.run("""var g = document.createElement('div'); g.id = 'time-now'; g.setAttribute('id', 'time-now'); document.body.appendChild(g);
            %s.forEach(function (k) { var e = document.createElement('span'); e.setAttribute('data-time', k); g.appendChild(e); });
            var b = document.createElement('script'); b.id = 'time-boot'; b.setAttribute('id', 'time-boot'); b.textContent = %s; document.body.appendChild(b);
            window.T = 1000; window.performance = { now: function () { return window.T; } }; performance = window.performance;
            window.Q = []; setTimeout = window.setTimeout = function (f, ms) { window.Q = [f, ms]; return 1; }; setInterval = window.setInterval = function () { return 1; };"""
               % (json.dumps(KEYS), json.dumps(json.dumps(base))))
        js.run((ROOT / "var/www/html/public/assets/clock.js").read_text(encoding="utf-8"))
        return js

    def lines(self, js):
        return json.loads(js.run("JSON.stringify(Array.prototype.reduce.call(document.querySelectorAll('[data-time]'), function (o, e) { o[e.getAttribute('data-time')] = e.textContent; return o; }, {}))"))

    def test_same_as_the_server_for_every_zone_and_rollover(self):
        out = json.loads(subprocess.run(["php", "-r", PHP, json.dumps(CASES)], capture_output=True, text=True, check=True).stdout)
        for (t, zone), o in zip(CASES, out):
            with self.subTest(t=t, zone=zone):
                # The page was loaded four seconds before the instant and has ticked since.
                js = self.page({"now_ms": (t - 4) * 1000 + 250, "offsets": o["offsets"], "sat_offset_ms": None, "uptime_s": 3595, "cards": {}})
                js.run("window.T += 4100; window.Q[0]();")
                got = self.lines(js)
                self.assertEqual({k: got[k] for k in o["want"]}, o["want"])
                self.assertEqual(got["uptime"], "59m" if 3595 + 4.1 < 3600 else "1h 0m")

    def test_everything_ticks_together_on_the_second(self):
        js = self.page({"now_ms": 1797593000400, "offsets": [[1797593000, -28800, "PST"]], "sat_offset_ms": 61000, "uptime_s": 10, "cards": {}})
        self.assertAlmostEqual(float(js.run("String(window.Q[1])")), 605, delta=1)
        a = self.lines(js)
        js.run("window.T += 605; window.Q[0]();")
        b = self.lines(js)
        for k in ("local24", "local12", "utc", "isoLocal", "isoUtc", "unix", "sat"):
            self.assertNotEqual(a[k], b[k], k)
        self.assertEqual(b["sat"], "2026-12-18 11:24:22 UTC")

    def test_visitor_clock_is_not_used(self):
        src = (ROOT / "var/www/html/public/assets/clock.js").read_text(encoding="utf-8")
        self.assertNotIn("new Date()", src)
        for local in ("getHours(", "getDate(", "getTimezoneOffset"):
            self.assertNotIn(local, src)


if __name__ == "__main__":
    unittest.main()

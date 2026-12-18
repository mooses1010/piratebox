#!/usr/bin/env python3
"""Runs the real trip.js (dial, elevation profile) and the Live Display's
Voyage Computer screen. Run: python3 tools/test_trip_js.py"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import jsdom_lite  # noqa: E402

WEB = ROOT / "var/www/html/public"
METER = {"id": 1, "kind": "trip", "n": None, "paused": False, "dist": 98765, "elapsed": 7384, "moving": 6500, "stopped": 800, "coverage": 0.988,
         "wh": 12.3, "wh_per_km": 0.12, "mesh": 17, "temp": [18.4, 31.6], "humidity": [22, 48]}
MOTION = {"top": 31.77, "avg": 13.5, "avg_moving": 15.19, "up": 1357, "down": 1246, "hi": 1876, "lo": 432,
          "profile": [[0, 433.5], [50000, 1876.2], [98000, 999.9]], "pressure": [811, 963]}
NOW = {"speed_ms": 21.37, "course_deg": 271, "alt_m": 1234, "alt_by": "satellites and pressure"}
FULL = {"unit": "metric", "temp_unit": "C", "fix": True, "now": NOW, "meters": [{**METER, **MOTION}]}
BASIC = {**FULL, "now": None, "meters": [METER]}


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class PageScript(unittest.TestCase):
    def page(self, view):
        js = jsdom_lite.JS()
        js.run(f"window.BOOT = {json.dumps(view)};")
        js.run("""
function mk(tag, id) { var e = document.createElement(tag); if (id) { e.id = id; e.setAttribute('id', id); } return e; }
var root = mk('section', 'trip'); root.setAttribute('data-feed', '/x'); document.body.appendChild(root);
root.appendChild(mk('p', 'trip-note')); root.appendChild(mk('div', 'trip-dial'));
var f = mk('figure', 'prof'); f.setAttribute('data-profile', 'trip'); root.appendChild(f);
var b = mk('script', 'trip-boot'); b.textContent = JSON.stringify(window.BOOT); root.appendChild(b);""")
        js.run((WEB / "assets/trip.js").read_text(encoding="utf-8"))
        return js

    def test_dial_and_profile(self):
        js = self.page(FULL)
        self.assertIn("rotate(271)", js.run("Array.prototype.map.call(document.getElementById('trip-dial').querySelectorAll('path'), function (p) { return p.getAttribute('transform'); }).join()"))
        text = js.run("document.getElementById('prof').textContent")
        self.assertIn("98.0 km", text)
        self.assertIn(" m", text)
        self.assertNotIn("NaN", text)

    def test_no_needle_at_rest(self):
        js = self.page({**FULL, "now": {**NOW, "course_deg": None}})
        self.assertIn("no course", js.run("document.getElementById('trip-dial').textContent"))
        self.assertEqual(js.run("String(document.getElementById('trip-dial').querySelectorAll('.trip-dial-needle').length)"), "0")

    def test_flat_road_stays_flat(self):
        js = self.page({**FULL, "meters": [{**METER, **MOTION, "profile": [[0, 100], [500, 101], [1000, 100]]}]})
        d = js.run("document.getElementById('prof').querySelector('.trip-line').getAttribute('d')")
        ys = [float(p.split()[1]) for p in d[1:].split("L")]
        self.assertLess(max(ys) - min(ys), 10)

    def test_short_profile(self):
        self.assertIn("appears once", self.page({**FULL, "meters": [{**METER, **MOTION, "profile": [[0, 5]]}]}).run("document.getElementById('prof').textContent"))


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class LiveDisplay(unittest.TestCase):
    def render(self, view):
        s = (WEB / "display/display.js").read_text(encoding="utf-8")
        cut = s.index("    // System ----")
        js = jsdom_lite.JS()
        js.run("window.PIRATEBOX_LD_NODES={};window.PIRATEBOX_LD_LANG='en';window.PIRATEBOX_THEMES=[];")
        js.run(s[:cut] + "    function loadSeen() { return {}; }\n    window.T = function (t) { data = { trip: t, meta: { temp_unit: 'C' } }; return R.voyage(); };\n}());")
        return js.run(f"T({json.dumps(view)}).textContent")

    def test_everything(self):
        text = self.render(FULL)
        for want in ("77 km/h", "98.8 km", "2:03", "271°", "1234 m", "≈1357 m", "Elevation over distance", "≈0.12 Wh per km", "17", "18 to 32°C", "never shown"):
            self.assertIn(want, text)
        self.assertIn("48 mph", self.render({**FULL, "unit": "imperial"}))
        self.assertIn("42 kn", self.render({**FULL, "unit": "nautical"}))

    def test_without_the_motion_permission(self):
        text = self.render(BASIC)
        self.assertIn("98.8 km", text)
        for no in ("speed", "Speed", "Altitude", "Elevation", "Climbed", "Course"):
            self.assertNotIn(no, text)

    def test_every_state_is_clean(self):
        bare = {**MOTION, **{k: None for k in ("top", "avg", "avg_moving", "hi", "lo", "pressure")}, "up": 0, "down": 0, "profile": []}
        none = {"speed_ms": None, "course_deg": None, "alt_m": None, "alt_by": None}
        for v in ({**FULL, "meters": []}, {**FULL, "fix": False, "now": none}, {**FULL, "now": {**NOW, "course_deg": None, "speed_ms": 0}},
                  {**FULL, "meters": [{**METER, **bare, "dist": 0, "coverage": None, "wh": None, "wh_per_km": None, "mesh": None, "temp": None}]},
                  {**FULL, "meters": [{**METER, **MOTION, "kind": "voyage", "n": 4, "paused": True}]}):
            text = self.render(v)
            for junk in ("NaN", "null", "undefined"):
                self.assertNotIn(junk, text)
        self.assertIn("not reporting", self.render(None))
        self.assertIn("only while moving", self.render({**FULL, "now": {**NOW, "course_deg": None}}))
        self.assertIn("No satellite fix", self.render({**FULL, "fix": False, "now": none}))


if __name__ == "__main__":
    unittest.main()

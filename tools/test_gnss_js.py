#!/usr/bin/env python3
"""Runs the real gnss.js (sky plot, map, tables) and the Live Display
Navigation screen. Run: python3 tools/test_gnss_js.py"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import jsdom_lite  # noqa: E402

WEB = ROOT / "var/www/html/public"
VIEW = {"state": "fix", "state_text": "3D satellite fix", "hint": "Position and altitude are being measured.", "used": 9, "tracked": 11, "in_view": 13,
        "accuracy_m": 3, "utc": "2026-12-18T07:00:00Z", "utc_confirmed": True, "pps_text": "Steady, once a second", "talking": True,
        "systems": [{"name": "GPS", "in_view": 8, "tracked": 7, "used": 6, "cn0_avg": 35, "cn0_max": 44}], "motion": None}
SKY = [{"sys": "GPS", "id": 5, "el": 90, "az": 0, "cn0": 42, "used": True}, {"sys": "Galileo", "id": 7, "el": 0, "az": 90, "cn0": 20, "used": False},
       {"sys": "BeiDou", "id": 9, "el": 45, "az": 180, "cn0": 0, "used": False}, {"sys": "GPS", "id": 1, "el": None, "az": None, "cn0": 0, "used": False}]
PAGE = """
function mk(tag, id) { var e = document.createElement(tag); if (id) { e.id = id; e.setAttribute('id', id); } return e; }
var root = mk('div', 'gnss'); root.setAttribute('data-feed', '/x'); document.body.appendChild(root);
['gnss-state', 'gnss-hint', 'gnss-motion', 'gnss-motion-h', 'gnss-systems', 'gnss-sky', 'gnss-map', 'gnss-map-note'].forEach(function (i) {
    if (window.NOPOS && /sky|map/.test(i)) return; root.appendChild(mk('div', i)); });
var c = mk('span'); c.setAttribute('data-gnss', 'used'); root.appendChild(c);
var b = mk('script', 'gnss-boot'); b.textContent = JSON.stringify(window.BOOT); root.appendChild(b);
"""


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class PageScript(unittest.TestCase):
    def page(self, view, no_position=False):
        js = jsdom_lite.JS()
        js.run(f"window.NOPOS = {json.dumps(no_position)}; window.BOOT = {json.dumps(view)};")
        js.run(PAGE)
        js.run((WEB / "assets/gnss.js").read_text(encoding="utf-8"))
        return js

    def test_sky_plot(self):
        js = self.page({**VIEW, "text": {"used": "9"}, "sky": SKY, "position": None, "last_fix": None})
        text = js.run("document.getElementById('gnss-sky').textContent")
        for want in ("G5", "E7", "C9", "GPS 5: 42 dB-Hz, 90° up", "BeiDou 9: not heard"):
            self.assertIn(want, text)
        self.assertNotIn("G1", text)                            # no direction known: not drawn anywhere
        places = js.run("Array.prototype.map.call(document.getElementById('gnss-sky').querySelectorAll('g'), function (g) { return g.getAttribute('transform'); }).join(';')")
        self.assertEqual(places.replace("-0.0", "0.0"), "translate(0.0 0.0);translate(100.0 0.0);translate(0.0 50.0)")   # overhead, due east, due south
        self.assertEqual(js.run("String(document.getElementById('gnss-map').hidden)"), "true")

    def test_map_marks_the_position(self):
        js = self.page({**VIEW, "sky": [], "position": {"lat": 0.0, "lon": 10.0}, "last_fix": None})
        self.assertEqual(js.run("String(document.getElementById('gnss-map').hidden)"), "false")
        d = js.run("document.getElementById('gnss-map').querySelector('path').getAttribute('d')")
        self.assertTrue(d.startswith("M10 "), d)

    def test_status_only_page_has_neither(self):
        js = self.page({**VIEW, "text": {"used": "9"}}, no_position=True)
        self.assertIn("GPS", js.run("document.getElementById('gnss-systems').textContent"))


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class LiveDisplay(unittest.TestCase):
    def render(self, view, unit="C"):
        s = (WEB / "display/display.js").read_text(encoding="utf-8")
        cut = s.index("    // System ----")
        js = jsdom_lite.JS()
        js.run("window.PIRATEBOX_LD_NODES={};window.PIRATEBOX_LD_LANG='en';window.PIRATEBOX_THEMES=[];")
        js.run(s[:cut] + "    function loadSeen() { return {}; }\n    window.T = function (g, u) { data = { gnss: g, unit: u, generated_at: 1, clock: { tz: 'UTC' } };"
               " return R.navigation(); };\n}());")
        return js.run(f"T({json.dumps(view)}, {json.dumps(unit)}).textContent")

    def test_screen(self):
        text = self.render(VIEW)
        for want in ("3D satellite fix", "Satellites used9", "of 13 above", "07:00", "GPS", "never shown"):
            self.assertIn(want, text)
        self.assertNotIn("Ground speed", text)
        moving = {**VIEW, "motion": {"speed_ms": 20, "course_deg": 84, "course_name": "east", "alt_m": 100}}
        text = self.render(moving)
        for want in ("72 km/h", "84° east", "100 m", "not a compass"):
            self.assertIn(want, text)

    def test_searching(self):
        text = self.render({**VIEW, "state": "acquiring", "state_text": "Searching for satellites", "systems": [], "used": 0, "accuracy_m": None, "utc": None})
        self.assertIn("No satellites heard yet", text)
        self.assertNotIn("NaN", text)
        self.assertNotIn("null", text)

    def test_is_offered_only_while_the_receiver_talks(self):
        s = (WEB / "display/display.js").read_text(encoding="utf-8")
        self.assertIn("case 'navigation': return !!(data.gnss && data.gnss.talking);", s)


if __name__ == "__main__":
    unittest.main()

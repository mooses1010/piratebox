#!/usr/bin/env python3
"""Runs the real fit() from display.js on a made-up screen whose content height
follows its text size. Run: python3 tools/test_display_fit.py"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import jsdom_lite  # noqa: E402

DISPLAY = ROOT / "var/www/html/public/display"
JS_SRC = (DISPLAY / "display.js").read_text(encoding="utf-8")
CSS = (DISPLAY / "display.css").read_text(encoding="utf-8")
FIT = JS_SRC[JS_SRC.index("    var FIT_LOW"):JS_SRC.index("    // Hide the last row of the longest list")]
# need = content height at text size 20px; tight = factor once secondary lines are gone; row = height of one droppable row
STUB = """
var W = { innerWidth: 1920, innerHeight: 1080, matchMedia: function () { return { matches: SMALL }; } };
var rows = 0, writes = 0, cls = {}, vars = {}, fs = '';
var node = { clientHeight: H, scrollWidth: 0, clientWidth: 0, firstElementChild: null,
    style: { setProperty: function (k, v) { vars[k] = v; }, get fontSize() { return fs; }, set fontSize(v) { writes++; fs = v; } },
    classList: { add: function (c) { cls[c] = true; }, remove: function (c) { delete cls[c]; }, contains: function (c) { return !!cls[c]; },
                 toggle: function (c, on) { if (on) cls[c] = true; else delete cls[c]; } },
    querySelectorAll: function () { return []; },
    get scrollHeight() { return Math.max(H, (NEED * (cls['ld-tight'] ? TIGHT : 1) - rows * ROW) * (parseFloat(fs) || 20) / 20); } };
function getComputedStyle() { return { fontSize: fs || '20px' }; }
function dropRow() { if (rows >= MAXROWS) return false; rows++; return true; }
"""


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class Fit(unittest.TestCase):
    def fit(self, need, name="world", h=900, win=1080, small=False, tight=1.0, row=0, maxrows=0, then=""):
        js = jsdom_lite.JS()
        js.run(f"var NEED={need},H={h},SMALL={json.dumps(small)},TIGHT={tight},ROW={row},MAXROWS={maxrows};" + STUB +
               f"W.innerHeight={win};var run=(function(window){{{FIT};return fit;}}(W));run(node,{json.dumps(name)});{then}")
        return json.loads(js.run("JSON.stringify({px: parseFloat(fs) || 20, tight: !!cls['ld-tight'], rows: rows, vh: parseFloat(vars['--ld-vh']), "
                                 "over: node.scrollHeight - H, writes: writes})"))

    def test_too_much_content_shrinks_until_it_fits(self):
        r = self.fit(1000)
        self.assertLessEqual(r["over"], 2)
        self.assertGreater(r["px"], 17)            # no smaller than needed
        self.assertFalse(r["tight"])

    def test_sparse_screens_grow_but_not_at_4k(self):
        self.assertAlmostEqual(self.fit(300)["px"], 24, delta=0.5)
        self.assertEqual(self.fit(300, h=2011, win=2160)["px"], 20)
        self.assertAlmostEqual(self.fit(300, name="navigation")["px"], 30, delta=0.9)
        self.assertEqual(self.fit(300, small=True)["px"], 20)

    def test_secondary_lines_go_before_small_text_then_rows_then_smaller(self):
        r = self.fit(1250, tight=0.8)
        self.assertTrue(r["tight"])
        self.assertEqual(r["rows"], 0)
        r = self.fit(1400, row=100, maxrows=9)
        self.assertGreater(r["rows"], 0)
        self.assertGreaterEqual(r["px"], 16)
        self.assertLessEqual(r["over"], 2)
        r = self.fit(1400)
        self.assertLess(r["px"], 16)
        self.assertLessEqual(r["over"], 2)
        self.assertGreaterEqual(self.fit(9000)["px"], 10.5)     # never unreadable, even if it cannot fit

    def test_heights_follow_the_space_left(self):
        self.assertAlmostEqual(self.fit(300, h=1004)["vh"], 10.8)         # nothing extra: exactly 1vh
        self.assertAlmostEqual(self.fit(300, h=736)["vh"], 8.0)           # banners took a quarter

    def test_refresh_keeps_the_text_size(self):
        r = self.fit(1000, then="var before=fs;NEED=700;run(node,'world',true);if(fs!==before)throw new Error('size jumped');")
        self.assertLessEqual(r["over"], 2)
        r = self.fit(1000, then="NEED=1100;run(node,'world',true);")      # grew: must fit again
        self.assertLessEqual(r["over"], 2)

    def test_few_layout_passes(self):
        self.assertLess(self.fit(1400, tight=0.95)["writes"], 25)


class Wiring(unittest.TestCase):
    def test_runs_on_change_only(self):
        self.assertIn("new ResizeObserver(refit).observe($('ld-stage'))", JS_SRC)
        self.assertIn("fit(node, name, opts.refresh);", JS_SRC)
        self.assertNotRegex(JS_SRC, r"setInterval\([^)]*fit")

    def test_screen_sizes_do_not_use_the_window_height(self):
        for line in CSS.split("\n"):
            if re.search(r"^\.ld-(s-|wx|fc|al-|w-|world|news|mesh|env|nav|sys|cap|fs|clock|panel|rg|ach|order)", line):
                self.assertNotRegex(re.sub(r"var\(--ld-vh, 1vh\)", "", line), r"\d(d|s)?vh\b", line)

    def test_alerts_are_never_lost_silently(self):
        self.assertIn("' more ' + (off ? 'official alert' : 'notice')", JS_SRC)
        self.assertIn("if (x.scope === 'local') c.setAttribute('data-ld-keep', '1');", JS_SRC)


if __name__ == "__main__":
    unittest.main()

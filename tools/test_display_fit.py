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
VIEWS = JS_SRC[JS_SRC.index("    var VIEWS = {"):JS_SRC.index("    var S = load();")]
SCROLL = JS_SRC[JS_SRC.index("    var SCROLL_HOLD"):JS_SRC.index("    // ------------------------------------------------------------- fitting")]
FIT = JS_SRC[JS_SRC.index("    var FIT_MIN"):JS_SRC.index("    // Hide the last row of the longest list")]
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
    def fit(self, need, name="world", h=900, win=1080, small=False, tight=1.0, row=0, maxrows=0, then="", view="auto"):
        js = jsdom_lite.JS()
        js.run(f"var NEED={need},H={h},SMALL={json.dumps(small)},TIGHT={tight},ROW={row},MAXROWS={maxrows};" + STUB +
               f"W.innerHeight={win};{VIEWS}var S={{view:{json.dumps(view)}}};var run=(function(window){{{FIT};return fit;}}(W));run(node,{json.dumps(name)});{then}")
        return json.loads(js.run("JSON.stringify({px: parseFloat(fs) || 20, tight: !!cls['ld-tight'], rows: rows, vh: parseFloat(vars['--ld-vh']), "
                                 "over: node.scrollHeight - H, writes: writes})"))

    def test_too_much_content_shrinks_until_it_fits(self):
        r = self.fit(1000)
        self.assertLessEqual(r["over"], 2)
        self.assertGreater(r["px"], 17)            # no smaller than needed
        self.assertFalse(r["tight"])

    def test_sparse_screens_grow_but_not_at_4k(self):
        self.assertAlmostEqual(self.fit(300)["px"], 23, delta=0.5)
        self.assertEqual(self.fit(300, h=2011, win=2160)["px"], 20)
        self.assertAlmostEqual(self.fit(300, name="navigation")["px"], 26, delta=0.9)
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

    def test_viewing_preference_sets_how_far_text_grows(self):
        self.assertLess(self.fit(300, view="desktop")["px"], self.fit(300)["px"])
        self.assertGreater(self.fit(300, view="tv")["px"], self.fit(300)["px"] + 3)
        self.assertGreater(self.fit(300, view="tv", h=2011, win=2160)["px"], 24)
        self.assertLess(self.fit(300, name="captain")["px"], 20)              # a screen may ask for less than its base size
        r = self.fit(1400, view="tv", row=100, maxrows=9)                     # a TV gives up rows before size
        self.assertGreaterEqual(r["px"], 18.7)
        self.assertGreater(r["rows"], self.fit(1400, row=100, maxrows=9)["rows"])
        for v in ("desktop", "tv"):
            self.assertLessEqual(self.fit(1400, view=v)["over"], 2)

    def test_extra_detail_only_when_it_fits(self):
        extra = "node.querySelectorAll=function(s){return s==='.ld-extra'?[1]:[];};var add0=NEED;Object.defineProperty(node,'scrollHeight',{get:function(){return Math.max(H,(add0+(cls['ld-roomy']?300:0))*(parseFloat(fs)||20)/20);}});run(node,'news');"
        self.assertTrue(self.fit(300, name="news", then=extra + "if(!cls['ld-roomy'])throw new Error('room not used');"))
        r = self.fit(800, name="news", then=extra + "if(cls['ld-roomy'])throw new Error('does not fit');")
        self.assertLessEqual(r["over"], 2)

    def test_preference_is_stored_per_browser_and_checked(self):
        self.assertIn("if (!VIEWS[out.view]) out.view = 'auto';", JS_SRC)
        self.assertIn("view: 'auto',", JS_SRC)
        self.assertIn("* var(--ld-k, 1))", CSS)
        self.assertNotIn("view=", (DISPLAY / "index.php").read_text(encoding="utf-8"))   # never sent to the server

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


SCROLL_STUB = """
var T = 1000000, timers = {}, nextT = 1, flips = 0, paused = false, curDur = 28000, startedAt = T, REDUCED = false;
Date.now = function () { return T; };
function setInterval(f) { timers[nextT] = f; return nextT++; }
function clearInterval(i) { delete timers[i]; }
function schedule() { flips++; }
function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
function reducedMotion() { return REDUCED; }
function getComputedStyle() { return { fontSize: '20px' }; }
function body(id, full) {
    var on = {}, top = 0, b = { isConnected: true, clientHeight: 200, scrollHeight: full, classList: { toggle: function () {} }, on: on,
        getAttribute: function () { return id; }, addEventListener: function (e, f) { on[e] = f; },
        get scrollTop() { return top; }, set scrollTop(v) { v = Math.max(0, Math.min(full - 200, v)); if (v !== top) { top = v; if (on.scroll) on.scroll(); } } };
    return b;
}
function screen() { var l = [].slice.call(arguments); return { isConnected: true, querySelectorAll: function () { return l; } }; }
function run(ms) { for (var i = 0; i < ms; i += 40) { T += 40; for (var k in timers) timers[k](); } }
function count() { var n = 0; for (var k in timers) n++; return n; }
"""


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class AlertScrolling(unittest.TestCase):
    """The real scroller from display.js with a made-up clock and cards."""
    def js(self, body):
        js = jsdom_lite.JS()
        js.run(SCROLL_STUB + SCROLL + "var R = {}; function go(n, re) { prepScrollers(n, re); armScrollers(n, 28000); }" + body)
        return json.loads(js.run("JSON.stringify(R)"))

    def test_scrolls_after_a_pause_to_the_end_then_starts_over(self):
        r = self.js("var a = body('a', 400); go(screen(a)); run(3000); R.early = a.scrollTop; run(5000); R.mid = a.scrollTop;"
                    "run(18000); R.end = a.scrollTop; run(8000); R.again = a.scrollTop;")
        self.assertEqual(r["early"], 0)
        self.assertGreater(r["mid"], 20)
        self.assertEqual(r["end"], 200)
        self.assertLess(r["again"], 20)

    def test_long_text_stays_readable(self):
        r = self.js("var a = body('a', 20000); go(screen(a)); run(14000); R.y = a.scrollTop;")
        self.assertLess(r["y"], 10 * 27 * 0.61)            # at most 0.6 lines a second

    def test_using_a_card_pauses_only_that_card_then_it_resumes(self):
        r = self.js("var a = body('a', 900), b = body('b', 900); go(screen(a, b)); run(6000); a.scrollTop = 300; var b0 = b.scrollTop;"
                    "run(9000); R.held = a.scrollTop; R.other = b.scrollTop > b0; R.busy = someoneReading(); run(3000); R.after = a.scrollTop; R.idle = !someoneReading();")
        self.assertEqual(r["held"], 300)
        self.assertTrue(r["other"] and r["busy"] and r["idle"])
        self.assertGreater(r["after"], 300)

    def test_a_finger_resting_on_the_card_holds_it(self):
        r = self.js("var a = body('a', 900); go(screen(a)); run(6000); a.on.touchstart(); var y = a.scrollTop; run(30000); R.same = a.scrollTop === y; a.on.touchend(); run(12000); R.on = a.scrollTop > y;")
        self.assertTrue(r["same"] and r["on"])

    def test_the_screen_is_not_taken_from_a_reader(self):
        r = self.js("var a = body('a', 900); go(screen(a)); run(1000); a.on.wheel(); R.early = flips; run(24000); a.on.wheel(); R.late = flips; paused = true; a.on.wheel(); R.paused = flips;")
        self.assertEqual((r["early"], r["late"], r["paused"]), (0, 1, 1))

    def test_new_data_keeps_the_position_and_a_new_showing_continues(self):
        r = self.js("var a = body('a', 900); go(screen(a)); run(12000); R.y = a.scrollTop; a = body('a', 900); go(screen(body('new', 500), a), true); R.kept = a.scrollTop;"
                    "a = body('a', 900); go(screen(a)); R.next = a.scrollTop; run(80000); a = body('a', 900); go(screen(a)); R.top = a.scrollTop;")
        self.assertGreater(r["y"], 60)
        self.assertAlmostEqual(r["kept"], r["y"], delta=1)
        self.assertTrue(0 < r["next"] < r["y"])
        self.assertEqual(r["top"], 0)                       # read to the end: the next showing starts at the top

    def test_no_timer_without_need(self):
        r = self.js("go(screen(body('s', 180))); R.short = count(); go(screen(body('l', 900))); R.long = count(); go(screen(body('l', 900))); R.twice = count();"
                    "stopScrollers(); R.left = count(); REDUCED = true; go(screen(body('l', 900))); R.reduced = count();")
        self.assertEqual(r, {"short": 0, "long": 1, "twice": 1, "left": 0, "reduced": 0})


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class WeatherWords(unittest.TestCase):
    """The real standInNote() and windStat() from display.js: missing wind is
    "not reported", only a measured 0 is calm, and a kept or nearby report
    says what it stands in for."""
    SRC = JS_SRC[JS_SRC.index("    function standInNote(o) {"):JS_SRC.index("    // Forecast: one column per calendar day")]

    def run_js(self, expr):
        js = jsdom_lite.JS()
        js.run("function el(t, c, x) { return { cls: c, text: x }; }"
               "function stat(l, v, s) { return { label: l, value: v, sub: s, appendChild: function () {} }; }"
               "function speed(k) { return k + ' km/h'; } function compass(d) { return d === null ? '' : 'N'; }"
               "function fmtTime(t) { return 'T' + t; } function svgEl() { return {}; } function add(a) { return a; }"
               + self.SRC)
        return json.loads(js.run("JSON.stringify(" + expr + ")"))

    def test_missing_wind_is_not_calm(self):
        self.assertEqual(self.run_js("windStat({wind_kmh: null, wind_dir: null, gust_kmh: null})")["sub"], "not reported")
        self.assertEqual(self.run_js("windStat({wind_kmh: 0, wind_dir: null, gust_kmh: null})")["sub"], "calm")
        self.assertEqual(self.run_js("windStat({wind_kmh: 9, wind_dir: 0, gust_kmh: null})")["sub"], "N")

    def test_stand_in_notes(self):
        self.assertIsNone(self.run_js("standInNote({basis: 'latest', skipped: null})"))
        self.assertIsNone(self.run_js("standInNote({at: 5, temp_c: 1})"))      # data stored before this change: no note
        e = self.run_js("standInNote({basis: 'earlier', skipped: {station: 'Home Airport', at: 5}})")
        self.assertEqual(e["text"], "The latest report at T5 came without measurements; this is the one before it.")
        n = self.run_js("standInNote({basis: 'nearby', skipped: {station: 'Home Airport', at: 5}})")
        self.assertEqual(n["text"], "Home Airport's latest report at T5 came without measurements; this is the nearest station with a complete one.")


if __name__ == "__main__":
    unittest.main()

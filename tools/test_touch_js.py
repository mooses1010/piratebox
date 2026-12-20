#!/usr/bin/env python3
"""Runs the real panel.js and lcd.js with real answers of the LCD program: both
displays are painted, the buttons send what was touched, the live view reads.
Run: python3 tools/test_touch_js.py"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import jsdom_lite  # noqa: E402
import piratebox_lcd as lcd  # noqa: E402

JS_DIR = ROOT / "var/www/html/public/assets/lcd"
MORE = r"""
var T = 0, LATER = [], SENT = [], RECTS = 0;
var performance = { now: function () { return T; } };
setTimeout = function (f, ms) { LATER.push([T + ms, f]); return LATER.length; };
clearTimeout = function (i) { if (i) LATER[i - 1] = null; };
fetch = function (u, o) { SENT.push(o && o.body ? JSON.parse(o.body) : u); return now_({ json: function () { return JSON.parse(JSON.stringify(NEXT)); } }); };
N.prototype.getContext = function () { return { fillRect: function () { RECTS++; }, fillText: function () {} }; };
N.prototype.setPointerCapture = function () {};
N.prototype.ev = function (e, more) { (this.on[e] || []).forEach(function (f) { f(more || {}); }); };
Object.defineProperty(N.prototype, 'lastChild', { get: function () { return this.kids[this.kids.length - 1] || null; } });
Object.defineProperty(N.prototype, 'value', { get: function () { return this.val !== undefined ? this.val : this.tag === 'select' && this.kids[0] ? this.kids[0].attrs.value : ''; }, set: function (v) { this.val = v; } });
function pass(ms) { var end = T + ms; for (;;) { var i = -1; LATER.forEach(function (x, n) { if (x && x[0] <= end && (i < 0 || x[0] < LATER[i][0])) i = n; }); if (i < 0) break; var f = LATER[i]; LATER[i] = null; T = Math.max(T, f[0]); f[1](); } T = end; }
function mk(id, feed) { var e = document.createElement('div'); e.id = id; e.setAttribute('data-fetch', feed); e.setAttribute('data-token', 't'); document.body.appendChild(e); return e; }
"""


LABELS = ["BACK", "UP", "MENU", "LEFT", "OK", "RIGHT", "NO", "DOWN", "YES", "TALK", "DISPLAY", ""]


def ask(edges, until, pad=5):
    return lcd.answer({"what": "panel", "pad": pad, "data": "home", "edges": edges, "until": until, "settings": {}})


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class PanelScript(unittest.TestCase):
    def page(self, answer, ids, pad=5):
        js = jsdom_lite.JS()
        js.run(MORE)
        js.run(f"NEXT = {json.dumps(answer)}; " + " ".join(f"var {v} = mk('{i}', '/{v}'); {v}.setAttribute('data-pad', '{pad}'); {v}.setAttribute('data-labels', JSON.stringify({json.dumps(LABELS)}));" for v, i in ids.items()))
        for f in ("lcd.js", "panel.js"):
            js.run((JS_DIR / f).read_text(encoding="utf-8"))
        return js

    def errors(self, js):
        self.assertEqual(js.run("ERR.join('|')"), "")

    def test_preview(self):
        js = self.page(ask([], 0), {"p": "panel-preview"})
        self.assertEqual(js.run("p.querySelectorAll('button').length"), "9")
        self.assertIn("Menu", js.run("p.textContent"))
        self.assertIn("LCD shows:", js.run("p.querySelector('canvas').getAttribute('aria-label')"))
        self.assertGreater(int(js.run("String(RECTS)")), 3000)
        js.run("pass(900); NEXT = " + json.dumps(ask([[900, 5, 1], [1050, 5, 0]], 1050)) + "; var b = p.querySelectorAll('button')[4]; b.ev('pointerdown', { button: 0, pointerId: 1 }); pass(150);")
        self.assertEqual(js.run("String(SENT.length)"), "1")                  # asks when the finger leaves
        js.run("b.ev('pointerup', {}); b.ev('pointercancel', {}); pass(100);")
        self.assertEqual(json.loads(js.run("JSON.stringify(SENT[1])")), {"pad": 5, "data": "home", "edges": [[900, 5, 1], [1050, 5, 0]], "until": 1050, "locked": False, "level": ""})
        self.assertEqual(js.run("b.lastChild.textContent"), "Close menu")
        self.assertIn("MENU", js.run("p.querySelector('canvas').getAttribute('aria-label')"))
        js.run("p.querySelectorAll('button')[0].ev('click', { detail: 0 }); pass(200);")     # keyboard
        self.assertEqual(js.run("String(SENT[2].edges.length)"), "4")
        js.run("p.querySelectorAll('button')[7].ev('click', {});")
        self.assertEqual(js.run("String(SENT[3].locked) + SENT[3].edges.length"), "true0")
        js.run("pass(60 * 60 * 1000)")                                        # forgotten in a tab: it stops asking
        self.assertLess(int(js.run("String(SENT.length)")), 40)
        self.errors(js)

    def test_keypad(self):
        js = self.page(ask([], 0, 12), {"p": "panel-preview"}, 12)
        self.assertEqual(js.run("p.querySelectorAll('button').length"), "16")
        self.assertEqual(js.run("[0, 1, 4, 9, 11].map(function (i) { return p.querySelectorAll('button')[i].firstChild.textContent; }).join(' ')"), "BACK ▲ OK TALK 12")
        self.assertIn("Next page", js.run("p.textContent"))
        js.run("pass(900); NEXT = " + json.dumps(ask([[900, 3, 1], [1050, 3, 0]], 1050, 12)) + "; var b = p.querySelectorAll('button')[2]; b.ev('pointerdown', { button: 0, pointerId: 1 }); pass(150); b.ev('pointerup', {}); pass(100);")
        self.assertEqual(json.loads(js.run("JSON.stringify(SENT[1])"))["pad"], 12)
        self.assertEqual(js.run("b.lastChild.textContent"), "Close menu")
        js.run("NEXT = " + json.dumps(ask([], 0)) + "; var s = p.querySelectorAll('select')[2]; s.value = '5'; s.ev('change'); pass(50);")
        self.assertEqual(js.run("p.querySelectorAll('button').length"), "9")
        self.errors(js)

    def test_preview_says_when_there_is_no_answer(self):
        js = self.page({"ok": False, "error": "not installed"}, {"p": "panel-preview"})
        self.assertIn("not available: not installed", js.run("p.textContent"))

    def test_gallery(self):
        answer = lcd.answer({"what": "rotation", "data": "home", "settings": {}, "level": "flair"})
        self.assertTrue(answer["ok"])
        js = jsdom_lite.JS()
        js.run(MORE)
        js.run(f"NEXT = {json.dumps(answer)}; var g = mk('lcd-preview', '/g'); g.setAttribute('data-level', 'flair');")
        js.run((JS_DIR / "lcd.js").read_text(encoding="utf-8"))
        self.errors(js)
        self.assertIn("level=flair", js.run("SENT[0]"))
        want = sum(len(of) for of in answer["gallery"].values())
        self.assertEqual(js.run("String(g.querySelectorAll('button').length)"), str(want + 3))
        self.assertIn("Kraken", js.run("g.textContent"))
        one = lcd.answer({"what": "show:kraken", "data": "home", "settings": {}})
        js.run("NEXT = " + json.dumps(one) + "; var b = null; g.querySelectorAll('button').forEach(function (x) { if (x.textContent === 'Kraken') b = x; }); b.ev('click', {}); pass(50);")
        self.assertIn("what=show%3Akraken", js.run("SENT[SENT.length - 1]"))
        self.assertEqual(js.run("b.getAttribute('aria-pressed')"), "true")
        n = js.run("String(SENT.length)")
        js.run("pass(20000)")                                                 # it repeats by itself, without asking again
        self.assertEqual(js.run("String(SENT.length)"), n)
        self.errors(js)

    def test_live(self):
        state = {"levels": [0, 1, 0, 0, 0], "out": [None, None, None, "stuck", None], "taps": [4, 0, 0, 0, 1], "refused": {"overlap": 2}, "pairs": {"2+3": 2}, "paused": False,
                 "last": [{"at": 90, "buttons": [2, 3], "refused": "overlap", "ms": 210}], "sent_to": "LCD"}
        js = self.page({"touch": {"state": state}, "now": 100}, {"l": "panel-live"})
        text = js.run("l.textContent")
        for want in ("Button 2: touched", "Button 4: stuck", "Button 1: free (4)", "refused, overlap, 2+3", "10 s ago", "2+3: 2", "LCD"):
            self.assertIn(want, text)
        js.run("NEXT = { touch: { state: null }, now: 1 }; pass(1500);")
        self.assertIn("not running", js.run("l.textContent"))
        self.errors(js)


    def test_live_keypad(self):
        pad = {"word": "working", "working": True, "retry_s": None, "electrodes": [3, 7, 11, 2, 6, 10, 1, 5, 9, 0, 4, 8], "readings": [700] * 12, "baselines": [712] * 12, "touch": [8] * 12,
               "release": [5] * 12, "noise": [2] * 12, "weakest": [20] * 12, "stray": [4] * 12, "oor": [False] * 12, "suggest": [11] * 12, "errors": 3, "losses": 1, "resets": 0, "renewed": 0}
        state = {"levels": [0] * 11 + [1], "out": [None] * 12, "taps": [2] * 12, "spoilt": [0] * 12, "refused": {}, "pairs": {}, "paused": False, "last": [{"at": 90, "button": 5, "ms": 120, "peak": 21}], "sent_to": None, "pad": pad}
        js = self.page({"touch": {"state": state}, "now": 100}, {"l": "panel-live"}, 12)
        js.run("var f = mk('t-thresholds', '/'); f.focus = function () {};")
        js.run("pass(1100)")
        text = js.run("l.textContent")
        for want in ("DISPLAY: free (2)", "Button 12: touched", "strength 21", "8 / 5", "Suggested thresholds: 11 11", "transfer errors: 3"):
            self.assertIn(want, text)
        self.assertEqual(js.run("l.querySelectorAll('tr').length"), "13")
        js.run("l.querySelectorAll('button')[0].ev('click', {});")
        self.assertEqual(js.run("f.value"), " ".join(["11"] * 12))
        js.run("NEXT.touch.state.pad.working = false; NEXT.touch.state.pad.word = 'no answer'; NEXT.touch.state.pad.retry_s = 15; NEXT.touch.state.pad.readings = NEXT.touch.state.pad.baselines = null; NEXT.touch.state.pad.suggest = null; pass(1100);")
        self.assertIn("not usable: no answer. Next try in 15 s", js.run("l.textContent"))
        self.errors(js)


if __name__ == "__main__":
    unittest.main()

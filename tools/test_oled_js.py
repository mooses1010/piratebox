#!/usr/bin/env python3
"""Runs the real oled.js with real answers of the OLED's drawing program: every
dot it paints is the display's own. Run: python3 tools/test_oled_js.py"""
import base64
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import jsdom_lite  # noqa: E402
import piratebox_oled_flair as flair  # noqa: E402

JS = (ROOT / "var/www/html/public/assets/oled/oled.js").read_text(encoding="utf-8")
for name in ("KEPT", "STATE", "MIRROR"):
    setattr(flair, name, "/nonexistent")                 # this box's own OLED stays out of it
MORE = r"""
var T = 0, LATER = [], SENT = [], DOTS = [], ANSWERS = {};
setTimeout = function (f, ms) { LATER.push([T + ms, f]); return LATER.length; };
clearTimeout = function (i) { if (i) LATER[i - 1] = null; };
fetch = function (u) { SENT.push(u); var what = decodeURIComponent(/what=([^&]*)/.exec(u)[1]); return now_({ json: function () { return JSON.parse(JSON.stringify(ANSWERS[what] || { ok: false, error: 'nothing' })); } }); };
function now_(v) { return { then: function (f) { try { var r = f(v); return r && r.then ? r : now_(r); } catch (e) { return no_(e); } }, 'catch': function () { return this; } }; }
function no_(e) { return { then: function () { return this; }, 'catch': function (f) { return now_(f(e)); } }; }
function atob(s) { var a = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/', out = '', b = 0, n = 0; for (var i = 0; i < s.length && s[i] !== '='; i++) { b = (b << 6 | a.indexOf(s[i])) & 0xffffff; n += 6; if (n >= 8) { n -= 8; out += String.fromCharCode(b >> n & 255); } } return out; }
N.prototype.getContext = function () { return { fillRect: function (x, y, w) { if (w === 512) DOTS = []; else DOTS.push(x / 4 + y / 4 * 128); } }; };
N.prototype.ev = function (e) { (this.on[e] || []).forEach(function (f) { f({}); }); };
Object.defineProperty(N.prototype, 'value', { get: function () { return this.val !== undefined ? this.val : this.tag === 'select' && this.kids[0] ? this.kids[0].attrs.value : this.attrs.value || ''; }, set: function (v) { this.val = v; } });
function pass(ms) { var end = T + ms; for (;;) { var i = -1; LATER.forEach(function (x, n) { if (x && x[0] <= end && (i < 0 || x[0] < LATER[i][0])) i = n; }); if (i < 0) break; var f = LATER[i]; LATER[i] = null; T = Math.max(T, f[0]); f[1](); } T = end; }
function mk(tag, id, parent) { var e = document.createElement(tag); e.id = id; (parent || document.body).appendChild(e); return e; }
var P = mk('div', 'oled-preview'), G = mk('div', 'oled-gallery'), L = mk('form', 'oled-live'), B = mk('button', 'x', L); P.setAttribute('data-fetch', '/a?fetch=preview'); P.setAttribute('data-level', 'max'); L.hidden = true;
"""


def dots(raw):
    return sorted(i % 128 + ((i >> 7) * 8 + k) * 128 for i, b in enumerate(raw) for k in range(8) if b >> k & 1)


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class OledScript(unittest.TestCase):
    def test_preview_and_gallery(self):
        gallery = flair.answer({"what": "gallery"})
        hats = flair.answer({"what": "act:hats", "seed": 1, "settings": {"level": "flair"}})
        raw = base64.b64decode(hats["p"])
        js = jsdom_lite.JS()
        js.run(MORE)
        js.run(f"ANSWERS = {json.dumps({'gallery': gallery, 'act:hats': hats, 'rotation': hats})};")
        js.run(JS)
        got = lambda: sorted(round(float(x)) for x in js.run("DOTS.join(' ')").split())  # noqa: E731
        self.assertEqual(got(), dots(raw[:1024]))
        js.run(f"pass({1000 / hats['fps'] * 10.5});")
        self.assertEqual(got(), dots(raw[10240:11264]))
        items = sum(len(g) for g in gallery["gallery"].values())
        self.assertEqual(int(js.run("String(G.querySelectorAll('button').length)")), items)
        self.assertIn("Locked: ", js.run("G.textContent"))
        self.assertIn("not been met yet", js.run("G.textContent"))
        title = next(i["title"] for i in gallery["gallery"]["Little activities"] if i["key"] == "act:hats")
        js.run(f"var b = Array.prototype.filter.call(G.querySelectorAll('button'), function (x) {{ return x.textContent === {json.dumps(title)}; }})[0]; b.ev('click');")
        self.assertEqual(js.run("String(L.hidden) + B.value"), "falseact:hats")
        self.assertIn("what=act%3Ahats", js.run("SENT[SENT.length - 1]"))
        js.run("pass(60000)")                                  # one item plays again and again, without asking again
        self.assertLess(int(js.run("String(SENT.length)")), 8)
        js.run("var s = P.querySelectorAll('select')[0]; s.value = 'now'; s.ev('change');")
        self.assertIn("Not available", js.run("P.textContent"))
        self.assertEqual((got(), js.run("String(L.hidden)")), ([], "true"))
        self.assertEqual(js.run("ERR.join('|')"), "")


if __name__ == "__main__":
    unittest.main()

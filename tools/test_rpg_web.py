#!/usr/bin/env python3
"""Captain's Log page and Live Display captain screen with voyages and orders:
runs the real PHP and the real display.js on a made-up summary.
Run: python3 tools/test_rpg_web.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jsdom_lite  # noqa: E402
import test_rpg as t  # noqa: E402

WEB = os.path.join(HERE, "..", "var", "www", "html")
PAGE = os.path.join(WEB, "public/utility/captains-log/index.php")


def php(code, summary):
    with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
        json.dump(summary, f)
        f.flush()
        # The constant is defined first, so the include's own define() is the one ignored.
        head = ("error_reporting(E_ALL & ~E_WARNING); define('PIRATEBOX_PROGRESSION_PUBLIC_FILE', %r);" % f.name)
        return subprocess.run(["php", "-r", head + code], capture_output=True, text=True, check=True).stdout


def page(summary):
    return php("$_SERVER += ['REQUEST_URI' => '/utility/captains-log/', 'REQUEST_METHOD' => 'GET']; include %r;" % PAGE, summary)


def captain(summary):
    return json.loads(php("require '%s/includes/progression.php'; require '%s/includes/live_display.php';"
                          "echo json_encode(piratebox_display_captain());" % (WEB, WEB), summary))


def screen(c):
    js = jsdom_lite.JS()
    with open(os.path.join(WEB, "public/display/display.js"), encoding="utf-8") as f:
        s = f.read()
    js.run("document.createDocumentFragment = function () { return new N('div'); };"
           "window.PIRATEBOX_LD_NODES={};window.PIRATEBOX_LD_LANG='en';window.PIRATEBOX_THEMES=[];")
    js.run(s[:s.index("    // FieldSync ---")] + "    function loadSeen() { return {}; }\n    window.T = function (c) { data = {"
           "captain: c, meta: {}, system: {power: {}}, fieldsync: {}, clock: {tz: 'UTC'}, generated_at: Date.now() / 1000};"
           " return R.captain(); };\n}());")
    js.run("var SCR = T(" + json.dumps(c) + ");")
    return js.run("SCR.textContent")


def sailed():
    b = t.Box(now=time.time() - 4 * 86400)
    b.run(13).sail(3, clients=1).run(1).run(24)
    b.sail(1)
    b.r["orders"]["sealed"] = {"id": "fleet", "at": b.now, "base": 0, "target": 35}
    return t.prog.build_public_summary(b.s)


class Web(unittest.TestCase):
    def test_page_shows_the_new_sections(self):
        html = page(sailed())
        for w in ("Standing Orders", "Voyage 1: 3h 0m at sea", "Voyage 2 is under way", "Made port", "Longest Voyage",
                  "Sealed Orders", "Maiden Voyage", "Times Powered Up"):
            self.assertIn(w, html)
        self.assertNotIn("Voyages Begun", html)

    def test_page_with_an_older_export(self):
        s = sailed()
        del s["ship"]
        html = page(s)
        self.assertIn("In port.", html)
        self.assertNotIn("Standing Orders", html)

    def test_markup_and_junk_are_harmless(self):
        s = sailed()
        s["ship"]["orders"][0]["name"] = "<script>x"
        s["ship"]["voyages"] = [{"n": "x", "marks": [1, "<b>"]}, 7, None]
        s["ship"]["records"] = {"voyage": "bad"}
        html = page(s)
        self.assertNotIn("<script>x", html)
        self.assertIn("&lt;b&gt;", html)
        s["ship"] = "bad"
        self.assertIn("In port.", page(s))

    @unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
    def test_live_display(self):
        s = sailed()
        text = screen(captain(s))
        for w in ("Voyage 2", "under way", "Time running", s["ship"]["orders"][0]["name"]):
            self.assertIn(w, text)
        self.assertNotIn("Sealed", text)
        del s["ship"]
        self.assertIn("Voyages", screen(captain(s)))


if __name__ == "__main__":
    unittest.main()

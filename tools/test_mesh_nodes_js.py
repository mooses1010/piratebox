"""Executes the real mesh.js and display.js (docs/MESH-DESIGN.md §24).

Nodes tab and Live Display "Heard by PirateBox", public and private, English
and Spanish. Run: python3 tools/test_mesh_nodes_js.py
Optional: --live renders the running site's own public feeds (read-only).
"""
import json
import os
import subprocess
import sys
import unittest
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jsdom_lite  # noqa: E402

WEB = os.path.join(HERE, "..", "var", "www", "html")


def src(p):
    with open(os.path.join(WEB, p), encoding="utf-8") as f:
        return f.read()


def texts(lang):
    d = json.loads(src(f"data/i18n/{lang}.json"))
    return {k[len("mesh.nodes."):]: v for k, v in d.items() if k.startswith("mesh.nodes.")}


def sample(scenario="active"):
    code = ("require '%s/includes/mesh_app.php'; echo json_encode(piratebox_mesh_feed(piratebox_mesh_preview_status(time(), null, '%s')));"
            % (WEB, scenario))
    return json.loads(subprocess.run(["php", "-r", code], capture_output=True, text=True, check=True).stdout)


def mesh_page(feed, lang="en", tab="nodes", tz="UTC", before=""):
    js = jsdom_lite.JS()
    js.run(before)
    js.run("var TAB=" + json.dumps(tab) + ", BOOT=" + json.dumps({"feed": feed, "home": None, "tz": tz, "lang": lang, "t": texts(lang)}) + r''';
        var app = new N('div'); app.id = 'mesh-app'; BODY.appendChild(app);
        ['bar','overview','chanlist','convo-head','chat','jump','channels','nodes','map','telemetry','activity','radio'].forEach(function (k) {
            var d = new N('div'); d.setAttribute('data-render', k); app.appendChild(d); });
        var b = new N('script'); b.id = 'mesh-boot'; b.textContent = JSON.stringify(BOOT); BODY.appendChild(b);
        location.hash = '#' + TAB; var SLOT = app.querySelector('[data-render="nodes"]');''')
    js.run(src("public/assets/mesh.js"))
    return js


def display(mesh, lang="en"):
    js = jsdom_lite.JS()
    s = src("public/display/display.js")
    cut = s.index("    // Environment ----")          # the Mesh screen and the helpers it uses
    js.run("window.PIRATEBOX_LD_NODES=" + json.dumps(texts(lang)) + ";window.PIRATEBOX_LD_LANG=" + json.dumps(lang) + ";window.PIRATEBOX_THEMES=[];")
    js.run(s[:cut] + "    function loadSeen() { return {}; }\n    window.TESTMESH = function (m) { data = { mesh: m, generated_at: Date.now() / 1000, clock: { tz: 'UTC' } }; return R.mesh(); };\n}());")
    js.run("var SCR = TESTMESH(" + json.dumps(mesh) + "); var P = SCR.querySelector('.ld-mesh-nodes');")
    return js


def display_mesh(nodes, visible=True):
    return {"state": "connected", "protocol": "meshtastic", "since": None, "identity": {}, "radio_settings": {}, "channel_util": 1.0, "air_util_tx": 0.1,
            "radio_power": "external", "radio_battery": None, "channels": [], "messages": [], "nodes": nodes, "nodes_visible": visible,
            "activity": {"heard_15m": 1, "heard_1h": 2, "heard_24h": 47, "packets_1h": 3, "packets_24h": 4, "history": [], "last_packet_at": None}}


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class NodesTab(unittest.TestCase):
    def test_public_list(self):
        js = mesh_page(sample())
        t = js.run("SLOT.textContent")
        for w in ("Ridge Hiker", "RH01", "2 min ago", "good · 6.5 dB", "direct", "HELTEC_V3", "3 hops", "Heard in the last hour", "Earlier in the last 24 hours", "6 in the last 24 h"):
            self.assertIn(w, t)
        self.assertIn("not necessarily in range now", t)
        self.assertIn('<b>not bold</b>', t)                       # stays text
        self.assertEqual(js.run("SLOT.querySelectorAll('.mesh-node').length"), "6")
        self.assertEqual(js.run("ERR.join()"), "")

    def test_spanish(self):
        t = mesh_page(sample(), "es").run("SLOT.textContent")
        for w in ("Nodos escuchados por PirateBox", "hace 2 min", "buena · 6.5 dB", "directo", "3 saltos", "Escuchados en la última hora", "Detalles"):
            self.assertIn(w, t)
        for w in ("Last heard", "Heard in", "Details", " ago", "hops"):
            self.assertNotIn(w, t)

    def test_private_state_chart_sits_inside_its_card(self):
        f = sample()
        f["visibility"]["nodes"] = False
        f["nodes"] = []
        js = mesh_page(f)
        self.assertEqual(js.run("SLOT.querySelectorAll('.mesh-card').filter(function (c) { return !c.kids.length; }).length"), "0")
        self.assertEqual(js.run("var f = SLOT.querySelector('.mesh-chart'); f.parentNode.className + '|' + f.parentNode.parentNode.className"), "mesh-charts|mesh-card mesh-span-3")
        self.assertIn("keeps the names", js.run("SLOT.textContent"))

    def test_no_position_shown_when_positions_private(self):
        f = sample()
        f["visibility"]["positions"] = False
        for n in f["nodes"]:
            n.pop("position"), n.pop("pos_at")
        js = mesh_page(f)
        js.run("SLOT.querySelector('.mesh-node-toggle').fire('click')")
        t = js.run("SLOT.textContent")
        self.assertIn("SNR / RSSI", t)
        self.assertNotIn("Position", t)
        self.assertNotIn("With position", t)

    def test_poll_updates_list_and_keeps_controls_and_focus(self):
        f = sample()
        js = mesh_page(f)
        js.run("var Q = SLOT.querySelector('.mesh-search'); var TG = SLOT.querySelector('.mesh-node-toggle'); TG.focus();")
        f["nodes"][0]["last_heard"] = f["now"]
        js.run("NEXT = " + json.dumps(f) + "; NEXT.messages = []; TIMERS.filter(function (t) { return t[1] === 10000; })[0][0]();")
        self.assertIn("just now", js.run("SLOT.textContent"))
        self.assertEqual(js.run("Q === SLOT.querySelector('.mesh-search') && SLOT.contains(Q)"), "true")
        self.assertEqual(js.run("document.activeElement.className + (SLOT.contains(document.activeElement))"), "mesh-node-toggletrue")
        self.assertEqual(js.run("ERR.join() + FETCHES"), "1")

    def test_turning_visibility_off_clears_names_on_an_open_page(self):
        f = sample()
        js = mesh_page(f)
        f["visibility"]["nodes"] = False
        f["nodes"] = []
        js.run("NEXT = " + json.dumps(f) + "; NEXT.messages = []; TIMERS.filter(function (t) { return t[1] === 10000; })[0][0]();")
        t = js.run("SLOT.textContent")
        self.assertNotIn("Ridge Hiker", t)
        self.assertIn("keeps the names", t)

    def test_long_list_and_unnamed_nodes(self):
        f = sample()
        f["nodes"] = [{"name": None, "short": None, "last_heard": f["now"] - 60 * i, "snr": None, "hops": None, "route": "relayed", "hw_model": None,
                       "battery": None, "ext_power": False, "nkey": "%012x" % i} for i in range(47)]
        js = mesh_page(f)
        self.assertEqual(js.run("SLOT.querySelectorAll('.mesh-node').length"), "25")
        js.run("SLOT.querySelector('.mesh-node-toggle').fire('click')")     # unnamed nodes are still separate nodes
        self.assertEqual(js.run("SLOT.querySelectorAll('.is-open').length"), "1")
        js.run("SLOT.querySelector('.mesh-node-all').fire('click')")
        self.assertEqual(js.run("SLOT.querySelectorAll('.mesh-node').length"), "47")

    def test_every_tab_still_renders(self):
        for sc in ("active", "disconnected", "quiet", "private"):
            f = sample(sc)
            for tab in ("overview", "messages", "channels", "nodes", "telemetry", "activity", "radio"):
                js = mesh_page(f, tab=tab)
                self.assertEqual(js.run("ERR.join()"), "", (sc, tab))
                if tab != "messages":
                    self.assertNotEqual(js.run("app.querySelector('[data-render=\"%s\"]').textContent" % tab), "", (sc, tab))


# The test engine has no Intl. This stand-in knows Los Angeles (with both 2026
# clock changes), UTC, and the languages used below.
INTL = r'''
var Intl = { DateTimeFormat: function (lang, o) {
    var L = lang || LOCALE, es = L.slice(0, 2) === 'es', cyc = o.hourCycle || (L === 'en-US' || L === 'en' ? 'h12' : 'h23');
    var MON = es ? ['ene','feb','mar','abr','may','jun','jul','ago','sept','oct','nov','dic'] : ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
    var two = function (n) { return (n < 10 ? '0' : '') + n; };
    function f(d) { var s = d.getTime() / 1000, off = o.timeZone === 'America/Los_Angeles' ? (s >= 1772964000 && s < 1793523600 ? -7 : -8) : 0; return new Date(d.getTime() + off * 3600000); }
    this.resolvedOptions = function () { return { locale: L, hourCycle: cyc }; };
    this.formatToParts = function (d) { var x = f(d); return [{ type: 'month', value: String(x.getUTCMonth() + 1) }, { type: 'day', value: String(x.getUTCDate()) }, { type: 'year', value: String(x.getUTCFullYear()) }]; };
    this.format = function (d) {
        var x = f(d), out = [], H = x.getUTCHours(), m = MON[x.getUTCMonth()], a = x.getUTCDate();
        if (o.weekday) out.push(['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'][x.getUTCDay()]);
        if (o.day) out.push(es ? a + ' ' + m : m + ' ' + a);
        if (o.year) out.push(String(x.getUTCFullYear()));
        if (o.hour) out.push(cyc === 'h12' ? (H % 12 || 12) + ':' + two(x.getUTCMinutes()) + (H < 12 ? ' AM' : ' PM') : two(H) + ':' + two(x.getUTCMinutes()));
        return out.join(', ');
    };
} };'''


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class Times(unittest.TestCase):
    """Message times on the overview say their day (2026-12-19)."""
    NOW = "2026-12-19 15:00"

    def page(self, now, when, tab="overview", lang="en", browser="en-US", names="ABCDEFGH", since=None):
        def at(x):
            return int(datetime.fromisoformat(x).replace(tzinfo=ZoneInfo("America/Los_Angeles")).timestamp())
        f = sample()
        base = dict(f["messages"][0], mine=False, channel=f["channels"][0]["index"])
        f.update(now=at(now), since=at(since or now))
        f["messages"] = [dict(base, seq=i + 1, rx_time=at(w), text="text %d" % (i + 1), **{"from": {"name": names[i], "short": None}}) for i, w in enumerate(when)]
        js = mesh_page(f, lang, tab, "America/Los_Angeles", "var LOCALE = " + json.dumps(browser) + ";" + INTL)
        self.assertEqual(js.run("ERR.join()"), "")
        return js

    def times(self, *a, **k):
        return self.page(*a, **k).run("app.querySelectorAll('.mesh-time').map(txt).join('|')").split("|")

    def test_days_newest_first_and_at_most_five(self):
        self.assertEqual(self.times(self.NOW, ["2025-12-31 23:59", "2026-12-01 08:00", "2026-12-17 21:28", "2026-12-18 01:00", "2026-12-19 00:00", "2026-12-19 14:29"]),
                         ["Today, 2:29 PM", "Today, 12:00 AM", "Yesterday, 1:00 AM", "Dec 17, 9:28 PM", "Dec 1, 8:00 AM"])

    def test_year_shown_only_for_another_year(self):
        self.assertEqual(self.times("2027-01-01 00:10", ["2025-01-04 12:00", "2026-12-30 09:00", "2026-12-31 23:59", "2027-01-01 00:05"]),
                         ["Today, 12:05 AM", "Yesterday, 11:59 PM", "Dec 30, 2026, 9:00 AM", "Jan 4, 2025, 12:00 PM"])

    def test_days_with_a_clock_change(self):
        # 8 March has 23 hours, 1 November 25
        self.assertEqual(self.times("2026-03-09 00:10", ["2026-03-07 23:50", "2026-03-08 00:05"]), ["Yesterday, 12:05 AM", "Mar 7, 11:50 PM"])
        self.assertEqual(self.times("2026-11-01 23:50", ["2026-10-31 23:55", "2026-11-01 00:05"]), ["Today, 12:05 AM", "Yesterday, 11:55 PM"])
        self.assertEqual(self.times("2026-11-02 00:10", ["2026-10-31 23:55", "2026-11-01 00:05"]), ["Yesterday, 12:05 AM", "Oct 31, 11:55 PM"])

    def test_a_message_from_a_wrong_clock_is_not_called_today(self):
        self.assertEqual(self.times(self.NOW, ["2026-12-20 01:00"]), ["Dec 20, 1:00 AM"])

    def test_24_hour_and_language(self):
        when = ["2026-12-17 21:28", "2026-12-18 01:00", "2026-12-19 14:29"]
        self.assertEqual(self.times(self.NOW, when, browser="en-GB"), ["Today, 14:29", "Yesterday, 01:00", "Dec 17, 21:28"])
        # a German browser on the English page: English words, its own 24-hour clock
        self.assertEqual(self.times(self.NOW, when, browser="de-DE"), ["Today, 14:29", "Yesterday, 01:00", "Dec 17, 21:28"])
        self.assertEqual(self.times(self.NOW, when, lang="es", browser="es-ES"), ["Hoy, 14:29", "Ayer, 01:00", "17 dic, 21:28"])

    def test_grouped_messages_keep_their_time(self):
        js = self.page(self.NOW, ["2026-12-18 23:59", "2026-12-19 00:02", "2026-12-19 14:00"], names="AAA")
        rows = js.run("app.querySelectorAll('.mesh-msg').map(function (l) { return (l.className.indexOf('is-grouped') > 0) + ' ' + txt(l.querySelector('.mesh-msg-head')); }).join('|')")
        # hours apart is never a group, also with the newest on top
        self.assertEqual(rows.replace("A ", "A"), "false AToday, 2:00 PM|false AToday, 12:02 AM|true Yesterday, 11:59 PM")
        css = src("public/assets/styles.css")
        self.assertGreater(css.index(".mesh-chat-compact .mesh-msg-head.is-grouped { display: flex; }"), css.index("\n.mesh-msg-head.is-grouped { display: none; }"))

    def test_messages_tab_keeps_its_order_and_separators(self):
        js = self.page(self.NOW, ["2025-12-31 10:00", "2026-12-18 01:00", "2026-12-19 14:29"], tab="messages")
        self.assertEqual(js.run("app.querySelectorAll('.mesh-day').map(txt).join('|')"), "Wednesday, Dec 31, 2025|Friday, Dec 18|Saturday, Dec 19")
        self.assertEqual(js.run("app.querySelectorAll('.mesh-time').map(txt).join('|')"), "10:00 AM|1:00 AM|2:29 PM")

    def test_since_and_last_message_say_their_day(self):
        for tab, want in (("overview", "since Dec 16, 8:00 AM"), ("radio", "(since Dec 16, 8:00 AM)"), ("channels", "(Yesterday, 1:00 AM)")):
            js = self.page(self.NOW, ["2026-12-18 01:00"], tab=tab, since="2026-12-16 08:00")
            self.assertIn(want, js.run("app.textContent"))


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class DisplayPanel(unittest.TestCase):
    def nodes(self):
        import time
        now = int(time.time())
        return [{"name": "Old One", "short": "OLD", "last_heard": now - 9000, "snr": -12.0, "hops": 2, "route": "relayed", "hw_model": None},
                {"name": "Ridge", "short": "RDG", "last_heard": now - 130, "snr": 6.0, "hops": 0, "route": "direct", "hw_model": "Heltec V3"}]

    def test_recent_first_with_details(self):
        js = display(display_mesh(self.nodes()))
        t = js.run("P.textContent")
        self.assertLess(t.index("Ridge"), t.index("Old One"))
        for w in ("Heard by PirateBox", "2 in the last hour · 47 in 24 h", "2 min ago · direct · Heltec V3", "good · 6 dB", "weak · -12 dB", "2 hops", "does not mean reachable"):
            self.assertIn(w, t)
        self.assertEqual(js.run("P.querySelectorAll('.is-earlier').length"), "1")

    def test_spanish(self):
        t = display(display_mesh(self.nodes()), "es").run("P.textContent")
        for w in ("Escuchados por PirateBox", "hace 2 min · directo", "débil", "2 saltos"):
            self.assertIn(w, t)

    def test_empty_and_private_are_different(self):
        self.assertIn("No nodes heard in the last 24 hours", display(display_mesh([])).run("P.textContent"))
        self.assertIn("not shared publicly", display(display_mesh([], False)).run("P.textContent"))


class Texts(unittest.TestCase):
    def test_both_languages_complete(self):
        import re
        en, es = texts("en"), texts("es")
        self.assertEqual(set(en), set(es))
        for k in en:
            self.assertEqual(sorted(re.findall(r"\{\w\}", en[k])), sorted(re.findall(r"\{\w\}", es[k])), k)


def live():
    get = lambda u: json.load(urllib.request.urlopen("http://127.0.0.1" + u, timeout=10))  # noqa: E731
    f, d = get("/mesh/?fetch=feed"), get("/display/?fetch=data")["mesh"]
    print("visible:", f["visibility"], "| nodes:", len(f["nodes"]), "| display nodes:", len(d["nodes"]))
    for lang in ("en", "es"):
        js = mesh_page(f, lang)
        print(f"--- /mesh/ nodes [{lang}] rows:", js.run("SLOT.querySelectorAll('.mesh-node').length"), "errors:", js.run("ERR.length"))
        print(js.run("SLOT.querySelectorAll('.mesh-node-row').slice(0, 7).map(function (r) { return r.kids.map(txt).join(' | '); }).join('\\n')"))
        js = display(d, lang)
        print(f"--- display panel [{lang}]")
        print(js.run("P.querySelectorAll('li').length ? P.querySelectorAll('li').slice(0, 6).map(function (r) { return r.kids.map(txt).join(' | '); }).join('\\n') : P.textContent"))


if __name__ == "__main__":
    if "--live" in sys.argv:
        live()
    else:
        unittest.main()

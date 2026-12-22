#!/usr/bin/env python3
"""
FieldSync tests (docs/FIELDSYNC-DESIGN.md §9). No real network: a local
HTTP server stands in for providers where real sockets matter (caps, gzip,
redirects), and fake probes/HTTP objects drive the engine.

Run: python3 tools/test_fieldsync.py
"""
import gzip
import http.server
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import piratebox_fieldsync as fs  # noqa: E402
import piratebox_fieldsync_net as net  # noqa: E402
import piratebox_fieldsync_providers as prov  # noqa: E402


# ------------------------------------------------------------------ fakes
class FakeProvider(prov.Provider):
    def __init__(self, pid, tier=5, result=None, error=None, official=False, needs=(), on_collect=None):
        self.id, self.name, self.source, self.tier = pid, pid, "test", tier
        self.result, self.error, self.official, self.needs = result, error, official, needs
        self.on_collect = on_collect
        self.calls = 0

    def collect(self, loc, http, prev):
        self.calls += 1
        if self.on_collect:
            self.on_collect()
        if self.error:
            raise prov.FetchError(self.error)
        return self.result


class FakeHttp:
    def __init__(self, budget, validators, abort):
        self.used, self.server_dates, self.abort = 0, [], abort


def internet_probe(iface, trusted=None, salt="", deep=True):
    return {"state": "internet", "carrier": True, "trusted": False, "trust_label": None,
            "_fingerprint_private": "fp-test", "checked_at": 0}


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="fstest-")
        self.cfg = os.path.join(self.dir, "config.json")
        self.req = os.path.join(self.dir, "requests.json")
        with open(self.cfg, "w") as f:
            json.dump({"location": {"home": {"country": "US", "subdivision": "OR", "lat": 45.5, "lon": -122.4}},
                       "news_feeds": []}, f)
        self.carrier = True
        fs.net.carrier = lambda iface, sysfs=None: self.carrier
        self.eng = fs.Engine(self.cfg, os.path.join(self.dir, "state"), os.path.join(self.dir, "run"), self.req,
                             iface="eth9", probe_fn=internet_probe, http_factory=FakeHttp, log=lambda m: None)
        self.eng.do_probe()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def use(self, *provs):
        self.eng.providers = lambda: list(provs)

    def data(self, pid):
        return fs.load_json(os.path.join(self.dir, "state", "data", f"{pid}.json"), None)


# ------------------------------------------------------------------ engine
class TestEngine(EngineCase):
    def test_success_writes_cache_and_meta(self):
        self.use(FakeProvider("a", result={"items": [{"id": 1, "title": "x"}]}))
        s = self.eng.run_session()
        self.assertEqual(s["result"], "complete")
        self.assertEqual(self.data("a")["items"][0]["title"], "x")
        st = fs.load_json(os.path.join(self.dir, "state", "state.json"), {})
        self.assertTrue(st["providers"]["a"]["last_success"])
        self.assertEqual(st["stats"]["sessions_complete"], 1)

    def test_failure_keeps_previous_good_copy(self):
        good = FakeProvider("a", result={"items": [{"id": 1, "title": "good"}]})
        self.use(good)
        self.eng.run_session()
        bad = FakeProvider("a", error="HTTP 500")
        self.use(bad)
        s = self.eng.run_session("manual")
        self.assertEqual(s["result"], "partial")
        self.assertEqual(self.data("a")["items"][0]["title"], "good")
        meta = self.eng.state["providers"]["a"]
        self.assertEqual(meta["failures"], 1)
        self.assertGreater(meta["next_retry"], meta["last_attempt"])

    def test_providers_fail_independently_in_priority_order(self):
        order = []
        a = FakeProvider("alerts", tier=1, result={"items": []}, on_collect=lambda: order.append("alerts"))
        b = FakeProvider("broken", tier=2, error="boom", on_collect=lambda: order.append("broken"))
        c = FakeProvider("news", tier=5, result={"items": [{"id": 2, "title": "n"}]}, on_collect=lambda: order.append("news"))
        self.use(c, b, a)
        s = self.eng.run_session()
        self.assertEqual(order, ["alerts", "broken", "news"])
        self.assertEqual(s["results"]["news"], "updated")
        self.assertTrue(s["results"]["broken"].startswith("failed"))

    def test_uplink_lost_midway_preserves_completed_and_old(self):
        first = FakeProvider("one", tier=1, result={"items": [{"id": 1, "title": "new"}]})
        self.use(first, FakeProvider("two", tier=2, result={"items": [{"id": 1, "title": "old"}]}))
        self.eng.run_session()

        def unplug():
            self.carrier = False
        first2 = FakeProvider("one", tier=1, result={"items": [{"id": 1, "title": "newer"}]}, on_collect=unplug)
        second2 = FakeProvider("two", tier=2, result={"items": [{"id": 1, "title": "SHOULD NOT APPEAR"}]})
        self.use(first2, second2)
        s = self.eng.run_session("manual")
        self.assertEqual(s["result"], "aborted")
        self.assertEqual(second2.calls, 0)
        self.assertEqual(self.data("two")["items"][0]["title"], "old")
        self.assertIn("uplink", s["results"]["two"])

    def test_backoff_grows_and_blocks_auto_but_not_manual(self):
        p = FakeProvider("a", error="down")
        self.use(p)
        self.eng.run_session("manual")
        self.eng.run_session("manual")
        m = self.eng.state["providers"]["a"]
        self.assertEqual(m["failures"], 2)
        self.assertGreaterEqual(m["next_retry"] - m["last_attempt"], 2 * fs.BACKOFF_BASE_S - 2)
        self.assertFalse(self.eng.due(p, self.eng.now())[0])
        self.assertTrue(self.eng.due(p, self.eng.now(), manual=True)[0])

    def test_unchanged_content_does_not_rewrite(self):
        self.use(FakeProvider("a", result={"items": [{"id": 1, "title": "same"}]}))
        self.eng.run_session()
        path = os.path.join(self.dir, "state", "data", "a.json")
        m1 = os.stat(path).st_mtime_ns
        s = self.eng.run_session("manual")
        self.assertEqual(s["results"]["a"], "unchanged")
        self.assertEqual(os.stat(path).st_mtime_ns, m1)

    def test_storage_quota_refuses_and_keeps_old(self):
        with open(self.cfg) as f:
            c = json.load(f)
        c["budgets"] = {"storage_mb": 5}
        with open(self.cfg, "w") as f:
            json.dump(c, f)
        self.eng.reload_config_if_changed()
        self.use(FakeProvider("big", result={"items": [{"id": 1, "title": "x" * 6_000_000}]}))
        s = self.eng.run_session()
        self.assertIn("quota", s["results"]["big"])
        self.assertIsNone(self.data("big"))

    def test_bulk_disabled_by_default_and_never_auto(self):
        b = prov.BulkPlaceholder()
        enabled, _ = self.eng.provider_settings(b)
        self.assertFalse(enabled)
        self.assertFalse(self.eng.due(b, self.eng.now())[0])

    def test_location_requirements(self):
        self.assertIsNone(prov.NwsAlertsLocal().available({"country": "US", "lat": 1, "lon": 2}))
        self.assertIn("coordinates", prov.NwsAlertsLocal().available({"country": "US"}))
        self.assertIn("United States", prov.NwsForecast().available({"country": "CA", "lat": 1, "lon": 2}))
        self.assertIn("state", prov.NifcFires().available({"country": "US", "subdivision": "Oregon"}))

    def test_manual_request_file_and_trust(self):
        self.use(FakeProvider("a", result={"items": []}))
        with open(self.req, "w") as f:
            json.dump({"sync_now": self.eng.now() - 1, "trust_current": {"at": self.eng.now() - 1, "label": "Home"}}, f)
        st = {}
        self.eng.tick(st)
        self.assertEqual(self.eng.state["trusted"], {"fp-test": "Home"})
        self.assertIsNotNone(self.eng.state["providers"]["a"].get("last_success"))
        self.assertEqual(self.eng.pending_requests(), {})  # handled, not repeated

    def test_status_is_publishable(self):
        self.use(FakeProvider("a", result={"items": []}))
        self.eng.run_session()
        self.eng.write_status()
        st = fs.load_json(os.path.join(self.dir, "run", "status.json"), {})
        self.assertTrue(st["safe_to_disconnect"])
        self.assertNotIn("_fingerprint_private", st["uplink"])
        self.assertIn(st["phase"], ("complete", "internet"))

    def test_trust_word_published(self):
        with open(os.path.join(self.dir, "run", "trust")) as f:
            self.assertEqual(f.read().strip(), "untrusted")
        self.eng.state["trusted"] = {"fp-test": "Home"}
        self.eng.probe_fn = lambda *a, **k: dict(internet_probe(*a, **k), trusted=True, trust_label="Home")
        self.eng.do_probe()
        with open(os.path.join(self.dir, "run", "trust")) as f:
            self.assertEqual(f.read().strip(), "trusted")

    def test_unreadable_probe_keeps_last_state(self):
        self.eng.do_probe()
        self.assertEqual(self.eng.uplink["state"], "internet")
        self.eng.probe_fn = lambda *a, **k: {"state": "unknown", "carrier": True, "read_error": "boom"}
        self.eng.do_probe()
        self.assertEqual(self.eng.uplink["state"], "internet")

    def test_stopped_phase_is_published(self):
        self.eng.phase = "stopped"
        self.assertEqual(self.eng.status()["phase"], "stopped")

    def test_config_validation(self):
        with open(self.cfg, "w") as f:
            json.dump({"uplink_interface": "eth0; rm -rf /", "budgets": {"session_mb": 99999},
                       "news_feeds": [["news_x", "X", "X", "http://insecure.example/feed", "global"],
                                      ["news_y", "Y", "Y", "https://ok.example/feed", "global"]],
                       "location": {"home": {"lat": 999, "lon": -122, "country": "usa"}}}, f)
        c = fs.load_config(self.cfg)
        self.assertEqual(c["uplink_interface"], "eth0")
        self.assertEqual(c["budgets"]["session_mb"], 20)
        self.assertEqual([r[0] for r in c["news_feeds"]], ["news_y"])
        self.assertIsNone(c["location"]["home"]["lat"])
        self.assertEqual(c["location"]["home"]["country"], "US")


# ------------------------------------------------------------------ http (real sockets)
class TestScheduling(EngineCase):
    """2026-12-05: after the first session of a daemon run, no automatic
    session ever started again (the due-check gate was pushed forward on
    every 5 s tick). These run the real tick loop over simulated hours."""

    def clock(self, start=1_800_000_000):
        self.t = [float(start)]
        self.eng.now = lambda: self.t[0]
        self.eng.started_at = self.t[0] - 3600   # daemon long since started

    def run_for(self, seconds, state=None, step=5):
        state = {} if state is None else state
        sessions = []
        orig = self.eng.run_session

        def rs(trigger="auto", force_all=False, prominent=None):
            r = orig(trigger, force_all, prominent)
            sessions.append(r)
            return r
        self.eng.run_session = rs
        end = self.t[0] + seconds
        while self.t[0] < end:
            self.eng.tick(state)
            self.t[0] += step
        self.eng.run_session = orig
        return sessions

    def test_periodic_sessions_keep_happening(self):
        self.clock()
        a = FakeProvider("nws_alerts_local", tier=1, result={"items": []})
        self.use(a)
        sessions = self.run_for(3600)
        self.assertGreaterEqual(len(sessions), 10)          # every ~5 min (field profile: 5)
        self.assertGreaterEqual(a.calls, 10)

    def test_profiles_and_operator_override(self):
        q = FakeProvider("usgs_quakes", result={"items": []})
        n = FakeProvider("news_x", result={"items": []})
        self.use(q, n)
        self.eng.uplink["trusted"] = False
        self.assertEqual(self.eng.effective_profile(), "field")
        self.assertEqual(self.eng.provider_settings(q)[1], 10)
        self.assertEqual(self.eng.provider_settings(n)[1], 60)
        self.eng.uplink["trusted"] = True
        self.assertEqual(self.eng.effective_profile(), "home")
        self.assertEqual(self.eng.provider_settings(q)[1], 5)
        self.eng.cfg["sync_profile"] = "emergency"
        self.assertEqual(self.eng.provider_settings(n)[1], 120)
        self.eng.cfg["providers"]["usgs_quakes"] = {"enabled": None, "interval_min": 45}
        self.assertEqual(self.eng.provider_settings(q)[1], 45)
        self.assertEqual(self.eng.provider_status()["usgs_quakes"]["interval_source"], "operator")
        unknown = FakeProvider("future_thing")
        unknown.interval_min = 90
        self.assertEqual(self.eng.provider_settings(unknown)[1], 90)

    def test_manual_only_profile_never_syncs_automatically(self):
        self.clock()
        self.eng.cfg["sync_profile"] = "manual"
        a = FakeProvider("nws_alerts_local", result={"items": []})
        self.use(a)
        self.assertEqual(self.run_for(1800), [])
        self.assertIsNone(self.eng.schedule_status()["next_due_at"])
        with open(self.req, "w") as f:
            json.dump({"sync_now": {"at": self.t[0]}}, f)
        s = self.run_for(30)
        self.assertEqual([x["trigger"] for x in s], ["manual"])
        self.assertTrue(s[0]["prominent"])

    def test_routine_sessions_are_quiet_initial_and_stale_are_prominent(self):
        self.clock()
        a = FakeProvider("nws_alerts_local", result={"items": []})
        self.use(a)
        state = {}
        first = self.run_for(400, state)
        self.assertTrue(first[0]["prominent"])               # first after internet appeared
        self.assertTrue(all(not s["prominent"] for s in first[1:]))
        later = self.run_for(900, state)
        self.assertTrue(later and all(not s["prominent"] for s in later))
        sc = self.eng.schedule_status()
        # a full sync is counted once; routine refreshes are counted separately
        self.assertEqual(sc["sessions_this_connection"], 1)
        self.assertGreaterEqual(sc["routine_this_connection"], 2)
        # cached data older than 6 h -> prominent again
        self.eng.state["stats"]["last_success_at"] = self.t[0] - 7 * 3600
        self.assertTrue(self.eng.run_session()["prominent"])

    def test_daemon_restart_onto_existing_connection_is_not_announced(self):
        self.clock()
        self.eng.started_at = self.t[0]
        self.eng.state["stats"]["last_success_at"] = self.t[0] - 600
        self.use(FakeProvider("nws_alerts_local", result={"items": []}))
        s = self.run_for(10)
        self.assertEqual(len(s), 1)
        self.assertFalse(s[0]["prominent"])

    def test_schedule_status_reports_connection_and_next_due(self):
        self.clock()
        self.use(FakeProvider("nws_alerts_local", result={"items": []}))
        self.run_for(30)
        sch = self.eng.status()["schedule"]
        self.assertIsNotNone(sch["online_since"])
        self.assertAlmostEqual(sch["next_due_at"], self.t[0] - 30 + 300, delta=10)
        self.carrier = False
        self.eng.tick({})
        self.assertIsNone(self.eng.status()["schedule"]["online_since"])


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/json":
            body = b'{"ok": 1}'
            self.send_response(200)
            self.send_header("ETag", '"v1"')
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/etag":
            if self.headers.get("If-None-Match") == '"v1"':
                self.send_response(304)
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("ETag", '"v1"')
                self.end_headers()
                self.wfile.write(b"{}")
        elif self.path == "/big":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"x" * 300_000)
        elif self.path == "/bomb":
            data = gzip.compress(b"0" * 5_000_000)
            self.send_response(200)
            self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/gz":
            data = gzip.compress(b'{"z": 2}')
            self.send_response(200)
            self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/to-http":
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/x")
            self.end_headers()


class TestSecondaryUplink(unittest.TestCase):
    """2026-12-05: optional Wi-Fi secondary uplink. Off by default."""

    def make(self, wifi=None, primary_state="no_link", wifi_state="internet"):
        self.dir = tempfile.mkdtemp(prefix="fs2-")
        cfg = os.path.join(self.dir, "config.json")
        conf = {"location": {"home": {"country": "US"}}, "news_feeds": []}
        if wifi:
            conf["wifi_uplink_interface"] = wifi
        with open(cfg, "w") as f:
            json.dump(conf, f)
        self.carriers = {"eth9": primary_state != "no_link", "wlan9": wifi_state != "no_link"}
        fs.net.carrier = lambda iface, sysfs=None: self.carriers.get(iface, False)
        self.probes = []

        def probe(iface, trusted=None, salt="", deep=True):
            self.probes.append((iface, dict(trusted or {})))
            st = primary_state if iface == "eth9" else wifi_state
            return {"state": st, "carrier": self.carriers[iface], "trusted": iface == "eth9",
                    "trust_label": "Home" if iface == "eth9" else None, "interface": iface,
                    "_fingerprint_private": "fp-" + iface, "checked_at": 0}
        self.eng = fs.Engine(cfg, os.path.join(self.dir, "state"), os.path.join(self.dir, "run"),
                             os.path.join(self.dir, "req.json"), iface="eth9", probe_fn=probe,
                             http_factory=FakeHttp, log=lambda m: None)
        self.eng.anything_due = lambda now: False
        self.eng.tick({})
        return self.eng

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def trust_word(self):
        try:
            return open(os.path.join(self.dir, "run", "trust")).read().strip()
        except OSError:
            return None

    def test_default_off_never_touches_wifi(self):
        e = self.make(wifi=None)
        self.assertIsNone(e.cfg["wifi_uplink_interface"])
        self.assertNotIn("wlan9", [p[0] for p in self.probes])
        self.assertEqual(e.status()["uplink"]["kind"], "ethernet")

    def test_wifi_used_only_when_ethernet_lacks_internet(self):
        e = self.make(wifi="wlan9", primary_state="no_link")
        self.assertEqual(e.active_iface(), "wlan9")
        up = e.status()["uplink"]
        self.assertEqual((up["kind"], up["interface"], up["state"], up["trusted"]), ("wifi", "wlan9", "internet", False))
        self.assertNotIn("_fingerprint_private", up)
        self.assertEqual(self.trust_word(), "nolink", "trust file stays about eth0")

    def test_wifi_never_trusted_and_gets_no_trust_list(self):
        self.make(wifi="wlan9", primary_state="no_link")
        self.assertTrue(all(t == {} for i, t in self.probes if i == "wlan9"))

    def test_ethernet_with_internet_wins_and_wifi_not_probed(self):
        e = self.make(wifi="wlan9", primary_state="internet")
        self.assertEqual(e.active_iface(), "eth9")
        self.assertNotIn("wlan9", [p[0] for p in self.probes])
        self.assertEqual(self.trust_word(), "trusted")

    def test_secondary_same_as_primary_is_ignored(self):
        e = self.make(wifi="eth9")
        self.assertIsNone(e.uplink2)
        self.assertEqual(e.status()["uplink"]["kind"], "ethernet")

    def test_bad_interface_name_rejected(self):
        e = self.make(wifi="wlan0; rm -rf /")
        self.assertIsNone(e.cfg["wifi_uplink_interface"])


class TestHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def client(self, budget=10_000_000, abort=None):
        # Plain-http opener so the local test server works; the https-only
        # rule itself is tested separately below.
        h = prov.Http(budget, {}, abort=abort, opener=urllib.request.build_opener(prov._HttpsOnlyRedirect()))
        h.get_orig = h.get
        return h

    def get(self, h, path, cap=1_000_000):
        # Bypass the scheme check only for the loopback test server.
        url = self.base + path
        import urllib.parse as up
        real = up.urlsplit
        try:
            up.urlsplit = lambda u, *a, **k: real(u.replace("http://127.0.0.1", "https://127.0.0.1", 1), *a, **k) if u.startswith(self.base) else real(u, *a, **k)
            return h.get(url, cap)
        finally:
            up.urlsplit = real

    def test_refuses_plain_http_source(self):
        with self.assertRaises(prov.FetchError):
            prov.Http(1000, {}).get("http://example.com/x", 100)

    def test_size_cap(self):
        with self.assertRaises(prov.FetchError):
            self.get(self.client(), "/big", cap=100_000)

    def test_session_budget(self):
        with self.assertRaises(prov.BudgetExceeded):
            self.get(self.client(budget=100_000), "/big")

    def test_gzip_and_bomb(self):
        self.assertEqual(self.get(self.client(), "/gz"), b'{"z": 2}')
        with self.assertRaises(prov.FetchError):
            self.get(self.client(), "/bomb", cap=100_000)

    def test_conditional_304(self):
        h = self.client()
        self.assertEqual(self.get(h, "/etag"), b"{}")
        self.assertIsNone(self.get(h, "/etag"))

    def test_abort_midway(self):
        with self.assertRaises(prov.FetchError):
            self.get(self.client(abort=lambda: True), "/json")

    def test_redirect_downgrade_refused(self):
        with self.assertRaises(prov.FetchError):
            self.get(self.client(), "/to-http")


# ------------------------------------------------------------------ parsers
class TestParsers(unittest.TestCase):
    def test_offsetless_times_are_utc_not_local(self):
        # GDACS sends "2026-12-04T19:35:57" (UTC, no offset). Parsing must
        # not depend on the Pi's own timezone (was +8 h in PST).
        old = os.environ.get("TZ")
        try:
            for tz in ("America/Los_Angeles", "Asia/Tokyo", "UTC"):
                os.environ["TZ"] = tz
                if hasattr(__import__("time"), "tzset"):
                    __import__("time").tzset()
                self.assertEqual(prov.ts_iso("2026-12-04T19:35:57"), 1796412957, tz)
                self.assertEqual(prov.ts_iso("2026-12-04T19:35:57Z"), 1796412957, tz)
                self.assertEqual(prov.ts_iso("2026-12-04T11:35:57-08:00"), 1796412957, tz)
                self.assertEqual(prov.ts_rfc822("Fri, 04 Dec 2026 19:35:57 -0000"), 1796412957, tz)
        finally:
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            __import__("time").tzset()

    def test_rss_headlines_plain_text(self):
        raw = b"""<rss><channel><item><title>A &amp; B</title><link>https://x.example/1</link>
        <pubDate>Fri, 04 Dec 2026 10:00:00 GMT</pubDate><description>&lt;p&gt;Hi &lt;script&gt;bad()&lt;/script&gt;there&lt;/p&gt;</description></item>
        <item><title>javascript link</title><link>javascript:alert(1)</link></item></channel></rss>"""
        items = prov.parse_feed(raw)
        self.assertEqual(items[0]["title"], "A & B")
        self.assertNotIn("<", items[0]["summary"])
        self.assertEqual(items[0]["published"], 1796378400)
        self.assertIsNone(items[1]["url"])

    def test_atom(self):
        raw = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title><link href="https://a.example/"/><updated>2026-12-04T10:00:00Z</updated></entry></feed>'
        self.assertEqual(prov.parse_feed(raw)[0]["url"], "https://a.example/")

    def test_xml_entities_refused(self):
        with self.assertRaises(prov.FetchError):
            prov.parse_feed(b'<!DOCTYPE r [<!ENTITY a "aaaa">]><rss>&a;</rss>')

    def test_nws_alert_items_skip_tests_and_keep_times(self):
        data = {"features": [
            {"properties": {"id": "u1", "status": "Actual", "event": "Flood Warning", "headline": "Flood",
                            "expires": "2026-12-05T10:00:00-08:00", "severity": "Severe", "description": "x\n\n\n\ny"}},
            {"properties": {"id": "u2", "status": "Test", "event": "Test"}}]}
        items = prov._nws_alert_items(data, "local", {})
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["expires"], 1796493600)
        self.assertEqual(items[0]["description"], "x\n\ny")

    def test_quake_scoping(self):
        class H:
            def get_json(self, url, cap, conditional=True):
                feats = [{"id": "near", "properties": {"mag": 3.0, "time": 0}, "geometry": {"coordinates": [-122.5, 45.6, 10]}},
                         {"id": "farsmall", "properties": {"mag": 3.0, "time": 0}, "geometry": {"coordinates": [140, 35, 10]}},
                         {"id": "farbig", "properties": {"mag": 6.1, "time": 0}, "geometry": {"coordinates": [140, 35, 10]}}]
                return {"features": feats}
        out = prov.UsgsQuakes().collect({"lat": 45.5, "lon": -122.4}, H(), None)
        ids = {i["id"]: i["scope"] for i in out["items"]}
        self.assertEqual(ids, {"near": "local", "farbig": "global"})

    def test_plain_strips_markup(self):
        self.assertEqual(prov.plain("<b>x</b> &lt;y&gt;"), "x <y>")


# ------------------------------------------------------------------ weather observations

class NwsObservation(unittest.TestCase):
    """Current conditions when NWS publishes a station's latest report without
    its measurements (2026-12-21: only visibility filled in). Invented stations
    and an invented point; nothing real."""
    NOW = 1_800_000_000
    POINT = {"lat": 40.0, "lon": -100.0}

    def iso(self, t):
        return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()

    def report(self, t, temp=5.0, text="Cloudy", vis=16090):
        m = lambda v: {"value": v}
        return {"properties": {"timestamp": self.iso(t), "textDescription": text, "temperature": m(temp),
                               "dewpoint": m(None if temp is None else 1.0), "windSpeed": m(None if temp is None else 0),
                               "windDirection": m(None), "windGust": m(None),
                               "relativeHumidity": m(None if temp is None else 90.0),
                               "barometricPressure": m(None if temp is None else 101500), "visibility": m(vis)}}

    def http(self, obs, fail=()):
        test = self

        class H:
            calls = []

            def get_json(self, url, cap, conditional=True):
                H.calls.append(url)
                if any(f in url for f in fail):
                    raise prov.FetchError("down")
                if "/points/" in url:
                    return {"properties": {"forecast": "https://x/forecast", "forecastHourly": None,
                                           "observationStations": "https://x/stations", "gridId": "X", "timeZone": "UTC"}}
                if url.endswith("/forecast"):
                    return {"properties": {"periods": [{"name": "Tonight", "startTime": test.iso(test.NOW), "endTime": test.iso(test.NOW + 3600),
                                                        "temperature": 40, "temperatureUnit": "F", "shortForecast": "Rain"}]}}
                if "/stations?" in url:
                    return {"features": [{"properties": {"stationIdentifier": s, "name": n}} for s, n in
                                         [("KAAA", "Home Airport"), ("XMESO", "A mesonet site"), ("KBBB", "Next Airport"),
                                          ("KCCC", "Third Airport"), ("KDDD", "Far Airport")]]}
                for sid, body in obs.items():
                    if f"/stations/{sid}/observations/latest" in url:
                        return body
                raise prov.FetchError("no such url in this test")
        return H()

    def collect(self, http, prev=None, now=None):
        meta = {"point": "40.0000,-100.0000", "meta_at": self.NOW, "forecast": "https://x/forecast", "hourly": None,
                "stations": "https://x/stations", "office": "X", "near": "Nowhere", "timezone": "UTC", "station": None}
        orig = prov.http_now
        prov.http_now = lambda: now or self.NOW
        try:
            return prov.NwsForecast().collect(self.POINT, http, dict(prev or {}, meta=dict((prev or {}).get("meta") or meta)))
        finally:
            prov.http_now = orig

    def stored(self, obs):
        return {"meta": {"point": "40.0000,-100.0000", "meta_at": self.NOW, "forecast": "https://x/forecast", "hourly": None,
                         "stations": "https://x/stations", "office": "X", "near": "Nowhere", "timezone": "UTC",
                         "station": "KAAA", "station_name": "Home Airport", "alt_stations": [["KBBB", "Next Airport"], ["KCCC", "Third Airport"]]},
                "observation": obs}

    def test_complete_latest_is_used_and_no_extra_requests(self):
        h = self.http({"KAAA": self.report(self.NOW - 600)})
        o = self.collect(h)["observation"]
        self.assertEqual((o["station"], o["basis"], o["temp_c"]), ("KAAA", "latest", 5.0))
        self.assertNotIn("skipped", o)
        self.assertFalse(any("KBBB" in c or "KCCC" in c for c in h.calls))

    def test_stand_ins_are_only_airports_and_never_the_home_station(self):
        out = self.collect(self.http({"KAAA": self.report(self.NOW - 600)}))
        self.assertEqual(out["meta"]["alt_stations"], [["KBBB", "Next Airport"], ["KCCC", "Third Airport"]])

    def test_incomplete_latest_keeps_the_earlier_report_with_its_own_time(self):
        earlier = self.collect(self.http({"KAAA": self.report(self.NOW - 2400, temp=1.7)}))["observation"]
        h = self.http({"KAAA": self.report(self.NOW - 1200, temp=None, text=""),
                       "KBBB": self.report(self.NOW - 2400, temp=2.2), "KCCC": self.report(self.NOW - 2400, temp=2.8)})
        o = self.collect(h, prev=self.stored(earlier))["observation"]
        self.assertEqual((o["basis"], o["station"], o["at"], o["temp_c"]), ("earlier", "KAAA", self.NOW - 2400, 1.7))
        self.assertEqual(o["skipped"], {"station": "KAAA", "station_name": "Home Airport", "at": self.NOW - 1200})

    def test_nearby_station_when_nothing_recent_from_home(self):
        old = dict(self.collect(self.http({"KAAA": self.report(self.NOW - 4 * 3600, temp=1.0)}))["observation"])
        h = self.http({"KAAA": self.report(self.NOW - 1200, temp=None, text=""),
                       "KBBB": self.report(self.NOW - 2400, temp=2.2), "KCCC": self.report(self.NOW - 1800, temp=2.8)})
        o = self.collect(h, prev=self.stored(old))["observation"]
        self.assertEqual((o["basis"], o["station"], o["station_name"], o["at"], o["temp_c"]),
                         ("nearby", "KCCC", "Third Airport", self.NOW - 1800, 2.8))
        self.assertEqual(o["skipped"]["station"], "KAAA")

    def test_nothing_is_merged_or_invented(self):
        # the stand-in carries only its own measurements: not the incomplete report's visibility, not the forecast
        h = self.http({"KAAA": self.report(self.NOW - 1200, temp=None, text="", vis=12345),
                       "KBBB": self.report(self.NOW - 2400, temp=2.2, vis=None), "KCCC": self.report(self.NOW - 9 * 3600)})
        o = self.collect(h)["observation"]
        self.assertEqual((o["station"], o["visibility_m"], o["text"]), ("KBBB", None, "Cloudy"))

    def test_without_a_recent_complete_report_the_incomplete_one_stays_as_it_is(self):
        h = self.http({"KAAA": self.report(self.NOW - 1200, temp=None, text=""),
                       "KBBB": self.report(self.NOW - 4 * 3600), "KCCC": self.report(self.NOW - 5 * 3600, temp=None)})
        o = self.collect(h)["observation"]
        self.assertEqual((o["basis"], o["station"], o["temp_c"], o["wind_kmh"], o["visibility_m"]), ("latest", "KAAA", None, None, 16090))
        self.assertNotIn("skipped", o)

    def test_no_answer_keeps_a_recent_report_only_for_the_same_place(self):
        kept = self.collect(self.http({"KAAA": self.report(self.NOW - 1800)}))["observation"]
        h = self.http({}, fail=("/observations/latest",))
        self.assertEqual(self.collect(h, prev=self.stored(kept))["observation"]["at"], self.NOW - 1800)
        self.assertIsNone(self.collect(h, prev=self.stored(kept), now=self.NOW + 3 * 3600)["observation"])   # too old now
        moved = self.stored(kept)
        moved["meta"] = dict(moved["meta"], point="41.0000,-101.0000")                                      # another place
        out = prov.NwsForecast().collect(self.POINT, h, moved)
        self.assertIsNone(out["observation"])

    def test_a_kept_stand_in_is_not_kept_twice_as_its_own_report(self):
        earlier = self.collect(self.http({"KAAA": self.report(self.NOW - 2400, temp=1.7)}))["observation"]
        h = self.http({"KAAA": self.report(self.NOW - 1200, temp=None, text=""), "KBBB": self.report(self.NOW - 9000), "KCCC": self.report(self.NOW - 9000)})
        first = self.collect(h, prev=self.stored(earlier))["observation"]
        again = self.collect(h, prev=self.stored(first))["observation"]
        self.assertEqual((again["basis"], again["at"], again["skipped"]["at"]), ("earlier", self.NOW - 2400, self.NOW - 1200))

    def test_repeated_syncs_never_restart_the_three_hours(self):
        # the window runs from the report's own observation time, not from any sync
        earlier = self.collect(self.http({"KAAA": self.report(self.NOW - 2400, temp=1.7)}))["observation"]
        h = self.http({"KAAA": self.report(self.NOW - 1200, temp=None, text=""), "KBBB": self.report(self.NOW - 9 * 3600), "KCCC": self.report(self.NOW - 9 * 3600)})
        stored = self.stored(earlier)
        for later in range(0, 3 * 3600, 1800):                        # a sync every 30 minutes
            o = self.collect(h, prev=stored, now=self.NOW + later)["observation"]
            stored = self.stored(o)
            if self.NOW + later - (self.NOW - 2400) <= prov.OBSERVATION_MAX_AGE:
                self.assertEqual((o["basis"], o["at"], o["station_name"]), ("earlier", self.NOW - 2400, "Home Airport"))
                self.assertEqual(o["skipped"]["at"], self.NOW - 1200)
            else:                                                       # 3 h after it was observed: no longer a stand-in
                self.assertEqual((o["basis"], o["at"], o["temp_c"]), ("latest", self.NOW - 1200, None))
                self.assertNotIn("skipped", o)
        self.assertEqual(o["basis"], "latest")                          # the loop did reach past the window

    def test_station_list_failure_costs_no_observation(self):
        h = self.http({"KAAA": self.report(self.NOW - 600)}, fail=("/stations?",))
        prev = self.stored(None)
        prev["meta"].pop("alt_stations")
        self.assertEqual(self.collect(h, prev=prev)["observation"]["basis"], "latest")


# ------------------------------------------------------------------ net

class TestProcReads(unittest.TestCase):
    """Default (no-subprocess) interface reads - FIELDSYNC-DESIGN §3."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(self.tmp.name, "net"))
        with open(os.path.join(self.tmp.name, "net/route"), "w") as f:
            f.write("Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\n"
                    "eth0\t00000000\t0101A8C0\t0003\t0\t0\t100\t00000000\n"
                    "pb-ap\t0000000A\t00000000\t0001\t0\t0\t3004\t00FFFFFF\n")
        with open(os.path.join(self.tmp.name, "net/arp"), "w") as f:
            f.write("IP address       HW type     Flags       HW address            Mask     Device\n"
                    "192.168.1.1      0x1         0x2         1E:6A:1B:32:62:B4     *        eth0\n"
                    "192.168.1.7      0x1         0x0         00:00:00:00:00:00     *        eth0\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_gateway_and_lladdr(self):
        self.assertEqual(net.proc_default_gateway("eth0", self.tmp.name), "192.168.1.1")
        self.assertIsNone(net.proc_default_gateway("pb-ap", self.tmp.name))
        self.assertEqual(net.proc_gateway_lladdr("192.168.1.1", "eth0", self.tmp.name), "1e:6a:1b:32:62:b4")
        self.assertIsNone(net.proc_gateway_lladdr("192.168.1.7", "eth0", self.tmp.name))

    def test_unreadable_is_error_not_absence(self):
        with self.assertRaises(net.ReadError):
            net.proc_default_gateway("eth0", os.path.join(self.tmp.name, "missing"))

    def test_ioctl_reads_loopback(self):
        self.assertEqual(net._ipv4_ioctl("lo"), "127.0.0.1")
        self.assertIsNone(net._ipv4_ioctl("nosuchif0"))

    def test_probe_reports_unknown_on_read_error(self):
        def boom(*a, **k):
            raise net.ReadError("x")
        orig = net.ipv4_addresses
        net.ipv4_addresses = boom
        try:
            r = net.probe("eth0", checks={"carrier": lambda i: True})
        finally:
            net.ipv4_addresses = orig
        self.assertEqual(r["state"], "unknown")


class TestNet(unittest.TestCase):
    def runner(self, table):
        def r(args):
            key = " ".join(args[2:5])
            for k, v in table.items():
                if key.startswith(k):
                    return json.dumps(v)
            return "[]"
        return r

    def checks(self, car=True, dns=True, http="ok", tls="ok"):
        return {"carrier": lambda i: car, "resolves": lambda n: dns, "http": lambda: http, "tls": lambda: (tls, None),
                "nudge": lambda gw, src=None: None}

    TABLE = {"-4 addr show": [{"addr_info": [{"family": "inet", "local": "192.0.2.5"}]}],
             "route show default": [{"dst": "default", "gateway": "192.0.2.1", "dev": "eth0"}],
             "neigh show 192.0.2.1": [{"lladdr": "AA:BB:CC:00:11:22", "state": ["REACHABLE"]}]}

    def test_states(self):
        r = self.runner(self.TABLE)
        self.assertEqual(net.probe("eth0", runner=r, checks=self.checks(car=False))["state"], "no_link")
        self.assertEqual(net.probe("eth0", runner=self.runner({}), checks=self.checks())["state"], "no_address")
        self.assertEqual(net.probe("eth0", runner=r, checks=self.checks())["state"], "internet")
        self.assertEqual(net.probe("eth0", runner=r, checks=self.checks(http="intercepted", tls="cert"))["state"], "captive")
        self.assertEqual(net.probe("eth0", runner=r, checks=self.checks(http="failed", tls="failed"))["state"], "local_only")
        self.assertEqual(net.probe("eth0", runner=r, checks=self.checks(http="failed", tls="ok"))["state"], "internet")

    def test_cable_alone_is_not_internet(self):
        r = self.runner({k: v for k, v in self.TABLE.items() if "route" not in k})
        self.assertEqual(net.probe("eth0", runner=r, checks=self.checks())["state"], "no_gateway")

    def test_trust_recognised_when_gateway_mac_learned_during_checks(self):
        # Replug at home: ARP cache empty at first read, filled by the checks.
        arp = {}
        table = {k: v for k, v in self.TABLE.items() if "neigh" not in k}

        def r(args):
            key = " ".join(args[2:])
            if "neigh show" in key:
                return json.dumps(arp.get("e", []))
            for k, v in table.items():
                if k in key:
                    return json.dumps(v)
            return "[]"

        def http():
            arp["e"] = self.TABLE["neigh show 192.0.2.1"]
            return "ok"
        c = self.checks()
        c["http"] = http
        fp = net.fingerprint("eth0", "192.0.2.1", "aa:bb:cc:00:11:22", "salt")
        res = net.probe("eth0", trusted={fp: "Home"}, salt="salt", runner=r, checks=c)
        self.assertEqual(res["state"], "internet")
        self.assertTrue(res["trusted"])
        self.assertEqual(res["trust_label"], "Home")

    def test_trust_recognised_when_only_the_nudge_resolves_gateway(self):
        # Replug at home where the checks never touch the gateway over IPv4
        # (IPv6 internet, DNS on another LAN host): the probe itself asks.
        arp = {}
        table = {k: v for k, v in self.TABLE.items() if "neigh" not in k}
        sent = []

        def r(args):
            key = " ".join(args[2:])
            if "neigh show" in key:
                return json.dumps(arp.get("e", []))
            for k, v in table.items():
                if k in key:
                    return json.dumps(v)
            return "[]"

        def nudge(gw, src=None):
            sent.append((gw, src))
            arp["e"] = self.TABLE["neigh show 192.0.2.1"]
        c = self.checks()
        c["nudge"] = nudge
        fp = net.fingerprint("eth0", "192.0.2.1", "aa:bb:cc:00:11:22", "salt")
        res = net.probe("eth0", trusted={fp: "Home"}, salt="salt", runner=r, checks=c)
        self.assertTrue(res["trusted"])
        self.assertEqual(sent, [("192.0.2.1", "192.0.2.5")])

    def test_unknown_network_without_mac_stays_untrusted(self):
        table = {k: v for k, v in self.TABLE.items() if "neigh" not in k}
        r = self.runner(table)
        fp = net.fingerprint("eth0", "192.0.2.1", "aa:bb:cc:00:11:22", "salt")
        res = net.probe("eth0", trusted={fp: "Home"}, salt="salt", runner=r, checks=self.checks())
        self.assertFalse(res["trusted"])
        self.assertEqual(res["state"], "internet")

    def test_trust_and_privacy(self):
        r = self.runner(self.TABLE)
        fp = net.fingerprint("eth0", "192.0.2.1", "aa:bb:cc:00:11:22", "salt")
        res = net.probe("eth0", trusted={fp: "Home"}, salt="salt", runner=r, checks=self.checks())
        self.assertTrue(res["trusted"])
        self.assertEqual(res["trust_label"], "Home")
        other = net.probe("eth0", trusted={}, salt="salt", runner=r, checks=self.checks())
        pub = net.public_view(other)
        self.assertFalse(pub["trusted"])
        self.assertNotIn("fingerprint", pub)
        self.assertNotIn("aa:bb", json.dumps(pub).lower())


if __name__ == "__main__":
    unittest.main(verbosity=1)

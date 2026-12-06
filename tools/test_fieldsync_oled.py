"""Tests for piratebox_fieldsync_oled.py (OLED FieldSync view). Run: python3 tools/test_fieldsync_oled.py"""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import piratebox_fieldsync_oled as o

N = 1796425000


def st(**kw):
    base = {"updated_at": N, "phase": "offline", "uplink": {}, "session": None, "last_session": None,
            "safe_to_disconnect": True, "stats": {"last_success_at": N - 600, "sessions_complete": 3}}
    base.update(kw)
    return base


class T(unittest.TestCase):
    def test_read_status_fresh_and_stale(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            json.dump(st(), open(p, "w"))
            self.assertIsNotNone(o.read_status(p, N + 10))
            self.assertIsNone(o.read_status(p, N + 1000))
            open(p, "w").write("{bad")
            self.assertIsNone(o.read_status(p, N))
        self.assertIsNone(o.read_status("/nonexistent/x", N))

    def test_syncing_is_unsafe_with_progress(self):
        v = o.view(st(phase="syncing", session={"total": 10, "done": 5, "bytes": 2048}, safe_to_disconnect=False), N)
        self.assertEqual((v["title"], v["safe"], v["busy"], v["progress"]), ("SYNC 5/10", False, True, 0.5))
        self.assertIn("KEEP PLUGGED IN", v["line2"])

    def test_states(self):
        self.assertEqual(o.view(st(phase="complete", last_session={"results": {"a": "updated", "b": "unchanged"}, "bytes": 1}), N)["title"], "SYNC COMPLETE")
        self.assertEqual(o.view(st(phase="partial", last_session={"results": {"a": "updated", "b": "failed"}}), N)["line1"], "1 of 2 sources ok")
        self.assertEqual(o.view(st(phase="internet", uplink={"carrier": True, "state": "internet"}), N)["title"], "INTERNET AVAILABLE")
        self.assertEqual(o.view(st(phase="uplink", uplink={"carrier": True, "state": "local_only"}), N)["line1"], "No internet here")
        self.assertEqual(o.view(st(phase="captive", uplink={"carrier": True}), N)["title"], "LOGIN PAGE NETWORK")
        self.assertEqual(o.view(st(), N)["title"], "OFFLINE - DATA CACHED")
        self.assertEqual(o.view(st(), N + 200000)["title"], "INFO OUTDATED")
        self.assertEqual(o.view(st(stats={}), N)["title"], "NO DATA YET")
        self.assertIsNone(o.view(None, N))
        self.assertIsNone(o.view(st(phase="stopped"), N))

    def test_lines_fit_display(self):
        for v in [o.view(st(phase=p, uplink={"carrier": True}), N) for p in ("complete", "partial", "internet", "uplink", "captive", "offline")]:
            for k in ("title", "line1", "line2"):
                self.assertLessEqual(len(v[k]), 22, (k, v[k]))

    def test_routine_sessions_do_not_take_over(self):
        quiet = o.view(st(phase="syncing", session={"total": 2, "done": 1, "bytes": 10, "prominent": False},
                          safe_to_disconnect=False, stats={"last_success_at": N - 300}), N)
        self.assertEqual(quiet["key"], "connected")
        self.assertFalse(quiet["busy"])
        after = o.view(st(phase="complete", last_session={"results": {"a": "unchanged"}, "prominent": False}), N)
        self.assertEqual(after["key"], "connected")
        t = o.EventTracker()
        t.update(o.view(st(phase="complete", last_session={"results": {"a": "updated"}, "prominent": True}), N), N)
        self.assertFalse(t.update(quiet, N + 600))
        self.assertFalse(t.update(after, N + 700))
        loud = o.view(st(phase="syncing", session={"total": 2, "done": 0, "prominent": True}), N)
        self.assertTrue(loud["busy"])
        for v in (quiet, after):
            self.assertTrue(all(len(v[k]) <= 21 for k in ("title", "line1", "line2")))

    def test_tracker_announces_changes_not_startup(self):
        t = o.EventTracker()
        self.assertFalse(t.update(o.view(st(phase="complete", last_session={}), N), N))  # found on start
        self.assertTrue(t.update(o.view(st(phase="uplink", uplink={"carrier": True}), N), N + 5))
        self.assertFalse(t.update(o.view(st(phase="uplink", uplink={"carrier": True}), N), N + 5 + o.EVENT_HOLD_SECONDS + 1))
        self.assertTrue(t.update(o.view(st(phase="syncing", session={"total": 2, "done": 0}), N), N + 100))
        self.assertFalse(t.update(o.view(st(), N), N + 110))  # going quiet ends takeover

    def test_progression_context_counts_only(self):
        c = o.progression_context(st())
        self.assertEqual(set(c), {"sessions_complete", "supply_runs", "sessions", "bytes_total"})


if __name__ == "__main__":
    unittest.main()

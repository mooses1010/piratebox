"""Tests for piratebox_power_journal.py. Run: python3 tools/test_power_journal.py"""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import piratebox_power_journal as pj


class T(unittest.TestCase):
    def test_first_boot_has_no_verdict(self):
        self.assertEqual(pj.classify_previous([], []), {"previous": None})
        self.assertEqual(pj.history_events_for({"previous": None}), [])

    def test_orderly_vs_unexpected(self):
        recs = [{"t": 100, "type": "boot", "boot_id": "a"}, {"t": 900, "type": "stop", "boot_id": "a", "uptime_s": 800, "v": 3.39}]
        v = pj.classify_previous(recs, [])
        self.assertEqual((v["previous"], v["previous_stop_v"]), ("orderly", 3.39))
        self.assertEqual(pj.history_events_for(v), ["previous_boot_orderly"])
        recs.append({"t": 1000, "type": "boot", "boot_id": "b"})       # b never stopped
        v = pj.classify_previous(recs, [])
        self.assertEqual(v["previous"], "unexpected")
        self.assertEqual(pj.history_events_for(v), ["previous_boot_unexpected"])

    def test_stop_of_an_older_boot_does_not_count(self):
        recs = [{"t": 1, "type": "boot", "boot_id": "a"}, {"t": 2, "type": "stop", "boot_id": "a"},
                {"t": 3, "type": "boot", "boot_id": "b"}]
        self.assertEqual(pj.classify_previous(recs, [])["previous"], "unexpected")

    def test_requested_shutdown_is_not_claimed_as_completed_without_stop(self):
        recs = [{"t": 100, "type": "boot", "boot_id": "a"}]
        v = pj.classify_previous(recs, [{"t": 500, "type": "autoshutdown_triggered"}])
        self.assertEqual(pj.history_events_for(v), ["previous_boot_unexpected", "autoshutdown_no_orderly_stop"])
        recs.append({"t": 520, "type": "stop", "boot_id": "a"})
        v = pj.classify_previous(recs, [{"t": 500, "type": "autoshutdown_triggered"}])
        self.assertEqual(pj.history_events_for(v), ["previous_boot_orderly", "autoshutdown_completed_orderly"])
        # an autoshutdown from an EARLIER boot is not attributed to this one
        v = pj.classify_previous(recs, [{"t": 50, "type": "autoshutdown_triggered"}])
        self.assertFalse(v["autoshutdown_requested"])

    def test_file_append_torn_line_and_trim(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "j", "journal.jsonl")
            pj.append({"t": 1, "type": "boot", "boot_id": "a"}, p)
            with open(p, "a") as f:
                f.write('{"t": 2, "type": "st')                       # torn by power loss
            pj.append({"t": 3, "type": "boot", "boot_id": "b"}, p)
            self.assertEqual([r["t"] for r in pj.read_journal(p)], [1, 3])
            for i in range(20):
                pj.append({"t": 10 + i, "type": "boot", "boot_id": str(i)}, p)
            pj.trim(p, keep=5)
            self.assertEqual(len(pj.read_journal(p)), 5)
            self.assertEqual(oct(os.stat(p).st_mode & 0o777), "0o644")


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Tests for piratebox_ap_health.py (pure classification + transitions)."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import piratebox_ap_health as ap  # noqa: E402

GOOD = {"adapter": True, "iface_exists": True, "operstate": "up",
        "iw": {"type": "AP", "ssid": "PirateBox", "channel": 6},
        "expected": {"interface": "pb-ap", "ssid": "PirateBox", "channel": 6},
        "hostapd_active": True, "dnsmasq_active": True, "dns_listening": True, "dhcp_listening": True, "clients": 0}


def f(**kw):
    d = json.loads(json.dumps(GOOD))
    d.update(kw)
    return d


class Classify(unittest.TestCase):
    def test_all_good_without_clients_is_not_called_confirmed(self):
        r = ap.classify(f())
        self.assertEqual(r["state"], "ok")
        self.assertFalse(r["confirmed_by_client"])
        self.assertIn("not confirmed", r["summary"])

    def test_client_confirms(self):
        r = ap.classify(f(clients=2))
        self.assertTrue(r["confirmed_by_client"])
        self.assertIn("2 devices connected", r["summary"])

    def test_sept_2026_incident_hostapd_active_but_no_ap(self):
        # ALFA re-enumerated: hostapd still "active", interface not in AP mode.
        r = ap.classify(f(iw={"type": "managed", "ssid": None, "channel": None}))
        self.assertEqual(r["state"], "down")
        self.assertIn("access point mode", r["summary"])

    def test_adapter_unplugged(self):
        r = ap.classify(f(adapter=False, iface_exists=False, operstate=None, iw=None, hostapd_active=False))
        self.assertEqual(r["state"], "down")
        self.assertFalse(r["confirmed_by_client"])

    def test_wrong_channel_is_degraded(self):
        self.assertEqual(ap.classify(f(iw={"type": "AP", "ssid": "PirateBox", "channel": 11}))["state"], "degraded")

    def test_dnsmasq_down_is_degraded_and_named(self):
        r = ap.classify(f(dnsmasq_active=False, dns_listening=False, dhcp_listening=False))
        self.assertEqual(r["state"], "degraded")
        self.assertIn("port 53", r["summary"])

    def test_iw_unanswered_is_unknown_not_ok(self):
        self.assertEqual(ap.classify(f(iw=None))["state"], "unknown")

    def test_clients_are_a_count_never_addresses(self):
        import re
        r = ap.classify(f(clients=1))
        self.assertIsNone(re.search(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", json.dumps(r), re.I))
        self.assertEqual(r["clients"], 1)


class Parsers(unittest.TestCase):
    def test_iw_info(self):
        t = "Interface pb-ap\n\tifindex 5\n\ttype AP\n\tssid PirateBox\n\tchannel 6 (2437 MHz), width: 20 MHz\n"
        self.assertEqual(ap.parse_iw_info(t), {"type": "AP", "ssid": "PirateBox", "channel": 6})

    def test_hostapd_conf_ignores_comments(self):
        t = "# ssid=Old\ninterface=pb-ap\nssid=PirateBox\nchannel=6\nwpa=0\n"
        self.assertEqual(ap.parse_hostapd_conf(t), {"interface": "pb-ap", "ssid": "PirateBox", "channel": 6})

    def test_udp_listening(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as t:
            t.write("  sl  local_address rem_address\n   0: 00000000:0035 00000000:0000 07\n")
        try:
            self.assertTrue(ap.udp_listening(53, (t.name,)))
            self.assertFalse(ap.udp_listening(67, (t.name,)))
        finally:
            os.unlink(t.name)


class Transitions(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.state = os.path.join(self.d, "state")
        self.hist = os.path.join(self.d, "history.json")
        with open(self.hist, "w") as fh:
            json.dump({"boot_events": [1], "power_events": [{"t": 1, "type": "x"}]}, fh)

    def test_first_run_seeds_without_event(self):
        self.assertIsNone(ap.record_transition("ok", 100, self.state, self.hist))
        self.assertNotIn("ap_events", json.load(open(self.hist)))

    def test_change_is_recorded_once_and_other_keys_kept(self):
        ap.record_transition("ok", 100, self.state, self.hist)
        self.assertIsNone(ap.record_transition("ok", 130, self.state, self.hist))
        e = ap.record_transition("down", 160, self.state, self.hist)
        self.assertEqual(e, {"t": 160, "type": "ap_down", "from": "ok"})
        self.assertIsNone(ap.record_transition("down", 190, self.state, self.hist))
        h = json.load(open(self.hist))
        self.assertEqual(h["ap_events"], [e])
        self.assertEqual(h["boot_events"], [1])
        self.assertEqual(h["power_events"], [{"t": 1, "type": "x"}])

    def test_bounded(self):
        ap.record_transition("ok", 0, self.state, self.hist)
        for i in range(120):
            ap.record_transition("down" if i % 2 == 0 else "ok", i + 1, self.state, self.hist)
        self.assertEqual(len(json.load(open(self.hist))["ap_events"]), ap.MAX_EVENTS)


if __name__ == "__main__":
    unittest.main()

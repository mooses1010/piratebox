#!/usr/bin/env python3
"""Tests for tools/monitor_power_stability.py's pure summarize() - no
hardware, no vcgencmd, no I2C."""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("mps", os.path.join(HERE, "monitor_power_stability.py"))
mps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mps)


def _s(t, throttled="0x0", ok=True, v=3.6, i=0.1, usb="aa", rtc=0):
    s = {"t": t, "throttled": throttled, "ups_result": "ok" if ok else "no_ack",
         "ups_error": None if ok else "[Errno 121] Remote I/O error",
         "status_monitor": "AVAILABLE", "temp_c": "45.0", "busy": 5.0,
         "arm_mhz": 1400, "usb": usb, "rtc_skew": rtc, "wifi_clients": 0}
    if ok:
        s.update(v=v, i=i, flow="charging", pct=20, problems=[])
    return s


class SummarizeTests(unittest.TestCase):
    def test_clean_run(self):
        r = mps.summarize([_s(0), _s(2, v=3.62, i=0.2)])
        self.assertEqual(r["samples"], 2)
        self.assertEqual(r["throttled"], {"0x0": 2})
        self.assertEqual(r["ups_reads_ok"], 2)
        self.assertEqual(r["battery_v"], [3.6, 3.62])
        self.assertEqual(r["usb_tree_variants"], 1)
        self.assertIn("UNVERIFIED", r["note"])

    def test_failures_are_counted_not_hidden(self):
        r = mps.summarize([_s(0), _s(2, throttled="0x50005", ok=False, usb="bb")])
        self.assertEqual(r["throttled"], {"0x0": 1, "0x50005": 1})
        self.assertEqual(r["ups_reads_ok"], 1)
        self.assertEqual(r["ups_errors"], ["[Errno 121] Remote I/O error"])
        self.assertEqual(r["usb_tree_variants"], 2)

    def test_rtc_error_counted(self):
        bad = _s(0); del bad["rtc_skew"]; bad["rtc_error"] = "[Errno 5]"
        self.assertEqual(mps.summarize([bad, _s(2)])["rtc_errors"], 1)


if __name__ == "__main__":
    unittest.main()

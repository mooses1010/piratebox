#!/usr/bin/env python3
"""
Tests for piratebox_esp32_supervisor.py (Pi-side ESP32 supervisor
daemon, 2026-09-07 - docs/ESP32-SUPERVISOR-DESIGN.md) and
piratebox_esp32_client.py (its cached-export reader).

Exercises exactly the failure modes docs/ESP32-SUPERVISOR-DESIGN.md's
"Heartbeat / failure behavior" section requires the Pi side to survive:
malformed/partial/oversized lines, an unrecognized message type from
newer firmware, a version-mismatch hello, a mid-session reboot
(uptime reset), heartbeat staleness detection, and the cached-export
reader's own degrade-to-unavailable behavior. No real serial hardware
is touched by any test here - see esp32-firmware's own PlatformIO
project for firmware-side logic, which is validated on the real
commissioned board instead (host-testing C++ built against a
memory-constrained MCU target is not attempted here - not worth the
added toolchain complexity for logic this small; the "one bad sensor/
one bad line never breaks the loop" contract is already directly
exercised on both sides of this same test suite in spirit).
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import piratebox_esp32_supervisor as sup
import piratebox_esp32_client as client


class SelectDevicePathTests(unittest.TestCase):
    def test_exact_serial_match_is_preferred(self):
        exact = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBB028993-if00"
        result = sup._select_device_path(
            "5CBB028993",
            exists_fn=lambda p: p == exact,
            glob_fn=lambda pattern: [exact, "/dev/serial/by-id/usb-other-if00"],
        )
        self.assertEqual(result["path"], exact)
        self.assertFalse(result["fallback"])
        self.assertEqual(result["ambiguous"], [])

    def test_other_wch_bridge_is_never_used(self):
        # A mesh radio on the same WCH CH9102 chip must not be claimed when
        # the supervisor is unplugged (docs/MESH-DESIGN.md §5).
        other = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_DIFFERENT-if00"
        result = sup._select_device_path(
            "5CBB028993",
            exists_fn=lambda p: p == other,
            glob_fn=lambda pattern: [other],
        )
        self.assertIsNone(result["path"])
        self.assertFalse(result["fallback"])
        self.assertEqual(result["others"], [other])

    def test_multiple_other_bridges_never_used(self):
        a = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_AAA-if00"
        b = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_BBB-if00"
        result = sup._select_device_path(
            "5CBB028993",
            exists_fn=lambda p: False,
            glob_fn=lambda pattern: [a, b],
        )
        self.assertIsNone(result["path"])
        self.assertEqual(result["ambiguous"], [])

    def test_known_bridge_still_found_alongside_a_radio(self):
        exact = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBB028993-if00"
        radio = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_RADIO-if00"
        result = sup._select_device_path(
            "5CBB028993",
            exists_fn=lambda p: p in (exact, radio),
            glob_fn=lambda pattern: [radio, exact],
        )
        self.assertEqual(result["path"], exact)
        self.assertEqual(result["others"], [radio])

    def test_mesh_daemon_reserves_the_same_bridge(self):
        import piratebox_mesh
        self.assertIn(sup.KNOWN_BRIDGE_SERIAL, piratebox_mesh.EXCLUDED_SERIALS)

    def test_find_device_path_never_falls_back(self):
        from unittest import mock
        other = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_OTHER-if00"
        with mock.patch.object(sup.os.path, "exists", lambda p: p == other), \
             mock.patch.object(sup.glob, "glob", lambda pat: [other]):
            self.assertIsNone(sup.find_device_path())

    def test_nothing_present(self):
        result = sup._select_device_path(
            "5CBB028993", exists_fn=lambda p: False, glob_fn=lambda pattern: [],
        )
        self.assertIsNone(result["path"])
        self.assertFalse(result["fallback"])
        self.assertEqual(result["ambiguous"], [])


class BridgeWatchTests(unittest.TestCase):
    """A bridge on USB without a serial port (2026-12-18)."""

    def _sysfs(self, devices):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for i, (vendor, serial_no) in enumerate(devices):
            d = f"{tmp.name}/bus/usb/devices/1-{i}"
            os.makedirs(d)
            for name, text in (("idVendor", vendor), ("serial", serial_no)):
                if text is not None:
                    with open(f"{d}/{name}", "w") as f:
                        f.write(text + "\n")
        return tmp.name

    def test_only_our_own_bridge_counts(self):
        ours = sup.KNOWN_BRIDGE_SERIAL
        self.assertTrue(sup.bridge_on_usb(ours, self._sysfs([("0424", None), ("1a86", ours)])))
        for other in ([], [("1a86", "OTHER")], [("10c4", ours)], [(None, ours)]):
            self.assertFalse(sup.bridge_on_usb(ours, self._sysfs(other)), other)

    def test_reported_after_a_wait_and_cleared_by_unplugging(self):
        there = [True]
        w = sup.BridgeWatch(lambda s: there[0])
        with self.assertLogs(sup.log, "WARNING") as logs:
            self.assertEqual([w.check(t, None) for t in (100, 103, 107.5, 108, 118)], [False, False, False, True, True])
        self.assertEqual(len(logs.output), 1)                # once, not every few seconds
        there[0] = False
        self.assertFalse(w.check(128, None))
        there[0] = True
        self.assertFalse(w.check(129, None))                 # a new replug gets its own wait
        self.assertFalse(w.check(131, "/dev/serial/by-id/x"))
        self.assertFalse(w.check(140, None))

    def test_normal_unplugging_is_never_reported(self):
        w = sup.BridgeWatch(lambda s: False)
        self.assertFalse(any(w.check(t, None) for t in range(0, 600, 10)))

    def test_export(self):
        state = sup.fresh_state()
        self.assertIs(sup.build_export(state, 1.0)["usb_unusable"], False)
        state["usb_unusable"] = True
        self.assertIs(sup.build_export(state, 1.0)["usb_unusable"], True)
        state["connected"] = True
        self.assertIs(sup.build_export(state, 1.0)["usb_unusable"], False)


    def test_whole_loop_from_stuck_to_reconnected(self):
        """The real main loop against an invented /sys and a pseudo terminal."""
        sysfs = self._sysfs([("1a86", sup.KNOWN_BRIDGE_SERIAL)])
        code = f"""
import sys; sys.path.insert(0, {os.path.dirname(os.path.abspath(sup.__file__))!r})
import os, piratebox_esp32_supervisor as s
s.EXPORT_DIR = {sysfs!r} + "/out"; s.EXPORT_FILE = s.EXPORT_DIR + "/esp32-public.json"
s.EXPORT_PUBLISH_INTERVAL_S = 0.1; s.RECONNECT_POLL_S = 0.2; s.RECONNECT_MAX_BACKOFF_S = 0.4; s.BridgeWatch.CONFIRM_S = 1.0
s.BridgeWatch.__init__.__defaults__ = (lambda n: s.__dict__["_real"](n, {sysfs!r}),); s._real = s.bridge_on_usb
s.clock_module = s.trip_module = s.gnss_module = s.ds18b20_roles_module = None
s.load_known_sensors = lambda: {{}}; s.remember_sensors = lambda known, *a: known
s.find_device_path = lambda: open({sysfs!r} + "/port").read() if os.path.exists({sysfs!r} + "/port") else None
s.run()
"""
        import pty
        import subprocess
        p = subprocess.Popen([sys.executable, "-B", "-c", code], stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)

        def wait_for(**want):
            end = time.time() + 20
            got = None
            while time.time() < end:
                try:
                    with open(sysfs + "/out/esp32-public.json") as f:
                        got = json.load(f)
                    if all(got[k] == v for k, v in want.items()):
                        return
                except (OSError, ValueError):
                    pass
                time.sleep(0.05)
            self.fail(f"wanted {want}, last export {got}")
        wait_for(connected=False, usb_unusable=False)
        wait_for(connected=False, usb_unusable=True)
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        with open(sysfs + "/port.new", "w") as f:
            f.write(os.ttyname(slave))
        os.rename(sysfs + "/port.new", sysfs + "/port")
        hello = {"v": 1, "t": "hello", "fw": "9.9", "caps": [], "uptime_ms": 5}
        time.sleep(1)
        os.write(master, (json.dumps(hello) + "\n" + json.dumps({"v": 1, "t": "hb", "seq": 1, "uptime_ms": 6}) + "\n").encode())
        wait_for(connected=True, usb_unusable=False, fw_version="9.9")


class HandleLineTests(unittest.TestCase):
    def setUp(self):
        self.state = sup.fresh_state()

    def _send(self, obj, now=1000.0):
        sup.handle_line(self.state, (json.dumps(obj) + "\n").encode("utf-8"), now)

    def test_empty_line_is_ignored_not_malformed(self):
        sup.handle_line(self.state, b"\n", 1000.0)
        self.assertEqual(self.state["malformed_lines"], 0)
        self.assertFalse(self.state["connected"])

    def test_garbage_bytes_counted_as_malformed(self):
        sup.handle_line(self.state, b"{not json at all\n", 1000.0)
        self.assertEqual(self.state["malformed_lines"], 1)
        self.assertFalse(self.state["connected"])

    def test_oversized_line_rejected(self):
        huge = b"x" * (sup.MAX_LINE_BYTES + 1)
        sup.handle_line(self.state, huge, 1000.0)
        self.assertEqual(self.state["malformed_lines"], 1)

    def test_json_array_instead_of_object_is_malformed(self):
        sup.handle_line(self.state, b"[1,2,3]\n", 1000.0)
        self.assertEqual(self.state["malformed_lines"], 1)

    def test_missing_type_field_is_malformed(self):
        self._send({"v": 1, "foo": "bar"})
        self.assertEqual(self.state["malformed_lines"], 1)

    def test_unrecognized_type_from_newer_firmware_is_ignored_not_malformed(self):
        # Forward compatibility contract: an unknown "t" must never be
        # treated as malformed - it just means this daemon is older
        # than the firmware it's talking to.
        self._send({"v": 1, "t": "future_message_type", "stuff": 123})
        self.assertEqual(self.state["malformed_lines"], 0)
        self.assertTrue(self.state["connected"])  # still counts as a live, well-formed line

    def test_hello_populates_identity(self):
        self._send({
            "v": 1, "t": "hello", "fw": "0.1.0", "board": "esp32s3-n16r8",
            "mac": "7c:4f:ad:b6:2f:94", "reset_reason": "poweron",
            "uptime_ms": 42, "caps": ["temp_internal"],
        })
        self.assertEqual(self.state["fw"], "0.1.0")
        self.assertEqual(self.state["board"], "esp32s3-n16r8")
        self.assertEqual(self.state["mac"], "7c:4f:ad:b6:2f:94")
        self.assertEqual(self.state["caps"], ["temp_internal"])
        self.assertEqual(self.state["reboot_count"], 0)  # first hello ever - not a reboot

    def test_uptime_going_backwards_after_a_known_board_is_a_reboot(self):
        self._send({"v": 1, "t": "hello", "board": "esp32s3-n16r8", "uptime_ms": 50000,
                     "fw": "0.1.0", "mac": "aa", "reset_reason": "poweron", "caps": []})
        self.assertEqual(self.state["reboot_count"], 0)
        self._send({"v": 1, "t": "hello", "board": "esp32s3-n16r8", "uptime_ms": 12,
                     "fw": "0.1.0", "mac": "aa", "reset_reason": "task_wdt", "caps": []})
        self.assertEqual(self.state["reboot_count"], 1)
        self.assertEqual(self.state["reset_reason"], "task_wdt")

    def test_heartbeat_updates_seq_and_uptime(self):
        self._send({"v": 1, "t": "hb", "seq": 5, "uptime_ms": 9000}, now=1000.0)
        self.assertEqual(self.state["last_hb_seq"], 5)
        self.assertEqual(self.state["uptime_ms"], 9000)
        self.assertEqual(self.state["last_heartbeat_monotonic"], 1000.0)

    def test_sensors_message_stores_readings(self):
        self._send({"v": 1, "t": "sensors", "seq": 1,
                     "readings": {"temp_internal": {"ok": True, "value": 34.5, "unit": "C"}}})
        self.assertEqual(self.state["sensors"]["temp_internal"]["value"], 34.5)

    def test_sensors_message_with_non_dict_readings_ignored_safely(self):
        self._send({"v": 1, "t": "sensors", "seq": 1, "readings": "not a dict"})
        self.assertEqual(self.state["sensors"], {})  # unchanged, no crash

    def test_ds18b20_multi_probe_readings_flow_through_generically(self):
        # handle_line() is intentionally generic about "readings" shape
        # (no per-capability parsing) - this pins that a real multi-probe
        # ds18b20 block round-trips exactly as sent, nesting included.
        self._send({
            "v": 1, "t": "sensors", "seq": 1,
            "readings": {
                "ds18b20": {
                    "bus_ok": True,
                    "probes": {
                        "28ff641e04170378": {"ok": True, "value": 21.4, "unit": "C"},
                        "28aa112233445566": {"ok": False, "err": "disconnected"},
                    },
                },
            },
        })
        ds18b20 = self.state["sensors"]["ds18b20"]
        self.assertTrue(ds18b20["bus_ok"])
        self.assertEqual(ds18b20["probes"]["28ff641e04170378"]["value"], 21.4)
        self.assertFalse(ds18b20["probes"]["28aa112233445566"]["ok"])

    def test_ds18b20_zero_probes_is_a_valid_distinct_state(self):
        self._send({"v": 1, "t": "sensors", "seq": 1,
                     "readings": {"ds18b20": {"bus_ok": True, "probes": {}}}})
        self.assertEqual(self.state["sensors"]["ds18b20"]["probes"], {})

    def test_hello_ds18b20_capability_present_alongside_others(self):
        self._send({"v": 1, "t": "hello", "board": "esp32s3-n16r8", "uptime_ms": 1,
                     "fw": "0.2.0", "mac": "aa", "reset_reason": "poweron",
                     "caps": ["temp_internal", "bh1750", "ds18b20"]})
        self.assertEqual(self.state["caps"], ["temp_internal", "bh1750", "ds18b20"])

    def test_err_message_recorded(self):
        self._send({"v": 1, "t": "err", "reason": "unknown_type"})
        self.assertEqual(self.state["last_remote_error"], "unknown_type")

    def test_newer_protocol_version_warns_once_but_still_reads_known_fields(self):
        self._send({"v": 99, "t": "hb", "seq": 1, "uptime_ms": 1})
        self.assertTrue(self.state["_warned_version"])
        self.assertEqual(self.state["last_hb_seq"], 1)


class GetInfoRetryTests(unittest.TestCase):
    """2026-12-03: one unanswered get_info left caps empty for a whole
    boot once the UPS kept the ESP32 running across a Pi reboot."""

    def test_first_request_goes_out_immediately(self):
        self.assertTrue(sup.get_info_due(sup.fresh_state(), 100.0, None, 0))

    def test_fast_retry_until_hello(self):
        s = sup.fresh_state()
        self.assertFalse(sup.get_info_due(s, 104.9, 100.0, 1))
        self.assertTrue(sup.get_info_due(s, 105.0, 100.0, 1))

    def test_slows_down_after_fast_attempts(self):
        s = sup.fresh_state()
        n = sup.GET_INFO_FAST_ATTEMPTS
        self.assertFalse(sup.get_info_due(s, 100.0 + sup.GET_INFO_RETRY_S, 100.0, n))
        self.assertTrue(sup.get_info_due(s, 100.0 + sup.GET_INFO_SLOW_RETRY_S, 100.0, n))

    def test_stops_once_hello_received(self):
        s = sup.fresh_state()
        sup.handle_line(s, json.dumps({"v": 1, "t": "hello", "fw": "1.0.0", "board": "b",
                                       "uptime_ms": 5, "caps": ["bh1750"]}).encode(), 101.0)
        self.assertFalse(sup.get_info_due(s, 1000.0, 100.0, 1))

    def test_heartbeats_and_sensors_do_not_count_as_hello(self):
        s = sup.fresh_state()
        sup.handle_line(s, b'{"v":1,"t":"hb","seq":1,"uptime_ms":9}', 101.0)
        sup.handle_line(s, b'{"v":1,"t":"sensors","seq":1,"readings":{}}', 101.5)
        self.assertTrue(sup.get_info_due(s, 106.0, 100.0, 1))

    def test_reconnect_state_asks_again(self):
        s = sup.fresh_state()
        sup.handle_line(s, b'{"v":1,"t":"hello","uptime_ms":5,"caps":[]}', 101.0)
        s = sup.fresh_state()  # what run() does on reconnect
        self.assertTrue(sup.get_info_due(s, 200.0, None, 0))


class StalenessTests(unittest.TestCase):
    def test_not_connected_never_flagged_stale(self):
        state = sup.fresh_state()
        sup.check_staleness(state, now=1000.0)
        self.assertFalse(state["stale"])

    def test_recent_heartbeat_is_not_stale(self):
        state = sup.fresh_state()
        state["connected"] = True
        state["last_heartbeat_monotonic"] = 1000.0
        sup.check_staleness(state, now=1002.0)
        self.assertFalse(state["stale"])

    def test_old_heartbeat_becomes_stale(self):
        state = sup.fresh_state()
        state["connected"] = True
        state["last_heartbeat_monotonic"] = 1000.0
        sup.check_staleness(state, now=1000.0 + sup.HEARTBEAT_TIMEOUT_S + 1)
        self.assertTrue(state["stale"])


class PublishExportTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_dir = sup.EXPORT_DIR
        self._orig_file = sup.EXPORT_FILE
        sup.EXPORT_DIR = self._tmpdir.name + "/esp32"
        sup.EXPORT_FILE = sup.EXPORT_DIR + "/esp32-public.json"

    def tearDown(self):
        sup.EXPORT_DIR = self._orig_dir
        sup.EXPORT_FILE = self._orig_file
        self._tmpdir.cleanup()

    def _read(self):
        with open(sup.EXPORT_FILE) as f:
            return json.load(f)

    def test_writes_expected_shape(self):
        state = sup.fresh_state()
        state["connected"] = True
        state["fw"] = "0.1.0"
        state["sensors"] = {"temp_internal": {"ok": True, "value": 30.0, "unit": "C"}}
        sup.publish_export(state, 0.0, now=1000.0, now_wall=1700000000.0)
        data = self._read()
        self.assertTrue(data["connected"])
        self.assertEqual(data["fw_version"], "0.1.0")
        self.assertEqual(data["generated_at"], 1700000000)
        self.assertEqual(data["sensors"]["temp_internal"]["value"], 30.0)

    def test_ds18b20_probes_enriched_with_configured_names(self):
        state = sup.fresh_state()
        state["connected"] = True
        state["sensors"] = {
            "ds18b20": {
                "bus_ok": True,
                "probes": {
                    "28ff641e04170378": {"ok": True, "value": 21.4, "unit": "C"},
                    "28aa112233445566": {"ok": True, "value": 4.0, "unit": "C"},
                },
            },
        }
        roles = {"28ff641e04170378": {"name": "Enclosure", "assigned_at": 1.0}}
        sup.publish_export(state, 0.0, now=1000.0, ds18b20_roles=roles)
        data = self._read()
        probes = data["sensors"]["ds18b20"]["probes"]
        self.assertEqual(probes["28ff641e04170378"]["name"], "Enclosure")
        self.assertIsNone(probes["28aa112233445566"]["name"])  # unnamed, not fabricated

    def test_ds18b20_probes_enriched_with_physical_index(self):
        state = sup.fresh_state()
        state["connected"] = True
        state["sensors"] = {
            "ds18b20": {
                "bus_ok": True,
                "probes": {"28ff641e04170378": {"ok": True, "value": 21.4, "unit": "C"}},
            },
        }
        roles = {"28ff641e04170378": {"name": None, "commissioned": True, "physical_index": 3}}
        sup.publish_export(state, 0.0, now=1000.0, ds18b20_roles=roles)
        data = self._read()
        probe = data["sensors"]["ds18b20"]["probes"]["28ff641e04170378"]
        self.assertEqual(probe["physical_index"], 3)
        self.assertIsNone(probe["name"])  # commissioned, but never named - not fabricated

    def test_commissioned_map_includes_a_probe_missing_from_this_cycle(self):
        """The whole point of the top-level 'commissioned' map: a
        commissioned ROM that isn't currently reporting must still be
        knowable as 'expected but missing' - impossible to derive from
        'probes' alone, since it simply won't be a key there."""
        state = sup.fresh_state()
        state["connected"] = True
        state["sensors"] = {"ds18b20": {"bus_ok": True, "probes": {}}}
        roles = {"28ff641e04170378": {"name": "Enclosure", "commissioned": True, "physical_index": 1}}
        sup.publish_export(state, 0.0, now=1000.0, ds18b20_roles=roles)
        data = self._read()
        commissioned = data["sensors"]["ds18b20"]["commissioned"]
        self.assertEqual(commissioned["28ff641e04170378"], {"name": "Enclosure", "physical_index": 1})
        self.assertNotIn("28ff641e04170378", data["sensors"]["ds18b20"]["probes"])

    def test_uncommissioned_named_legacy_entry_never_appears_in_commissioned_map(self):
        state = sup.fresh_state()
        state["connected"] = True
        state["sensors"] = {"ds18b20": {"bus_ok": True, "probes": {}}}
        roles = {"28ff641e04170378": {"name": "Legacy", "commissioned": False}}
        sup.publish_export(state, 0.0, now=1000.0, ds18b20_roles=roles)
        data = self._read()
        self.assertEqual(data["sensors"]["ds18b20"]["commissioned"], {})

    def test_ds18b20_enrichment_never_mutates_the_live_state_dict(self):
        state = sup.fresh_state()
        state["sensors"] = {"ds18b20": {"bus_ok": True, "probes": {"28ff641e04170378": {"ok": True, "value": 1.0}}}}
        original_probe = state["sensors"]["ds18b20"]["probes"]["28ff641e04170378"]
        sup.publish_export(state, 0.0, now=1000.0, ds18b20_roles={"28ff641e04170378": {"name": "X"}})
        self.assertNotIn("name", original_probe)  # the live in-memory state is untouched

    def test_no_ds18b20_block_and_no_roles_publishes_cleanly(self):
        state = sup.fresh_state()
        state["sensors"] = {"temp_internal": {"ok": True, "value": 30.0}}
        sup.publish_export(state, 0.0, now=1000.0, ds18b20_roles=None)
        data = self._read()
        self.assertNotIn("ds18b20", data["sensors"])

    def test_throttled_within_publish_interval(self):
        state = sup.fresh_state()
        last = sup.publish_export(state, 0.0, now=1000.0)
        before = Path(sup.EXPORT_FILE).stat().st_mtime
        last2 = sup.publish_export(state, last, now=1000.5)
        self.assertEqual(last, last2)
        after = Path(sup.EXPORT_FILE).stat().st_mtime
        self.assertEqual(before, after)

    def test_publishes_again_after_interval(self):
        state = sup.fresh_state()
        last = sup.publish_export(state, 0.0, now=1000.0)
        last2 = sup.publish_export(state, last, now=1000.0 + sup.EXPORT_PUBLISH_INTERVAL_S + 1)
        self.assertGreater(last2, last)

    def test_disconnected_state_exports_cleanly(self):
        state = sup.fresh_state()
        sup.publish_export(state, 0.0, now=1000.0)
        data = self._read()
        self.assertFalse(data["connected"])
        self.assertEqual(data["sensors"], {})


class ClientReaderTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_file = client.EXPORT_FILE
        client.EXPORT_FILE = self._tmpdir.name + "/esp32-public.json"

    def tearDown(self):
        client.EXPORT_FILE = self._orig_file
        self._tmpdir.cleanup()

    def _write(self, data):
        with open(client.EXPORT_FILE, "w") as f:
            json.dump(data, f)

    def test_missing_export_reports_not_connected(self):
        diag = client.get_diagnostics()
        self.assertFalse(diag["connected"])
        self.assertTrue(diag["stale"])

    def test_fresh_connected_export_with_good_reading(self):
        self._write({
            "generated_at": int(time.time()), "connected": True, "stale": False,
            "sensors": {"temp_internal": {"ok": True, "value": 31.2, "unit": "C"}},
            "capabilities": ["temp_internal"],
        })
        diag = client.get_diagnostics()
        self.assertTrue(diag["connected"])
        self.assertEqual(client.read_temp_internal(), 31.2)

    def test_old_generated_at_treated_as_stale_export(self):
        self._write({
            "generated_at": int(time.time()) - 999, "connected": True, "stale": False,
            "sensors": {"temp_internal": {"ok": True, "value": 31.2}},
        })
        diag = client.get_diagnostics()
        self.assertTrue(diag["stale"])
        self.assertIsNone(client.read_temp_internal())

    def test_sensor_reporting_not_ok_returns_none(self):
        self._write({
            "generated_at": int(time.time()), "connected": True, "stale": False,
            "sensors": {"temp_internal": {"ok": False, "err": "read_failed"}},
        })
        self.assertIsNone(client.read_temp_internal())

    def test_corrupt_json_degrades_cleanly(self):
        with open(client.EXPORT_FILE, "w") as f:
            f.write("{not valid json")
        diag = client.get_diagnostics()
        self.assertFalse(diag["connected"])
        self.assertIsNone(client.read_temp_internal())

    # --- read_ds18b20_probes_ok() / read_ds18b20_probes_commissioned()
    # (2026-09-08, hardware-awareness phase HARDWARE_SIGNALS pair)

    def test_ds18b20_signals_none_when_not_connected(self):
        self.assertIsNone(client.read_ds18b20_probes_ok())
        self.assertIsNone(client.read_ds18b20_probes_commissioned())

    def test_ds18b20_signals_zero_when_nothing_ever_commissioned(self):
        self._write({
            "generated_at": int(time.time()), "connected": True, "stale": False,
            "sensors": {"ds18b20": {"bus_ok": True, "probes": {}, "commissioned": {}}},
        })
        self.assertEqual(client.read_ds18b20_probes_ok(), 0)
        self.assertEqual(client.read_ds18b20_probes_commissioned(), 0)

    def test_ds18b20_signals_count_only_commissioned_ok_probes(self):
        self._write({
            "generated_at": int(time.time()), "connected": True, "stale": False,
            "sensors": {"ds18b20": {
                "bus_ok": True,
                "probes": {
                    "aaa": {"ok": True, "value": 1.0},
                    "bbb": {"ok": False, "err": "disconnected"},
                    "ccc": {"ok": True, "value": 2.0},  # not commissioned - excluded from both counts
                },
                "commissioned": {"aaa": {"name": None, "physical_index": 1}, "bbb": {"name": None, "physical_index": 2}},
            }},
        })
        self.assertEqual(client.read_ds18b20_probes_ok(), 1)
        self.assertEqual(client.read_ds18b20_probes_commissioned(), 2)

    def test_ds18b20_signals_none_when_export_stale(self):
        self._write({
            "generated_at": int(time.time()) - 999, "connected": True, "stale": False,
            "sensors": {"ds18b20": {"bus_ok": True, "probes": {}, "commissioned": {"aaa": {}}}},
        })
        self.assertIsNone(client.read_ds18b20_probes_ok())
        self.assertIsNone(client.read_ds18b20_probes_commissioned())


class _StopLoop(Exception):
    pass


class DisconnectedLoopPacingTests(unittest.TestCase):
    """Regression (2026-12-13): with the supervisor bridge absent, run()'s
    loop had nothing that blocked and used 100% of a CPU core."""

    def test_idle_wait_until_next_attempt_capped_at_read_timeout(self):
        self.assertAlmostEqual(sup.disconnected_idle_s(100.0, 100.4), 0.4)
        self.assertEqual(sup.disconnected_idle_s(100.0, 150.0), sup.SERIAL_READ_TIMEOUT_S)

    def test_idle_wait_never_negative(self):
        # A reconnect that is already due (device just disappeared) waits 0.
        self.assertEqual(sup.disconnected_idle_s(100.0, 90.0), 0.0)

    def test_run_sleeps_every_iteration_while_bridge_absent(self):
        clock = {"t": 1000.0}
        sleeps, publishes = [], []

        def fake_sleep(s):
            self.assertGreaterEqual(s, 0.0)
            sleeps.append(s)
            clock["t"] += s
            if len(sleeps) >= 20:
                raise _StopLoop()

        def fake_publish(state, last, now, **kw):
            publishes.append(now)
            if len(publishes) > 25:  # spinning without sleeping
                raise _StopLoop()
            return last

        saved = (sup.find_device_path, sup.publish_export, sup.ds18b20_roles_module,
                 sup.time.sleep, sup.time.monotonic, sup.serial)
        sup.find_device_path = lambda: None
        sup.publish_export = fake_publish
        sup.ds18b20_roles_module = None
        sup.time.sleep = fake_sleep
        sup.time.monotonic = lambda: clock["t"]
        if sup.serial is None:
            sup.serial = object()  # run() only checks that pyserial imported
        try:
            with self.assertRaises(_StopLoop):
                sup.run()
        finally:
            (sup.find_device_path, sup.publish_export, sup.ds18b20_roles_module,
             sup.time.sleep, sup.time.monotonic, sup.serial) = saved
        self.assertEqual(len(sleeps), 20, "loop iterated without waiting")
        self.assertEqual(len(publishes), len(sleeps))
        # Time actually advanced, at most one read timeout per iteration.
        self.assertGreater(clock["t"], 1000.0 + 10)
        self.assertTrue(all(s <= sup.SERIAL_READ_TIMEOUT_S for s in sleeps))


if __name__ == "__main__":
    unittest.main()

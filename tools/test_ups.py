#!/usr/bin/env python3
"""
Tests for piratebox_ups.py (Waveshare UPS HAT (D) monitoring,
2026-12-03). The real INA219 is never touched: a fake SMBus encodes
registers exactly as the chip sends them (MSB first, which an SMBus
word read delivers byte-swapped), so the decoding path itself is under
test, not bypassed. Also asserts the module never writes to the bus.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import piratebox_ups as ups

POR_CONFIG = 0x399F  # INA219 power-on default: 32V, PGA /8 (320mV), 12-bit, continuous


def _word_as_smbus_returns(value: int) -> int:
    return ((value & 0xFF) << 8) | ((value >> 8) & 0xFF)


def _bus_reg(voltage_v: float) -> int:
    return (int(round(voltage_v / 0.004)) << 3) | 0x2  # CNVR set, OVF clear


def _shunt_reg(shunt_mv: float) -> int:
    return int(round(shunt_mv / 0.01)) & 0xFFFF


def _regs(voltage_v, battery_current_a, config=POR_CONFIG, ohms=None):
    """battery_current_a: + charging, - discharging (module convention)."""
    shunt_mv = -battery_current_a * (ohms or ups.SHUNT_OHMS) * 1000.0
    return {"config": config, "shunt": _shunt_reg(shunt_mv), "bus": _bus_reg(voltage_v)}


class FakeSMBusModule:
    """Stands in for the smbus2 module. `registers=None` = no ACK."""

    def __init__(self, registers=None, open_error=None):
        self.registers = registers
        self.open_error = open_error
        self.writes = []
        self.closed = 0
        outer = self

        class SMBus:
            def __init__(self, bus_number):
                if outer.open_error:
                    raise OSError(outer.open_error)

            def read_word_data(self, address, register):
                if outer.registers is None or address != ups.INA219_ADDRESS:
                    raise OSError(5, "Input/output error")
                name = {0x00: "config", 0x01: "shunt", 0x02: "bus"}[register]
                return _word_as_smbus_returns(outer.registers[name])

            def __getattr__(self, name):
                if name.startswith("write"):
                    def record(*a, **k):
                        outer.writes.append((name, a))
                    return record
                raise AttributeError(name)

            def close(self):
                outer.closed += 1

        self.SMBus = SMBus


def _raw(voltage_v, current_a, config=POR_CONFIG, ohms=None):
    return ups.read_raw(smbus_module=FakeSMBusModule(_regs(voltage_v, current_a, config, ohms)))


class DecodeTests(unittest.TestCase):
    def test_round_trip_voltage_and_current(self):
        m = ups.interpret_registers(_regs(3.912, -0.84))
        self.assertAlmostEqual(m["battery_voltage_v"], 3.912, places=3)
        self.assertAlmostEqual(m["battery_current_a"], -0.84, places=2)
        self.assertAlmostEqual(m["battery_power_w"], 0.84 * 3.912, places=1)
        self.assertTrue(m["voltage_valid"] and m["current_valid"])

    def test_raw_positive_shunt_is_discharge(self):
        m = ups.interpret_registers({"config": POR_CONFIG, "shunt": _shunt_reg(40.0), "bus": _bus_reg(3.8)})
        self.assertLess(m["battery_current_a"], 0)

    def test_negative_shunt_twos_complement(self):
        m = ups.interpret_registers({"config": POR_CONFIG, "shunt": _shunt_reg(-50.0), "bus": _bus_reg(4.0)})
        self.assertAlmostEqual(m["shunt_mv"], -50.0, places=2)
        self.assertAlmostEqual(m["battery_current_a"], 5.0, places=2)   # provisional 0.01 ohm
        m = ups.interpret_registers({"config": POR_CONFIG, "shunt": _shunt_reg(-50.0), "bus": _bus_reg(4.0)}, 0.05)
        self.assertAlmostEqual(m["battery_current_a"], 1.0, places=2)   # schematic value still selectable

    def test_implausible_voltage_is_invalid_not_reported(self):
        m = ups.interpret_registers(_regs(0.0, 0.0))
        self.assertFalse(m["voltage_valid"])
        self.assertIsNone(m["battery_voltage_v"])
        self.assertIsNone(m["battery_current_a"])
        self.assertIn("voltage_out_of_range", m["problems"])

    def test_dead_config_register_invalidates(self):
        m = ups.interpret_registers(_regs(3.9, -0.5, config=0xFFFF))
        self.assertFalse(m["voltage_valid"])
        self.assertIn("config_implausible", m["problems"])

    def test_saturated_shunt_keeps_voltage_drops_current(self):
        # PGA /2 (80mV) as the vendor demo configures it; 2A over 0.05R = 100mV.
        demo_config = (0 << 13) | (1 << 11) | (0xD << 7) | (0xD << 3) | 0x7
        regs = {"config": demo_config, "shunt": _shunt_reg(80.0), "bus": _bus_reg(3.7)}
        m = ups.interpret_registers(regs)
        self.assertTrue(m["voltage_valid"])
        self.assertFalse(m["current_valid"])
        self.assertIn("shunt_saturated", m["problems"])

    def test_pga_full_scale(self):
        self.assertEqual(ups.shunt_full_scale_mv(POR_CONFIG), 320.0)


class ReadRawTests(unittest.TestCase):
    def test_no_ack(self):
        fake = FakeSMBusModule(registers=None)
        r = ups.read_raw(smbus_module=fake)
        self.assertEqual(r["result"], "no_ack")
        self.assertIsNone(r["registers"])
        self.assertEqual(fake.closed, 1)

    def test_bus_open_failure(self):
        r = ups.read_raw(smbus_module=FakeSMBusModule(open_error="no /dev/i2c-1"))
        self.assertEqual(r["result"], "no_ack")

    def test_never_writes(self):
        fake = FakeSMBusModule(_regs(3.9, -0.8))
        ups.read_raw(smbus_module=fake)
        self.assertEqual(fake.writes, [])
        self.assertEqual(fake.closed, 1)


class EstimateTests(unittest.TestCase):
    def test_percent_bounds_and_monotonic(self):
        self.assertEqual(ups.estimate_percent(2.9), 0)
        self.assertEqual(ups.estimate_percent(4.25), 100)
        self.assertIsNone(ups.estimate_percent(None))
        values = [ups.estimate_percent(v / 100) for v in range(300, 421)]
        self.assertEqual(values, sorted(values))

    def test_flow_and_source(self):
        self.assertEqual(ups.classify_flow(0.6), "charging")
        self.assertEqual(ups.classify_flow(-0.9), "discharging")
        self.assertEqual(ups.classify_flow(0.01), "idle")
        self.assertEqual(ups.classify_flow(None), "unknown")
        self.assertEqual(ups.infer_power_source("idle"), "external")
        self.assertEqual(ups.infer_power_source("discharging"), "battery")
        self.assertEqual(ups.infer_power_source("unknown"), "unknown")


class AlertTests(unittest.TestCase):
    def _run(self, voltages, source="battery", state=None):
        state = state or ups._fresh_state()
        all_events = []
        for v in voltages:
            state, ev = ups.step_alerts(state, v, source)
            all_events += ev
        return state, all_events

    def test_single_transient_dip_does_not_alert(self):
        state, events = self._run([3.9, 3.25, 3.9, 3.9])
        self.assertEqual(state["level"], "normal")
        self.assertEqual(events, [])

    def test_sustained_low_escalates_once(self):
        state, events = self._run([3.45] * 6)
        self.assertEqual(state["level"], "low")
        self.assertEqual(events, ["battery_low"])

    def test_oscillating_across_critical_still_alerts_low(self):
        state, events = self._run([3.31, 3.29, 3.31, 3.29, 3.31])
        self.assertEqual(state["level"], "low")
        self.assertEqual(events, ["battery_low"])

    def test_low_then_critical_emits_both_in_order(self):
        state, events = self._run([3.45, 3.45, 3.45, 3.25, 3.25, 3.25])
        self.assertEqual(state["level"], "critical")
        self.assertEqual(events, ["battery_low", "battery_critical"])

    def test_sustained_critical(self):
        state, events = self._run([3.25] * 3)
        self.assertEqual(state["level"], "critical")
        self.assertEqual(events, ["battery_critical"])

    def test_hysteresis_prevents_flapping(self):
        state, _ = self._run([3.45] * 3)
        state, events = self._run([3.52, 3.49, 3.55, 3.48], state=state)
        self.assertEqual(state["level"], "low")
        self.assertEqual(events, [])
        state, _ = self._run([3.61], state=state)
        self.assertEqual(state["level"], "normal")

    def test_external_power_clears_alert(self):
        state, _ = self._run([3.25] * 3)
        state, events = self._run([3.28], source="external", state=state)
        self.assertEqual(state["level"], "normal")
        self.assertEqual(events, [])

    def test_external_power_never_raises_alert(self):
        state, events = self._run([3.2] * 10, source="external")
        self.assertEqual(state["level"], "normal")
        self.assertEqual(events, [])


class SourceTests(unittest.TestCase):
    def _run(self, sources, state=None):
        state = state or ups._fresh_state()
        events = []
        for s in sources:
            state, ev = ups.step_source(state, s)
            events += ev
        return state, events

    def test_first_source_adopted_silently(self):
        state, events = self._run(["external"])
        self.assertEqual(state["source"], "external")
        self.assertEqual(events, [])

    def test_unplug_and_replug(self):
        _, events = self._run(["external", "battery", "battery", "battery", "external", "external"])
        self.assertEqual(events, ["on_battery", "external_power_restored"])

    def test_one_poll_blip_ignored(self):
        _, events = self._run(["external", "battery", "external", "external"])
        self.assertEqual(events, [])

    def test_unknown_never_transitions(self):
        state, events = self._run(["battery", "unknown", "unknown", "battery"])
        self.assertEqual(events, [])
        self.assertEqual(state["source"], "battery")


class BuildStatusTests(unittest.TestCase):
    def test_unavailable_block_has_no_fabricated_values(self):
        block, state, events = ups.build_status(ups.read_raw(smbus_module=FakeSMBusModule(None)), None, 100)
        self.assertEqual(block["monitor"], "UNAVAILABLE")
        for k in ("measured", "derived", "inferred", "estimated"):
            self.assertIsNone(block[k])
        self.assertEqual(events, [])

    def test_no_smbus_is_unknown(self):
        block, _, _ = ups.build_status({"result": "no_smbus", "registers": None, "error": "x"}, None, 0)
        self.assertEqual(block["monitor"], "UNKNOWN")

    def test_discharging_withholds_runtime_while_settling(self):
        block, _, _ = ups.build_status(_raw(3.85, -1.45), None, 0)
        self.assertEqual(block["monitor"], "AVAILABLE")
        self.assertEqual(block["inferred"], {"flow": "discharging", "power_source": "battery"})
        self.assertIsNone(block["estimated"]["runtime_hours"])
        self.assertIn("first 10 minutes", block["estimated"]["runtime_basis"])
        self.assertFalse(block["calibration"]["shunt_scale_verified"])
        self.assertTrue(block["calibration"]["provisional"])
        self.assertEqual(block["estimated"]["percent_kind"], "usable_before_shutdown")

    def _run(self, v, a, minutes, cal=None):
        state = None
        for k in range(int(minutes * 2) + 1):
            block, state, _ = ups.build_status(_raw(v, a, ohms=cal["shunt_ohms"] if cal else None), state, k * 30, cal)
        return block

    def test_runtime_range_after_settling_matches_the_reference_run(self):
        # Reference run: 4.00 V at 08:14 -> 3.40 V at 13:29 = 5.25 h at ~5.5 W;
        # 3.60 V at 12:04 -> 1.4 h.
        b = self._run(4.00, -1.37, 11)
        lo, hi = b["estimated"]["runtime_range_hours"]
        self.assertTrue(lo <= 5.25 <= hi and hi - lo <= 3.0, (lo, hi))
        b = self._run(3.60, -1.53, 11)
        lo, hi = b["estimated"]["runtime_range_hours"]
        self.assertTrue(lo <= 1.4 <= hi and hi - lo <= 1.5, (lo, hi))
        self.assertIn("one observed discharge", b["estimated"]["runtime_basis"])

    def test_runtime_withheld_for_unusual_load_or_other_calibration(self):
        b = self._run(3.80, -0.8, 11)           # ~3 W: outside the observed 4.9-7.4 W
        self.assertIsNone(b["estimated"]["runtime_range_hours"])
        self.assertIn("outside the range", b["estimated"]["runtime_basis"])
        cal = {"shunt_ohms": 0.05, "source": "test", "error": None}
        b = self._run(3.80, -0.3, 11, cal)
        self.assertIsNone(b["estimated"]["runtime_range_hours"])
        self.assertIn("calibration differs", b["estimated"]["runtime_basis"])
        self.assertFalse(b["calibration"]["provisional"])

    def test_flow_thresholds_identical_in_millivolts_at_both_calibrations(self):
        for mv, want in ((-2.5, "charging"), (-2.4, "idle"), (7.4, "idle"), (7.5, "discharging"), (None, "unknown")):
            self.assertEqual(ups.classify_flow_mv(mv), want)
        self.assertEqual(ups.classify_flow(-0.15, 0.05), "discharging")
        self.assertEqual(ups.classify_flow(-0.75, 0.01), "discharging")
        self.assertEqual(ups.classify_flow(-0.5, 0.01), "idle")

    def test_usable_percent_and_curve(self):
        self.assertEqual(ups.usable_percent(4.15), 100)
        self.assertEqual(ups.usable_percent(3.40), 0)
        self.assertEqual(ups.usable_percent(3.2), 0)
        vals = [ups.usable_percent(v / 100) for v in range(330, 420)]
        self.assertEqual(vals, sorted(vals))
        e = [x[1] for x in ups.DISCHARGE_CURVE_WH]
        self.assertEqual(e, sorted(e))
        self.assertLessEqual(e[-1], ups.PACK_NOMINAL_WH)

    def test_calibration_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.conf")
            self.assertEqual(ups.load_calibration(p)["shunt_ohms"], 0.01)
            open(p, "w").write("# revert\nshunt_ohms=0.05\n")
            self.assertEqual(ups.load_calibration(p)["shunt_ohms"], 0.05)
            open(p, "w").write("shunt_ohms=7\n")
            c = ups.load_calibration(p)
            self.assertEqual((c["shunt_ohms"], bool(c["error"])), (0.01, True))

    def test_charging_has_no_runtime(self):
        block, _, _ = ups.build_status(_raw(4.05, 1.2), None, 0)
        self.assertEqual(block["inferred"]["flow"], "charging")
        self.assertIsNone(block["estimated"]["runtime_basis"])

    def test_monitor_lost_and_restored_events(self):
        _, state, _ = ups.build_status(_raw(3.9, -0.8), None, 0)
        _, state, ev1 = ups.build_status(ups.read_raw(smbus_module=FakeSMBusModule(None)), state, 30)
        _, state, ev2 = ups.build_status(_raw(3.9, -0.8), state, 60)
        self.assertEqual(ev1, ["ups_monitor_lost"])
        self.assertEqual(ev2, ["ups_monitor_restored"])

    def test_never_detected_produces_no_events(self):
        state = None
        for t in range(5):
            _, state, ev = ups.build_status(ups.read_raw(smbus_module=FakeSMBusModule(None)), state, t)
            self.assertEqual(ev, [])

    def test_block_is_json_serialisable(self):
        block, _, _ = ups.build_status(_raw(3.7, -1.1), None, 0)
        json.dumps(block)


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "ups-state.json")
        self.history = os.path.join(self.tmp.name, "device-history.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_events_preserve_existing_history_keys(self):
        with open(self.history, "w") as f:
            json.dump({"boot_events": [1, 2], "undervoltage_daily": [{"day_start": 0, "count": 3}],
                       "history_started_at": 1}, f)
        ups.append_power_events(["on_battery"], 500, self.history)
        with open(self.history) as f:
            data = json.load(f)
        self.assertEqual(data["boot_events"], [1, 2])
        self.assertEqual(data["undervoltage_daily"][0]["count"], 3)
        self.assertEqual(data["history_started_at"], 1)
        self.assertEqual(data["power_events"], [{"t": 500, "type": "on_battery"}])

    def test_events_bounded(self):
        ups.append_power_events(["x"] * (ups.POWER_EVENTS_MAX + 20), 1, self.history)
        with open(self.history) as f:
            self.assertEqual(len(json.load(f)["power_events"]), ups.POWER_EVENTS_MAX)

    def test_no_events_no_write(self):
        ups.append_power_events([], 1, self.history)
        self.assertFalse(os.path.exists(self.history))

    def test_corrupt_history_starts_fresh(self):
        with open(self.history, "w") as f:
            f.write("{not json")
        ups.append_power_events(["on_battery"], 9, self.history)
        with open(self.history) as f:
            self.assertEqual(json.load(f)["power_events"][0]["type"], "on_battery")

    def test_poll_end_to_end_unplug(self):
        def tick(t, v, a):
            return ups.poll(t, self.state, self.history, FakeSMBusModule(_regs(v, a)))
        tick(0, 4.1, 0.0)
        tick(30, 4.0, -0.9)
        block = tick(60, 4.0, -0.9)
        self.assertEqual(block["events_this_poll"], ["on_battery"])
        with open(self.history) as f:
            self.assertEqual([e["type"] for e in json.load(f)["power_events"]], ["on_battery"])

    def test_corrupt_state_file_recovers(self):
        with open(self.state, "w") as f:
            f.write("garbage")
        block = ups.poll(0, self.state, self.history, FakeSMBusModule(_regs(3.9, 0.3)))
        self.assertEqual(block["monitor"], "AVAILABLE")

    def test_status_cli_always_emits_json(self):
        import io
        from contextlib import redirect_stdout
        orig = ups.poll
        ups.poll = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                rc = ups.main(["--status"])
        finally:
            ups.poll = orig
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["monitor"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()

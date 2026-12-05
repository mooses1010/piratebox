#!/usr/bin/env python3
"""
Tests for piratebox_ups_shutdown.py (low-battery graceful shutdown,
2026-12-03) and its wiring into piratebox_ups.poll(). Nothing here can
power anything off: evaluate() is pure, and the poll() integration tests
inject a fake poweroff runner, a temp state/history/config and a temp
test-request path. A guard fails the suite if the real POWEROFF_CMD is
ever reached through subprocess.run.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import piratebox_ups as ups  # noqa: E402
import piratebox_ups_shutdown as sd  # noqa: E402

T0 = 1_800_000_000
UP = 3600  # past boot grace


def cfg(mode="enabled", **over):
    text = f"mode={mode}\n" + "".join(f"{k}={v}\n" for k, v in over.items())
    return sd.parse_config(text)


class Sim:
    """Feeds 30 s ticks through evaluate() like the status timer does."""

    def __init__(self, config=None, uptime=UP):
        self.cfg = config or cfg()
        self.state = None
        self.t = T0
        self.uptime = uptime
        self.events = []
        self.poweroffs = 0
        self.status = None

    def tick(self, v, flow="discharging", dt=30, test=False):
        self.t += dt
        if self.uptime is not None:
            self.uptime += dt
        self.state, ev, off, self.status = sd.evaluate(self.state, self.cfg, {"voltage": v, "flow": flow},
                                                       self.t, self.uptime, test)
        self.events += [e["type"] for e in ev]
        self.raw_events = getattr(self, "raw_events", []) + ev
        self.poweroffs += int(off)
        return self.status["state"]

    def run(self, volts, flow="discharging"):
        return [self.tick(v, flow) for v in volts]


class ConfigTests(unittest.TestCase):
    def test_missing_file_is_disabled(self):
        c = sd.parse_config(None)
        self.assertEqual(c["mode"], "disabled")
        self.assertEqual(c["threshold_v"], 3.40)

    def test_unknown_mode_is_disabled_with_error(self):
        c = sd.parse_config("mode=yes\n")
        self.assertEqual(c["mode"], "disabled")
        self.assertIn("unknown", c["config_error"])

    def test_threshold_outside_bounds_falls_back(self):
        c = cfg(threshold_v="3.0")
        self.assertEqual(c["threshold_v"], 3.40)
        self.assertIsNotNone(c["config_error"])
        self.assertEqual(cfg(threshold_v="3.45")["threshold_v"], 3.45)
        self.assertEqual(cfg(threshold_v="abc")["threshold_v"], 3.40)

    def test_floor_must_be_below_threshold(self):
        c = cfg(threshold_v="3.32", floor_v="3.35")
        self.assertLess(c["floor_v"], c["threshold_v"])
        self.assertIsNotNone(c["config_error"])

    def test_sustain_bounds(self):
        self.assertEqual(cfg(sustain_samples="2")["sustain_samples"], 5)
        self.assertEqual(cfg(sustain_samples="6")["sustain_samples"], 6)

    def test_comments_ignored(self):
        self.assertEqual(sd.parse_config("# mode=enabled\nmode=dry-run # x\n")["mode"], "dry-run")


class NormalOperation(unittest.TestCase):
    def test_disabled_never_acts(self):
        s = Sim(cfg("disabled"))
        states = s.run([3.10] * 12)
        self.assertEqual(set(states), {"disabled"})
        self.assertEqual((s.poweroffs, s.events), (0, []))

    def test_normal_battery_operation_monitors_only(self):
        s = Sim()
        states = s.run([3.95, 3.93, 3.90, 3.88, 3.86, 3.84, 3.80, 3.75, 3.70, 3.60, 3.50, 3.45])
        self.assertEqual(set(states), {"monitoring"})
        self.assertEqual((s.poweroffs, s.events), (0, []))

    def test_external_power_charging_is_armed(self):
        s = Sim()
        states = s.run([3.60, 3.61, 3.62, 3.62, 3.63], flow="charging")
        self.assertEqual(states[-1], "armed")
        self.assertEqual(s.poweroffs, 0)


class SustainedLow(unittest.TestCase):
    def test_sustained_low_triggers_once(self):
        s = Sim()
        states = s.run([3.45, 3.42, 3.39, 3.38, 3.37, 3.36, 3.35, 3.34])
        self.assertIn("pending", states)
        self.assertEqual(states[-1], "triggered")
        self.assertEqual(s.poweroffs, 1)
        self.assertEqual(s.events.count("autoshutdown_triggered"), 1)
        self.assertEqual(s.events[0], "autoshutdown_pending")

    def test_trigger_timing_is_about_two_minutes(self):
        s = Sim()
        s.run([3.60] * 3)
        first_low = s.t + 30
        while s.tick(3.38) != "triggered":
            self.assertLess(s.t - first_low, 600)
        # 5 lows of a 6-sample window: first low + 4 ticks = 120 s.
        self.assertEqual(s.t - first_low, 120)

    def test_floor_triggers_fast(self):
        s = Sim()
        s.run([3.45] * 6)
        states = s.run([3.32, 3.24, 3.20])   # steep knee, plausible per-tick steps
        self.assertEqual(states[-1], "triggered")
        self.assertEqual(s.status["trigger_kind"], "floor")
        self.assertEqual(s.poweroffs, 1)

    def test_oscillating_near_threshold_still_triggers(self):
        s = Sim()
        s.run([3.42, 3.38, 3.39, 3.38, 3.41, 3.37, 3.36])
        self.assertEqual(s.status["state"], "triggered")


class RealDischarge20261205(unittest.TestCase):
    def test_pending_to_trigger_65s_is_consistent_with_5_of_6_over_2_5_min(self):
        """2026-12-05: autoshutdown_pending 13:27:57 (3.396 V), dry-run
        trigger 13:29:02 (3.392 V) - 65 s apart. Near the threshold the
        readings alternate; 'pending' needs 2 CONSECUTIVE lows, the trigger
        needs 5 of the last 6 over >= 120 s, so lows from before 'pending'
        count. Pattern L H L L L L: pending at the 4th tick, trigger 2 ticks
        (~65 s at the real ~32 s cadence) later, window span 160 s."""
        s = Sim(cfg("dry-run"))
        s.run([3.45, 3.43, 3.41])
        for v in (3.398, 3.401):
            s.tick(v, dt=32)
        self.assertNotIn("autoshutdown_pending", s.events)
        s.tick(3.397, dt=32)
        s.tick(3.396, dt=32)
        self.assertEqual(s.status["state"], "pending")
        t_pending = s.t
        s.tick(3.395, dt=33)
        s.tick(3.392, dt=32)
        self.assertEqual(s.status["state"], "triggered")
        self.assertEqual(s.t - t_pending, 65)
        ev = [e for e in s.raw_events if e["type"] == "autoshutdown_dry_run"][0]
        self.assertEqual((ev["lows"], ev["of"], ev["basis"]), (5, 6, "sustained"))
        self.assertGreaterEqual(ev["span_s"], 120)

    def test_two_lows_alone_never_trigger_within_65s(self):
        s = Sim()
        s.run([3.45] * 6)
        s.run([3.39, 3.39, 3.39])     # 3 lows, 60 s: pending only
        self.assertEqual(s.status["state"], "pending")
        self.assertEqual(s.poweroffs, 0)


class TransientsAndRecovery(unittest.TestCase):
    def test_single_dip_never_pends(self):
        s = Sim()
        states = s.run([3.55, 3.55, 3.30, 3.55, 3.56, 3.31, 3.55, 3.55])
        self.assertNotIn("pending", states)
        self.assertEqual((s.poweroffs, s.events), (0, []))

    def test_short_sag_pends_then_cancels(self):
        s = Sim()
        states = s.run([3.50, 3.38, 3.37, 3.46, 3.47, 3.50])
        self.assertIn("pending", states)
        self.assertEqual(states[-1], "monitoring")
        self.assertEqual(s.events, ["autoshutdown_pending", "autoshutdown_cancelled"])
        self.assertEqual(s.poweroffs, 0)

    def test_recovery_needs_margin_not_just_threshold(self):
        s = Sim()
        s.run([3.38, 3.38])
        self.assertEqual(s.status["state"], "pending")
        s.tick(3.41)
        s.tick(3.42)
        self.assertEqual(s.status["state"], "pending")  # < 3.45: not recovered yet

    def test_charging_cancels_pending(self):
        s = Sim()
        s.run([3.38, 3.37])
        s.tick(3.39, "charging")
        s.tick(3.40, "charging")
        self.assertEqual(s.status["state"], "armed")
        self.assertIn("autoshutdown_cancelled", s.events)
        s.run([3.40, 3.41, 3.41, 3.42], flow="charging")
        self.assertEqual(s.poweroffs, 0)

    def test_charging_claim_with_falling_voltage_is_not_trusted(self):
        # If the current sign were wrong, "charging" would really be a
        # discharge - the voltage would keep falling. Protection continues.
        s = Sim()
        s.run([3.45, 3.39, 3.38, 3.37, 3.36, 3.35, 3.34], flow="charging")
        self.assertEqual(s.status["state"], "triggered")
        self.assertEqual(s.poweroffs, 1)


class TelemetryQuality(unittest.TestCase):
    def test_missing_telemetry_is_never_evidence(self):
        s = Sim()
        states = s.run([None] * 20)
        self.assertEqual(set(states), {"no_data"})
        self.assertEqual((s.poweroffs, s.events), (0, []))

    def test_gap_restarts_detection(self):
        s = Sim()
        s.run([3.38, 3.38, 3.38])
        self.assertEqual(s.status["state"], "pending")
        s.run([None] * 4)                    # 120 s without a valid reading
        s.tick(3.38)
        self.assertNotEqual(s.status["state"], "triggered")
        self.assertIn("autoshutdown_cancelled", s.events)
        self.assertEqual(s.poweroffs, 0)

    def test_service_downtime_gap_restarts_detection(self):
        s = Sim()
        s.run([3.38, 3.38, 3.38, 3.38])
        s.tick(3.38, dt=300)                 # status timer didn't run for 5 min
        self.assertEqual(len(s.state["samples"]), 1)
        self.assertEqual(s.poweroffs, 0)

    def test_implausible_jump_is_held_back(self):
        s = Sim()
        s.run([3.70, 3.70])
        self.assertEqual(s.tick(3.10), "no_data")
        self.assertEqual(s.tick(3.70), "no_data")   # back far again: also held
        self.assertEqual(s.tick(3.70), "monitoring")
        self.assertEqual(s.poweroffs, 0)

    def test_invalid_reading_inside_pending_cannot_trigger_it(self):
        s = Sim()
        s.run([3.38, 3.38, 3.38, 3.38])
        s.tick(None)
        self.assertEqual(s.status["state"], "no_data")
        self.assertEqual(s.poweroffs, 0)

    def test_ambiguous_idle_does_not_suppress(self):
        # Near-zero current could be a real battery draw while the shunt
        # scale is unverified: voltage decides.
        s = Sim()
        s.run([3.45, 3.39, 3.38, 3.37, 3.36, 3.35, 3.34], flow="idle")
        self.assertEqual(s.status["state"], "triggered")

    def test_unknown_flow_does_not_suppress(self):
        s = Sim()
        s.run([3.39, 3.38, 3.37, 3.36, 3.35, 3.34], flow="unknown")
        self.assertEqual(s.status["state"], "triggered")


class DuplicatesRestartsAndModes(unittest.TestCase):
    def test_no_duplicate_poweroff(self):
        s = Sim()
        s.run([3.38] * 6)
        self.assertEqual(s.poweroffs, 1)
        s.run([3.37] * 10)                   # 5 more min, still running
        self.assertEqual(s.poweroffs, 1)
        self.assertEqual(s.events.count("autoshutdown_triggered"), 1)

    def test_one_retry_after_ten_minutes_then_stop(self):
        s = Sim()
        s.run([3.38] * 6)
        s.run([3.37] * 30)                   # 15 min, poweroff never happened
        self.assertEqual(s.poweroffs, 2)
        self.assertEqual(s.events.count("autoshutdown_retry"), 1)
        s.run([3.36] * 40)
        self.assertEqual(s.poweroffs, 2)

    def test_state_survives_round_trip_like_a_restart(self):
        s = Sim()
        s.run([3.38, 3.38, 3.38])
        persisted = json.loads(json.dumps(s.state))  # tmpfs JSON between ticks
        s.state = persisted
        s.run([3.38, 3.38, 3.38])
        self.assertEqual(s.status["state"], "triggered")
        self.assertEqual(s.poweroffs, 1)

    def test_corrupt_state_starts_fresh(self):
        s = Sim()
        s.state = {"phase": "triggered", "samples": "garbage"}
        s.tick(3.80)
        self.assertEqual(s.poweroffs, 0)

    def test_reboot_clears_state_and_boot_grace_holds(self):
        s = Sim(uptime=0)
        states = s.run([3.38] * 9)           # 4.5 min after boot
        self.assertNotIn("triggered", states)
        self.assertEqual(s.status["note"], "boot grace - shutdown held")
        s.run([3.38] * 2)                    # grace over
        self.assertEqual(s.status["state"], "triggered")
        self.assertEqual(s.poweroffs, 1)

    def test_dry_run_logs_never_powers_off_and_recovers(self):
        s = Sim(cfg("dry-run"))
        s.run([3.38] * 8)
        self.assertEqual(s.status["state"], "triggered")
        self.assertTrue(s.status["dry_run"])
        self.assertEqual(s.poweroffs, 0)
        self.assertEqual(s.events.count("autoshutdown_dry_run"), 1)
        s.run([3.60, 3.60], flow="charging")
        self.assertEqual(s.status["state"], "armed")
        self.assertEqual(s.events[-1], "autoshutdown_cancelled")

    def test_enabling_after_dry_run_trigger_acts_for_real(self):
        s = Sim(cfg("dry-run"))
        s.run([3.38] * 6)
        self.assertEqual(s.status["trigger_kind"], "dry-run")
        s.cfg = cfg("enabled")
        s.tick(3.37)
        self.assertEqual(s.status["state"], "triggered")
        self.assertEqual(s.status["trigger_kind"], "sustained")
        self.assertEqual(s.poweroffs, 1)

    def test_failed_operator_test_is_not_retried(self):
        s = Sim()
        s.tick(3.90, "charging", test=True)
        s.run([3.90] * 30, flow="charging")       # still running 15 min later
        self.assertEqual(s.poweroffs, 1)
        self.assertEqual(s.status["state"], "armed")

    def test_disabling_clears_everything(self):
        s = Sim()
        s.run([3.38] * 3)
        s.cfg = cfg("disabled")
        s.tick(3.38)
        self.assertEqual(s.state["phase"], "idle")
        self.assertEqual(s.status["state"], "disabled")

    def test_operator_test_request_fires_once_in_any_mode(self):
        s = Sim(cfg("disabled"))
        s.tick(3.90, "charging", test=True)
        self.assertEqual(s.poweroffs, 1)
        self.assertEqual(s.events, ["autoshutdown_test"])
        s.tick(3.90, "charging")
        self.assertEqual(s.poweroffs, 1)


class PollIntegration(unittest.TestCase):
    """Real poll() with fake I2C, temp files and a fake poweroff runner."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.state, self.history, self.conf, self.req = (str(d / n) for n in ("state.json", "hist.json", "conf", "req"))
        Path(self.conf).write_text("mode=enabled\n")
        self.calls = []
        # Guard: the real command must never run from this suite.
        real_run = subprocess.run

        def guard(cmd, *a, **k):
            if cmd == sd.POWEROFF_CMD:
                raise AssertionError("real poweroff reached")
            return real_run(cmd, *a, **k)
        self.patch = mock.patch.object(subprocess, "run", guard)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def runner(self, cmd, **kw):
        self.calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def poll(self, t, v, a=-0.8, smbus=None):
        from test_ups import FakeSMBusModule, _regs  # same fakes as tools/test_ups.py
        return ups.poll(t, self.state, self.history, smbus or FakeSMBusModule(_regs(v, a)),
                        config_path=self.conf, test_request_path=self.req, uptime_s=UP,
                        poweroff_runner=self.runner)

    def test_end_to_end_trigger_records_then_powers_off(self):
        for i in range(6):
            block = self.poll(T0 + 30 * i, 3.38)
        self.assertEqual(block["autoshutdown"]["state"], "triggered")
        self.assertEqual(block["autoshutdown"]["poweroff"], "requested")
        self.assertEqual(self.calls, [sd.POWEROFF_CMD])
        events = json.loads(Path(self.history).read_text())["power_events"]
        trig = [e for e in events if e["type"] == "autoshutdown_triggered"]
        self.assertEqual(len(trig), 1)
        self.assertEqual(trig[0]["v"], 3.38)

    def test_monitor_down_publishes_no_data(self):
        from test_ups import FakeSMBusModule
        block = self.poll(T0, None, smbus=FakeSMBusModule(None))
        self.assertEqual(block["monitor"], "UNAVAILABLE")
        self.assertEqual(block["autoshutdown"]["state"], "no_data")
        self.assertEqual(self.calls, [])

    def test_test_request_file_consumed_once(self):
        Path(self.req).write_text("x")
        os.utime(self.req, (T0, T0))
        self.poll(T0 + 10, 3.9, a=0.2)
        self.assertFalse(Path(self.req).exists())
        self.poll(T0 + 40, 3.9, a=0.2)
        self.assertEqual(self.calls, [sd.POWEROFF_CMD])

    def test_stale_test_request_ignored(self):
        Path(self.req).write_text("x")
        os.utime(self.req, (T0 - 3600, T0 - 3600))
        self.poll(T0, 3.9, a=0.2)
        self.assertEqual(self.calls, [])
        self.assertFalse(Path(self.req).exists())

    def test_failed_poweroff_is_recorded(self):
        def failing(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 1, "", "denied")
        self.runner = failing
        for i in range(6):
            block = self.poll(T0 + 30 * i, 3.38)
        self.assertEqual(block["autoshutdown"]["poweroff"], "failed rc=1")
        types = [e["type"] for e in json.loads(Path(self.history).read_text())["power_events"]]
        self.assertIn("autoshutdown_poweroff_failed", types)

    def test_missing_module_degrades_honestly(self):
        from test_ups import FakeSMBusModule, _regs
        block = ups.poll(T0, self.state, self.history, FakeSMBusModule(_regs(3.8, 0.2)), shutdown_module=None)
        self.assertEqual(block["autoshutdown"]["state"], "error")
        self.assertEqual(block["monitor"], "AVAILABLE")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    unittest.main()

#!/usr/bin/env python3
"""Voyages, standing orders, records, balance and quips (piratebox_rpg.py,
piratebox_quips.py and their use by piratebox_progression.py). Isolated:
every state here is made up and nothing touches the live save.

Run with: python3 tools/test_rpg.py
"""
import json
import os
import random
import re
import sys
import tempfile
import time
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import piratebox_progression as prog  # noqa: E402
import piratebox_quips as quips  # noqa: E402
import piratebox_rpg as rpg  # noqa: E402

H = 3600.0
T0 = time.mktime((2027, 3, 1, 9, 0, 0, 0, 0, -1))


class Box:
    """A simulated PirateBox with its own clock and state."""

    def __init__(self, state=None, now=T0, boot="a"):
        self.s = state or prog._default_state()
        self.s["device"].setdefault("name", None)
        self.s["device"]["name"] = self.s["device"]["name"] or "Test Anchor"
        if not self.s["device"].get("born_at"):
            self.s["device"]["born_at"] = now
        self.now, self.boot, self.log = now, boot, []
        self.w = dict(source="external", shore=False, online=False, percent=80.0, volts=3.9, watts=5.0, low=False,
                      clients=0, supply_runs=None, mesh=None, healthy=True, probes=None, time_ok=True,
                      boot_uptime=None)
        prog.observe_start(self.s, boot, now)

    def run(self, hours, step=60.0, tier="ok", **w):
        world = dict(self.w, boot=self.boot, **w)
        left = hours * H
        while left > 0:
            dt = min(step, left)
            self.now += dt
            left -= dt
            out = prog.observe_tick(self.s, {
                "now": self.now, "dt": dt, "tier": tier, "current_clients": world["clients"], "ssh_active": False,
                "idle_seconds": 0, "hardware": {}, "world": dict(world)})
            self.log += out["banners"]
        return self

    def sail(self, hours, **w):
        return self.run(hours, source="battery", **w)

    def reboot(self, away_hours, orderly=True, low=False):
        if orderly:
            rpg.mark_stop(self.s, low)
        self.s = json.loads(json.dumps(self.s))      # what a save and load does
        assert prog.valid_state(self.s)
        self.now += away_hours * H
        self.boot += "x"
        prog.observe_start(self.s, self.boot, self.now)
        return self

    @property
    def r(self):
        return self.s["rpg"]


class VoyageTests(unittest.TestCase):
    def test_a_voyage_is_recorded_once(self):
        b = Box().sail(2).run(1)
        self.assertEqual(len(b.r["voyages"]), 1)
        v = b.r["voyages"][0]
        self.assertEqual((v["n"], v["how"]), (1, "port"))
        self.assertAlmostEqual(v["sea"], 2 * H, delta=1)
        self.assertAlmostEqual(v["wh"], 10, delta=0.1)
        b.run(48)
        self.assertEqual(len(b.r["voyages"]), 1)
        self.assertIsNone(b.r["voyage"])
        self.assertIn("voyage_1", b.s["achievements"])

    def test_not_a_voyage(self):
        for name, b in {
            "a brief interruption": Box().sail(0.4).run(1),
            "battery at the desk, cable in": Box().sail(8, shore=True).run(1),
            "repeated unplugging": self._flap(Box()),
        }.items():
            self.assertEqual((b.r["voyages"], b.r["voyage_count"]), ([], 0), name)

    @staticmethod
    def _flap(b):
        for _ in range(40):
            b.sail(0.2).run(0.2)
        return b

    def test_unplugging_all_day_earns_one_reward(self):
        b = Box()
        for _ in range(8):
            b.sail(0.6).run(0.3)
        self.assertEqual(len(b.r["voyages"]), 8)           # all logged
        self.assertEqual(b.r["tally"]["voyages"], 1)       # one counts

    def test_a_top_up_does_not_split_a_voyage(self):
        b = Box().sail(1).run(0.15).sail(1).run(1)
        self.assertEqual(len(b.r["voyages"]), 1)
        self.assertAlmostEqual(b.r["voyages"][0]["sea"], 2 * H, delta=1)

    def test_daemon_restart_changes_nothing(self):
        b = Box().sail(1)
        rpg.mark_stop(b.s, False)
        b.s = json.loads(json.dumps(b.s))
        prog.observe_start(b.s, b.boot, b.now)
        b.sail(1).run(1)
        v, = b.r["voyages"]
        self.assertEqual((v["stops"], v["how"]), (0, "port"))
        self.assertNotIn("power_losses", b.r["tally"])

    def test_endings_after_a_shutdown(self):
        for kw, how in (({"low": True}, "lamps"), ({}, "lights"), ({"orderly": False}, "lost")):
            b = Box().sail(1.5).reboot(1, **kw).run(1)
            v, = b.r["voyages"]
            self.assertEqual(v["how"], how)
            self.assertAlmostEqual(v["sea"], 1.5 * H, delta=1)
            self.assertEqual(b.r["tally"].get("power_losses", 0), int(how == "lost"))

    def test_resumes_after_a_layover_but_not_after_a_day(self):
        b = Box().sail(1).reboot(8).sail(1).run(1)
        self.assertEqual([(v["stops"], v["how"]) for v in b.r["voyages"]], [(1, "port")])
        b = Box().sail(1).reboot(24).sail(1).run(1)
        self.assertEqual([v["how"] for v in b.r["voyages"]], ["lights", "port"])

    def test_missing_telemetry(self):
        b = Box().sail(1).run(0.5, source=None).sail(1).run(1)
        self.assertAlmostEqual(b.r["voyages"][0]["sea"], 2 * H, delta=1)   # the gap is not counted
        b = Box().sail(1).run(3, source=None)
        self.assertEqual(b.r["voyages"][0]["how"], "dark")
        b = Box().sail(1, percent=None, volts=None, watts=None, clients=None).run(1)
        self.assertEqual(b.r["voyages"][0]["pct"], [None, None])

    def test_history_is_bounded_and_keeps_what_matters(self):
        b = Box()
        for i in range(90):
            b.sail(0.6, ).run(0.5)
        self.assertEqual(len(b.r["voyages"]), rpg.VOYAGES_KEPT)
        self.assertEqual(b.r["voyage_count"], 90)
        s = prog._default_state()
        prog._append_history(s, "achievement", "first", 0)
        for i in range(900):
            prog._append_history(s, ("order", "voyage", "rare_event")[i % 3], "x", i)
        self.assertEqual(len(s["history"]), prog.HISTORY_MAX_ENTRIES)
        self.assertEqual(s["history"][0]["label"], "first")
        self.assertLess(len(json.dumps(b.s)), 60000)


class OrderTests(unittest.TestCase):
    MESH = {"heard_1h": 10, "heard_24h": 60, "heard_ever": 90}

    def test_orders_are_completed_once_each_by_ordinary_running(self):
        b = Box()
        b.run(24 * 60, step=300)
        done = [h for h in b.s["history"] if h["kind"] == "order"]
        self.assertEqual(len(done), b.r["tally"]["orders"])
        self.assertGreater(len(done), 15)
        self.assertLess(len(done), 70)

    def test_ignoring_everything_costs_nothing(self):
        b = Box().run(1)
        before = b.s["xp"]["total"]
        b.reboot(24 * 200).run(1)
        self.assertGreaterEqual(b.s["xp"]["total"], before)
        self.assertFalse([h for h in b.s["history"] if "fail" in h["label"].lower()])

    def test_only_orders_this_box_can_do(self):
        seen = set()
        b = Box()
        for _ in range(120):
            b.run(24, step=1800, source=None)
            seen |= {(slot, o["id"]) for slot, o in b.r["orders"].items()}
        self.assertTrue(seen)
        for slot, oid in seen:
            self.assertIn(rpg.ORDERS[slot][oid][5], (None, "time"))

    def test_no_orders_without_a_clock(self):
        self.assertEqual(Box().run(48, time_ok=False).r["orders"], {})

    def test_nothing_asks_for_transmission_battery_drain_or_emergencies(self):
        measured = {d[2].strip("~") for slot in rpg.ORDERS.values() for d in slot.values()}
        self.assertLessEqual(measured, {"healthy_h", "night_h", "packets", "heard_24h", "heard_1h", "visitors",
                                        "supply_runs", "voyages", "sea_h", "dawns", "strangers", "travel_km",
                                        "travel_days", "climb_m"})

    def test_names_fit_and_a_sealed_order_stays_sealed(self):
        for slot in rpg.ORDERS.values():
            for d in slot.values():
                self.assertLessEqual(len(d[0]), 23)
        b = Box()
        b.r["orders"]["sealed"] = {"id": "fleet", "at": b.now, "base": 0, "target": 35}
        text = json.dumps(prog.build_public_summary(b.s))
        self.assertIn(rpg.SEALED_TEXT, text)
        self.assertNotIn("fleet", text)

    def test_mesh_packets_survive_restarts_without_double_counting(self):
        b = Box()
        hour = T0 // H * H
        feed = lambda *rows: dict(self.MESH, hours=[list(r) for r in rows])  # noqa: E731
        b.run(0.02, mesh=feed((hour, 50)))
        b.run(0.05, mesh=feed((hour, 70)))
        b.reboot(0.1).run(0.05, mesh=feed((hour, 70), (hour + H, 5)))
        b.run(0.05, mesh=feed((hour, 70), (hour + H, 5)))
        self.assertEqual(b.r["tally"]["packets"], 25)


class OtherTests(unittest.TestCase):
    def test_anniversary_once_a_year(self):
        b = Box(now=time.mktime((2028, 2, 27, 12, 0, 0, 0, 0, -1)))
        b.s["device"]["born_at"] = time.mktime((2027, 2, 28, 12, 0, 0, 0, 0, -1))
        b.run(96, step=600)
        self.assertEqual([h["label"].split(":")[0] for h in b.s["history"] if h["kind"] == "anniversary"],
                         ["1 year since first light"])
        self.assertIn("year_1", b.s["achievements"])

    def test_old_save_gains_the_new_fields_and_loses_nothing(self):
        s = prog._default_state()
        del s["rpg"], s["_ssh_last_at"]
        s["weights"] = {"sociability": 0.4, "vigilance": 0.95, "resilience": 0.51}
        s["xp"] = {"total": 2941, "level": 12}
        s["achievements"] = ["ssh_1", "boots_50"]
        with tempfile.TemporaryDirectory() as d:
            keep = prog.DATA_DIR, prog.DATA_FILE
            prog.DATA_DIR, prog.DATA_FILE = d, d + "/progression.json"
            try:
                with open(prog.DATA_FILE, "w") as f:
                    json.dump(s, f)
                new, source = prog.load_with_source()
                self.assertEqual(source, "saved")
                self.assertEqual((new["xp"], new["achievements"], new["rpg"]), (s["xp"], s["achievements"], rpg.default()))
                b = Box(new).sail(2)
                prog.save_state(b.s)
                again, _ = prog.load_with_source()
                self.assertEqual(again["rpg"], json.loads(json.dumps(b.r)))
                b.r["orders"]["watch"] = "nonsense"
                self.assertFalse(prog.valid_state(b.s))
            finally:
                prog.DATA_DIR, prog.DATA_FILE = keep

    def test_damaged_shapes_are_refused(self):
        for key, bad in (("voyage", {"at": 1}), ("voyages", [1]), ("tally", {"x": "y"}), ("records", {"x": {}}),
                         ("mesh_hour", [1]), ("years", None), ("orders", {"watch": {"id": 3}}), ("last", [])):
            self.assertFalse(rpg.valid(dict(rpg.default(), **{key: bad})), key)
        self.assertTrue(rpg.valid({}) and rpg.valid(rpg.default()))

    def test_world_from_real_shapes_and_from_nothing(self):
        st = {"wifi_clients": 1, "time_source": {"rtc_detected": True}, "ups": {
            "monitor": "AVAILABLE", "measured": {"battery_voltage_v": 3.7}, "derived": {"battery_power_w": -6.0},
            "inferred": {"power_source": "battery"}, "estimated": {"percent": 51}, "alert": {"level": "normal"}}}
        fs = {"uplink": {"state": "internet", "carrier": True}, "stats": {"supply_runs": 18}, "location": {"lat": 1}}
        w = rpg.world(st, False, fs, None, {}, True, "a", 5)
        self.assertEqual((w["source"], w["shore"], w["online"], w["supply_runs"], w["percent"]),
                         ("battery", True, True, 18, 51))
        for args in ((None, True, None), (st, True, None), ({"ups": None}, False, {"uplink": None}), ([], False, {})):
            w = rpg.world(*args, None, {}, False, None, None)
            self.assertIsNone(w["source"])
            Box().run(1, **{k: v for k, v in w.items() if k != "boot"})

    def test_public_view_holds_counts_only(self):
        b = Box().sail(3, clients=1, mesh={"heard_1h": 4, "heard_24h": 9, "heard_ever": 9}).run(1)
        text = json.dumps(rpg.public(b.s))
        for word in ("lat", "lon", "city", "mac", "ssid", "boot"):
            self.assertNotIn(f'"{word}"', text)
        self.assertEqual(set(rpg.mesh_counts({"activity": {"heard_1h": 3, "history": [[1, 2, 3]]},
                                              "nodes": [{"name": "secret"}], "messages": ["hi"]})), {"heard_1h", "hours"})


class BalanceTests(unittest.TestCase):
    def tick(self, s, now, **k):
        prog.observe_tick(s, dict({"now": now, "dt": 60.0, "tier": "ok", "current_clients": 0, "hardware": {}}, **k))

    def test_a_long_ssh_session_is_one_visit(self):
        s, now = prog._default_state(), T0
        s["achievements"] = list(prog.ACHIEVEMENTS)        # measure this source alone
        for i in range(12 * 60):
            self.tick(s, now + i * 60, dt=0.0, ssh_active=True)
        self.assertEqual((s["xp"]["total"], s["stats"]["ssh_sessions_observed"]), (5, 1))

    def test_missing_optional_hardware_costs_nothing(self):
        a, b, c = (prog._default_state() for _ in range(3))
        self.tick(a, T0, dt=36000)
        self.tick(b, T0, dt=36000, tier="warning", power_warning=False)
        self.tick(c, T0, dt=36000, tier="warning", power_warning=True)
        self.assertEqual((a["xp"]["total"], b["xp"]["total"], c["xp"]["total"]), (20, 20, 10))

    def test_the_curve_stays_years_long(self):
        """A box left running at home, and one that also sails, for a year."""
        home = Box().run(24 * 365, step=1800)
        self.assertTrue(17520 < home.s["xp"]["total"] < 17520 * 1.45, home.s["xp"])
        away = Box()
        for _ in range(365):
            away.run(19, step=1800).sail(4, step=1800).run(1, step=1800)
        self.assertTrue(17520 < away.s["xp"]["total"] < 17520 * 2, away.s["xp"])
        self.assertLess(away.s["xp"]["level"], 55)
        self.assertEqual(prog.personality_traits(away.s["weights"])["wanderlust"], "Seafaring")
        self.assertEqual(prog.personality_traits(home.s["weights"])["wanderlust"], "Harbour-bound")


class QuipTests(unittest.TestCase):
    def test_no_repeats_and_only_true_contexts(self):
        b = Box().sail(1)
        w = dict(b.w, source="battery", boot="a")
        on, vals = quips.facts(b.s, w, rpg.duration, "Bosun", 45.0, None, 23, False)
        self.assertIn("voyage", on)
        for absent in ("mesh", "online", "guests", "dark", "warm", "dawn", "anniversary"):
            self.assertNotIn(absent, on)
        q, seen = quips.Quips(random.Random(1)), []
        for _ in range(400):
            line = q.choose(on, vals)
            self.assertNotIn("{", line)
            self.assertLessEqual(len(line), 23)
            self.assertNotIn(line, seen[-30:])
            seen.append(line)
        self.assertGreater(len(set(seen)), 50)

    def test_every_fact_has_a_source(self):
        b = Box().sail(1)
        _, vals = quips.facts(b.s, dict(b.w, source="battery"), rpg.duration, "x", None, None, 1, False)
        used = {f for pool in quips.CONTEXT.values() for q in pool for f in re.findall(r"{(\w+)}", q)}
        self.assertLessEqual(used, set(vals))

    def test_survives_having_nothing_to_go_on(self):
        q = quips.Quips(random.Random(2))
        self.assertTrue(all(q.choose() for _ in range(200)))


if __name__ == "__main__":
    unittest.main()

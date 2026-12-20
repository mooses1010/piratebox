#!/usr/bin/env python3
"""Progression reliability (2026-12-16, docs/PROGRESSION-RELIABILITY.md).

Everything runs on isolated copies in a temp directory. The daemon tests run
the REAL piratebox_oled_daemon.main() in a child process with its paths
redirected and the display faked or absent; nothing here touches the live
save, the live switch file or the I2C bus.

    python3 tools/test_progression_reliability.py
"""
import copy
import json
import os
import random
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import piratebox_oled_daemon as oled  # noqa: E402
import piratebox_progression as prog  # noqa: E402
import progression_memory_rescue as mem  # noqa: E402

CHILD = r'''
import json, sys, time
root, d, opts = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
sys.path.insert(0, root)
import piratebox_oled_daemon as o, piratebox_progression as p
p.DATA_DIR = d; p.DATA_FILE = d + "/progression.json"
p.RESET_REQUEST_FILE = d + "/reset"; p.IMPORT_REQUEST_FILE = d + "/import"
for n, f in dict(SILLY_FILE="silly", MODE_FILE="mode", STATUS_FILE="status.json", SILLY_PREFERENCE_FILE="silly-mode.json",
                 STATUS_CHECK_REQUEST_FILE="sc", SILLY_TOGGLE_REQUEST_FILE="st", PREVIEW_REQUEST_FILE="pv",
                 GLANCE_PREVIEW_REQUEST_FILE="gp").items():
    setattr(o, n, d + "/" + f)
# 2026-12-17: the child used to read this box's real exports, so a live mesh
# radio earned the test save achievements (3015 XP instead of 2825).
o.PROGRESSION_PUBLIC_FILE = d + "/no-progression-public.json"
import piratebox_esp32_client as _c
_c.EXPORT_FILE = d + "/no-esp32.json"; _c.GNSS_PRIVATE_FILE = d + "/no-gnss.json"
if o.piratebox_fieldsync_oled is not None: o.piratebox_fieldsync_oled.read_status = lambda **k: {}
if o.piratebox_oled_panel is not None: o.piratebox_oled_panel.SOCKET = d + "/touch.sock"
if o.piratebox_oled_flair is not None:         # nor this box's own choice of Flair
    for n in ("SETTINGS", "ASK", "KEPT", "STATE"): setattr(o.piratebox_oled_flair, n, d + "/no-flair-" + n)
o.SENSORS_PUBLIC_DIR = d; o.SENSORS_PUBLIC_FILE = d + "/sensors.json"
o.REFRESH_SECONDS = 0.05; o.RETRY_SECONDS = 0.3
o.read_ssh_established = lambda: False
if opts.get("boot"): o.read_boot_id = lambda: opts["boot"]
if "sleep_after" in opts: o.SILLY_SLEEP_AFTER_SECONDS = opts["sleep_after"]
if opts.get("cycle"): o.SLEEP_CYCLE = tuple(map(tuple, opts["cycle"]))
p.SAVE_INTERVAL_SECONDS = opts.get("interval", 300.0)
pages = open(d + "/pages", "a")
class Dev:
    width, height, mode, size = 128, 64, "1", (128, 64)
    def contrast(self, v): pass
    def display(self, i):
        import os
        if os.path.exists(d + "/unplugged"): raise OSError("gone")
def init():
    import os
    return Dev() if opts.get("oled", True) and not os.path.exists(d + "/unplugged") else None
o.init_device = init
real = o.build_frame
def frame(device, page, *a, **k):
    e = k.get("extra") or {}
    pages.write(json.dumps([page, e.get("page_id") or (e.get("render") or {}).get("expression") or (e.get("render") or {}).get("scene")]) + "\n"); pages.flush()
    return real(device, page, *a, **k)
o.build_frame = frame
sys.exit(o.main())
'''


def seeded(**stats):
    s = prog._default_state()
    s["device"]["name"] = "Test Anchor"
    s["xp"] = {"total": 2825, "level": 12}
    s["stats"].update({"lifetime_uptime_seconds": 1300863.0, "boots_observed": 83}, **stats)
    s["achievements"] = ["ssh_1", "silly_1", "boots_10", "boots_50", "uptime_1d", "uptime_1w", "hidden_leet",
                         "fieldsync_first", "fieldsync_10"]
    s["history"] = [{"ts": 1.0, "kind": "level_up", "label": "Reached level 12"}]
    return s


class Isolated(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        keep = prog.DATA_DIR, prog.DATA_FILE
        self.addCleanup(lambda: (setattr(prog, "DATA_DIR", keep[0]), setattr(prog, "DATA_FILE", keep[1])))
        prog.DATA_DIR, prog.DATA_FILE = self.d, self.p("progression.json")

    def p(self, name):
        return os.path.join(self.d, name)

    def put(self, name, data):
        with open(self.p(name), "w") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def disk(self, name="progression.json"):
        with open(self.p(name)) as f:
            return json.load(f)


class SaveAndRecoveryTests(Isolated):
    def test_every_truncation_of_the_main_save_recovers_the_previous_one(self):
        s = seeded()
        prog.save_state(s)
        s["xp"]["total"] += 5
        prog.save_state(s)
        whole = open(prog.DATA_FILE, "rb").read()
        for cut in list(range(0, len(whole) - 1, 97)) + [len(whole) - 1]:
            with open(prog.DATA_FILE, "wb") as f:
                f.write(whole[:cut])
            got, source = prog.load_with_source()
            self.assertEqual((source, got["xp"]["total"]), ("previous", 2825), cut)

    def test_both_recent_copies_bad_uses_the_daily_one(self):
        s = seeded()
        prog.save_state(s)
        prog.save_state(s)
        self.put("progression.json", "\0" * 4096)
        self.put("progression.json.previous", "{")
        self.assertEqual(prog.load_with_source()[1], "daily")

    def test_missing_main_recovers_and_nothing_at_all_is_new(self):
        self.assertEqual(prog.load_with_source()[1], "new")
        prog.save_state(seeded())
        prog.save_state(seeded())
        os.unlink(prog.DATA_FILE)
        self.assertEqual(prog.load_with_source()[1], "previous")

    def test_a_damaged_save_is_kept_and_never_becomes_the_previous_copy(self):
        s = seeded()
        prog.save_state(s)
        prog.save_state(s)
        self.put("progression.json", "{damaged")
        self.assertTrue(prog.save_state(prog.load_state()))
        self.assertEqual(self.disk("progression.json.previous")["xp"]["total"], 2825)
        kept = [n for n in os.listdir(self.d) if ".damaged-" in n]
        self.assertEqual([open(self.p(n)).read() for n in kept], ["{damaged"])
        for i in range(6):
            self.put("progression.json", "{damaged%d" % i)
            prog.save_state(s)
        self.assertEqual(len([n for n in os.listdir(self.d) if ".damaged-" in n]), prog.MAX_DAMAGED_KEPT)

    def test_wrong_shapes_are_refused(self):
        for path, value in ((("xp", "total"), -1), (("xp", "total"), "9"), (("xp", "total"), float("nan")),
                            (("stats", "boots_observed"), None), (("history",), {}), (("weights", "vigilance"), "x"),
                            (("cooldowns",), {"a": 3}), (("schema_version",), 2), (("achievements",), [1])):
            s = seeded()
            t = s
            for k in path[:-1]:
                t = t[k]
            t[path[-1]] = value
            self.assertFalse(prog.valid_state(s), path)
        self.assertTrue(prog.valid_state(seeded()))

    def test_failed_write_leaves_the_old_save_whole(self):
        prog.save_state(seeded())
        before = open(prog.DATA_FILE).read()
        real = os.fsync
        os.fsync = lambda fd: (_ for _ in ()).throw(OSError(28, "No space left"))
        try:
            s = seeded()
            s["xp"]["total"] = 9999
            self.assertFalse(prog.save_state(s))
        finally:
            os.fsync = real
        self.assertEqual(open(prog.DATA_FILE).read(), before)
        self.assertFalse([n for n in os.listdir(self.d) if ".tmp-" in n])

    def test_saver_cadence(self):
        s = seeded()
        sv = prog.Saver(s)
        self.assertTrue(sv.tick(0))
        s["stats"]["lifetime_uptime_seconds"] += 3
        self.assertFalse(sv.tick(299))
        self.assertTrue(sv.tick(300))
        s["xp"]["total"] += 1
        self.assertFalse(sv.tick(344))
        self.assertTrue(sv.tick(345))

    def test_only_one_writer(self):
        a = prog.lock_for_writing()
        self.assertIsNotNone(a)
        self.assertIsNone(prog.lock_for_writing())
        a.close()
        b = prog.lock_for_writing()
        self.assertIsNotNone(b)
        b.close()


class BootCountTests(unittest.TestCase):
    def test_restarts_do_not_count_reboots_do(self):
        s = seeded()
        s["updated_at"] = 1000.0
        self.assertFalse(prog.observe_boot(s, "A", 990.0))     # old save, written since this boot
        self.assertFalse(prog.observe_boot(s, "A", 990.0))     # daemon restarted
        self.assertTrue(prog.observe_boot(s, "B", 2000.0))
        self.assertEqual(s["stats"]["boots_observed"], 84)
        s = seeded()
        s["updated_at"] = 1000.0
        self.assertTrue(prog.observe_boot(s, "A", 1500.0))     # old save from before this boot
        self.assertTrue(prog.observe_boot(prog._default_state(), "A", 0.0))


class ReachabilityTests(unittest.TestCase):
    def ctx(self, **k):
        c = dict(now=time.mktime((2026, 12, 17, 23, 30, 0, 0, 0, -1)), dt=3.0, tier="ok", current_clients=0,
                 ssh_active=False, idle_seconds=7200, hardware={}, silly_enabled=True)
        c.update(k)
        return c

    def test_traits_can_reach_both_ends(self):
        def live(days, visits, ssh):
            s, now = seeded(), 1.8e9
            for day in range(days):
                for h in range(24):
                    now += 3600
                    if h < visits:
                        prog.observe_tick(s, self.ctx(now=now, dt=1, current_clients=1))
                    prog.observe_tick(s, self.ctx(now=now, dt=3600, ssh_active=h < ssh))
            return prog.personality_traits(s["weights"], s["stats"])
        quiet, busy = live(90, 0, 0), live(90, 8, 4)
        self.assertEqual((quiet["sociability"], quiet["vigilance"]), ("Solitary", "Relaxed"))
        self.assertEqual((busy["sociability"], busy["vigilance"]), ("Social", "Vigilant"))
        self.assertEqual(prog.personality_traits({}, {"emergency_exercises": 0})["resilience"], "Untested")
        self.assertEqual(prog.personality_traits({}, {"emergency_exercises": 1})["resilience"], "Steady")

    def test_decay_does_not_depend_on_tick_length(self):
        a, b = seeded(), seeded()
        prog.relax_weights(a, 86400)
        for _ in range(28800):
            prog.relax_weights(b, 3)
        self.assertAlmostEqual(a["weights"]["sociability"], b["weights"]["sociability"], 9)

    def test_every_variant_can_be_chosen(self):
        s = seeded(total_client_encounters=49, lifetime_uptime_seconds=86400.0 * 70)
        s["weights"]["sociability"] = 0.25
        s["rpg"].update(voyage_count=5, voyage={"n": 5, "port": 0, "moored": 0, "dark": 0})
        s["rpg"]["gauge"]["heard_24h"] = 80
        rng = random.Random(5)
        want = {v["id"] for f in prog.EVENT_FAMILIES.values() for v in f}
        got = set()
        for fam in prog.EVENT_FAMILIES:
            for _ in range(60000):
                s["cooldowns"] = {}
                c = self.ctx(dt=600, idle_seconds=200000, hardware={"ambient_lux": 1.0})
                c["now"] += rng.choice((0, 3600))
                v = prog.roll_event(fam, s, c, rng)
                if v:
                    got.add(v["id"])
        self.assertEqual(want - got, set())

    def test_reunion_is_reached_through_the_daemons_own_choice(self):
        far = oled.REUNION_IDLE_SECONDS
        self.assertEqual(oled.choose_silly_event(0, 1, True, far), "excited")
        self.assertEqual(oled.choose_silly_event(0, 1, True, far - 1), "waking")
        self.assertEqual(oled.choose_silly_event(None, 1, True, 5), "waking")
        self.assertEqual(oled.choose_silly_event(0, 1, False, 5), "excited")
        self.assertEqual(oled.choose_silly_event(1, 2, False, 0), "surprised")
        self.assertEqual(oled.choose_silly_event(2, 0, False, 0), "confused")
        self.assertIsNone(oled.choose_silly_event(1, 1, False, 0))

    def test_ambient_frequency(self):
        """A simulated year, eligible around the clock: secrets stay rare,
        uncommon ones stay occasional."""
        s = seeded()
        s["weights"]["sociability"] = 0.25
        rng, now, n = random.Random(11), self.ctx()["now"], {}
        for _ in range(365 * 24 * 60):
            now += 60
            v = prog.roll_event("ambient", s, self.ctx(now=now, dt=60), rng)
            if v:
                n[v["id"]] = n.get(v["id"], 0) + 1
        secrets = [c for k, c in n.items() if ".secret" in k]
        self.assertTrue(secrets and all(3 <= c <= 35 for c in secrets), n)
        self.assertTrue(all(300 <= c <= 900 for k, c in n.items() if ".uncommon" in k), n)

    def test_only_quiet_scenes_appear_asleep(self):
        s, rng = seeded(), random.Random(2)
        s["weights"]["sociability"] = 0.25
        for _ in range(3000):
            s["cooldowns"] = {}
            v = prog.roll_event("ambient", s, self.ctx(dt=3600, asleep=True), rng)
            self.assertTrue(v is None or v["asleep"])

    def test_sleep_cycle_is_mostly_sleep_and_shows_all_three(self):
        i, left, seen = 0, oled.SLEEP_CYCLE[0][1], {}
        for _ in range(8000):
            seen[oled.SLEEP_CYCLE[i][0]] = seen.get(oled.SLEEP_CYCLE[i][0], 0) + 1
            i, left = oled.advance_sleep_cadence(i, left, 3.0)
        self.assertEqual(set(seen), {"sleep", "time", "battery", "status"})
        self.assertGreater(seen["sleep"] / 8000, 0.85)


class DaemonTests(Isolated):
    """The real main() in a child process."""

    def status(self, clients=0, nginx=True, percent=67):
        self.put("status.json", {"generated_at": time.time(), "wifi_clients": clients,
                                 "services": {"nginx": nginx}, "power": {"undervoltage_now": False},
                                 "time_source": {"rtc_detected": True},
                                 "ups": {"monitor": "AVAILABLE", "estimated": {"percent": percent},
                                         "inferred": {"power_source": "battery", "flow": "discharging"},
                                         "measured": {"battery_voltage_v": 3.9}, "alert": {"level": "normal"}}})

    def start(self, **opts):
        self.status(**opts.pop("status", {}))
        if not os.path.exists(self.p("silly")):
            self.put("silly", "off\n")
        self.errlog = open(self.p("log"), "a")
        c = subprocess.Popen([sys.executable, "-c", CHILD, ROOT, self.d, json.dumps(opts)],
                             stdout=self.errlog, stderr=self.errlog)
        self.addCleanup(lambda: (c.poll() is None and c.kill(), c.wait(), self.errlog.close()))
        return c

    def wait_for(self, what, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if what():
                    return
            except (OSError, ValueError):
                pass
            time.sleep(0.05)
        self.fail("timed out; log:\n" + open(self.p("log")).read())

    def stop(self, c):
        c.send_signal(signal.SIGTERM)
        t = time.time()
        self.assertEqual(c.wait(10), 0, open(self.p("log")).read())
        self.assertLess(time.time() - t, 3)

    def pages(self):
        with open(self.p("pages")) as f:
            return [json.loads(x) for x in f if x.endswith("\n")]

    def test_touch_panel_replies(self):
        """docs/TOUCH-PANEL.md: faces, page turning and Silly Mode from the panel, and not one XP for it."""
        self.put("progression.json", seeded())
        c = self.start(boot="B1")
        out = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(out.close)
        self.wait_for(lambda: os.path.exists(self.p("touch.sock")) and self.pages())
        tell = lambda m: out.sendto(json.dumps(m).encode(), self.p("touch.sock"))  # noqa: E731
        count = lambda page: sum(x[0] == page for x in self.pages())  # noqa: E731
        tell({"face": "blink", "seconds": 1})                       # Silly Mode is off: no faces unasked
        time.sleep(0.4)
        self.assertEqual(count("panel"), 0)
        tell({"face": "heart", "seconds": 1, "asked": True})
        self.wait_for(lambda: count("panel") > 2)
        time.sleep(1.2)
        before = count("panel")
        for _ in range(60):
            tell({"face": "happy", "seconds": 0.2, "asked": True})
        self.wait_for(lambda: count("panel") > before)
        tell({"nav": 5})
        tell({"nav": 3})
        self.wait_for(lambda: [x[0] for x in self.pages()[-5:]] == ["time"] * 5)
        tell({"silly": True})
        with_silly = lambda: open(self.p("silly")).read() == "on\n"  # noqa: E731
        self.wait_for(with_silly)
        tell({"silly": False})
        self.wait_for(lambda: not with_silly())
        self.status(nginx=False)                                    # a fault: the serious pages win
        time.sleep(0.5)
        before = count("panel")
        tell({"face": "happy", "seconds": 3, "asked": True})
        time.sleep(0.5)
        self.assertEqual(count("panel"), before)
        self.stop(c)
        now = self.disk()
        self.assertEqual(now["achievements"], seeded()["achievements"])
        self.assertLess(now["xp"]["total"] - seeded()["xp"]["total"], 25)   # the day's own XP only
        self.assertNotIn("Traceback", open(self.p("log")).read())

    def run_for(self, seconds, oled_present):
        self.put("progression.json", seeded())
        c = self.start(oled=oled_present, boot="B1")
        self.wait_for(lambda: self.disk().get("last_boot_id") == "B1")
        a = time.time()
        time.sleep(seconds)
        self.stop(c)
        return self.disk(), time.time() - a

    def test_stop_saves_measured_uptime_with_and_without_a_display(self):
        for present in (True, False):
            s, real = self.run_for(3, present)
            gained = s["stats"]["lifetime_uptime_seconds"] - 1300863.0
            self.assertAlmostEqual(gained, real, delta=0.6, msg=f"oled={present}")
            self.assertEqual((s["xp"], s["device"]["name"]), ({"total": 2825, "level": 12}, "Test Anchor"))
            self.assertEqual(s["achievements"], seeded()["achievements"])
            self.assertEqual(s["history"], seeded()["history"])

    def test_display_unplugged_and_replugged(self):
        self.put("progression.json", seeded())
        c = self.start(interval=0.0)
        prog_saves = lambda: self.disk()["stats"]["lifetime_uptime_seconds"]
        self.wait_for(lambda: len(self.pages()) > 5)
        self.put("unplugged", "")
        time.sleep(1.0)
        n = len(self.pages())
        time.sleep(0.5)
        self.assertEqual(len(self.pages()), n)
        os.unlink(self.p("unplugged"))
        self.wait_for(lambda: len(self.pages()) > n + 5)
        self.stop(c)
        self.assertGreater(prog_saves(), 1300863.0 + 1.5)
        self.assertEqual(self.disk()["xp"]["total"], 2825)

    def test_power_cut_keeps_the_last_routine_save(self):
        self.put("progression.json", seeded())
        c = self.start()
        self.wait_for(lambda: "last_boot_id" in self.disk())
        c.kill()
        c.wait()
        self.assertEqual(prog.load_with_source()[1], "saved")
        self.assertEqual(self.disk()["xp"]["total"], 2825)

    def test_kill_at_random_moments_never_costs_the_save(self):
        self.put("progression.json", seeded())
        prog.save_state(seeded())
        code = ("import sys; sys.path.insert(0,%r); import piratebox_progression as p\n"
                "p.DATA_DIR=%r; p.DATA_FILE=p.DATA_DIR+'/progression.json'\n"
                "s=p.load_state(); print('go',flush=True)\n"
                "while True: s['xp']['total']+=1; p.save_state(s)" % (ROOT, self.d))
        best = 2825
        for _ in range(25):
            c = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
            c.stdout.readline()
            time.sleep(random.random() * 0.15)
            c.kill()
            c.wait()
            c.stdout.close()
            s, source = prog.load_with_source()
            self.assertEqual(source, "saved")
            self.assertGreaterEqual(s["xp"]["total"], best)
            best = s["xp"]["total"]
        self.assertGreater(best, 2825)

    def test_damaged_save_recovers_and_all_damaged_is_left_alone(self):
        prog.save_state(seeded())
        prog.save_state(seeded())
        self.put("progression.json", "{half")
        c = self.start()
        self.wait_for(lambda: self.disk()["device"]["name"] == "Test Anchor")
        self.stop(c)
        for n in ("progression.json", "progression.json.previous", "progression.json.daily"):
            self.put(n, "{half")
        c = self.start()
        self.wait_for(lambda: len(self.pages()) > 5)
        self.stop(c)
        for n in ("progression.json", "progression.json.previous", "progression.json.daily"):
            self.assertEqual(open(self.p(n)).read(), "{half")

    def test_second_daemon_does_not_write(self):
        self.put("progression.json", seeded())
        a = self.start()
        self.wait_for(lambda: "last_boot_id" in self.disk())
        before = open(self.p("progression.json")).read()
        b = self.start()
        self.wait_for(lambda: "another process" in open(self.p("log")).read())
        self.stop(b)
        self.assertEqual(open(self.p("progression.json")).read(), before)
        self.stop(a)

    def test_silly_choice_survives_reboot_but_never_overrides_a_choice(self):
        c = self.start(boot="B1")
        self.wait_for(lambda: self.disk("silly-mode.json")["enabled"] is False)
        self.put("silly", "on\n")
        self.wait_for(lambda: self.disk("silly-mode.json")["enabled"] is True)
        self.stop(c)
        self.put("silly", "off\n")                                # tmpfs after a reboot
        c = self.start(boot="B2")
        self.wait_for(lambda: open(self.p("silly")).read() == "on\n")
        self.put("silly", "off\n")                                # button turns it off
        self.wait_for(lambda: self.disk("silly-mode.json")["enabled"] is False)
        self.stop(c)
        for boot in ("B2", "B3"):
            c = self.start(boot=boot)
            n = len(self.pages())
            self.wait_for(lambda: len(self.pages()) > n + 3)
            self.assertEqual(self.disk("silly-mode.json"), {"enabled": False, "boot_id": boot})
            self.assertEqual(open(self.p("silly")).read(), "off\n")
            self.stop(c)

    def test_unwritable_switch_keeps_the_preference(self):
        self.put("silly-mode.json", {"enabled": True, "boot_id": "B1"})
        self.put("silly", "off\n")
        os.chmod(self.p("silly"), 0o444)
        c = self.start(boot="B2")
        self.wait_for(lambda: len(self.pages()) > 5)
        self.stop(c)
        self.assertTrue(self.disk("silly-mode.json")["enabled"])

    def test_sleeping_face_shows_clock_battery_and_status(self):
        self.put("silly", "on\n")
        cyc = [["sleep", .3], ["time", .15], ["sleep", .3], ["battery", .15], ["sleep", .3], ["status", .15]]
        c = self.start(sleep_after=0.2, cycle=cyc)
        want = [["silly", "sleeping"], ["glance", "time"], ["glance", "battery"], ["status", None]]
        self.wait_for(lambda: all(w in self.pages() for w in want))
        self.stop(c)

    def test_emergency_and_faults_still_win_while_silly_and_asleep(self):
        self.put("silly", "on\n")
        for how in ("emergency", "fault"):
            if how == "emergency":
                self.put("mode", "emergency\n")
            c = self.start(sleep_after=0.1, status={"nginx": how != "fault"})
            self.wait_for(lambda: len(self.pages()) > 30)
            self.stop(c)
            self.assertFalse([p for p in self.pages() if p[0] in ("silly", "glance")], how)
            os.unlink(self.p("pages"))
            if how == "emergency":
                os.unlink(self.p("mode"))


class RescueTests(Isolated):
    def test_reads_a_live_process_exactly_and_refuses_implausible_states(self):
        disk = seeded()
        self.put("disk.json", disk)
        code = ("import json,sys,time; s=json.load(open(sys.argv[1])); s['stats']['lifetime_uptime_seconds']+=0.25\n"
                "s['xp']['total']+=7; s['note']='caf\\u00e9 \\u2693'; s['big']=-(1<<70)\n"
                "json.dump(s,open(sys.argv[2],'w')); time.sleep(60)")
        c = subprocess.Popen([sys.executable, "-c", code, self.p("disk.json"), self.p("truth.json")])
        self.addCleanup(lambda: (c.kill(), c.wait()))
        end = time.time() + 10
        while time.time() < end:
            try:
                truth = self.disk("truth.json")
                break
            except (OSError, ValueError):
                time.sleep(0.05)
        time.sleep(0.3)
        self.assertEqual(mem.rescue(c.pid, disk), truth)
        self.assertIsNone(c.poll())
        ahead = copy.deepcopy(disk)
        ahead["xp"]["total"] = 99999
        with self.assertRaises(mem.Unreadable):
            mem.rescue(c.pid, ahead, attempts=1)
        self.assertTrue(mem.problems(dict(disk, device={"name": "Other"}), disk, 100))


if __name__ == "__main__":
    unittest.main(warnings="ignore")

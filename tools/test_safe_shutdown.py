#!/usr/bin/env python3
"""The safe shutdown (docs/SAFE-SHUTDOWN.md) without shutting anything down: the
menu with five buttons and twelve keys, the request and who may act on it, the
displays, the last stage, the journal. No bus, no GPIO, no real command.

  python3 tools/test_safe_shutdown.py [Menu|Request|Displays|LastStage|Journal|Rules]
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
import piratebox_lcd as lcd  # noqa: E402
import piratebox_lcd_panel as glass  # noqa: E402
import piratebox_lcd_ui as ui  # noqa: E402
import piratebox_power_journal as journal  # noqa: E402
import piratebox_shutdown as off  # noqa: E402
import piratebox_touch as touch  # noqa: E402
import test_keypad  # noqa: E402
import test_touch  # noqa: E402

if "gpiozero" not in sys.modules:
    sys.modules["gpiozero"] = types.SimpleNamespace(Button=None)
import piratebox_button_daemon as button  # noqa: E402

NO_COMMAND = AssertionError("a test tried to run a command")
WOULD = "would shut PirateBox down - this preview cannot"
B, UP, MENU, LEFT, OK, RIGHT, NO, DOWN, YES, TALK, DISPLAY, LOCK = range(1, 13)


def five(**kw):
    """Five buttons, at the first question."""
    b = test_touch.Bench(**kw).tap(5).pick("Power").pick("Shut down safely")
    assert "Shut PirateBox down?" in b.text, b.text
    return b


def twelve(**kw):
    b = test_keypad.Bench(**kw)
    b.text_ = lambda: "\n".join(b.frame.rows)
    b.tap(MENU)
    for words in ("Power", "Shut down safely"):
        for _ in range(20):
            if words in next(r for r in b.frame.rows if r.startswith("▶")):
                break
            b.tap(DOWN)
        b.tap(OK)
    assert "Shut PirateBox down?" in b.text_(), b.text_()
    return b


def rows(b):
    return "\n".join(b.frame.rows)


class Box(unittest.TestCase):
    """All files in a folder of their own; every command is an error unless a test allows it."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        for name in ("REQUEST", "RECORD", "LIT", "STATUS", "CONFIG", "LCD_CONF", "MOUNTS", "MODEL", "USB_PORT", "HOOK"):
            self.patch(off, name, os.path.join(self.d, name.lower()))
        self.run_ = mock.Mock(side_effect=NO_COMMAND)
        self.patch(subprocess, "run", self.run_)

    def patch(self, *a):
        p = mock.patch.object(*a)
        p.start()
        self.addCleanup(p.stop)

    def put(self, path, data):
        with open(path, "w") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def battery(self, state, v=3.39):
        self.put(off.STATUS, {"ups": {"autoshutdown": {"state": state}, "measured": {"battery_voltage_v": v}}})


class Menu(Box):
    def test_the_whole_way(self):
        for b, yes, sure in ((five(), 1, (3, 1)), (twelve(), YES, (UP, YES))):
            self.assertEqual(b.act.log, [])
            b.tap(yes)
            self.assertIn("REALLY SHUT DOWN?", rows(b))
            b.tap(sure[0])
            self.assertIn("Now tap", rows(b))
            self.assertEqual(b.act.log, [])
            b.tap(sure[1])
            self.assertIn("SHUTTING DOWN IN 5", rows(b))
            self.assertIn("Any button stops it.", rows(b))
            for _ in range(22):
                b.tick(0.2)
            self.assertIn("SHUTTING DOWN IN 1", rows(b))
            self.assertEqual(b.act.log, [])                          # not a moment before the countdown is over
            b.tick(0.4).tick(0.2)
            self.assertEqual(b.act.log, [WOULD])
            self.assertIn("Keep the power on!", rows(b))
            b.tap(1, 2, 5)                                           # nothing more to press
            b.rest(8)
            self.assertEqual(b.act.log, [WOULD])
            b.rest(8)                                                # still here: it did not work, and says so
            self.assertIn("STILL RUNNING", rows(b))
            b.rest(20)
            self.assertEqual((b.act.log, b.ui.gone, b.ui.leaving), ([WOULD], None, None))

    def test_every_other_button_ends_it(self):
        for start, pad, way in ((five, 5, [1, 3, 1]), (twelve, 12, [YES, UP, YES])):
            for n, right in enumerate(way):
                for other in range(1, pad + 1):
                    if other == right:
                        continue
                    b = start().tap(*way[:n]).tap(other)
                    if n == 0:                                       # on the keypad a question waits for YES or NO
                        self.assertNotIn("REALLY", rows(b))
                    else:
                        self.assertFalse(any(x.get("sure") is not None for x in b.ui.stack), (pad, n, other))
                    self.assertIsNone(b.ui.leaving)
                    b.rest(40)
                    self.assertEqual(b.act.log, [], (pad, n, other))

    def test_any_touch_stops_the_countdown(self):
        for start, way, pad in ((five, (1, 3, 1), 5), (twelve, (YES, UP, YES), 12)):
            for k in range(1, pad + 1):
                b = start().tap(*way).tick(2.0).tap(k)
                self.assertIn("Staying up!", rows(b))
                b.rest(30)
                self.assertEqual(b.act.log, [])
            b = start().tap(*way).tick(1.0)                          # also one that the filter refuses
            b.dir.tap({"refused": "too long", "t0": b.now - 2, "t1": b.now, "keys": pad}, b.now, b.d)
            b.rest(30)
            self.assertEqual(b.act.log, [])

    def test_accidental_touches(self):
        for start, pad in ((five, 5), (twelve, 12)):
            for k in range(1, pad + 1):                              # one button again and again, whatever it is
                b = start()
                for _ in range(40):
                    b.tap(k)
                b.rest(40)
                self.assertEqual(b.act.log.count(WOULD), 0, (pad, k))
        # a tap that began before the screen was shown does not count for it
        b = twelve().tap(YES)
        b.dir.tap({"tap": UP, "t0": b.now - 0.2, "t1": b.now, "keys": 12}, b.now, b.d)
        b.tick()
        self.assertEqual(b.ui.stack[-1]["sure"], 0)

    def test_a_question_does_not_wait_long(self):
        for start, yes in ((five, 1), (twelve, YES)):
            for taps in ((), (yes,)):
                b = start(panel={"timeout": 600}).tap(*taps).rest(int(ui.OFF_ASK_S) + 2)
                self.assertEqual((b.ui.stack, b.act.log), ([], []))

    def test_locked_or_forbidden(self):
        for locked in (five, twelve):
            with self.assertRaises((AssertionError, StopIteration)):
                locked(locked=True)                                  # there is no menu to get to
            with self.assertRaises((AssertionError, StopIteration)):
                locked(panel={"off": False})
        b = five()
        b.tap(1, 3, 1).tick(1.0)
        b.ui.lock.set(True, "admin page")                            # the admin page's lock, as the service does it
        b.ui.close()
        b.rest(20)
        self.assertEqual(b.act.log, [])

    def test_unseen_means_undone(self):
        b = five().tap(1, 3, 1).tick(1.0)
        b.now += 10                                                  # the LCD was away meanwhile
        b.tick()
        b.rest(10)
        self.assertEqual(b.act.log, [])
        b = five().tap(1, 3, 1)
        for _ in range(40):                                          # drawn, but never confirmed as shown
            b.now += 0.2
            b.ui.drawn = None
            b.dir.tick(b.d, b.s, b.now)
        self.assertEqual(b.act.log, [])

    def test_warnings(self):
        def weak(b):
            b.d["status"]["services"]["nginx"] = False
            return b
        b = five().tap(1, 3, 1).tick(1.0)
        weak(b)
        b.rest(12)
        self.assertEqual(b.act.log, [])                              # a new warning comes first and ends it
        b = weak(test_touch.Bench())
        b.rest(8)
        for _ in range(60):                                          # between two showings of the warning
            if b.ui.stack:
                break
            b.rest(1).tap(5)
        b.pick("Power").pick("Shut down safely").tap(1, 3, 1)
        b.dir.warn_again = b.now + 2                                 # a known one waits for these few seconds
        b.rest(7)
        self.assertEqual(b.act.log, [WOULD])
        b = five().tap(1, 3, 1).tick(1.0)
        b.d["status"]["ups"]["alert"]["level"] = "critical"          # the protection is at work already
        b.rest(12)
        self.assertEqual(b.act.log, [])

    def test_labels_of_the_keys(self):
        b = twelve().tap(YES)
        k = b.ui.keys12(b.now)
        self.assertEqual([i + 1 for i, w in enumerate(k) if w == "Tap"], [UP])
        b.tap(UP, YES)
        self.assertEqual(b.ui.keys12(b.now), ["Stop"] * 12)
        b = five().tap(1)
        self.assertEqual(b.ui.keys(b.now), ["Stay up", "Stay up", "Tap", "Stay up", "Stay up"])
        b.tap(3, 1)
        self.assertEqual(b.ui.keys(b.now), ["Stop"] * 5)

    def test_the_preview_cannot(self):
        """The browser's preview through its real entrance: no request, no file, no command."""
        self.patch(off, "ask", mock.Mock(side_effect=AssertionError("the preview asked")))
        for pad, way in ((5, None), (12, (MENU, DOWN, OK, DOWN, DOWN, OK, YES, UP, YES))):
            if way is None:
                way = (5, 3, 2, 3, 3, 2, 1, 3, 1)
            edges, t = [], 5000
            for k in way:
                edges += [[t, k, 1], [t + 120, k, 0]]
                t += 700
            got = lcd.play_panel({"pad": pad, "edges": edges, "until": t + 6500, "ahead": False}, lcd.demo("home", test_touch.NOW), lcd.settings(None))
            self.assertEqual(got["log"], [WOULD], (pad, got["touches"]))
        self.assertEqual(os.listdir(self.d), [])
        self.run_.assert_not_called()


class Request(Box):
    def setUp(self):
        super().setUp()
        self.patch(button, "SHUTDOWN_ENABLED", True)
        self.patch(button, "PANEL_LOOK_S", 0.0)

    def watch(self, requests, rounds=3):
        stop = mock.Mock()
        stop.wait.side_effect = [False] * rounds + [True]
        button.watch_panel(requests, stop)

    def test_from_the_panel_to_the_one_command(self):
        self.run_.side_effect = None
        waiting = off.Requests()
        self.assertTrue(lcd.PanelActions(send=lambda *_: True).good_night())
        self.watch(waiting)
        self.assertEqual([c[0][0] for c in self.run_.call_args_list], [["sudo", "-n", "systemctl", "poweroff"]])     # once
        self.assertEqual((off.asked_by(), off.reason(), off.unhurried()), ("panel", "panel", True))

    def test_old_button_does_the_same(self):
        self.run_.side_effect = None
        button.on_held()
        self.assertEqual(self.run_.call_args[0][0], ["sudo", "-n", "systemctl", "poweroff"])
        self.assertEqual(off.asked_by(), "button")
        for broken in (mock.patch.object(button, "piratebox_shutdown", None), mock.patch.object(off, "record", side_effect=RuntimeError)):
            self.run_.reset_mock()
            with broken:
                button.on_held()                                     # its note is a help, not a condition
            self.assertEqual(self.run_.call_count, 1)

    def test_dry_run_stays_dry(self):
        self.patch(button, "SHUTDOWN_ENABLED", False)
        waiting = off.Requests()
        off.ask()
        self.watch(waiting)
        self.run_.assert_not_called()
        self.assertFalse(os.path.exists(off.RECORD))

    def test_only_fresh_requests_of_this_boot(self):
        off.ask()
        self.watch(off.Requests())                                   # older than the daemon
        good = {"id": "a", "ask": "switch-off", "mono": time.monotonic(), "boot": off.boot()}
        for n, bad in enumerate(({"mono": time.monotonic() - 6}, {"mono": time.monotonic() + 60}, {"mono": True}, {"mono": "1"}, {"mono": None},
                                 {"boot": "another"}, {"ask": "restart"}, {"ask": None}, {"id": 5})):
            waiting = off.Requests()
            self.put(off.REQUEST, good | {"id": f"n{n}"} | bad)
            self.watch(waiting)
        for junk in ("", "{", "[]", "null", '"switch-off"'):
            waiting = off.Requests()
            self.put(off.REQUEST, junk)
            self.watch(waiting)
        self.run_.assert_not_called()
        self.run_.side_effect = None
        waiting = off.Requests()
        self.put(off.REQUEST, good | {"mono": time.monotonic()})
        self.watch(waiting)
        self.assertEqual(self.run_.call_count, 1)

    def test_lcd_without_its_folder(self):
        self.patch(off, "REQUEST", os.path.join(self.d, "missing", "x"))
        self.assertFalse(lcd.PanelActions(send=lambda *_: True).good_night())

    def test_record_of_a_failed_attempt_fades(self):
        self.put(off.RECORD, {"by": "button", "mono": time.monotonic() - 700, "boot": off.boot()})
        self.assertIsNone(off.asked_by())
        self.put(off.RECORD, {"by": "cat", "mono": time.monotonic(), "boot": off.boot()})
        self.assertIsNone(off.asked_by())

    def test_the_battery_is_never_made_to_wait(self):
        for state in ("pending", "triggered"):
            self.battery(state)
            self.assertEqual((off.reason(), off.unhurried()), ("battery", False))
            off.record("panel")                                      # both at once
            self.assertFalse(off.unhurried())
            os.unlink(off.RECORD)
        self.battery("monitoring")
        self.assertEqual((off.reason(), off.unhurried()), ("command", False))    # no one known to have asked: no goodbye


class Displays(Box):
    def lcd(self, lit=True):
        self.sim, self.slept = glass.SimPanel(), []
        self.sim.close = lambda: None
        d = lcd.Daemon(lcd.Hardware("approved=yes"), lambda: self.sim, sleep=lambda s: (self.slept.append(s), self.sim.sleep(s)),
                       state=os.path.join(self.d, "state"), guard=lcd.power.Guard())
        d.d = lcd.demo("home", test_touch.NOW)
        d.settings = lcd.settings({"enabled": True})
        d.connect(0.0)
        d.screen.backlight(lit)
        self.slept.clear()
        return d

    def no_false_promise(self):
        text = " ".join(self.sim.text())
        self.assertNotRegex(text, r"(?i)complete|safe to|all files|saved|is off")
        self.assertEqual(self.sim.faults, [])
        return text

    def test_a_person_asked(self):
        self.put(off.HOOK, "")
        off.record("panel")
        self.lcd().close("poweroff")
        self.assertIn("Keep the power on", self.no_false_promise())
        self.assertTrue(self.sim.backlight and os.path.exists(off.LIT))
        self.assertEqual(self.slept, [])

    def test_without_the_last_stage_the_light_goes_out_now(self):
        off.record("panel")
        self.lcd().close("poweroff")
        self.assertIn("Wait 2 minutes", self.no_false_promise())
        self.assertFalse(self.sim.backlight or os.path.exists(off.LIT))
        self.put(off.HOOK, "")                                       # nor if the note cannot be written
        self.patch(off, "LIT", os.path.join(self.d, "missing", "x"))
        self.lcd().close("poweroff")
        self.assertFalse(self.sim.backlight)

    def test_a_dark_display_stays_dark(self):
        self.put(off.HOOK, "")
        off.record("panel")
        self.lcd(lit=False).close("poweroff")
        self.assertFalse(self.sim.backlight or os.path.exists(off.LIT))

    def test_low_battery_at_once(self):
        self.put(off.HOOK, "")
        off.record("button")                                         # even if somebody presses at the same moment
        for state in ("pending", "triggered"):
            d = self.lcd()
            d.d["status"]["ups"]["autoshutdown"] = {"state": state}
            self.battery(state)
            d.close("poweroff")
            self.assertIn("BATTERY EMPTY", self.no_false_promise())
            self.assertEqual((self.slept, self.sim.backlight), ([], False))

    def test_restart_and_service_stop(self):
        d = self.lcd()
        d.close("reboot")
        self.assertEqual((self.sim.text(), self.sim.backlight), ([" " * 20] * 4, False))
        self.assertTrue(1 < sum(self.slept) < 2)
        d = self.lcd()
        d.close(None)
        self.assertEqual((self.sim.text(), self.sim.backlight, self.slept), ([" " * 20] * 4, False, []))

    def test_lcd_unplugged(self):
        d = self.lcd()
        self.sim.fail = True
        d.close("poweroff")

    def test_texts_fit(self):
        s = lcd.scenes
        for text in (off.SAVED, off.NOT_YET):
            self.assertTrue(len(text) == 4 and all(len(r) <= 20 for r in text))
        for low in (False, True):
            for waits in (False, True):
                self.assertEqual(len(s.switch_off(low, waits).rows), 4)
        src = open(os.path.join(ROOT, "piratebox_lcd_scenes.py")).read()
        for row in re.findall(r'"([^"]*)"[,)]', src[src.index("def switch_off"):src.index("def restarting")]):
            self.assertTrue(len(row) <= 20, row)

    def test_what_systemd_is_doing(self):
        self.run_.side_effect = None
        for out, want in (("", None), ("12 poweroff.target start waiting\n", "poweroff"), (" 4 reboot.target start waiting\n", "reboot"),
                          ("7 piratebox-lcd.service restart running\n", None)):
            self.run_.return_value = types.SimpleNamespace(stdout=out, returncode=0)
            self.assertEqual(off.target(), want)
        self.run_.side_effect = subprocess.TimeoutExpired("x", 3)
        self.assertIsNone(off.target())
        off.record("button")
        self.assertEqual(off.target(), "poweroff")
        self.run_.side_effect = None
        self.run_.return_value = types.SimpleNamespace(stdout="", returncode=1)
        self.assertEqual(off.target(), "poweroff")

    def test_oled_pictures(self):
        import piratebox_oled_panel as p
        for saved in (True, False):
            for lively in (True, False):
                film = p.good_night(saved, lively)
                self.assertLessEqual(sum(s for _, s in film), 2.0)
                self.assertTrue(all(i.size == (128, 64) and i.mode == "1" for i, _ in film))
        self.assertEqual(len(p.good_night(True, False)), 1)


class Oled(unittest.TestCase):
    """The real OLED program in a child process: saved first, then the goodbye."""

    def test_saved_before_the_goodbye_and_no_goodbye_for_the_battery(self):
        import test_progression_reliability as rel
        spy = '''
import piratebox_shutdown as _s, time as _t
_s.unhurried = lambda: opts["asked"]
_old = p.save_state
def _save(*a, **k):
    r = _old(*a, **k); open(d + "/order", "a").write("saved\\n"); return r
p.save_state = _save
if o.piratebox_oled_panel is not None:
    _bye = o.piratebox_oled_panel.good_night
    def _g(*a):
        open(d + "/order", "a").write("goodbye %s\\n" % (a[0],)); return _bye(*a)
    o.piratebox_oled_panel.good_night = _g
o.init_device = init
'''
        for asked in (True, False):
            t = rel.DaemonTests("test_stop_saves_measured_uptime_with_and_without_a_display")
            t.setUp()
            try:
                t.put("progression.json", rel.seeded())
                with mock.patch.object(rel, "CHILD", rel.CHILD.replace("o.init_device = init\n", spy)):
                    c = t.start(asked=asked)
                t.wait_for(lambda: len(t.pages()) > 3)
                open(t.p("order"), "w").close()
                a = time.time()
                t.stop(c)
                order = open(t.p("order")).read().split("\n")[:-1]
                self.assertEqual(order[-2:] if asked else order[-1:], ["saved", "goodbye True"] if asked else ["saved"])
                self.assertEqual("goodbye True" in order, asked)
                self.assertLess(time.time() - a, 6 if asked else 3)
                self.assertEqual(c.returncode, 0)
            finally:
                t.doCleanups()


class LastStage(Box):
    def setUp(self):
        super().setUp()
        self.put(off.MOUNTS, "/dev/mmcblk0p2 / ext4 ro,noatime 0 0\ntmpfs /run tmpfs rw 0 0\n")
        self.put(off.LCD_CONF, "approved=yes\naddress=0x27  # x\n")
        self.sim, self.slept, self.said = glass.SimPanel(), [], []
        self.lit = []

    def last(self, how="poweroff", asked=True):
        if asked:
            off.record("panel")
            self.put(off.LIT, {"boot": off.boot()})

        def sleep(s):
            if s > 1:
                self.lit.append((self.sim.backlight, list(self.sim.text())))
            self.slept.append(s)
            self.sim.sleep(s)
        return off.last(how, sleep, self.sim, self.said.append)

    def test_says_so_only_when_the_files_are_closed(self):
        self.last()
        self.assertEqual([x[0] for x in self.lit], [True])
        self.assertIn("ALL FILES ARE SAVED", self.lit[0][1][0])
        self.assertFalse(self.sim.backlight)                         # the sign to go on, and no more current
        self.assertIn("UPS switch OFF", " ".join(self.sim.text()))   # for whoever comes later
        self.assertLess(sum(self.slept), 9)
        self.assertEqual(self.sim.faults, [])
        for mounts in ("/dev/mmcblk0p2 / ext4 rw,noatime 0 0\n", "/dev/root / ext4 ro 0 0\n/dev/mmcblk0p1 /boot/firmware vfat rw 0 0\n", ""):
            self.put(off.MOUNTS, mounts)
            self.lit.clear()
            self.last()
            self.assertNotIn("SAVED", " ".join(self.lit[0][1]), mounts)

    def test_nothing_for_the_battery_a_command_or_a_restart(self):
        self.assertEqual(self.last("reboot"), "nothing to do")
        self.battery("triggered")
        self.last()
        os.unlink(off.RECORD)
        self.battery("monitoring")
        self.last(asked=False)
        self.put(off.LIT, {"boot": "another"})
        off.record("panel")
        self.last(asked=False)
        self.assertEqual((self.sim.port, self.slept), (0xFF, []))

    def test_trouble_does_not_hold_it_up(self):
        self.sim.fail = True
        self.assertIn("LCD", self.last()[0])
        for conf in ("approved=no", "approved=yes\naddress=0x68", "approved=yes\naddress=zz", ""):
            self.sim = glass.SimPanel()
            self.put(off.LCD_CONF, conf)
            self.last()
            self.assertEqual(self.sim.port, 0xFF, conf)              # another address is never touched

    def test_usb_only_if_told_and_only_on_this_model(self):
        self.put(off.USB_PORT, "0")
        for conf, model, want in (("usb_power_off=no", "Raspberry Pi 3 Model B Plus Rev 1.3", "0"), ("", "Raspberry Pi 3 Model B Plus Rev 1.3", "0"),
                                  ("usb_power_off=1", "Raspberry Pi 3 Model B Plus Rev 1.3", "0"), ("usb_power_off=yes", "Raspberry Pi 4 Model B", "0"),
                                  ("usb_power_off=yes # x", "Raspberry Pi 3 Model B Plus Rev 1.3", "1")):
            self.put(off.CONFIG, conf)
            self.put(off.MODEL, model)
            self.last("reboot", False)
            self.assertEqual(open(off.USB_PORT).read(), "0")
            self.last("poweroff", False)
            self.assertEqual(open(off.USB_PORT).read(), want, (conf, model))
        self.assertFalse(off.settings(open(os.path.join(ROOT, "etc/piratebox/shutdown.conf")).read())["usb_power_off"])

    def test_the_script(self):
        path = os.path.join(ROOT, "etc/systemd/system-shutdown/piratebox")
        self.assertTrue(os.access(path, os.X_OK))
        text = open(path).read()
        self.assertIn("exec timeout -k 1 15 ", text)
        with mock.patch.object(subprocess, "run", REAL_RUN):
            self.assertEqual(subprocess.run(["sh", "-n", path]).returncode, 0)
            for how in ("reboot", "kexec", ""):
                r = subprocess.run(["sh", path, how], capture_output=True, text=True, timeout=5)
                self.assertEqual((r.returncode, r.stdout + r.stderr), (0, ""))
            r = subprocess.run([sys.executable, "-IB", os.path.join(ROOT, "piratebox_shutdown.py"), "last", "poweroff"], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 2)                            # by hand, on a running box: refused


class Journal(Box):
    def test_reasons(self):
        boot, stop = {"t": 100, "type": "boot", "boot_id": "a"}, {"t": 900, "type": "stop", "boot_id": "a"}
        for extra, auto, want in (({"reason": "panel"}, [], "panel"), ({"reason": "button"}, [], "button"), ({"reason": "button", "autoshutdown": "triggered"}, [], "battery"),
                                  ({"reason": "command"}, [{"t": 890}], "battery"), ({}, [], None), ({"reason": None}, [], None)):
            self.assertEqual(journal.classify_previous([boot, stop | extra], auto).get("previous_reason"), want)
        self.assertNotIn("previous_reason", journal.classify_previous([boot], []))
        for extra, want in (({"reason": "panel", "target": "poweroff"}, "shutdown_by_panel"), ({"reason": "command", "target": "reboot"}, "restart_by_command")):
            self.assertEqual(journal.history_events_for(journal.classify_previous([boot, stop | extra], [])), ["previous_boot_orderly", want])
        self.assertEqual(journal.history_events_for(journal.classify_previous([boot, stop | {"reason": "button"}], [{"t": 890}])),
                         ["previous_boot_orderly", "autoshutdown_completed_orderly"])

    def test_stop_record(self):
        self.patch(journal, "JOURNAL_FILE", os.path.join(self.d, "j"))
        self.patch(journal, "append", lambda rec, path=None: None)
        self.patch(journal, "STATUS_FILE", off.STATUS)
        off.record("button")
        self.assertEqual(journal.cmd_stop(1)["reason"], "button")
        with mock.patch.object(off, "reason", side_effect=RuntimeError):
            self.assertIsNone(journal.cmd_stop(1)["reason"])         # the record itself always comes


class Rules(unittest.TestCase):
    def read(self, *p):
        with open(os.path.join(ROOT, *p)) as f:
            return f.read()

    def test_the_protection_depends_on_nothing_new(self):
        for name in ("piratebox_ups_shutdown.py", "piratebox_ups.py"):
            self.assertNotIn("piratebox_shutdown", self.read(name))
        import piratebox_ups_shutdown as u
        self.assertEqual((u.DEFAULT_THRESHOLD_V, u.DEFAULT_FLOOR_V, u.WINDOW_SAMPLES, u.DEFAULT_SUSTAIN_SAMPLES, u.BOOT_GRACE_S, u.RETRY_AFTER_S, u.MAX_ATTEMPTS),
                         (3.40, 3.25, 6, 5, 300, 600, 2))
        self.assertEqual(u.POWEROFF_CMD, ["systemctl", "--no-block", "poweroff"])

    def test_one_way_down_and_no_new_permission(self):
        self.assertEqual([x for x in self.read("etc/sudoers.d/piratebox-button").splitlines() if x and not x.startswith("#")],
                         ["piratebox-gpio ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff"])
        self.assertIn("NoNewPrivileges=yes", self.read("etc/systemd/system/piratebox-lcd.service"))
        callers = [n for n in os.listdir(ROOT) if n.endswith(".py") and re.search(r'\[\s*"(sudo|systemctl)"[^\]]*"poweroff"', self.read(n))]
        self.assertEqual(sorted(callers), ["piratebox_button_daemon.py", "piratebox_ups_shutdown.py"])
        for unit in ("piratebox-lcd.service", "piratebox-button.service"):
            self.assertIn("RuntimeDirectoryPreserve=yes", self.read("etc/systemd/system", unit))

    def test_the_ups_controller_is_never_written_to(self):
        for name in os.listdir(ROOT):
            if name.endswith(".py"):
                code = re.sub(r'(?s)""".*?"""|#[^\n]*', "", self.read(name))
                self.assertNotRegex(code, r"(?i)\b0x2d\b.*(write|set)|(write|set)[^\n]*\b0x2d\b", name)


REAL_RUN = subprocess.run
if __name__ == "__main__":
    unittest.main(verbosity=1)

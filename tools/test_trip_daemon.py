#!/usr/bin/env python3
"""The real supervisor program, end to end, against a simulated board on a
pseudo-terminal: trip commands, voyage link, restart, shutdown save, privacy
and cost. All files are temporary. Run: python3 tools/test_trip_daemon.py"""
import json
import os
import pty
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tty
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WRAP = """
import sys, logging
sys.path.insert(0, {root!r})
import piratebox_esp32_supervisor as s, piratebox_trip as t
d = {dir!r}
s.find_device_path = lambda: {tty!r}
s.EXPORT_DIR, s.EXPORT_FILE, s.KNOWN_SENSORS_FILE = d, d + "/esp32-public.json", d + "/known.json"
s.EXPORT_PUBLISH_INTERVAL_S = 1.0
s.ds18b20_roles_module = None
init = t.Computer.__init__
t.Computer.__init__ = lambda self, b, m, w: init(self, b, m, w, path=d + "/trips.json", request=d + "/request", voyage=d + "/voyage", status=d + "/status", counts=d + "/counts")
logging.basicConfig(level=logging.INFO)
s.run()
"""


class Daemon(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.master, slave = pty.openpty()
        tty.setraw(slave)
        self.tty = os.ttyname(slave)
        self.speed, self.x, self.alive = 0.0, 0.0, True
        threading.Thread(target=self.board, daemon=True).start()
        self.addCleanup(setattr, self, "alive", False)
        self.start()

    def board(self):
        """Ten times the real message rate, so that a short run is enough."""
        n = 0
        while self.alive:
            self.x += self.speed * 0.2
            msgs = [{"v": 1, "t": "gnss", "seq": n, "state": "fix", "cfg": "ok", "sys": {"1": [8, 7, 6, 35, 44]}, "used": 9, "pps": {"n": n, "age_ms": 1, "int_us": 1000000},
                     "fix": {"q": 1, "dim": 3, "lat": 0.5 + self.x / 111195, "lon": -20.123456, "alt_m": 345.6, "kn": self.speed * 1.943844, "cog": 0.0,
                             "pdop": 1.2, "hdop": 0.8, "vdop": 0.9, "err_h": 2.5, "err_v": 4.0, "age_ms": 10}}]
            if n % 5 == 0:
                msgs += [{"v": 1, "t": "hello", "fw": "0.4.1", "board": "b", "uptime_ms": 5 + n, "caps": ["gnss", "bme280"]}, {"v": 1, "t": "hb", "uptime_ms": 5 + n},
                         {"v": 1, "t": "sensors", "readings": {"bme280": {"ok": True, "temp_c": 21.0, "humidity_pct": 40.0, "pressure_hpa": 975.0, "age_ms": 10}}}]
            for m in msgs:
                os.write(self.master, json.dumps(m).encode() + b"\n")
            n += 1
            time.sleep(0.2)

    def start(self):
        self.p = subprocess.Popen([sys.executable, "-c", WRAP.format(root=ROOT, dir=self.tmp.name, tty=self.tty)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self.p.kill)
        self.wait(lambda d: d["trips"]["now"])

    def stop(self):
        self.p.send_signal(signal.SIGTERM)
        out, _ = self.p.communicate(timeout=10)
        self.assertEqual(self.p.returncode, 0, out)
        self.assertNotIn("Voyage Computer:", out)
        self.assertNotIn("Traceback", out)
        return out

    def private(self):
        with open(self.tmp.name + "/gnss-private.json") as f:
            return json.load(f)

    def wait(self, ok, limit=25):
        end = time.time() + limit
        while time.time() < end:
            try:
                d = self.private()
                if ok(d):
                    return d
            except (OSError, ValueError, KeyError, TypeError):
                pass
            time.sleep(0.1)
        self.fail("timed out; last: " + json.dumps(self.private()["trips"])[:600])

    def put(self, name, data):
        with open(f"{self.tmp.name}/{name}.tmp", "w") as f:
            json.dump(data, f)
        os.replace(f"{self.tmp.name}/{name}.tmp", f"{self.tmp.name}/{name}")

    def ask(self, action):
        rid = os.urandom(8).hex()
        t = time.time()
        self.put("request", {"id": rid, "action": action, "at": int(time.time())})
        d = self.wait(lambda d: d["trips"]["ack"] and d["trips"]["ack"]["id"] == rid)
        self.assertLess(time.time() - t, 3)
        self.assertTrue(d["trips"]["ack"]["ok"])
        return d

    def cpu(self):
        with open(f"/proc/{self.p.pid}/stat") as f:
            return sum(int(x) for x in f.read().rsplit(")", 1)[1].split()[11:13])

    def test_a_journey(self):
        self.ask("start")
        self.put("voyage", {"at": 5, "n": 3, "sailing": True})
        self.speed = 20.0
        d = self.wait(lambda d: d["trips"]["trip"]["dist"] > 150 and d["trips"]["voyage"]["dist"] > 150)
        self.assertTrue(d["trips"]["now"]["moving"])
        self.assertEqual(d["trips"]["now"]["course_deg"], 0.0)
        self.assertAlmostEqual(d["odometer"]["metres"], d["trips"]["life"]["dist"], delta=1)
        self.ask("pause")
        ticks = self.cpu()
        t = time.time()
        time.sleep(5)
        ticks = self.cpu() - ticks
        with open(f"/proc/{self.p.pid}/status") as f:
            rss = next(x for x in f if x.startswith("VmRSS")).split()[1]
        print(f"CPU at 10 times the real rate: {ticks / (time.time() - t):.1f} %, memory {int(rss) // 1024} MB")
        held = self.private()["trips"]["trip"]["dist"]
        self.stop()
        with open(self.tmp.name + "/trips.json") as f:
            text = f.read()
        self.assertEqual(json.loads(text)["trip"]["paused"], True)
        self.start()
        self.assertEqual(self.private()["trips"]["trip"]["dist"], held)
        self.ask("resume")
        self.speed = 0.0
        self.put("voyage", {"at": None, "n": None, "sailing": False})
        d = self.wait(lambda d: d["trips"]["voyage"] is None)
        self.assertEqual(d["trip_log"]["voyages"][0]["n"], 3)
        self.stop()
        # nothing that says where, in anything kept on disk or readable by all
        with open(self.tmp.name + "/esp32-public.json") as f:
            text += f.read()
        with open(self.tmp.name + "/trips.json") as f:
            text += f.read()
        for secret in ("20.12", "0.50", '"lat', '"lon', "cours"):
            self.assertNotIn(secret, text)
        self.assertEqual(os.stat(self.tmp.name + "/trips.json").st_mode & 0o777, 0o640)


if __name__ == "__main__":
    unittest.main()

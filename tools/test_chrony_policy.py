#!/usr/bin/env python3
"""The real chronyd, with PirateBox's own policy lines, against made-up time
sources (docs/TIMEKEEPING.md). chronyd runs with -x: it cannot touch the
system clock. Everything stays in a temporary directory and on 127.0.0.x.

Takes about 75 s. Skipped where chronyd is not installed; CHRONYD and CHRONYC
may name an unpacked copy."""
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import piratebox_clock as pc  # noqa: E402

CHRONYD = os.environ.get("CHRONYD") or shutil.which("chronyd") or ("/usr/sbin/chronyd" if os.path.exists("/usr/sbin/chronyd") else None)
CHRONYC = os.environ.get("CHRONYC") or shutil.which("chronyc")


def read(path):
    with open(path) as f:
        return f.read()


class Ntp(threading.Thread):
    """A stratum 1 server that is `offset` seconds off."""
    def __init__(self, ip, offset):
        super().__init__(daemon=True)
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind((ip, 0))
        self.port, self.offset, self.answering = self.s.getsockname()[1], offset, True
        self.start()

    def run(self):
        stamp = lambda t: struct.pack(">II", int(t) + 2208988800, int((t % 1) * 2 ** 32))
        while True:
            data, who = self.s.recvfrom(512)
            t = time.time() + self.offset
            if self.answering:
                self.s.sendto(bytes([0x24, 1, data[2], 0xEC]) + struct.pack(">II", 0, 16) + b"TEST"
                              + stamp(t) + data[40:48] + stamp(t) + stamp(time.time() + self.offset), who)


def message(offset=0.0, **over):
    """What the ESP32 would build at this moment, for a satellite time `offset` s ahead."""
    t = time.time() + offset
    s = int(t // 1)
    named = s if t % 1 >= 0.3 else s - 1            # the sentence comes 0.3 s after its pulse
    return {"state": "fix", "utc_ok": True, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(named)), "utc_age_ms": int((t - named - 0.3) * 1000),
            "pps": {"n": 99, "age_ms": int((t % 1) * 1000), "int_us": 1000003}, **over}


class Rig:
    """One chronyd with two network servers and a satellite feed."""
    def __init__(self, i, ntp=(0.0, 0.0), sat=0.0):
        self.dir, self.port = tempfile.mkdtemp(prefix="pb-chrony-"), 23230 + i
        self.ntp = [Ntp(f"127.0.{i + 1}.{k + 1}", o) for k, o in enumerate(ntp)]
        self.sat, self.over = sat, {}
        policy = read(ROOT + "/etc/chrony/chrony.conf")
        keep = [x for x in policy.splitlines() if re.match(r"(makestep|maxslewrate|maxchange|leapsecmode|maxupdateskew)\b", x)]
        assert len(keep) == 5
        refclock = re.search(r"^refclock SOCK \S+ (.*)$", policy, re.M).group(1).replace("poll 4", "poll 1").replace("maxsamples 32", "maxsamples 8")
        with open(self.dir + "/c.conf", "w") as f:
            f.write("\n".join(keep + [f"server {n.s.getsockname()[0]} port {n.port} iburst prefer minpoll 0 maxpoll 0" for n in self.ntp] + [
                f"refclock SOCK {self.dir}/sat {refclock}", f"cmdport {self.port}", "bindcmdaddress 127.0.0.1", "bindcmdaddress /", "port 0",
                f"pidfile {self.dir}/pid", f"user {__import__('pwd').getpwuid(os.getuid()).pw_name}"]) + "\n")
        self.log = open(self.dir + "/log", "w")
        self.p = subprocess.Popen([CHRONYD, "-x", "-U", "-d", "-f", self.dir + "/c.conf"], stdout=self.log, stderr=self.log)
        self.st = pc.SatelliteTime(self.dir + "/sat", synced=lambda: False)
        threading.Thread(target=self.feed, daemon=True).start()

    def feed(self):
        while self.p.poll() is None:
            if self.sat is not None:
                mono, wall = time.monotonic(), time.time()
                self.st.message(message(self.sat, **self.over), mono, wall, mono)
            time.sleep(0.4)

    def state(self):
        ask = lambda c: subprocess.run([CHRONYC, "-n", "-c", "-h", "127.0.0.1", "-p", str(self.port), c], capture_output=True, text=True).stdout
        sources, tracking = pc.parse_sources(ask("sources")), pc.parse_tracking(ask("tracking")) or {"ever": False}
        return pc.decide("chrony", sources, tracking, None, True), sources, tracking

    def stop(self):
        self.p.terminate()
        self.p.wait()
        self.log.close()
        self.text = read(self.dir + "/log")
        shutil.rmtree(self.dir)


@unittest.skipUnless(CHRONYD and CHRONYC, "chronyd is not installed")
class Policy(unittest.TestCase):
    def test_all_situations_side_by_side(self):
        r = {"both": Rig(0), "ntp_lost": Rig(1), "sat_only": Rig(2, ntp=()), "all_lost": Rig(3), "sat_wrong": Rig(4, sat=0.7),
             "one_ntp_wrong": Rig(5, ntp=(0.0, 0.9)), "no_sat": Rig(6, sat=None), "nothing": Rig(7, ntp=(), sat=None),
             "sat_restart": Rig(8, ntp=())}
        try:
            time.sleep(25)
            first = {k: v.state() for k, v in r.items()}
            for n in r["ntp_lost"].ntp + r["all_lost"].ntp:
                n.answering = False
            r["all_lost"].sat = r["sat_restart"].sat = None
            time.sleep(27)
            second = {k: v.state() for k, v in r.items()}
            r["sat_restart"].sat = 0.0
            r["ntp_lost"].ntp[0].answering = r["ntp_lost"].ntp[1].answering = True
            time.sleep(20)
            third = {k: v.state() for k, v in r.items()}
        finally:
            for v in r.values():
                v.stop()
        sat = lambda s: next(x for x in s[1] if x["kind"] == "satellite")
        with self.subTest("network and satellites agree: network keeps the clock, satellites are compared"):
            self.assertEqual(first["both"][0], "network")
            self.assertIn(sat(first["both"])["use"], ("combined", "standby"))
            self.assertLess(abs(sat(first["both"])["offset_ms"]), 30)
        with self.subTest("network lost: satellites take over, and hand back"):
            self.assertEqual([x["ntp_lost"][0] for x in (first, second, third)], ["network", "satellite", "network"])
        with self.subTest("never any network"):
            self.assertEqual(first["sat_only"][0], "satellite")
        with self.subTest("everything lost: coasting, with a growing error bound"):
            self.assertEqual((first["all_lost"][0], second["all_lost"][0], third["all_lost"][0]), ("network", "holdover", "holdover"))
            self.assertGreater(third["all_lost"][2]["error_ms"], 0)
        with self.subTest("satellites 0.7 s off against two servers: outvoted"):
            self.assertEqual(second["sat_wrong"][0], "network")
            self.assertEqual(sat(second["sat_wrong"])["use"], "rejected")
            self.assertAlmostEqual(sat(second["sat_wrong"])["offset_ms"], 700, delta=60)
        with self.subTest("one network server wrong: satellites and the other outvote it"):
            self.assertEqual(second["one_ntp_wrong"][0], "network")
            self.assertEqual([x["use"] for x in second["one_ntp_wrong"][1] if x["name"].endswith(".2")], ["rejected"])
        with self.subTest("receiver absent"):
            self.assertEqual(second["no_sat"][0], "network")
            self.assertFalse(sat(second["no_sat"])["reachable"])
        with self.subTest("no source at all: the RTC's time stands"):
            self.assertEqual(third["nothing"][0], "rtc")
        with self.subTest("receiver gone and back"):
            self.assertEqual([x["sat_restart"][0] for x in (first, second, third)], ["satellite", "holdover", "satellite"])
        with self.subTest("the system clock was never touched"):
            for v in r.values():
                self.assertIn("Disabled control of system clock", v.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)

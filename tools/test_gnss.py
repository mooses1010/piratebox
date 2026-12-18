#!/usr/bin/env python3
"""GNSS integration (2026-12-17): the real firmware parser and driver against a
simulated receiver, the Pi-side split into public and private, the odometer,
voyages and the OLED page.

Run: python3 tools/test_gnss.py        (needs g++; no hardware touched)
"""
import json
import math
import os
import random
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import piratebox_esp32_client as client  # noqa: E402
import piratebox_esp32_supervisor as sup  # noqa: E402
import piratebox_glance as glance  # noqa: E402
import piratebox_gnss as gnss  # noqa: E402
import piratebox_hardware_health as health  # noqa: E402
import piratebox_oled_daemon as oled  # noqa: E402
import piratebox_progression as prog  # noqa: E402
import piratebox_rpg as rpg  # noqa: E402

FW = ROOT / "esp32-firmware"

FAKE_ARDUINO = r"""
#pragma once
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <algorithm>
#include <string>
using std::min; using std::max;
#define SERIAL_8N1 0
#define INPUT_PULLDOWN 1
#define RISING 1
#define IRAM_ATTR
#define digitalPinToInterrupt(p) (p)
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(x) (void)(x)
#define portEXIT_CRITICAL(x) (void)(x)
#define portENTER_CRITICAL_ISR(x) (void)(x)
#define portEXIT_CRITICAL_ISR(x) (void)(x)
extern unsigned long fakeNow; extern void (*isr)();
inline unsigned long millis() { return fakeNow; }
inline void pinMode(int, int) {}
inline void attachInterrupt(int, void (*f)(), int) { isr = f; }
inline void detachInterrupt(int) { isr = nullptr; }
struct FakeSerial {
    std::string rx, tx; size_t pos = 0; uint32_t baud = 0, real = 115200; int rxPin = 0, txPin = 0;
    void setRxBufferSize(int) {}
    void begin(uint32_t b, int, int r, int t) { baud = b; rxPin = r; txPin = t; }
    void updateBaudRate(uint32_t b) { baud = b; }
    int available() { return (int)(rx.size() - pos); }
    int read() { return pos < rx.size() ? (unsigned char)rx[pos++] : -1; }
    void print(const char *s) { tx += s; }
    void arrive(const std::string &s) { if (pos > 100000) { rx.erase(0, pos); pos = 0; }
        if (baud == real) rx += s; else for (size_t i = 0; i < s.size() / 2; i++) rx += (char)(0x80 + (s[i] & 0x7f)); }
};
extern FakeSerial Serial1;
"""
HARNESS = r"""
#include "gnss.h"
#include "esp_timer.h"
unsigned long fakeNow = 0; void (*isr)() = nullptr; FakeSerial Serial1;
int64_t esp_timer_get_time() { return (int64_t)fakeNow * 1000; }
static std::string frame(const std::string &b) { unsigned s = 0; for (char c : b) s ^= (unsigned char)c; char e[8]; snprintf(e, 8, "*%02X\r\n", s); return "$" + b + e; }
static bool answers = true, powered = true, pps = true; static int fix = 0; static int acks = 0, sec = 0, busy = 0, drop = 0, refuse = 0;
static void receiver() {                      // one second of a receiver's life
    if (!powered) { Serial1.tx.clear(); return; }
    if (answers) {
        size_t p;
        while ((p = Serial1.tx.find('\n')) != std::string::npos) {
            std::string l = Serial1.tx.substr(0, p - 1); Serial1.tx.erase(0, p + 1);
            unsigned s = 0; for (size_t i = 1; i < l.size() - 3; i++) s ^= (unsigned char)l[i];
            if ((unsigned)strtol(l.c_str() + l.size() - 2, 0, 16) != s) { puts("BAD COMMAND"); exit(1); }
            if (drop > 0) { drop--; continue; }
            if (busy > 0) { busy--; Serial1.arrive(frame("PAIR001," + l.substr(5, 3) + ",5")); continue; }
            if (refuse && l.substr(5, 3) == "752") { Serial1.arrive(frame("PAIR001,752,3")); continue; }
            Serial1.arrive(frame("PAIR001," + l.substr(5, 3) + ",0")); acks++;
            if (l.substr(5, 3) == "067") Serial1.arrive(frame("PAIR067,1,1,1,1,1,0"));
        }
    }
    sec++;
    char t[32]; snprintf(t, 32, "%02d%02d%02d.000", sec / 3600, sec / 60 % 60, sec % 60);
    std::string T = t;
    if (fix) {
        Serial1.arrive(frame("GNGGA," + T + ",4807.038000,N,01131.000000,W,1,14,0.80,545.4,M,46.9,M,,"));
        Serial1.arrive(frame("GNGSA,A,3,05,12,,,,,,,,,,,1.20,0.80,0.90,1")); Serial1.arrive(frame("GNGSA,A,3,70,,,,,,,,,,,,1.20,0.80,0.90,2"));
        Serial1.arrive(frame("GNRMC," + T + ",A,4807.038000,N,01131.000000,W,10.00,084.4,181226,,,A,V"));
        Serial1.arrive(frame("GNGST," + T + ",1.0,,,,3.0,4.0,6.0"));
        if (pps && isr) isr();
    } else {
        Serial1.arrive(frame("GNGGA," + T + ",,,,,0,00,99.99,,M,,M,,")); Serial1.arrive(frame("GNGSA,A,1,,,,,,,,,,,,,,,,1"));
        Serial1.arrive(frame("GNRMC," + T + ",V,,,,,,,181226,,,N,V"));
    }
    Serial1.arrive(frame("GPGSV,1,1,03,05,72,076,42,12,05,359,,40,30,180,35,1")); Serial1.arrive(frame("GLGSV,1,1,01,70,80,068,47,1"));
    Serial1.arrive(frame("GAGSV,1,1,01,05,10,010,20,7")); Serial1.arrive(frame("GBGSV,1,1,01,05,11,011,21,1"));
}
static void run(int seconds) { for (int s = 0; s < seconds; s++) { receiver(); for (int i = 0; i < 100; i++) { pb_gnss_tick(fakeNow); fakeNow += 10; } } }
static void show(const char *w) { printf("%s\t%s\n", w, pb_build_gnss(1, fakeNow)); }
int main(int argc, char **argv) {
    std::string m = argv[1];
    if (m == "lines") {                       // parser only: sentences on stdin
        NmeaParser p; int c; unsigned long now = 1000;
        while ((c = getchar()) != EOF) { p.feed((char)c, now); if (c == '\n') now += 10; }
        printf("{\"ok\":%u,\"sum\":%u,\"fmt\":%u,\"fix\":%d,\"lat\":%.6f,\"lon\":%.6f,\"sats\":%d,\"utc\":\"%s\",\"q\":%d}\n",
            p.d.sentences, p.d.badChecksum, p.d.malformed, p.fixNow(now), p.d.lat, p.d.lon, p.d.satCount, p.d.utc, p.d.quality);
        return 0;
    }
    if (m == "absent") powered = false;
    if (m == "slow") Serial1.real = 9600;
    if (m == "deaf") answers = false;
    if (m == "noise") Serial1.real = 1;
    if (m == "busy") busy = 3;
    if (m == "drop") drop = 14;
    if (m == "refuse") refuse = 1;
    pb_gnss_begin();
    printf("pins\t{\"rx\":%d,\"tx\":%d}\n", Serial1.rxPin, Serial1.txPin);
    run(30); show("start");
    if (m == "normal") {
        printf("sky\t%s\n", pb_build_gnss_sky(fakeNow));
        fix = 1; run(5); show("fix"); printf("sky2\t%s\n", pb_build_gnss_sky(fakeNow));
        fix = 0; run(5); show("lost"); run(310); show("long_lost");
        fix = 1; run(3); show("again");
        powered = false; run(5); show("just_unplugged"); run(8); show("unplugged");
        int before = acks; powered = true; run(20); show("replugged"); printf("acks\t%d\n", acks - before);
        for (int i = 0; i < 100 && isr; i++) isr();
        pb_gnss_tick(fakeNow); printf("storm\t%d\n", isr == nullptr); show("noisy"); pps = false; run(40); printf("rearmed\t%d\n", isr != nullptr);
    }
    if (m == "drop" || m == "refuse" || m == "deaf") { run(200); show("later"); }
    if (m == "absent") { powered = true; fix = 1; run(5); show("plugged_in"); }
}
"""


def frame(body):
    c = 0
    for ch in body:
        c ^= ord(ch)
    return f"${body}*{c:02X}\r\n"


class Firmware(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        (d / "Arduino.h").write_text(FAKE_ARDUINO)
        (d / "esp_timer.h").write_text("#pragma once\n#include <stdint.h>\nint64_t esp_timer_get_time();\n")
        (d / "protocol.h").write_text("#define PIRATEBOX_PROTOCOL_VERSION 1\n")
        (d / "h.cpp").write_text(HARNESS)
        (d / "gnss.cpp").write_text((FW / "src/gnss.cpp").read_text())
        cls.exe = d / "h"
        subprocess.run(["g++", "-std=c++17", "-O1", "-Wall", "-Werror", "-fsanitize=undefined,bounds-strict", "-fno-sanitize-recover=all",
                        "-fstack-protector-all", "-D_GLIBCXX_ASSERTIONS", f"-I{d}", f"-I{FW}/include",
                        str(d / "h.cpp"), str(d / "gnss.cpp"), "-o", str(cls.exe)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def sim(self, mode):
        r = subprocess.run([self.exe, mode], capture_output=True, text=True, check=True)
        return {k: json.loads(v) for k, v in (line.split("\t") for line in r.stdout.splitlines())}

    def lines(self, *bodies, raw=""):
        r = subprocess.run([self.exe, "lines"], input=("".join(map(frame, bodies)) + raw).encode("latin-1"), capture_output=True, check=True)
        return json.loads(r.stdout)

    def test_acquire_fix_loss_recovery(self):
        s = self.sim("normal")
        self.assertEqual(s["pins"], {"rx": 1, "tx": 2})
        a = s["start"]
        self.assertEqual((a["state"], a["cfg"], a["search"], a["utc_ok"]), ("acquiring", "ok", "11111", False))
        self.assertNotIn("fix", a)
        self.assertEqual(a["sys"], {"1": [2, 1, 0, 42, 42], "2": [1, 1, 0, 47, 47], "3": [1, 1, 0, 20, 20],
                                    "4": [1, 1, 0, 21, 21], "6": [1, 1, 0, 35, 35]})
        f = s["fix"]
        self.assertEqual(f["state"], "fix")
        self.assertAlmostEqual(f["fix"]["lat"], 48.1173, places=5)
        self.assertAlmostEqual(f["fix"]["lon"], -11.516667, places=5)
        self.assertEqual((f["fix"]["dim"], f["fix"]["alt_m"], f["fix"]["kn"], f["fix"]["cog"], f["fix"]["err_h"], f["used"]),
                         (3, 545.4, 10.0, 84.4, 5.0, 14))
        self.assertEqual(f["pps"]["int_us"], 1000000)
        self.assertEqual(f["sys"]["1"][2], 2)
        used = {(x[0], x[1]) for x in s["sky2"]["sats"] if x[5]}
        self.assertEqual(used, {(1, 5), (1, 12), (2, 70)})       # not Galileo 5 or BeiDou 5
        self.assertEqual(s["lost"]["state"], "stale")
        self.assertNotIn("fix", s["lost"])                       # never an old position as current
        self.assertEqual(s["long_lost"]["state"], "acquiring")
        self.assertEqual(s["again"]["state"], "fix")
        self.assertNotEqual(s["just_unplugged"]["state"], "fix")
        self.assertEqual(s["unplugged"]["state"], "disconnected")
        self.assertNotIn("sys", s["unplugged"])
        self.assertEqual(s["replugged"]["state"], "fix")
        self.assertGreaterEqual(s["acks"], 12)                          # configured again
        self.assertEqual((s["storm"], s["rearmed"]), (1, 1))     # interrupt storm cut off, then retried
        self.assertTrue(s["noisy"]["pps"]["noisy"])

    def test_absent_then_plugged_in(self):
        s = self.sim("absent")
        self.assertEqual((s["start"]["state"], s["start"]["bytes"]), ("disconnected", 0))
        self.assertEqual(s["plugged_in"]["state"], "fix")

    def test_other_baud_rate_found(self):
        s = self.sim("slow")["start"]
        self.assertEqual((s["state"], s["baud"]), ("acquiring", 9600))

    def test_receiver_that_never_answers_still_works(self):
        s = self.sim("deaf")["start"]
        self.assertEqual((s["state"], s["cfg"]), ("acquiring", "no_reply"))

    def test_busy_receiver_is_asked_again(self):
        s = self.sim("busy")["start"]                            # seen live 2026-12-17: "partial" just after power-up
        self.assertEqual(s["cfg"], "ok")
        self.assertNotIn("cfg_bad", s)

    def test_lost_commands_are_retried_and_named(self):
        s = self.sim("drop")
        self.assertEqual((s["start"]["cfg"], s["start"]["cfg_bad"]), ("partial", "062:-"))
        self.assertEqual(s["later"]["cfg"], "ok")
        self.assertNotIn("cfg_bad", s["later"])

    def test_a_real_refusal_stays_visible(self):
        s = self.sim("refuse")["later"]
        self.assertEqual((s["cfg"], s["cfg_bad"], s["state"]), ("partial", "752:3", "acquiring"))

    def test_noise_is_invalid_not_data(self):
        s = self.sim("noise")["start"]
        self.assertEqual((s["state"], s["ok"]), ("invalid", 0))

    def test_documented_examples(self):
        r = self.lines("GNRMC,040143.000,A,3149.334166,N,11706.941670,E,0.01,0.00,010522,,,D,V",
                       "GNGGA,040143.000,3149.334166,N,11706.941670,E,2,36,0.48,61.496,M,-0.335,M,,",
                       "GPGSV,3,1,12,195,72,076,42,01,69,158,45,194,66,111,29,21,61,060,44,1")
        self.assertEqual((r["ok"], r["sum"], r["fmt"], r["fix"], r["sats"]), (3, 0, 0, 1, 4))
        self.assertAlmostEqual(r["lon"], 117.115695, places=5)
        self.assertEqual(r["utc"], "")                           # 2022 is before this firmware existed

    def test_malformed_sentences_change_nothing(self):
        gga = "GNGGA,010203.000,{},{},{},{},{},14,0.80,545.4,M,46.9,M,,"
        rmc = "GNRMC,010203.000,A,4807.038,N,01131.000,E,1.0,84.4,181226,,,A,V"
        for lat, ns, lon, ew, q in (("4867.038", "N", "01131.000", "E", "1"), ("9107.038", "N", "01131.000", "E", "1"),
                                    ("4807.038", "X", "01131.000", "E", "1"), ("", "N", "01131.000", "E", "1"),
                                    ("48a7.038", "N", "01131.000", "E", "1"), ("4807.0.8", "N", "01131.000", "E", "1"),
                                    ("4807.038", "N", "19131.000", "E", "1"), ("0000.000", "N", "00000.000", "E", "1"),
                                    ("4807.038", "N", "01131.000", "E", "x")):
            r = self.lines(rmc, gga.format(lat, ns, lon, ew, q))
            self.assertEqual((r["fix"], r["fmt"]), (0, 1), (lat, ns, lon, ew, q))
        for q in (0, 6, 7, 8):                                   # no fix, dead reckoning, manual, simulator
            self.assertEqual(self.lines(rmc, gga.format("4807.038", "N", "01131.000", "E", q))["fix"], 0, q)
        good = gga.format("4807.038", "N", "01131.000", "E", 1)
        for mode in "NEMS":
            self.assertEqual(self.lines(rmc.replace(",A,V", f",{mode},V"), good)["fix"], 0, mode)
        self.assertEqual(self.lines(rmc.replace("181226", "321326"), good)["fix"], 0)
        self.assertEqual(self.lines(rmc, good)["fix"], 1)
        bad = frame(good).replace("4807", "4808")
        self.assertEqual(self.lines(rmc, raw=bad)["sum"], 1)
        self.assertEqual(self.lines(raw="$GNGGA\r\n$*\r\n$\r\n$GNGGA*ZZ\r\n")["ok"], 0)

    def test_random_bytes_and_cut_sentences_never_crash_or_fix(self):
        rng = random.Random(7)
        raw = "".join(chr(rng.randrange(256)) for _ in range(60000)) + "$" + "A" * 5000 + "\r\n"
        src = frame("GNGSV,9,9,99,255,90,359,99,255,90,359,99,255,90,359,99,255,90,359,99,1")
        raw += "".join(src[:rng.randrange(len(src))] for _ in range(3000))
        raw += "".join(frame("G" + "".join(rng.choice("NGSVRMCA,,,,0123456789.-*") for _ in range(rng.randrange(4, 90)))) for _ in range(4000))
        self.assertEqual(self.lines(raw=raw)["fix"], 0)


MSG = {"v": 1, "t": "gnss", "seq": 1, "state": "fix", "baud": 115200, "bytes": 9, "ok": 5, "bad_sum": 0, "bad_fmt": 0, "cfg": "ok", "search": "11111",
       "sys": {"1": [8, 7, 6, 35, 44], "3": [5, 4, 3, 30, 40]}, "utc": "2026-12-18T07:00:00Z", "utc_age_ms": 100, "utc_ok": True, "used": 9,
       "fix": {"q": 1, "dim": 3, "lat": 48.123456, "lon": -11.654321, "alt_m": 545.4, "kn": 10.0, "cog": 84.4, "pdop": 1.2,
               "hdop": 0.8, "vdop": 0.9, "err_h": 2.5, "err_v": 4.0, "age_ms": 100},
       "pps": {"n": 100, "age_ms": 200, "int_us": 1000004}}
SKY = {"v": 1, "t": "gnss_sky", "sats": [[1, 5, 72, 271, 42, 1], [3, 5, -1, -1, 0, 0], [9, 1, 1, 1, 1, 1], "x"]}
SECRETS = ("48.12", "11.65", "545", "84.4", "5.14", "271", '"lat', '"lon', '"alt', "speed", "course", "sky", "metres", "climb")


class PiSide(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for mod, name, value in ((sup, "EXPORT_DIR", self.tmp.name), (sup, "EXPORT_FILE", self.tmp.name + "/esp32-public.json"),
                                 (client, "EXPORT_FILE", self.tmp.name + "/esp32-public.json"),
                                 (client, "GNSS_PRIVATE_FILE", self.tmp.name + "/gnss-private.json")):
            old = getattr(mod, name)
            setattr(mod, name, value)
            self.addCleanup(setattr, mod, name, old)

    def publish(self, *msgs, caps=("gnss",), now=100.0, known=None, stale=False):
        state, tracker = sup.fresh_state(), gnss.Tracker(1)
        state["caps"] = list(caps)
        for m in msgs:
            sup.handle_line(state, json.dumps(m).encode(), 100.0)
        state["connected"], state["stale"], state["caps"] = True, stale, list(caps)
        for m in state["gnss_inbox"]:
            tracker.message(m, 100.0, time.time()) if m["t"] == "gnss" else tracker.sky_message(m, 100.0)
        sup.publish_export(state, 0.0, now, known_sensors=known, tracker=tracker)
        return client.get_diagnostics(), client.read_gnss_private()

    def test_the_public_export_never_says_where_the_box_is(self):
        self.publish(MSG, SKY)
        raw = Path(sup.EXPORT_FILE).read_text()
        for s in SECRETS:
            self.assertNotIn(s, raw.lower(), s)

    def test_public_and_private_halves(self):
        diag, priv = self.publish(MSG, SKY)
        b = client.current_gnss(diag)
        self.assertEqual((b["state"], b["used"], b["in_view"], b["tracked"], b["dim"], b["utc_confirmed"], b["pps"]["state"]),
                         ("fix", 9, 13, 11, 3, True, "ok"))
        self.assertEqual(b["systems"]["Galileo"]["cn0_max"], 40)
        self.assertEqual(b["searching"], ["GPS", "GLONASS", "Galileo", "BeiDou", "QZSS"])
        self.assertEqual(priv["fix"]["lat"], 48.123456)
        self.assertEqual(priv["fix"]["speed_ms"], 5.14)
        self.assertEqual(priv["sky"], [["GPS", 5, 72, 271, 42, True], ["Galileo", 5, None, None, 0, False]])
        self.assertEqual(health.classify_simple_sensor(diag, "gnss"), "AVAILABLE")

    def test_private_file_is_not_world_readable(self):
        self.publish(MSG)
        self.assertEqual(stat.S_IMODE(os.stat(client.GNSS_PRIVATE_FILE).st_mode) & 0o007, 0)

    def test_position_is_never_logged(self):
        with self.assertNoLogs(level="DEBUG"):
            self.publish(MSG, SKY)

    def test_old_or_unlinked_data_is_not_a_fix(self):
        for kw in ({"now": 109.0}, {"stale": True}):
            diag, priv = self.publish(MSG, SKY, **kw)
            self.assertEqual(priv["state"], "disconnected")
            self.assertIsNone(priv["fix"])
            self.assertEqual(priv["sky"], [])
            self.assertEqual(priv["last_fix"]["lat"], 48.123456)

    def test_states(self):
        base = {"v": 1, "t": "gnss", "pps": {"n": 0}}
        for state, caps, known, want in (("acquiring", ["gnss"], None, "AVAILABLE"), ("stale", ["gnss"], None, "AVAILABLE"),
                                         ("invalid", [], None, "DEGRADED"), ("disconnected", ["gnss"], None, "DEGRADED"),
                                         ("disconnected", [], {"gnss": 1}, "UNAVAILABLE"), ("disconnected", [], None, "NOT_INSTALLED")):
            diag, _ = self.publish({**base, "state": state}, caps=caps, known=known)
            self.assertEqual(health.classify_simple_sensor(diag, "gnss"), want, (state, caps, known))
            self.assertEqual("gnss" in diag["sensors"], want != "NOT_INSTALLED")

    def test_hostile_values_are_dropped(self):
        for key, bad in (("lat", 91), ("lat", "48"), ("lon", None), ("lat", True), ("q", 8), ("lon", 1e99)):
            self.assertIsNone(gnss.clean_fix({**MSG["fix"], key: bad}), key)
        self.assertIsNone(gnss.clean_fix({**MSG["fix"], "dim": 2})["alt_m"])
        self.assertIsNone(gnss.clean_fix({**MSG["fix"], "kn": 0.5})["course_deg"])   # parked: no heading
        b = gnss.public_block({**MSG, "sys": {"x": [1], "1": [1, 2], "2": "a", "3": [5, 4, 3, 30, 400]}, "utc": "now", "search": "9", "cfg": {}}, True)
        self.assertEqual((b["systems"], b["utc"], b["searching"], b["link"]["config"]), ({}, None, None, None))
        for raw, want in (("752:3", "752:3"), ("062:-", "062:-"), ("48.1234", None), (48.1, None), (None, None)):
            self.assertEqual(gnss.public_block({**MSG, "cfg_bad": raw}, True)["link"]["config_failed"], want)
        gnss.public_block(None, True), gnss.Tracker(1).private(1, 1, True)

    def test_pps(self):
        for raw, want in (({"n": 0}, "none"), ({"n": 9, "age_ms": 100, "int_us": 1000500}, "ok"), ({"n": 9, "age_ms": 100, "int_us": 2000000}, "irregular"),
                          ({"n": 9, "age_ms": 9000, "int_us": 1000000}, "stopped"), ({"n": 9, "noisy": True}, "noisy"), (None, "none")):
            self.assertEqual(gnss.clean_pps(raw)["state"], want)

    def test_an_older_daemon_or_firmware_still_works(self):
        state = sup.fresh_state()
        sup.handle_line(state, b'{"v":1,"t":"sensors","readings":{"temp_internal":{"ok":true,"value":30}}}', 1.0)
        sup.publish_export(state, 0.0, 100.0)                    # no tracker
        self.assertNotIn("gnss", client.get_diagnostics()["sensors"])
        self.assertEqual(state["malformed_lines"], 0)


class OdometerTests(unittest.TestCase):
    def fix(self, north_m, east_m=0.0, speed=0.0, alt=100.0, **over):
        return {"lat": 48 + north_m / 111195, "lon": 11 + east_m / (111195 * math.cos(math.radians(48))), "dim": 3, "quality": 1,
                "speed_ms": speed, "hdop": 0.9, "vdop": 1.2, "pdop": 1.5, "err_h_m": 3, "alt_m": alt, "course_deg": None, **over}

    def test_parked_for_a_day_counts_nothing(self):
        rng, o, n, e = random.Random(3), gnss.Odometer(1), 0.0, 0.0
        for t in range(0, 86400, 2):
            n, e = n * 0.995 + rng.gauss(0, 2.0), e * 0.995 + rng.gauss(0, 2.0)      # wanders tens of metres
            o.update(self.fix(n, e, abs(rng.gauss(0, 0.25)), 100 + n), 12, t)
        self.assertEqual((o.metres, o.climb), (0, 0))

    def drive(self, o, seconds, speed, t0=0, start=0.0, climb=0.0, **over):
        rng = random.Random(1)
        for t in range(0, seconds, 2):
            o.update(self.fix(start + speed * t + rng.gauss(0, 2), speed=speed, alt=100 + climb * t + rng.gauss(0, 2), **over), 12, t0 + t)
        return start + speed * seconds

    def test_walking_and_driving_are_measured(self):
        for speed, secs in ((1.4, 3600), (25.0, 3600)):
            o = gnss.Odometer(1)
            self.drive(o, secs, speed)
            self.assertAlmostEqual(o.metres / (speed * secs), 1.0, delta=0.06)

    def test_climb(self):
        o = gnss.Odometer(1)
        self.drive(o, 1200, 10, climb=0.25)                      # 300 m up
        self.assertAlmostEqual(o.climb, 300, delta=25)
        flat = gnss.Odometer(1)
        self.drive(flat, 7200, 10)
        self.assertEqual(flat.climb, 0)

    def test_poor_fixes_jumps_and_gaps_are_not_travel(self):
        for over in ({"hdop": 4.0}, {"dim": 2}, {"err_h_m": 80}, {"speed_ms": None}):
            o = gnss.Odometer(1)
            self.drive(o, 600, 10, **{k: v for k, v in over.items() if k != "speed_ms"}) if "speed_ms" not in over else \
                [o.update({**self.fix(10 * t), "speed_ms": None}, 12, t) for t in range(0, 600, 2)]
            self.assertEqual(o.metres, 0, over)
        o = gnss.Odometer(1)
        end = self.drive(o, 600, 10)
        before = o.metres
        o.update(self.fix(end + 50000, speed=10), 12, 602)       # a 50 km jump
        self.assertEqual((o.metres, o.jumps), (before, 1))
        o.update(None, 0, 700)
        o.update(self.fix(end + 90000, speed=10), 12, 4000)      # an hour in a tunnel
        self.assertEqual(o.metres, before)


class VoyageTests(unittest.TestCase):
    def setUp(self):
        self.s = prog._default_state()
        prog.ensure_identity(self.s, random.Random(1))
        self.now = 1.8e9

    def tick(self, odo=None, fix=True, source="battery", dt=600, n=1):
        status = {"ups": {"monitor": "AVAILABLE", "inferred": {"power_source": source}}, "time_source": {"ntp_synchronized": True}}
        for _ in range(n):
            self.now += dt
            g = None if odo is None else {"state": "fix" if fix else "acquiring", "fix": {"lat": 48.123456, "lon": 11.5},
                                          "odometer": dict(zip(("run", "metres", "climb_m"), odo))}
            w = rpg.world(status, False, {"uplink": {"carrier": False}}, None, {}, True, "b", self.now - 1.7e9, g)
            rpg.step(self.s, w, self.now, dt)

    def finish(self):
        self.tick(source="external", n=3)
        return self.s["rpg"]["voyages"][-1]

    def test_distance_goes_into_the_voyage_and_the_tally(self):
        self.tick([7, 5000, 40])                                 # first sight: earlier travel is not claimed
        self.tick([7, 6000, 60], n=4)
        self.tick([8, 1500, 20])                                 # the service restarted: its count began at 0 again
        v = self.finish()
        self.assertEqual((v["m"], v["climb"]), (2500, 40))
        self.assertAlmostEqual(self.s["rpg"]["tally"]["travel_km"], 2.5)
        self.assertEqual(self.s["rpg"]["records"]["distance"]["v"], 2500)
        self.assertEqual(rpg.public(self.s)["voyages"][0]["m"], 2500)

    def test_no_coordinates_in_the_save(self):
        self.tick([7, 0, 0], n=6)
        self.finish()
        self.assertNotIn("48.12", json.dumps(self.s))
        self.assertTrue(prog.valid_state(self.s))

    def test_without_gnss_distance_is_unknown_not_zero(self):
        self.tick(n=6)
        self.assertIsNone(self.finish()["m"])
        self.assertNotIn("distance", self.s["rpg"]["records"])

    def test_older_saves_load(self):
        old = json.loads(json.dumps(self.s))
        for k in ("odo", "gnss_seen"):
            del old["rpg"][k]
        self.assertTrue(prog.valid_state(old))
        merged = prog._default_state()
        prog._deep_merge(merged, old)
        self.s = merged
        self.tick([1, 5, 5], n=2)
        self.assertFalse(rpg.valid({**self.s["rpg"], "odo": [1, "x", 2]}))

    def test_travel_orders_need_a_fix(self):
        w = {"time_ok": True, "source": None, "supply_runs": None}
        self.assertFalse(rpg._can(self.s["rpg"], "gnss", w, self.now))
        self.tick([7, 0, 0])
        self.assertTrue(rpg._can(self.s["rpg"], "gnss", w, self.now))


class OledTests(unittest.TestCase):
    def words(self, **m):
        out = []

        class Draw:
            def textbbox(self, xy, text, font=None, **k):
                return (0, 0, 10, 10)

            def text(self, xy, text, **k):
                out.append(text)
        old = glance._draw_centered, glance._draw_top_aligned
        glance._draw_centered = glance._draw_top_aligned = lambda d, text, font, y: out.append(text)
        try:
            glance._render_gnss(Draw(), None, None, None, None, m)
        finally:
            glance._draw_centered, glance._draw_top_aligned = old
        return out[1:]

    def test_lines(self):
        fix = dict(gnss_state="fix", gnss_dim=3, gnss_used=12)
        self.assertEqual(self.words(**fix, gnss_speed_ms=0.2, gnss_alt_m=57), ["3D FIX", "12 SATS"])
        self.assertEqual(self.words(**fix, gnss_speed_ms=20, gnss_course_deg=44, gnss_alt_m=100, temp_unit="F"), ["45mph", "NE 328ft"])
        self.assertEqual(self.words(**fix, gnss_speed_ms=20, gnss_course_deg=350, gnss_alt_m=100, temp_unit="C"), ["72km/h", "N 100m"])
        self.assertEqual(self.words(**fix, gnss_speed_ms=20, gnss_course_deg=225, gnss_alt_m=4392, temp_unit="F"), ["45mph", "14409ft"])
        self.assertEqual(self.words(gnss_state="acquiring", gnss_in_view=5), ["SEARCHING", "5 SEEN"])
        self.assertEqual(self.words(gnss_state="stale", gnss_lost_s=130), ["FIX LOST", "2m AGO"])

    def test_fits_the_panel(self):
        from PIL import Image, ImageDraw
        _, _, medium, _ = oled.load_glance_fonts()
        d = ImageDraw.Draw(Image.new("1", (128, 64)))
        for text in ("SEARCHING", "40 SEEN", "FIX LOST", "59s AGO", "120km/h", "SW 9999ft", "NW 4392m", "32 SATS"):
            self.assertLessEqual(d.textlength(text, font=medium), 128, text)

    def test_only_shown_with_a_receiver(self):
        e = glance.GLANCE_PAGES["gnss"]["eligible"]
        self.assertFalse(e({}) or e({"gnss_state": "disconnected"}) or e({"gnss_state": "invalid"}))
        self.assertTrue(e({"gnss_state": "acquiring"}))


if __name__ == "__main__":
    unittest.main()

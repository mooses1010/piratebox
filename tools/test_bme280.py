#!/usr/bin/env python3
"""BME280 integration (2026-12-17): the real firmware drivers on a simulated
I2C bus, the Pi-side reading path, the OLED page and the Live Display screen.

Run: python3 tools/test_bme280.py        (needs g++; no hardware touched)
"""
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import jsdom_lite  # noqa: E402
import piratebox_esp32_client as client  # noqa: E402
import piratebox_esp32_supervisor as sup  # noqa: E402
import piratebox_glance as glance  # noqa: E402
import piratebox_hardware_health as health  # noqa: E402
import piratebox_history as history  # noqa: E402
import piratebox_history_sampler as sampler  # noqa: E402
import piratebox_oled_daemon as oled  # noqa: E402

FW = ROOT / "esp32-firmware"
GOOD = {"ok": True, "temp_c": 25.0, "humidity_pct": 50.0, "pressure_hpa": 1008.3, "age_s": 2, "chip_id": "0x60"}
ROLES = {f"28{i:014x}": {"name": None, "commissioned": True, "physical_index": i} for i in range(1, 6)}

FAKE_ARDUINO = r"""
#pragma once
#include <stdint.h>
#include <string.h>
#include <math.h>
#define HIGH 1
#define LOW 0
#define INPUT_PULLUP 1
#define PULLUP 2
#define OUTPUT_OPEN_DRAIN 4
extern unsigned long fakeNow; extern int sdaStuckClocks;
inline unsigned long millis() { return fakeNow; }
inline void delay(unsigned long ms) { fakeNow += ms; }
inline void delayMicroseconds(int) {}
inline void pinMode(int, int) {}
inline void digitalWrite(int pin, int v) { if (pin == 9 && v == HIGH && sdaStuckClocks > 0) sdaStuckClocks--; }
inline int digitalRead(int) { return sdaStuckClocks > 0 ? LOW : HIGH; }
"""
FAKE_WIRE = r"""
#pragma once
#include "Arduino.h"
struct FakeWire {
    bool bh = true, bme = true; uint8_t chip = 0x60; uint8_t regs[256] = {0}; uint8_t lux[2] = {0, 120};
    int transactions = 0, begins = 0; bool humOn = false;
    uint8_t addr = 0, ptr = 0, buf[40], tx[4]; int n = 0, pos = 0;
    bool there(int a) { return sdaStuckClocks == 0 && ((a == 0x23 && bh) || (a == 0x76 && bme)); }
    void begin(int, int, uint32_t) { begins++; }
    void end() {}
    void beginTransmission(uint8_t a) { addr = a; n = 0; }
    void write(uint8_t v) { tx[n++] = v; }
    int endTransmission() {
        transactions++;
        if (!there(addr)) return 2;
        if (addr == 0x76 && n) {
            ptr = tx[0];
            if (n == 2) {
                if (tx[0] == 0xE0) humOn = false;                 // soft reset
                if (tx[0] == 0xF2) humOn = tx[1] & 7;
                if (tx[0] == 0xF4 && !humOn) { regs[0xFD] = 0x80; regs[0xFE] = 0; }
            }
        }
        return 0;
    }
    int requestFrom(int a, int count) {
        transactions++;
        if (!there(a)) return 0;
        for (int i = 0; i < count; i++) buf[i] = a == 0x23 ? lux[i] : (ptr + i == 0xD0 ? chip : regs[ptr + i]);
        pos = 0; return count;
    }
    int read() { return buf[pos++]; }
};
extern FakeWire Wire;
"""
# Calibration and raw T/P from the worked example in Bosch's BMP280 datasheet
# (same formulas and layout); humidity values are typical for a real part.
HARNESS = r"""
#include <stdio.h>
#include "bme280.h"
#include "bh1750.h"
#include "bme280_math.h"
#include "i2c_bus.h"
#include "Wire.h"
unsigned long fakeNow = 0; int sdaStuckClocks = 0; FakeWire Wire;
static void put16(int r, int v) { Wire.regs[r] = v & 255; Wire.regs[r + 1] = (v >> 8) & 255; }
static void run(unsigned long ms) { for (unsigned long e = fakeNow + ms; fakeNow < e; fakeNow += 5) { pb_bh1750_tick(fakeNow); pb_bme280_tick(fakeNow); } }
static void show(const char *what) {
    const Bme280Reading &b = pb_bme280_reading(); const Bh1750Reading &l = pb_bh1750_reading();
    printf("{\"step\":\"%s\",\"ok\":%d,\"ever\":%d,\"t\":%.3f,\"h\":%.4f,\"p\":%.4f,\"chip\":%d,\"err\":\"%s\",\"lux_ok\":%d,\"lux\":%.2f,\"lux_err\":\"%s\",\"tx\":%d,\"begins\":%d}\n",
        what, b.ok, b.everFound, b.tempC, b.humidityPct, b.pressureHpa, b.chipId, b.err, l.ok, l.lux, l.err, Wire.transactions, Wire.begins);
    Wire.transactions = 0;
}
static void fill() {
    int c[12] = {27504, 26435, -1000, 36477, -10685, 3024, 2855, 140, -7, 15500, -14600, 6000};
    for (int i = 0; i < 12; i++) put16(0x88 + 2 * i, c[i]);
    Wire.regs[0xA1] = 75; put16(0xE1, 362); Wire.regs[0xE3] = 0;      // H1 H2 H3
    Wire.regs[0xE4] = 0x13; Wire.regs[0xE5] = 0x29; Wire.regs[0xE6] = 0x03; Wire.regs[0xE7] = 30; // H4=313 H5=50 H6
    int p = 415148, t = 519888, h = 30000;
    Wire.regs[0xF7] = p >> 12; Wire.regs[0xF8] = p >> 4; Wire.regs[0xF9] = p << 4;
    Wire.regs[0xFA] = t >> 12; Wire.regs[0xFB] = t >> 4; Wire.regs[0xFC] = t << 4;
    Wire.regs[0xFD] = h >> 8; Wire.regs[0xFE] = h;
}
int main(int argc, char **argv) {
    fill();
    const char *mode = argv[1];
    bool absent = !strcmp(mode, "absent"), wrong = !strcmp(mode, "wrong");
    if (absent) Wire.bh = Wire.bme = false;
    if (wrong) Wire.chip = 0x58;
    if (!strcmp(mode, "blank")) memset(Wire.regs + 0x88, 0xFF, 26);
    pb_i2c_begin(); pb_bh1750_init(); pb_bme280_init(); show("boot");
    if (absent) {
        Wire.transactions = 0; run(600000); show("ten_minutes_absent");
        Wire.bh = Wire.bme = true; run(31000); show("plugged_in");
    } else if (!strcmp(mode, "normal")) {
        run(60000); show("minute");
        Wire.bme = false; run(10100); show("one_miss");
        run(30000); show("unplugged"); run(300000); show("still_unplugged");
        fill(); Wire.bme = true; run(31000); show("replugged");
        Wire.regs[0xFD] = 0x80; Wire.regs[0xFE] = 0; run(10100); show("humidity_skipped");
        fill(); run(10100); show("recovered");
        Wire.bh = false; run(20000); show("light_unplugged");
        Wire.bh = true; run(31000); show("light_back");
        sdaStuckClocks = 5; run(65000); show("bus_was_stuck");
    } else if (wrong) { run(60000); show("wrong_later"); }
    Bme280Calib c; uint8_t h[7]; for (int i = 0; i < 7; i++) h[i] = Wire.regs[0xE1 + i];
    h[3] = 0xFF; h[4] = 0x2F; h[5] = 0xFE; bme280_parse_calib(Wire.regs + 0x88, h, c);
    printf("{\"step\":\"negative_h\",\"h4\":%d,\"h5\":%d}\n", c.H4, c.H5);
}
"""


class FirmwareDriverTests(unittest.TestCase):
    """Compiles the shipped bme280.cpp, bh1750.cpp and i2c_bus.cpp."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        (d / "Arduino.h").write_text(FAKE_ARDUINO)
        (d / "Wire.h").write_text(FAKE_WIRE)
        (d / "main.cpp").write_text(HARNESS)
        subprocess.run(["g++", "-std=c++17", "-O1", "-fwrapv", "-fpermissive", "-w", f"-I{d}", f"-I{FW / 'include'}",
                        str(d / "main.cpp"), *(str(FW / "src" / f"{n}.cpp") for n in ("bme280", "bh1750", "i2c_bus")),
                        "-o", str(d / "sim")], check=True)
        cls.runs = {}
        for mode in ("normal", "absent", "wrong", "blank"):
            out = subprocess.run([str(d / "sim"), mode], capture_output=True, text=True, check=True, timeout=30).stdout
            cls.runs[mode] = {r["step"]: r for r in map(json.loads, out.splitlines())}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_bosch_worked_example(self):
        r = self.runs["normal"]["boot"]
        self.assertTrue(r["ok"] and r["ever"])
        self.assertEqual(r["chip"], 0x60)
        self.assertAlmostEqual(r["t"], 25.08, places=2)
        self.assertAlmostEqual(r["p"], 1006.5327, places=3)

    def test_humidity_matches_the_datasheet_float_formula(self):
        t_fine, h1, h2, h3, h4, h5, h6 = 128422, 75, 362, 0, 313, 50, 30
        v = t_fine - 76800.0
        v = (30000 - (h4 * 64.0 + h5 / 16384.0 * v)) * (
            h2 / 65536.0 * (1.0 + h6 / 67108864.0 * v * (1.0 + h3 / 67108864.0 * v)))
        v *= 1.0 - h1 * v / 524288.0
        self.assertTrue(10 < v < 90)
        self.assertAlmostEqual(self.runs["normal"]["boot"]["h"], v, delta=0.1)

    def test_twelve_bit_calibration_values_keep_their_sign(self):
        r = self.runs["normal"]["negative_h"]
        self.assertEqual((r["h4"], r["h5"]), (-1, -30))

    def test_one_miss_is_a_read_failure_and_three_are_a_disconnect(self):
        n = self.runs["normal"]
        self.assertEqual((n["one_miss"]["ok"], n["one_miss"]["err"]), (0, "read_failed"))
        self.assertEqual((n["unplugged"]["ok"], n["unplugged"]["err"]), (0, "disconnected"))
        self.assertTrue(n["unplugged"]["ever"], "the capability must not vanish")
        self.assertTrue(n["unplugged"]["lux_ok"], "BH1750 unaffected")

    def test_replugged_sensor_recovers_without_a_reboot(self):
        self.assertTrue(self.runs["normal"]["replugged"]["ok"])
        self.assertAlmostEqual(self.runs["normal"]["replugged"]["t"], 25.08, places=2)

    def test_unmeasured_humidity_is_rejected_not_published(self):
        r = self.runs["normal"]
        self.assertEqual((r["humidity_skipped"]["ok"], r["humidity_skipped"]["err"]), (0, "invalid_data"))
        self.assertTrue(r["recovered"]["ok"])

    def test_bh1750_reading_and_recovery(self):
        r = self.runs["normal"]
        self.assertAlmostEqual(r["boot"]["lux"], 100.0, places=1)
        self.assertEqual((r["light_unplugged"]["lux_ok"], r["light_unplugged"]["lux_err"]), (0, "disconnected"))
        self.assertTrue(r["light_back"]["lux_ok"])

    def test_stuck_bus_is_freed(self):
        r = self.runs["normal"]["bus_was_stuck"]
        self.assertTrue(r["ok"] and r["lux_ok"])
        self.assertGreater(r["begins"], 1)

    def test_absent_sensors_cost_almost_nothing_and_are_found_later(self):
        a = self.runs["absent"]
        self.assertFalse(a["boot"]["ever"])
        self.assertLessEqual(a["ten_minutes_absent"]["tx"], 42)   # two probes per 30 s
        self.assertTrue(a["plugged_in"]["ok"] and a["plugged_in"]["lux_ok"])

    def test_bmp280_is_named_and_never_published_as_a_bme280(self):
        for step in ("boot", "wrong_later"):
            r = self.runs["wrong"][step]
            self.assertEqual((r["ok"], r["ever"], r["err"], r["chip"]), (0, 0, "wrong_chip", 0x58))

    def test_blank_calibration_is_rejected(self):
        r = self.runs["blank"]["boot"]
        self.assertEqual((r["ok"], r["ever"], r["err"]), (0, 0, "invalid_data"))


def diag(sensors=None, caps=("temp_internal", "bme280"), known=("bme280",), **kw):
    return {"connected": True, "stale": False, "capabilities": list(caps), "known_capabilities": list(known),
            "sensors": sensors if sensors is not None else {"bme280": dict(GOOD, dew_point_c=13.9)}, **kw}


class PiSideTests(unittest.TestCase):
    def test_dew_point_against_published_values(self):
        for t, rh, want in ((25, 50, 13.9), (20, 100, 20.0), (30, 30, 10.5), (0, 80, -3.0)):
            self.assertAlmostEqual(sup.dew_point_c(t, rh), want, delta=0.15)

    def test_dew_point_never_invented(self):
        for t, rh in ((None, 50), (20, None), (20, 0), (20, 101), (float("nan"), 50), (True, 50), (200, 50)):
            self.assertIsNone(sup.dew_point_c(t, rh))

    def _state(self, sensors, caps):
        state = sup.fresh_state()
        sup.handle_line(state, json.dumps({"v": 1, "t": "hello", "fw": "0.3.0", "board": "b", "uptime_ms": 5,
                                           "caps": caps, "i2c": ["0x23", "0x76"]}).encode(), 10.0)
        sup.handle_line(state, json.dumps({"v": 1, "t": "sensors", "readings": sensors}).encode(), 10.0)
        return state

    def test_export_adds_dew_point_without_touching_live_state(self):
        state = self._state({"bme280": GOOD}, ["bme280"])
        out = sup.build_export(state, 1.0, None, {"bme280": 1})
        self.assertAlmostEqual(out["sensors"]["bme280"]["dew_point_c"], 13.85, delta=0.1)
        self.assertEqual(out["i2c_devices"], ["0x23", "0x76"])
        self.assertEqual(out["known_capabilities"], ["bme280"])
        self.assertNotIn("dew_point_c", state["sensors"]["bme280"])

    def test_old_firmware_still_understood(self):
        state = sup.fresh_state()
        sup.handle_line(state, b'{"v":1,"t":"hello","fw":"0.2.0","board":"b","uptime_ms":5,"caps":["temp_internal","bh1750"]}', 1.0)
        out = sup.build_export(state, 1.0)
        self.assertEqual((out["capabilities"], out["i2c_devices"], out["malformed_lines"]), (["temp_internal", "bh1750"], None, 0))

    def test_late_hello_is_not_a_reboot(self):
        state = self._state({}, [])
        sup.handle_line(state, b'{"v":1,"t":"hello","fw":"0.3.0","board":"b","uptime_ms":900000,"caps":["bme280"]}', 11.0)
        self.assertEqual((state["reboot_count"], state["caps"]), (0, ["bme280"]))

    def test_heartbeats_without_readings_go_stale(self):
        state = self._state({"bme280": GOOD}, ["bme280"])
        state["last_heartbeat_monotonic"] = 40.0
        sup.check_staleness(state, 25.0)
        self.assertFalse(state["stale"])
        sup.check_staleness(state, 40.0)
        self.assertTrue(state["stale"])

    def test_known_sensors_survive_and_are_written_once(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "known.json")
            known = sup.remember_sensors(sup.load_known_sensors(path), ["temp_internal", "bme280"], 100.0, path)
            self.assertEqual(sup.load_known_sensors(path), {"bme280": 100})
            stamp = os.stat(path).st_mtime_ns
            self.assertIs(sup.remember_sensors(known, ["bme280"], 200.0, path), known)
            self.assertEqual(os.stat(path).st_mtime_ns, stamp)
            Path(path).write_text("{broken")
            self.assertEqual(sup.load_known_sensors(path), {})

    def test_probes_unplugged_at_boot_stay_identifiable(self):
        out = sup.build_export(self._state({"bme280": GOOD}, ["bme280"]), 1.0, ROLES)
        block = out["sensors"]["ds18b20"]
        self.assertEqual((len(block["commissioned"]), block["probes"], block["bus_ok"]), (5, {}, None))
        bus = health.classify_ds18b20_bus(diag(out["sensors"]), set(ROLES))
        self.assertEqual((bus["state"], len(bus["missing_commissioned"])), ("UNAVAILABLE", 5))

    def test_oled_warns_for_probes_lost_while_running_only(self):
        unplugged = diag({"ds18b20": {"bus_ok": None, "probes": {}}})
        self.assertIsNone(oled.compute_hardware_warning_text(unplugged, set(ROLES)))
        lost = diag({"ds18b20": {"bus_ok": False, "probes": {}}}, caps=["ds18b20"])
        self.assertEqual(oled.compute_hardware_warning_text(lost, set(ROLES)), "SENSOR BUS")

    def test_classification(self):
        c = health.classify_simple_sensor
        self.assertEqual(c(diag(), "bme280"), "AVAILABLE")
        self.assertEqual(c(diag({}, caps=[]), "bme280"), "UNAVAILABLE")
        self.assertEqual(c(diag({}, caps=[], known=[]), "bme280"), "NOT_INSTALLED")
        self.assertEqual(c(diag({"bme280": {"ok": False, "err": "disconnected"}}), "bme280"), "DEGRADED")
        self.assertEqual(c(diag({"bme280": {"ok": False, "err": "wrong_chip"}}, caps=[], known=[]), "bme280"), "DEGRADED")

    def test_history_records_all_four_quantities_or_none(self):
        saved = client.get_diagnostics, history.HISTORY_DIR, sampler.read_ups_block, sampler._read_pi_signals
        sampler.read_ups_block, sampler._read_pi_signals = lambda: None, lambda: {}
        try:
            with tempfile.TemporaryDirectory() as d:
                history.HISTORY_DIR = d
                client.get_diagnostics = lambda: diag()
                got = sampler.sample_once(1000.0)["recorded"]
                self.assertEqual(set(got), {"bme280_temp", "bme280_humidity", "bme280_pressure", "bme280_dew_point"})
                self.assertEqual(history.load_signal_history("bme280_pressure")["raw"], [{"t": 1000.0, "v": 1008.3}])
                client.get_diagnostics = lambda: diag({"bme280": {"ok": False, "err": "disconnected"}})
                self.assertEqual(sampler.sample_once(2000.0)["recorded"], [])
        finally:
            client.get_diagnostics, history.HISTORY_DIR, sampler.read_ups_block, sampler._read_pi_signals = saved

    def test_oled_page_only_with_a_current_reading(self):
        self.assertEqual(client.current_climate(diag())["temp_c"], 25.0)
        self.assertIsNone(client.current_climate(diag(connected=False) | {"connected": False}))
        self.assertIsNone(client.current_climate(diag() | {"stale": True}))
        self.assertIsNone(client.current_climate(diag({"bme280": {"ok": False, "err": "read_failed"}})))
        eligible = glance.GLANCE_PAGES["climate"]["eligible"]
        self.assertFalse(eligible({"climate_temp_c": None}))
        self.assertTrue(eligible({"climate_temp_c": 0.0}))

    def test_oled_lines_fit_the_canvas(self):
        from PIL import Image, ImageDraw
        draw = ImageDraw.Draw(Image.new("1", (128, 64)))
        _, label, medium, _ = oled.load_glance_fonts()
        for text, font in (("IN CASE", label), ("185F 100%", medium), ("-40C 100%", medium), ("1100hPa", medium)):
            box = draw.textbbox((0, 0), text, font=font)
            self.assertLessEqual(box[2] - box[0], 128, text)


def environment(climate, probes_connected, unit="C", lux=5.0):
    hist = {"points": [[1000 + i * 1800, 20 + i % 3] for i in range(48)], "min": 20, "max": 22, "range_s": 86400, "trend_per_h": None}
    if climate:
        climate = dict(climate, history={"temp": hist, "humidity": hist, "pressure": hist})
    return {"link": "AVAILABLE", "unit": unit, "climate": climate,
            "probes": [{"label": f"Probe {i}", "state": "AVAILABLE" if i <= probes_connected else "DEGRADED",
                        "connected": i <= probes_connected, "role_assigned": False,
                        "value": 21.0 if i <= probes_connected else None, "history": hist} for i in range(1, 6)],
            "light": {"available": True, "lux": lux, "label": "Dark", "description": "", "history": hist},
            "internal": {"value": 40.0, "history": hist}}


class LiveDisplayTests(unittest.TestCase):
    """Runs the real display.js Environment screen."""
    OK = {"available": True, "problem": "", "temp": 25.0, "dew_point": 13.9, "humidity": 50, "pressure": 1008.3,
          "tendency": {"delta_hpa": -2.1, "text": "Falling"}}

    def render(self, env):
        s = (ROOT / "var/www/html/public/display/display.js").read_text(encoding="utf-8")
        cut = s.index("    // System ----")
        js = jsdom_lite.JS()
        js.run("window.PIRATEBOX_LD_NODES={};window.PIRATEBOX_LD_LANG='en';window.PIRATEBOX_THEMES=[];")
        js.run(s[:cut] + "    function loadSeen() { return {}; }\n    window.TESTENV = function (e) { data = { environment: e, generated_at: 1, clock: { tz: 'UTC' } };"
               " return R.environment(); };\n}());")
        js.run("var S = TESTENV(" + json.dumps(env) + ");")
        return int(js.run("String(S.querySelectorAll('.ld-env-card').length)")), js.run("S.textContent")

    def test_disconnected_probes_share_one_named_card(self):
        n, text = self.render(environment(self.OK, 0))
        self.assertEqual(n, 7)
        self.assertIn("disconnected", text)
        self.assertIn("Probe 1, Probe 2, Probe 3, Probe 4, Probe 5", text)
        for want in ("25.0°", "50%", "1008.3 hPa", "Falling", "2.1 hPa in 3 h", "not sea-level adjusted", "Air in the case"):
            self.assertIn(want, text)

    def test_never_more_than_eight_cards_and_nothing_lost(self):
        for connected in range(6):
            n, text = self.render(environment(self.OK, connected))
            self.assertLessEqual(n, 8, connected)
            for want in ("Air in the case", "Air pressure", "Ambient light", "50% humidity", "upervisor chip"):
                self.assertIn(want, text, connected)

    def test_unavailable_sensor_says_so_and_shows_no_value(self):
        gone = {"available": False, "problem": "disconnected", "temp": None, "dew_point": None, "humidity": None,
                "pressure": None, "tendency": None}
        _, text = self.render(environment(gone, 0))
        self.assertIn("Disconnected", text)
        self.assertIn("no reading", text)
        self.assertNotIn("NaN", text)

    def test_without_a_bme280_the_old_eight_cards_remain(self):
        n, text = self.render(environment(None, 5))
        self.assertEqual(n, 8)
        self.assertIn("Battery cells", text)


if __name__ == "__main__":
    unittest.main()

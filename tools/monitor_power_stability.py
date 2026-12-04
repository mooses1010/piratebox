#!/usr/bin/env python3
"""
READ-ONLY power-stability monitor for the UPS HAT (D) validation rounds
(2026-12-03). Samples every --interval seconds and writes one JSON line
per sample, then prints a summary:

  - `vcgencmd get_throttled` (undervoltage / throttling, current + sticky)
  - the INA219 battery monitor, via piratebox_ups.read_raw() - the same
    three plain register reads the live poller does; nothing is written
  - status.json's published `ups.monitor` state
  - the RTC, via /sys/class/rtc/rtc0/since_epoch (a real I2C read
    through the kernel driver - checks shared-bus coexistence)
  - CPU temperature, busy %, ARM clock, core voltage
  - a hash of `lsusb` (any USB drop/re-enumeration changes it)

Runs as an ordinary user in the `i2c` group; no sudo. Never writes to
any device, register, config or live data file.

  python3 tools/monitor_power_stability.py --samples 150 --out run.jsonl
  python3 tools/monitor_power_stability.py --summary run.jsonl

Used for: the reconnect round (docs/POWER-UPS-DESIGN.md §10c), and the
operator-assisted Wi-Fi load, on-battery and endurance tests that
follow it. The derived current carries the same UNVERIFIED shunt scale
and sign as piratebox_ups.py - the summary says so.
"""
import argparse
import collections
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

STATUS_FILE = "/run/piratebox/status.json"
RTC_EPOCH = "/sys/class/rtc/rtc0/since_epoch"


def _sh(cmd: str) -> str:
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10).stdout.strip()
    except subprocess.TimeoutExpired:
        return ""


def _cpu_times():
    fields = list(map(int, open("/proc/stat").readline().split()[1:]))
    return sum(fields), fields[3] + fields[4]


def take_sample(ups, prev_cpu):
    t0 = time.time()
    s = {"t": round(t0, 1), "throttled": _sh("vcgencmd get_throttled").split("=")[-1]}
    raw = ups.read_raw()
    s["ups_result"], s["ups_error"] = raw["result"], raw["error"]
    if raw["registers"]:
        m = ups.interpret_registers(raw["registers"])
        s.update(v=m["battery_voltage_v"], shunt_mv=m["shunt_mv"], i=m["battery_current_a"],
                 flow=ups.classify_flow(m["battery_current_a"]),
                 pct=ups.estimate_percent(m["battery_voltage_v"]), problems=m["problems"])
    try:
        st = json.load(open(STATUS_FILE))
        s["status_monitor"] = (st.get("ups") or {}).get("monitor")
        s["wifi_clients"] = st.get("wifi_clients")
    except (OSError, ValueError) as e:
        s["status_monitor"] = f"ERR {e}"
    try:
        s["rtc_skew"] = int(open(RTC_EPOCH).read().strip()) - int(t0)
    except (OSError, ValueError) as e:
        s["rtc_error"] = str(e)
    s["temp_c"] = _sh("vcgencmd measure_temp").split("=")[-1].rstrip("'C")
    clock = _sh("vcgencmd measure_clock arm").split("=")[-1]
    s["arm_mhz"] = int(clock) // 1000000 if clock.isdigit() else None
    s["core_v"] = _sh("vcgencmd measure_volts core").split("=")[-1]
    cur = _cpu_times()
    dt, di = cur[0] - prev_cpu[0], cur[1] - prev_cpu[1]
    s["busy"] = round(100 * (1 - di / dt), 1) if dt else 0.0
    s["usb"] = hashlib.md5(_sh("lsusb").encode()).hexdigest()[:8]
    return s, cur


def summarize(samples) -> dict:
    """Pure: list of sample dicts -> summary dict."""
    c = collections.Counter
    volts = [x["v"] for x in samples if x.get("v") is not None]
    amps = [x["i"] for x in samples if x.get("i") is not None]
    temps = [float(x["temp_c"]) for x in samples if x.get("temp_c")]
    busy = [x["busy"] for x in samples if "busy" in x]
    return {
        "samples": len(samples),
        "span_s": round(samples[-1]["t"] - samples[0]["t"], 1) if samples else 0,
        "throttled": dict(c(x["throttled"] for x in samples)),
        "ups_reads_ok": sum(1 for x in samples if x.get("ups_result") == "ok"),
        "ups_errors": sorted({x["ups_error"] for x in samples if x.get("ups_error")}),
        "status_monitor": dict(c(str(x.get("status_monitor")) for x in samples)),
        "battery_v": [min(volts), max(volts)] if volts else None,
        "current_a_unverified": [min(amps), max(amps), round(sum(amps) / len(amps), 3)] if amps else None,
        "flow": dict(c(str(x.get("flow")) for x in samples)),
        "percent_estimate": [min(x["pct"] for x in samples if x.get("pct") is not None),
                             max(x["pct"] for x in samples if x.get("pct") is not None)] if volts else None,
        "rtc_errors": sum(1 for x in samples if "rtc_error" in x),
        "rtc_skew_s": dict(c(x.get("rtc_skew") for x in samples if "rtc_skew" in x)),
        "temp_c": [min(temps), max(temps)] if temps else None,
        "busy_pct_avg_max": [round(sum(busy) / len(busy), 1), max(busy)] if busy else None,
        "arm_mhz": [min(x["arm_mhz"] for x in samples if x.get("arm_mhz")),
                    max(x["arm_mhz"] for x in samples if x.get("arm_mhz"))] if samples else None,
        "usb_tree_variants": len({x.get("usb") for x in samples}),
        "wifi_clients_max": max((x.get("wifi_clients") or 0 for x in samples), default=0),
        "note": "current/flow use piratebox_ups.py's UNVERIFIED shunt scale and sign",
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--samples", type=int, default=150)
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--out", default="power-stability.jsonl")
    ap.add_argument("--summary", metavar="JSONL", help="only summarize an existing run")
    args = ap.parse_args(argv)
    if args.summary:
        samples = [json.loads(l) for l in open(args.summary) if l.strip()]
    else:
        import piratebox_ups as ups
        samples, prev = [], _cpu_times()
        with open(args.out, "w") as out:
            for _ in range(args.samples):
                t0 = time.time()
                s, prev = take_sample(ups, prev)
                samples.append(s)
                out.write(json.dumps(s) + "\n")
                out.flush()
                if s["throttled"] != "0x0" or s["ups_result"] != "ok":
                    print(f"{time.strftime('%T')} throttled={s['throttled']} ups={s['ups_result']} {s.get('ups_error') or ''}", flush=True)
                time.sleep(max(0.0, args.interval - (time.time() - t0)))
    print(json.dumps(summarize(samples), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

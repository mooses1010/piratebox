#!/usr/bin/env python3
"""Read-only 1 Hz undervoltage correlator (2026-12-04, POWER-INTEGRITY-DIAGNOSIS.md).

    python3 tools/undervoltage_watch.py [seconds=900] [out=~/piratebox-field-tests/uv-<time>.jsonl]

Every second: whole-CPU busy %, CPU MHz, the firmware's live
undervoltage/throttle bits (vcgencmd get_throttled), and the UPS
battery voltage/current already published in /run/piratebox/status.json
(no extra I2C traffic). Writes one JSON line per second and, at the end,
a summary of every undervoltage onset with the CPU load in the 5 s before
it, compared with the load across the whole run. Changes nothing.
"""
import json
import os
import subprocess
import sys
import time


def cpu_times():
    with open("/proc/stat") as fh:
        v = [int(x) for x in fh.readline().split()[1:]]
    idle = v[3] + v[4]
    return sum(v), idle


def throttled():
    try:
        out = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=2).stdout
        return int(out.strip().split("=")[1], 16)
    except Exception:  # noqa: BLE001
        return None


def mhz():
    try:
        with open("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq") as fh:
            return int(fh.read()) // 1000
    except OSError:
        return None


def ups():
    try:
        with open("/run/piratebox/status.json") as fh:
            u = json.load(fh).get("ups") or {}
        m = u.get("measured") or {}
        return m.get("battery_voltage_v"), (u.get("inferred") or {}).get("flow")
    except Exception:  # noqa: BLE001
        return None, None


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 900
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser(
        "~/piratebox-field-tests/uv-%s.jsonl" % time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    rows = []
    prev = cpu_times()
    end = time.time() + secs
    with open(out, "w") as fh:
        while time.time() < end:
            time.sleep(1)
            cur = cpu_times()
            dt, di = cur[0] - prev[0], cur[1] - prev[1]
            prev = cur
            th = throttled()
            v, flow = ups()
            r = {"t": round(time.time(), 1), "cpu": round(100 * (dt - di) / dt, 1) if dt else None, "mhz": mhz(),
                 "uv_now": None if th is None else bool(th & 0x1), "thr_now": None if th is None else bool(th & 0x4),
                 "v": v, "flow": flow}
            rows.append(r)
            fh.write(json.dumps(r) + "\n")
            fh.flush()
    onsets = [i for i, r in enumerate(rows) if r["uv_now"] and (i == 0 or not rows[i - 1]["uv_now"])]
    loads = [r["cpu"] for r in rows if r["cpu"] is not None]
    avg = sum(loads) / len(loads) if loads else 0
    summary = {"samples": len(rows), "uv_onsets": len(onsets), "uv_seconds": sum(1 for r in rows if r["uv_now"]),
               "cpu_avg": round(avg, 1),
               "onsets": [{"t": time.strftime("%H:%M:%S", time.localtime(rows[i]["t"])),
                           "cpu_5s_before_max": max((x["cpu"] or 0) for x in rows[max(0, i - 5):i + 1]),
                           "mhz": rows[i]["mhz"], "v": rows[i]["v"], "flow": rows[i]["flow"]} for i in onsets]}
    with open(out, "a") as fh:
        fh.write(json.dumps({"summary": summary}) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()

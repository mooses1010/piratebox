#!/usr/bin/env python3
"""Safety watcher for a battery_test_logger.py log (docs/FIELD-VALIDATION-PLAN.md §3).

    python3 tools/battery_test_watch.py <log> <baseline_usb_device_count>

Read-only. Prints the latest reading and any alert: voltage <= 3.55 V
(early warning before the 3.50 V stop), drop faster than 0.03 V/min over
the last minute, throttling/undervoltage now, SoC > 75 C, probe > 40 C,
UPS read failures, ESP32 dropouts, USB/ALFA/service changes.
Used for supervised battery run 1 (2026-12-04, ea237d1); moved into the
repo from the session scratchpad so the next run does not depend on it.
"""
import json, sys, time
path, base_usb = sys.argv[1], int(sys.argv[2])
alerts, seen = [], set()
rows = [json.loads(l) for l in open(path) if l.strip()]
fast = [r for r in rows if r.get("v") is not None]
def a(key, msg):
    if key not in seen:
        seen.add(key); alerts.append(msg)
for r in rows:
    t = r["time"]
    if r.get("ina") != "ok": a("ina"+t, f"{t} UPS read {r.get('ina')} {r.get('error')}")
    v = r.get("v")
    if v is not None and v <= 3.55: a("v355", f"{t} VOLTAGE {v} <= 3.55 (stop at 3.50)")
    if "throttled" in r and r["throttled"] and int(r["throttled"], 16) & 0xF: a("thr"+r["throttled"], f"{t} THROTTLED NOW {r['throttled']}")
    if r.get("soc_c", 0) > 75: a("soc", f"{t} SoC temp {r['soc_c']}")
    e = r.get("esp32")
    if e:
        if not e.get("connected") or e.get("stale"): a("esp"+t[:5], f"{t} ESP32 {e}")
        for k, c in (e.get("ds18b20") or {}).items():
            if c is not None and c > 40: a("ds"+k, f"{t} DS18B20 {k} {c} C")
    if r.get("services_down"): a("svc"+",".join(r["services_down"]), f"{t} SERVICES DOWN {r['services_down']}")
    if "usb_devices" in r and r["usb_devices"] != base_usb: a("usb"+str(r["usb_devices"]), f"{t} USB device count {r['usb_devices']} (was {base_usb})")
    if "esp32_tty" in r and not r["esp32_tty"]: a("tty", f"{t} ESP32 serial device missing")
    if "alfa" in r and not r["alfa"]: a("alfa", f"{t} ALFA pb-ap missing")
# rate over last 60 s of fast samples
recent = [r for r in fast if r["t"] >= fast[-1]["t"] - 60]
if len(recent) > 10:
    import statistics
    first = statistics.mean(x["v"] for x in recent[:5]); last = statistics.mean(x["v"] for x in recent[-5:])
    rate = (last - first) / ((recent[-1]["t"] - recent[0]["t"]) / 60)
    if rate < -0.03: alerts.append(f"FAST DROP {rate:.3f} V/min")
l = fast[-1]
print(f"{l['time']} v={l['v']} shunt={l['shunt_mv']}mV a005={l['a_005']} a001={l['a_001']}")
print("ALERTS:" if alerts else "no alerts", *alerts, sep="\n  ")

#!/usr/bin/env python3
"""Read-only recorder for the supervised battery test (docs/FIELD-VALIDATION-PLAN.md §3).

    python3 tools/battery_test_logger.py <name> [seconds=1200] [fast_interval=2] [slow_every=5]

Every `fast_interval` s: one INA219 read through piratebox_ups.read_raw()
(the same read-only register reads the status helper does - config, shunt,
bus; no register is ever written) -> battery V, raw shunt mV, current at
the configured 0.05 ohm and the 0.01 ohm alternative.
Every `slow_every` fast samples: CPU %, frequency, temperature, throttled
flags, memory/swap, ESP32 supervisor + DS18B20 temperatures, USB/I2C
device presence, core services, status.json UPS block (percent, source,
autoshutdown), and the homepage power indicator (/?fetch=power).

Writes one JSON line per sample to ~/piratebox-field-tests/<name>-<ts>.log.
Never changes anything. Stop early with Ctrl-C.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, "/usr/local/bin")
import piratebox_ups as ups  # noqa: E402  (installed copy = what the box runs)

SERVICES = ["hostapd", "dnsmasq", "nginx", "php8.4-fpm", "piratebox-oled", "piratebox-esp32-supervisor",
            "piratebox-fieldsync", "piratebox-mesh", "piratebox-button", "NetworkManager"]


def rd(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception as e:
        return {"_error": type(e).__name__}


def text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def cpu_times():
    f = text("/proc/stat").splitlines()[0].split()[1:]
    v = [int(x) for x in f]
    return sum(v), v[3] + v[4]


def fast():
    raw = ups.read_raw()
    row = {"ina": raw.get("result")}
    if raw.get("registers"):
        m = ups.interpret_registers(raw["registers"])
        row["v"] = m["battery_voltage_v"]
        row["shunt_mv"] = m["shunt_mv"]
        row["a_005"] = m["battery_current_a"]
        row["a_001"] = round(-m["shunt_mv"] / 1000 / 0.01, 3) if m["shunt_mv"] is not None else None
        row["problems"] = m["problems"] or None
    else:
        row["error"] = raw.get("error")
    return row


def slow(state):
    row = {}
    tot, idle = cpu_times()
    if state.get("cpu"):
        dt, di = tot - state["cpu"][0], idle - state["cpu"][1]
        row["cpu_pct"] = round(100 * (1 - di / dt), 1) if dt else None
    state["cpu"] = (tot, idle)
    row["cpu_mhz"] = int(text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq") or 0) // 1000
    row["soc_c"] = int(text("/sys/class/thermal/thermal_zone0/temp") or 0) / 1000
    try:
        row["throttled"] = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True,
                                          timeout=3).stdout.strip().split("=")[-1]
    except Exception:
        row["throttled"] = None
    mi = {}
    for line in (text("/proc/meminfo") or "").splitlines():
        k, v = line.split(":", 1)
        mi[k] = int(v.split()[0]) // 1024
    row["mem_avail_mb"] = mi.get("MemAvailable")
    row["swap_used_mb"] = mi.get("SwapTotal", 0) - mi.get("SwapFree", 0)
    e = rd("/run/piratebox-esp32/esp32-public.json")
    s = e.get("sensors") or {}
    row["esp32"] = {"connected": e.get("connected"), "stale": e.get("stale"),
                    "age": int(time.time() - e["generated_at"]) if e.get("generated_at") else None,
                    "internal_c": (s.get("temp_internal") or {}).get("value"),
                    "lux": (s.get("bh1750") or {}).get("value"),
                    "ds18b20": {k[-4:]: p.get("value") for k, p in ((s.get("ds18b20") or {}).get("probes") or {}).items()}}
    row["usb_devices"] = len([d for d in os.listdir("/sys/bus/usb/devices") if ":" not in d])
    row["esp32_tty"] = os.path.exists("/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBB028993-if00")
    row["alfa"] = os.path.exists("/sys/class/net/pb-ap")
    try:
        out = subprocess.run(["systemctl", "is-active"] + SERVICES, capture_output=True, text=True, timeout=5).stdout.split()
        row["services_down"] = [n for n, st in zip(SERVICES, out) if st != "active"]
    except Exception:
        row["services_down"] = None
    st = rd("/run/piratebox/status.json")
    u = st.get("ups") or {}
    row["status"] = {"age": int(time.time() - st["generated_at"]) if st.get("generated_at") else None,
                     "monitor": u.get("monitor"), "v": (u.get("measured") or {}).get("battery_voltage_v"),
                     "pct": (u.get("estimated") or {}).get("percent"), "flow": (u.get("inferred") or {}).get("flow"),
                     "source": (u.get("inferred") or {}).get("power_source"), "alert": (u.get("alert") or {}).get("level"),
                     "autoshutdown": f"{(u.get('autoshutdown') or {}).get('mode')}/{(u.get('autoshutdown') or {}).get('state')}",
                     "low_now": ((u.get("autoshutdown") or {}).get("sustain") or {}).get("low_now"),
                     "uv_now": (st.get("power") or {}).get("undervoltage_now"),
                     "clients": st.get("wifi_clients")}
    try:
        with urllib.request.urlopen("http://127.0.0.1/?fetch=power", timeout=5) as r:
            p = json.loads(r.read().decode("utf-8", "replace"))
        import re
        hp = {k: v for k, v in p.items() if k != "html" and not isinstance(v, (dict, list))}
        hp["text"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", p.get("html") or "")).strip()[:100]
        row["homepage_power"] = hp
    except Exception as ex:
        row["homepage_power"] = {"_error": type(ex).__name__}
    return row


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "battery"
    total = int(sys.argv[2]) if len(sys.argv) > 2 else 1200
    step = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
    every = int(sys.argv[4]) if len(sys.argv) > 4 else 5
    outdir = os.path.expanduser("~/piratebox-field-tests")
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.log")
    print(f"logging to {out} for {total}s", flush=True)
    state, n, end = {}, 0, time.time() + total
    while time.time() < end:
        t0 = time.monotonic()
        row = {"t": round(time.time(), 1), "time": time.strftime("%H:%M:%S")}
        try:
            row.update(fast())
        except Exception as ex:
            row["fast_error"] = f"{type(ex).__name__}: {ex}"[:120]
        if n % every == 0:
            try:
                row.update(slow(state))
            except Exception as ex:
                row["slow_error"] = f"{type(ex).__name__}: {ex}"[:120]
        with open(out, "a") as f:
            f.write(json.dumps(row) + "\n")
        n += 1
        time.sleep(max(0.2, step - (time.monotonic() - t0)))
    print("done:", out, flush=True)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
#
# Sensor-history sampler (2026-09-08) - the ONLY thing that decides
# "is this reading valid to record right now", and the ONLY caller of
# piratebox_history.record_sample(). Run as a oneshot systemd service,
# triggered by piratebox-history-sample.timer every ~5 minutes (see
# etc/systemd/system/) - NOT a long-running daemon (this project
# already has two of those - the ESP32 supervisor and the OLED daemon -
# and a third, always-running process for something this infrequent
# would be pure overhead; a timer-triggered oneshot is the same pattern
# piratebox-status.timer already uses).
#
# INTRODUCES NO NEW SENSOR POLLING: reads ONLY piratebox_esp32_client.
# get_diagnostics() - the exact same already-cached export every other
# consumer (the Environment page, the admin capability table, the OLED
# daemon) already reads. This process never opens a serial port, I2C
# bus, or 1-Wire bus - piratebox_esp32_supervisor.py remains the sole
# hardware owner (see that daemon's own header for why).
#
# VALIDITY, using the SAME shared classifiers the admin capability
# table and OLED daemon already use (piratebox_hardware_health.py) -
# no separate/competing notion of "is this sensor healthy" is invented
# here: only a signal currently classified AVAILABLE is recorded. This
# is what makes "stale/invalid/85C-init/CRC-failed/disconnected never
# recorded" true for free - piratebox_hardware_health.classify_
# simple_sensor()/classify_ds18b20_bus() and the firmware's own ok=false
# handling (esp32-firmware/src/ds18b20.cpp) already reject exactly those
# cases upstream of this script ever seeing a value.
import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

import piratebox_esp32_client as client  # noqa: E402
import piratebox_hardware_health as health  # noqa: E402
import piratebox_history as history  # noqa: E402

# Signal ids sampled from a flat {ok,value,unit} export shape - see
# piratebox_hardware_health.classify_simple_sensor()'s own docstring
# for the shape this assumes. Adding a future sensor of this same shape
# (a BME280 field, an INA226 field) means adding one entry here -
# nothing else in this module, piratebox_history.py, or the query/UI
# layer needs to change.
SIMPLE_SIGNALS = [
    ("bh1750", "ambient_lux"),
    ("temp_internal", "esp32_temp_internal"),
]

# One sensor, several quantities: (capability, field in its reading, signal id).
FIELD_SIGNALS = [
    ("bme280", "temp_c", "bme280_temp"),
    ("bme280", "humidity_pct", "bme280_humidity"),
    ("bme280", "pressure_hpa", "bme280_pressure"),
    ("bme280", "dew_point_c", "bme280_dew_point"),
]

# UPS HAT (D) battery signals (2026-12-03, docs/POWER-UPS-DESIGN.md
# §7). Read from status.json's "ups" block, which piratebox_ups.py
# (via the root status helper) already publishes every 30s - this
# script still opens no bus. (section, field, signal id): voltage is
# measured; current/power are shunt-derived and recorded under the
# same calibration caveat the block itself carries.
STATUS_FILE = "/run/piratebox/status.json"
UPS_MAX_AGE_SECONDS = 120
# 2026-12-05: current/power are no longer recorded as derived values -
# the shunt calibration changed (0.05 -> provisional 0.01 ohm) and a
# derived series would silently mix two scales. The raw shunt voltage is
# recorded instead (measured, calibration-free); readers convert it with
# whatever calibration is in force. ups_battery_current/_power keep their
# pre-2026-12-05 history, all at the 0.05 ohm scale, and are not appended
# to again (includes/history.php merges the two for the current chart).
UPS_SIGNALS = [
    ("measured", "battery_voltage_v", "ups_battery_voltage"),
    ("measured", "shunt_mv", "ups_shunt_mv"),
]


def read_ups_block(path: str = STATUS_FILE):
    """status.json's "ups" block, or None if missing/unreadable."""
    try:
        with open(path, encoding="utf-8") as f:
            block = json.load(f).get("ups")
        return block if isinstance(block, dict) else None
    except Exception:
        return None


def sample_ups(block, now: float, recorded: list, skipped: list) -> None:
    """Records each UPS signal that is present in a fresh block. A
    missing section/field is a gap, never a carried-forward value."""
    if block is None:
        return
    read_at = block.get("read_at")
    if not isinstance(read_at, (int, float)) or now - read_at > UPS_MAX_AGE_SECONDS:
        for _, _, signal_id in UPS_SIGNALS:
            skipped.append((signal_id, "stale"))
        return
    for section, field, signal_id in UPS_SIGNALS:
        values = block.get(section)
        value = values.get(field) if isinstance(values, dict) else None
        if signal_id == "ups_shunt_mv" and not isinstance((block.get("derived") or {}).get("battery_current_a"), (int, float)):
            value = None   # shunt reading invalid this tick (e.g. ADC saturated)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            skipped.append((signal_id, block.get("monitor") or "no_value"))
            continue
        if history.record_sample(signal_id, now, value):
            recorded.append(signal_id)
        else:
            skipped.append((signal_id, "gap_guard"))


# Pi system signals (2026-12-04, Live Display System Health graphs).
# Read straight from the kernel, the same files the web pages read; no
# new process. (path, parser, signal id)
PI_THERMAL = "/sys/class/thermal/thermal_zone0/temp"
PI_MEMINFO = "/proc/meminfo"
PI_LOADAVG = "/proc/loadavg"


def _read_pi_signals(thermal=PI_THERMAL, meminfo=PI_MEMINFO, loadavg=PI_LOADAVG) -> dict:
    """{signal_id: value} for whichever system readings are available.
    A file that can't be read or parsed is simply absent (a gap)."""
    out = {}
    try:
        with open(thermal, encoding="ascii") as f:
            milli = int(f.read().strip())
        if -40000 < milli < 125000:
            out["pi_cpu_temp"] = round(milli / 1000.0, 1)
    except Exception:
        pass
    try:
        with open(meminfo, encoding="ascii") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    out["pi_mem_avail_mb"] = round(int(line.split()[1]) / 1024.0, 1)
                    break
    except Exception:
        pass
    try:
        with open(loadavg, encoding="ascii") as f:
            out["pi_load1"] = float(f.read().split()[0])
    except Exception:
        pass
    return out


def sample_pi(now: float, recorded: list, skipped: list, readings: dict = None) -> None:
    readings = _read_pi_signals() if readings is None else readings
    for signal_id in ("pi_cpu_temp", "pi_mem_avail_mb", "pi_load1"):
        if signal_id not in readings:
            skipped.append((signal_id, "unreadable"))
        elif history.record_sample(signal_id, now, readings[signal_id]):
            recorded.append(signal_id)
        else:
            skipped.append((signal_id, "gap_guard"))


def sample_once(now: float = None) -> dict:
    """Reads the current diagnostics once, decides validity per signal,
    records every currently-valid one. Returns a small summary dict
    (never raises) - {"recorded": [...], "skipped": [...]} - so the
    caller can log a concise, honest line without either side needing
    to re-derive what happened."""
    now = now if now is not None else time.time()
    diag = client.get_diagnostics()
    recorded = []
    skipped = []

    for capability, field, signal_id in [(c, "value", s) for c, s in SIMPLE_SIGNALS] + FIELD_SIGNALS:
        state = health.classify_simple_sensor(diag, capability)
        if state != "AVAILABLE":
            skipped.append((signal_id, state))
            continue
        reading = diag.get("sensors", {}).get(capability)
        value = reading.get(field) if isinstance(reading, dict) else None
        if not isinstance(value, (int, float)):
            skipped.append((signal_id, "no_value"))
            continue
        if history.record_sample(signal_id, now, value):
            recorded.append(signal_id)
        else:
            skipped.append((signal_id, "gap_guard"))

    ds18b20 = diag.get("sensors", {}).get("ds18b20")
    commissioned = ds18b20.get("commissioned") if isinstance(ds18b20, dict) else None
    commissioned_roms = set(commissioned.keys()) if isinstance(commissioned, dict) else set()
    probes = ds18b20.get("probes") if isinstance(ds18b20, dict) else {}
    probes = probes if isinstance(probes, dict) else {}

    for rom in commissioned_roms:
        signal_id = history.ds18b20_signal_id(rom)
        reading = probes.get(rom)
        # Per-probe validity: the reading must actually be present AND
        # ok this cycle - a commissioned probe that's temporarily
        # missing/failing is exactly the "gap" case (see module header),
        # never a fabricated/carried-forward value. The firmware itself
        # (esp32-firmware/src/ds18b20.cpp) already refuses to report
        # ok=true for a disconnected probe, a CRC failure, or the
        # 85C power-on/uninitialized-scratchpad sentinel value - this
        # script trusts that upstream validation rather than
        # re-implementing it.
        if not (isinstance(reading, dict) and reading.get("ok") is True):
            skipped.append((signal_id, "not_ok"))
            continue
        value = reading.get("value")
        if not isinstance(value, (int, float)):
            skipped.append((signal_id, "no_value"))
            continue
        if history.record_sample(signal_id, now, value):
            recorded.append(signal_id)
        else:
            skipped.append((signal_id, "gap_guard"))

    sample_ups(read_ups_block(), now, recorded, skipped)
    sample_pi(now, recorded, skipped)
    return {"recorded": recorded, "skipped": skipped}


def main() -> int:
    result = sample_once()
    print(f"history sampler: recorded {len(result['recorded'])} signal(s) "
          f"({', '.join(result['recorded']) or 'none'}); "
          f"{len(result['skipped'])} skipped.")
    for signal_id, reason in result["skipped"]:
        print(f"  skipped {signal_id}: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

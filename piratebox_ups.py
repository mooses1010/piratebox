#!/usr/bin/env python3
#
# Waveshare UPS HAT (D) monitoring (2026-12-03). The ONE module in this
# project that talks to the UPS HAT's battery monitor over I2C - every
# other consumer (status.json, OLED, history sampler, PHP) reads the
# "ups" block this module publishes via piratebox_status_helper.sh,
# never the bus itself. Design record: docs/POWER-UPS-DESIGN.md §5-§9.
#
# HARDWARE, FROM OFFICIAL SOURCES ONLY (not the E model - different
# board, different MCU register map; nothing from the E applies here):
#   - Waveshare "UPS HAT (D)" schematic (files.waveshare.com/wiki/
#     UPS-HAT-D/UPS_HAT_(D)_Schematic.pdf): ETA6953 charger/power-path,
#     TPS61088 boost to 5V, S-8261 single-cell protection with AO4402
#     FETs, 2x 21700 holders IN PARALLEL (1S2P) each behind its own 3A
#     PTC, INA219 on the battery path, STC8H1K08 MCU. The INA219 and
#     MCU are powered from an RT9193 3.3V LDO fed by the board's 5V net,
#     and reach the Pi only through pogo pins (5V/SDA/SCL/GND).
#   - Waveshare's own D demo (UPS_HAT_D.7z, INA219.py): INA219 at 0x43
#     on bus 1; MCU at 0x2D.
#
# READ-ONLY BY CONSTRUCTION: this module never writes any register on
# any device. It reads only the INA219's shunt-voltage (0x01), bus-
# voltage (0x02) and config (0x00) registers, whose LSBs are fixed by
# the INA219 datasheet (10uV / 4mV) and valid at power-on defaults -
# so no calibration write is needed, and nothing another tool may have
# configured is disturbed. Current is derived here in software from the
# shunt voltage. The MCU at 0x2D is never touched: the vendor demo
# writes 0x55 to its register 0x01 right before `poweroff` (apparently
# "cut output, restore when charger returns"), but that register is
# otherwise undocumented for the D, so using it is a deliberate,
# operator-gated future decision (docs/POWER-UPS-DESIGN.md §8), never
# something this module does.
#
# TWO OPEN CALIBRATION QUESTIONS, held as explicit flags until a
# physical test settles them (never silently assumed correct):
#   - SHUNT_OHMS: the schematic shows R20 and R21, each "0.1R 1% 2512",
#     in parallel = 0.05 ohm. The vendor demo's calibration comment
#     assumes 0.01 ohm. These disagree by 5x. UPDATED 2026-12-05: the
#     full discharge's energy balance supports 0.01 (POWER-UPS-DESIGN.md
#     §14), now the PROVISIONAL default (operator-approved, reversible
#     via /etc/piratebox/ups-calibration.conf). SHUNT_SCALE_VERIFIED
#     stays False - no independent meter has confirmed it - and derived
#     values are labelled "provisional". Runtime is published only as a
#     range from the observed discharge.
#   - Sign: the vendor demo negates the INA219 reading and treats the
#     result > 50mA as charging, i.e. raw positive shunt voltage =
#     discharging. Followed here; SIGN_CONVENTION_VERIFIED likewise.
#
# MEASURED vs DERIVED vs ESTIMATED is carried in the published block
# itself (see build_status()) so no consumer can blur them:
#   measured  - battery_voltage_v, shunt_mv (straight from registers)
#   derived   - battery_current_a, battery_power_w (shunt / SHUNT_OHMS)
#   inferred  - power_source (from current direction; the D exposes no
#               documented external-power signal to the Pi)
#   estimated - percent_estimate (voltage curve), runtime (gated)
#
# DEGRADE, NEVER CRASH: no smbus2, no ACK, I/O error, or implausible
# register contents all produce an honest published state
# (UNKNOWN/UNAVAILABLE/DEGRADED, same vocabulary as
# piratebox_hardware_health.py), never an exception out of main() and
# never a fabricated reading.
#
# NO NEW SERVICE: invoked once per piratebox-status.timer tick (30s)
# by the existing root status helper. Debounce state lives in tmpfs
# (/run/piratebox/ups-state.json); only edge-triggered power events
# ever reach the SD card (data/device-history.json "power_events",
# bounded by count).

import json
import os
import sys
import time

# Low-battery graceful shutdown (2026-12-03, docs/POWER-UPS-DESIGN.md
# §13) - a separate module so a fault there can never take UPS
# monitoring down with it: if it's missing or broken, the "ups" block is
# published exactly as before, plus an honest autoshutdown "error" state.
try:
    import piratebox_ups_shutdown as autoshutdown
except Exception:  # pragma: no cover - exercised by absence on old installs
    autoshutdown = None

I2C_BUS = 1
INA219_ADDRESS = 0x43
MCU_ADDRESS = 0x2D            # documented only - never read or written here

REG_CONFIG = 0x00
REG_SHUNT_VOLTAGE = 0x01
REG_BUS_VOLTAGE = 0x02

SHUNT_LSB_MV = 0.01           # INA219 datasheet: 10uV per bit, fixed
BUS_LSB_V = 0.004             # INA219 datasheet: 4mV per bit, fixed

# Shunt calibration (revised 2026-12-05, docs/POWER-UPS-DESIGN.md §14).
# 0.05 ohm (schematic: 2x 0.1R) gave physically impossible energy totals
# in two real discharges: the 2026-12-05 run from full to 3.27 V
# integrates to 7.3 Wh at 0.05 but 36.7 Wh (95 % of the 38.5 Wh nominal
# pack) at 0.01 - the vendor demo's value. The operator approved 0.01 as
# a PROVISIONAL calibration: used by default, labelled provisional
# everywhere, never "verified" (no independent meter has confirmed it).
# Reversible without code changes: /etc/piratebox/ups-calibration.conf
# with `shunt_ohms=0.05`. The raw shunt voltage is always published
# alongside, so nothing measured is lost whichever value is in force.
SHUNT_OHMS_SCHEMATIC = 0.05
SHUNT_OHMS_PROVISIONAL = 0.01
SHUNT_OHMS = SHUNT_OHMS_PROVISIONAL   # active default; see load_calibration()
SHUNT_OHMS_BOUNDS = (0.005, 0.2)
CALIBRATION_FILE = "/etc/piratebox/ups-calibration.conf"
SHUNT_SCALE_VERIFIED = False
SIGN_CONVENTION_VERIFIED = False      # consistent in every run so far; not independently checked

# Pack: Samsung INR21700-53G(1), Samsung SDI spec v1.2. Two cells in
# parallel is the only configuration the D supports.
CELLS_PARALLEL = 2
CELL_CAPACITY_AH = 5.3
CELL_NOMINAL_V = 3.63
CELL_MAX_CHARGE_V = 4.20
CELL_CUTOFF_V = 2.5           # 3.0V recommended for cycle life
PACK_NOMINAL_WH = CELLS_PARALLEL * CELL_CAPACITY_AH * CELL_NOMINAL_V

# Plausible range for a real single-cell reading. Outside it the
# number is a wiring/bus/decoding fault, not a battery state.
VALID_VOLTAGE_RANGE_V = (2.0, 4.40)

# Flow classification, in SHUNT MILLIVOLTS so it does not change with the
# calibration: these are exactly the thresholds in use (and validated in
# two battery runs) since 2026-12-03, when they were written as 0.05 A /
# 0.15 A at 0.05 ohm. Raw negative shunt voltage = charging.
CHARGING_THRESHOLD_MV = 2.5
DISCHARGING_THRESHOLD_MV = 7.5

# Warnings only - these levels never shut anything down themselves (the
# separate, voltage-based autoshutdown has its own threshold, §13). Rationale in
# docs/POWER-UPS-DESIGN.md §8: 3.30V keeps clear margin above the
# vendor demo's own 3.15V shutdown point, the 3.0V cycle-life floor,
# and the protection IC's (variant-unknown) over-discharge trip.
LOW_VOLTAGE_V = 3.50
CRITICAL_VOLTAGE_V = 3.30
ALERT_HYSTERESIS_V = 0.10
ALERT_DEBOUNCE_POLLS = 3      # ~90s at the status timer's 30s cadence
SOURCE_DEBOUNCE_POLLS = 2

LEVELS = ("normal", "low", "critical")

STATE_FILE = "/run/piratebox/ups-state.json"
DEVICE_HISTORY_FILE = "/var/www/html/data/device-history.json"
POWER_EVENTS_MAX = 200

# Resting open-circuit voltage -> state of charge, generic Li-ion NMC
# single cell. Approximate by nature: under load the cell reads low,
# while charging it reads high. Published as an estimate only.
OCV_CURVE = (
    (3.00, 0), (3.30, 3), (3.45, 8), (3.55, 15), (3.62, 25), (3.68, 35),
    (3.73, 45), (3.79, 55), (3.86, 65), (3.94, 75), (4.02, 85),
    (4.10, 93), (4.20, 100),
)

# Observed discharge (2026-12-05 07:16-13:59, docs/POWER-UPS-DESIGN.md
# §14): loaded battery voltage -> energy already used from full, Wh, at
# the provisional 0.01 ohm, normal idle load (4.9-7.4 W, mean 5.5 W),
# enclosure ~27 C. ONE cycle, first crossing of each voltage, 5-min
# samples. Used only while discharging, for "usable charge before the
# automatic shutdown point" and a runtime RANGE.
DISCHARGE_CURVE_WH = (
    (4.10, 0.0), (4.05, 0.91), (4.00, 5.07), (3.95, 10.64), (3.90, 12.43),
    (3.85, 13.82), (3.80, 16.41), (3.75, 19.14), (3.70, 21.88), (3.65, 24.10),
    (3.60, 25.94), (3.55, 28.16), (3.50, 30.17), (3.45, 31.99), (3.40, 33.87),
    (3.35, 35.25), (3.30, 36.18),
)
DISCHARGE_CURVE_SHUNT_OHMS = 0.01   # the curve's energies assume this scale
RUNTIME_END_V = 3.40                # = autoshutdown default threshold
RUNTIME_SETTLE_S = 600              # skip the first 10 min on battery (sag settling)
RUNTIME_POWER_RANGE_W = (3.5, 9.0)  # outside the observed load: no estimate
RUNTIME_EMA_ALPHA = 0.2             # ~2.5 min smoothing at 30 s ticks
RUNTIME_V_UNCERTAINTY = 0.02        # +-20 mV reading noise / load sag
RUNTIME_LOW_FACTOR = 0.85           # temperature, ageing, one-cycle basis
RUNTIME_HIGH_FACTOR = 1.10


def _swap16(word: int) -> int:
    """SMBus word reads are little-endian; the INA219 sends MSB first."""
    return ((word & 0xFF) << 8) | ((word >> 8) & 0xFF)


def _signed16(value: int) -> int:
    return value - 0x10000 if value & 0x8000 else value


def read_registers(bus, address: int = INA219_ADDRESS) -> dict:
    """Three plain register reads, nothing else. Raises OSError on no
    ACK / bus error - read_raw() turns that into a published state."""
    return {
        "config": _swap16(bus.read_word_data(address, REG_CONFIG)),
        "shunt": _swap16(bus.read_word_data(address, REG_SHUNT_VOLTAGE)),
        "bus": _swap16(bus.read_word_data(address, REG_BUS_VOLTAGE)),
    }


def read_raw(bus_number: int = I2C_BUS, address: int = INA219_ADDRESS, smbus_module=None) -> dict:
    """{"result": "ok"|"no_smbus"|"no_ack", "registers": dict|None,
    "error": str|None}. Never raises."""
    if smbus_module is None:
        try:
            import smbus2 as smbus_module
        except ImportError:
            return {"result": "no_smbus", "registers": None, "error": "smbus2 not installed"}
    try:
        bus = smbus_module.SMBus(bus_number)
    except (OSError, IOError) as e:
        return {"result": "no_ack", "registers": None, "error": f"bus open failed: {e}"}
    try:
        return {"result": "ok", "registers": read_registers(bus, address), "error": None}
    except (OSError, IOError) as e:
        return {"result": "no_ack", "registers": None, "error": str(e)}
    finally:
        try:
            bus.close()
        except Exception:
            pass


def shunt_full_scale_mv(config: int) -> float:
    """PGA setting (config bits 12:11) -> shunt ADC full scale."""
    return (40.0, 80.0, 160.0, 320.0)[(config >> 11) & 0x3]


def interpret_registers(regs: dict, shunt_ohms: float = None) -> dict:
    """Pure. Registers -> measurements plus validity. `voltage_valid`
    and `current_valid` are separate: a saturated shunt ADC invalidates
    current while the battery voltage stays trustworthy."""
    config = regs["config"]
    shunt_mv = _signed16(regs["shunt"]) * SHUNT_LSB_MV
    battery_v = (regs["bus"] >> 3) * BUS_LSB_V
    math_overflow = bool(regs["bus"] & 0x1)

    problems = []
    if config in (0x0000, 0xFFFF):
        problems.append("config_implausible")
    voltage_valid = VALID_VOLTAGE_RANGE_V[0] <= battery_v <= VALID_VOLTAGE_RANGE_V[1] and not problems
    if not voltage_valid and not problems:
        problems.append("voltage_out_of_range")

    full_scale = shunt_full_scale_mv(config)
    saturated = abs(shunt_mv) >= full_scale * 0.995
    if saturated:
        problems.append("shunt_saturated")
    current_valid = voltage_valid and not saturated

    # Positive = into the battery (charging). Raw positive shunt
    # voltage is discharge, per the vendor demo (SIGN_CONVENTION_VERIFIED).
    current_a = -(shunt_mv / 1000.0) / (shunt_ohms or SHUNT_OHMS) if current_valid else None
    return {
        "battery_voltage_v": round(battery_v, 3) if voltage_valid else None,
        "shunt_mv": round(shunt_mv, 2),
        "battery_current_a": round(current_a, 3) if current_a is not None else None,
        "battery_power_w": round(abs(current_a) * battery_v, 2) if current_a is not None else None,
        "voltage_valid": voltage_valid,
        "current_valid": current_valid,
        "shunt_full_scale_mv": full_scale,
        "math_overflow_flag": math_overflow,
        "problems": problems,
    }


def estimate_percent(voltage_v) -> int:
    """Linear interpolation over OCV_CURVE. An estimate, never a gauge."""
    if voltage_v is None:
        return None
    if voltage_v <= OCV_CURVE[0][0]:
        return 0
    for (v0, p0), (v1, p1) in zip(OCV_CURVE, OCV_CURVE[1:]):
        if voltage_v <= v1:
            return int(round(p0 + (p1 - p0) * (voltage_v - v0) / (v1 - v0)))
    return 100


def classify_flow_mv(shunt_mv) -> str:
    """"charging" / "discharging" / "idle" / "unknown" from the raw shunt
    voltage (calibration-independent)."""
    if shunt_mv is None:
        return "unknown"
    if shunt_mv <= -CHARGING_THRESHOLD_MV:
        return "charging"
    if shunt_mv >= DISCHARGING_THRESHOLD_MV:
        return "discharging"
    return "idle"


def classify_flow(current_a, shunt_ohms: float = None) -> str:
    """Same classification from a current derived at `shunt_ohms`."""
    if current_a is None:
        return "unknown"
    return classify_flow_mv(-current_a * (shunt_ohms or SHUNT_OHMS) * 1000.0)


def load_calibration(path: str = CALIBRATION_FILE) -> dict:
    """Active shunt calibration. Missing file = provisional 0.01 ohm.
    `shunt_ohms=<value>` inside SHUNT_OHMS_BOUNDS overrides it; anything
    else keeps the default and reports an error (never a wild value)."""
    cal = {"shunt_ohms": SHUNT_OHMS_PROVISIONAL, "source": "provisional default", "error": None}
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return cal
    except Exception as e:
        cal["error"] = f"unreadable ({type(e).__name__}) - default used"
        return cal
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith("shunt_ohms") and "=" in line:
            try:
                v = float(line.split("=", 1)[1])
            except ValueError:
                v = -1
            if SHUNT_OHMS_BOUNDS[0] <= v <= SHUNT_OHMS_BOUNDS[1]:
                cal.update(shunt_ohms=v, source="configured in " + path)
            else:
                cal["error"] = "shunt_ohms out of bounds - default used"
    return cal


def calibration_block(cal: dict) -> dict:
    r = cal["shunt_ohms"]
    provisional = abs(r - SHUNT_OHMS_PROVISIONAL) < 1e-9 and not SHUNT_SCALE_VERIFIED
    if provisional:
        basis = "provisional: energy balance of the 2026-12-05 full discharge (not independently measured)"
    elif abs(r - SHUNT_OHMS_SCHEMATIC) < 1e-9:
        basis = "schematic value (contradicted by the 2026-12-05 discharge energy)"
    else:
        basis = "operator-configured value"
    return {"shunt_ohms": r, "shunt_scale_verified": SHUNT_SCALE_VERIFIED,
            "sign_convention_verified": SIGN_CONVENTION_VERIFIED,
            "provisional": provisional, "basis": basis, "source": cal.get("source"),
            "error": cal.get("error")}


def discharge_energy_used(voltage_v: float) -> float:
    """Wh used from full at this LOADED voltage, per DISCHARGE_CURVE_WH."""
    c = DISCHARGE_CURVE_WH
    if voltage_v >= c[0][0]:
        return c[0][1]
    for (v0, e0), (v1, e1) in zip(c, c[1:]):
        if voltage_v >= v1:
            return e0 + (e1 - e0) * (v0 - voltage_v) / (v0 - v1)
    return c[-1][1]


def usable_percent(voltage_v, end_v: float = RUNTIME_END_V):
    """Loaded voltage -> % of the usable charge left above end_v
    (0 % = the automatic shutdown point)."""
    if voltage_v is None:
        return None
    total = discharge_energy_used(end_v)
    left = total - discharge_energy_used(voltage_v)
    return int(round(max(0.0, min(100.0, 100.0 * left / total))))


def _half_floor(x):
    return int(x * 2) / 2.0


def _half_ceil(x):
    import math
    return math.ceil(x * 2) / 2.0


def runtime_range(voltage_v: float, power_w: float, end_v: float = RUNTIME_END_V):
    """(low, high, central) hours to end_v at power_w, or None. The range
    widens where the curve is flat (voltage says little about energy)."""
    if voltage_v is None or power_w is None or power_w <= 0 or voltage_v <= end_v:
        return None
    end_e = discharge_energy_used(end_v)
    e_hi = end_e - discharge_energy_used(voltage_v + RUNTIME_V_UNCERTAINTY)
    e_lo = end_e - discharge_energy_used(voltage_v - RUNTIME_V_UNCERTAINTY)
    e_mid = end_e - discharge_energy_used(voltage_v)
    lo = max(0.0, e_lo * RUNTIME_LOW_FACTOR / power_w)
    hi = max(0.0, e_hi * RUNTIME_HIGH_FACTOR / power_w)
    lo_r, hi_r = _half_floor(lo), _half_ceil(hi)
    if hi_r <= lo_r:
        hi_r = lo_r + 0.5
    return lo_r, hi_r, round(e_mid / power_w, 1)


def infer_power_source(flow: str) -> str:
    """The D exposes no documented external-power signal, so this is
    inferred from current direction: the Pi + ALFA load can't be
    carried by a battery at near-zero current, so "idle" means the
    load is externally supplied (pack full / charge terminated)."""
    if flow == "discharging":
        return "battery"
    if flow in ("charging", "idle"):
        return "external"
    return "unknown"


def voltage_level(voltage_v, current_level: str) -> str:
    """Target alert level for this reading, with hysteresis relative to
    the level already in force (so a reading hovering on a threshold
    can't flap)."""
    if voltage_v is None:
        return current_level
    if voltage_v <= CRITICAL_VOLTAGE_V:
        return "critical"
    if current_level == "critical" and voltage_v < CRITICAL_VOLTAGE_V + ALERT_HYSTERESIS_V:
        return "critical"
    if voltage_v <= LOW_VOLTAGE_V:
        return "low"
    if current_level in ("low", "critical") and voltage_v < LOW_VOLTAGE_V + ALERT_HYSTERESIS_V:
        return "low"
    return "normal"


def _fresh_state() -> dict:
    return {
        "monitor": None,
        "level": "normal", "low_count": 0, "critical_count": 0,
        "source": None, "source_pending": None, "source_count": 0,
    }


def step_alerts(state: dict, voltage_v, source: str) -> tuple:
    """Pure debounce step -> (new_state, events). Escalation needs
    ALERT_DEBOUNCE_POLLS consecutive readings; de-escalation is
    immediate once hysteresis clears, or when external power is
    confirmed (a charging pack at low voltage is recovering, not an
    emergency)."""
    s = dict(state)
    events = []
    current = s.get("level", "normal")
    if source == "external":
        target = "normal"
    else:
        target = voltage_level(voltage_v, current)

    # One consecutive-poll counter PER LEVEL, not one shared "pending"
    # counter: a reading oscillating across the critical threshold
    # (target low, critical, low, ...) is still continuously at least
    # "low" and must escalate to low - a shared counter would reset on
    # every flip and never alert at all.
    rank = LEVELS.index(target)
    s["low_count"] = s.get("low_count", 0) + 1 if rank >= 1 else 0
    s["critical_count"] = s.get("critical_count", 0) + 1 if rank >= 2 else 0

    if rank <= LEVELS.index(current):
        s["level"] = target
    elif s["critical_count"] >= ALERT_DEBOUNCE_POLLS:
        s["level"] = "critical"
    elif s["low_count"] >= ALERT_DEBOUNCE_POLLS and current == "normal":
        s["level"] = "low"
    if LEVELS.index(s["level"]) > LEVELS.index(current):
        events.append(f"battery_{s['level']}")
    return s, events


def step_source(state: dict, source: str) -> tuple:
    """Pure debounce for power-source transitions -> (new_state,
    events). "unknown" never produces an event and never resets the
    last confirmed source. The very first confirmed source after
    startup is adopted silently - it's not a transition."""
    s = dict(state)
    events = []
    if source == "unknown":
        return s, events
    if s.get("source") is None:
        s["source"], s["source_pending"], s["source_count"] = source, None, 0
        return s, events
    if source == s["source"]:
        s["source_pending"], s["source_count"] = None, 0
        return s, events
    if s.get("source_pending") == source:
        s["source_count"] = s.get("source_count", 0) + 1
    else:
        s["source_pending"], s["source_count"] = source, 1
    if s["source_count"] >= SOURCE_DEBOUNCE_POLLS:
        events.append("on_battery" if source == "battery" else "external_power_restored")
        s["source"], s["source_pending"], s["source_count"] = source, None, 0
    return s, events


def build_status(raw: dict, state: dict, now: float, calibration: dict = None) -> tuple:
    """Pure: one raw read + previous tmpfs state -> (published "ups"
    block, new state, events). The block's shape is the contract every
    consumer (OLED, sampler, PHP) reads - keep it backward compatible."""
    state = state if isinstance(state, dict) else _fresh_state()
    events = []
    cal = calibration or {"shunt_ohms": SHUNT_OHMS, "source": "module default", "error": None}

    if raw.get("result") == "no_smbus":
        monitor = "UNKNOWN"
    elif raw.get("result") != "ok":
        monitor = "UNAVAILABLE"
    else:
        monitor = None  # decided below from the data itself

    m = interpret_registers(raw["registers"], cal["shunt_ohms"]) if raw.get("result") == "ok" else None
    if m is not None:
        monitor = "AVAILABLE" if m["voltage_valid"] and m["current_valid"] else "DEGRADED"

    prev_monitor = state.get("monitor")
    if prev_monitor is not None and prev_monitor != monitor:
        if monitor == "AVAILABLE" and prev_monitor in ("UNAVAILABLE", "DEGRADED"):
            events.append("ups_monitor_restored")
        elif prev_monitor == "AVAILABLE" and monitor in ("UNAVAILABLE", "DEGRADED"):
            events.append("ups_monitor_lost")
    state = dict(state, monitor=monitor)

    block = {
        "monitor": monitor,
        "model": "Waveshare UPS HAT (D)",
        "address": f"0x{INA219_ADDRESS:02x}",
        "read_at": int(now),
        "error": raw.get("error"),
        "problems": m["problems"] if m else [],
        "measured": None,
        "derived": None,
        "inferred": None,
        "estimated": None,
        "alert": {"level": state.get("level", "normal"), "basis": "battery voltage, debounced"},
        "calibration": calibration_block(cal),
        "pack": {
            "cells": f"{CELLS_PARALLEL}P 21700 (Samsung 53G)",
            "nominal_wh": round(PACK_NOMINAL_WH, 1),
        },
    }
    if m is None:
        return block, state, events

    block["measured"] = {"battery_voltage_v": m["battery_voltage_v"], "shunt_mv": m["shunt_mv"]}
    if m["current_valid"]:
        block["derived"] = {"battery_current_a": m["battery_current_a"], "battery_power_w": m["battery_power_w"]}

    flow = classify_flow_mv(m["shunt_mv"]) if m["current_valid"] else "unknown"
    source = infer_power_source(flow)
    block["inferred"] = {"flow": flow, "power_source": source}

    state, source_events = step_source(state, source)
    if m["voltage_valid"]:
        state, alert_events = step_alerts(state, m["battery_voltage_v"], source)
    else:
        alert_events = []
    events += source_events + alert_events
    block["alert"]["level"] = state["level"]

    v = m["battery_voltage_v"]
    block["estimated"] = {
        "percent": estimate_percent(v),
        "percent_basis": "resting-voltage curve; reads high while charging",
        "percent_kind": "state_of_charge",
        "runtime_hours": None,
        "runtime_range_hours": None,
        "runtime_basis": None,
    }
    # Runtime/usable charge from the observed discharge (§14). Smoothed
    # battery power and time on battery live in the tmpfs state.
    if flow == "discharging" and v is not None:
        since = state.get("discharging_since") or int(now)
        p = m["battery_power_w"]
        ema = state.get("power_ema")
        ema = p if ema is None else (ema + RUNTIME_EMA_ALPHA * (p - ema) if p is not None else ema)
        state = dict(state, discharging_since=since, power_ema=round(ema, 3) if ema is not None else None)
        block["estimated"].update(
            percent=usable_percent(v),
            percent_basis=f"usable charge above the automatic-shutdown point ({RUNTIME_END_V:.2f} V), "
                          "from one observed discharge; loaded voltage",
            percent_kind="usable_before_shutdown")
        why = None
        if abs(cal["shunt_ohms"] - DISCHARGE_CURVE_SHUNT_OHMS) > 1e-9:
            why = "withheld: the active shunt calibration differs from the one the discharge curve was measured with"
        elif now - since < RUNTIME_SETTLE_S:
            why = "withheld for the first 10 minutes on battery while the voltage settles"
        elif ema is None or not RUNTIME_POWER_RANGE_W[0] <= ema <= RUNTIME_POWER_RANGE_W[1]:
            why = "withheld: present load is outside the range observed in the reference discharge"
        elif v <= RUNTIME_END_V:
            why = "at or below the automatic-shutdown point"
        rr = None if why else runtime_range(v, ema)
        if rr:
            block["estimated"].update(
                runtime_hours=rr[2], runtime_range_hours=[rr[0], rr[1]],
                runtime_basis="range to the automatic-shutdown point from one observed discharge at similar load, "
                              "provisional calibration; colder conditions or more load shorten it")
        else:
            block["estimated"]["runtime_basis"] = why or "withheld"
    else:
        state = dict(state, discharging_since=None, power_ema=None)
    return block, state, events


def load_state(path: str = STATE_FILE) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            loaded = json.load(f)
        return loaded if isinstance(loaded, dict) else _fresh_state()
    except Exception:
        return _fresh_state()


def _atomic_write_json(path: str, data, mode: int = 0o644) -> None:
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def append_power_events(events, now: float, path: str = DEVICE_HISTORY_FILE) -> None:
    """Adds edge-triggered events to device-history.json's own
    "power_events" list, preserving every other key the status helper
    owns. Same missing/corrupt -> start-fresh rule as that helper."""
    if not events:
        return
    data = {}
    try:
        with open(path, encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            data = loaded
    except Exception:
        pass
    existing = data.get("power_events")
    existing = [e for e in existing if isinstance(e, dict)] if isinstance(existing, list) else []
    for e in events:
        # Plain string events, or {"type", "v"} dicts from the autoshutdown
        # module (voltage kept for the record; never anything else).
        if isinstance(e, dict) and isinstance(e.get("type"), str):
            entry = {"t": int(now), "type": e["type"]}
            if isinstance(e.get("v"), (int, float)):
                entry["v"] = round(float(e["v"]), 3)
            for k in ("lows", "of", "span_s"):
                if isinstance(e.get(k), int) and not isinstance(e.get(k), bool):
                    entry[k] = e[k]
            if e.get("basis") in ("sustained", "floor"):
                entry["basis"] = e["basis"]
            existing.append(entry)
        elif isinstance(e, str):
            existing.append({"t": int(now), "type": e})
    data["power_events"] = existing[-POWER_EVENTS_MAX:]
    data.setdefault("history_started_at", int(now))
    data["updated_at"] = int(now)
    _atomic_write_json(path, data)


def autoshutdown_reading(block: dict) -> dict:
    """What the shutdown decision may use from this tick's block: the
    MEASURED voltage only when the monitor produced a valid one, plus the
    inferred flow. No reading -> voltage None (never a guess)."""
    voltage = (block.get("measured") or {}).get("battery_voltage_v")
    valid = block.get("monitor") in ("AVAILABLE", "DEGRADED") and isinstance(voltage, (int, float))
    return {"voltage": float(voltage) if valid else None,
            "flow": (block.get("inferred") or {}).get("flow") or "unknown"}


def poll(now: float = None, state_path: str = STATE_FILE, history_path: str = DEVICE_HISTORY_FILE,
         smbus_module=None, shutdown_module="default", config_path: str = None,
         test_request_path: str = None, uptime_s="default", poweroff_runner=None,
         calibration_path: str = None) -> dict:
    """One status-timer tick: read, publish, persist debounce state,
    record events, then (only if the autoshutdown module decides so)
    request a clean poweroff. Returns the "ups" block. Every injectable
    argument exists for tests; production uses the defaults."""
    now = now if now is not None else time.time()
    block, state, events = build_status(read_raw(smbus_module=smbus_module), load_state(state_path), now,
                                        load_calibration(calibration_path or CALIBRATION_FILE))
    shutdown = autoshutdown if shutdown_module == "default" else shutdown_module
    shutdown_events, do_poweroff = [], False
    if shutdown is None:
        block["autoshutdown"] = {"mode": "unknown", "state": "error", "note": "autoshutdown module not installed"}
    else:
        try:
            cfg = shutdown.load_config(config_path or shutdown.CONFIG_FILE)
            test = shutdown.consume_test_request(test_request_path or shutdown.TEST_REQUEST_FILE, now)
            up = shutdown.read_uptime_s() if uptime_s == "default" else uptime_s
            sd_state, shutdown_events, do_poweroff, sd_status = shutdown.evaluate(
                state.get("shutdown"), cfg, autoshutdown_reading(block), now, up, test)
            state["shutdown"] = sd_state
            block["autoshutdown"] = sd_status
        except Exception as e:
            block["autoshutdown"] = {"mode": "unknown", "state": "error", "note": f"internal: {type(e).__name__}"}
    try:
        _atomic_write_json(state_path, state)
    except Exception:
        pass
    try:
        # Persist BEFORE any poweroff, so the record survives the shutdown.
        append_power_events(events + shutdown_events, now, history_path)
    except Exception:
        pass
    if do_poweroff:
        result = shutdown.request_poweroff(**({"runner": poweroff_runner} if poweroff_runner else {}))
        block["autoshutdown"]["poweroff"] = result
        if result != "requested":
            try:
                append_power_events([{"type": "autoshutdown_poweroff_failed", "v": None}], now, history_path)
            except Exception:
                pass
    block["events_this_poll"] = events + [e["type"] for e in shutdown_events]
    return block


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--status"]:
        # Machine output for piratebox_status_helper.sh. Always valid
        # JSON on stdout, even on unexpected failure.
        try:
            print(json.dumps(poll()))
        except Exception as e:
            print(json.dumps({"monitor": "UNKNOWN", "error": f"internal: {type(e).__name__}"}))
        return 0
    # Default: human-readable, side-effect-free (no state, no events).
    raw = read_raw()
    block, _, _ = build_status(raw, _fresh_state(), time.time(), load_calibration())
    print(f"UPS HAT (D) monitor: {block['monitor']}  (INA219 @ {block['address']} on i2c-{I2C_BUS})")
    if raw["registers"] is None:
        print(f"  no reading: {raw['error']}")
        print("  The INA219 did not answer. On the D it is powered from the HAT's own 3.3V")
        print("  LDO and reaches the Pi only through the pogo pins - see")
        print("  docs/POWER-UPS-DESIGN.md §10 for the physical checks.")
        return 1
    r = raw["registers"]
    print(f"  raw: config=0x{r['config']:04x} shunt=0x{r['shunt']:04x} bus=0x{r['bus']:04x}")
    print(f"  measured: {json.dumps(block['measured'])}")
    print(f"  derived:  {json.dumps(block['derived'])}  (calibration: {json.dumps(block['calibration'])})")
    print(f"  inferred: {json.dumps(block['inferred'])}")
    print(f"  estimated: {json.dumps(block['estimated'])}")
    if block["problems"]:
        print(f"  problems: {', '.join(block['problems'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
#
# Low-battery graceful shutdown for the Waveshare UPS HAT (D) (2026-12-03).
# Design record: docs/POWER-UPS-DESIGN.md §13.
#
# WHAT THIS IS: a clean Linux `systemctl poweroff` before the pack gets
# near the HAT's hardware protection cutoff, so the filesystem and
# microSD card are never cut mid-write. Nothing else.
#
# WHAT THIS IS NOT: a hardware cutoff or auto-restart. The HAT's MCU
# (0x2D) is never touched - no register is written by anything here. After
# this shuts Linux down, the HAT keeps feeding the halted Pi until the
# protection IC trips or someone switches the HAT off. When external power
# returns the Pi does NOT restart by itself: switch the HAT off and on.
# Hardware cutoff and automatic recovery are a separate, later phase
# (§8 item 4).
#
# VOLTAGE ONLY. The decision uses the INA219 bus voltage, which is
# measured directly and does not depend on the unverified shunt scale.
# The (inferred) current direction is used only to STAND DOWN while
# charging, and even then only when the voltage itself agrees (not
# falling). An "idle" (near-zero current) reading never suppresses
# protection: while the shunt scale is unverified, a real battery draw
# could read as idle.
#
# RUNS INSIDE the existing 30 s root status tick (piratebox_ups.py ->
# piratebox_status_helper.sh). No new service, timer or sudoers rule. Its
# state lives in the same tmpfs file as the UPS debounce state, so it
# survives every tick and is cleared by a reboot. Events go to the same
# persistent device-history.json power_events list.
#
# Pure decision function (evaluate) + small I/O helpers; the shutdown
# command is injected, so tests never touch the real system.

import os
import subprocess
import time

CONFIG_FILE = "/etc/piratebox/ups-autoshutdown.conf"
TEST_REQUEST_FILE = "/run/piratebox/ups-autoshutdown-test"

MODES = ("disabled", "dry-run", "enabled")

# --- Thresholds (rationale: docs/POWER-UPS-DESIGN.md §13) ---------------
# 3.40 V UNDER LOAD, measured at the INA219 (which reads slightly LOW
# while discharging - the shunt/holder drop is on the cell side, so the
# error is in the safe direction). At this box's ~3-4 W draw (~1 A from a
# 1S2P 21700 pack, ~0.5 A per cell) that still leaves a few percent of the
# pack - tens of minutes - above any plausible S-8261 over-discharge trip
# (variant unknown, 2.5-3.0 V class), versus ~3 minutes needed to detect
# and shut down. Deliberately ABOVE the 3.30 V critical warning.
DEFAULT_THRESHOLD_V = 3.40
DEFAULT_FLOOR_V = 3.25          # fast path for a steep end-of-discharge knee
THRESHOLD_BOUNDS_V = (3.30, 3.60)
FLOOR_BOUNDS_V = (3.15, 3.35)

WINDOW_SAMPLES = 6              # ~3 min of 30 s ticks
DEFAULT_SUSTAIN_SAMPLES = 5     # ...of which this many must be below threshold
SUSTAIN_BOUNDS = (4, 6)
MIN_WINDOW_SPAN_S = 120         # the window must really cover >= 2 min
PENDING_ENTER_SAMPLES = 2       # consecutive lows before "pending" shows
FLOOR_SAMPLES = 2               # consecutive readings <= floor -> trigger
RECOVERY_MARGIN_V = 0.05        # cancel once 2 consecutive >= threshold + this
MAX_GAP_S = 90                  # a longer telemetry gap restarts detection
MAX_JUMP_V = 0.25               # vs the previous raw reading: implausible
BOOT_GRACE_S = 300              # never trigger in the first 5 min of uptime
RETRY_AFTER_S = 600             # poweroff requested but still running
MAX_ATTEMPTS = 2
TEST_REQUEST_MAX_AGE_S = 120

POWEROFF_CMD = ["systemctl", "--no-block", "poweroff"]


def _clamp_float(value, bounds, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default, True
    if not bounds[0] <= v <= bounds[1]:
        return default, True
    return v, False


def parse_config(text) -> dict:
    """Pure. key=value lines, '#' comments. Unknown keys ignored; any
    out-of-range value falls back to its default and sets config_error -
    never a value outside the documented safe bounds. Missing file
    (text None) = disabled."""
    cfg = {
        "mode": "disabled", "threshold_v": DEFAULT_THRESHOLD_V, "floor_v": DEFAULT_FLOOR_V,
        "sustain_samples": DEFAULT_SUSTAIN_SAMPLES, "config_error": None,
    }
    if text is None:
        return cfg
    errors = []
    raw = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            k, v = line.split("=", 1)
            raw[k.strip()] = v.strip()
    mode = raw.get("mode", "disabled")
    if mode in MODES:
        cfg["mode"] = mode
    else:
        errors.append(f"mode {mode!r} unknown - treated as disabled")
    if "threshold_v" in raw:
        cfg["threshold_v"], bad = _clamp_float(raw["threshold_v"], THRESHOLD_BOUNDS_V, DEFAULT_THRESHOLD_V)
        if bad:
            errors.append("threshold_v out of bounds - default used")
    if "floor_v" in raw:
        cfg["floor_v"], bad = _clamp_float(raw["floor_v"], FLOOR_BOUNDS_V, DEFAULT_FLOOR_V)
        if bad:
            errors.append("floor_v out of bounds - default used")
    if cfg["floor_v"] >= cfg["threshold_v"]:
        cfg["floor_v"] = min(DEFAULT_FLOOR_V, cfg["threshold_v"] - 0.05)
        errors.append("floor_v must be below threshold_v - adjusted")
    if "sustain_samples" in raw:
        try:
            n = int(raw["sustain_samples"])
        except ValueError:
            n = -1
        if SUSTAIN_BOUNDS[0] <= n <= SUSTAIN_BOUNDS[1]:
            cfg["sustain_samples"] = n
        else:
            errors.append("sustain_samples out of bounds - default used")
    cfg["config_error"] = "; ".join(errors) or None
    return cfg


def fresh_state() -> dict:
    return {"phase": "idle", "samples": [], "last_raw_v": None, "last_raw_t": None,
            "pending_since": None, "triggered_at": None, "attempts": 0, "trigger_kind": None}


def _status(cfg, s, state_name, now, uptime_s, note=None) -> dict:
    lows = sum(1 for _, v, _ in s["samples"] if v < cfg["threshold_v"])
    return {
        "mode": cfg["mode"],
        "state": state_name,
        "dry_run": cfg["mode"] == "dry-run",
        "threshold_v": cfg["threshold_v"],
        "floor_v": cfg["floor_v"],
        "sustain": {"needed": cfg["sustain_samples"], "of": WINDOW_SAMPLES, "low_now": lows},
        "pending_since": s.get("pending_since"),
        "triggered_at": s.get("triggered_at"),
        "trigger_kind": s.get("trigger_kind"),
        "boot_grace_remaining_s": max(0, int(BOOT_GRACE_S - uptime_s)) if uptime_s is not None else None,
        "config_error": cfg.get("config_error"),
        "note": note,
    }


def evaluate(state, cfg: dict, reading: dict, now: float, uptime_s, test_requested: bool = False) -> tuple:
    """Pure. One 30 s tick -> (new_state, events, poweroff: bool, status).

    reading: {"voltage": float|None (None = no valid reading),
              "flow": "charging"|"discharging"|"idle"|"unknown"}
    events: list of {"type": str, "v": float|None}
    status["state"]: disabled | no_data | armed | monitoring | pending |
                     triggered   (status["dry_run"] says whether a
                     trigger would really power off)
    """
    s = dict(fresh_state(), **(state if isinstance(state, dict) else {}))
    s["samples"] = [list(x) for x in s.get("samples") or [] if isinstance(x, (list, tuple)) and len(x) == 3]
    events = []
    v = reading.get("voltage")
    flow = reading.get("flow") or "unknown"

    # Operator-requested end-to-end test of the real shutdown path
    # (set_piratebox_ups_autoshutdown.sh test-shutdown). Explicit, one-shot,
    # independent of mode and voltage.
    if test_requested:
        s.update(phase="triggered", triggered_at=int(now), attempts=s["attempts"] + 1, trigger_kind="test")
        events.append({"type": "autoshutdown_test", "v": v})
        return s, events, True, _status(cfg, s, "triggered", now, uptime_s, "operator test shutdown")

    if cfg["mode"] == "disabled":
        return fresh_state(), events, False, _status(cfg, fresh_state(), "disabled", now, uptime_s)

    # Plausibility: a reading far from the previous raw reading is held
    # back once; two consistent readings in a row are accepted.
    if v is not None and s["last_raw_v"] is not None and s["last_raw_t"] is not None \
            and now - s["last_raw_t"] <= MAX_GAP_S and abs(v - s["last_raw_v"]) > MAX_JUMP_V:
        s["last_raw_v"], s["last_raw_t"] = v, now
        v_used = None
        note = "implausible jump - reading held back"
    else:
        if v is not None:
            s["last_raw_v"], s["last_raw_t"] = v, now
        v_used = v
        note = None

    # Telemetry gap: detection restarts - missing data is never evidence.
    if s["samples"] and now - s["samples"][-1][0] > MAX_GAP_S:
        s["samples"] = []
        if s["phase"] == "pending":
            s.update(phase="idle", pending_since=None)
            events.append({"type": "autoshutdown_cancelled", "v": v_used})
            note = "telemetry gap - detection restarted"

    if v_used is None:
        name = "triggered" if s["phase"] == "triggered" else "no_data"
        return s, events, False, _status(cfg, s, name, now, uptime_s, note or "no valid battery reading")

    s["samples"] = (s["samples"] + [[int(now), round(v_used, 3), flow]])[-WINDOW_SAMPLES:]
    smp = s["samples"]
    thr, floor = cfg["threshold_v"], cfg["floor_v"]
    last2 = smp[-2:]
    charging_ok = (len(last2) == 2 and all(x[2] == "charging" for x in last2)
                   and last2[1][1] >= last2[0][1] - 0.005)
    recovered = charging_ok or (len(last2) == 2 and all(x[1] >= thr + RECOVERY_MARGIN_V for x in last2))
    poweroff = False

    if s["phase"] == "triggered":
        kind = s["trigger_kind"]
        keep = {"samples": smp, "last_raw_v": s["last_raw_v"], "last_raw_t": s["last_raw_t"]}
        if kind == "dry-run":
            if cfg["mode"] == "enabled":
                # Enabled after a dry-run trigger: re-decide for real now,
                # from the same window, instead of staying "triggered".
                s.update(phase="pending", triggered_at=None, trigger_kind=None, attempts=0)
            elif recovered:
                s.update(fresh_state(), **keep)
                events.append({"type": "autoshutdown_cancelled", "v": v_used})
        elif kind == "test":
            # A test that didn't power off within RETRY_AFTER_S failed (its
            # failure is logged by poll()); never retried automatically.
            if now - (s["triggered_at"] or now) >= RETRY_AFTER_S:
                s.update(fresh_state(), **keep)
        elif cfg["mode"] == "enabled" and now - (s["triggered_at"] or now) >= RETRY_AFTER_S \
                and s["attempts"] < MAX_ATTEMPTS:
            s["attempts"] += 1
            s["triggered_at"] = int(now)
            events.append({"type": "autoshutdown_retry", "v": v_used})
            poweroff = True
        if s["phase"] == "triggered":
            return s, events, poweroff, _status(cfg, s, "triggered", now, uptime_s, note)

    if s["phase"] == "pending" and recovered:
        s.update(phase="idle", pending_since=None)
        events.append({"type": "autoshutdown_cancelled", "v": v_used})

    trailing_low = 0
    for x in reversed(smp):
        if x[1] < thr:
            trailing_low += 1
        else:
            break
    if s["phase"] == "idle" and not charging_ok and trailing_low >= PENDING_ENTER_SAMPLES:
        s.update(phase="pending", pending_since=int(now))
        events.append({"type": "autoshutdown_pending", "v": v_used})

    if s["phase"] == "pending":
        lows = sum(1 for x in smp if x[1] < thr)
        span = smp[-1][0] - smp[0][0]
        sustained = len(smp) >= WINDOW_SAMPLES and lows >= cfg["sustain_samples"] and span >= MIN_WINDOW_SPAN_S
        floor_hit = len(smp) >= FLOOR_SAMPLES and all(x[1] <= floor for x in smp[-FLOOR_SAMPLES:])
        if (sustained or floor_hit) and not charging_ok:
            if uptime_s is not None and uptime_s < BOOT_GRACE_S:
                return s, events, False, _status(cfg, s, "pending", now, uptime_s, "boot grace - shutdown held")
            kind = "dry-run" if cfg["mode"] == "dry-run" else ("floor" if floor_hit and not sustained else "sustained")
            s.update(phase="triggered", triggered_at=int(now), attempts=s["attempts"] + 1, trigger_kind=kind)
            # The evidence behind the decision, kept with the event so a
            # trigger can be audited afterwards (2026-12-05).
            evidence = {"lows": lows, "of": len(smp), "span_s": int(span),
                        "basis": "sustained" if sustained else "floor"}
            if cfg["mode"] == "enabled":
                events.append(dict({"type": "autoshutdown_triggered", "v": v_used}, **evidence))
                poweroff = True
            else:
                events.append(dict({"type": "autoshutdown_dry_run", "v": v_used}, **evidence))
            return s, events, poweroff, _status(cfg, s, "triggered", now, uptime_s, note)
        return s, events, False, _status(cfg, s, "pending", now, uptime_s, note)

    # Display only: "armed" = protection ready and the last two readings
    # say charging (external power). The stricter charging_ok (voltage not
    # falling) is what actually stands protection down; a few mV of noise
    # while charging must not make this label flap.
    on_external = len(last2) == 2 and all(x[2] == "charging" for x in last2)
    name = "armed" if on_external else "monitoring"
    return s, events, False, _status(cfg, s, name, now, uptime_s, note)


# --- I/O helpers (thin; not used by the pure tests) ----------------------

def load_config(path: str = CONFIG_FILE) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return parse_config(f.read())
    except FileNotFoundError:
        return parse_config(None)
    except Exception as e:
        cfg = parse_config(None)
        cfg["config_error"] = f"config unreadable ({type(e).__name__}) - treated as disabled"
        return cfg


def read_uptime_s():
    try:
        with open("/proc/uptime", encoding="utf-8") as f:
            return float(f.read().split()[0])
    except Exception:
        return None


def consume_test_request(path: str = TEST_REQUEST_FILE, now: float = None) -> bool:
    """True once per fresh request file (deleted first, so a failed or
    repeated tick can never loop). Older than TEST_REQUEST_MAX_AGE_S =
    ignored and removed."""
    now = time.time() if now is None else now
    try:
        age = now - os.path.getmtime(path)
    except OSError:
        return False
    try:
        os.remove(path)
    except OSError:
        return False
    return 0 <= age <= TEST_REQUEST_MAX_AGE_S


def request_poweroff(runner=subprocess.run) -> str:
    """Flush, then ask systemd for a normal poweroff without waiting
    (this runs inside a unit systemd is about to stop)."""
    try:
        os.sync()
    except Exception:
        pass
    try:
        r = runner(POWEROFF_CMD, capture_output=True, text=True, timeout=10)
        return "requested" if r.returncode == 0 else f"failed rc={r.returncode}"
    except Exception as e:
        return f"failed {type(e).__name__}"

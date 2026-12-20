#!/usr/bin/env python3
"""Persistent power journal (2026-12-05, docs/POWER-UPS-DESIGN.md §16).

    piratebox_power_journal.py boot    # ExecStart of piratebox-power-journal.service
    piratebox_power_journal.py stop    # ExecStop  - runs only during an ORDERLY shutdown
    piratebox_power_journal.py show    # print the journal (no root needed)

Why: the system journal is volatile on this box, so after an unexpected
power loss nothing said how the previous boot ended. This writes exactly
two short lines per boot (one at boot, one when systemd stops services
during an orderly shutdown or reboot) to
/var/lib/piratebox-power/journal.jsonl, fsync'd. At the next boot the
pair is checked:

    boot record followed by a stop record for the same boot  -> "orderly"
    boot record with no stop record                          -> "unexpected"
        (power lost, hardware cutoff, kernel crash or reset - which one
         cannot be told apart from software alone)

A requested automatic shutdown is a separate fact: device-history.json
already records `autoshutdown_triggered` when the poweroff is requested.
Only the stop record proves an orderly shutdown actually began, and even
it does not prove the final halt completed - the wording everywhere says
"orderly shutdown recorded", never "shut down successfully".

The verdict is also appended to device-history.json's power_events
(`previous_boot_orderly` / `previous_boot_unexpected`, plus
`autoshutdown_completed_orderly` / `autoshutdown_no_orderly_stop` when an
automatic shutdown had been requested), so the admin page and the
Captain's Log see it without reading this file.
"""
import json
import os
import subprocess
import sys
import time

JOURNAL_DIR = "/var/lib/piratebox-power"
JOURNAL_FILE = JOURNAL_DIR + "/journal.jsonl"
MAX_LINES = 400                  # ~200 boots; trimmed at boot only
STATUS_FILE = "/run/piratebox/status.json"
DEVICE_HISTORY_FILE = "/var/www/html/data/device-history.json"
BOOT_ID_FILE = "/proc/sys/kernel/random/boot_id"


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def boot_id(path=BOOT_ID_FILE):
    return (_read(path) or "unknown").strip()[:36]


def uptime_s(path="/proc/uptime"):
    try:
        return int(float((_read(path) or "0").split()[0]))
    except ValueError:
        return None


def read_journal(path=JOURNAL_FILE) -> list:
    out = []
    for line in (_read(path) or "").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue           # a torn last line after power loss is expected
        if isinstance(rec, dict) and rec.get("type") in ("boot", "stop"):
            out.append(rec)
    return out


def append(rec: dict, path=JOURNAL_FILE) -> None:
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    # A line torn by power loss has no trailing newline: start on a fresh
    # line so this record is not glued onto (and lost with) the torn one.
    lead = ""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            if f.tell() > 0:
                f.seek(-1, os.SEEK_END)
                lead = "" if f.read(1) == b"\n" else "\n"
    except OSError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, (lead + json.dumps(rec, separators=(",", ":")) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)


def trim(path=JOURNAL_FILE, keep=MAX_LINES) -> None:
    lines = (_read(path) or "").splitlines()
    if len(lines) <= keep:
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines[-keep:]) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def classify_previous(records: list, autoshutdown_events: list) -> dict:
    """Pure. records = journal so far (before this boot's record).
    autoshutdown_events = device-history power_events of type
    autoshutdown_triggered (dicts with "t"). Returns the verdict for the
    previous boot, or {"previous": None} when there is none on record."""
    last_boot = next((r for r in reversed(records) if r.get("type") == "boot"), None)
    if last_boot is None:
        return {"previous": None}
    stop = next((r for r in reversed(records) if r.get("type") == "stop" and r.get("boot_id") == last_boot.get("boot_id")), None)
    t0 = last_boot.get("t") or 0
    t_end = (stop or {}).get("t") or 10 ** 12
    auto = [e for e in autoshutdown_events if isinstance(e.get("t"), int) and t0 <= e["t"] <= t_end]
    verdict = {"previous": "orderly" if stop else "unexpected", "previous_boot_id": last_boot.get("boot_id"),
               "previous_boot_at": t0, "autoshutdown_requested": bool(auto)}
    if stop:
        if auto or stop.get("autoshutdown") == "triggered":
            verdict["previous_reason"] = "battery"          # whatever else was asked at the same time
        elif isinstance(stop.get("reason"), str):
            verdict["previous_reason"] = stop["reason"]
        verdict.update(previous_stop_at=stop.get("t"), previous_uptime_s=stop.get("uptime_s"),
                       previous_stop_v=stop.get("v"), previous_target=stop.get("target"))
    return verdict


def history_events_for(verdict: dict) -> list:
    if verdict.get("previous") is None:
        return []
    ev = ["previous_boot_orderly" if verdict["previous"] == "orderly" else "previous_boot_unexpected"]
    if verdict.get("autoshutdown_requested"):
        ev.append("autoshutdown_completed_orderly" if verdict["previous"] == "orderly" else "autoshutdown_no_orderly_stop")
    elif verdict.get("previous_reason") in ("button", "panel", "command"):      # for the admin page
        ev.append(("restart_by_" if verdict.get("previous_target") == "reboot" else "shutdown_by_") + verdict["previous_reason"])
    return ev


def _autoshutdown_events(path=DEVICE_HISTORY_FILE) -> list:
    try:
        data = json.loads(_read(path) or "{}")
    except ValueError:
        return []
    ev = data.get("power_events") if isinstance(data, dict) else None
    return [e for e in ev if isinstance(e, dict) and e.get("type") == "autoshutdown_triggered"] if isinstance(ev, list) else []


def _status_snapshot(path=STATUS_FILE) -> dict:
    try:
        ups = (json.loads(_read(path) or "{}") or {}).get("ups") or {}
    except ValueError:
        return {}
    v = (ups.get("measured") or {}).get("battery_voltage_v")
    return {"v": v if isinstance(v, (int, float)) else None,
            "flow": (ups.get("inferred") or {}).get("flow"),
            "autoshutdown": (ups.get("autoshutdown") or {}).get("state")}


def _shutdown_target() -> str:
    """poweroff / reboot / halt, from systemd's queued jobs; best effort."""
    try:
        out = subprocess.run(["systemctl", "list-jobs", "--no-legend", "--no-pager"],
                             capture_output=True, text=True, timeout=3).stdout
    except Exception:  # noqa: BLE001
        return "unknown"
    for name in ("poweroff", "reboot", "halt", "kexec"):
        if f"{name}.target" in out:
            return name
    return "unknown"


def _reason():
    """battery / button / panel, or command = asked for in another way."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import piratebox_shutdown
        return piratebox_shutdown.reason()
    except Exception:  # noqa: BLE001 - the stop record is worth more than this word
        return None


def cmd_boot(now=None) -> dict:
    now = int(now or time.time())
    records = read_journal()
    verdict = classify_previous(records, _autoshutdown_events())
    append(dict({"t": now, "type": "boot", "boot_id": boot_id()}, **{k: v for k, v in verdict.items() if k != "previous_boot_id"}))
    trim()
    events = history_events_for(verdict)
    if events:
        try:
            sys.path.insert(0, "/usr/local/bin")
            import piratebox_ups
            piratebox_ups.append_power_events(events, now)
        except Exception:  # noqa: BLE001 - the journal itself is already written
            pass
    return verdict


def cmd_stop(now=None) -> dict:
    rec = dict({"t": int(now or time.time()), "type": "stop", "boot_id": boot_id(), "uptime_s": uptime_s(),
                "target": _shutdown_target(), "reason": _reason()}, **_status_snapshot())
    append(rec)
    return rec


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else "show"
    if cmd == "boot":
        print(json.dumps(cmd_boot()))
    elif cmd == "stop":
        print(json.dumps(cmd_stop()))
    elif cmd == "show":
        for r in read_journal():
            print(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r.get("t", 0))), json.dumps(r))
    else:
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

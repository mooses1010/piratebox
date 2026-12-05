#!/usr/bin/env python3
"""
Visitor access point health, layer by layer (2026-12-04).

Called by piratebox_status_helper.sh every poll (root, ~30 s); prints one
JSON object that the helper embeds in /run/piratebox/status.json as
"ap_health". It exists because "hostapd is active" is not "the Wi-Fi
works": on 2026-09-05 the ALFA re-enumerated and hostapd stayed active for
hours with no access point (docs/IMPLEMENTATION-ROADMAP.md, AP health row).

Layers, cheapest first, each answered from the kernel or config, never by
guessing:
  adapter    the ALFA AWUS036ACM (USB 0e8d:7612) is on the USB bus
  interface  /sys/class/net/pb-ap exists and its operstate is "up"
  ap_mode    the kernel reports pb-ap as type AP (iw dev pb-ap info)
  ssid       broadcast SSID / channel match /etc/hostapd/hostapd.conf
  hostapd    systemd says hostapd is active
  dhcp_dns   dnsmasq is active and something listens on UDP 53 and 67
  clients    devices associated right now (count only, never addresses)

What cannot be verified from inside the box: that beacons actually reach
the air and a phone can join. Only an associated client proves that, so
"ok" with zero clients is reported as "configured, not confirmed by a
client", never as confirmed.

No recovery actions here - the existing udev + hostapd BindsTo/Restart
mechanism stays the one recovery path. State changes (ok <-> degraded <->
down) are appended to data/device-history.json "ap_events" (edge-triggered,
bounded, no identifiers), so SD writes happen only when something changes.
"""
import glob
import json
import os
import subprocess
import sys
import time

IFACE = "pb-ap"
USB_ID = ("0e8d", "7612")
HOSTAPD_CONF = "/etc/hostapd/hostapd.conf"
STATE_FILE = "/run/piratebox/ap-health-state"
HISTORY_FILE = "/var/www/html/data/device-history.json"
MAX_EVENTS = 50


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _run(cmd, timeout=3):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return None, ""


def adapter_present(sys_usb="/sys/bus/usb/devices"):
    for d in glob.glob(os.path.join(sys_usb, "*")):
        v, p = _read(os.path.join(d, "idVendor")), _read(os.path.join(d, "idProduct"))
        if v and p and (v.strip(), p.strip()) == USB_ID:
            return True
    return False


def parse_iw_info(text):
    out = {"type": None, "ssid": None, "channel": None}
    for line in (text or "").splitlines():
        s = line.strip()
        if s.startswith("type "):
            out["type"] = s[5:].strip()
        elif s.startswith("ssid "):
            out["ssid"] = s[5:].strip()
        elif s.startswith("channel "):
            try:
                out["channel"] = int(s.split()[1])
            except (IndexError, ValueError):
                pass
    return out


def parse_hostapd_conf(text):
    out = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k in ("interface", "ssid", "channel"):
            out[k] = v.strip()
    if "channel" in out:
        try:
            out["channel"] = int(out["channel"])
        except ValueError:
            out["channel"] = None
    return out


def udp_listening(port, proc_files=("/proc/net/udp", "/proc/net/udp6")):
    want = f":{port:04X}"
    for pf in proc_files:
        text = _read(pf) or ""
        for line in text.splitlines()[1:]:
            parts = line.split()
            if len(parts) > 1 and parts[1].endswith(want):
                return True
    return False


def gather(clients):
    facts = {"adapter": adapter_present(), "iface_exists": os.path.isdir(f"/sys/class/net/{IFACE}")}
    op = _read(f"/sys/class/net/{IFACE}/operstate")
    facts["operstate"] = op.strip() if op else None
    rc, text = _run(["iw", "dev", IFACE, "info"]) if facts["iface_exists"] else (None, "")
    facts["iw"] = parse_iw_info(text) if rc == 0 else None
    facts["expected"] = parse_hostapd_conf(_read(HOSTAPD_CONF))
    facts["hostapd_active"] = _run(["systemctl", "is-active", "--quiet", "hostapd"])[0] == 0
    facts["dnsmasq_active"] = _run(["systemctl", "is-active", "--quiet", "dnsmasq"])[0] == 0
    facts["dns_listening"] = udp_listening(53)
    facts["dhcp_listening"] = udp_listening(67)
    facts["clients"] = clients
    return facts


def classify(f):
    checks = []

    def add(cid, label, ok, detail, severity):
        checks.append({"id": cid, "label": label, "ok": ok, "detail": detail, "severity": severity})

    add("adapter", "ALFA adapter on USB", f["adapter"], "present" if f["adapter"] else "not detected on the USB bus", "down")
    add("interface", "Interface pb-ap", f["iface_exists"], "present" if f["iface_exists"] else "missing", "down")
    if f["iface_exists"]:
        add("link", "Interface up", f["operstate"] == "up", f"operstate {f['operstate'] or 'unknown'}", "degraded")
    iw = f.get("iw")
    if f["iface_exists"]:
        if iw is None:
            add("ap_mode", "Access point mode", None, "kernel did not answer (iw)", "unknown")
        else:
            add("ap_mode", "Access point mode", iw["type"] == "AP", f"kernel reports type {iw['type'] or 'unknown'}", "down")
            exp = f.get("expected") or {}
            if exp.get("ssid") and iw["type"] == "AP":
                ok = iw["ssid"] == exp["ssid"]
                add("ssid", "Network name", ok, f"broadcasting \"{iw['ssid']}\"" + ("" if ok else f", expected \"{exp['ssid']}\""), "degraded")
            if exp.get("channel") and iw["type"] == "AP":
                ok = iw["channel"] == exp["channel"]
                add("channel", "Channel", ok, f"channel {iw['channel']}" + ("" if ok else f", expected {exp['channel']}"), "degraded")
    add("hostapd", "hostapd service", f["hostapd_active"], "active" if f["hostapd_active"] else "not running", "down")
    dd = f["dnsmasq_active"] and f["dns_listening"] and f["dhcp_listening"]
    add("dhcp_dns", "Addresses and captive DNS (dnsmasq)", dd,
        "active, answering DNS and DHCP" if dd else
        "dnsmasq " + ("active" if f["dnsmasq_active"] else "not running") +
        ("" if f["dns_listening"] else ", nothing on DNS port 53") + ("" if f["dhcp_listening"] else ", nothing on DHCP port 67"),
        "degraded")

    failed = [c for c in checks if c["ok"] is False]
    if any(c["severity"] == "down" for c in failed):
        state = "down"
    elif failed:
        state = "degraded"
    elif any(c["ok"] is None for c in checks):
        state = "unknown"
    else:
        state = "ok"
    clients = f.get("clients")
    confirmed = state == "ok" and isinstance(clients, int) and clients > 0
    if state == "ok":
        summary = (f"Working - {clients} device{'s' if clients != 1 else ''} connected" if confirmed
                   else "Configured and up - no device connected, so not confirmed by a client")
    elif state == "down":
        summary = "Visitor Wi-Fi is down: " + "; ".join(c["label"].lower() + " - " + c["detail"] for c in failed if c["severity"] == "down")
    elif state == "degraded":
        summary = "Visitor Wi-Fi has a problem: " + "; ".join(c["label"].lower() + " - " + c["detail"] for c in failed)
    else:
        summary = "Visitor Wi-Fi state could not be fully checked"
    return {"state": state, "summary": summary, "confirmed_by_client": confirmed,
            "clients": clients if isinstance(clients, int) else None, "checks": checks,
            "not_verifiable": "Whether beacons reach the air and a phone can join is only proven by a connected device."}


def record_transition(state, now, state_file=STATE_FILE, history_file=HISTORY_FILE):
    """Edge-triggered: returns the event written, or None. First run seeds only."""
    prev = (_read(state_file) or "").strip() or None
    if prev != state:
        try:
            tmp = state_file + ".tmp"
            with open(tmp, "w") as fh:
                fh.write(state)
            os.replace(tmp, state_file)
        except OSError:
            return None
    if prev is None or prev == state:
        return None
    event = {"t": int(now), "type": f"ap_{state}", "from": prev}
    data = {}
    try:
        with open(history_file, encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            data = loaded
    except Exception:
        pass
    events = data.get("ap_events") if isinstance(data.get("ap_events"), list) else []
    events = [e for e in events if isinstance(e, dict)][-(MAX_EVENTS - 1):] + [event]
    data["ap_events"] = events
    try:
        mode = os.stat(history_file).st_mode & 0o777 if os.path.exists(history_file) else 0o644
        tmp = history_file + ".ap.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.chmod(tmp, mode)
        os.replace(tmp, history_file)
    except OSError:
        return None
    return event


def main(argv):
    clients = None
    if len(argv) >= 3 and argv[1] == "--clients":
        try:
            clients = int(argv[2])
        except ValueError:
            clients = None
    result = classify(gather(clients))
    result["checked_at"] = int(time.time())
    try:
        result["last_change"] = record_transition(result["state"], result["checked_at"])
    except Exception:
        result["last_change"] = None
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

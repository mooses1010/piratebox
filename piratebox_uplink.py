#!/usr/bin/env python3
"""PirateBox Wi-Fi uplink helper (root). docs/WIRELESS-UPLINK-DESIGN.md §3.

NOT INSTALLED by default. Two entry points, both root:
- over SSH: `sudo piratebox_uplink.py <verb>` with JSON on stdin;
- from the admin page: PHP cannot run programs on this box
  (disable_functions includes proc_open), so it drops one small JSON
  request into /run/piratebox-uplink/inbox (tmpfs - RAM, never the SD
  card). piratebox-uplink.path starts `piratebox_uplink.py serve-inbox`,
  which reads and DELETES each request before acting on it and writes the
  answer to /run/piratebox-uplink/out/<id>.json (0640 root:www-data).
No shell is ever used.

    piratebox_uplink.py status            # is the Wi-Fi uplink enabled? connected?
    piratebox_uplink.py scan              # nearby networks (rate-limited)
    piratebox_uplink.py list              # saved PirateBox uplink profiles (never secrets)
    piratebox_uplink.py add     < {"ssid": "...", "psk": "..."|null}
    piratebox_uplink.py up      < {"uuid": "..."}
    piratebox_uplink.py down    < {"uuid": "..."}
    piratebox_uplink.py forget  < {"uuid": "..."}

Rules (each tested in tools/test_uplink_helper.py with a fake nmcli):
- Only the onboard radio (IFACE, wlan0). The visitor AP (pb-ap, ALFA) is
  never named, scanned or touched.
- Nothing works unless the operator has enabled the uplink, i.e. NM
  manages wlan0 (it is listed unmanaged today). "Enabled" is a supervised
  system change, not something this helper can do.
- The passphrase never appears in argv (visible in `ps`), logs, output or
  status: `add` writes NetworkManager's own keyfile (0600 root) directly
  and asks NM to load that file.
- Only profiles this helper created (id prefix PREFIX) can be brought up,
  down or forgotten. At most MAX_PROFILES.
- Open (passwordless) networks are saved with autoconnect off: PirateBox
  never joins an open network by itself.
- Profiles: per-network stable random MAC, no hostname sent to DHCP,
  route metric 600 (Ethernet's 100 wins), stable-privacy IPv6.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid as uuidlib

IFACE = "wlan0"
PREFIX = "pb-uplink-"
MAX_PROFILES = 10
SCAN_MIN_INTERVAL_S = 20
NMCLI = os.environ.get("PIRATEBOX_NMCLI", "/usr/bin/nmcli")
KEYFILE_DIR = os.environ.get("PIRATEBOX_NM_KEYFILE_DIR", "/etc/NetworkManager/system-connections")
RUN_DIR = os.environ.get("PIRATEBOX_UPLINK_RUN_DIR", "/run/piratebox-uplink")
INBOX_MAX_AGE_S = 120
ID_RE = re.compile(r"^[0-9a-f]{16}$")
WEB_GID = None   # resolved lazily: group allowed to read answers (www-data)
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class UplinkError(Exception):
    pass


def nm(args, timeout=30):
    """Run nmcli with an argument LIST (never a shell). Returns stdout."""
    try:
        r = subprocess.run([NMCLI] + args, capture_output=True, text=True, timeout=timeout,
                           env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"})
    except subprocess.TimeoutExpired:
        raise UplinkError("NetworkManager did not answer in time")
    except OSError:
        raise UplinkError("nmcli not available")
    if r.returncode != 0:
        # nmcli's own message, trimmed; it never contains the passphrase
        # because the passphrase is never passed to nmcli.
        raise UplinkError((r.stderr or r.stdout or "nmcli failed").strip().splitlines()[-1][:160])
    return r.stdout


def split_terse(line):
    """nmcli -t output: ':'-separated, with '\\:' and '\\\\' escaped."""
    out, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


# ---------------------------------------------------------------- validation
def valid_ssid(ssid):
    if not isinstance(ssid, str):
        raise UplinkError("SSID missing")
    b = ssid.encode("utf-8")
    if not 1 <= len(b) <= 32:
        raise UplinkError("SSID must be 1-32 bytes")
    if any(ord(c) < 32 or ord(c) == 127 for c in ssid):
        raise UplinkError("SSID contains control characters")
    return ssid


def valid_psk(psk):
    if psk is None:
        return None
    if not isinstance(psk, str):
        raise UplinkError("passphrase must be text")
    if re.fullmatch(r"[0-9A-Fa-f]{64}", psk):
        return psk
    if 8 <= len(psk) <= 63 and all(32 <= ord(c) <= 126 for c in psk):
        return psk
    raise UplinkError("WPA passphrase must be 8-63 printable ASCII characters (or 64 hex digits)")


def valid_uuid(u):
    if not isinstance(u, str) or not UUID_RE.match(u):
        raise UplinkError("invalid profile id")
    return u


def keyfile_escape(v):
    """GKeyFile value escaping for printable ASCII."""
    v = v.replace("\\", "\\\\")
    if v.startswith(" "):
        v = "\\s" + v[1:]
    return v


def keyfile_text(ssid, psk, uid):
    ssid_bytes = ";".join(str(b) for b in ssid.encode("utf-8")) + ";"
    lines = [
        "[connection]",
        "id=%s%s" % (PREFIX, hashlib.sha256(ssid.encode()).hexdigest()[:8]),
        "uuid=%s" % uid,
        "type=wifi",
        "interface-name=%s" % IFACE,
        "autoconnect=%s" % ("true" if psk else "false"),
        "autoconnect-retries=2",
        "",
        "[wifi]",
        "mode=infrastructure",
        "ssid=%s" % ssid_bytes,
        "cloned-mac-address=stable",
        "",
    ]
    if psk:
        lines += ["[wifi-security]", "key-mgmt=wpa-psk", "psk-flags=0", "psk=%s" % keyfile_escape(psk), ""]
    lines += [
        "[ipv4]", "method=auto", "dhcp-send-hostname=false", "route-metric=600", "",
        "[ipv6]", "method=auto", "dhcp-send-hostname=false", "route-metric=600", "addr-gen-mode=stable-privacy", "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- state
def device_state():
    for line in nm(["-t", "-f", "DEVICE,STATE,CONNECTION", "device", "status"]).splitlines():
        f = split_terse(line)
        if f and f[0] == IFACE:
            return {"state": f[1] if len(f) > 1 else "unknown", "connection": f[2] if len(f) > 2 else ""}
    return {"state": "absent", "connection": ""}


def require_enabled():
    st = device_state()
    if st["state"] in ("absent", "unmanaged"):
        raise UplinkError("Wi-Fi uplink is not enabled (%s is %s); enabling it is a supervised system change"
                          % (IFACE, st["state"]))
    return st


def own_profiles():
    out = []
    for line in nm(["-t", "-f", "NAME,UUID,TYPE,AUTOCONNECT,TIMESTAMP", "connection", "show"]).splitlines():
        f = split_terse(line)
        if len(f) >= 5 and f[0].startswith(PREFIX) and f[2] in ("802-11-wireless", "wifi") and UUID_RE.match(f[1]):
            out.append({"uuid": f[1], "name": f[0], "autoconnect": f[3] == "yes",
                        "last_used": int(f[4]) if f[4].isdigit() and int(f[4]) > 0 else None})
    for p in out:
        ssid = split_terse(nm(["-t", "-g", "802-11-wireless.ssid", "connection", "show", "uuid", p["uuid"]]).rstrip("\n"))[0]
        p["ssid"] = ssid[:64]
    return out


def require_own(u):
    u = valid_uuid(u)
    if not any(p["uuid"] == u for p in own_profiles()):
        raise UplinkError("not a PirateBox uplink profile")
    return u


# ---------------------------------------------------------------- verbs
def cmd_status(_):
    st = device_state()
    enabled = st["state"] not in ("absent", "unmanaged")
    return {"interface": IFACE, "enabled": enabled, "device_state": st["state"],
            "connected": st["state"] == "connected",
            "profile": st["connection"] if st["connection"].startswith(PREFIX) else (None if not st["connection"] else "other")}


def cmd_scan(_):
    require_enabled()
    os.makedirs(RUN_DIR, mode=0o700, exist_ok=True)
    stamp = os.path.join(RUN_DIR, "last-scan")
    try:
        age = time.time() - os.stat(stamp).st_mtime
    except OSError:
        age = None
    rescan = "no" if (age is not None and age < SCAN_MIN_INTERVAL_S) else "yes"
    if rescan == "yes":
        with open(stamp, "w"):
            pass
    nets = {}
    for line in nm(["-t", "-f", "SSID,SIGNAL,CHAN,FREQ,SECURITY", "device", "wifi", "list",
                    "--rescan", rescan, "ifname", IFACE], timeout=45).splitlines():
        f = split_terse(line)
        if len(f) < 5 or not f[0]:
            continue   # hidden networks are not offered
        sig = int(f[1]) if f[1].isdigit() else 0
        freq = f[3].split()[0] if f[3] else ""
        band = "5 GHz" if freq.isdigit() and int(freq) >= 4900 else ("2.4 GHz" if freq.isdigit() else "")
        sec = f[4].strip() or "open"
        cur = nets.get(f[0])
        if cur is None or sig > cur["signal"]:
            nets[f[0]] = {"ssid": f[0][:64], "signal": sig, "channel": f[2][:4], "band": band,
                          "security": sec[:40], "open": sec in ("", "--", "open")}
    return {"networks": sorted(nets.values(), key=lambda n: -n["signal"])[:40], "rescanned": rescan == "yes"}


def cmd_list(_):
    return {"profiles": own_profiles()}


def cmd_add(req):
    require_enabled()
    ssid = valid_ssid(req.get("ssid"))
    psk = valid_psk(req.get("psk"))
    profiles = own_profiles()
    if any(p.get("ssid") == ssid for p in profiles):
        raise UplinkError("a profile for this network already exists - forget it first to change the passphrase")
    if len(profiles) >= MAX_PROFILES:
        raise UplinkError("at most %d saved networks" % MAX_PROFILES)
    uid = str(uuidlib.uuid4())
    path = os.path.join(KEYFILE_DIR, "%s%s.nmconnection" % (PREFIX, uid))
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, keyfile_text(ssid, psk, uid).encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    try:
        nm(["connection", "load", path])
    except UplinkError:
        os.unlink(path)
        raise
    return {"saved": True, "uuid": uid, "autoconnect": bool(psk)}


def cmd_up(req):
    require_enabled()
    u = require_own(req.get("uuid"))
    nm(["connection", "up", "uuid", u, "ifname", IFACE], timeout=60)
    return {"up": True}


def cmd_down(req):
    u = require_own(req.get("uuid"))
    nm(["connection", "down", "uuid", u])
    return {"down": True}


def cmd_forget(req):
    u = require_own(req.get("uuid"))
    nm(["connection", "delete", "uuid", u])
    return {"forgotten": True}


def _web_gid():
    global WEB_GID
    if WEB_GID is None:
        try:
            import grp
            WEB_GID = grp.getgrnam(os.environ.get("PIRATEBOX_UPLINK_WEB_GROUP", "www-data")).gr_gid
        except (KeyError, ImportError):
            WEB_GID = -1
    return WEB_GID


def serve_inbox(now=None):
    """Process every pending web request once. Returns the number handled."""
    now = now or time.time()
    inbox, outdir = os.path.join(RUN_DIR, "inbox"), os.path.join(RUN_DIR, "out")
    os.makedirs(outdir, exist_ok=True)
    handled = 0
    try:
        names = sorted(os.listdir(inbox))
    except OSError:
        return 0
    for name in names:
        rid = name[:-5] if name.endswith(".json") else ""
        path = os.path.join(inbox, name)
        try:
            if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > 4096:
                raise ValueError
            with open(path, encoding="utf-8") as f:
                raw = f.read(4096)
        except (OSError, ValueError):
            raw = None
        finally:
            try:
                os.unlink(path)        # the request (maybe a passphrase) leaves the inbox first
            except OSError:
                pass
        if not ID_RE.match(rid) or raw is None:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            msg = None
        if not isinstance(msg, dict) or msg.get("verb") not in VERBS or msg.get("verb") == "serve-inbox":
            out = {"ok": False, "error": "malformed request"}
        elif not isinstance(msg.get("at"), (int, float)) or not (now - INBOX_MAX_AGE_S <= msg["at"] <= now + 30):
            out = {"ok": False, "error": "request expired - try again"}
        else:
            req = msg.get("req") if isinstance(msg.get("req"), dict) else {}
            try:
                out = VERBS[msg["verb"]](req)
                out["ok"] = True
            except UplinkError as e:
                out = {"ok": False, "error": str(e)}
            _log(msg["verb"], req)
        out["id"], out["done_at"] = rid, int(now)
        tmp = os.path.join(outdir, "." + rid + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f)
        os.chmod(tmp, 0o640)
        if _web_gid() >= 0 and os.geteuid() == 0:
            os.chown(tmp, 0, _web_gid())
        os.replace(tmp, os.path.join(outdir, rid + ".json"))
        handled += 1
    for name in os.listdir(outdir):   # answers are collected within seconds; drop old ones
        p = os.path.join(outdir, name)
        try:
            if now - os.stat(p).st_mtime > 600:
                os.unlink(p)
        except OSError:
            pass
    return handled


def _log(verb, req):
    """Only the verb and, for add, an SSID hash - never the name or secret."""
    try:
        ssid = req.get("ssid") if isinstance(req, dict) else None
        tag = (" ssid#" + hashlib.sha256(ssid.encode()).hexdigest()[:8]) if verb == "add" and isinstance(ssid, str) else ""
        subprocess.run(["logger", "-t", "piratebox-uplink", verb + tag], timeout=3, env={"PATH": "/usr/bin:/bin"})
    except Exception:  # noqa: BLE001
        pass


VERBS = {"status": cmd_status, "scan": cmd_scan, "list": cmd_list, "add": cmd_add,
         "up": cmd_up, "down": cmd_down, "forget": cmd_forget}
STDIN_VERBS = ("add", "up", "down", "forget")


def main(argv=None, stdin=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["serve-inbox"]:
        print(json.dumps({"ok": True, "handled": serve_inbox()}))
        return 0
    if len(argv) != 1 or argv[0] not in VERBS:
        print(json.dumps({"ok": False, "error": "usage: " + "|".join(VERBS)}))
        return 2
    verb = argv[0]
    req = {}
    if verb in STDIN_VERBS:
        raw = (stdin or sys.stdin).read(4096)
        try:
            req = json.loads(raw)
        except ValueError:
            req = None
        if not isinstance(req, dict):
            print(json.dumps({"ok": False, "error": "expected a JSON object on stdin"}))
            return 2
    try:
        out = VERBS[verb](req)
    except UplinkError as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 1
    out["ok"] = True
    print(json.dumps(out))
    _log(verb, req)
    return 0


if __name__ == "__main__":
    sys.exit(main())

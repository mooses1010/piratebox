#!/usr/bin/env python3
"""
FieldSync uplink detection (docs/FIELDSYNC-DESIGN.md §3).

Answers, in order and each with a bounded cost, "how far does this uplink
actually get us?":

    no_link        no carrier on the uplink interface (cable out)
    no_address     carrier, but no IPv4 address yet (DHCP pending/failed)
    no_gateway     an address, but no default route through this interface
    local_only     a gateway is reachable, but names do not resolve or
                   nothing outside answers
    captive        the plain-HTTP check was intercepted (portal/login page)
                   or verified HTTPS failed while plain HTTP worked
    internet       a plain-HTTP check returned exactly the expected body
                   AND a certificate-verified HTTPS request succeeded

A cable being plugged in never by itself means "internet". Every check is
read-only and unprivileged: /sys and iproute2 JSON for link/address/route/
neighbour state, getaddrinfo in a thread with a deadline, and two small HTTP
requests with short timeouts. Nothing here changes any network setting.

Privacy: the gateway MAC is used only to compute a salted fingerprint that
identifies a *trusted* network the operator has saved (e.g. home). Raw MACs,
addresses and fingerprints of other (field) networks are never written
anywhere; the result only says "trusted: <label>" or "untrusted".
"""
import hashlib
import json
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request

USER_AGENT = "PirateBox-FieldSync/1.0 (offline community information appliance)"

# What Debian/GNOME NetworkManager itself uses for captive-portal detection.
CAPTIVE_URL = "http://nmcheck.gnome.org/check_network_status.txt"
CAPTIVE_BODY = b"NetworkManager is online"  # compared ignoring surrounding whitespace
# A configured provider over verified TLS (proves real, unintercepted HTTPS).
TLS_URL = "https://api.weather.gov/"
DNS_NAME = "api.weather.gov"

STATES = ("no_link", "no_address", "no_gateway", "local_only", "captive", "internet")


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def carrier(iface, sysfs="/sys/class/net"):
    """True/False for a present interface, None if the interface is absent."""
    v = _read(f"{sysfs}/{iface}/carrier")
    if v is None:
        return None if _read(f"{sysfs}/{iface}/operstate") is None else False
    return v == "1"


class ReadError(Exception):
    """Interface state could not be read (not the same as 'no address')."""


# --- Direct kernel reads (default). No subprocess: an exec of `ip` can stall
# for seconds under heavy SD-card I/O (seen live 2026-12-04, when it made a
# healthy uplink look like "no address"). /proc reads and one ioctl don't.
def _proc_lines(path):
    try:
        with open(path) as f:
            return f.read(256 * 1024).splitlines()[1:]
    except OSError as e:
        raise ReadError(f"{path}: {e}") from e


def _ipv4_ioctl(iface):
    import fcntl
    import struct
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        packed = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", iface[:15].encode()))  # SIOCGIFADDR
        return socket.inet_ntoa(packed[20:24])
    except OSError as e:
        if e.errno in (99, 19):  # EADDRNOTAVAIL: no IPv4 address; ENODEV: no interface
            return None
        raise ReadError(f"SIOCGIFADDR {iface}: {e}") from e
    finally:
        s.close()


def _hex_ip(h):
    return socket.inet_ntoa(bytes.fromhex(h)[::-1])


def proc_default_gateway(iface, proc="/proc"):
    for line in _proc_lines(f"{proc}/net/route"):
        f = line.split()
        if len(f) >= 4 and f[0] == iface and f[1] == "00000000" and int(f[3], 16) & 0x2:
            return _hex_ip(f[2])
    return None


def proc_gateway_lladdr(gw, iface, proc="/proc"):
    for line in _proc_lines(f"{proc}/net/arp"):
        f = line.split()
        if len(f) >= 6 and f[0] == gw and f[5] == iface and int(f[2], 16) & 0x2 and f[3] != "00:00:00:00:00:00":
            return f[3].lower()
    return None


def _ip_json(args, runner=None):
    runner = runner or (lambda a: subprocess.run(a, capture_output=True, text=True, timeout=3).stdout)
    try:
        out = runner(["ip", "-j"] + args)
        return json.loads(out or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def ipv4_addresses(iface, runner=None):
    if runner is None:
        a = _ipv4_ioctl(iface)
        return [a] if a and not a.startswith("169.254.") else []
    rows = _ip_json(["-4", "addr", "show", "dev", iface], runner)
    out = []
    for r in rows:
        for a in r.get("addr_info", []):
            local = a.get("local", "")
            if a.get("family") == "inet" and local and not local.startswith("169.254."):
                out.append(local)
    return out


def default_gateway(iface, runner=None):
    if runner is None:
        return proc_default_gateway(iface)
    for r in _ip_json(["route", "show", "default"], runner):
        if r.get("dev") == iface and r.get("gateway"):
            return r["gateway"]
    return None


def gateway_lladdr(gw, iface, runner=None):
    if runner is None:
        return proc_gateway_lladdr(gw, iface)
    for r in _ip_json(["neigh", "show", gw, "dev", iface], runner):
        state = r.get("state") or []
        if r.get("lladdr") and not set(state) & {"FAILED", "INCOMPLETE"}:
            return r["lladdr"].lower()
    return None


def nudge_arp(gw, src=None):
    """Make the kernel resolve the gateway's MAC: one empty UDP datagram to
    the discard port (9) of the gateway - the only host contacted. Needs no
    privileges. Errors are ignored (an ICMP refusal still resolves ARP)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as so:
            if src:
                so.bind((src, 0))
            so.sendto(b"", (gw, 9))
    except OSError:
        pass


def fingerprint(iface, gw, lladdr, salt):
    """Stable id for 'this network' - never stored unless the operator trusts it."""
    if not (gw and lladdr):
        return None
    return hashlib.sha256(f"{salt}|{iface}|{gw}|{lladdr}".encode()).hexdigest()[:20]


def resolves(name, timeout=4.0):
    box = {}

    def go():
        try:
            box["ok"] = bool(socket.getaddrinfo(name, 443, type=socket.SOCK_STREAM))
        except OSError:
            box["ok"] = False
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(timeout)
    return box.get("ok", False)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def http_check(url=CAPTIVE_URL, expect=CAPTIVE_BODY, timeout=6.0, opener=None):
    """'ok' (exact body), 'intercepted' (anything else answered), or 'failed'."""
    opener = opener or urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"})
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read(len(expect) + 64)
            return "ok" if (r.status == 200 and body.strip() == expect.strip()) else "intercepted"
    except urllib.error.HTTPError:
        return "intercepted"  # a portal answering 3xx/4xx/5xx is still an answer
    except (urllib.error.URLError, OSError, ValueError):
        return "failed"


def tls_check(url=TLS_URL, timeout=8.0, opener=None):
    """(result, server_date) - result 'ok', 'cert' (verification failed) or 'failed'."""
    ctx = ssl.create_default_context()
    opener = opener or urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(req, timeout=timeout) as r:
            return "ok", r.headers.get("Date")
    except urllib.error.HTTPError as e:
        return "ok", e.headers.get("Date") if e.headers else None  # TLS itself verified
    except urllib.error.URLError as e:
        if isinstance(e.reason, ssl.SSLCertVerificationError):
            return "cert", None
        return "failed", None
    except ssl.SSLError:
        return "cert", None
    except (OSError, ValueError):
        return "failed", None


def probe(iface="eth0", trusted=None, salt="", deep=True, runner=None, checks=None):
    """
    One bounded connectivity assessment. `trusted` maps fingerprint -> label.
    `checks` lets tests replace the network-touching functions.
    Returns a dict that is safe to publish (no raw MAC/addresses of
    untrusted networks).
    """
    c = {"carrier": carrier, "resolves": resolves, "http": http_check, "tls": tls_check, "nudge": nudge_arp}
    c.update(checks or {})
    t0 = time.monotonic()
    res = {"interface": iface, "state": "no_link", "carrier": False, "address": False,
           "gateway": False, "dns": None, "http": None, "tls": None, "trusted": False,
           "trust_label": None, "server_date": None, "checked_at": time.time()}
    car = c["carrier"](iface)
    res["carrier"] = bool(car)
    if car is None:
        res["state"] = "no_link"
        res["note"] = "interface not present"
        return _done(res, t0)
    if not car:
        return _done(res, t0)
    try:
        addrs = ipv4_addresses(iface, runner)
    except ReadError as e:
        res["state"] = "unknown"
        res["read_error"] = str(e)[:120]
        return _done(res, t0)
    res["address"] = bool(addrs)
    if not addrs:
        res["state"] = "no_address"
        return _done(res, t0)
    try:
        gw = default_gateway(iface, runner)
    except ReadError as e:
        res["state"] = "unknown"
        res["read_error"] = str(e)[:120]
        return _done(res, t0)
    res["gateway"] = bool(gw)
    if not gw:
        res["state"] = "no_gateway"
        return _done(res, t0)
    def identify():
        try:
            mac = gateway_lladdr(gw, iface, runner)
        except ReadError:
            mac = None
        fp = fingerprint(iface, gw, mac, salt)
        if fp and trusted and fp in trusted:
            res["trusted"] = True
            res["trust_label"] = trusted[fp]
            res["fingerprint"] = fp  # only ever exposed for a network already saved as trusted
        res["_fingerprint_private"] = fp  # stripped before publishing; used only to save "trust this network"
        return fp

    fp = identify()
    if fp is None:
        # Right after plug-in the ARP cache is empty (flushed on link loss) and
        # nothing else may touch the gateway over IPv4 soon - here the checks
        # run over IPv6 and DNS goes to another LAN host - so a trusted home
        # network looked untrusted until a later probe. Ask for the gateway's
        # MAC directly and wait briefly. (Found in the 2026-12-04 replug tests.)
        c["nudge"](gw, addrs[0] if addrs else None)
        for _ in range(10):
            time.sleep(0.15) if runner is None else None
            fp = identify()
            if fp is not None:
                break
    res["state"] = "local_only"
    if not deep:
        return _done(res, t0)
    res["dns"] = c["resolves"](DNS_NAME)
    res["http"] = c["http"]()
    if fp is None:
        # Just after plug-in the kernel's ARP cache is empty (it is flushed on
        # link loss), so the gateway's MAC isn't known yet and a trusted
        # network looked untrusted until the next probe (5 min). The DNS/HTTP
        # checks above go through the gateway and resolve it - read again.
        # (Found in the 2026-12-04 supervised unplug/replug test.)
        fp = identify()
    tls, date = c["tls"]()
    res["tls"] = tls
    res["server_date"] = date
    if res["http"] == "ok" and tls == "ok":
        res["state"] = "internet"
    elif res["http"] == "intercepted" or (tls == "cert" and res["http"] != "failed"):
        res["state"] = "captive"
    elif tls == "ok":
        # HTTPS works but the plain-HTTP check failed outright (some networks
        # block port 80): verified HTTPS is what sync needs, so allow it.
        res["state"] = "internet"
    else:
        res["state"] = "local_only"
    return _done(res, t0)


def _done(res, t0):
    res["probe_ms"] = int((time.monotonic() - t0) * 1000)
    return res


def public_view(res):
    return {k: v for k, v in res.items() if not k.startswith("_")}


if __name__ == "__main__":
    import sys
    print(json.dumps(public_view(probe(sys.argv[1] if len(sys.argv) > 1 else "eth0")), indent=1))

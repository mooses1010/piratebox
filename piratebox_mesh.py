#!/usr/bin/env python3
"""PirateBox Mesh Communications daemon (docs/MESH-DESIGN.md).

Plug-and-play radio: in the default "auto" mode a Meshtastic or MeshCore
device plugged into USB is identified with bounded read-only probes and
connected; "manual" uses exactly the device/protocol the operator picked on
/admin/mesh.php; "off" opens nothing. PirateBox shows what the radio hears
and - only when the operator has switched it on and policy allows - sends
text messages through it.

Safety properties (tested in tools/test_mesh.py):
  * Discovery reads only /dev/serial/by-id names and USB descriptors from
    sysfs. In auto mode only devices whose USB vendor is a radio chip family
    (PROBE_VENDORS) are probed - a hint for WHICH devices to try, never for
    which firmware runs on them. Other devices are opened only if the
    operator picks them in manual mode. "off" opens nothing.
  * Identification (docs/MESH-DESIGN.md §13): the Meshtastic want_config
    request, then a MeshCore DEVICE_QUERY - both read-only, neither contains
    CR/LF (so a text console never executes them) and the Meshtastic one
    contains no MeshCore frame byte. At most ~27 s per device; a device
    that answers neither is left alone until it is unplugged and plugged in
    again (or chosen manually). Never reflashes, resets or configures.
  * Never opens the ESP32-S3 supervisor's bridge (or any excluded serial),
    in any mode.
  * Opens the port exclusively, without toggling DTR/RTS where the OS
    allows, and sends only read/handshake requests and plain text. No
    configuration, channel, key, region, identity or firmware change can be
    produced (adapter allow-lists in piratebox_mesh_proto.py).
  * Every website-originated transmission passes piratebox_mesh_policy.decide()
    at the moment of sending; website transmission is OFF by default.
  * Secrets the radio volunteers (channel PSKs, full public keys, BLE PIN)
    are discarded at parse time.

Files:
  /var/www/html/data/mesh/{selection,policy,outbox,control}.json   operator/web side (read here)
  /var/lib/piratebox-mesh/state.json      nodes, activity, stats, tx records, connection log
  /var/lib/piratebox-mesh/messages.json   channel messages + direct messages (bounded by count and age)
  /run/piratebox-mesh/public.json   0644  what any visitor may see (policy-filtered)
  /run/piratebox-mesh/private.json  0640  everything, for the operator/guest pages (group www-data via setup)

CLI:  piratebox_mesh.py daemon | discover | simulate [meshtastic|meshcore] | status
"""
import argparse
import glob
import json
import os
import re
import signal
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import piratebox_mesh_policy as policy_mod  # noqa: E402
import piratebox_mesh_proto as proto  # noqa: E402


def hardware_setting(key, default, path="/etc/piratebox/hardware.conf"):
    """Optional `key=value` file for replaced hardware; without it nothing changes."""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                k, _, v = line.partition("=")
                if k.strip() == key and re.fullmatch(r"[A-Za-z0-9_-]+", v.strip()):
                    return v.strip()
    except (OSError, ValueError):
        pass
    return default


VERSION = "2.0"
DATA_DIR = "/var/www/html/data/mesh"
STATE_DIR = "/var/lib/piratebox-mesh"
RUN_DIR = "/run/piratebox-mesh"
BY_ID = "/dev/serial/by-id"
# The ESP32-S3 hardware supervisor's USB bridge (piratebox_esp32_supervisor.py
# KNOWN_BRIDGE_SERIAL - equality is tested). Never opened by this daemon,
# whatever is selected. Both daemons also open ports with an exclusive lock,
# so neither can use a port the other holds.
# A replaced board is named in /etc/piratebox/hardware.conf.
EXCLUDED_SERIALS = {"5CBB028993", hardware_setting("esp32_bridge_serial", "5CBB028993")}

# USB IDs commonly found on mesh radios. A HINT for the operator only - many
# unrelated devices share these bridge chips; nothing is opened because of it.
RADIO_HINTS = {
    "303a:1001": "Espressif native USB (ESP32-S3 boards: Heltec V3, T-Deck, Station G2 ...)",
    "303a:": "Espressif USB",
    "239a:": "Adafruit nRF52 (RAK4631, T-Echo, many nRF52 radios)",
    "10c4:ea60": "Silicon Labs CP210x bridge (Heltec, older T-Beam ...)",
    "1a86:55d4": "WCH CH9102 bridge (LilyGO T-Beam ...) - same chip family as the ESP32 supervisor",
    "1a86:7523": "WCH CH340 bridge",
    "2e8a:": "Raspberry Pi RP2040 (RAK11310, Pico-based radios)",
}

# USB vendors of chips found on mesh radios. Auto mode probes ONLY these
# (a hint for which devices to try - never proof of the firmware).
PROBE_VENDORS = {"303a", "239a", "10c4", "1a86", "2e8a", "2886"}
# Generic USB-serial bridge chips (Silicon Labs CP210x, WCH CH340/CH9102) sit in
# front of GPS receivers, Arduinos, console cables and much else - a matching
# vendor ID says nothing about the firmware behind it. "Identify new devices
# automatically" therefore never covers them: they wait for the operator's
# one-time Identify (2026-12-06 review). Native-USB radio chips (Espressif,
# Adafruit/RAK nRF52 bootloader, RP2040, Seeed) may be identified automatically
# when the operator has switched that option on.
BRIDGE_VENDORS = {"10c4", "1a86"}
# Opening a CP210x/CH340 port can reset an ESP32 radio, so the first request
# may arrive while it is still booting: repeat it, and give every plug-in one
# more full attempt (PROBE_ATTEMPTS) before leaving the device alone.
PROBE_MT_SENDS, PROBE_MT_S = (0, 5, 10, 16), 22  # Meshtastic stage
PROBE_ATTEMPTS, PROBE_RETRY_S = 2, 90
PROBE_MC_SENDS, PROBE_MC_S = (0, 4), 9           # MeshCore stage
BUSY_RETRY_S = 60

# Message retention (privacy in storage itself: private traffic is kept
# shorter and smaller). Standard-public channel messages / everything else.
PUBLIC_MSG_MAX, PUBLIC_MSG_AGE = 1000, 30 * 86400
PRIVATE_MSG_MAX, PRIVATE_MSG_AGE = 200, 7 * 86400
MAX_DIRECT, DIRECT_AGE = 100, 7 * 86400
MSG_SAVE_S = 20
MAX_NODES = 300
MAX_TX = 300
ACTIVITY_HOURS = 168          # 7 days of hourly counts (~10 KB)
PASSIVE_S = 3                 # listen-only window before any byte is sent to a NEW device
TRACK_MAX, TRACK_AGE = 24, 7 * 86400   # admin-only position history per node
GENERIC_SERIALS = {"0001", "0000", "1234", "12345678", "123456789", "0123456789", "1234567890", "abcdef", "none"}
HEARTBEAT_S = 60
# Verified radio identity (2026-12-10): "<protocol>:<node id>" as the radio itself
# reports it over the serial API in the current connection (Meshtastic my_info
# node number, MeshCore public-key prefix). USB port, bridge chip and USB serial
# number are discovery hints only - never identity.
RADIO_KEY_RE = re.compile(r"^[a-z]{2,20}:[A-Za-z0-9!_-]{1,64}$")
MAX_IDENTITIES = 30
# Opening a CP210x/CH340 port can reset an ESP32 radio (DTR/RTS auto-reset
# wiring), so the first configuration request may arrive while it is still
# booting and be lost. Repeat the same read-only request while "connecting".
HANDSHAKE_RETRY_S = 20
HANDSHAKE_MAX_TRIES = 6


def _battery_flag(ev):
    """Meshtastic reports battery_level 101 for 'on external power' (no
    meaningful percentage). Store that as ext_power instead of a % > 100."""
    b = ev.get("battery")
    if isinstance(b, int) and b > 100:
        ev["battery"] = None
        ev["ext_power"] = True
    elif isinstance(b, int):
        ev["ext_power"] = False
    return ev


class _Handled(Exception):
    """Internal: the tick already dealt with the transport (e.g. gave up)."""
DISCOVER_S = 3
STATE_SAVE_S = 300


def now_s():
    return time.time()


def read_json(path, default=None, limit=2 * 1024 * 1024):
    try:
        with open(path, "rb") as f:
            raw = f.read(limit + 1)
        if len(raw) > limit:
            return default
        return json.loads(raw)
    except (OSError, ValueError):
        return default


def write_atomic(path, data, mode=0o644, durable=True):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(data, f, separators=(",", ":"))
        if durable:
            f.flush()
            os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def read_selection(data_dir):
    """selection.json: {"mode": "auto"|"manual"|"off", ...}. No file = auto (the
    default). Files written before modes existed: enabled -> manual, released -> off."""
    path = os.path.join(data_dir, "selection.json")
    if not os.path.exists(path):
        return {"mode": "auto"}
    sel = read_json(path, {})
    if not isinstance(sel, dict):
        return {"mode": "off"}   # unreadable: fail closed
    mode = sel.get("mode")
    if mode not in ("auto", "manual", "off"):
        mode = "manual" if sel.get("enabled") else ("off" if "enabled" in sel else "auto")
    if mode == "manual" and not sel.get("protocol"):
        mode = "off"
    sel["mode"] = mode
    return sel


# ------------------------------------------------------------------ discovery
def _sysfs_usb(tty_name, sys_root="/sys"):
    """USB descriptor strings for /dev/<tty_name>, read from sysfs only."""
    dev = os.path.realpath(os.path.join(sys_root, "class/tty", tty_name, "device"))
    child = None
    for _ in range(4):  # interface -> usb device
        if os.path.exists(os.path.join(dev, "idVendor")):
            break
        child, dev = dev, os.path.dirname(dev)
    else:
        return {}
    iface = None
    for d in (os.path.join(sys_root, "class/tty", tty_name, "device"), child):
        try:
            with open(os.path.join(d, "bInterfaceNumber")) as f:
                iface = f.read(8).strip() or None
            break
        except (OSError, TypeError):
            continue

    def rd(n):
        try:
            with open(os.path.join(dev, n)) as f:
                return f.read(128).strip()
        except OSError:
            return None
    return {"vid": rd("idVendor"), "pid": rd("idProduct"), "serial": rd("serial"),
            "manufacturer": rd("manufacturer"), "product": rd("product"),
            "usbdev": f"{rd('busnum')}-{rd('devnum')}", "port": os.path.basename(dev), "iface": iface}


def generic_serial(serial):
    """USB serial numbers shared by many units (CP210x/CH34x defaults, none)."""
    s = (serial or "").strip().lower()
    return len(s) < 6 or s in GENERIC_SERIALS or len(set(s)) == 1


def fingerprint(usb, serial):
    """Identity of one physical radio for 'known radio' decisions. A generic
    serial number is not unique, so it is tied to the physical USB port."""
    base = f"{usb.get('vid')}:{usb.get('pid')}"
    if generic_serial(serial):
        return f"{base}:generic@{usb.get('port')}"
    return f"{base}:{serial}"


def hint_for(vid, pid):
    if not vid:
        return None
    return RADIO_HINTS.get(f"{vid}:{pid}") or RADIO_HINTS.get(f"{vid}:")


USB_TTY_PREFIXES = ("ttyUSB", "ttyACM")


def discover(by_id=BY_ID, sys_root="/sys", excluded=EXCLUDED_SERIALS):
    """List USB serial devices without opening any of them.

    Enumerated from sysfs (every ttyUSB*/ttyACM* with a USB parent), not from
    /dev/serial/by-id: two bridges with the same vendor/product/serial (e.g.
    two CP2102 radios with the generic serial 0001) share ONE by-id name, and
    udev points it at whichever appeared last, so the other was invisible
    (2026-12-10, MESH-DESIGN.md §21). Device names ("id") stay the by-id name
    when it is unambiguous; members of a colliding group are named
    "<by-id name>@<USB port path>" (stable per physical port). The port is a
    locator only - never radio identity."""
    links = {}
    for link in sorted(glob.glob(os.path.join(by_id, "*"))):
        links.setdefault(os.path.basename(os.path.realpath(link)), []).append(os.path.basename(link))
    try:
        ttys = sorted(t for t in os.listdir(os.path.join(sys_root, "class/tty")) if t.startswith(USB_TTY_PREFIXES))
    except OSError:
        ttys = []
    found = []
    for tty in ttys:
        usb = _sysfs_usb(tty, sys_root)
        if not usb.get("vid"):
            continue
        found.append((tty, usb))
    groups = {}
    for tty, usb in found:
        groups.setdefault((usb.get("vid"), usb.get("pid"), usb.get("serial") or "", usb.get("iface")), []).append(tty)
    out = []
    for tty, usb in found:
        group = groups[(usb.get("vid"), usb.get("pid"), usb.get("serial") or "", usb.get("iface"))]
        serial = usb.get("serial") or ""
        own, names = sorted(links.get(tty, [])), sorted(n for t in group for n in links.get(t, []))
        base = (own or names or [f"usb-{usb.get('vid')}_{usb.get('pid')}_{serial or 'noserial'}"
                                 f"-if{usb.get('iface') or '00'}"])[0]
        # A generic serial number (0001, ...) is shared by many units, so such a
        # device is ALWAYS named by its port - its name never changes because
        # another device came or went (ignore lists and manual choices stay
        # attached to the same physical device). Unique serials keep the by-id name.
        name = f"{base}@{usb.get('port')}" if (generic_serial(serial) or len(group) > 1) else base
        reserved = any(x and (x == serial or x in name) for x in excluded)
        out.append({
            "id": name, "tty": tty, "path": f"/dev/{tty}", "usbdev": usb.get("usbdev"), "collision": len(group) > 1,
            "vid": usb.get("vid"), "pid": usb.get("pid"),
            "serial": serial or None, "manufacturer": usb.get("manufacturer"), "product": usb.get("product"),
            "reserved": reserved,
            "reserved_reason": "ESP32-S3 hardware supervisor - never used for mesh" if reserved else None,
            "hint": None if reserved else hint_for(usb.get("vid"), usb.get("pid")),
            "probe_ok": not reserved and (usb.get("vid") or "") in PROBE_VENDORS,
            "port": usb.get("port"), "fp": fingerprint(usb, serial),
            # changes on every re-plug (new USB device number), so a device that
            # failed identification is retried only after it is plugged in again;
            # independent of naming, so other devices never change it
            "key": f"{tty}@{usb.get('usbdev')}",
        })
    return out


# ------------------------------------------------------------------ transport
class SerialTransport:
    def __init__(self, path):
        import serial  # pyserial (already installed); imported lazily so tests need no hardware
        import termios
        # Same approach as the official Meshtastic Python library: clear HUPCL
        # first so closing the port later does not drop DTR (which reboots many
        # ESP32 boards), then open with DTR/RTS left at their defaults. Forcing
        # them low after open would briefly produce DTR=0/RTS=1 - exactly the
        # ESP32 auto-reset pattern - so they are deliberately not touched.
        try:
            fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            try:
                attrs = termios.tcgetattr(fd)
                attrs[2] &= ~termios.HUPCL
                termios.tcsetattr(fd, termios.TCSAFLUSH, attrs)
            finally:
                os.close(fd)
        except (OSError, termios.error):
            pass  # not fatal; pyserial will report a real problem below
        self.s = serial.Serial(path, 115200, timeout=0.2, write_timeout=2, exclusive=True)

    def read(self):
        n = self.s.in_waiting
        return self.s.read(min(max(n, 1), 4096))

    def write(self, data):
        self.s.write(data)

    def close(self):
        try:
            self.s.close()
        except Exception:  # noqa: BLE001
            pass


class MockTransport:
    def __init__(self, protocol):
        self.radio = proto.MockRadio(protocol)
        self.last_chatter = now_s()

    def read(self):
        if now_s() - self.last_chatter > 45:
            self.last_chatter = now_s()
            self.radio.inject_text("[simulated] status check from Hilltop", 0)
        b = self.radio.read()
        if not b:
            time.sleep(0.2)
        return b

    def write(self, data):
        self.radio.write(data)

    def close(self):
        pass


# ------------------------------------------------------------------ engine
def channel_display(c, modem, protocol):
    """Name a person would recognise. Meshtastic's unnamed channel is shown
    under the modem preset name, as the phone app does ("LongFast")."""
    if c.get("name"):
        return c["name"]
    if protocol == "meshtastic" and modem and modem != "custom":
        return modem
    return "Primary" if c.get("role") == "primary" else f"Channel {c['index']}"


def channel_standard(c, modem, protocol):
    """True only for the protocol's standard PUBLIC channel, established from
    the radio's own configuration (docs/MESH-DESIGN.md §14):
      Meshtastic: the default key (psk 0x01) AND either no name or the name of
                  the current modem preset - exactly what the stock firmware
                  ships and every phone app shows as e.g. "LongFast".
      MeshCore:   the documented well-known public key.
    Same frequency, a decodable message or a well-known 'simple'/hashtag key
    is NOT enough."""
    if c.get("key") != "default":
        return False
    if protocol == "meshtastic":
        return bool(modem) and modem != "custom" and c.get("name", "") in ("", modem)
    return protocol == "meshcore"


class Mesh:
    def __init__(self, data_dir=DATA_DIR, state_dir=STATE_DIR, run_dir=RUN_DIR, by_id=BY_ID,
                 sys_root="/sys", clock=now_s, transport_factory=None, log=None, hub=None):
        # hub: piratebox_mesh_hub.Hub when this engine is one of several radios
        # (MESH-DESIGN.md §21). The hub then does discovery, control, status
        # files and the shared registries; state_dir is the radio's own store,
        # None until the radio has reported its identity.
        self.hub = hub
        self.attached = None
        self.data_dir, self.state_dir, self.run_dir = data_dir, state_dir, run_dir
        self.by_id, self.sys_root, self.now = by_id, sys_root, clock
        self.transport_factory = transport_factory or self._default_transport
        self.log = log or (lambda m: print(f"piratebox-mesh: {m}", flush=True))
        self.state = self._load_state()
        self.transport = None
        self.adapter = None
        self.conn = {"state": "no_radio", "since": int(self.now()), "detail": None, "device": None}
        self.identity, self.channels, self.radio = {}, {}, {}
        self.backoff_until = 0.0
        self.backoff = 5
        self.last_hb = 0.0
        self.dirty = False
        self.msg_dirty = False
        self.last_save = self.now()
        self.last_msg_save = self.now()
        self.devices = []
        self.last_discover = 0.0
        self.inflight = {}  # radio ref -> outbox id
        self.probe = None   # identification in progress
        self.probed = {}    # device key -> {"state", "detail", "at", "retry_at", "protocol"}
        self.mode = "auto"
        if hub:
            self.share_registries()

    def share_registries(self):
        """Under a hub, known-radio fingerprints, the identity registry and probe
        outcomes are one shared set for all radios (USB device facts)."""
        self.state["fingerprints"] = self.hub.reg["fingerprints"]
        self.state["identities"] = self.hub.reg["identities"]
        self.probed = self.hub.probed

    # -- persistence
    def _load_state(self):
        st = (read_json(os.path.join(self.state_dir, "state.json"), {}) or {}) if self.state_dir else {}
        msgs = read_json(os.path.join(self.state_dir, "messages.json"), None) if self.state_dir else None
        if not isinstance(msgs, dict):
            msgs = {"messages": st.get("messages") or [], "direct": st.get("direct") or [], "seq": 0}
        out = {"nodes": st.get("nodes") or {}, "messages": msgs.get("messages") or [],
               "direct": msgs.get("direct") or [], "seq": int(msgs.get("seq") or 0),
               "tx": st.get("tx") or {}, "history": st.get("history") or [],
               "stats": st.get("stats") or {"rx": 0, "tx_sent": 0, "tx_refused": 0, "connections": 0},
               # Anonymous activity per hour: {hour_epoch: [packets, messages, distinct_nodes, ch_util, air_tx]}
               "activity": st.get("activity") if isinstance(st.get("activity"), dict) else {},
               "conn_log": st.get("conn_log") or [], "radios": st.get("radios") or {},
               # Probe outcomes are in memory only; this is the persistent "known radio" list:
               # {fingerprint: {"protocol", "dev_id", "first_seen", "last_seen"}}
               "fingerprints": st.get("fingerprints") if isinstance(st.get("fingerprints"), dict) else {},
               # Radios by verified identity: {"<protocol>:<node id>": {name, short, firmware, model,
               # first_seen, last_seen, last_device}} - what each radio said about itself.
               "identities": st.get("identities") if isinstance(st.get("identities"), dict) else {},
               "control_done": st.get("control_done")}
        for m in out["messages"] + out["direct"]:
            if "seq" not in m:
                out["seq"] += 1
                m["seq"] = out["seq"]
        return out

    def save_messages(self):
        if not self.state_dir:
            return
        try:
            write_atomic(os.path.join(self.state_dir, "messages.json"),
                         {k: self.state[k] for k in ("messages", "direct", "seq")}, 0o600)
            self.msg_dirty = False
            self.last_msg_save = self.now()
        except OSError as e:
            self.log(f"could not save messages: {e}")

    def save_state(self, force=False):
        if self.msg_dirty or force:
            self.save_messages()
        if not (self.dirty or force) or not self.state_dir:
            return
        skip = ("messages", "direct", "seq") + (("fingerprints", "identities") if self.hub else ())
        try:
            write_atomic(os.path.join(self.state_dir, "state.json"),
                         {k: v for k, v in self.state.items() if k not in skip}, 0o600)
            self.dirty = False
            self.last_save = self.now()
        except OSError as e:
            self.log(f"could not save state: {e}")

    def storage_usage(self):
        out = {}
        for f in ("state.json", "messages.json"):
            try:
                out[f] = os.path.getsize(os.path.join(self.state_dir, f)) if self.state_dir else 0
            except OSError:
                out[f] = 0
        return out

    def policy(self):
        if self.hub:
            return self.hub.pol
        return policy_mod.clean_policy(read_json(os.path.join(self.data_dir, "policy.json"), {}))

    def selection(self):
        """{"mode": "auto"|"manual"|"off", ...}. No file = auto (the default).
        Files written before modes existed: enabled -> manual, released -> off."""
        if self.hub:
            return self.hub.sel
        return read_selection(self.data_dir)

    # -- control requests from the admin page (history clearing)
    def process_control(self):
        c = read_json(os.path.join(self.data_dir, "control.json"), {}) or {}
        cid = c.get("id") if isinstance(c, dict) else None
        if not isinstance(cid, str) or cid == self.state.get("control_done"):
            return
        what = set(c.get("clear") or []) & {"messages", "direct", "nodes", "activity"}
        for k in what:
            if k in ("messages", "direct"):
                self.state[k] = []
                self.msg_dirty = True
            elif k == "nodes":
                self.state["nodes"] = {}
                self._hour_nodes = None
            elif k == "activity":
                self.state["activity"] = {}
        self.state["control_done"] = cid
        self.dirty = True
        self.log(f"operator cleared: {', '.join(sorted(what)) or 'nothing'}")
        self.save_state(force=True)

    # -- connection management
    def _default_transport(self, sel, dev):
        if sel["protocol"].startswith("mock-"):
            return MockTransport(sel["protocol"][5:])
        # Re-check, immediately before opening, that /dev/<tty> is still the USB
        # device discovery saw (a replug can hand the tty name to another device,
        # e.g. the reserved supervisor), then open the tty itself: by-id names
        # can be shared by identical bridges.
        tty = dev.get("tty")
        usb = _sysfs_usb(tty, self.sys_root) if tty else {}
        if (not usb or usb.get("usbdev") != dev.get("usbdev") or (usb.get("serial") or None) != dev.get("serial")
                or any(x and x == (usb.get("serial") or "") for x in EXCLUDED_SERIALS)):
            raise OSError("device changed before it was opened - not opened")
        return SerialTransport(dev.get("path") or os.path.join(self.by_id, dev["id"]))

    def wanted_device(self, sel):
        """The selected device, if present and allowed. Never guesses."""
        if sel.get("protocol", "").startswith("mock-"):
            return {"id": "simulated", "serial": None, "reserved": False, "simulated": True, "key": "simulated"}
        for d in self.devices:
            if d["id"] == sel.get("device"):
                if d["reserved"]:
                    return None
                if sel.get("serial") and d.get("serial") != sel["serial"]:
                    return None
                return d
        return None

    def known_protocol(self, dev):
        """Protocol of a radio PirateBox identified before (by fingerprint).
        Records from before fingerprints existed match by device name once."""
        fps = self.state["fingerprints"]
        rec = fps.get(dev.get("fp") or "")
        if rec:
            return rec.get("protocol")
        old = (self.state.get("radios") or {}).get(dev["id"])
        if old and not old.get("fp") and old.get("protocol") in proto.ADAPTERS and dev.get("fp"):
            fps[dev["fp"]] = {"protocol": old["protocol"], "dev_id": dev["id"], "first_seen": old.get("last_seen"),
                              "last_seen": old.get("last_seen"), "migrated": True}
            old["fp"] = dev["fp"]
            self.dirty = True
            return old["protocol"]
        return None

    def remember(self, dev, protocol):
        if not dev or not dev.get("fp") or protocol not in proto.ADAPTERS:
            return
        fps = self.state["fingerprints"]
        rec = fps.setdefault(dev["fp"], {"protocol": protocol, "dev_id": dev.get("id"), "first_seen": int(self.now())})
        rec.update(protocol=protocol, dev_id=dev.get("id"), last_seen=int(self.now()))
        if len(fps) > 30:
            for k in sorted(fps, key=lambda k: fps[k].get("last_seen") or 0)[:len(fps) - 30]:
                del fps[k]
        self.dirty = True

    def eligible(self, d, sel, now):
        """May automatic mode open this USB device? Only when it is (a) a radio
        PirateBox identified before, (b) approved once by the operator
        ('Identify'), or (c) on a native mesh-radio USB chip while 'identify
        new devices' is on. Never reserved or ignored devices. This is USB
        discovery approval only - which RADIO it is comes from the radio's own
        report afterwards. Returns (rank, ok)."""
        if d["reserved"] or d["id"] in set(sel.get("ignored") or []):
            return None, False
        pr = self.probed.get(d["key"])
        if pr and (pr["state"] == "unidentified" or now < pr.get("retry_at", 0)):
            return None, False
        known = self.known_protocol(d)
        ok = known or d.get("fp") in set(sel.get("approve") or []) or (
            sel.get("auto_identify_new") and d.get("probe_ok") and (d.get("vid") or "") not in BRIDGE_VENDORS)
        if not ok:
            if not pr:
                self.probed[d["key"]] = {"state": "awaiting_approval", "at": int(now), "detail": (
                    ("generic USB-serial chip - not opened automatically even with 'identify new devices' on, "
                     "because many non-radio devices use it. Choose 'Identify' if it is a radio")
                    if d.get("probe_ok") and sel.get("auto_identify_new") and (d.get("vid") or "") in BRIDGE_VENDORS else
                    "new device - not opened. Choose 'Identify' to check it once (read-only)" if d.get("probe_ok") else
                    "not a typical mesh-radio USB chip - not opened. Choose 'Identify' if it is a radio")}
            return None, False
        return (0 if known else 1), True

    def auto_candidate(self, sel):
        """The device automatic mode should open next (see eligible())."""
        now = self.now()
        cands = []
        for d in self.devices:
            rank, ok = self.eligible(d, sel, now)
            if ok:
                cands.append((rank, d["id"], d))
        cands.sort(key=lambda c: c[:2])
        return cands[0][2] if cands else None

    def set_conn(self, state, detail=None, device=None):
        if state != self.conn["state"]:
            self.log(f"radio {self.conn['state']} -> {state}" + (f" ({detail})" if detail else ""))
            self.conn = {"state": state, "since": int(self.now()), "detail": detail, "device": device}
            self.state["conn_log"] = (self.state["conn_log"] + [[int(self.now()), state, detail,
                                      (device or {}).get("id"), self.identity.get("protocol")]])[-60:]
            self.dirty = True
        else:
            self.conn["detail"] = detail
            if device is not None:
                self.conn["device"] = device

    def disconnect(self, state="no_radio", detail=None):
        if self.transport:
            self.transport.close()
        self.transport = None
        self.adapter = None
        self.radio = {}
        for oid in set(self.inflight.values()):
            # Already handed to the radio: it may well have gone out. Say so;
            # never claim failure (or success) we cannot know.
            rec = self.state["tx"].get(oid)
            if rec and rec.get("state") in ("submitted", "accepted"):
                rec["detail"] = "radio disconnected before confirming - outcome unknown"
                self.dirty = True
        self.inflight.clear()
        self.set_conn(state, detail)

    def _devinfo(self, dev, how):
        return {k: dev.get(k) for k in ("id", "vid", "pid", "product", "simulated", "key", "fp")} | {"how": how}

    def _adopt(self, protocol, adapter, transport, dev, how):
        self.transport, self.adapter = transport, adapter
        self.identity, self.channels, self.radio = {"protocol": protocol}, {}, {}
        self.set_conn("connecting", None, self._devinfo(dev, how))
        self.last_hb = self.now()
        self.hs_at, self.hs_tries = self.now(), 1
        self.session = getattr(self, "session", 0) + 1
        self.state["stats"]["connections"] = self.state["stats"].get("connections", 0) + 1
        self.backoff = 5

    def connect(self, sel, dev):
        protocol = sel["protocol"].replace("mock-", "")
        if protocol not in proto.ADAPTERS:
            self.set_conn("error", f"unknown protocol {protocol}")
            return
        try:
            transport = self.transport_factory(sel, dev)
        except Exception as e:  # noqa: BLE001 - busy port, permissions, unplugged
            self.set_conn("error", self._open_error(e))
            self.backoff_until = self.now() + self.backoff
            self.backoff = min(self.backoff * 2, 120)
            return
        adapter = proto.ADAPTERS[protocol]()
        self._adopt(protocol, adapter, transport, dev, "manual")
        try:
            for frame in adapter.handshake():
                transport.write(frame)
        except Exception as e:  # noqa: BLE001
            self.disconnect("error", f"handshake write failed: {e}")
            return

    @staticmethod
    def _open_error(e):
        msg = f"could not open: {type(e).__name__}: {str(e)[:120]}"
        if "[Errno 1]" in str(e):
            # EPERM despite dialout: the unit's device allow-list was resolved
            # before this serial driver existed. Fixed for good by
            # /etc/modules-load.d/piratebox-mesh.conf; a running service needs
            # one restart (sudo ./setup_piratebox_mesh.sh).
            msg = ("could not open: blocked by the service sandbox (serial driver loaded after the "
                   "service started) - run: sudo ./setup_piratebox_mesh.sh")
        return msg

    # -- identification (auto mode, or manual with protocol "auto")
    def start_probe(self, dev, how):
        now = self.now()
        try:
            t = self.transport_factory({"protocol": "probe"}, dev)
        except Exception as e:  # noqa: BLE001 - held by another program, permissions
            self.probed[dev["key"]] = {"state": "busy", "detail": self._open_error(e), "at": int(now),
                                       "retry_at": now + BUSY_RETRY_S}
            return
        known = self.known_protocol(dev)
        # A known radio gets only its own protocol's request. A new device is
        # first only LISTENED to; what it says decides which (if any) request
        # it receives - see passive_verdict().
        order = [known] if known else ["passive", "meshtastic", "meshcore"]
        mt, mc = proto.Meshtastic(self.now), proto.MeshCore(self.now)
        self.probe = {"dev": dev, "how": how, "t": t, "t0": now, "order": order, "stage": 0, "stage_t0": now,
                      "sent": 0, "raw": bytearray(), "mt": mt, "mc": mc, "mt_frames": mt.handshake(),
                      "events": []}
        self.set_conn("identifying", f"checking {dev.get('product') or dev['id']} (read-only)", self._devinfo(dev, how))

    @staticmethod
    def passive_verdict(raw):
        """What a new device printed by itself, before PirateBox sent anything.
        Returns (protocol order to continue with, or None to stop, reason)."""
        low = bytes(raw).lower()
        if b"\x94\xc3" in raw or any(m in raw for m in (b"DEBUG |", b"INFO  |", b"WARN  |", b"ERROR |")):
            return ["meshtastic"], "Meshtastic output heard"
        if b"meshcore" in low:
            return None, ("MeshCore firmware without the USB companion interface (e.g. repeater, room server, or a "
                          "Bluetooth-only companion). PirateBox needs MeshCore's 'Companion radio (USB serial)' firmware")
        if any(m in raw for m in (b"$GP", b"$GN", b"$GL", b"$GA", b"$BD")) or b"\xb5\x62" in raw:
            return None, "GPS receiver output (NMEA/UBX) - not a mesh radio"
        return ["meshtastic", "meshcore"], "silent" if not raw else "unrecognised output"

    def _probe_frames(self, name):
        p = self.probe
        return p["mt_frames"] if name == "meshtastic" else p["mc"].probe()

    def probe_tick(self):
        p = self.probe
        now = self.now()
        name = p["order"][p["stage"]]
        sends = () if name == "passive" else (PROBE_MT_SENDS if name == "meshtastic" else PROBE_MC_SENDS)
        length = PASSIVE_S if name == "passive" else (PROBE_MT_S if name == "meshtastic" else PROBE_MC_S)
        try:
            if p["sent"] < len(sends) and now - p["stage_t0"] >= sends[p["sent"]]:
                for f in self._probe_frames(name):
                    p["t"].write(f)
                p["sent"] += 1
            for _ in range(20):
                chunk = p["t"].read()
                if not chunk:
                    break
                p["raw"] = (p["raw"] + chunk)[-4096:]
                if name == "passive":
                    continue
                if name == "meshtastic":
                    evs = p["mt"].feed(chunk)
                    p["events"].extend(evs)
                    if p["mt"].my_num is not None or p["mt"].ready:
                        return self._probe_done("meshtastic")
                else:
                    evs = p["mc"].feed(chunk)
                    if any(e["type"] == "identity" and "model" in e for e in evs):
                        p["events"].extend(evs)
                        return self._probe_done("meshcore")
        except Exception as e:  # noqa: BLE001 - unplugged mid-probe
            p["t"].close()
            self.probe = None
            self.probed[p["dev"]["key"]] = {"state": "busy", "detail": f"lost during identification ({type(e).__name__})",
                                            "at": int(now), "retry_at": now + 5}
            self.set_conn("no_radio", "device went away during identification")
            return
        if now - p["stage_t0"] >= length:
            if name == "passive":
                nxt, why = self.passive_verdict(p["raw"])
                p["passive"] = why
                if nxt is None:
                    return self._probe_fail(why, final=True)
                p["order"] = ["passive"] + nxt
            p["stage"] += 1
            p["stage_t0"], p["sent"] = now, 0
            if p["stage"] >= len(p["order"]):
                self._probe_fail()

    def _probe_done(self, protocol):
        p = self.probe
        self.probe = None
        adapter = p["mt"] if protocol == "meshtastic" else p["mc"]
        self._adopt(protocol, adapter, p["t"], p["dev"], p["how"])
        self.remember(p["dev"], protocol)
        self.probed[p["dev"]["key"]] = {"state": "identified", "protocol": protocol, "at": int(self.now()),
                                        "detail": f"{protocol} after {int(self.now() - p['t0'])} s"}
        self.log(f"identified {p['dev']['id']} as {protocol}")
        if protocol == "meshcore":
            for frame in adapter.handshake():
                p["t"].write(frame)
        for ev in p["events"]:
            self.handle(ev)

    def _probe_fail(self, why=None, final=False):
        p = self.probe
        self.probe = None
        p["t"].close()
        raw = bytes(p["raw"])
        low = raw.lower()
        if why:
            pass
        elif not raw:
            why = "no reply at all - not a radio, a charge-only cable, or firmware with the USB console switched off"
        elif b"meshcore" in low:
            why = ("MeshCore firmware without the USB companion interface (e.g. repeater, room server, or a "
                   "Bluetooth-only companion). PirateBox needs MeshCore's 'Companion radio (USB serial)' firmware")
        elif b"meshtastic" in low or b"info  |" in low or b"debug |" in low:
            why = ("Meshtastic log output seen, but the radio did not answer the API request "
                   "(its serial module may be set to another mode)")
        else:
            why = "replied, but not with Meshtastic or MeshCore companion frames"
        prev = self.probed.get(p["dev"]["key"]) or {}
        attempts = prev.get("attempts", 0) + 1
        rec = {"state": "unidentified", "detail": why, "at": int(self.now()), "attempts": attempts}
        if attempts < PROBE_ATTEMPTS and not final:
            rec.update(state="retry", retry_at=self.now() + PROBE_RETRY_S)
        self.probed[p["dev"]["key"]] = rec
        self.log(f"could not identify {p['dev']['id']} (attempt {attempts}): {why}")
        self.set_conn("no_radio", f"{p['dev'].get('product') or p['dev']['id']}: not identified - {why}")

    # -- channels
    # -- verified radio identity (2026-12-10, MESH-DESIGN.md §20)
    def radio_key(self):
        """'<protocol>:<node id>' reported by the radio itself during THIS
        connection, or None while it is unknown. Never derived from USB data."""
        if not self.transport:
            return None
        p, nid = self.identity.get("protocol"), self.identity.get("node_id")
        key = f"{p}:{nid}" if p and nid else None
        return key if key and RADIO_KEY_RE.match(key) else None

    @staticmethod
    def internal_radios(sel):
        """Operator-designated internal radio identities (selection.json
        "internal_radios"). Malformed entries are ignored (fail closed)."""
        v = sel.get("internal_radios")
        return [k for k in v if isinstance(k, str) and RADIO_KEY_RE.match(k)] if isinstance(v, list) else []

    def placement(self, sel):
        """None (no radio), "unverified" (connected, identity not reported yet),
        "internal" (identity matches a designation) or "external". The old
        port-based designation ("internal": [fingerprints]) confers nothing."""
        if not self.transport or not self.conn.get("device"):
            return None
        key = self.radio_key()
        if key is None:
            return "unverified"
        return "internal" if key in self.internal_radios(sel) else "external"

    def _register_identity(self):
        key = self.radio_key()
        if not key:
            return
        reg = self.state["identities"]
        now = int(self.now())
        rec = reg.setdefault(key, {"protocol": self.identity.get("protocol"),
                                   "node_id": self.identity.get("node_id"), "first_seen": now})
        for k in ("name", "short", "firmware", "model", "region", "modem"):
            if self.identity.get(k) is not None:
                rec[k] = self.identity[k]
        rec["last_seen"] = now
        rec["last_device"] = (self.conn.get("device") or {}).get("id")
        if len(reg) > MAX_IDENTITIES:
            keep = set(self.internal_radios(self.selection()))
            for k in sorted((k for k in reg if k not in keep), key=lambda k: reg[k].get("last_seen") or 0)[:len(reg) - MAX_IDENTITIES]:
                del reg[k]
        self.dirty = True

    def _port_identity_check(self, cd):
        """Note (log only) when a remembered USB fingerprint now carries a
        different radio: a port or generic serial number is not identity."""
        key = self.radio_key()
        rec = self.state["fingerprints"].get(cd.get("fp") or "")
        if not key or not rec:
            return
        prev = rec.get("radio")
        if prev and prev != key:
            self.log(f"a different radio is on this USB device/port than last time ({prev} before, {key} now)")
        rec["radio"] = key
        self.dirty = True

    def channel_key(self, c):
        """Identity of a channel ON A RADIO, for operator approvals. An approval
        never carries over to a different radio, index or name."""
        return f"{self.identity.get('protocol')}:{self.identity.get('node_id')}:{c['index']}:{c['name']}"

    def channel_view(self):
        modem, protocol = self.identity.get("modem"), self.identity.get("protocol")
        out = []
        for c in sorted(self.channels.values(), key=lambda c: c["index"]):
            v = {"index": c["index"], "name": channel_display(c, modem, protocol), "role": c.get("role"),
                 "key": c.get("key"), "standard": channel_standard(c, modem, protocol)}
            v["ckey"] = self.channel_key(v)
            out.append(v)
        return out

    def _chan_meta(self, ch):
        for v in self.channel_view():
            if v["index"] == ch:
                return v
        return None

    # -- incoming
    def handle(self, ev):
        t = ev["type"]
        if t == "identity":
            self.identity.update({k: v for k, v in ev.items() if k != "type" and v is not None})
            if ev.get("node_id"):
                radios = self.state["radios"]
                dev = (self.conn.get("device") or {}).get("id")
                if dev:
                    cd = self.conn.get("device") or {}
                    radios[dev] = {"protocol": self.identity.get("protocol"), "node_id": ev["node_id"],
                                   "last_seen": int(self.now()), "fp": cd.get("fp")}
                    if cd.get("how") == "manual" and self.identity.get("protocol"):
                        self.remember(cd, self.identity.get("protocol"))
                    if len(radios) > 20:
                        for k in sorted(radios, key=lambda k: radios[k].get("last_seen", 0))[:len(radios) - 20]:
                            del radios[k]
                    self.dirty = True
                    self._port_identity_check(cd)
            self._register_identity()
            if self.hub and self.radio_key() and self.radio_key() != self.attached:
                self.hub.attach(self)
        elif t == "channel":
            self.channels[str(ev["index"])] = {"index": ev["index"], "name": ev["name"], "role": ev["role"],
                                               "key": ev.get("key")}
            meta = self._chan_meta(ev["index"]) or {}
            for m in self.state["messages"]:
                if m.get("unclassified") == getattr(self, "session", 0) and m.get("channel") == ev["index"]:
                    m["ckey"], m["std"], m["channel_name"] = meta.get("ckey"), bool(meta.get("standard")), meta.get("name")
                    m.pop("unclassified", None)
                    self.msg_dirty = True
        elif t == "channels_known" and isinstance(self.adapter, proto.MeshCore):
            for frame in self.adapter.channel_requests():
                self.transport.write(frame)
        elif t == "ready":
            if isinstance(self.adapter, proto.MeshCore) and "0" not in self.channels:
                # Older companion firmware without CMD_GET_CHANNEL: slot 0 is
                # normally "Public", but its key could not be checked, so it is
                # NOT treated as the standard public channel.
                self.channels["0"] = {"index": 0, "name": "Public", "role": "primary", "key": None}
            was = self.conn["state"]
            self.set_conn("connected", None, self.conn.get("device"))
            if was != "connected":
                # One line per connection, for the operator's journal (adm/root only):
                # what the radio reported about itself over the serial API.
                idn = self.identity
                self.log("radio reports: " + " | ".join(str(x) for x in (
                    self.radio_key() or "identity not reported", self.placement(self.selection()),
                    f"{idn.get('name') or '?'} ({idn.get('short') or '?'})", f"firmware {idn.get('firmware') or '?'}",
                    idn.get("model") or "model ?", idn.get("region") or "region ?", idn.get("modem") or "preset ?",
                    f"tx_power {idn['tx_power_dbm']} dBm" if idn.get("tx_power_dbm") is not None else None,
                    "radio TX on" if idn.get("tx_enabled") else ("radio TX OFF" if "tx_enabled" in idn else None)) if x))
        elif t == "rebooted":
            # Same port, same USB device (e.g. settings saved from the phone):
            # keep the device record, or tick() reads the radio as unplugged.
            self.set_conn("connecting", "radio restarted itself", self.conn.get("device"))
            # Identity is re-verified from the radio's own report, not assumed.
            self.identity = {"protocol": self.identity.get("protocol")}
            for frame in self.adapter.handshake():
                self.transport.write(frame)
            self.hs_at, self.hs_tries = self.now(), 1
        elif t == "radio":
            ev = _battery_flag(dict(ev))
            self.radio.update({k: v for k, v in ev.items() if k != "type" and v is not None})
            if ev.get("channel_util") is not None or ev.get("air_util_tx") is not None:
                row = self._hour_row()
                if ev.get("channel_util") is not None:
                    row[3] = round(float(ev["channel_util"]), 1)
                if ev.get("air_util_tx") is not None:
                    row[4] = round(float(ev["air_util_tx"]), 2)
        elif t == "more" and isinstance(self.adapter, proto.MeshCore):
            self.transport.write(self.adapter.sync_next())
        elif t == "node" and ev.get("node_id"):
            ev = _battery_flag(dict(ev))
            via = ev.pop("via", None)
            pkt = ev.pop("pkt", None)
            route = ev.pop("route", None)
            nodes = self.state["nodes"]
            n = nodes.get(ev["node_id"], {})
            n.update({k: v for k, v in ev.items() if k != "type" and v is not None})
            if via == "live":
                # Heard over the air while PirateBox was connected (PirateBox's
                # own clock), as opposed to an entry from the radio's stored
                # node list, whose last_heard may predate PirateBox entirely.
                n["heard_live"] = int(self.now())
                if ev.get("hops") is not None:
                    n["live_hops"] = ev["hops"]
                if ev.get("snr") is not None:
                    n["live_snr"] = ev["snr"]
                if ev.get("rssi") is not None:
                    n["live_rssi"] = ev["rssi"]
                n["live_route"] = route
                if pkt == "position" and ev.get("position"):
                    n["pos_at"] = int(self.now())
                    self._track(n, ev["position"])
                n.pop("pkt", None)
                self.note_activity(ev["node_id"])
            nodes[ev["node_id"]] = n
            if len(nodes) > MAX_NODES:
                for k in sorted(nodes, key=lambda k: max(nodes[k].get("last_heard") or 0, nodes[k].get("heard_live") or 0))[:len(nodes) - MAX_NODES]:
                    del nodes[k]
            self.dirty = True
        elif t == "message" and ev.get("text"):
            self.store_message(ev)
        elif t == "tx":
            oid = self.inflight.get(ev.get("ref"))
            if oid:
                if ev["state"] == "accepted" and ev.get("radio_ack_code") is not None:
                    self.inflight[("ack", ev["radio_ack_code"])] = oid
                if ev["state"] in ("acknowledged", "failed"):
                    self.inflight.pop(ev.get("ref"), None)
                self.update_tx(oid, ev["state"], ev.get("detail"))
        elif t == "tx_ack":
            oid = self.inflight.pop(("ack", ev.get("radio_ack_code")), None)
            if oid:
                self.update_tx(oid, "acknowledged", f"delivery confirmed ({ev.get('round_trip_ms')} ms round trip)")

    def store_message(self, ev):
        m = {k: v for k, v in ev.items() if k != "type"}
        m["proto"] = self.identity.get("protocol")
        m["radio"] = self.identity.get("node_id")
        # Meshtastic "from" is a node id; MeshCore channel text carries a NAME
        # instead (only its direct messages carry a node-id prefix).
        by_id = self.identity.get("protocol") != "meshcore" or m.get("scope") == "direct"
        if by_id and not m.get("mine") and m.get("from"):
            n = self.state["nodes"].setdefault(m["from"], {"node_id": m["from"], "kind": "node"})
            n["heard_live"] = int(self.now())
            if m.get("hops") is not None:
                n["live_hops"] = m["hops"]
            self.note_activity(m["from"], message=True)
        elif not m.get("mine"):
            self.note_activity(None, message=True)
        ch = m.get("channel")
        key = "messages" if m["scope"] == "channel" else "direct"
        if key == "messages":
            if isinstance(ch, int) and str(ch) not in self.channels:
                self.channels[str(ch)] = {"index": ch, "name": f"Channel {ch}", "role": "observed", "key": None}
            if isinstance(ch, int) and self.channels[str(ch)].get("role") == "observed":
                # Arrived before this session's channel list: stored as private
                # now, re-classified if the list for this index arrives in the
                # SAME session (never from a later, possibly reconfigured one).
                m["unclassified"] = getattr(self, "session", 0)
            meta = self._chan_meta(ch) or {}
            # Classification is fixed AT RECEIPT and travels with the message,
            # so history stays correct after the radio, its channels or the
            # policy change, and while no radio is connected.
            m["ckey"], m["std"], m["channel_name"] = meta.get("ckey"), bool(meta.get("standard")), meta.get("name")
        lst = self.state[key]
        recent = lst[-200:]
        if m.get("packet_id"):
            if any(x.get("packet_id") == m["packet_id"] and x.get("from") == m.get("from") for x in recent):
                return
        elif any(x.get("from") == m.get("from") and x.get("text") == m.get("text") and x.get("channel") == ch
                 and abs((x.get("sent_time") or x.get("rx_time") or 0) - (m.get("sent_time") or m.get("rx_time") or 0)) <= 2
                 for x in recent):
            return  # MeshCore has no packet id: same sender, text, channel and send time = duplicate
        self.state["seq"] += 1
        m["seq"] = self.state["seq"]
        lst.append(m)
        self.prune_messages()
        self.state["stats"]["rx"] = self.state["stats"].get("rx", 0) + 1
        self.msg_dirty = True
        self.dirty = True

    def prune_messages(self):
        now = self.now()
        pub = [m for m in self.state["messages"] if m.get("std") and now - (m.get("rx_time") or 0) < PUBLIC_MSG_AGE]
        prv = [m for m in self.state["messages"] if not m.get("std") and now - (m.get("rx_time") or 0) < PRIVATE_MSG_AGE]
        keep = {id(m) for m in pub[-PUBLIC_MSG_MAX:] + prv[-PRIVATE_MSG_MAX:]}
        before = len(self.state["messages"]) + len(self.state["direct"])
        self.state["messages"] = [m for m in self.state["messages"] if id(m) in keep]
        self.state["direct"] = [m for m in self.state["direct"] if now - (m.get("rx_time") or 0) < DIRECT_AGE][-MAX_DIRECT:]
        if len(self.state["messages"]) + len(self.state["direct"]) != before:
            self.msg_dirty = True

    def update_tx(self, oid, state, detail=None):
        rec = self.state["tx"].setdefault(oid, {"history": []})
        order = ["queued", "submitted", "accepted", "acknowledged"]
        if rec.get("state") in ("acknowledged", "failed") and state != "acknowledged":
            return  # final; never downgrade
        if state in order and rec.get("state") in order and order.index(state) < order.index(rec["state"]):
            return
        rec["state"], rec["detail"], rec["at"] = state, detail, int(self.now())
        rec["history"] = (rec["history"] + [[state, int(self.now())]])[-8:]
        if len(self.state["tx"]) > MAX_TX:
            for k in sorted(self.state["tx"], key=lambda k: self.state["tx"][k].get("at", 0))[:len(self.state["tx"]) - MAX_TX]:
                del self.state["tx"][k]
        self.dirty = True

    # -- outgoing
    def radio_view(self):
        caps = dict(self.adapter.CAPABILITIES) if self.adapter else {}
        nid = self.identity.get("node_id")
        return {"connected": self.adapter is not None, "ready": self.conn["state"] == "connected",
                # Binding (2026-12-06): an outbox entry names the radio it was
                # submitted for; it is never redirected to another radio, and
                # nothing approved before the current connection is released.
                "radio_id": f"{self.identity.get('protocol')}:{nid}" if nid else None,
                # Website transmission goes only through the verified internal radio.
                "internal": self.placement(self.selection()) == "internal",
                "connected_at": self.conn["since"] if self.conn["state"] == "connected" else None,
                "channel_util": self.radio.get("channel_util"), "modem": self.identity.get("modem"),
                "max_text_bytes": caps.get("max_text_bytes", 0),
                "direct_messages": caps.get("direct_messages", False),
                "channel_keys": {c["index"]: c["ckey"] for c in self.channel_view()} if nid else {}}

    def process_outbox(self, pol):
        box = read_json(os.path.join(self.data_dir, "outbox.json"), {}) or {}
        now = self.now()
        rv = self.radio_view()
        mine = self.radio_key()
        for e in (box.get("items") or [])[:200]:
            if not isinstance(e, dict) or e.get("status") != "approved" or not isinstance(e.get("id"), str):
                continue
            if self.hub and e.get("radio") != mine and not (not e.get("radio") and self.hub.is_primary(self)):
                continue   # another radio's entry: never touched, never redirected (unbound: primary fails it)
            rec = self.state["tx"].get(e["id"])
            if rec and rec.get("state") not in (None, "queued"):
                continue
            verdict, reason = policy_mod.decide(e, self.state["history"], pol, rv, now)
            if verdict == "fail":
                self.update_tx(e["id"], "failed", reason)
                self.state["stats"]["tx_refused"] = self.state["stats"].get("tx_refused", 0) + 1
                continue
            if verdict == "wait":
                if not rec or rec.get("detail") != reason:
                    self.update_tx(e["id"], "queued", reason)
                continue
            try:
                ref, frame = self.adapter.text_frame(e["text"], channel=e.get("channel") or 0, dest=e.get("dest"))
                self.transport.write(frame)
            except proto.Refused as ex:  # should be impossible: text frames are allow-listed
                self.update_tx(e["id"], "failed", f"refused by safety guard: {ex}")
                continue
            except Exception as ex:  # noqa: BLE001
                self.update_tx(e["id"], "failed", f"could not write to radio: {ex}")
                self.disconnect("error", "write failed")
                return
            self.inflight[ref] = e["id"]
            self.update_tx(e["id"], "submitted", "written to the radio over USB")
            if e.get("dest") is None:
                self.store_message({"scope": "channel", "channel": e.get("channel") or 0,
                                    "from": self.identity.get("node_id"), "to": None, "text": e["text"],
                                    "rx_time": int(now), "mine": True, "tx": e["id"]})
            else:
                self.store_message({"scope": "direct", "channel": None, "from": self.identity.get("node_id"),
                                    "to": e.get("dest"), "text": e["text"], "rx_time": int(now), "mine": True,
                                    "tx": e["id"]})
            nbytes = len(e["text"].encode())
            self.state["history"] = [x for x in self.state["history"] if now - x["at"] < 7200] + [{
                "at": now, "kind": e["kind"], "principal": e.get("principal"),
                "hash": policy_mod.text_hash(e.get("channel"), e.get("dest"), e["text"]),
                "airtime": policy_mod.estimate_airtime(nbytes, rv.get("modem"))}]
            self.state["stats"]["tx_sent"] = self.state["stats"].get("tx_sent", 0) + 1
            return  # at most one transmission per tick; spacing rule handles the rest

    # -- status
    def is_public(self, m, pol):
        """A stored channel message may be shown to visitors."""
        if m.get("scope", "channel") != "channel":
            return False
        if m.get("std") and pol["auto_public_standard"]:
            return True
        return bool(m.get("ckey")) and m["ckey"] in pol["public_channel_keys"]

    def public_sender(self, m, pol):
        if m.get("mine"):
            return {"name": "PirateBox"}
        frm = m.get("from")
        if m.get("proto") == "meshcore":
            # MeshCore channel text carries the sender's chosen name itself.
            return {"name": frm if (frm and pol["show_sender_names_public"]) else "A node"}
        n = self.state["nodes"].get(frm or "", {})
        out = {}
        if pol["show_sender_names_public"]:
            out = {"name": n.get("name") or (f"Node {frm[-4:]}" if frm else "Unknown"), "short": n.get("short")}
        else:
            out = {"name": "A node"}
        if pol["show_node_ids_public"] and frm:
            out["node_id"] = frm
        return out

    def status(self, pol):
        caps = dict(self.adapter.CAPABILITIES) if self.adapter else {}
        chans = self.channel_view()
        now = int(self.now())
        sel = self.selection()
        cdev = self.conn.get("device") or {}
        # Internal = the operator's dedicated radio, matched by the identity the
        # radio reports (selection.json "internal_radios"); everything else is an
        # external plug-and-play radio whose identity PirateBox never changes.
        placement = self.placement(sel)
        base = {"schema": 2, "version": VERSION, "updated_at": now,
                "link": {"mode": sel["mode"], "placement": placement, "how": cdev.get("how")},
                "connection": {k: self.conn[k] for k in ("state", "since", "detail")},
                "protocol": self.identity.get("protocol"), "capabilities": caps,
                "web_tx_enabled": pol["web_tx_enabled"], "policy": {k: pol[k] for k in (
                    "public_channels", "tx_channels", "show_nodes_public", "show_positions",
                    "show_identity_public", "moderation_enabled", "show_stats_public", "show_history_public",
                    "show_radio_settings_public", "show_channel_names_public", "show_node_ids_public",
                    "position_precision", "auto_public_standard", "show_sender_names_public")},
                "limits": pol["limits"]}
        nodes = sorted(self.state["nodes"].values(), key=lambda n: -max(n.get("last_heard") or 0, n.get("heard_live") or 0))
        summary = self.activity_summary()
        pr = self.probe
        private = base | {
            "activity": summary,
            "identity": self.identity, "device": self.conn.get("device"), "radio": self.radio,
            "radio_key": self.radio_key(), "identities": self.state["identities"],
            "channels": chans, "nodes": nodes[:MAX_NODES], "messages": self.state["messages"][-300:],
            "direct": self.state["direct"][-100:], "tx": self.state["tx"], "stats": self.state["stats"],
            "devices": [d | {"probe": self.probed.get(d["key"]), "known": self.known_protocol(d)} for d in self.devices],
            "discovery": {"mode": sel["mode"], "ignored": sel.get("ignored") or [],
                          "approve": sel.get("approve") or [], "auto_identify_new": bool(sel.get("auto_identify_new")),
                          "internal_radios": self.internal_radios(sel),
                          # pre-2026-12-10 designations by USB fingerprint: shown, never trusted
                          "legacy_internal": [f for f in (sel.get("internal") or []) if isinstance(f, str)],
                          "legacy_match": bool(cdev.get("fp") and cdev["fp"] in (sel.get("internal") or [])
                                               and placement != "internal"),
                          "fingerprints": self.state["fingerprints"],
                          "probing": ({"device": pr["dev"]["id"], "stage": pr["order"][pr["stage"]],
                                       "elapsed": int(now - pr["t0"])} if pr else None),
                          "radios": self.state.get("radios") or {}},
            "conn_log": self.state["conn_log"][-30:],
            "storage": self.storage_usage(),
            "public_keys": [c["ckey"] for c in chans if c["standard"] and pol["auto_public_standard"]]
                           + [k for k in pol["public_channel_keys"]],
        }
        pub_nodes = []
        if pol["show_nodes_public"]:
            # Only nodes PirateBox itself heard over the air in the last 24 h -
            # never the radio's whole stored node list. "last_heard" here is
            # PirateBox's own observation time.
            live = [n for n in self.state["nodes"].values() if (n.get("heard_live") or 0) >= now - 86400]
            for n in sorted(live, key=lambda n: -n["heard_live"])[:100]:
                pos = policy_mod.public_position(n.get("position"), pol["position_precision"]) if pol["show_positions"] else None
                pub_nodes.append({"name": n.get("name"), "short": n.get("short"), "last_heard": n["heard_live"],
                                  "snr": n.get("live_snr", n.get("snr")), "hops": n.get("live_hops", n.get("hops")),
                                  "kind": n.get("kind"), "hw_model": n.get("hw_model"), "role": n.get("role"),
                                  "rssi": n.get("live_rssi"), "route": n.get("live_route")}
                                 | ({"battery": n.get("battery")} if isinstance(n.get("battery"), int) else {})
                                 | ({"voltage": round(n["voltage"], 2)} if isinstance(n.get("voltage"), float) and n["voltage"] > 0 else {})
                                 | ({"ext_power": True} if n.get("ext_power") else {})
                                 | ({"node_id": n.get("node_id")} if pol["show_node_ids_public"] else {})
                                 | ({"position": pos, "pos_at": n.get("pos_at")} if pol["show_positions"] else {})
                                 # opaque, salted: the same node heard by two radios, without its ID
                                 | ({"nkey": self.hub.okey(self.identity.get("protocol"), n.get("node_id"))} if self.hub else {}))
        radio_pub = {}
        if pol["show_stats_public"]:
            radio_pub = {k: self.radio.get(k) for k in ("channel_util", "air_util_tx")}
            radio_pub["power"] = ("external" if self.radio.get("ext_power") else
                                  ("battery" if isinstance(self.radio.get("battery"), int) else None))
            if isinstance(self.radio.get("battery"), int) and not self.radio.get("ext_power"):
                radio_pub["battery"] = self.radio["battery"]
            if isinstance(self.radio.get("voltage"), float) and self.radio["voltage"] > 0:
                radio_pub["voltage"] = round(self.radio["voltage"], 2)
        pub_idx = {c["index"] for c in chans if (c["standard"] and pol["auto_public_standard"])
                   or c["ckey"] in pol["public_channel_keys"]}
        pub_msgs = []
        for m in self.state["messages"]:
            if not self.is_public(m, pol):
                continue
            pub_msgs.append({k: m.get(k) for k in ("seq", "channel", "text", "rx_time", "snr", "rssi", "hops",
                                                    "route", "mine", "proto")}
                            | ({"mkey": self.hub.okey(m.get("proto"), m.get("from"), m.get("packet_id") or
                                                     f"{m.get('text')}|{m.get('sent_time') or m.get('rx_time')}")}
                               if self.hub else {})
                            | {"channel_name": m.get("channel_name"), "from": self.public_sender(m, pol),
                               # explicit verdict: web readers drop anything without it (fail closed)
                               "public": True})
        public = base | {
            "identity": ({"name": self.identity.get("name"), "short": self.identity.get("short")}
                         if pol["show_identity_public"] else {}),
            "channels": [{"index": c["index"], "name": c["name"], "readable": c["index"] in pub_idx,
                          "standard": c["standard"]}
                         for c in chans if c["index"] in pub_idx or pol["show_channel_names_public"]],
            "nodes": pub_nodes,
            "activity": self._public_activity(summary, pub_msgs, pol),
            "radio_settings": ({k: self.identity[k] for k in ("region", "modem", "firmware", "model") if self.identity.get(k)}
                               if pol["show_radio_settings_public"] else {}),
            "messages": pub_msgs[-300:],
            "radio": radio_pub,
            # Delivery states by random outbox id, so a sender can follow their own
            # message without access to private.json. No text or recipients.
            "tx": {k: {f: v.get(f) for f in ("state", "detail", "at")} for k, v in self.state["tx"].items()},
        }
        return public, private

    def _public_activity(self, summary, pub_msgs, pol):
        """Visitors get packet/node counts, but message counts only for
        messages they can read: private-channel and DM activity never shows
        up as a number or a bump in a chart."""
        out = {}
        if pol["show_stats_public"]:
            out = {k: v for k, v in summary.items() if k not in ("history", "messages_24h")}
            now = int(self.now())
            out["public_messages_24h"] = sum(1 for m in pub_msgs if (m.get("rx_time") or 0) >= now - 86400)
        if pol["show_history_public"]:
            per = {}
            for m in pub_msgs:
                t = m.get("rx_time") or 0
                per[t - t % 3600] = per.get(t - t % 3600, 0) + 1
            out["history"] = [[r[0], r[1], (per.get(r[0], 0) if r[1] is not None else None), *r[3:]] for r in summary["history"]]
        return out

    def _track(self, n, pos):
        """Admin-only position history: a point when the node moved >~100 m or
        30 min passed. Exact coordinates; never part of public.json."""
        if not isinstance(pos.get("lat"), (int, float)) or not isinstance(pos.get("lon"), (int, float)):
            return
        now = int(self.now())
        tr = [x for x in (n.get("track") or []) if now - x[0] < TRACK_AGE]
        if tr:
            t0, la, lo = tr[-1]
            if abs(la - pos["lat"]) < 0.001 and abs(lo - pos["lon"]) < 0.0013 and now - t0 < 1800:
                n["track"] = tr
                return
        n["track"] = (tr + [[now, round(pos["lat"], 6), round(pos["lon"], 6)]])[-TRACK_MAX:]

    # -- anonymous activity (counts only)
    def _hour_row(self):
        now = int(self.now())
        hour = str(now - now % 3600)
        # [packets, messages (all channels - admin only), distinct nodes, ch_util,
        #  air_tx, minutes connected (None = row from before coverage was kept)]
        row = self.state["activity"].setdefault(hour, [0, 0, 0, None, None, 0])
        while len(row) < 6:
            row.append(None)
        return row

    def note_coverage(self):
        """Count minutes with a connected radio, so 'no packets' (listening,
        quiet mesh) is distinguishable from 'not collecting' (no row/0 min)."""
        minute = int(self.now()) // 60
        if minute != getattr(self, "_cov_minute", None):
            self._cov_minute = minute
            row = self._hour_row()
            row[5] = min(60, (row[5] or 0) + 1)
            self.dirty = True

    def note_activity(self, node_id, message=False):
        now = int(self.now())
        hour = str(now - now % 3600)
        act = self.state["activity"]
        row = self._hour_row()
        seen = getattr(self, "_hour_nodes", None)
        if not seen or seen[0] != hour:
            # (re)seed from heard_live so a restart mid-hour does not recount
            seen = (hour, {k for k, n in self.state["nodes"].items() if (n.get("heard_live") or 0) >= int(hour)})
            seen[1].discard(node_id)
            self._hour_nodes = seen
        row[0] += 1
        if message:
            row[1] += 1
        if node_id and node_id not in seen[1]:
            seen[1].add(node_id)
            row[2] = len(seen[1])
        st = self.state["stats"]
        st["rx_packets"] = st.get("rx_packets", 0) + 1
        st["last_packet_at"] = now
        for k in sorted(act, key=int)[:-ACTIVITY_HOURS]:
            del act[k]
        self.dirty = True

    def activity_summary(self):
        now = int(self.now())
        nodes = self.state["nodes"].values()
        heard = lambda w: sum(1 for n in nodes if (n.get("heard_live") or 0) >= now - w)  # noqa: E731
        act = self.state["activity"]
        last = lambda w: [v for k, v in act.items() if int(k) >= now - w]  # noqa: E731
        hour0 = now - now % 3600
        return {
            "known_nodes": len(self.state["nodes"]),
            "heard_15m": heard(900), "heard_1h": heard(3600), "heard_24h": heard(86400),
            "heard_ever": sum(1 for n in nodes if n.get("heard_live")),
            "packets_1h": sum(v[0] for v in last(3600)), "packets_24h": sum(v[0] for v in last(86400)),
            "messages_24h": sum(v[1] for v in last(86400)),
            "last_packet_at": self.state["stats"].get("last_packet_at"),
            "connected_since": self.conn["since"] if self.conn["state"] == "connected" else None,
            # 7 days; an hour with no row was not collected at all (radio not
            # connected / PirateBox off): all values None, never a fake zero.
            "history": [[h, *(list(act[str(h)]) + [None] * 6)[:6]] if str(h) in act else [h, None, None, None, None, None, 0]
                        for h in range(hour0 - (ACTIVITY_HOURS - 1) * 3600, hour0 + 1, 3600)],
        }

    def display_name(self, node_id):
        n = self.state["nodes"].get(node_id or "", {})
        return n.get("short") or n.get("name") or node_id

    def write_status(self, pol):
        public, private = self.status(pol)
        try:
            write_atomic(os.path.join(self.run_dir, "public.json"), public, 0o644, durable=False)
            write_atomic(os.path.join(self.run_dir, "private.json"), private, 0o640, durable=False)
        except OSError as e:
            self.log(f"could not write status: {e}")

    # -- loop
    def tick(self):
        now = self.now()
        pol = self.policy()
        if self.hub:
            self.devices = self.hub.devices_for(self)   # this engine's device only (auto mode)
        elif now - self.last_discover >= DISCOVER_S or not self.transport:
            self.devices = discover(self.by_id, self.sys_root)
            self.last_discover = now
        if not self.hub:
            self.process_control()
        sel = self.selection()
        if sel.get("internal") and not self.hub and not getattr(self, "_legacy_noted", False):
            self._legacy_noted = True
            self.log("an internal-radio designation by USB port exists from before identity checks; it is not "
                     "trusted - confirm the radio on /admin/mesh.php")
        self.mode, self.sel = sel["mode"], sel
        present = {d["key"] for d in self.devices}
        if self.probe and (sel["mode"] == "off" or self.probe["dev"]["key"] not in present):
            self.probe["t"].close()
            self.probe = None
            self.set_conn("no_radio", "radio unplugged during identification" if sel["mode"] != "off" else None)
        if sel["mode"] == "off":
            if self.transport:
                self.disconnect("no_radio", "mesh radio switched off by operator")
            elif self.conn["state"] != "no_radio":
                self.set_conn("no_radio")
        elif sel["mode"] == "auto" or sel.get("protocol") == "auto":
            cur = (self.conn.get("device") or {}).get("key")
            if self.transport and (cur not in present or (sel["mode"] == "manual" and (self.conn.get("device") or {}).get("id") != sel.get("device"))
                                   or (sel["mode"] == "auto" and (self.conn.get("device") or {}).get("how") == "manual")):
                self.disconnect("disconnected", "radio unplugged" if cur not in present else "radio selection changed")
            if not self.transport and not self.probe:
                if sel["mode"] == "manual":
                    dev = self.wanted_device(sel)
                    pr = self.probed.get(dev["key"]) if dev else None
                    if dev and not (pr and (pr["state"] == "unidentified" or now < pr.get("retry_at", 0))):
                        self.start_probe(dev, "manual")
                    elif dev is None and self.conn["state"] != "disconnected":
                        self.set_conn("disconnected", "selected radio not plugged in")
                else:
                    dev = self.auto_candidate(sel) if now >= self.backoff_until else None
                    if dev:
                        self.start_probe(dev, "auto")
                    elif self.conn["state"] not in ("no_radio", "disconnected"):
                        self.set_conn("no_radio", None)
            if self.probe:
                self.probe_tick()
        else:
            dev = self.wanted_device(sel)
            if self.transport and (dev is None or (self.conn.get("device") or {}).get("id") not in (dev.get("id"), None)):
                self.disconnect("disconnected", "selected radio unplugged or changed")
            if not self.transport:
                if dev is None:
                    reason = "selected device is reserved and will not be opened" if any(
                        d["id"] == sel.get("device") and d["reserved"] for d in self.devices) else "selected radio not plugged in"
                    if self.conn["state"] not in ("disconnected",) or self.conn["detail"] != reason:
                        self.set_conn("disconnected", reason)
                elif now >= self.backoff_until:
                    self.connect(sel, dev)
        if self.transport and self.conn["state"] == "connected":
            self.note_coverage()
        if self.transport:
            try:
                for _ in range(20):
                    chunk = self.transport.read()
                    if not chunk:
                        break
                    for ev in self.adapter.feed(chunk):
                        self.handle(ev)
                if self.conn["state"] == "connecting" and now - getattr(self, "hs_at", now) >= HANDSHAKE_RETRY_S:
                    if self.hs_tries >= HANDSHAKE_MAX_TRIES:
                        key = (self.conn.get("device") or {}).get("key")
                        self.disconnect("error", "radio did not answer the configuration request "
                                        "(wrong protocol selected, or the radio is busy/in another mode)")
                        self.backoff_until = now + 60
                        if key:
                            self.probed[key] = {"state": "unidentified", "at": int(now),
                                                "detail": "stopped answering after identification"}
                        raise _Handled()
                    for frame in self.adapter.handshake():
                        self.transport.write(frame)
                    self.hs_at, self.hs_tries = now, self.hs_tries + 1
                    self.log(f"radio not configured yet - repeating the configuration request ({self.hs_tries}/{HANDSHAKE_MAX_TRIES})")
                if now - self.last_hb > HEARTBEAT_S:
                    self.transport.write(self.adapter.heartbeat())
                    self.last_hb = now
                if self.conn["state"] == "connected":
                    self.process_outbox(pol)
            except _Handled:
                pass
            except Exception as e:  # noqa: BLE001 - unplugged mid-read etc.
                self.disconnect("disconnected", f"radio connection lost ({type(e).__name__})")
                self.backoff_until = now + 3
        # Batched SD writes: messages within MSG_SAVE_S of arriving, the rest
        # (nodes, activity - changes constantly) every STATE_SAVE_S.
        if self.msg_dirty and now - self.last_msg_save > MSG_SAVE_S:
            self.save_messages()
        if now - self.last_save > STATE_SAVE_S:
            self.prune_messages()
            self.save_state()
        if not self.hub:
            self.write_status(pol)


def main(argv=None):
    ap = argparse.ArgumentParser(description="PirateBox Mesh Communications")
    ap.add_argument("cmd", choices=["daemon", "discover", "status", "simulate"])
    ap.add_argument("protocol", nargs="?", default="meshtastic")
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--state-dir", default=STATE_DIR)
    ap.add_argument("--run-dir", default=RUN_DIR)
    ap.add_argument("--seconds", type=float, default=0)
    a = ap.parse_args(argv)
    if a.cmd == "discover":
        print(json.dumps(discover(), indent=2))
        return 0
    if a.cmd == "status":
        print(json.dumps(read_json(os.path.join(a.run_dir, "private.json"), {}), indent=2)[:20000])
        return 0
    if a.cmd == "simulate":
        # A self-contained demo against the mock radio in a scratch run dir.
        os.makedirs(a.data_dir, exist_ok=True)
        write_atomic(os.path.join(a.data_dir, "selection.json"), {"enabled": True, "protocol": f"mock-{a.protocol}"})
    stop = {"flag": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(flag=True))
    signal.signal(signal.SIGINT, lambda *_: stop.update(flag=True))
    t0 = time.time()
    if a.cmd == "daemon":
        # Several radios at once (MESH-DESIGN.md §21): one engine per radio.
        import piratebox_mesh_hub as hub_mod
        h = hub_mod.Hub(a.data_dir, a.state_dir, a.run_dir)
        h.log(f"starting (version {VERSION}, up to {hub_mod.MAX_LIVE} radios)")
        while not stop["flag"] and not (a.seconds and time.time() - t0 > a.seconds):
            try:
                h.tick()
            except Exception as e:  # noqa: BLE001 - never die on one bad tick
                h.log(f"tick error: {type(e).__name__}: {e}")
            time.sleep(0.5 if h.busy() else 3)
        h.stop()
        return 0
    m = Mesh(a.data_dir, a.state_dir, a.run_dir)
    m.log(f"starting (version {VERSION})")
    while not stop["flag"] and not (a.seconds and time.time() - t0 > a.seconds):
        try:
            m.tick()
        except Exception as e:  # noqa: BLE001 - never die on one bad tick
            m.log(f"tick error: {type(e).__name__}: {e}")
        time.sleep(0.5 if (m.transport or m.probe) else 3)
    m.disconnect("stopped")
    m.save_state(force=True)
    m.write_status(m.policy())
    return 0


if __name__ == "__main__":
    sys.exit(main())

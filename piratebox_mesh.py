#!/usr/bin/env python3
"""PirateBox Mesh Communications daemon (docs/MESH-DESIGN.md).

Bring-your-own-radio: an operator plugs a Meshtastic or MeshCore device into
USB, picks it on /admin/mesh.php, and PirateBox shows what the radio hears
and - only when the operator has switched it on and policy allows - sends
text messages through it.

Safety properties (tested in tools/test_mesh.py):
  * Never opens a serial port the operator has not selected. Discovery only
    reads /dev/serial/by-id names and USB descriptors from sysfs.
  * Never opens the ESP32-S3 supervisor's bridge (or any excluded serial),
    even if selected.
  * Opens the port exclusively, without toggling DTR/RTS where the OS
    allows, and sends only read/handshake requests and plain text. No
    configuration, channel, key, region, identity or firmware change can be
    produced (adapter allow-lists in piratebox_mesh_proto.py).
  * Every website-originated transmission passes piratebox_mesh_policy.decide()
    at the moment of sending; website transmission is OFF by default.
  * Secrets the radio volunteers (channel PSKs, full public keys, BLE PIN)
    are discarded at parse time.

Files:
  /var/www/html/data/mesh/{selection,policy,outbox}.json   operator/web side (read here)
  /var/lib/piratebox-mesh/state.json                       nodes, messages, tx records
  /run/piratebox-mesh/public.json   0644  what any visitor may see (policy-filtered)
  /run/piratebox-mesh/private.json  0640  everything, for the operator/guest pages (group www-data via setup)

CLI:  piratebox_mesh.py daemon | discover | simulate [meshtastic|meshcore] | status
"""
import argparse
import glob
import json
import os
import signal
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import piratebox_mesh_policy as policy_mod  # noqa: E402
import piratebox_mesh_proto as proto  # noqa: E402

VERSION = "1.0"
DATA_DIR = "/var/www/html/data/mesh"
STATE_DIR = "/var/lib/piratebox-mesh"
RUN_DIR = "/run/piratebox-mesh"
BY_ID = "/dev/serial/by-id"
# The ESP32-S3 hardware supervisor's USB bridge (piratebox_esp32_supervisor.py
# KNOWN_BRIDGE_SERIAL - equality is tested). Never opened by this daemon,
# whatever is selected. Both daemons also open ports with an exclusive lock,
# so neither can use a port the other holds.
EXCLUDED_SERIALS = {"5CBB028993"}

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

MAX_MESSAGES = 500
MAX_DIRECT = 200
MAX_NODES = 300
MAX_TX = 300
ACTIVITY_HOURS = 48
HEARTBEAT_S = 60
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
STATE_SAVE_S = 60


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


# ------------------------------------------------------------------ discovery
def _sysfs_usb(tty_name, sys_root="/sys"):
    """USB descriptor strings for /dev/<tty_name>, read from sysfs only."""
    dev = os.path.realpath(os.path.join(sys_root, "class/tty", tty_name, "device"))
    for _ in range(4):  # interface -> usb device
        if os.path.exists(os.path.join(dev, "idVendor")):
            break
        dev = os.path.dirname(dev)
    else:
        return {}

    def rd(n):
        try:
            with open(os.path.join(dev, n)) as f:
                return f.read(128).strip()
        except OSError:
            return None
    return {"vid": rd("idVendor"), "pid": rd("idProduct"), "serial": rd("serial"),
            "manufacturer": rd("manufacturer"), "product": rd("product")}


def hint_for(vid, pid):
    if not vid:
        return None
    return RADIO_HINTS.get(f"{vid}:{pid}") or RADIO_HINTS.get(f"{vid}:")


def discover(by_id=BY_ID, sys_root="/sys", excluded=EXCLUDED_SERIALS):
    """List USB serial devices without opening any of them."""
    out = []
    for link in sorted(glob.glob(os.path.join(by_id, "*"))):
        name = os.path.basename(link)
        tty = os.path.basename(os.path.realpath(link))
        usb = _sysfs_usb(tty, sys_root)
        serial = usb.get("serial") or ""
        reserved = any(x and (x == serial or x in name) for x in excluded)
        out.append({
            "id": name, "tty": tty, "vid": usb.get("vid"), "pid": usb.get("pid"),
            "serial": serial or None, "manufacturer": usb.get("manufacturer"), "product": usb.get("product"),
            "reserved": reserved,
            "reserved_reason": "ESP32-S3 hardware supervisor - never used for mesh" if reserved else None,
            "hint": None if reserved else hint_for(usb.get("vid"), usb.get("pid")),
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
class Mesh:
    def __init__(self, data_dir=DATA_DIR, state_dir=STATE_DIR, run_dir=RUN_DIR, by_id=BY_ID,
                 sys_root="/sys", clock=now_s, transport_factory=None, log=None):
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
        self.last_save = self.now()
        self.devices = []
        self.last_discover = 0.0
        self.inflight = {}  # radio ref -> outbox id

    # -- persistence
    def _load_state(self):
        st = read_json(os.path.join(self.state_dir, "state.json"), {}) or {}
        return {"nodes": st.get("nodes") or {}, "messages": st.get("messages") or [],
                "direct": st.get("direct") or [], "tx": st.get("tx") or {}, "history": st.get("history") or [],
                "stats": st.get("stats") or {"rx": 0, "tx_sent": 0, "tx_refused": 0, "connections": 0},
                # Anonymous activity per hour: {hour_epoch: [packets, messages, distinct_nodes]}
                "activity": st.get("activity") if isinstance(st.get("activity"), dict) else {}}

    def save_state(self, force=False):
        if not (self.dirty or force):
            return
        try:
            write_atomic(os.path.join(self.state_dir, "state.json"), self.state, 0o600)
            self.dirty = False
            self.last_save = self.now()
        except OSError as e:
            self.log(f"could not save state: {e}")

    def policy(self):
        return policy_mod.clean_policy(read_json(os.path.join(self.data_dir, "policy.json"), {}))

    def selection(self):
        sel = read_json(os.path.join(self.data_dir, "selection.json"), {}) or {}
        return sel if isinstance(sel, dict) and sel.get("enabled") else None

    # -- connection management
    def _default_transport(self, sel, dev):
        if sel["protocol"].startswith("mock-"):
            return MockTransport(sel["protocol"][5:])
        return SerialTransport(os.path.join(self.by_id, dev["id"]))

    def wanted_device(self, sel):
        """The selected device, if present and allowed. Never guesses."""
        if sel.get("protocol", "").startswith("mock-"):
            return {"id": "simulated", "serial": None, "reserved": False, "simulated": True}
        for d in self.devices:
            if d["id"] == sel.get("device"):
                if d["reserved"]:
                    return None
                if sel.get("serial") and d.get("serial") != sel["serial"]:
                    return None
                return d
        return None

    def set_conn(self, state, detail=None, device=None):
        if state != self.conn["state"]:
            self.log(f"radio {self.conn['state']} -> {state}" + (f" ({detail})" if detail else ""))
            self.conn = {"state": state, "since": int(self.now()), "detail": detail, "device": device}
        else:
            self.conn["detail"] = detail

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

    def connect(self, sel, dev):
        protocol = sel["protocol"].replace("mock-", "")
        if protocol not in proto.ADAPTERS:
            self.set_conn("error", f"unknown protocol {protocol}")
            return
        try:
            self.transport = self.transport_factory(sel, dev)
        except Exception as e:  # noqa: BLE001 - busy port, permissions, unplugged
            msg = f"could not open: {type(e).__name__}: {str(e)[:120]}"
            if "[Errno 1]" in str(e):
                # EPERM despite dialout: the unit's device allow-list was
                # resolved before this serial driver existed. Fixed for good by
                # /etc/modules-load.d/piratebox-mesh.conf; a running service
                # needs one restart (sudo ./setup_piratebox_mesh.sh).
                msg = ("could not open: blocked by the service sandbox (serial driver loaded after the "
                       "service started) - run: sudo ./setup_piratebox_mesh.sh")
            self.set_conn("error", msg)
            self.backoff_until = self.now() + self.backoff
            self.backoff = min(self.backoff * 2, 120)
            return
        self.adapter = proto.ADAPTERS[protocol]()
        self.identity, self.channels, self.radio = {"protocol": protocol}, {}, {}
        self.set_conn("connecting", None, {k: dev.get(k) for k in ("id", "vid", "pid", "product", "simulated")})
        try:
            for frame in self.adapter.handshake():
                self.transport.write(frame)
        except Exception as e:  # noqa: BLE001
            self.disconnect("error", f"handshake write failed: {e}")
            return
        self.last_hb = self.now()
        self.hs_at, self.hs_tries = self.now(), 1
        self.state["stats"]["connections"] = self.state["stats"].get("connections", 0) + 1
        self.backoff = 5

    # -- incoming
    def handle(self, ev):
        t = ev["type"]
        if t == "identity":
            self.identity.update({k: v for k, v in ev.items() if k != "type" and v is not None})
        elif t == "channel":
            self.channels[str(ev["index"])] = {"index": ev["index"], "name": ev["name"], "role": ev["role"]}
        elif t == "ready":
            if isinstance(self.adapter, proto.MeshCore) and "0" not in self.channels:
                # MeshCore channel 0 is the public channel. Other channels are not
                # listed (the only listing command returns channel secrets) - they
                # appear below as soon as a message is heard on them.
                self.channels["0"] = {"index": 0, "name": "Public", "role": "primary"}
            self.set_conn("connected", None, self.conn.get("device"))
        elif t == "rebooted":
            self.set_conn("connecting", "radio restarted itself")
            for frame in self.adapter.handshake():
                self.transport.write(frame)
        elif t == "radio":
            ev = _battery_flag(dict(ev))
            self.radio.update({k: v for k, v in ev.items() if k != "type" and v is not None})
        elif t == "more" and isinstance(self.adapter, proto.MeshCore):
            self.transport.write(self.adapter.sync_next())
        elif t == "node" and ev.get("node_id"):
            ev = _battery_flag(dict(ev))
            via = ev.pop("via", None)
            nodes = self.state["nodes"]
            n = nodes.get(ev["node_id"], {})
            n.update({k: v for k, v in ev.items() if k != "type" and v is not None})
            if via == "live":
                # Heard over the air while PirateBox was connected (PirateBox's
                # own clock), as opposed to an entry from the radio's stored
                # node list, whose last_heard may predate PirateBox entirely.
                n["heard_live"] = int(self.now())
                n.pop("pkt", None)
                self.note_activity(ev["node_id"])
            nodes[ev["node_id"]] = n
            if len(nodes) > MAX_NODES:
                for k in sorted(nodes, key=lambda k: nodes[k].get("last_heard") or 0)[:len(nodes) - MAX_NODES]:
                    del nodes[k]
            self.dirty = True
        elif t == "message" and ev.get("text"):
            if not ev.get("mine") and ev.get("from"):
                n = self.state["nodes"].setdefault(ev["from"], {"node_id": ev["from"], "kind": "node"})
                n["heard_live"] = int(self.now())
                self.note_activity(ev["from"], message=True)
            m = {k: v for k, v in ev.items() if k != "type"}
            m["proto"] = self.identity.get("protocol")
            ch = m.get("channel")
            if m["scope"] == "channel" and isinstance(ch, int) and str(ch) not in self.channels:
                self.channels[str(ch)] = {"index": ch, "name": f"Channel {ch}", "role": "observed"}
            key = "messages" if m["scope"] == "channel" else "direct"
            lst = self.state[key]
            if m.get("packet_id") and any(x.get("packet_id") == m["packet_id"] and x.get("from") == m.get("from") for x in lst[-50:]):
                return
            lst.append(m)
            del lst[:max(0, len(lst) - (MAX_MESSAGES if key == "messages" else MAX_DIRECT))]
            self.state["stats"]["rx"] = self.state["stats"].get("rx", 0) + 1
            self.dirty = True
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
        return {"connected": self.adapter is not None, "ready": self.conn["state"] == "connected",
                "channel_util": self.radio.get("channel_util"), "modem": self.identity.get("modem"),
                "max_text_bytes": caps.get("max_text_bytes", 0),
                "direct_messages": caps.get("direct_messages", False)}

    def process_outbox(self, pol):
        box = read_json(os.path.join(self.data_dir, "outbox.json"), {}) or {}
        now = self.now()
        rv = self.radio_view()
        for e in (box.get("items") or [])[:200]:
            if not isinstance(e, dict) or e.get("status") != "approved" or not isinstance(e.get("id"), str):
                continue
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
            key = "messages" if e.get("dest") is None else "direct"
            self.state[key].append({"scope": "channel" if key == "messages" else "direct",
                                    "channel": e.get("channel") or 0, "from": self.identity.get("node_id"),
                                    "to": e.get("dest"), "text": e["text"], "rx_time": int(now),
                                    "mine": True, "tx": e["id"], "proto": self.identity.get("protocol")})
            nbytes = len(e["text"].encode())
            self.state["history"] = [x for x in self.state["history"] if now - x["at"] < 7200] + [{
                "at": now, "kind": e["kind"], "principal": e.get("principal"),
                "hash": policy_mod.text_hash(e.get("channel"), e.get("dest"), e["text"]),
                "airtime": policy_mod.estimate_airtime(nbytes, rv.get("modem"))}]
            self.state["stats"]["tx_sent"] = self.state["stats"].get("tx_sent", 0) + 1
            return  # at most one transmission per tick; spacing rule handles the rest

    # -- status
    def status(self, pol):
        caps = dict(self.adapter.CAPABILITIES) if self.adapter else {}
        chans = sorted(self.channels.values(), key=lambda c: c["index"])
        base = {"schema": 1, "version": VERSION, "updated_at": int(self.now()),
                "connection": {k: self.conn[k] for k in ("state", "since", "detail")},
                "protocol": self.identity.get("protocol"), "capabilities": caps,
                "web_tx_enabled": pol["web_tx_enabled"], "policy": {k: pol[k] for k in (
                    "public_channels", "tx_channels", "show_nodes_public", "show_positions",
                    "show_identity_public", "moderation_enabled", "show_stats_public", "show_history_public",
                    "show_radio_settings_public", "show_channel_names_public", "show_node_ids_public",
                    "position_precision")},
                "limits": pol["limits"]}
        nodes = sorted(self.state["nodes"].values(), key=lambda n: -(n.get("last_heard") or 0))
        summary = self.activity_summary()
        private = base | {
            "activity": summary,
            "identity": self.identity, "device": self.conn.get("device"), "radio": self.radio,
            "channels": chans, "nodes": nodes[:MAX_NODES], "messages": self.state["messages"][-200:],
            "direct": self.state["direct"][-100:], "tx": self.state["tx"], "stats": self.state["stats"],
            "devices": self.devices,
        }
        pub_ch = set(pol["public_channels"])
        pub_nodes = []
        if pol["show_nodes_public"]:
            # Only nodes PirateBox itself heard over the air in the last 24 h -
            # never the radio's whole stored node list. "last_heard" here is
            # PirateBox's own observation time.
            now = int(self.now())
            live = [n for n in self.state["nodes"].values() if (n.get("heard_live") or 0) >= now - 86400]
            for n in sorted(live, key=lambda n: -n["heard_live"])[:100]:
                pub_nodes.append({"name": n.get("name"), "short": n.get("short"), "last_heard": n["heard_live"],
                                  "snr": n.get("snr"), "hops": n.get("hops"), "kind": n.get("kind")}
                                 | ({"node_id": n.get("node_id")} if pol["show_node_ids_public"] else {})
                                 | ({"position": policy_mod.public_position(n.get("position"), pol["position_precision"])}
                                    if pol["show_positions"] else {}))
        radio_pub = {}
        if pol["show_stats_public"]:
            radio_pub = {k: self.radio.get(k) for k in ("channel_util", "air_util_tx")}
            radio_pub["power"] = ("external" if self.radio.get("ext_power") else
                                  ("battery" if isinstance(self.radio.get("battery"), int) else None))
            if isinstance(self.radio.get("battery"), int) and not self.radio.get("ext_power"):
                radio_pub["battery"] = self.radio["battery"]
        public = base | {
            "identity": ({"name": self.identity.get("name"), "short": self.identity.get("short")}
                         if pol["show_identity_public"] else {}),
            "channels": [{"index": c["index"], "name": c["name"], "readable": c["index"] in pub_ch}
                         for c in chans if c["index"] in pub_ch or pol["show_channel_names_public"]],
            "nodes": pub_nodes,
            "activity": ({k: v for k, v in summary.items() if k != "history"} if pol["show_stats_public"] else {})
                        | ({"history": summary["history"]} if pol["show_history_public"] else {}),
            "radio_settings": ({"region": self.identity.get("region"), "modem": self.identity.get("modem")}
                               if pol["show_radio_settings_public"] else {}),
            "messages": [{k: m.get(k) for k in ("channel", "from", "text", "rx_time", "snr", "hops", "mine")}
                         | {"from": self.display_name(m.get("from"))}
                         for m in self.state["messages"][-150:] if m.get("channel") in pub_ch],
            "radio": radio_pub,
            # Delivery states by random outbox id, so a sender can follow their own
            # message without access to private.json. No text or recipients.
            "tx": {k: {f: v.get(f) for f in ("state", "detail", "at")} for k, v in self.state["tx"].items()},
        }
        return public, private

    # -- anonymous activity (counts only)
    def note_activity(self, node_id, message=False):
        now = int(self.now())
        hour = str(now - now % 3600)
        act = self.state["activity"]
        row = act.setdefault(hour, [0, 0, 0])
        seen = getattr(self, "_hour_nodes", None)
        if not seen or seen[0] != hour:
            # (re)seed from heard_live so a restart mid-hour does not recount
            seen = (hour, {k for k, n in self.state["nodes"].items() if (n.get("heard_live") or 0) >= int(hour)})
            seen[1].discard(node_id)
            self._hour_nodes = seen
        row[0] += 1
        if message:
            row[1] += 1
        if node_id not in seen[1]:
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
            "history": [[h, *(act.get(str(h)) or [0, 0, 0])] for h in range(hour0 - 23 * 3600, hour0 + 1, 3600)],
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
        if now - self.last_discover >= DISCOVER_S or not self.transport:
            self.devices = discover(self.by_id, self.sys_root)
            self.last_discover = now
        sel = self.selection()
        if not sel:
            if self.transport:
                self.disconnect("no_radio", "radio deselected by operator")
            elif self.conn["state"] != "no_radio":
                self.set_conn("no_radio")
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
                        self.disconnect("error", "radio did not answer the configuration request "
                                        "(wrong protocol selected, or the radio is busy/in another mode)")
                        self.backoff_until = now + 60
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
        if now - self.last_save > STATE_SAVE_S:
            self.save_state()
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
    m = Mesh(a.data_dir, a.state_dir, a.run_dir)
    stop = {"flag": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(flag=True))
    signal.signal(signal.SIGINT, lambda *_: stop.update(flag=True))
    m.log(f"starting (version {VERSION})")
    t0 = time.time()
    while not stop["flag"] and not (a.seconds and time.time() - t0 > a.seconds):
        try:
            m.tick()
        except Exception as e:  # noqa: BLE001 - never die on one bad tick
            m.log(f"tick error: {type(e).__name__}: {e}")
        time.sleep(0.5 if m.transport else 3)
    m.disconnect("stopped")
    m.save_state(force=True)
    m.write_status(m.policy())
    return 0


if __name__ == "__main__":
    sys.exit(main())

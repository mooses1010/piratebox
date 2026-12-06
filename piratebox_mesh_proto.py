"""PirateBox Mesh - protocol adapters (docs/MESH-DESIGN.md §3-4).

Stdlib only (no meshtastic/protobuf packages): a minimal protobuf wire codec
for the handful of Meshtastic messages PirateBox reads, and the MeshCore
companion-radio binary protocol. Both adapters translate the radio's own
stream into one common event model and can build exactly two kinds of
outbound frames:

  * read/handshake requests (Meshtastic want_config/heartbeat; MeshCore
    app-start, device query, get-contacts, sync-next-message), and
  * a text message (channel broadcast, or a direct message where the
    protocol supports it).

Nothing that changes radio configuration, channels, keys, identity, region,
position, firmware or that reboots/resets the device can be produced: every
outbound frame goes through `_guard()`, which refuses anything outside an
explicit allow-list (tested). Secrets the radio volunteers (Meshtastic
channel PSKs, MeshCore full public keys) are dropped at parse time and never
reach PirateBox's state.

STATUS: written from the published protocol definitions (Meshtastic
mesh.proto field numbers; MeshCore Companion-Radio-Protocol wiki) and tested
against encoded fixtures and the mock radio. NOT yet validated against a
real radio.
"""
import hashlib
import struct
import time

# --------------------------------------------------------------------------
# Common event model
#   {"type": "identity", "node_id", "name", "short", "firmware", "model", "region", "modem"}
#   {"type": "channel", "index", "name", "role", "key"}   (no keys, ever: "key" is only
#       a CLASS - "default" (the protocol's well-known public key), "simple"
#       (another well-known Meshtastic key), "hashtag" (MeshCore key derived from
#       the channel name), "none" (unencrypted) or "custom" (a real secret).
#       The key bytes are compared and dropped inside the parser.)
#   {"type": "node", "node_id", "name", "short", "snr", "rssi", "hops", "last_heard",
#    "via": "radio_db" (the radio's stored node list) | "live" (a packet heard now),
#                    "battery", "voltage", "position": {"lat","lon"}|None, "kind"}
#   {"type": "message", "scope": "channel"|"direct", "channel", "from", "to", "text",
#                       "rx_time", "snr", "rssi", "hops", "packet_id", "mine": bool,
#                       "route": "direct"|"relayed"|"mqtt"|None, "relay": last byte of the relayer}
#   {"type": "radio", "channel_util", "air_util_tx", "battery", "voltage", "queue_free"}
#   {"type": "tx", "ref": <radio-side id>, "state": "accepted"|"acknowledged"|"failed", "detail"}
#   {"type": "ready"}  (initial configuration download finished)
# --------------------------------------------------------------------------


# Bytes a probe must never contain (docs/MESH-DESIGN.md §13): '<' / '>' start
# MeshCore frames, CR / LF would make a line-oriented console (MeshCore
# repeater/room-server CLI, AT-command devices) execute what it has buffered.
PROBE_UNSAFE = frozenset(b"<>\r\n\xc0")
# Byte pairs that start a command in other common serial protocols:
# u-blox UBX (B5 62), Hayes modem "AT", Arduino STK500 sync "0 ".
PROBE_UNSAFE_SEQ = (b"\xb5\x62", b"AT", b"at", b"aT", b"At", b"0 ")


def probe_safe(frames):
    """True when the Meshtastic identification bytes avoid every framing or
    command start we know of in other serial firmware (MeshCore '<', line
    consoles CR/LF, SLIP 0xC0 used by ESP ROM loaders, UBX, AT, STK500).
    This lowers risk; it cannot prove that arbitrary firmware ignores them."""
    joined = b"".join(frames)
    return not (set(joined) & PROBE_UNSAFE) and not any(q in joined for q in PROBE_UNSAFE_SEQ)


class ProtocolError(Exception):
    pass


class Refused(Exception):
    """An outbound frame outside the read/text allow-list."""


# ========================================================================== protobuf
def _varint(b, i):
    r = s = 0
    while True:
        if i >= len(b):
            raise ProtocolError("truncated varint")
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        if not c & 0x80:
            return r, i
        s += 7
        if s > 63:
            raise ProtocolError("varint too long")


def pb_decode(b):
    """-> {field: [values]}; length-delimited values stay bytes."""
    out = {}
    i = 0
    n = len(b)
    while i < n:
        key, i = _varint(b, i)
        f, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _varint(b, i)
        elif wt == 1:
            if i + 8 > n:
                raise ProtocolError("truncated fixed64")
            v = b[i:i + 8]
            i += 8
        elif wt == 2:
            ln, i = _varint(b, i)
            if i + ln > n:
                raise ProtocolError("truncated bytes")
            v = b[i:i + ln]
            i += ln
        elif wt == 5:
            if i + 4 > n:
                raise ProtocolError("truncated fixed32")
            v = b[i:i + 4]
            i += 4
        else:
            raise ProtocolError(f"wire type {wt}")
        out.setdefault(f, []).append(v)
    return out


def _enc_varint(v):
    v &= (1 << 64) - 1
    out = bytearray()
    while True:
        c = v & 0x7F
        v >>= 7
        if v:
            out.append(c | 0x80)
        else:
            out.append(c)
            return bytes(out)


def pb_field(f, v, kind=None):
    if kind is None:
        kind = "bytes" if isinstance(v, (bytes, bytearray, str)) else "varint"
    if kind == "varint":
        return _enc_varint(f << 3) + _enc_varint(int(v))
    if kind == "bytes":
        v = v.encode() if isinstance(v, str) else bytes(v)
        return _enc_varint(f << 3 | 2) + _enc_varint(len(v)) + v
    if kind == "fixed32":
        return _enc_varint(f << 3 | 5) + struct.pack("<I", int(v) & 0xFFFFFFFF)
    if kind == "float":
        return _enc_varint(f << 3 | 5) + struct.pack("<f", float(v))
    raise ValueError(kind)


def _one(d, f, default=None):
    v = d.get(f)
    return v[-1] if v else default


def _u32(v):
    return struct.unpack("<I", v)[0] if isinstance(v, (bytes, bytearray)) and len(v) == 4 else v


def _f32(v):
    return round(struct.unpack("<f", v)[0], 2) if isinstance(v, (bytes, bytearray)) and len(v) == 4 else None


def _i32(v):
    if v is None:
        return None
    v &= 0xFFFFFFFFFFFFFFFF
    return v - (1 << 64) if v >= 1 << 63 else v


def _str(v, limit=64):
    if not isinstance(v, (bytes, bytearray)):
        return None
    s = bytes(v).decode("utf-8", "replace")
    s = "".join(ch for ch in s if ch >= " " or ch in "\n\t")
    return s[:limit]


def node_hex(n):
    return None if n is None else "!%08x" % (int(n) & 0xFFFFFFFF)


# ========================================================================== Meshtastic
MT_START1, MT_START2 = 0x94, 0xC3
MT_MAX = 512
MT_BROADCAST = 0xFFFFFFFF
PORT_TEXT, PORT_POSITION, PORT_NODEINFO, PORT_ROUTING, PORT_TELEMETRY = 1, 3, 4, 5, 67
MT_REGIONS = {0: "UNSET", 1: "US", 2: "EU_433", 3: "EU_868", 4: "CN", 5: "JP", 6: "ANZ", 7: "KR", 8: "TW",
              9: "RU", 10: "IN", 11: "NZ_865", 12: "TH", 13: "LORA_24", 14: "UA_433", 15: "UA_868",
              16: "MY_433", 17: "MY_919", 18: "SG_923"}
MT_PRESETS = {0: "LongFast", 1: "LongSlow", 2: "VeryLongSlow", 3: "MediumSlow", 4: "MediumFast",
              5: "ShortSlow", 6: "ShortFast", 7: "LongModerate", 8: "ShortTurbo"}
MT_ROLES = {0: "disabled", 1: "primary", 2: "secondary"}
# Device roles (User.role). Hardware models are shown as the raw code plus a
# name only for a few codes verified against meshtastic/protobufs mesh.proto.
MT_NODE_ROLES = {0: "client", 1: "client (muted)", 2: "router", 3: "router+client", 4: "repeater", 5: "tracker",
                 6: "sensor", 7: "TAK", 8: "client (hidden)", 9: "lost and found", 10: "TAK tracker", 11: "router (late)"}
MT_HW = {4: "T-Beam", 7: "T-Echo", 9: "RAK4631", 43: "Heltec V3", 50: "T-Deck"}
MT_ROUTING_ERR = {0: None, 1: "no route", 2: "got NAK", 3: "timeout", 4: "no interface", 5: "max retransmit",
                  6: "no channel", 7: "too large", 8: "no response", 9: "duty cycle limit",
                  32: "bad request", 33: "not authorized", 34: "PKI failed", 35: "PKI unknown pubkey"}


class Meshtastic:
    """Meshtastic serial API ("protobuf over serial": 0x94 0xC3 len16be pb)."""
    protocol = "meshtastic"
    CAPABILITIES = {
        "channels": True, "channel_messages": True, "direct_messages": True,
        "nodes": True, "snr": True, "rssi": True, "hops": True, "position": True,
        "battery": True, "channel_utilization": True, "delivery_ack": True,
        "max_text_bytes": 200,
    }
    # Outbound allow-list: ToRadio fields we may set, and Data portnums we may send.
    ALLOWED_TORADIO = {3, 7}          # want_config_id, heartbeat
    ALLOWED_PORTS = {PORT_TEXT}

    def __init__(self, now=time.time):
        self.buf = bytearray()
        self.now = now
        self.my_num = None
        self.config_id = None
        self.ready = False

    # -- framing
    @staticmethod
    def frame(pb):
        if len(pb) > MT_MAX:
            raise ProtocolError("frame too large")
        return bytes([MT_START1, MT_START2, len(pb) >> 8, len(pb) & 0xFF]) + pb

    def _guard(self, pb):
        d = pb_decode(pb)
        if not set(d) or not set(d) <= (self.ALLOWED_TORADIO | {1}):
            raise Refused(f"ToRadio fields {sorted(d)} not allowed")
        if 1 in d:  # packet: only text, never admin/config/position ports
            pkt = pb_decode(d[1][0])
            data = pb_decode(_one(pkt, 4, b""))
            if _one(data, 1) not in self.ALLOWED_PORTS or 5 in pkt:
                raise Refused("only plain text packets may be sent")
        return self.frame(pb)

    def handshake(self, nonce=None):
        """Wake sequence + want_config. Doubles as the identification probe:
        the nonce is chosen so the frame contains no PROBE_UNSAFE byte, so a
        MeshCore radio (frames start with '<') or a line-oriented console (no
        CR/LF ever arrives) cannot interpret it as a command."""
        cid = nonce if nonce is not None else int(self.now()) & 0x7FFFFFFF
        frame = self._guard(pb_field(3, cid))
        wake = bytes([MT_START2]) * 32  # documented wake sequence; ignored by an awake radio
        while nonce is None and not probe_safe([wake, frame]):
            cid = (cid * 1103515245 + 12345) & 0x7FFFFFFF
            frame = self._guard(pb_field(3, cid))
        self.config_id = cid
        return [wake, frame]

    def heartbeat(self):
        return self._guard(pb_field(7, b"", "bytes"))

    def text_frame(self, text, channel=0, dest=None, packet_id=None, want_ack=True):
        payload = text.encode("utf-8")
        if len(payload) > self.CAPABILITIES["max_text_bytes"]:
            raise ProtocolError("text too long")
        pid = packet_id if packet_id is not None else (int(self.now() * 1000) & 0x7FFFFFFF) | 1
        data = pb_field(1, PORT_TEXT) + pb_field(2, payload, "bytes")
        to = MT_BROADCAST if dest is None else int(str(dest).lstrip("!"), 16)
        pkt = (pb_field(2, to, "fixed32") + pb_field(3, int(channel)) + pb_field(4, data, "bytes")
               + pb_field(6, pid, "fixed32") + pb_field(10, 1 if want_ack else 0))
        return pid, self._guard(pb_field(1, pkt, "bytes"))

    # -- parsing
    def feed(self, chunk):
        """Bytes from the radio -> list of events. Non-frame bytes (debug log
        text the firmware prints on the same port) are skipped."""
        self.buf += chunk
        events = []
        while True:
            i = self.buf.find(bytes([MT_START1, MT_START2]))
            if i < 0:
                del self.buf[:max(0, len(self.buf) - 1)]
                return events
            if i:
                del self.buf[:i]
            if len(self.buf) < 4:
                return events
            ln = (self.buf[2] << 8) | self.buf[3]
            if ln > MT_MAX:
                del self.buf[:1]
                continue
            if len(self.buf) < 4 + ln:
                return events
            pb = bytes(self.buf[4:4 + ln])
            del self.buf[:4 + ln]
            try:
                events.extend(self.from_radio(pb))
            except ProtocolError:
                continue
        return events

    def from_radio(self, pb):
        d = pb_decode(pb)
        ev = []
        if 3 in d:  # my_info
            mi = pb_decode(d[3][-1])
            self.my_num = _one(mi, 1)
            ev.append({"type": "identity", "node_id": node_hex(self.my_num)})
        if 4 in d:
            ev.extend(self._node_info(pb_decode(d[4][-1])))
        if 13 in d:  # metadata
            md = pb_decode(d[13][-1])
            ev.append({"type": "identity", "firmware": _str(_one(md, 1), 32)})
        if 5 in d:  # config: only LoRa region/preset are read, for display
            cf = pb_decode(d[5][-1])
            if 6 in cf:
                lo = pb_decode(cf[6][-1])
                ev.append({"type": "identity", "region": MT_REGIONS.get(_one(lo, 7, 0), "?"),
                           "modem": MT_PRESETS.get(_one(lo, 2, 0), "custom") if _one(lo, 1, 0) else "custom",
                           "tx_enabled": bool(_one(lo, 9, 1))})
        if 10 in d:  # channel - name, role and the CLASS of its key (never the key)
            ch = pb_decode(d[10][-1])
            st = pb_decode(_one(ch, 2, b""))
            role = MT_ROLES.get(_one(ch, 3, 0), "?")
            if role != "disabled":
                ev.append({"type": "channel", "index": _one(ch, 1, 0), "name": _str(_one(st, 3)) or "",
                           "role": role, "key": self.key_class(_one(st, 2, b""))})
            del st, ch
        if 11 in d:  # queueStatus
            q = pb_decode(d[11][-1])
            res, pid = _i32(_one(q, 1, 0)), _one(q, 4)
            ev.append({"type": "radio", "queue_free": _one(q, 2)})
            if pid:
                ev.append({"type": "tx", "ref": pid, "state": "accepted" if res == 0 else "failed",
                           "detail": None if res == 0 else f"radio queue error {res}"})
        if 7 in d and _one(d, 7) == self.config_id:
            self.ready = True
            ev.append({"type": "ready"})
        if 8 in d:
            ev.append({"type": "rebooted"})
        if 2 in d:
            ev.extend(self._packet(pb_decode(d[2][-1])))
        return ev

    @staticmethod
    def key_class(psk):
        """Meshtastic ChannelSettings.psk -> class only. Per channel.proto:
        empty or 0x00 = no encryption; 0x01 = the default (public) key;
        0x02-0x0A = the other well-known 'simpleN' keys; 16/32 bytes = a
        real secret. The bytes are not returned or stored."""
        psk = bytes(psk or b"")
        if len(psk) == 0 or psk == b"\0":
            return "none"
        if len(psk) == 1:
            return "default" if psk[0] == 1 else "simple"
        return "custom"

    def _user(self, u):
        # Never read: macaddr (4), public_key (8).
        hw = _one(u, 5)
        return {"name": _str(_one(u, 2), 40), "short": _str(_one(u, 3), 8), "user_id": _str(_one(u, 1), 16),
                "hw_model": (MT_HW.get(hw) or f"code {hw}") if hw else None,
                "role": MT_NODE_ROLES.get(_one(u, 7, 0), None) if 2 in u else None}

    @staticmethod
    def _position(pos):
        if 1 in pos and 2 in pos:
            lat, lon = _u32(_one(pos, 1)), _u32(_one(pos, 2))
            lat = (lat - (1 << 32) if lat >= 1 << 31 else lat) / 1e7
            lon = (lon - (1 << 32) if lon >= 1 << 31 else lon) / 1e7
            if (lat or lon) and -90 <= lat <= 90 and -180 <= lon <= 180:
                return {"lat": round(lat, 5), "lon": round(lon, 5)}
        return None

    def _node_info(self, ni):
        num = _one(ni, 1)
        u = self._user(pb_decode(_one(ni, 2, b"")))
        dm = pb_decode(_one(ni, 6, b""))
        position = self._position(pb_decode(_one(ni, 3, b"")))
        ev = [{"type": "node", "node_id": node_hex(num), "name": u["name"], "short": u["short"],
               "hw_model": u["hw_model"], "role": u["role"], "via_mqtt": bool(_one(ni, 8, 0)) or None,
               "snr": _f32(_one(ni, 4)), "rssi": None, "hops": _one(ni, 9),
               "last_heard": _u32(_one(ni, 5)), "battery": _one(dm, 1), "voltage": _f32(_one(dm, 2)),
               "position": position, "kind": "node", "via": "radio_db"}]
        if num is not None and num == self.my_num:
            ev.append({"type": "identity", "name": u["name"], "short": u["short"]})
            ev.append({"type": "radio", "channel_util": _f32(_one(dm, 3)), "air_util_tx": _f32(_one(dm, 4)),
                       "battery": _one(dm, 1), "voltage": _f32(_one(dm, 2))})
        return ev

    def _packet(self, p):
        frm, to = _u32(_one(p, 1)), _u32(_one(p, 2))
        if 4 not in p:
            return []  # encrypted for a channel this radio cannot read: nothing to show
        data = pb_decode(_one(p, 4))
        port = _one(data, 1)
        hop_start, hop_limit = _one(p, 15), _one(p, 9)
        hops = (hop_start - hop_limit) if hop_start is not None and hop_limit is not None else None
        mqtt = bool(_one(p, 14, 0))
        route = "mqtt" if mqtt else (None if hops is None else ("direct" if hops == 0 else "relayed"))
        relay = _one(p, 19)
        # rx_time: PirateBox's own clock (the radio's clock may be unset).
        common = {"snr": _f32(_one(p, 8)), "rssi": _i32(_one(p, 12)), "hops": hops, "route": route,
                  "relay": f"{relay & 0xFF:02x}" if relay and route == "relayed" else None,
                  "rx_time": int(self.now())}
        if port == PORT_TEXT:
            return [{"type": "message", "scope": "channel" if to == MT_BROADCAST else "direct",
                     "channel": _one(p, 3, 0), "from": node_hex(frm), "to": node_hex(to),
                     "text": _str(_one(data, 2), 500), "packet_id": _u32(_one(p, 6)),
                     "mine": frm is not None and frm == self.my_num} | common]
        if port == PORT_ROUTING:
            req = _u32(_one(data, 6))
            r = pb_decode(_one(data, 2, b""))
            err = _one(r, 3, 0)
            if req:
                if err:
                    return [{"type": "tx", "ref": req, "state": "failed", "detail": MT_ROUTING_ERR.get(err, f"error {err}")}]
                # Ack from ourselves = a neighbour was heard relaying (implicit ack);
                # from someone else = the addressee acknowledged.
                via = "relayed by the mesh" if frm == self.my_num else "acknowledged by recipient"
                return [{"type": "tx", "ref": req, "state": "acknowledged", "detail": via}]
            return []
        if port == PORT_NODEINFO and frm is not None:
            u = self._user(pb_decode(_one(data, 2, b"")))
            return [{"type": "node", "node_id": node_hex(frm), "name": u["name"], "short": u["short"],
                     "hw_model": u["hw_model"], "role": u["role"], "route": route,
                     "last_heard": common["rx_time"], "snr": common["snr"], "rssi": common["rssi"],
                     "hops": hops, "kind": "node", "via": "live"}]
        if port == PORT_POSITION and frm is not None:
            pos = self._position(pb_decode(_one(data, 2, b"")))
            return [{"type": "node", "node_id": node_hex(frm), "last_heard": common["rx_time"],
                     "snr": common["snr"], "rssi": common["rssi"], "hops": hops, "kind": "node", "via": "live", "route": route,
                     "position": pos, "pkt": "position"}]
        if port == PORT_TELEMETRY and frm is not None:
            tm = pb_decode(_one(data, 2, b""))
            dm = pb_decode(_one(tm, 2, b""))     # device_metrics only; environment etc. ignored
            ev = [{"type": "node", "node_id": node_hex(frm), "last_heard": common["rx_time"],
                   "snr": common["snr"], "rssi": common["rssi"], "hops": hops, "kind": "node", "via": "live",
                   "route": route, "battery": _one(dm, 1), "voltage": _f32(_one(dm, 2)), "pkt": "telemetry"}]
            if frm == self.my_num and dm:
                ev.append({"type": "radio", "channel_util": _f32(_one(dm, 3)), "air_util_tx": _f32(_one(dm, 4)),
                           "battery": _one(dm, 1), "voltage": _f32(_one(dm, 2))})
            return ev
        if frm is not None:  # anything else: just "heard from"
            return [{"type": "node", "node_id": node_hex(frm), "last_heard": common["rx_time"],
                     "snr": common["snr"], "rssi": common["rssi"], "hops": hops, "kind": "node", "via": "live",
                     "route": route}]
        return []


# ========================================================================== MeshCore
MC_TO_RADIO, MC_FROM_RADIO = 0x3C, 0x3E  # '<' app->radio, '>' radio->app
MC_MAX = 300
CMD_APP_START, CMD_SEND_TXT_MSG, CMD_SEND_CHANNEL_TXT_MSG, CMD_GET_CONTACTS = 1, 2, 3, 4
CMD_SYNC_NEXT_MESSAGE, CMD_GET_BATT_AND_STORAGE, CMD_DEVICE_QUERY, CMD_GET_CHANNEL = 10, 20, 22, 0x1F
RESP_CHANNEL_INFO = 0x12
# docs.meshcore.io/companion_protocol: "The built-in public channel uses the
# well-known key izOH6cXN6mrJ5e26oRXNcg==". Compared, never stored.
MC_PUBLIC_KEY = bytes.fromhex("8b3387e9c5cdea6ac9e5edbaa115cd72")
RESP_OK, RESP_ERR, RESP_CONTACTS_START, RESP_CONTACT, RESP_END_CONTACTS = 0, 1, 2, 3, 4
RESP_SELF_INFO, RESP_SENT, RESP_CONTACT_MSG, RESP_CHANNEL_MSG, RESP_NO_MORE = 5, 6, 7, 8, 10
RESP_BATT, RESP_DEVICE_INFO, RESP_CONTACT_MSG_V3, RESP_CHANNEL_MSG_V3 = 12, 13, 16, 17
PUSH_ADVERT, PUSH_PATH_UPDATED, PUSH_SEND_CONFIRMED, PUSH_MSG_WAITING, PUSH_NEW_ADVERT = 0x80, 0x81, 0x82, 0x83, 0x8A
MC_ADV_TYPES = {0: "none", 1: "chat", 2: "repeater", 3: "room"}


def _cstr(b, limit=40):
    return _str(bytes(b).split(b"\0", 1)[0], limit)


class MeshCore:
    """MeshCore companion-radio serial protocol."""
    protocol = "meshcore"
    CAPABILITIES = {
        "channels": True, "channel_messages": True, "direct_messages": True,
        "nodes": True, "snr": True, "rssi": False, "hops": True, "position": True,
        "battery": True, "channel_utilization": False, "delivery_ack": True,  # direct messages only
        "max_text_bytes": 130,
    }
    ALLOWED_CMDS = {CMD_APP_START, CMD_DEVICE_QUERY, CMD_GET_CONTACTS, CMD_SYNC_NEXT_MESSAGE,
                    CMD_GET_BATT_AND_STORAGE, CMD_GET_CHANNEL, CMD_SEND_TXT_MSG, CMD_SEND_CHANNEL_TXT_MSG}

    def __init__(self, now=time.time):
        self.buf = bytearray()
        self.now = now
        self.ready = False
        self.self_name = ""
        self.pending_sent = []   # our local refs awaiting RESP_SENT, in order
        self.max_channels = 0
        self.channels_asked = False

    def _guard(self, payload):
        if not payload or payload[0] not in self.ALLOWED_CMDS:
            raise Refused(f"MeshCore command {payload[:1].hex() if payload else '-'} not allowed")
        if payload[0] in (CMD_SEND_TXT_MSG, CMD_SEND_CHANNEL_TXT_MSG) and payload[1] != 0:
            raise Refused("only plain text (TXT_TYPE_PLAIN) may be sent - never CLI commands")
        if len(payload) > MC_MAX:
            raise ProtocolError("frame too large")
        return bytes([MC_TO_RADIO]) + struct.pack("<H", len(payload)) + payload

    def handshake(self, nonce=None):
        return [self._guard(bytes([CMD_APP_START, 1]) + b"\0" * 6 + b"PirateBox"),
                self._guard(bytes([CMD_DEVICE_QUERY, 3])),
                self._guard(bytes([CMD_GET_CONTACTS])),
                self._guard(bytes([CMD_SYNC_NEXT_MESSAGE]))]

    def probe(self):
        """Identification probe: DEVICE_QUERY only (read-only; contains no
        PROBE_UNSAFE byte other than its own '<' frame start, which only a
        MeshCore companion interprets)."""
        return [self._guard(bytes([CMD_DEVICE_QUERY, 3]))]

    def channel_requests(self):
        """Read-only channel listing, once, after DEVICE_INFO said how many."""
        if self.channels_asked or not self.max_channels:
            return []
        self.channels_asked = True
        return [self._guard(bytes([CMD_GET_CHANNEL, i])) for i in range(min(self.max_channels, 16))]

    @staticmethod
    def key_class(name, secret):
        secret = bytes(secret)
        if secret == MC_PUBLIC_KEY:
            return "default"
        if not any(secret):
            return "none"
        if name.startswith("#") and hashlib.sha256(name.encode()).digest()[:16] == secret:
            return "hashtag"
        return "custom"

    def heartbeat(self):
        return self._guard(bytes([CMD_GET_BATT_AND_STORAGE]))

    def sync_next(self):
        return self._guard(bytes([CMD_SYNC_NEXT_MESSAGE]))

    def text_frame(self, text, channel=0, dest=None, packet_id=None, want_ack=True):
        payload = text.encode("utf-8")
        limit = self.CAPABILITIES["max_text_bytes"]
        if dest is None:
            limit = min(limit, 160 - len(self.self_name.encode()) - 2)
        if len(payload) > limit:
            raise ProtocolError("text too long")
        ts = struct.pack("<I", int(self.now()) & 0xFFFFFFFF)
        if dest is None:
            frame = self._guard(bytes([CMD_SEND_CHANNEL_TXT_MSG, 0, int(channel) & 0xFF]) + ts + payload)
        else:
            prefix = bytes.fromhex(str(dest))
            if len(prefix) != 6:
                raise ProtocolError("direct messages need a 6-byte contact prefix")
            frame = self._guard(bytes([CMD_SEND_TXT_MSG, 0, 0]) + ts + prefix + payload)
        ref = packet_id if packet_id is not None else int(self.now() * 1000) & 0x7FFFFFFF
        self.pending_sent.append(ref)
        return ref, frame

    def feed(self, chunk):
        self.buf += chunk
        events = []
        while True:
            i = self.buf.find(bytes([MC_FROM_RADIO]))
            if i < 0:
                self.buf.clear()
                return events
            if i:
                del self.buf[:i]
            if len(self.buf) < 3:
                return events
            ln = struct.unpack("<H", self.buf[1:3])[0]
            if ln == 0 or ln > MC_MAX:
                del self.buf[:1]
                continue
            if len(self.buf) < 3 + ln:
                return events
            payload = bytes(self.buf[3:3 + ln])
            del self.buf[:3 + ln]
            try:
                events.extend(self.from_radio(payload))
            except (ProtocolError, struct.error, IndexError, ValueError):
                continue
        return events

    def from_radio(self, p):
        code = p[0]
        if code == RESP_SELF_INFO and len(p) >= 58:
            # type, tx_power, max_tx, pubkey(32) [never kept], lat, lon, 4 flag bytes, freq, bw, sf, cr, name
            lat, lon = struct.unpack("<ii", p[36:44])
            freq, bw = struct.unpack("<II", p[48:56])
            sf, cr = p[56], p[57]
            self.self_name = _str(p[58:], 40) or ""
            return [{"type": "identity", "node_id": p[4:10].hex(), "name": self.self_name,
                     "modem": f"{freq / 1000:.3f} MHz BW{bw / 1000:g} SF{sf} CR{cr}",
                     "tx_power_dbm": p[2] if p[2] < 128 else p[2] - 256}]
        if code == RESP_DEVICE_INFO and len(p) >= 80:
            # code, fw_ver, max_contacts/2, max_channels, ble_pin(4) [never kept],
            # build date(12), model(40), semantic version(20)
            if p[1] >= 3:
                self.max_channels = p[3]
            return [{"type": "identity", "firmware": _cstr(p[60:80], 20) or f"v{p[1]}",
                     "build_date": _cstr(p[8:20], 12), "model": _cstr(p[20:60], 40)},
                    {"type": "channels_known"}]
        if code == RESP_CHANNEL_INFO and len(p) >= 50:
            # idx, name(32), secret(16) -> name + key CLASS; the secret is dropped here.
            name = _cstr(p[2:34], 32)
            cls = self.key_class(name, p[34:50])
            if not name and cls == "none":
                return []  # empty slot
            return [{"type": "channel", "index": p[1], "name": name, "role": "primary" if p[1] == 0 else "secondary",
                     "key": cls}]
        if code in (RESP_CONTACT, PUSH_NEW_ADVERT) and len(p) >= 148:
            # pubkey(32) -> only a 6-byte prefix is kept (enough to address a DM)
            name = _cstr(p[100:132], 32)
            last_adv, lat, lon = struct.unpack("<Iii", p[132:144])
            path_len = p[35] if p[35] < 128 else -1
            pos = {"lat": round(lat / 1e6, 5), "lon": round(lon / 1e6, 5)} if (lat or lon) else None
            return [{"type": "node", "node_id": p[1:7].hex(), "name": name, "short": None, "snr": None,
                     "rssi": None, "hops": None if path_len < 0 else path_len, "last_heard": last_adv,
                     "position": pos, "kind": MC_ADV_TYPES.get(p[33], "node"),
                     "via": "radio_db" if code == RESP_CONTACT else "live"}]
        if code == RESP_END_CONTACTS:
            self.ready = True
            return [{"type": "ready"}]
        if code in (RESP_CONTACT_MSG, RESP_CONTACT_MSG_V3):
            o = 4 if code == RESP_CONTACT_MSG_V3 else 1
            snr = (struct.unpack("b", p[1:2])[0] / 4) if code == RESP_CONTACT_MSG_V3 else None
            prefix, path_len, txt_type = p[o:o + 6].hex(), p[o + 6], p[o + 7]
            ts = struct.unpack("<I", p[o + 8:o + 12])[0]
            ev = [{"type": "message", "scope": "direct", "channel": None, "from": prefix, "to": "self",
                   "text": _str(p[o + 12:], 500) if txt_type != 1 else None, "rx_time": int(self.now()),
                   "sent_time": ts, "snr": snr, "rssi": None, "hops": None if path_len == 0xFF else path_len,
                   "packet_id": None, "mine": False}]
            return [e for e in ev if e["text"]] + [{"type": "more"}]
        if code in (RESP_CHANNEL_MSG, RESP_CHANNEL_MSG_V3):
            o = 4 if code == RESP_CHANNEL_MSG_V3 else 1
            snr = (struct.unpack("b", p[1:2])[0] / 4) if code == RESP_CHANNEL_MSG_V3 else None
            ch, path_len, txt_type = p[o], p[o + 1], p[o + 2]
            ts = struct.unpack("<I", p[o + 3:o + 7])[0]
            raw = _str(p[o + 7:], 500) or ""
            frm, _, text = raw.partition(": ")  # MeshCore channel text is "<sender>: <text>"
            if not text:
                frm, text = None, raw
            ev = [{"type": "message", "scope": "channel", "channel": ch, "from": frm, "to": None,
                   "text": text, "rx_time": int(self.now()), "sent_time": ts, "snr": snr, "rssi": None,
                   "hops": None if path_len == 0xFF else path_len, "packet_id": None, "mine": False}]
            return (ev if txt_type == 0 else []) + [{"type": "more"}]
        if code == RESP_NO_MORE:
            return []
        if code == PUSH_MSG_WAITING:
            return [{"type": "more"}]
        if code == RESP_SENT and len(p) >= 10:
            ack = struct.unpack("<I", p[2:6])[0]
            ref = self.pending_sent.pop(0) if self.pending_sent else None
            return [{"type": "tx", "ref": ref, "state": "accepted", "radio_ack_code": ack,
                     "timeout_ms": struct.unpack("<I", p[6:10])[0], "flood": p[1] == 1}]
        if code == RESP_ERR:
            ref = self.pending_sent.pop(0) if self.pending_sent else None
            return [{"type": "tx", "ref": ref, "state": "failed", "detail": f"radio error {p[1] if len(p) > 1 else '?'}"}] if ref else []
        if code == PUSH_SEND_CONFIRMED and len(p) >= 9:
            return [{"type": "tx_ack", "radio_ack_code": struct.unpack("<I", p[1:5])[0],
                     "round_trip_ms": struct.unpack("<I", p[5:9])[0]}]
        if code == RESP_BATT and len(p) >= 3:
            mv = struct.unpack("<H", p[1:3])[0]
            return [{"type": "radio", "voltage": round(mv / 1000, 2)}]
        if code in (PUSH_ADVERT, PUSH_PATH_UPDATED) and len(p) >= 7:
            return [{"type": "node", "node_id": p[1:7].hex(), "last_heard": int(self.now()), "kind": "node", "via": "live"}]
        return []


# ========================================================================== Mock
class MockRadio:
    """A simulated radio speaking real Meshtastic or MeshCore frames, for tests
    and the operator's 'simulated radio' demo. Never touches hardware."""

    def __init__(self, protocol="meshtastic", now=time.time):
        self.protocol = protocol
        self.now = now
        self.out = bytearray()     # bytes the 'radio' will send to PirateBox
        self.received = []         # frames PirateBox wrote
        self.my = 0x1A2B3C4D
        self.public_primary = True

    # meshtastic helpers
    def _mt(self, pb):
        self.out += Meshtastic.frame(pb)

    def write(self, data):
        self.received.append(bytes(data))
        if self.protocol == "meshtastic":
            try:
                if data[:2] == bytes([MT_START1, MT_START2]):
                    d = pb_decode(data[4:])
                    if 3 in d:
                        self._mt_config(d[3][0])
                    if 1 in d:
                        pkt = pb_decode(d[1][0])
                        pid = _u32(_one(pkt, 6))
                        self._mt(pb_field(11, pb_field(1, 0) + pb_field(2, 15) + pb_field(3, 16) + pb_field(4, pid)))
            except ProtocolError:
                pass
        else:
            if data[:1] == bytes([MC_TO_RADIO]):
                cmd = data[3]
                if cmd == CMD_DEVICE_QUERY:
                    p = bytes([RESP_DEVICE_INFO, 8, 50, 8]) + b"\0" * 4 + b"04 Dec 2026\0" + b"Mock Companion".ljust(40, b"\0") + b"v1.9.0".ljust(20, b"\0")
                    self._mc(p)
                elif cmd == CMD_APP_START:
                    self._mc(bytes([RESP_SELF_INFO, 1, 22, 22]) + bytes(range(32)) + struct.pack("<ii", 0, 0)
                             + b"\0\0\0\0" + struct.pack("<II", 910525, 62500) + bytes([7, 5]) + b"MockCore")
                elif cmd == CMD_GET_CONTACTS:
                    self._mc(bytes([RESP_CONTACTS_START]) + struct.pack("<I", 1))
                    c = (bytes([RESP_CONTACT]) + bytes.fromhex("a1b2c3d4e5f6") + b"\x11" * 26 + bytes([1, 0, 2])
                         + b"\0" * 64 + b"Ridge Repeater".ljust(32, b"\0") + struct.pack("<Iii", int(self.now()) - 300, 45500000, -122400000)
                         + struct.pack("<I", int(self.now())))
                    self._mc(c)
                    self._mc(bytes([RESP_END_CONTACTS]) + struct.pack("<I", int(self.now())))
                elif cmd in (CMD_SEND_CHANNEL_TXT_MSG, CMD_SEND_TXT_MSG):
                    self._mc(bytes([RESP_SENT, 1]) + struct.pack("<II", 0xABCD, 5000))
                elif cmd == CMD_SYNC_NEXT_MESSAGE:
                    self._mc(bytes([RESP_NO_MORE]))
                elif cmd == CMD_GET_CHANNEL:
                    idx = data[4]
                    slots = {0: ("Public", MC_PUBLIC_KEY), 1: ("#hike", hashlib.sha256(b"#hike").digest()[:16]),
                             2: ("Crew", b"CREWSECRETCREWSE")}
                    name, sec = slots.get(idx, ("", b"\0" * 16))
                    self._mc(bytes([RESP_CHANNEL_INFO, idx]) + name.encode().ljust(32, b"\0") + sec)

    def _mc(self, payload):
        self.out += bytes([MC_FROM_RADIO]) + struct.pack("<H", len(payload)) + payload

    def _mt_config(self, cid):
        self._mt(pb_field(3, pb_field(1, self.my)))
        user = pb_field(1, "!1a2b3c4d", "bytes") + pb_field(2, "PirateBox Mock", "bytes") + pb_field(3, "PBX", "bytes")
        dm = pb_field(1, 87) + pb_field(2, 3.98, "float") + pb_field(3, 6.5, "float") + pb_field(4, 0.4, "float")
        self._mt(pb_field(4, pb_field(1, self.my) + pb_field(2, user, "bytes") + pb_field(6, dm, "bytes")))
        peer = pb_field(1, "!0badc0de", "bytes") + pb_field(2, "Hilltop Node", "bytes") + pb_field(3, "HILL", "bytes")
        self._mt(pb_field(4, pb_field(1, 0x0BADC0DE) + pb_field(2, peer, "bytes") + pb_field(4, 6.25, "float")
                          + pb_field(5, int(self.now()) - 120, "fixed32") + pb_field(9, 1)))
        self._mt(pb_field(13, pb_field(1, "2.6.11.mock", "bytes")))
        lora = pb_field(1, 1) + pb_field(2, 0) + pb_field(7, 1) + pb_field(9, 1)
        self._mt(pb_field(5, pb_field(6, lora, "bytes")))
        # primary = the standard public channel (default key 0x01, no name);
        # secondary "Family" = a real secret PirateBox must never keep.
        psk = b"\x01" if self.public_primary else b"\x01" * 16
        self._mt(pb_field(10, pb_field(1, 0) + pb_field(2, pb_field(2, psk, "bytes"), "bytes") + pb_field(3, 1)))
        self._mt(pb_field(10, pb_field(1, 1) + pb_field(2, pb_field(2, b"SECRETKEYSECRETK", "bytes") + pb_field(3, "Family", "bytes"), "bytes") + pb_field(3, 2)))
        self._mt(pb_field(7, cid))

    def next_pid(self):
        self.pid = getattr(self, "pid", 776) + 1
        return self.pid

    def inject_text(self, text, channel=0, frm=0x0BADC0DE, to=MT_BROADCAST, packet_id=None):
        if self.protocol == "meshtastic":
            data = pb_field(1, PORT_TEXT) + pb_field(2, text, "bytes")
            pkt = (pb_field(1, frm, "fixed32") + pb_field(2, to, "fixed32") + pb_field(3, channel)
                   + pb_field(4, data, "bytes") + pb_field(6, packet_id or self.next_pid(), "fixed32") + pb_field(7, int(self.now()), "fixed32")
                   + pb_field(8, 5.5, "float") + pb_field(9, 2) + pb_field(15, 3))
            self._mt(pb_field(2, pkt, "bytes"))
        else:
            self._mc(bytes([PUSH_MSG_WAITING]))
            self._mc(bytes([RESP_CHANNEL_MSG_V3, 22, 0, 0, channel, 1, 0]) + struct.pack("<I", int(self.now()))
                     + f"Ridge: {text}".encode())

    def read(self):
        b = bytes(self.out)
        self.out.clear()
        return b


ADAPTERS = {"meshtastic": Meshtastic, "meshcore": MeshCore}

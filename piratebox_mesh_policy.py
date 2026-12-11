"""PirateBox Mesh - transmission policy (docs/MESH-DESIGN.md §6-7).

The daemon's final gate before ANY website-originated RF transmission. The
PHP layer applies the same per-person limits when a message is submitted
(for immediate feedback), but this module is what actually decides, at the
moment of transmission, using the daemon's own record of what was sent.
Pure functions; no I/O. Tested in tools/test_mesh.py.

Message lifecycle (honest states):
  pending_review  submitted by a visitor; waiting for an operator; no RF
  queued          approved; waiting for policy (rate/airtime/spacing/off)
  submitted       written to the radio over USB
  accepted        the radio reported it took the message for transmission
  acknowledged    the protocol confirmed delivery/relay (where supported)
  failed          refused by policy, expired, or the radio reported an error
"""
import hashlib
import math

WINDOW_S = 600

DEFAULT_POLICY = {
    "web_tx_enabled": False,          # master switch: OFF until an operator turns it on
    "public_channels": [],            # LEGACY (indexes); no longer used for reading - see public_channel_keys
    # 2026-12-05 public conversation (docs/MESH-DESIGN.md §14). The protocol's
    # STANDARD public channel (verified from the radio's own configuration:
    # default key + default name) is readable by visitors by default; any
    # other channel needs an explicit operator approval, recorded per radio,
    # index and name, so it never carries over to another radio or channel.
    "auto_public_standard": True,
    "public_channel_keys": [],        # "<protocol>:<radio id>:<index>:<name>" approved by the operator
    "show_sender_names_public": True,  # sender names in the public conversation (not the node list)
    "tx_channels": [],                # channel indexes guests/trusted users may send on
    "show_nodes_public": False,       # node list (names, last heard, signal) for visitors
    "show_positions": False,          # node positions - operator only unless enabled
    "show_identity_public": False,    # this radio's name for visitors
    # 2026-12-05 visibility controls. Anonymous aggregates (counts, activity
    # per hour, channel use) are not identifying, so they default ON;
    # anything that names, locates or quotes someone stays OFF until the
    # operator chooses otherwise.
    "show_stats_public": True,        # counts: nodes heard, packets, channel use, airtime, link uptime
    "show_history_public": True,      # packets / distinct nodes per hour, last 24 h (counts only)
    "show_radio_settings_public": False,  # region and modem preset of this radio
    "show_channel_names_public": False,   # names of all channels (messages still need public_channels)
    "show_node_ids_public": False,    # node IDs (!xxxxxxxx) in the public node list
    "position_precision": "area",     # when show_positions: area (~10 km) | approx (~1 km) | exact
    "moderation_enabled": True,       # visitors may submit messages for operator review
    "allow_operator_over_wifi": False,  # sensitive radio admin from the open Wi-Fi
    "limits": {
        "guest_per_window": 3,
        "trusted_per_window": 6,
        "guests_total_per_window": 10,
        "non_operator_total_per_window": 15,
        "operator_reserve_per_window": 5,
        "max_text_bytes": 150,
        "dedupe_minutes": 10,
        "spacing_s": 20,              # minimum gap between any two website-originated messages
        "cooldown_s": 30,             # per person, between their own messages
        "channel_util_guest_max": 25.0,
        "channel_util_all_max": 40.0,
        "airtime_guest_s_per_window": 20.0,
        "queue_max": 50,
        "pending_expire_h": 6,
        "queued_expire_min": 60,
        "visitor_submissions_per_hour": 3,
    },
}

LIMIT_BOUNDS = {
    "guest_per_window": (0, 10), "trusted_per_window": (0, 30), "guests_total_per_window": (0, 30),
    "non_operator_total_per_window": (0, 60), "operator_reserve_per_window": (0, 20),
    "max_text_bytes": (20, 200), "dedupe_minutes": (0, 120), "spacing_s": (5, 600), "cooldown_s": (0, 3600),
    "channel_util_guest_max": (5.0, 100.0), "channel_util_all_max": (5.0, 100.0),
    "airtime_guest_s_per_window": (1.0, 120.0), "queue_max": (5, 200), "pending_expire_h": (1, 48),
    "queued_expire_min": (5, 720), "visitor_submissions_per_hour": (0, 20),
}


BOOL_KEYS = ("web_tx_enabled", "show_nodes_public", "show_positions", "show_identity_public",
             "moderation_enabled", "allow_operator_over_wifi", "show_stats_public", "show_history_public",
             "show_radio_settings_public", "show_channel_names_public", "show_node_ids_public",
             "auto_public_standard", "show_sender_names_public")
# decimal places kept for a public position: 1 dp ~ 11 km, 2 dp ~ 1.1 km
POSITION_PRECISION = {"area": 1, "approx": 2, "exact": 5}


def public_position(pos, precision):
    if not isinstance(pos, dict) or not isinstance(pos.get("lat"), (int, float)) or not isinstance(pos.get("lon"), (int, float)):
        return None
    dp = POSITION_PRECISION.get(precision, 1)
    return {"lat": round(pos["lat"], dp), "lon": round(pos["lon"], dp), "precision": precision}


def clean_policy(raw):
    """Merge operator policy onto defaults, clamping every limit. Unknown
    keys are dropped; anything malformed falls back to the safe default."""
    p = {k: (v if not isinstance(v, dict) else dict(v)) for k, v in DEFAULT_POLICY.items()}
    if not isinstance(raw, dict):
        return p
    for k in BOOL_KEYS:
        if isinstance(raw.get(k), bool):
            p[k] = raw[k]
    if raw.get("position_precision") in POSITION_PRECISION:
        p["position_precision"] = raw["position_precision"]
    for k in ("public_channels", "tx_channels"):
        v = raw.get(k)
        if isinstance(v, list):
            p[k] = sorted({int(x) for x in v if isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 15})
    v = raw.get("public_channel_keys")
    if isinstance(v, list):
        p["public_channel_keys"] = sorted({x for x in v if isinstance(x, str) and 0 < len(x) <= 120})[:32]
    lim = raw.get("limits") if isinstance(raw.get("limits"), dict) else {}
    for k, (lo, hi) in LIMIT_BOUNDS.items():
        v = lim.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            p["limits"][k] = type(lo)(max(lo, min(hi, v)))
    return p


def text_hash(channel, dest, text):
    norm = " ".join(str(text).split()).lower()
    return hashlib.sha256(f"{channel}|{dest}|{norm}".encode()).hexdigest()[:16]


def lora_airtime_s(payload_bytes, sf=11, bw_hz=250000, cr=5, preamble=16, explicit_header=True, crc=True):
    """Semtech SX127x/SX126x time-on-air formula. Defaults = Meshtastic
    LongFast (SF11, 250 kHz, 4/5, 16-symbol preamble). Packet overhead
    (~16 B header + ~16 B encryption/protobuf) is added by the caller."""
    t_sym = (2 ** sf) / bw_hz
    de = 1 if t_sym > 0.016 else 0
    ih = 0 if explicit_header else 1
    num = 8 * payload_bytes - 4 * sf + 28 + (16 if crc else 0) - 20 * ih
    n_payload = 8 + max(math.ceil(num / (4 * (sf - 2 * de))) * cr, 0)
    return round((preamble + 4.25) * t_sym + n_payload * t_sym, 3)


MODEM_PARAMS = {  # Meshtastic presets: (SF, BW Hz, CR denominator)
    "ShortTurbo": (7, 500000, 5), "ShortFast": (7, 250000, 5), "ShortSlow": (8, 250000, 5),
    "MediumFast": (9, 250000, 5), "MediumSlow": (10, 250000, 5), "LongFast": (11, 250000, 5),
    "LongModerate": (11, 125000, 8), "LongSlow": (12, 125000, 8), "VeryLongSlow": (12, 62500, 8),
}


def estimate_airtime(text_bytes, modem=None):
    """Seconds on air for a text of `text_bytes`, from the radio's reported
    modem: a Meshtastic preset name, or MeshCore's "910.525 MHz BW62.5 SF7 CR5".
    Unknown -> LongFast (a conservative, slow default)."""
    sf, bw, cr = MODEM_PARAMS.get(modem or "", MODEM_PARAMS["LongFast"])
    if isinstance(modem, str) and " SF" in modem:
        try:
            for tok in modem.split():
                if tok.startswith("BW"):
                    bw = int(float(tok[2:]) * 1000)
                elif tok.startswith("SF"):
                    sf = int(tok[2:])
                elif tok.startswith("CR"):
                    cr = int(tok[2:])
        except ValueError:
            sf, bw, cr = MODEM_PARAMS["LongFast"]
    return lora_airtime_s(text_bytes + 32, sf, bw, cr)


def decide(entry, history, policy, radio, now):
    """May this approved entry be transmitted right now?

    entry:   {"id", "kind": operator|trusted|guest|visitor, "principal", "channel", "dest", "text",
              "created", "approved_at", "pass_limits": {...}|None}
    history: [{"at", "kind", "principal", "hash", "airtime"}] - what PirateBox itself sent
    radio:   {"connected", "ready", "channel_util", "max_text_bytes", "modem", "direct_messages",
              "radio_id" ("<protocol>:<node id>"), "connected_at" (start of the current connection),
              "internal" (True only when the radio's reported identity is the designated internal radio),
              "channel_keys" ({index: "<protocol>:<node id>:<index>:<name>"} of the radio's current channels)}
    entry["ckey"] (channel messages) must equal radio["channel_keys"][entry["channel"]].
    entry["radio"] must equal radio["radio_id"] (set by the website at submission).
    Returns (verdict, reason): verdict is "send", "wait" (try again later) or "fail" (final)."""
    lim = policy["limits"]
    kind = entry.get("kind")
    text = str(entry.get("text") or "")
    if kind not in ("operator", "trusted", "guest", "visitor"):
        return "fail", "unknown sender role"
    if not text.strip():
        return "fail", "empty message"
    nbytes = len(text.encode("utf-8"))
    cap = min(lim["max_text_bytes"], int(radio.get("max_text_bytes") or 200))
    if nbytes > cap:
        return "fail", f"message is {nbytes} bytes; this radio/policy allows {cap}"
    if entry.get("dest") is not None:
        if not radio.get("direct_messages", True):
            return "fail", "this radio protocol does not support direct messages"
        if kind != "operator" and not (entry.get("pass_limits") or {}).get("dm"):
            return "fail", "direct messages are not permitted for this sender"
    elif kind != "operator" and entry.get("channel") not in policy["tx_channels"]:
        return "fail", "that channel is not open for website messages"

    started = entry.get("approved_at") or entry.get("created") or now
    if now - started > lim["queued_expire_min"] * 60:
        return "fail", "expired while waiting to send"

    # From here on: conditions that can clear by themselves -> "wait".
    if not policy["web_tx_enabled"]:
        return "wait", "website transmission is switched off by the operator"
    if not radio.get("connected") or not radio.get("ready"):
        return "wait", "no radio connected"

    # Radio binding (2026-12-06): fail closed rather than redirect or replay.
    bound = entry.get("radio")
    if not bound:
        return "fail", "not bound to a radio - submit it again while the radio is connected"
    if radio.get("radio_id") != bound:
        return "fail", "it was queued for a different radio - PirateBox never redirects messages"
    # Channel binding (2026-12-10): a channel message names the channel it was
    # queued for ("<protocol>:<node id>:<index>:<name>"); if the radio's channel
    # at that index is now a different one, it is never sent there.
    if entry.get("dest") is None:
        ck = entry.get("ckey")
        if not ck:
            return "fail", "not bound to a channel - submit it again"
        if (radio.get("channel_keys") or {}).get(entry.get("channel")) != ck:
            return "fail", "that channel changed on the radio since the message was queued - never sent elsewhere"
    # Only PirateBox's own radio, matched by the identity it reports (never by
    # USB port or serial number), may carry website messages (2026-12-10).
    if radio.get("internal") is not True:
        return "fail", "website messages are sent only through PirateBox's verified internal radio"
    approved = entry.get("approved_at") or entry.get("created") or 0
    if radio.get("connected_at") and approved < radio["connected_at"]:
        return "fail", "approved before the radio last (re)connected - not released automatically"

    h = text_hash(entry.get("channel"), entry.get("dest"), text)
    if lim["dedupe_minutes"] and any(x.get("hash") == h and now - x["at"] < lim["dedupe_minutes"] * 60 for x in history):
        return "fail", "duplicate of a message sent recently"

    recent = [x for x in history if now - x["at"] < WINDOW_S]
    if recent and now - max(x["at"] for x in recent) < lim["spacing_s"]:
        return "wait", "spacing between messages"
    util = radio.get("channel_util")
    if isinstance(util, (int, float)):
        if kind != "operator" and util > lim["channel_util_all_max"]:
            return "wait", f"mesh is busy ({util:.0f}% channel use)"
        if kind in ("guest", "visitor") and util > lim["channel_util_guest_max"]:
            return "wait", f"mesh is busy ({util:.0f}% channel use) - guest messages paused"

    non_op = [x for x in recent if x["kind"] != "operator"]
    if kind == "operator":
        if len(recent) >= lim["non_operator_total_per_window"] + lim["operator_reserve_per_window"]:
            return "wait", "global transmission limit reached"
        return "send", None
    if len(non_op) >= lim["non_operator_total_per_window"]:
        return "wait", "global transmission limit reached (operator capacity reserved)"
    mine = [x for x in recent if x.get("principal") == entry.get("principal")]
    if mine and now - max(x["at"] for x in mine) < lim["cooldown_s"]:
        return "wait", "per-person cooldown"
    pl = entry.get("pass_limits") or {}
    if kind == "trusted":
        if len(mine) >= int(pl.get("per_window") or lim["trusted_per_window"]):
            return "wait", "personal limit reached"
        return "send", None
    guests = [x for x in recent if x["kind"] in ("guest", "visitor")]
    if len(mine) >= int(pl.get("per_window") or lim["guest_per_window"]):
        return "wait", "personal limit reached"
    if len(guests) >= lim["guests_total_per_window"]:
        return "wait", "combined guest limit reached"
    air = sum(float(x.get("airtime") or 0) for x in guests)
    if air + estimate_airtime(nbytes, radio.get("modem")) > lim["airtime_guest_s_per_window"]:
        return "wait", "guest airtime budget reached"
    return "send", None

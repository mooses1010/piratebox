#!/usr/bin/env python3
"""PirateBox Mesh: several radios at once (docs/MESH-DESIGN.md §21).

The Hub runs one piratebox_mesh.Mesh engine per USB radio, in one process:

  * Discovery (sysfs, collision-safe) once per pass; each device that automatic
    mode may open (Mesh.eligible - USB discovery approval, unchanged) gets its
    own engine. An engine only ever sees its own device, so a radio that fails,
    reboots or is unplugged never touches another.
  * Identity: an engine's history store is attached only after the radio has
    reported "<protocol>:<node id>" over its serial API in this connection.
    Stores live in <state>/radios/<slug>/ and follow the radio, not the port.
    Two USB devices reporting the same identity: the second is closed.
  * Manual mode keeps the single-engine behaviour of before; "off" opens nothing.
  * Status: public.json / private.json keep the single-radio fields (for the
    primary radio: the internal one if connected) and add "radios": [...],
    one entry per live or stored radio, plus de-duplicated combined counts.
  * Nothing is bridged between radios. Outbox entries are processed only by the
    engine of the radio they are bound to.

Resource bounds (piratebox-mesh.service: MemoryMax=64M, CPUQuota=30%):
MAX_LIVE open radios, MAX_DORMANT stored radios held in memory, status files
rewritten every STATUS_S seconds.
"""
import hashlib
import hmac
import os
import re
import secrets
import shutil

import piratebox_mesh as mesh
import piratebox_mesh_policy as policy_mod
from piratebox_mesh import read_json, write_atomic

MAX_LIVE = 4
MAX_DORMANT = 6
STATUS_S = 2
DORMANT_STATUS_S = 60
REG_SAVE_S = 60
RETRY_COOLDOWN_S = 5
ARCHIVE_KEY = "archive:single-radio"


def slug(key):
    return re.sub(r"[^A-Za-z0-9_-]", "_", key)[:80]


class Hub:
    def __init__(self, data_dir=mesh.DATA_DIR, state_dir=mesh.STATE_DIR, run_dir=mesh.RUN_DIR, by_id=mesh.BY_ID,
                 sys_root="/sys", clock=mesh.now_s, transport_factory=None, log=None):
        self.data_dir, self.state_dir, self.run_dir = data_dir, state_dir, run_dir
        self.by_id, self.sys_root, self.now = by_id, sys_root, clock
        self.transport_factory = transport_factory
        self.log = log or (lambda m: print(f"piratebox-mesh: {m}", flush=True))
        self.radios_dir = os.path.join(state_dir, "radios")
        self.probed = {}
        self.cooldown = {}
        self.engines = []          # engines with a device (probing, connecting, connected)
        self.dormant = {}          # radio key -> engine without a device (stored history)
        self.devices = []
        self.last_discover = 0.0
        self.last_status = 0.0
        self.last_reg_save = self.now()
        self._dormant_cache = {}
        self._mode = None
        self._legacy_noted = False
        self.sel = mesh.read_selection(data_dir)
        self.pol = policy_mod.clean_policy(read_json(os.path.join(data_dir, "policy.json"), {}))
        self.reg = self._load_reg()
        self._migrate_single_radio()
        self._load_dormant()
        self.blank = self._engine()   # status skeleton when no radio exists at all

    # ------------------------------------------------------------ registry
    def _load_reg(self):
        r = read_json(os.path.join(self.state_dir, "hub.json"), {}) or {}
        out = {"fingerprints": r.get("fingerprints") if isinstance(r.get("fingerprints"), dict) else {},
               "identities": r.get("identities") if isinstance(r.get("identities"), dict) else {},
               "refs": r.get("refs") if isinstance(r.get("refs"), dict) else {},
               "salt": r.get("salt") if isinstance(r.get("salt"), str) and len(r.get("salt")) >= 32 else secrets.token_hex(16),
               "control_done": r.get("control_done"), "migrated": r.get("migrated")}
        return out

    def save_reg(self):
        try:
            os.makedirs(self.state_dir, exist_ok=True)
            write_atomic(os.path.join(self.state_dir, "hub.json"), self.reg, 0o600)
            self.last_reg_save = self.now()
        except OSError as e:
            self.log(f"could not save radio registry: {e}")

    def okey(self, *parts):
        """Opaque, salted key (dedupe across radios without publishing node IDs)."""
        msg = "|".join("" if p is None else str(p) for p in parts).encode()
        return hmac.new(self.reg["salt"].encode(), msg, hashlib.sha256).hexdigest()[:12]

    def ref(self, key):
        refs = self.reg["refs"]
        if key not in refs:
            refs[key] = max(refs.values(), default=0) + 1
        return f"r{refs[key]}"

    # ------------------------------------------------------------ stores
    def _store_dir(self, key):
        return os.path.join(self.radios_dir, slug(key))

    def _engine(self, state_dir=None):
        e = mesh.Mesh(self.data_dir, state_dir, self.run_dir, self.by_id, self.sys_root, clock=self.now,
                      transport_factory=self.transport_factory, hub=self)
        e.log = lambda m, e=e: self.log(f"[{e.attached or (e.slot_dev or {}).get('id') or 'radio'}] {m}")
        e.slot_dev = None
        return e

    def _load_store(self, key):
        d = self._store_dir(key)
        e = self._engine(d if os.path.isdir(d) else None)
        e.attached = key
        e.state_dir = d
        ident = self.reg["identities"].get(key) or {}
        proto_name, _, nid = key.partition(":")
        e.identity = {"protocol": proto_name, "node_id": nid} | {k: ident[k] for k in (
            "name", "short", "firmware", "model", "region", "modem") if ident.get(k)}
        st = e.state.get("conn_log") or []
        e.conn = {"state": "disconnected", "since": int(st[-1][0]) if st else int(self.now()),
                  "detail": "not connected", "device": None}
        return e

    def _migrate_single_radio(self):
        """Single-radio history (state.json/messages.json from before 2026-12-10)
        cannot be attributed to one radio (it may mix several), so it is COPIED
        into an archive store shown as earlier history; the originals are left
        untouched. Known-radio fingerprints and the identity registry carry over."""
        if self.reg.get("migrated") or not os.path.exists(os.path.join(self.state_dir, "state.json")):
            self.reg["migrated"] = self.reg.get("migrated") or "none"
            return
        st = read_json(os.path.join(self.state_dir, "state.json"), {}) or {}
        for k in ("fingerprints", "identities"):
            if isinstance(st.get(k), dict):
                self.reg[k].update(st[k])
        self.reg["control_done"] = st.get("control_done")
        dest = self._store_dir(ARCHIVE_KEY)
        try:
            os.makedirs(dest, mode=0o700, exist_ok=True)
            for f in ("state.json", "messages.json"):
                src = os.path.join(self.state_dir, f)
                if os.path.exists(src):
                    shutil.copy2(src, os.path.join(dest, f))
            self.reg["migrated"] = int(self.now())
            self.reg["identities"].setdefault(ARCHIVE_KEY, {"protocol": "archive", "node_id": "single-radio",
                                                            "name": "Earlier history", "archive": True,
                                                            "first_seen": int(self.now()), "last_seen": int(self.now())})
            self.save_reg()
            self.log("multi-radio: earlier single-radio history copied to an archive store (originals kept)")
        except OSError as e:
            self.log(f"multi-radio migration: could not copy earlier history ({e}); it stays in place, unused")

    def _load_dormant(self):
        try:
            dirs = [d for d in os.listdir(self.radios_dir) if os.path.isdir(os.path.join(self.radios_dir, d))]
        except OSError:
            return
        by_slug = {slug(k): k for k in self.reg["identities"]}
        found = []
        for d in dirs:
            key = by_slug.get(d)
            if key:
                try:
                    found.append((os.path.getmtime(os.path.join(self.radios_dir, d)), key))
                except OSError:
                    continue
        for _, key in sorted(found, reverse=True)[:MAX_DORMANT]:
            self.dormant[key] = self._load_store(key)

    # ------------------------------------------------------------ engines
    def devices_for(self, e):
        if self.sel["mode"] == "manual":
            return self.devices
        if not e.slot_dev:
            return []
        return [d for d in self.devices if d["key"] == e.slot_dev["key"]]

    def is_primary(self, e):
        return e is self.primary()

    def live(self):
        return list(self.engines)

    def attach(self, e):
        """Called by an engine once its radio has reported its identity."""
        key = e.radio_key()
        if not key:
            return
        for o in self.engines:
            if o is not e and o.attached == key and o.transport:
                dev = (e.conn.get("device") or {})
                e.disconnect("error", f"this radio ({key}) is already connected through "
                                      f"{(o.conn.get('device') or {}).get('id')} - second connection closed")
                if dev.get("key"):
                    self.probed[dev["key"]] = {"state": "unidentified", "at": int(self.now()),
                                               "detail": "same radio already connected on another USB device"}
                return
        stored = self.dormant.pop(key, None) or self._load_store(key)
        fresh = e.state
        st = stored.state
        _merge_pre_attach(st, fresh)
        # Message numbers continue after the earlier-history archive, so the
        # single-radio view can show both without two messages sharing a number
        # (idempotent: only while this store is still below the archive's).
        arch = self.dormant.get(ARCHIVE_KEY)
        base = int(arch.state.get("seq") or 0) if arch else 0
        if st["seq"] < base:
            for k in ("messages", "direct"):
                for m in st[k]:
                    m["seq"] += base
            st["seq"] += base
        e.state = st
        e.share_registries()
        e.state_dir = self._store_dir(key)
        os.makedirs(e.state_dir, mode=0o700, exist_ok=True)
        e.attached = key
        e._hour_nodes = None
        e.dirty = e.msg_dirty = True
        self._dormant_cache.pop(key, None)
        e.save_state(force=True)
        self.ref(key)

    def _retire(self, e, present):
        self.engines.remove(e)
        dev = e.slot_dev or {}
        if dev.get("key") in present:
            self.cooldown[dev["key"]] = self.now() + RETRY_COOLDOWN_S
        if e.attached:
            e.save_state(force=True)
            e.slot_dev = None
            if e.conn["state"] not in ("disconnected", "error"):
                e.set_conn("disconnected", "not connected")
            self.dormant[e.attached] = e
            self._dormant_cache.pop(e.attached, None)
            while len(self.dormant) > MAX_DORMANT:
                old = min(self.dormant, key=lambda k: (self.reg["identities"].get(k) or {}).get("last_seen") or 0)
                self.dormant.pop(old).save_state(force=True)

    def _stop_all(self, state, detail):
        for e in list(self.engines):
            if e.probe:
                e.probe["t"].close()
                e.probe = None
            if e.transport:
                e.disconnect(state, detail)
            self._retire(e, set())

    def stop(self):
        self._stop_all("stopped", None)
        for e in self.dormant.values():
            e.save_state(force=True)
        self.save_reg()
        self.write_status(force=True)

    # ------------------------------------------------------------ loop
    def tick(self):
        now = self.now()
        self.pol = policy_mod.clean_policy(read_json(os.path.join(self.data_dir, "policy.json"), {}))
        self.sel = sel = mesh.read_selection(self.data_dir)
        if now - self.last_discover >= mesh.DISCOVER_S or not self.engines:
            self.devices = mesh.discover(self.by_id, self.sys_root)
            self.last_discover = now
        self.process_control()
        if sel.get("internal") and not self._legacy_noted:
            self._legacy_noted = True
            self.log("an internal-radio designation by USB port exists from before identity checks; it is not "
                     "trusted - confirm the radio on /admin/mesh.php")
        mode = sel["mode"]
        if mode != self._mode:
            if self._mode is not None:
                self._stop_all("disconnected", "radio selection changed")
            self._mode = mode
        present = {d["key"] for d in self.devices}
        if mode == "manual":
            if not self.engines:
                self.engines.append(self._engine())
        elif mode == "auto":
            used = {(e.slot_dev or {}).get("key") for e in self.engines}
            cands = []
            for d in self.devices:
                if d["key"] in used or now < self.cooldown.get(d["key"], 0):
                    continue
                rank, ok = self.blank.eligible(d, sel, now)
                if ok:
                    cands.append((rank, d["id"], d))
            for _, _, d in sorted(cands, key=lambda c: c[:2]):
                if len(self.engines) >= MAX_LIVE:
                    self.probed.setdefault(d["key"], {"state": "awaiting_capacity", "at": int(now),
                                                      "detail": f"not opened: {MAX_LIVE} radios are already connected"})
                    break
                if (self.probed.get(d["key"]) or {}).get("state") == "awaiting_capacity":
                    self.probed.pop(d["key"], None)
                e = self._engine()
                e.slot_dev = d
                self.engines.append(e)
        for e in list(self.engines):
            try:
                e.tick()
            except Exception as ex:  # noqa: BLE001 - one radio's failure never stops the others
                self.log(f"radio engine error ({type(ex).__name__}: {ex}) - closing that radio only")
                try:
                    e.disconnect("error", f"internal error: {type(ex).__name__}")
                except Exception:  # noqa: BLE001
                    e.transport = None
            if mode == "off" or (mode == "auto" and not e.transport and not e.probe):
                if e.probe:
                    e.probe["t"].close()
                    e.probe = None
                if e.transport:
                    e.disconnect("no_radio", "mesh radio switched off by operator")
                self._retire(e, present)
        if now - self.last_reg_save > REG_SAVE_S:
            self.save_reg()
        self.write_status()

    def busy(self):
        return any(e.transport or e.probe for e in self.engines)

    # ------------------------------------------------------------ control (history clearing)
    def process_control(self):
        c = read_json(os.path.join(self.data_dir, "control.json"), {}) or {}
        cid = c.get("id") if isinstance(c, dict) else None
        if not isinstance(cid, str) or cid == self.reg.get("control_done"):
            return
        for e in self.engines + list(self.dormant.values()):
            e.process_control()
        # stores on disk that are not held in memory
        held = {e.attached for e in self.engines} | set(self.dormant)
        for key in list(self.reg["identities"]):
            if key not in held and os.path.isdir(self._store_dir(key)):
                tmp = self._load_store(key)
                tmp.process_control()
        self.reg["control_done"] = cid
        self._dormant_cache.clear()
        self.save_reg()

    # ------------------------------------------------------------ status
    def primary(self):
        internal = set(mesh.Mesh.internal_radios(self.sel))
        live = [e for e in self.engines if e.transport or e.probe]
        for pick in ([e for e in live if e.radio_key() in internal and e.conn["state"] == "connected"],
                     sorted([e for e in live if e.conn["state"] == "connected"], key=lambda e: e.conn["since"]),
                     live,
                     sorted(self.dormant.values(), key=lambda e: e.attached in internal, reverse=True)):
            if pick:
                return pick[0]
        return self.blank

    def real_radios(self):
        """Radios, not counting the earlier-history archive."""
        return sum(1 for e in self.engines if e.attached != ARCHIVE_KEY) + \
            sum(1 for k in self.dormant if k != ARCHIVE_KEY)

    def _with_history(self, prim, arch):
        """Single radio: its status continues PirateBox's earlier history (the
        archive copied at migration) - one timeline, as before multi-radio.
        The two never overlap in time, so counts are not doubled; the stored
        files are not changed."""
        own, old = prim.state, arch.state
        nodes = dict(old["nodes"])
        for nid, n in own["nodes"].items():
            o = nodes.get(nid)
            if o:
                n = dict(o, **n)
                for k in ("heard_live", "last_heard", "pos_at"):
                    if o.get(k) or own["nodes"][nid].get(k):
                        n[k] = max(o.get(k) or 0, own["nodes"][nid].get(k) or 0)
            nodes[nid] = n
        act = {h: list(r) for h, r in old["activity"].items()}
        for h, r in own["activity"].items():
            c = act.get(h)
            if not c:
                act[h] = list(r)
                continue
            r = list(r) + [None] * (6 - len(r))
            c += [None] * (6 - len(c))
            act[h] = [(c[0] or 0) + (r[0] or 0), (c[1] or 0) + (r[1] or 0), max(c[2] or 0, r[2] or 0),
                      r[3] if r[3] is not None else c[3], r[4] if r[4] is not None else c[4],
                      min(60, (c[5] or 0) + (r[5] or 0)) if (c[5] is not None or r[5] is not None) else None]
        merged = dict(own, nodes=nodes, activity=act,
                      messages=sorted(old["messages"] + own["messages"], key=lambda m: m.get("seq") or 0),
                      direct=sorted(old["direct"] + own["direct"], key=lambda m: m.get("seq") or 0),
                      stats=dict(own["stats"], last_packet_at=max(own["stats"].get("last_packet_at") or 0,
                                                                  old["stats"].get("last_packet_at") or 0) or None))
        cache = getattr(prim, "_hour_nodes", None)
        prim.state, prim._hour_nodes = merged, None
        try:
            return prim.status(self.pol)
        finally:
            prim.state, prim._hour_nodes = own, cache

    def _label(self, e, n, designation):
        ident = e.identity
        if e.attached == ARCHIVE_KEY:
            return "Earlier history"
        if self.pol["show_identity_public"] and ident.get("name"):
            return ident["name"]
        if designation == "internal":
            return "PirateBox radio"
        if not e.attached:
            return "Radio being identified"
        return f"Radio {n} ({mesh.proto.ADAPTERS[ident['protocol']].__name__ if ident.get('protocol') in mesh.proto.ADAPTERS else 'radio'})"

    def _entry(self, e, now):
        internal = set(mesh.Mesh.internal_radios(self.sel))
        key = e.attached
        if e in self.engines or key not in self._dormant_cache or now - self._dormant_cache[key][0] > DORMANT_STATUS_S:
            pub, priv = e.status(self.pol)
            if e not in self.engines:
                self._dormant_cache[key] = (now, pub, priv)
        else:
            _, pub, priv = self._dormant_cache[key]
        ref = self.ref(key) if key else f"u{(e.slot_dev or {}).get('usbdev') or id(e) % 997}"
        n = int(ref[1:]) if ref[1:].isdigit() else 0
        designation = "archive" if key == ARCHIVE_KEY else ("internal" if key in internal else "external")
        live = e in self.engines and bool(e.transport or e.probe)
        meta = {"ref": ref, "label": self._label(e, n, designation), "designation": designation, "live": live}
        pub = dict(pub) | meta
        priv = dict(priv) | meta | {"key": key, "usb": e.conn.get("device") or (e.slot_dev and {
            k: e.slot_dev.get(k) for k in ("id", "tty", "port", "vid", "pid", "product", "usbdev")})}
        for k in ("devices", "discovery"):
            priv.pop(k, None)
        return pub, priv

    def _combined(self, entries, now):
        """De-duplicated counts across radios: a node heard by two radios counts
        once (by protocol + node id); packets are per radio and are NOT summed
        into one figure (the same packet heard twice is one transmission)."""
        heard = {900: set(), 3600: set(), 86400: set(), None: set()}
        for e in self.engines + list(self.dormant.values()):
            p = e.identity.get("protocol")
            for nid, n in e.state["nodes"].items():
                t = n.get("heard_live") or 0
                if not t:
                    continue
                for w in heard:
                    if w is None or t >= now - w:
                        heard[w].add((p, nid))
        out = {"radios_live": sum(1 for p, _ in entries if p["live"]),
               "radios_connected": sum(1 for p, _ in entries if p["live"] and p.get("connection", {}).get("state") == "connected"),
               "radios_stored": sum(1 for p, _ in entries if not p["live"])}
        if self.pol["show_stats_public"]:
            out |= {"heard_15m": len(heard[900]), "heard_1h": len(heard[3600]), "heard_24h": len(heard[86400]),
                    "heard_ever": len(heard[None])}
            keys = {m.get("mkey") for p, _ in entries for m in p.get("messages") or []
                    if (m.get("rx_time") or 0) >= now - 86400}
            out["public_messages_24h"] = len(keys - {None})
        return out

    def status(self):
        now = int(self.now())
        prim = self.primary()
        order = sorted(self.engines + [e for k, e in self.dormant.items()],
                       key=lambda e: (e not in self.engines, int(self.ref(e.attached)[1:]) if e.attached else 0))
        entries = [self._entry(e, now) for e in order]
        arch = self.dormant.get(ARCHIVE_KEY)
        if prim is self.blank:
            p_pub, p_priv = self.blank.status(self.pol)
        elif arch is not None and prim is not arch and self.real_radios() == 1:
            p_pub, p_priv = self._with_history(prim, arch)
        else:
            p_pub, p_priv = prim.status(self.pol)
        if self.sel["mode"] == "off":
            off = {"state": "no_radio", "since": now, "detail": "mesh radio switched off by operator"}
            p_pub = dict(p_pub, connection=off)
            p_priv = dict(p_priv, connection=off)
        pref = next((p["ref"] for (p, _), e in zip(entries, order) if e is prim), None)
        disc = {"mode": self.sel["mode"], "ignored": self.sel.get("ignored") or [],
                "approve": self.sel.get("approve") or [], "auto_identify_new": bool(self.sel.get("auto_identify_new")),
                "internal_radios": mesh.Mesh.internal_radios(self.sel),
                "legacy_internal": [f for f in (self.sel.get("internal") or []) if isinstance(f, str)],
                "legacy_match": any((e.conn.get("device") or {}).get("fp") in (self.sel.get("internal") or [])
                                    and e.placement(self.sel) != "internal" for e in self.engines),
                "fingerprints": self.reg["fingerprints"], "max_live": MAX_LIVE,
                "probing": [{"device": e.probe["dev"]["id"], "stage": e.probe["order"][e.probe["stage"]],
                             "elapsed": int(now - e.probe["t0"])} for e in self.engines if e.probe] or None}
        if isinstance(disc["probing"], list) and len(disc["probing"]) == 1:
            disc["probing"] = disc["probing"][0]
        used = {(e.conn.get("device") or e.slot_dev or {}).get("key"): e for e in self.engines}
        devices = []
        for d in self.devices:
            e = used.get(d["key"])
            devices.append(d | {"probe": self.probed.get(d["key"]), "known": self.blank.known_protocol(d),
                                "radio": (self.ref(e.attached) if e and e.attached else ("identifying" if e else None))})
        combined = self._combined(entries, now)
        combined["radios_real"] = self.real_radios()
        public = p_pub | {"schema": 3, "primary": pref, "radios": [p for p, _ in entries], "combined": combined}
        private = p_priv | {"schema": 3, "primary": pref, "radios": [q for _, q in entries], "combined": combined,
                            "devices": devices, "discovery": disc, "identities": self.reg["identities"]}
        return public, private

    def write_status(self, force=False):
        now = self.now()
        if not force and now - self.last_status < STATUS_S:
            return
        self.last_status = now
        public, private = self.status()
        try:
            write_atomic(os.path.join(self.run_dir, "public.json"), public, 0o644, durable=False)
            write_atomic(os.path.join(self.run_dir, "private.json"), private, 0o640, durable=False)
        except OSError as e:
            self.log(f"could not write status: {e}")


def _merge_pre_attach(st, fresh):
    """Fold what an engine received before its radio identified itself (a few
    seconds at most) into the radio's stored history."""
    for nid, n in (fresh.get("nodes") or {}).items():
        st["nodes"].setdefault(nid, {}).update(n)
    for k in ("messages", "direct"):
        for m in fresh.get(k) or []:
            st["seq"] += 1
            m["seq"] = st["seq"]
            st[k].append(m)
    for hour, row in (fresh.get("activity") or {}).items():
        cur = st["activity"].get(hour)
        if not cur:
            st["activity"][hour] = row
        else:
            for i in (0, 1):
                cur[i] = (cur[i] or 0) + (row[i] or 0)
            cur[2] = max(cur[2] or 0, row[2] or 0)
            for i in (3, 4):
                if len(row) > i and row[i] is not None:
                    cur[i] = row[i]
            if len(row) > 5 and len(cur) > 5:
                cur[5] = min(60, max(cur[5] or 0, row[5] or 0))
    fs, ss = fresh.get("stats") or {}, st["stats"]
    for k in ("rx", "rx_packets", "connections", "tx_sent", "tx_refused"):
        ss[k] = ss.get(k, 0) + fs.get(k, 0)
    if fs.get("last_packet_at"):
        ss["last_packet_at"] = max(ss.get("last_packet_at") or 0, fs["last_packet_at"])
    st["conn_log"] = (st["conn_log"] + (fresh.get("conn_log") or []))[-60:]
    st["tx"].update(fresh.get("tx") or {})
    st["history"] = (st["history"] + (fresh.get("history") or []))[-500:]

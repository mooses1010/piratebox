#!/usr/bin/env python3
"""Simultaneous radios (piratebox_mesh_hub.py, docs/MESH-DESIGN.md §21).

SIMULATED ONLY: every radio here is piratebox_mesh_proto.MockRadio behind a
fake sysfs/by-id tree in a temporary directory. Nothing opens real hardware
and nothing is written to production state or status files.
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import piratebox_mesh as mesh  # noqa: E402
import piratebox_mesh_hub as hub_mod  # noqa: E402
import piratebox_mesh_policy as pol  # noqa: E402

N = 1_800_000_000
A, B, C = 0xE06E0DD4, 0x0BADBEEF, 0x12345678
KA, KB = "meshtastic:!e06e0dd4", "meshtastic:!0badbeef"
CP = "usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0"


class Hub(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.data, self.by_id, self.sys = os.path.join(d, "data"), os.path.join(d, "by-id"), os.path.join(d, "sys")
        self.state, self.run = os.path.join(d, "state"), os.path.join(d, "run")
        for p in (self.data, self.by_id, self.state, self.run):
            os.makedirs(p)
        self.t = [N]
        self.kinds, self.nodes, self.by_tty, self.opened, self.transports = {}, {}, {}, [], {}
        self.logs = []
        self._bridges = mesh.BRIDGE_VENDORS
        mesh.BRIDGE_VENDORS = set()      # CP2102 radios identified without a per-device Identify click
        self.sel({})
        self.h = self.make()

    def tearDown(self):
        mesh.BRIDGE_VENDORS = self._bridges
        self.tmp.cleanup()

    # ---- fixture
    def factory(self, sel, dev):
        self.opened.append(dev["tty"])
        kind = self.kinds.get(dev["tty"], "silent")
        if kind in ("meshtastic", "meshcore"):
            tr = mesh.MockTransport(kind)
            tr.radio.now = lambda: self.t[0]
            if kind == "meshtastic":
                tr.radio.my = self.nodes[dev["tty"]]
        else:
            tr = _Silent()
        self.transports[dev["tty"]] = tr
        return tr

    def make(self):
        return hub_mod.Hub(self.data, self.state, self.run, self.by_id, self.sys, clock=lambda: self.t[0],
                           transport_factory=self.factory, log=self.logs.append)

    def sel(self, extra):
        self.put("selection.json", {"mode": "auto", "auto_identify_new": True} | extra)

    def put(self, name, data):
        with open(os.path.join(self.data, name), "w") as f:
            json.dump(data, f)

    def plug(self, tty, node=None, kind="meshtastic", name=CP, serial="0001", vid="10c4", pid="ea60", devnum=5):
        self.kinds[tty], self.nodes[tty] = kind, node
        devdir = os.path.join(self.sys, "devices", tty)
        os.makedirs(os.path.join(devdir, "iface"), exist_ok=True)
        for k, v in (("idVendor", vid), ("idProduct", pid), ("serial", serial), ("product", "Radio"),
                     ("busnum", "1"), ("devnum", str(devnum))):
            with open(os.path.join(devdir, k), "w") as f:
                f.write(v)
        link = os.path.join(self.sys, "class/tty", tty)
        os.makedirs(link, exist_ok=True)
        if not os.path.islink(os.path.join(link, "device")):
            os.symlink(os.path.join(devdir, "iface"), os.path.join(link, "device"))
        if not os.path.islink(os.path.join(self.by_id, name)):   # udev: one by-id name, last wins
            os.symlink(f"/dev/{tty}", os.path.join(self.by_id, name))

    def unplug(self, tty, name=CP):
        link = os.path.join(self.sys, "class/tty", tty)
        os.unlink(os.path.join(link, "device"))
        os.rmdir(link)
        p = os.path.join(self.by_id, name)
        if os.path.islink(p) and os.path.basename(os.path.realpath(p)) == tty:
            os.unlink(p)

    def ticks(self, seconds, step=1.0):
        end = self.t[0] + seconds
        while self.t[0] < end:
            self.h.tick()
            self.t[0] += step

    def eng(self, key):
        found = [e for e in self.h.engines if e.radio_key() == key]
        return found[0] if found else None

    def status(self):
        self.h.write_status(force=True)
        with open(os.path.join(self.run, "public.json")) as f:
            pub = json.load(f)
        with open(os.path.join(self.run, "private.json")) as f:
            priv = json.load(f)
        return pub, priv

    def connected_keys(self):
        return sorted(e.radio_key() for e in self.h.engines if e.conn["state"] == "connected" and e.radio_key())

    # ---- scenarios
    def test_two_meshtastic_radios_run_independently(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyUSB1", B, devnum=6)
        self.ticks(10)
        self.assertEqual(self.connected_keys(), [KB, KA] if KB < KA else [KA, KB])
        ea, eb = self.eng(KA), self.eng(KB)
        self.assertIsNot(ea.transport, eb.transport)
        self.assertIsNot(ea.state, eb.state)
        pub, priv = self.status()
        self.assertEqual(len([r for r in pub["radios"] if r["live"]]), 2)
        self.assertEqual({r["connection"]["state"] for r in pub["radios"]}, {"connected"})
        self.assertEqual(priv["schema"], 3)

    def test_identical_generic_serials_share_one_by_id_name_and_both_connect(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyUSB1", B, devnum=6)               # same name: udev keeps one by-id link
        self.assertEqual(len(os.listdir(self.by_id)), 1)
        devs = mesh.discover(self.by_id, self.sys)
        self.assertEqual(len(devs), 2)                  # both visible (sysfs), unlike by-id
        self.assertEqual({d["serial"] for d in devs}, {"0001"})
        self.assertTrue(all(d["collision"] and d["id"].endswith("@" + d["tty"]) for d in devs))
        self.assertEqual(len({d["id"] for d in devs}), 2)
        self.ticks(10)
        self.assertEqual(len(self.connected_keys()), 2)

    def test_meshtastic_and_meshcore_together_keep_separate_data(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyACM0", None, kind="meshcore", name="usb-Espressif_companion-if00", serial="F00DCAFE1234",
                  vid="303a", pid="1001", devnum=7)
        self.ticks(45)     # a new MeshCore device: listen, Meshtastic stage, then MeshCore stage
        keys = self.connected_keys()
        self.assertEqual(len(keys), 2)
        mc = [k for k in keys if k.startswith("meshcore:")]
        self.assertEqual(len(mc), 1)
        emc, emt = self.eng(mc[0]), self.eng(KA)
        self.assertIn("a1b2c3d4e5f6", emc.state["nodes"])           # MeshCore contact
        self.assertNotIn("a1b2c3d4e5f6", emt.state["nodes"])
        self.assertNotEqual(emc.state_dir, emt.state_dir)

    def test_unplugging_one_radio_never_touches_the_other(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyUSB1", B, devnum=6)
        self.ticks(10)
        ea = self.eng(KA)
        tr, opened = ea.transport, self.opened.count("ttyUSB0")
        log_a = list(ea.state["conn_log"])
        self.unplug("ttyUSB1")
        self.ticks(6)
        self.assertIs(self.eng(KA), ea)
        self.assertIs(ea.transport, tr)                         # same session, never re-opened
        self.assertEqual(self.opened.count("ttyUSB0"), opened)
        self.assertEqual(ea.state["conn_log"], log_a)
        self.assertIn(KB, self.h.dormant)                        # history kept, not live
        pub, _ = self.status()
        rb = [r for r in pub["radios"] if not r["live"]]
        self.assertEqual(len(rb), 1)
        self.assertEqual(rb[0]["connection"]["state"], "disconnected")
        self.plug("ttyUSB1", B, devnum=16)                       # back again (re-enumerated)
        self.ticks(10)
        self.assertEqual(len(self.connected_keys()), 2)
        self.assertNotIn(KB, self.h.dormant)

    def test_one_radio_rebooting_leaves_the_other_connected(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyUSB1", B, devnum=6)
        self.ticks(10)
        ea, eb = self.eng(KA), self.eng(KB)
        eb.handle({"type": "rebooted"})
        self.assertEqual(eb.conn["state"], "connecting")
        self.assertEqual(ea.conn["state"], "connected")
        states = []
        for _ in range(8):
            self.ticks(1)
            states.append(ea.conn["state"])
        self.assertEqual(set(states), {"connected"})
        self.assertEqual(eb.conn["state"], "connected")
        self.assertIs(self.eng(KB), eb)

    def test_internal_radio_moves_ports_and_keeps_history_and_designation(self):
        self.sel({"internal_radios": [KA]})
        self.plug("ttyUSB0", A, devnum=5)
        self.ticks(8)
        self.eng(KA).handle({"type": "node", "node_id": "!00c0ffee", "name": "Ridge", "via": "live", "last_heard": self.t[0]})
        self.unplug("ttyUSB0")
        self.ticks(5)
        self.plug("ttyUSB3", A, devnum=30)                      # another port / powered hub
        self.ticks(8)
        e = self.eng(KA)
        self.assertIn("!00c0ffee", e.state["nodes"])
        self.assertEqual(e.placement(self.h.sel), "internal")
        pub, _ = self.status()
        self.assertEqual([r["designation"] for r in pub["radios"] if r["live"]], ["internal"])
        self.assertEqual(pub["link"]["placement"], "internal")      # primary = internal radio

    def test_other_radio_on_the_internal_radios_port_is_external_with_its_own_store(self):
        self.sel({"internal_radios": [KA]})
        self.plug("ttyUSB0", A, devnum=5)
        self.ticks(8)
        self.eng(KA).handle({"type": "node", "node_id": "!00c0ffee", "name": "Ridge", "via": "live", "last_heard": self.t[0]})
        self.unplug("ttyUSB0")
        self.ticks(5)
        self.plug("ttyUSB0", B, devnum=40)
        self.ticks(8)
        eb = self.eng(KB)
        self.assertEqual(eb.placement(self.h.sel), "external")
        self.assertFalse(eb.radio_view()["internal"])
        self.assertNotIn("!00c0ffee", eb.state["nodes"])        # A's history did not follow the port
        self.assertIn(KA, self.h.dormant)

    def test_unknown_device_fails_alone(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.ticks(8)
        ea = self.eng(KA)
        tr = ea.transport
        self.plug("ttyACM2", None, kind="silent", name="usb-Arduino_Uno-if00", serial="85735313", vid="2341", pid="0043", devnum=9)
        self.put("selection.json", {"mode": "auto", "auto_identify_new": True,
                                    "approve": ["2341:0043:85735313"]})        # operator clicked Identify
        self.ticks(240, step=2)                       # two identification attempts, 90 s apart
        self.assertIs(ea.transport, tr)
        self.assertEqual(ea.conn["state"], "connected")
        _, priv = self.status()
        ard = [d for d in priv["devices"] if d["tty"] == "ttyACM2"][0]
        self.assertEqual(ard["probe"]["state"], "unidentified")
        self.assertEqual(len([e for e in self.h.engines if e.transport]), 1)

    def test_histories_and_channels_are_per_radio(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyUSB1", B, devnum=6)
        self.ticks(10)
        ea, eb = self.eng(KA), self.eng(KB)
        ea.handle({"type": "message", "scope": "channel", "channel": 0, "from": "!00c0ffee", "text": "only on A",
                   "rx_time": self.t[0], "packet_id": 77})
        self.assertEqual([m["text"] for m in ea.state["messages"]], ["only on A"])
        self.assertEqual(eb.state["messages"], [])
        ca = {c["index"]: c for c in ea.channel_view()}
        cb = {c["index"]: c for c in eb.channel_view()}
        self.assertEqual(ca[0]["name"], cb[0]["name"])            # both "LongFast"
        self.assertNotEqual(ca[0]["ckey"], cb[0]["ckey"])        # but different channels
        pub, _ = self.status()
        ra = [r for r in pub["radios"] if r["messages"]]
        self.assertEqual(len(ra), 1)
        self.assertEqual(ra[0]["messages"][0]["text"], "only on A")

    def test_same_message_heard_by_two_radios_has_one_dedupe_key(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyUSB1", B, devnum=6)
        self.ticks(10)
        for e in (self.eng(KA), self.eng(KB)):
            e.handle({"type": "message", "scope": "channel", "channel": 0, "from": "!00c0ffee", "text": "hello all",
                      "rx_time": self.t[0], "packet_id": 4242})
            e.handle({"type": "node", "node_id": "!00c0ffee", "name": "Ridge", "via": "live", "last_heard": self.t[0]})
        pub, _ = self.status()
        mk = [m["mkey"] for r in pub["radios"] for m in r["messages"]]
        self.assertEqual(len(mk), 2)
        self.assertEqual(len(set(mk)), 1)
        self.assertEqual(pub["combined"]["public_messages_24h"], 1)
        self.assertEqual(pub["combined"]["heard_1h"], 1)          # one node, two radios
        self.assertNotIn("00c0ffee", json.dumps(pub))            # keys are opaque

    def test_privacy_isolation_in_public_status(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyUSB1", B, devnum=6)
        self.ticks(10)
        eb = self.eng(KB)
        eb.handle({"type": "message", "scope": "direct", "channel": None, "from": "!0000feed", "text": "SECRET DM",
                   "rx_time": self.t[0], "packet_id": 9})
        eb.handle({"type": "node", "node_id": "!0000feed", "name": "Hidden", "via": "live", "last_heard": self.t[0],
                   "position": {"lat": 45.51234, "lon": -122.40567}})
        pub, priv = self.status()
        txt = json.dumps(pub)
        for secret in ("SECRET DM", "e06e0dd4", "0badbeef", "0000feed", "45.51", "ttyUSB", "generic@", "Silicon_Labs", "\"serial\"", "usbdev"):
            self.assertNotIn(secret, txt)
        self.assertIn("SECRET DM", json.dumps(priv))
        self.assertTrue(all(r["label"] for r in pub["radios"]))

    def test_transmission_is_bound_to_one_verified_internal_radio(self):
        self.sel({"internal_radios": [KA]})
        self.put("policy.json", {"web_tx_enabled": True, "tx_channels": [0]})
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyUSB1", B, devnum=6)
        self.ticks(10)
        ea, eb = self.eng(KA), self.eng(KB)
        rva, rvb = ea.radio_view(), eb.radio_view()
        now = self.t[0]
        self.put("outbox.json", {"items": [
            {"id": "toA", "kind": "operator", "principal": "op", "channel": 0, "dest": None, "text": "via A",
             "status": "approved", "created": now, "approved_at": now, "radio": KA, "ckey": rva["channel_keys"][0]},
            {"id": "toB", "kind": "operator", "principal": "op", "channel": 0, "dest": None, "text": "via B",
             "status": "approved", "created": now, "approved_at": now, "radio": KB, "ckey": rvb["channel_keys"][0]},
            {"id": "toC", "kind": "operator", "principal": "op", "channel": 0, "dest": None, "text": "via C",
             "status": "approved", "created": now, "approved_at": now, "radio": "meshtastic:!12345678",
             "ckey": "meshtastic:!12345678:0:LongFast"},
        ]})
        self.ticks(4)
        self.assertIn(ea.state["tx"]["toA"]["state"], ("submitted", "accepted", "acknowledged"))
        self.assertNotIn("toA", eb.state["tx"])
        self.assertEqual(eb.state["tx"]["toB"]["state"], "failed")              # external: never sends
        self.assertIn("verified internal radio", eb.state["tx"]["toB"]["detail"])
        self.assertNotIn("toB", ea.state["tx"])                                  # never redirected to A
        self.assertFalse(any("toC" in e.state["tx"] for e in self.h.engines))   # its radio is absent: untouched
        sent_b = [f for f in self.transports["ttyUSB1"].radio.received if b"via" in f]
        self.assertEqual(sent_b, [])
        sent_a = [f for f in self.transports["ttyUSB0"].radio.received if b"via A" in f]
        self.assertEqual(len(sent_a), 1)

    def test_restart_restores_stores_refs_and_designation(self):
        self.sel({"internal_radios": [KA]})
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyUSB1", B, devnum=6)
        self.ticks(10)
        self.eng(KA).handle({"type": "node", "node_id": "!00c0ffee", "name": "Ridge", "via": "live", "last_heard": self.t[0]})
        refs = dict(self.h.reg["refs"])
        self.h.stop()
        self.h = self.make()                      # service restart / reboot
        self.assertEqual(self.h.reg["refs"], refs)
        self.assertEqual(set(self.h.dormant), {KA, KB})
        self.ticks(10)
        self.assertIn("!00c0ffee", self.eng(KA).state["nodes"])
        self.assertEqual(self.eng(KA).placement(self.h.sel), "internal")
        self.assertEqual(self.eng(KB).placement(self.h.sel), "external")

    def test_migration_copies_single_radio_history_to_an_archive(self):
        legacy_state = {"nodes": {"!0000aaaa": {"node_id": "!0000aaaa", "name": "Old", "heard_live": N - 100}},
                        "fingerprints": {"10c4:ea60:generic@ttyUSB0": {"protocol": "meshtastic"}},
                        "identities": {KA: {"protocol": "meshtastic", "node_id": "!e06e0dd4", "name": "PirateBox"}},
                        "activity": {}, "stats": {}, "conn_log": [], "tx": {}, "history": []}
        legacy_msgs = {"messages": [{"seq": 1, "scope": "channel", "channel": 0, "text": "old", "rx_time": N - 50,
                                     "std": True, "proto": "meshtastic", "radio": "!e06e0dd4"}], "direct": [], "seq": 1}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        st = os.path.join(tmp.name, "state")
        os.makedirs(st)
        for f, d in (("state.json", legacy_state), ("messages.json", legacy_msgs)):
            with open(os.path.join(st, f), "w") as fh:
                json.dump(d, fh)
        before = {f: open(os.path.join(st, f), "rb").read() for f in ("state.json", "messages.json")}
        h = hub_mod.Hub(self.data, st, self.run, self.by_id, self.sys, clock=lambda: self.t[0],
                        transport_factory=self.factory, log=self.logs.append)
        for f, b in before.items():
            self.assertEqual(open(os.path.join(st, f), "rb").read(), b)          # originals untouched
        self.assertIn("10c4:ea60:generic@ttyUSB0", h.reg["fingerprints"])
        self.assertIn(hub_mod.ARCHIVE_KEY, h.dormant)
        arch = h.dormant[hub_mod.ARCHIVE_KEY]
        self.assertIn("!0000aaaa", arch.state["nodes"])
        self.assertEqual([m["text"] for m in arch.state["messages"]], ["old"])
        self.assertNotIn(KA, h.dormant)            # not attributed to any radio
        h.write_status(force=True)
        pub = json.load(open(os.path.join(self.run, "public.json")))
        a = [r for r in pub["radios"] if r["designation"] == "archive"]
        self.assertEqual((len(a), a[0]["live"], a[0]["label"]), (1, False, "Earlier history"))
        h2 = hub_mod.Hub(self.data, st, self.run, self.by_id, self.sys, clock=lambda: self.t[0],
                         transport_factory=self.factory, log=self.logs.append)
        self.assertEqual(sorted(os.listdir(os.path.join(st, "radios"))), [hub_mod.slug(hub_mod.ARCHIVE_KEY)])  # once only
        self.assertIn(hub_mod.ARCHIVE_KEY, h2.dormant)

    def test_one_radio_plus_archive_is_single_radio_with_continuous_history(self):
        """Live situation after installing 2.0: the dedicated radio plus the
        migrated earlier history. Not two radios; one timeline."""
        hour = str(N - 7200 - (N - 7200) % 3600)
        legacy_state = {"nodes": {"!00c0ffee": {"node_id": "!00c0ffee", "name": "Ridge", "heard_live": N - 7000}},
                        "activity": {hour: [40, 0, 5, 3.0, 0.4, 60]}, "stats": {"last_packet_at": N - 7000},
                        "conn_log": [], "tx": {}, "history": [], "identities": {}, "fingerprints": {}}
        legacy_msgs = {"messages": [{"seq": 7, "scope": "channel", "channel": 0, "text": "earlier", "rx_time": N - 7000,
                                     "std": True, "proto": "meshtastic", "radio": "!e06e0dd4"}], "direct": [], "seq": 7}
        for f, d in (("state.json", legacy_state), ("messages.json", legacy_msgs)):
            with open(os.path.join(self.state, f), "w") as fh:
                json.dump(d, fh)
        self.sel({"internal_radios": [KA]})
        self.h = self.make()
        self.plug("ttyUSB0", A, devnum=5)
        self.ticks(8)
        e = self.eng(KA)
        e.handle({"type": "message", "scope": "channel", "channel": 0, "from": "!0000beef", "text": "now",
                  "rx_time": self.t[0], "packet_id": 5})
        self.assertGreater(e.state["messages"][-1]["seq"], 7)            # continues after the archive
        pub, priv = self.status()
        self.assertEqual(pub["combined"]["radios_real"], 1)
        self.assertEqual(pub["link"]["placement"], "internal")
        self.assertEqual(pub["activity"]["heard_ever"], 1 + len([n for n in e.state["nodes"].values() if n.get("heard_live")]))
        self.assertIn(40, [r[1] for r in pub["activity"]["history"]])   # earlier hour still in the chart
        self.assertEqual(sorted(m["text"] for m in priv["messages"]), ["earlier", "now"])
        self.assertEqual(len({m["seq"] for m in priv["messages"]}), 2)
        self.assertNotIn("!00c0ffee", e.state["nodes"])                  # stored files unchanged
        self.h.stop()
        self.h = self.make()                                              # restart: numbering not bumped again
        self.ticks(8)
        self.assertEqual(self.eng(KA).state["seq"], e.state["seq"])

    def test_single_radio_status_keeps_the_old_top_level_shape(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.ticks(8)
        pub, priv = self.status()
        for k in ("connection", "protocol", "channels", "messages", "nodes", "activity", "radio", "link", "identity"):
            self.assertIn(k, pub)
        self.assertEqual(pub["connection"]["state"], "connected")
        self.assertEqual(pub["primary"], pub["radios"][0]["ref"])
        self.assertEqual(len(pub["radios"]), 1)
        self.assertEqual(priv["identity"]["node_id"], "!e06e0dd4")
        self.assertEqual(priv["devices"][0]["radio"], pub["radios"][0]["ref"])

    def test_supervisor_never_opened(self):
        self.sel({"internal_radios": [KA], "approve": ["1a86:55d4:5CBB028993"]})
        self.plug("ttyACM0", A, name="usb-1a86_USB_Single_Serial_5CBB028993-if00", serial="5CBB028993",
                  vid="1a86", pid="55d4", devnum=3)
        self.ticks(20)
        self.assertEqual(self.opened, [])
        _, priv = self.status()
        self.assertTrue(priv["devices"][0]["reserved"])

    def test_same_radio_on_two_usb_devices_is_connected_once(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyACM0", A, name="usb-Espressif_native-if00", serial="DEADBEEF0001", vid="303a", pid="1001", devnum=6)
        self.ticks(12)
        self.assertEqual(self.connected_keys(), [KA])
        self.assertEqual(sum(1 for e in self.h.engines if e.transport), 1)

    def test_capacity_limit(self):
        for i in range(hub_mod.MAX_LIVE + 1):
            self.plug(f"ttyUSB{i}", 0x10000000 + i, devnum=10 + i)
        self.ticks(12)
        self.assertEqual(len(self.connected_keys()), hub_mod.MAX_LIVE)
        _, priv = self.status()
        self.assertEqual(sum(1 for d in priv["devices"] if (d["probe"] or {}).get("state") == "awaiting_capacity"), 1)

    def test_off_and_manual_modes(self):
        self.plug("ttyUSB0", A, devnum=5)
        self.plug("ttyUSB1", B, devnum=6)
        self.ticks(10)
        self.put("selection.json", {"mode": "off"})
        self.ticks(3)
        self.assertEqual([e for e in self.h.engines if e.transport], [])
        pub, _ = self.status()
        self.assertEqual(pub["connection"]["state"], "no_radio")
        dev = [d for d in mesh.discover(self.by_id, self.sys) if d["tty"] == "ttyUSB1"][0]
        self.put("selection.json", {"mode": "manual", "protocol": "meshtastic", "device": dev["id"]})
        self.ticks(8)
        self.assertEqual(self.connected_keys(), [KB])      # exactly the chosen one

    def test_new_devices_still_wait_for_approval(self):
        mesh.BRIDGE_VENDORS = self._bridges
        self.put("selection.json", {"mode": "auto"})
        self.plug("ttyUSB0", A, devnum=5)
        self.ticks(10)
        self.assertEqual(self.opened, [])
        _, priv = self.status()
        self.assertEqual(priv["devices"][0]["probe"]["state"], "awaiting_approval")


class _Silent:
    def read(self):
        return b""

    def write(self, data):
        pass

    def close(self):
        pass


if __name__ == "__main__":
    unittest.main()

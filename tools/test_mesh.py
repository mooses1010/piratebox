"""PirateBox Mesh tests (docs/MESH-DESIGN.md §10). Simulated radios only -
nothing here opens a serial port or transmits. Run: python3 tools/test_mesh.py"""
import json
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import piratebox_mesh as mesh  # noqa: E402
import piratebox_mesh_policy as pol  # noqa: E402
import piratebox_mesh_proto as P  # noqa: E402

N = 1796425000.0


class Proto(unittest.TestCase):
    def test_pb_roundtrip(self):
        b = P.pb_field(1, 150) + P.pb_field(2, "hi") + P.pb_field(3, 7, "fixed32") + P.pb_field(4, -1)
        d = P.pb_decode(b)
        self.assertEqual((d[1][0], d[2][0], P._u32(d[3][0]), P._i32(d[4][0])), (150, b"hi", 7, -1))
        with self.assertRaises(P.ProtocolError):
            P.pb_decode(b"\x0a\x05ab")

    def test_meshtastic_guard_refuses_non_text(self):
        a = P.Meshtastic()
        for bad in (P.pb_field(1, P.pb_field(4, P.pb_field(1, 6) + P.pb_field(2, b"x"))),   # ADMIN_APP packet
                    P.pb_field(1, P.pb_field(4, P.pb_field(1, 3))),                          # position
                    P.pb_field(1, P.pb_field(5, b"cipher")),                                 # pre-encrypted
                    P.pb_field(4, 1),                                                        # disconnect
                    P.pb_field(2, b"\x00")):                                                 # unknown field
            with self.assertRaises(P.Refused):
                a._guard(bad)
        pid, frame = a.text_frame("hello", channel=0)
        self.assertEqual(frame[:2], b"\x94\xc3")

    def test_meshcore_guard_refuses_config_and_cli(self):
        a = P.MeshCore()
        for cmd in (6, 8, 9, 11, 12, 13, 14, 15, 18, 19, 21, 25, 26, 37, 38, 41, 51, 55, 7):
            with self.assertRaises(P.Refused, msg=cmd):
                a._guard(bytes([cmd, 0, 0]))
        with self.assertRaises(P.Refused):
            a._guard(bytes([P.CMD_SEND_CHANNEL_TXT_MSG, 1, 0]) + b"\0\0\0\0reboot")  # CLI text type
        ref, frame = a.text_frame("hi", channel=0)
        self.assertEqual(frame[0], 0x3C)

    def test_text_limits(self):
        with self.assertRaises(P.ProtocolError):
            P.Meshtastic().text_frame("x" * 201)
        with self.assertRaises(P.ProtocolError):
            P.MeshCore().text_frame("x" * 131)

    def _session(self, protocol):
        r, a = P.MockRadio(protocol, now=lambda: N), P.ADAPTERS[protocol](now=lambda: N)
        for f in a.handshake(42):
            r.write(f)
        return r, a, a.feed(r.read())

    def test_meshtastic_session_drops_secrets(self):
        r, a, ev = self._session("meshtastic")
        blob = json.dumps(ev, default=str)
        self.assertNotIn("SECRETKEY", blob)
        self.assertNotIn("psk", blob)
        self.assertIn({"type": "ready"}, ev)
        chans = [e for e in ev if e["type"] == "channel"]
        self.assertEqual([c["name"] for c in chans], ["Primary", "Family"])
        self.assertTrue(any(e.get("region") == "US" for e in ev))
        r.inject_text("hello", 0)
        msg = [e for e in a.feed(r.read()) if e["type"] == "message"][0]
        self.assertEqual((msg["text"], msg["scope"], msg["hops"], msg["from"]), ("hello", "channel", 1, "!0badc0de"))

    def test_meshtastic_ack_and_routing_error(self):
        a = P.Meshtastic()
        a.my_num = 5
        ack = P.pb_field(2, P.pb_field(1, 5, "fixed32") + P.pb_field(4, P.pb_field(1, P.PORT_ROUTING) + P.pb_field(2, P.pb_field(3, 0)) + P.pb_field(6, 99, "fixed32")))
        self.assertEqual(a.from_radio(ack)[0]["state"], "acknowledged")
        nak = P.pb_field(2, P.pb_field(1, 9, "fixed32") + P.pb_field(4, P.pb_field(1, P.PORT_ROUTING) + P.pb_field(2, P.pb_field(3, 3)) + P.pb_field(6, 99, "fixed32")))
        self.assertEqual(a.from_radio(nak)[0], {"type": "tx", "ref": 99, "state": "failed", "detail": "timeout"})

    def test_meshcore_session_keeps_only_key_prefix(self):
        r, a, ev = self._session("meshcore")
        node = [e for e in ev if e["type"] == "node"][0]
        self.assertEqual(node["node_id"], "a1b2c3d4e5f6")
        self.assertNotIn("1111111111", json.dumps(ev))
        r.inject_text("hello core", 0)
        ev2 = a.feed(r.read())
        msg = [e for e in ev2 if e["type"] == "message"][0]
        self.assertEqual((msg["from"], msg["text"], msg["snr"]), ("Ridge", "hello core", 5.5))
        ref, fr = a.text_frame("out", channel=0)
        r.write(fr)
        tx = [e for e in a.feed(r.read()) if e["type"] == "tx"][0]
        self.assertEqual((tx["ref"], tx["state"]), (ref, "accepted"))
        conf = a.from_radio(bytes([P.PUSH_SEND_CONFIRMED]) + struct.pack("<II", 0xABCD, 900))
        self.assertEqual(conf[0]["radio_ack_code"], 0xABCD)

    def test_garbage_is_ignored(self):
        a = P.Meshtastic()
        self.assertEqual(a.feed(b"INFO | boot log text\r\n" + b"\x94\xc3\xff\xff" + os.urandom(64)), [])
        c = P.MeshCore()
        c.feed(b">\x05\x00\xff\xff\xff\xff\xff" + b"noise")


class Policy(unittest.TestCase):
    def setUp(self):
        self.p = pol.clean_policy({"web_tx_enabled": True, "tx_channels": [0], "limits": {"spacing_s": 5, "cooldown_s": 0}})
        self.radio = {"connected": True, "ready": True, "max_text_bytes": 200, "channel_util": 5.0, "direct_messages": True}

    def e(self, kind="guest", principal="g1", text="hi", **kw):
        return {"id": "x", "kind": kind, "principal": principal, "channel": 0, "dest": None, "text": text, "created": N} | kw

    def hist(self, n, kind="guest", principal="g1", ago=100):
        return [{"at": N - ago - i * 6, "kind": kind, "principal": principal, "hash": f"h{i}{principal}", "airtime": 0.9} for i in range(n)]

    def test_defaults_are_safe(self):
        d = pol.clean_policy(None)
        self.assertFalse(d["web_tx_enabled"])
        self.assertEqual((d["public_channels"], d["tx_channels"]), ([], []))
        self.assertFalse(d["show_positions"] or d["allow_operator_over_wifi"] or d["show_nodes_public"])
        self.assertEqual(pol.decide(self.e(), [], d, self.radio, N)[0], "fail")  # channel not open
        d["tx_channels"] = [0]
        self.assertEqual(pol.decide(self.e(), [], d, self.radio, N), ("wait", "website transmission is switched off by the operator"))

    def test_clamping(self):
        c = pol.clean_policy({"limits": {"guest_per_window": 999, "max_text_bytes": 5, "spacing_s": True}, "tx_channels": [0, 99, "1", True]})
        self.assertEqual((c["limits"]["guest_per_window"], c["limits"]["max_text_bytes"], c["limits"]["spacing_s"], c["tx_channels"]), (10, 20, 20, [0]))

    def test_guest_limits(self):
        self.assertEqual(pol.decide(self.e(), self.hist(2), self.p, self.radio, N)[0], "send")
        self.assertEqual(pol.decide(self.e(), self.hist(3), self.p, self.radio, N), ("wait", "personal limit reached"))
        others = sum((self.hist(2, principal=f"o{i}", ago=100 + i) for i in range(5)), [])
        self.assertEqual(pol.decide(self.e(), others, self.p, self.radio, N), ("wait", "combined guest limit reached"))

    def test_operator_reserve(self):
        busy = sum((self.hist(3, kind="trusted", principal=f"t{i}", ago=50 + i) for i in range(5)), [])
        self.assertEqual(pol.decide(self.e(kind="trusted", principal="t9"), busy, self.p, self.radio, N)[0], "wait")
        self.assertEqual(pol.decide(self.e(kind="operator", principal="op"), busy, self.p, self.radio, N)[0], "send")
        full = busy + self.hist(5, kind="operator", principal="op", ago=40)
        self.assertEqual(pol.decide(self.e(kind="operator", principal="op"), full, self.p, self.radio, N)[0], "wait")

    def test_spacing_cooldown_dedupe(self):
        h = [{"at": N - 2, "kind": "operator", "principal": "op", "hash": "z"}]
        self.assertEqual(pol.decide(self.e(), h, self.p, self.radio, N), ("wait", "spacing between messages"))
        h = [{"at": N - 300, "kind": "guest", "principal": "g2", "hash": pol.text_hash(0, None, "Hi  there")}]
        self.assertEqual(pol.decide(self.e(text="hi there"), h, self.p, self.radio, N)[0], "fail")

    def test_channel_util_and_size_and_dm(self):
        busy = dict(self.radio, channel_util=30.0)
        self.assertEqual(pol.decide(self.e(), [], self.p, busy, N)[0], "wait")
        self.assertEqual(pol.decide(self.e(kind="trusted"), [], self.p, busy, N)[0], "send")
        self.assertEqual(pol.decide(self.e(text="x" * 151), [], self.p, self.radio, N)[0], "fail")
        self.assertEqual(pol.decide(self.e(dest="!0badc0de"), [], self.p, self.radio, N)[0], "fail")
        self.assertEqual(pol.decide(self.e(dest="!0badc0de", pass_limits={"dm": True}), [], self.p, self.radio, N)[0], "send")
        self.assertEqual(pol.decide(self.e(kind="operator", channel=3), [], self.p, self.radio, N)[0], "send")

    def test_expiry_and_no_radio(self):
        self.assertEqual(pol.decide(self.e(created=N - 7200), [], self.p, self.radio, N)[0], "fail")
        self.assertEqual(pol.decide(self.e(), [], self.p, {"connected": False}, N), ("wait", "no radio connected"))

    def test_airtime(self):
        self.assertAlmostEqual(pol.lora_airtime_s(50), 0.641, places=3)  # SF11/250k/4-5: 20.25+58 symbols x 8.192 ms
        self.assertLess(pol.estimate_airtime(50, "ShortFast"), pol.estimate_airtime(50, "LongFast"))


class Engine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.data, self.by_id, self.sys = os.path.join(d, "data"), os.path.join(d, "by-id"), os.path.join(d, "sys")
        os.makedirs(self.data)
        os.makedirs(self.by_id)
        self.t = [N]
        self.opened = []
        self.radios = {}

        def factory(sel, dev):
            self.opened.append(dev["id"])
            t = mesh.MockTransport(sel["protocol"].replace("mock-", ""))
            t.radio.now = lambda: self.t[0]
            self.radios["r"] = t.radio
            return t
        self.m = mesh.Mesh(self.data, os.path.join(d, "state"), os.path.join(d, "run"), self.by_id, self.sys,
                           clock=lambda: self.t[0], transport_factory=factory, log=lambda m: None)

    def tearDown(self):
        self.tmp.cleanup()

    def fake_device(self, name, tty, serial, vid="303a", pid="1001"):
        devdir = os.path.join(self.sys, "devices", tty)
        os.makedirs(os.path.join(devdir, "iface"), exist_ok=True)
        for k, v in (("idVendor", vid), ("idProduct", pid), ("serial", serial), ("product", "Radio")):
            open(os.path.join(devdir, k), "w").write(v)
        os.makedirs(os.path.join(self.sys, "class/tty", tty), exist_ok=True)
        os.symlink(os.path.join(devdir, "iface"), os.path.join(self.sys, "class/tty", tty, "device"))
        os.symlink(f"/dev/{tty}", os.path.join(self.by_id, name))

    def put(self, name, data):
        json.dump(data, open(os.path.join(self.data, name), "w"))

    def run_ticks(self, n=3, step=6):
        for _ in range(n):
            self.m.tick()
            self.t[0] += step

    def test_discovery_reserves_supervisor_and_hints(self):
        self.fake_device("usb-1a86_USB_Single_Serial_5CBB028993-if00", "ttyACM0", "5CBB028993", "1a86", "55d3")
        self.fake_device("usb-Espressif_heltec-if00", "ttyACM1", "ABC")
        devs = {d["id"]: d for d in mesh.discover(self.by_id, self.sys)}
        self.assertTrue(devs["usb-1a86_USB_Single_Serial_5CBB028993-if00"]["reserved"])
        self.assertIn("Espressif", devs["usb-Espressif_heltec-if00"]["hint"])

    def test_nothing_opened_without_selection(self):
        self.fake_device("usb-Espressif_heltec-if00", "ttyACM1", "ABC")
        self.run_ticks()
        self.assertEqual(self.opened, [])
        self.assertEqual(self.m.conn["state"], "no_radio")

    def test_reserved_device_never_opened_even_if_selected(self):
        self.fake_device("usb-1a86_USB_Single_Serial_5CBB028993-if00", "ttyACM0", "5CBB028993", "1a86", "55d3")
        self.put("selection.json", {"enabled": True, "protocol": "meshtastic", "device": "usb-1a86_USB_Single_Serial_5CBB028993-if00"})
        self.run_ticks()
        self.assertEqual(self.opened, [])
        self.assertIn("reserved", self.m.conn["detail"])

    def test_serial_mismatch_not_opened(self):
        self.fake_device("usb-Espressif_heltec-if00", "ttyACM1", "ABC")
        self.put("selection.json", {"enabled": True, "protocol": "meshtastic", "device": "usb-Espressif_heltec-if00", "serial": "OTHER"})
        self.run_ticks()
        self.assertEqual(self.opened, [])

    def test_full_flow_mock_and_tx_off_by_default(self):
        self.put("selection.json", {"enabled": True, "protocol": "mock-meshtastic"})
        self.put("policy.json", {"tx_channels": [0]})  # channel open, but website transmission left at its default (off)
        self.put("outbox.json", {"items": [{"id": "m1", "kind": "guest", "principal": "g1", "channel": 0, "dest": None,
                                            "text": "hello", "status": "approved", "created": N}]})
        self.run_ticks(3)
        self.assertEqual(self.m.conn["state"], "connected")
        self.assertEqual(self.m.state["tx"]["m1"]["state"], "queued")  # policy default: channel closed / tx off
        sent = [f for f in self.radios["r"].received if f[:2] == b"\x94\xc3" and P.pb_decode(f[4:]).get(1)]
        self.assertEqual(sent, [])
        self.put("policy.json", {"web_tx_enabled": True, "tx_channels": [0], "public_channels": [0]})
        self.run_ticks(3)
        self.assertIn(self.m.state["tx"]["m1"]["state"], ("accepted",))
        # visitor view: public channel only, no direct messages, no identity, no positions
        self.radios["r"].inject_text("to everyone", 0)
        self.radios["r"].inject_text("family only", 1)
        self.radios["r"].inject_text("psst", 0, to=0x1A2B3C4D)
        self.run_ticks(2)
        pub = json.load(open(os.path.join(self.m.run_dir, "public.json")))
        texts = [m["text"] for m in pub["messages"]]
        self.assertIn("to everyone", texts)
        self.assertIn("hello", texts)
        self.assertNotIn("family only", texts)
        self.assertNotIn("psst", json.dumps(pub))
        self.assertEqual(pub["identity"], {})
        self.assertEqual(pub["nodes"], [])
        priv = json.load(open(os.path.join(self.m.run_dir, "private.json")))
        self.assertEqual(priv["direct"][0]["text"], "psst")
        self.assertEqual(oct(os.stat(os.path.join(self.m.run_dir, "private.json")).st_mode & 0o777), "0o640")

    def test_rejected_or_pending_never_sent(self):
        self.put("selection.json", {"enabled": True, "protocol": "mock-meshcore"})
        self.put("policy.json", {"web_tx_enabled": True, "tx_channels": [0]})
        self.put("outbox.json", {"items": [
            {"id": "p", "kind": "visitor", "principal": "v", "channel": 0, "text": "pending", "status": "pending_review", "created": N},
            {"id": "r", "kind": "guest", "principal": "g", "channel": 0, "text": "rejected", "status": "rejected", "created": N}]})
        self.run_ticks(4)
        self.assertEqual(self.m.state["tx"], {})
        self.assertFalse(any(f[3] in (2, 3) for f in self.radios["r"].received))

    def test_port_held_by_another_daemon_is_not_shared(self):
        import serial
        master, slave = os.openpty()
        path = os.ttyname(slave)
        holder = serial.Serial(path, 115200, exclusive=True)  # e.g. the ESP32 supervisor
        try:
            with self.assertRaises(Exception):
                mesh.SerialTransport(path)
        finally:
            holder.close()
            os.close(master)
            os.close(slave)

    def test_unplug_then_replug_reconnects_same_device(self):
        self.fake_device("usb-Espressif_heltec-if00", "ttyACM1", "ABC")
        self.put("selection.json", {"enabled": True, "protocol": "meshtastic", "device": "usb-Espressif_heltec-if00", "serial": "ABC"})
        self.run_ticks(2)
        self.assertEqual(self.opened, ["usb-Espressif_heltec-if00"])
        os.unlink(os.path.join(self.by_id, "usb-Espressif_heltec-if00"))
        self.run_ticks(2)
        self.assertEqual(self.m.conn["state"], "disconnected")
        os.symlink("/dev/ttyACM1", os.path.join(self.by_id, "usb-Espressif_heltec-if00"))
        self.run_ticks(3, step=10)
        self.assertEqual(self.opened, ["usb-Espressif_heltec-if00"] * 2)

    def test_sandbox_eperm_explains_the_fix(self):
        # 2026-12-05 physical test: DeviceAllow=char-ttyUSB resolved before the
        # cp210x/usbserial driver existed -> EPERM despite dialout.
        def factory(sel, dev):
            raise OSError("[Errno 1] could not open port /dev/ttyUSB0: [Errno 1] Operation not permitted")
        self.m.transport_factory = factory
        self.fake_device("usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0", "ttyUSB0", "0001", "10c4", "ea60")
        self.put("selection.json", {"enabled": True, "protocol": "meshtastic",
                                    "device": "usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0", "serial": "0001"})
        self.run_ticks(2)
        self.assertEqual(self.m.conn["state"], "error")
        self.assertIn("setup_piratebox_mesh.sh", self.m.conn["detail"])

    def test_silent_radio_gets_bounded_handshake_retries(self):
        # 2026-12-05: opening a CP2102 port rebooted the ESP32 radio, which lost
        # the one want_config sent during its boot and stayed "connecting".
        writes = []

        class Silent:
            def read(self):
                return b""

            def write(self, data):
                writes.append(bytes(data))

            def close(self):
                pass
        self.m.transport_factory = lambda sel, dev: Silent()
        self.fake_device("usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0", "ttyUSB0", "0001", "10c4", "ea60")
        self.put("selection.json", {"enabled": True, "protocol": "meshtastic",
                                    "device": "usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0", "serial": "0001"})
        self.run_ticks(1)
        first = len(writes)
        self.assertEqual(self.m.conn["state"], "connecting")
        self.run_ticks(4, step=6)                    # 24 s later: one retry
        self.assertEqual(len(writes), first * 2)
        for _ in range(30):                          # gives up, bounded
            self.run_ticks(1, step=6)
            if self.m.conn["state"] == "error":
                break
        self.assertEqual(self.m.conn["state"], "error")
        self.assertIn("did not answer", self.m.conn["detail"])
        self.assertLessEqual(len(writes), first * mesh.HANDSHAKE_MAX_TRIES + 2)
        # every retry is the same read-only request (want_config), nothing else
        mt = mesh.proto.ADAPTERS["meshtastic"]()
        wake = mt.handshake(nonce=1)[0]
        for w in writes:   # wake bytes, want_config (field 3) or heartbeat (field 7)
            self.assertTrue(w == wake or w[4:5] in (bytes([0x18]), bytes([0x3a])), w[:8])

    def test_cached_vs_live_nodes_and_external_power(self):
        # 2026-12-05 physical test: 201 nodes arrive from the radio's stored
        # NodeDB on connect; several report battery 101 (= external power).
        self.m.handle({"type": "node", "node_id": "!0000abcd", "name": "Old", "battery": 101,
                       "last_heard": N - 86400 * 9, "via": "radio_db"})
        n = self.m.state["nodes"]["!0000abcd"]
        self.assertNotIn("heard_live", n)
        self.assertNotIn("via", n)
        self.assertTrue(n["ext_power"])
        self.assertNotEqual(n.get("battery"), 101)
        self.m.handle({"type": "node", "node_id": "!0000abcd", "snr": 4.5, "via": "live"})
        self.assertEqual(n["heard_live"], self.t[0])
        self.m.handle({"type": "node", "node_id": "!0000abcd", "battery": 76, "via": "live"})
        self.assertEqual((n["battery"], n["ext_power"]), (76, False))
        self.m.handle({"type": "radio", "battery": 101, "channel_util": 2.0})
        self.assertTrue(self.m.radio["ext_power"])
        self.assertNotIn("battery", self.m.radio)
        # the protocol layer tags the source
        mt = P.ADAPTERS["meshtastic"]()
        ev = mt._node_info({1: [0x1234], 5: [N]})
        self.assertEqual(ev[0]["via"], "radio_db")

    def test_activity_counts_only_live_traffic(self):
        for i in range(50):   # the radio's stored list: not activity
            self.m.handle({"type": "node", "node_id": f"!db{i:06x}", "name": f"N{i}", "via": "radio_db",
                           "last_heard": N - 99999})
        self.m.handle({"type": "node", "node_id": "!00000001", "snr": 3.0, "via": "live", "pkt": "position"})
        self.m.handle({"type": "node", "node_id": "!00000001", "via": "live"})
        self.m.handle({"type": "node", "node_id": "!00000002", "via": "live"})
        self.m.handle({"type": "message", "scope": "channel", "channel": 0, "from": "!00000003", "text": "hi",
                       "packet_id": 9, "mine": False, "rx_time": N})
        a = self.m.activity_summary()
        self.assertEqual(a["known_nodes"], 53)
        self.assertEqual((a["heard_1h"], a["heard_24h"], a["heard_ever"]), (3, 3, 3))
        self.assertEqual((a["packets_1h"], a["messages_24h"]), (4, 1))
        self.assertEqual(a["history"][-1][1:], [4, 1, 3])
        self.assertEqual(len(a["history"]), 24)
        self.assertNotIn("pkt", self.m.state["nodes"]["!00000001"])
        # restart mid-hour: distinct-node count is not inflated by re-hearing
        self.m._hour_nodes = None
        self.m.handle({"type": "node", "node_id": "!00000002", "via": "live"})
        self.assertEqual(self.m.activity_summary()["history"][-1][3], 3)

    def test_public_view_respects_visibility_policy(self):
        self.m.identity.update({"name": "Base", "region": "US", "modem": "LongFast"})
        self.m.channels = {"0": {"index": 0, "name": "LongFast", "role": "primary"},
                           "1": {"index": 1, "name": "Family", "role": "secondary"}}
        self.m.handle({"type": "node", "node_id": "!0000beef", "name": "Old", "via": "radio_db",
                       "position": {"lat": 45.51234, "lon": -122.43456}})
        self.m.handle({"type": "node", "node_id": "!0000cafe", "name": "Live", "short": "LV", "via": "live",
                       "position": {"lat": 45.51234, "lon": -122.43456}})
        pp = pol.clean_policy({})
        pub, priv = self.m.status(pp)
        dump = json.dumps(pub)
        self.assertEqual(pub["nodes"], [])
        self.assertEqual(pub["radio_settings"], {})
        self.assertEqual(pub["channels"], [])
        self.assertEqual(pub["activity"]["heard_24h"], 1)            # anonymous counts on by default
        self.assertIn("history", pub["activity"])
        for secret in ("Base", "Live", "cafe", "Family", "45.5"):
            self.assertNotIn(secret, dump)
        self.assertEqual(priv["activity"]["known_nodes"], 2)
        pp = pol.clean_policy({"show_nodes_public": True, "show_positions": True,
                                   "show_channel_names_public": True, "show_radio_settings_public": True,
                                   "show_stats_public": False, "show_history_public": False})
        pub, _ = self.m.status(pp)
        self.assertEqual([n["name"] for n in pub["nodes"]], ["Live"])  # never the stored list
        self.assertNotIn("node_id", pub["nodes"][0])
        self.assertEqual(pub["nodes"][0]["position"], {"lat": 45.5, "lon": -122.4, "precision": "area"})
        self.assertEqual({c["name"]: c["readable"] for c in pub["channels"]}, {"LongFast": False, "Family": False})
        self.assertEqual(pub["radio_settings"], {"region": "US", "modem": "LongFast"})
        self.assertEqual(pub["activity"], {})
        self.assertEqual(pub["radio"], {})
        pp = pol.clean_policy({"show_nodes_public": True, "show_node_ids_public": True,
                                   "show_positions": True, "position_precision": "approx"})
        pub, _ = self.m.status(pp)
        self.assertEqual(pub["nodes"][0]["node_id"], "!0000cafe")
        self.assertEqual(pub["nodes"][0]["position"]["lat"], 45.51)
        self.assertEqual(pol.clean_policy({"position_precision": "street"})["position_precision"], "area")

    def test_live_position_and_telemetry_packets(self):
        mt = P.ADAPTERS["meshtastic"]()
        mt.my_num = 0x1111

        def pkt(port, payload, frm=0x2222):
            data = P.pb_field(1, port) + P.pb_field(2, payload, "bytes")
            return P.pb_decode(P.pb_field(1, frm, "fixed32") + P.pb_field(2, P.MT_BROADCAST, "fixed32")
                               + P.pb_field(4, data, "bytes") + P.pb_field(7, N, "fixed32"))
        pos = P.pb_field(1, int(45.5 * 1e7), "fixed32") + P.pb_field(2, int(-122.4 * 1e7) & 0xFFFFFFFF, "fixed32")
        ev = mt._packet(pkt(P.PORT_POSITION, pos))
        self.assertEqual(ev[0]["position"], {"lat": 45.5, "lon": -122.4})
        self.assertEqual(ev[0]["via"], "live")
        dm = P.pb_field(1, 101) + P.pb_field(2, 4.1, "float") + P.pb_field(3, 7.5, "float")
        ev = mt._packet(pkt(P.PORT_TELEMETRY, P.pb_field(2, dm, "bytes"), frm=0x1111))
        self.assertEqual(ev[0]["battery"], 101)
        self.assertEqual([e["type"] for e in ev], ["node", "radio"])
        self.assertEqual(ev[1]["channel_util"], 7.5)
        self.m.handle(ev[0])
        self.assertTrue(self.m.state["nodes"][ev[0]["node_id"]]["ext_power"])

    def test_serial_cores_loaded_before_service(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        conf = open(os.path.join(root, "etc/modules-load.d/piratebox-mesh.conf")).read().split()
        self.assertIn("usbserial", conf)
        self.assertIn("cdc_acm", conf)
        unit = open(os.path.join(root, "etc/systemd/system/piratebox-mesh.service")).read()
        self.assertIn("systemd-modules-load.service", unit)
        self.assertIn("DeviceAllow=char-ttyUSB rw", unit)
        setup = open(os.path.join(root, "setup_piratebox_mesh.sh")).read()
        self.assertIn("etc/modules-load.d/piratebox-mesh.conf", setup)

    def test_meshcore_public_channel_listed_and_observed_channels_added(self):
        self.put("selection.json", {"enabled": True, "protocol": "mock-meshcore"})
        self.run_ticks(3)
        self.assertEqual(self.m.channels["0"]["name"], "Public")
        self.radios["r"].inject_text("on two", 2)
        self.run_ticks(2)
        self.assertEqual(self.m.channels["2"]["role"], "observed")

    def test_serial_transport_does_not_force_dtr_rts(self):
        import inspect
        src = inspect.getsource(mesh.SerialTransport.__init__)
        self.assertNotIn(".dtr =", src)
        self.assertNotIn(".rts =", src)
        self.assertIn("HUPCL", src)
        self.assertIn("exclusive=True", src)

    def test_unplug_reports_unknown_not_failed(self):
        self.put("selection.json", {"enabled": True, "protocol": "mock-meshtastic"})
        self.put("policy.json", {"web_tx_enabled": True, "tx_channels": [0]})
        self.put("outbox.json", {"items": [{"id": "m1", "kind": "operator", "principal": "op", "channel": 0, "text": "x", "status": "approved", "created": N}]})
        self.run_ticks(3)
        self.m.inflight["fake"] = "m1"
        self.m.disconnect("disconnected")
        rec = self.m.state["tx"]["m1"]
        self.assertEqual(rec["state"], "accepted")
        self.assertIn("unknown", rec["detail"])


if __name__ == "__main__":
    unittest.main()

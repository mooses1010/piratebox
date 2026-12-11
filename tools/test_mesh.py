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
        self.assertEqual([(c["name"], c["key"]) for c in chans], [("", "default"), ("Family", "custom")])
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
        self.radio = {"connected": True, "ready": True, "max_text_bytes": 200, "channel_util": 5.0, "direct_messages": True,
                      "radio_id": "meshtastic:!0000abcd", "connected_at": N - 3600, "internal": True,
                      "channel_keys": {i: f"meshtastic:!0000abcd:{i}:C{i}" for i in range(8)}}

    def e(self, kind="guest", principal="g1", text="hi", **kw):
        e = {"id": "x", "kind": kind, "principal": principal, "channel": 0, "dest": None, "text": text, "created": N,
             "radio": "meshtastic:!0000abcd"} | kw
        e.setdefault("ckey", f"meshtastic:!0000abcd:{e['channel']}:C{e['channel']}")
        return e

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

    def test_radio_binding_fails_closed(self):
        r = self.radio | {"radio_id": "meshtastic:!aaaa0001", "connected_at": N - 60}
        ok = self.e(radio="meshtastic:!aaaa0001", approved_at=N - 10)
        self.assertEqual(pol.decide(ok, [], self.p, r, N)[0], "send")
        self.assertEqual(pol.decide(self.e(approved_at=N - 10), [], self.p, r, N)[0], "fail")  # unbound
        other = self.e(radio="meshcore:abcdef012345", approved_at=N - 10)
        self.assertIn("different radio", pol.decide(other, [], self.p, r, N)[1])
        stale = self.e(radio="meshtastic:!aaaa0001", approved_at=N - 120)  # approved before this connection
        self.assertIn("not released", pol.decide(stale, [], self.p, r, N)[1])
        # while disconnected it waits (and will then fail on reconnect, never replay)
        self.assertEqual(pol.decide(ok, [], self.p, {"connected": False}, N)[0], "wait")

    def test_channel_binding_fails_closed(self):
        ok = self.e(radio="meshtastic:!0000abcd", approved_at=N - 10)
        self.assertEqual(pol.decide(ok, [], self.p, self.radio, N)[0], "send")
        v, why = pol.decide(self.e(ckey=None, approved_at=N - 10), [], self.p, self.radio, N)
        self.assertEqual((v, "not bound to a channel" in why), ("fail", True))
        renamed = self.radio | {"channel_keys": {0: "meshtastic:!0000abcd:0:Family"}}   # index 0 reconfigured
        v, why = pol.decide(ok, [], self.p, renamed, N)
        self.assertEqual((v, "channel changed" in why), ("fail", True))
        dm = self.e(kind="operator", dest="!0badc0de", ckey=None, approved_at=N - 10)
        self.assertEqual(pol.decide(dm, [], self.p, self.radio, N)[0], "send")   # DMs are bound by recipient

    def test_only_verified_internal_radio_transmits(self):
        # 2026-12-10: correct binding is not enough - the radio must also be the
        # designated internal radio by its reported identity. Missing / non-True
        # "internal" (identity unknown, external radio) fails closed.
        ok = self.e(radio="meshtastic:!0000abcd", approved_at=N - 10)
        self.assertEqual(pol.decide(ok, [], self.p, self.radio, N)[0], "send")
        for r in (self.radio | {"internal": False}, {k: v for k, v in self.radio.items() if k != "internal"},
                  self.radio | {"internal": "yes"}):
            v, why = pol.decide(ok, [], self.p, r, N)
            self.assertEqual(v, "fail")
            self.assertIn("verified internal radio", why)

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
        self.fake_device("usb-Espressif_heltec-if00", "ttyACM1", "ABC123456789")
        devs = {d["id"]: d for d in mesh.discover(self.by_id, self.sys)}
        self.assertTrue(devs["usb-1a86_USB_Single_Serial_5CBB028993-if00"]["reserved"])
        self.assertIn("Espressif", devs["usb-Espressif_heltec-if00"]["hint"])

    def test_nothing_opened_when_off(self):
        self.fake_device("usb-Espressif_heltec-if00", "ttyACM1", "ABC123456789")
        self.put("selection.json", {"mode": "off"})
        self.run_ticks()
        self.assertEqual(self.opened, [])
        self.assertEqual(self.m.conn["state"], "no_radio")
        self.put("selection.json", {"enabled": False})      # pre-2026-12-05 "Release radio" = off
        self.run_ticks()
        self.assertEqual(self.opened, [])

    def test_reserved_device_never_opened_even_if_selected(self):
        self.fake_device("usb-1a86_USB_Single_Serial_5CBB028993-if00", "ttyACM0", "5CBB028993", "1a86", "55d3")
        self.put("selection.json", {"enabled": True, "protocol": "meshtastic", "device": "usb-1a86_USB_Single_Serial_5CBB028993-if00"})
        self.run_ticks()
        self.assertEqual(self.opened, [])
        self.assertIn("reserved", self.m.conn["detail"])

    def test_serial_mismatch_not_opened(self):
        self.fake_device("usb-Espressif_heltec-if00", "ttyACM1", "ABC123456789")
        self.put("selection.json", {"enabled": True, "protocol": "meshtastic", "device": "usb-Espressif_heltec-if00", "serial": "OTHER"})
        self.run_ticks()
        self.assertEqual(self.opened, [])

    def test_full_flow_mock_and_tx_off_by_default(self):
        self.put("selection.json", {"enabled": True, "protocol": "mock-meshtastic",
                                    "internal_radios": ["meshtastic:!1a2b3c4d"]})  # the simulated radio is the internal one
        self.put("policy.json", {"tx_channels": [0]})  # channel open, but website transmission left at its default (off)
        self.run_ticks(3)
        self.assertEqual(self.m.conn["state"], "connected")
        rid = self.m.radio_view()["radio_id"]
        self.assertTrue(rid and rid.startswith("meshtastic:"))
        self.put("outbox.json", {"items": [{"id": "m1", "kind": "guest", "principal": "g1", "channel": 0, "dest": None,
                                            "text": "hello", "status": "approved", "created": N, "radio": rid,
                                            "ckey": self.m.radio_view()["channel_keys"][0]}]})
        self.run_ticks(2)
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
        self.fake_device("usb-Espressif_heltec-if00", "ttyACM1", "ABC123456789")
        self.put("selection.json", {"enabled": True, "protocol": "meshtastic", "device": "usb-Espressif_heltec-if00", "serial": "ABC123456789"})
        self.run_ticks(2)
        self.assertEqual(self.opened, ["usb-Espressif_heltec-if00"])
        os.unlink(os.path.join(self.by_id, "usb-Espressif_heltec-if00"))     # a real unplug removes both
        os.rename(os.path.join(self.sys, "class/tty", "ttyACM1"), os.path.join(self.sys, "gone-ttyACM1"))
        self.run_ticks(2)
        self.assertEqual(self.m.conn["state"], "disconnected")
        os.rename(os.path.join(self.sys, "gone-ttyACM1"), os.path.join(self.sys, "class/tty", "ttyACM1"))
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
                                    "device": "usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0@ttyUSB0", "serial": "0001"})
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
                                    "device": "usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0@ttyUSB0", "serial": "0001"})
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
        self.assertEqual(a["history"][-1][1:4], [4, 1, 3])
        self.assertEqual(len(a["history"]), mesh.ACTIVITY_HOURS)
        self.assertEqual(a["history"][0][1:], [None, None, None, None, None, 0])   # not collected, not zero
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
        self.radios["r"].inject_text("on five", 5)
        self.run_ticks(2)
        self.assertEqual(self.m.channels["5"]["role"], "observed")

    def test_serial_transport_does_not_force_dtr_rts(self):
        import inspect
        src = inspect.getsource(mesh.SerialTransport.__init__)
        self.assertNotIn(".dtr =", src)
        self.assertNotIn(".rts =", src)
        self.assertIn("HUPCL", src)
        self.assertIn("exclusive=True", src)

    def test_unplug_reports_unknown_not_failed(self):
        self.put("selection.json", {"enabled": True, "protocol": "mock-meshtastic",
                                    "internal_radios": ["meshtastic:!1a2b3c4d"]})  # the simulated radio is the internal one
        self.put("policy.json", {"web_tx_enabled": True, "tx_channels": [0]})
        self.run_ticks(3)
        self.put("outbox.json", {"items": [{"id": "m1", "kind": "operator", "principal": "op", "channel": 0, "text": "x", "status": "approved",
                                            "created": N, "radio": self.m.radio_view()["radio_id"],
                                            "ckey": self.m.radio_view()["channel_keys"][0]}]})
        self.run_ticks(2)
        self.m.inflight["fake"] = "m1"
        self.m.disconnect("disconnected")
        rec = self.m.state["tx"]["m1"]
        self.assertEqual(rec["state"], "accepted")
        self.assertIn("unknown", rec["detail"])


class _Silent:
    def __init__(self, text=b""):
        self.text, self.written, self.closed = text, [], False

    def read(self):
        b, self.text = self.text, b""
        return b

    def write(self, data):
        self.written.append(bytes(data))

    def close(self):
        self.closed = True


class Discovery(unittest.TestCase):
    """Plug-and-play: auto mode, bounded read-only identification (2026-12-05)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.data, self.by_id, self.sys = os.path.join(d, "data"), os.path.join(d, "by-id"), os.path.join(d, "sys")
        self.state_dir = os.path.join(d, "state")
        os.makedirs(self.data)
        os.makedirs(self.by_id)
        self.t = [N]
        self.opened, self.kinds, self.transports = [], {}, []
        self.nodes = {}   # device id -> simulated radio node number (its identity)
        self.by_tty = {}  # tty -> fixture name (colliding devices get "<name>@<port>" ids)

        def factory(sel, dev):
            self.opened.append((dev["id"], sel["protocol"]))
            name = self.by_tty.get(dev.get("tty"), dev["id"])
            kind = self.kinds.get(name, "silent")
            if kind == "busy":
                raise OSError(11, "Resource temporarily unavailable (held by another program)")
            if kind in ("meshtastic", "meshcore"):
                tr = mesh.MockTransport(kind)
                tr.radio.now = lambda: self.t[0]
                tr.radio.my = self.nodes.get(name, tr.radio.my)
            else:
                tr = _Silent(b"MeshCore Repeater v1.9.0\r\nlog: advert sent\r\n" if kind == "cli" else b"")
            self.transports.append(tr)
            return tr
        self.factory = factory
        # Most tests exercise identification itself: opt in to identifying new
        # devices. The shipped default (new devices wait for approval) has its own tests.
        self.put("selection.json", {"mode": "auto", "auto_identify_new": True})
        # These tests exercise identification on the backpack radio's CP2102 bridge
        # chip. The rule that bridge chips are never identified without approval
        # has its own test, which restores the gate.
        self._bridges = mesh.BRIDGE_VENDORS
        mesh.BRIDGE_VENDORS = set()
        self.m = self.make()

    def make(self):
        return mesh.Mesh(self.data, self.state_dir, os.path.join(self.tmp.name, "run"), self.by_id, self.sys,
                         clock=lambda: self.t[0], transport_factory=self.factory, log=lambda m: None)

    def tearDown(self):
        mesh.BRIDGE_VENDORS = self._bridges
        self.tmp.cleanup()

    def plug(self, name, tty, serial, vid="303a", pid="1001", kind="meshtastic", devnum=5):
        self.kinds[name] = kind
        self.by_tty[tty] = name
        devdir = os.path.join(self.sys, "devices", tty)
        os.makedirs(os.path.join(devdir, "iface"), exist_ok=True)
        for k, v in (("idVendor", vid), ("idProduct", pid), ("serial", serial), ("product", "Radio"),
                     ("busnum", "1"), ("devnum", str(devnum))):
            open(os.path.join(devdir, k), "w").write(v)
        link = os.path.join(self.sys, "class/tty", tty)
        os.makedirs(link, exist_ok=True)
        if not os.path.islink(os.path.join(link, "device")):
            os.symlink(os.path.join(devdir, "iface"), os.path.join(link, "device"))
        if not os.path.islink(os.path.join(self.by_id, name)):
            os.symlink(f"/dev/{tty}", os.path.join(self.by_id, name))

    def unplug(self, name):
        """A real unplug removes the tty from sysfs and its by-id link."""
        tty = os.path.basename(os.path.realpath(os.path.join(self.by_id, name)))
        os.unlink(os.path.join(self.by_id, name))
        link = os.path.join(self.sys, "class/tty", tty)
        if os.path.islink(os.path.join(link, "device")):
            os.unlink(os.path.join(link, "device"))
            os.rmdir(link)

    def put(self, name, data):
        json.dump(data, open(os.path.join(self.data, name), "w"))

    def ticks(self, seconds, step=1.0):
        end = self.t[0] + seconds
        while self.t[0] < end:
            self.m.tick()
            self.t[0] += step

    def test_identify_new_never_probes_generic_bridge_chips_without_approval(self):
        # "identify new devices" is on (setUp); a CP210x / CH340 could be a GPS or an Arduino
        mesh.BRIDGE_VENDORS = self._bridges
        self.plug("usb-Silicon_Labs_CP2102-if00-port0", "ttyUSB0", "0001", "10c4", "ea60")
        self.plug("usb-1a86_USB_Serial-if00-port0", "ttyUSB1", "", "1a86", "7523", devnum=6)
        self.ticks(40)
        self.assertEqual(self.opened, [])
        states = {d["id"]: d["probe"]["state"] for d in self.m.status(pol.clean_policy({}))[1]["devices"]}
        self.assertEqual(set(states.values()), {"awaiting_approval"})
        # the operator's one-time Identify still works
        fp = [d for d in self.m.status(pol.clean_policy({}))[1]["devices"] if d["vid"] == "10c4"][0]["fp"]
        self.put("selection.json", {"mode": "auto", "auto_identify_new": True, "approve": [fp]})
        self.ticks(10)
        self.assertEqual(self.m.conn["state"], "connected")

    def test_auto_default_leaves_new_devices_closed_until_approved_then_remembers(self):
        os.unlink(os.path.join(self.data, "selection.json"))
        self.assertEqual(self.m.selection()["mode"], "auto")
        self.plug("usb-Silicon_Labs_CP2102-if00-port0", "ttyUSB0", "0001", "10c4", "ea60")
        self.ticks(30)
        self.assertEqual(self.opened, [])                       # never opened, not even to listen
        dev = self.m.status(pol.clean_policy({}))[1]["devices"][0]
        self.assertEqual(dev["probe"]["state"], "awaiting_approval")
        self.assertEqual(dev["fp"], "10c4:ea60:generic@ttyUSB0")  # generic serial -> bound to the USB port
        self.put("selection.json", {"mode": "auto", "approve": [dev["fp"]]})
        self.ticks(10)
        self.assertEqual(self.m.conn["state"], "connected")
        self.assertEqual(self.m.state["fingerprints"][dev["fp"]]["protocol"], "meshtastic")
        # Approval withdrawn, radio re-plugged: still known -> reconnects, own protocol only, no listening stage.
        self.put("selection.json", {"mode": "auto"})
        self.unplug("usb-Silicon_Labs_CP2102-if00-port0")
        self.ticks(3)
        orders, orig = [], self.m.start_probe
        self.m.start_probe = lambda dev, how: (orig(dev, how), orders.append(list(self.m.probe["order"])))
        self.plug("usb-Silicon_Labs_CP2102-if00-port0", "ttyUSB0", "0001", "10c4", "ea60", devnum=8)
        self.ticks(8)
        self.assertEqual(orders, [["meshtastic"]])
        self.assertEqual(self.m.conn["state"], "connected")
        # The same model with the same generic serial on ANOTHER port is a new, unapproved device.
        self.plug("usb-Silicon_Labs_CP2102-if00-port1", "ttyUSB1", "0001", "10c4", "ea60", devnum=9)
        self.ticks(5)
        self.assertEqual([o for o in self.opened if o[0].endswith("port1")], [])

    def test_passive_listening_decides_before_anything_is_sent(self):
        v = mesh.Mesh.passive_verdict
        self.assertEqual(v(bytearray(b"INFO  | 12:00:01 [Power] Battery: 4.1V\r\n"))[0], ["meshtastic"])
        self.assertEqual(v(bytearray(b"\x94\xc3\x00\x05abcde"))[0], ["meshtastic"])
        self.assertIsNone(v(bytearray(b"$GPGGA,123519,4807.038,N\r\n"))[0])
        self.assertIsNone(v(bytearray(b"\xb5\x62\x01\x07"))[0])
        self.assertIsNone(v(bytearray(b"MeshCore repeater ready\r\n"))[0])
        self.assertEqual(v(bytearray()), (["meshtastic", "meshcore"], "silent"))

    def test_auto_identifies_meshtastic(self):
        self.plug("usb-Silicon_Labs_CP2102-if00-port0", "ttyUSB0", "0001", "10c4", "ea60")
        self.ticks(8)
        self.assertEqual(self.m.conn["state"], "connected")
        self.assertEqual(self.m.identity["protocol"], "meshtastic")
        self.assertEqual(self.m.conn["device"]["how"], "auto")
        self.assertEqual(len(self.opened), 1)        # the probe connection IS the session: no re-open

    def test_auto_identifies_meshcore_after_meshtastic_stage(self):
        self.plug("usb-Seeed_XIAO-if00", "ttyACM1", "XYZ987654321", "2886", "8045", kind="meshcore")
        self.ticks(45)
        self.assertEqual(self.m.conn["state"], "connected")
        self.assertEqual(self.m.identity["protocol"], "meshcore")
        self.assertEqual({c["name"]: c["standard"] for c in self.m.channel_view()},
                         {"Public": True, "#hike": False, "Crew": False})

    def test_probes_never_contain_command_bytes(self):
        for nonce_t in range(0, 5000, 7):
            a = P.Meshtastic(now=lambda: N + nonce_t)
            self.assertTrue(P.probe_safe(a.handshake()))
        mc = P.MeshCore().probe()[0]
        self.assertFalse(set(mc) & set(b"\r\n"))
        self.assertNotIn(bytes([P.MT_START1, P.MT_START2]), mc)
        # each protocol's mock ignores the other protocol's probe
        r = P.MockRadio("meshtastic")
        r.write(mc)
        self.assertEqual(r.read(), b"")
        r = P.MockRadio("meshcore")
        for f in P.Meshtastic().handshake():
            r.write(f)
        self.assertEqual(r.read(), b"")

    def test_supervisor_and_unknown_vendors_never_probed(self):
        self.plug("usb-1a86_USB_Single_Serial_5CBB028993-if00", "ttyACM0", "5CBB028993", "1a86", "55d3")
        self.plug("usb-u-blox_GNSS-if00", "ttyACM2", "G1G2G3G4G5", "1546", "01a7", kind="silent")
        self.ticks(60)
        self.assertEqual(self.opened, [])
        self.assertEqual(self.m.conn["state"], "no_radio")

    def test_console_firmware_recognised_by_listening_and_never_written_to(self):
        self.plug("usb-Espressif_board-if00", "ttyACM1", "E1E2E3E4E5", "303a", "1001", kind="cli")
        self.ticks(mesh.PROBE_RETRY_S + 60)
        self.assertEqual(len(self.opened), 1)        # final verdict: not retried
        tr = self.transports[0]
        self.assertTrue(tr.closed)
        self.assertEqual(tr.written, [])             # nothing was ever sent to it
        dev = next(d for d in self.m.status(pol.clean_policy({}))[1]["devices"] if d["id"] == "usb-Espressif_board-if00")
        self.assertEqual(dev["probe"]["state"], "unidentified")
        self.assertIn("companion", dev["probe"]["detail"])
        self.plug("usb-Espressif_board-if00", "ttyACM1", "E1E2E3E4E5", "303a", "1001", kind="meshtastic", devnum=9)
        self.ticks(8)                                # re-plugged: new USB device number -> tried again
        self.assertEqual(self.m.conn["state"], "connected")

    def test_unidentified_device_left_alone_until_replugged(self):
        self.plug("usb-Espressif_board-if00", "ttyACM1", "E1E2E3E4E5", "303a", "1001", kind="silent")
        self.ticks(40)
        self.assertEqual(self.m.conn["state"], "no_radio")
        self.assertEqual(len(self.opened), 1)
        self.ticks(mesh.PROBE_RETRY_S + 40)          # one more attempt per plug-in (slow-booting radios)
        self.assertEqual(len(self.opened), 2)
        tr = self.transports[0]
        self.assertTrue(tr.closed)
        self.assertTrue(all(not (set(w) & set(b"\r\n")) for w in tr.written))
        self.ticks(300)
        self.assertEqual(len(self.opened), 2)        # then left alone

    def test_busy_port_retried_later_not_shared(self):
        self.plug("usb-Espressif_board-if00", "ttyACM1", "E1E2E3E4E5", kind="busy")
        self.ticks(10)
        self.assertEqual(len(self.opened), 1)
        self.ticks(mesh.BUSY_RETRY_S)
        self.assertEqual(len(self.opened), 2)

    def test_unplug_and_replug_reconnects_automatically(self):
        self.plug("usb-Silicon_Labs_CP2102-if00-port0", "ttyUSB0", "0001", "10c4", "ea60")
        self.ticks(8)
        self.unplug("usb-Silicon_Labs_CP2102-if00-port0")
        self.ticks(5)
        self.assertEqual(self.m.conn["state"], "disconnected")
        self.plug("usb-Silicon_Labs_CP2102-if00-port0", "ttyUSB1", "0001", "10c4", "ea60", devnum=12)
        self.ticks(8)
        self.assertEqual(self.m.conn["state"], "connected")
        states = [e[1] for e in self.m.state["conn_log"]]
        self.assertEqual(states.count("connected"), 2)

    def test_radio_reboot_keeps_session_not_reported_unplugged(self):
        # 2026-12-10 dedicated Heltec V3: saving settings from the phone reboots
        # the radio while its CP2102 stays on USB. The daemon dropped its device
        # record, logged "radio unplugged" and re-identified from scratch.
        self.plug("usb-Silicon_Labs_CP2102-if00-port0", "ttyUSB0", "0001", "10c4", "ea60")
        self.ticks(8)
        self.assertEqual(self.m.conn["state"], "connected")
        self.m.handle({"type": "rebooted"})
        self.assertEqual(self.m.conn["state"], "connecting")
        self.assertEqual(self.m.conn["device"]["id"], "usb-Silicon_Labs_CP2102-if00-port0@ttyUSB0")   # generic serial: named by port
        self.ticks(8)
        self.assertEqual(self.m.conn["state"], "connected")
        self.assertEqual(len(self.opened), 1)        # same port session: no close/re-open
        details = [e[2] for e in self.m.state["conn_log"]]
        self.assertNotIn("radio unplugged", details)
        self.assertIn("radio restarted itself", details)

    # ---- verified internal radio identity (2026-12-10, MESH-DESIGN.md §20)
    A, B = 0xE06E0DD4, 0x0BADBEEF          # two radios; A is designated internal
    KA, KB = "meshtastic:!e06e0dd4", "meshtastic:!0badbeef"
    CP = "usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0"

    def designate(self, *keys, **extra):
        self.put("selection.json", {"mode": "auto", "auto_identify_new": True, "internal_radios": list(keys)} | extra)

    def radio(self, name, node, tty, devnum, serial="0001", vid="10c4", pid="ea60"):
        self.nodes[name] = node
        self.plug(name, tty, serial, vid, pid, devnum=devnum)

    def placement(self):
        return self.m.status(pol.clean_policy({}))[0]["link"]["placement"]

    def test_internal_radio_keeps_designation_on_another_port(self):
        self.designate(self.KA)
        self.radio(self.CP, self.A, "ttyUSB0", 5)
        self.ticks(8)
        self.assertEqual(self.m.radio_key(), self.KA)
        self.assertEqual(self.placement(), "internal")
        self.assertTrue(self.m.radio_view()["internal"])
        self.unplug(self.CP)
        self.ticks(5)
        self.assertIsNone(self.placement())
        self.radio(self.CP, self.A, "ttyUSB1", 12)            # same radio, other port/hub: other fingerprint
        self.ticks(8)
        self.assertNotEqual(self.m.conn["device"]["fp"], "10c4:ea60:generic@ttyUSB0")
        self.assertEqual(self.placement(), "internal")

    def test_other_radio_on_designated_port_is_external(self):
        logs = []
        self.m.log = logs.append
        self.designate(self.KA)
        self.radio(self.CP, self.A, "ttyUSB0", 5)
        self.ticks(8)
        self.assertEqual(self.placement(), "internal")
        self.unplug(self.CP)
        self.ticks(5)
        self.radio(self.CP, self.B, "ttyUSB0", 13)             # same name, port, generic serial
        self.ticks(8)
        self.assertEqual(self.m.conn["state"], "connected")    # discovery: known USB device, reconnects
        self.assertEqual(self.m.radio_key(), self.KB)          # identity: a different radio
        self.assertEqual(self.placement(), "external")
        self.assertFalse(self.m.radio_view()["internal"])
        self.assertTrue(any("different radio" in m for m in logs))
        self.assertEqual(self.m.internal_radios(self.m.selection()), [self.KA])   # designation untouched

    def test_identical_generic_serials_decided_by_identity(self):
        self.designate(self.KB)
        self.radio("usb-Silicon_Labs_CP2102-if00-port0", self.A, "ttyUSB0", 5)
        self.radio("usb-Silicon_Labs_CP2102_B-if00-port0", self.B, "ttyUSB1", 6)
        self.ticks(12)
        devs = {d["id"]: d for d in self.m.devices}
        self.assertEqual({d["serial"] for d in devs.values()}, {"0001"})
        self.assertEqual(len({d["fp"] for d in devs.values()}), 2)   # told apart by port only
        self.assertEqual(self.m.conn["state"], "connected")
        self.assertEqual(len(self.opened), 1)                         # still one radio at a time
        key = self.m.radio_key()
        self.assertEqual(self.placement(), "internal" if key == self.KB else "external")
        self.assertEqual(key, self.KA)                                # first by name: A, which is not designated
        self.assertEqual(self.placement(), "external")

    def test_reboot_reverifies_identity(self):
        self.designate(self.KA)
        self.radio(self.CP, self.A, "ttyUSB0", 5)
        self.ticks(8)
        self.assertEqual(self.placement(), "internal")
        self.m.handle({"type": "rebooted"})
        self.assertEqual(self.placement(), "unverified")      # not assumed while the radio restarts
        self.assertFalse(self.m.radio_view()["internal"])
        self.ticks(8)
        self.assertEqual(self.placement(), "internal")
        self.assertEqual(len(self.opened), 1)

    def test_designation_and_identities_survive_restart(self):
        self.designate(self.KA)
        self.radio(self.CP, self.A, "ttyUSB0", 5)
        self.ticks(8)
        self.m.disconnect("stopped")
        self.m.save_state(force=True)
        self.m = self.make()                                   # service restart / reboot
        self.assertIn(self.KA, self.m.state["identities"])
        self.assertEqual(self.m.state["identities"][self.KA]["node_id"], "!e06e0dd4")
        self.ticks(8)
        self.assertEqual(self.placement(), "internal")

    def test_unknown_or_malformed_identity_fails_safe(self):
        self.designate(self.KA, "meshtastic:!e06e0dd4 OR 1", 5, None)
        self.radio(self.CP, self.A, "ttyUSB0", 5)
        self.ticks(8)
        self.assertEqual(self.m.internal_radios(self.m.selection()), [self.KA])
        self.m.identity.pop("node_id")                         # identity not (yet) reported
        self.assertIsNone(self.m.radio_key())
        self.assertEqual(self.placement(), "unverified")
        self.assertFalse(self.m.radio_view()["internal"])
        self.m.identity["node_id"] = "!e06e0dd4"
        self.put("selection.json", {"mode": "auto", "internal_radios": "meshtastic:!e06e0dd4"})   # not a list
        self.assertEqual(self.placement(), "external")

    def test_port_designation_from_before_identity_is_not_trusted(self):
        logs = []
        self.m.log = logs.append
        self.put("selection.json", {"mode": "auto", "auto_identify_new": True, "internal": ["10c4:ea60:generic@ttyUSB0"]})
        self.radio(self.CP, self.A, "ttyUSB0", 5)
        self.ticks(8)
        self.assertEqual(self.m.conn["state"], "connected")
        self.assertEqual(self.placement(), "external")
        self.assertFalse(self.m.radio_view()["internal"])
        disc = self.m.status(pol.clean_policy({}))[1]["discovery"]
        self.assertEqual(disc["internal_radios"], [])
        self.assertEqual(disc["legacy_internal"], ["10c4:ea60:generic@ttyUSB0"])
        self.assertTrue(disc["legacy_match"])                  # admin offers a confirmation
        self.assertTrue(any("not trusted" in m for m in logs))
        sel = json.load(open(os.path.join(self.data, "selection.json")))
        self.assertNotIn("internal_radios", sel)               # the daemon never writes a designation

    def test_designation_never_opens_the_supervisor(self):
        self.designate(self.KA)
        self.radio("usb-1a86_USB_Single_Serial_5CBB028993-if00", self.A, "ttyACM0", 7, serial="5CBB028993", vid="1a86", pid="55d4")
        self.ticks(30)
        self.assertEqual(self.opened, [])
        self.assertIsNone(self.placement())

    def test_external_radio_cannot_transmit_even_when_bound(self):
        self.designate(self.KA)
        self.put("policy.json", {"web_tx_enabled": True, "tx_channels": [0]})
        self.radio(self.CP, self.B, "ttyUSB0", 5)
        self.ticks(8)
        rv = self.m.radio_view()
        self.assertEqual(rv["radio_id"], self.KB)
        self.put("outbox.json", {"items": [{"id": "m1", "kind": "operator", "principal": "op", "channel": 0, "dest": None,
                                            "text": "x", "status": "approved", "created": self.t[0],
                                            "approved_at": self.t[0], "radio": rv["radio_id"], "ckey": rv["channel_keys"].get(0)}]})
        self.ticks(3)
        self.assertEqual(self.m.state["tx"]["m1"]["state"], "failed")
        self.assertIn("verified internal radio", self.m.state["tx"]["m1"]["detail"])
        before = len(self.transports[-1].radio.received)
        self.ticks(3)
        self.assertFalse(any(b"x" == f[-1:] and len(f) > 20 for f in self.transports[-1].radio.received[before:]))

    def test_manual_auto_protocol_probes_chosen_unknown_device(self):
        self.plug("usb-FTDI_odd-if00", "ttyUSB3", "F1F2F3F4F5", "0403", "6001", kind="meshtastic")
        self.ticks(10)
        self.assertEqual(self.opened, [])
        self.put("selection.json", {"mode": "manual", "device": "usb-FTDI_odd-if00", "protocol": "auto"})
        self.ticks(8)
        self.assertEqual(self.m.conn["state"], "connected")
        self.put("selection.json", {"mode": "off"})
        self.ticks(3)
        self.assertEqual(self.m.conn["state"], "no_radio")
        self.assertIsNone(self.m.transport)

    # ---------------------------------------------------- public conversation
    def _connected(self):
        self.plug("usb-Silicon_Labs_CP2102-if00-port0", "ttyUSB0", "0001", "10c4", "ea60")
        self.ticks(8)
        return self.m.transport.radio

    def test_standard_public_channel_is_readable_private_never(self):
        r = self._connected()
        chans = {c["index"]: c for c in self.m.channel_view()}
        self.assertEqual((chans[0]["name"], chans[0]["standard"]), ("LongFast", True))
        self.assertFalse(chans[1]["standard"])
        r.inject_text("public hello", 0)
        r.inject_text("family secret", 1)
        r.inject_text("dm secret", 0, to=0x1A2B3C4D)
        self.ticks(2)
        pub, priv = self.m.status(pol.clean_policy({}))
        dump = json.dumps(pub)
        self.assertEqual([m["text"] for m in pub["messages"]], ["public hello"])
        self.assertEqual(pub["messages"][0]["from"], {"name": "Hilltop Node", "short": "HILL"})
        self.assertEqual(pub["messages"][0]["route"], "relayed")
        for secret in ("family secret", "dm secret", "Family", "0badc0de", "SECRETKEY"):
            self.assertNotIn(secret, dump)
        self.assertEqual(len(priv["messages"]), 2)
        # operator switch off -> nothing; names off -> anonymous sender
        self.assertEqual(self.m.status(pol.clean_policy({"auto_public_standard": False}))[0]["messages"], [])
        p2 = self.m.status(pol.clean_policy({"show_sender_names_public": False}))[0]
        self.assertEqual(p2["messages"][0]["from"], {"name": "A node"})
        p3 = self.m.status(pol.clean_policy({"show_node_ids_public": True}))[0]
        self.assertEqual(p3["messages"][0]["from"]["node_id"], "!0badc0de")

    def test_message_before_channel_list_is_classified_in_same_session_only(self):
        r = self._connected()
        chan0 = {"type": "channel", "index": 0, "name": "", "role": "primary", "key": "default"}
        # A slow reconnect: traffic arrives before this session's channel list.
        self.m.session += 1
        self.m.channels = {}
        r.inject_text("early public", 0)
        self.ticks(2)
        self.assertEqual(self.m.status(pol.clean_policy({}))[0]["messages"], [])   # fail closed meanwhile
        self.m.handle(chan0)
        self.assertEqual([m["text"] for m in self.m.status(pol.clean_policy({}))[0]["messages"]], ["early public"])
        # ...but a channel list from a LATER session never re-labels it.
        self.m.channels = {}
        r.inject_text("orphan", 0)
        self.ticks(2)
        self.m.session += 1
        self.m.handle(chan0)
        self.assertNotIn("orphan", json.dumps(self.m.status(pol.clean_policy({}))[0]))

    def test_public_activity_hides_private_message_counts_tracks_and_marks_coverage(self):
        r = self._connected()
        r.inject_text("family secret", 1)
        r.inject_text("dm secret", 0, to=0x1A2B3C4D)
        self.ticks(130)
        pp = pol.clean_policy({"show_nodes_public": True, "show_positions": True})
        pub, priv = self.m.status(pp)
        self.assertEqual(priv["activity"]["messages_24h"], 2)
        self.assertNotIn("messages_24h", pub["activity"])
        self.assertEqual(pub["activity"]["public_messages_24h"], 0)
        self.assertEqual(pub["activity"]["history"][-1][2], 0)       # no bump from private traffic
        self.assertGreaterEqual(pub["activity"]["history"][-1][6], 2)  # minutes PirateBox was listening
        r.inject_text("public hello", 0)
        self.ticks(2)
        pub, _ = self.m.status(pp)
        self.assertEqual((pub["activity"]["public_messages_24h"], pub["activity"]["history"][-1][2]), (1, 1))
        # admin-only position history; exact coordinates never reach public.json
        for i, lat in enumerate((45.51234, 45.51235, 45.53)):
            self.t[0] += 60
            self.m.handle({"type": "node", "node_id": "!0badc0de", "via": "live", "pkt": "position",
                           "position": {"lat": lat, "lon": -122.43456}})
        n = self.m.state["nodes"]["!0badc0de"]
        self.assertEqual([p[1] for p in n["track"]], [45.51234, 45.53])   # tiny move not recorded
        pub, priv = self.m.status(pp)
        dump = json.dumps(pub)
        self.assertNotIn("track", dump)
        self.assertNotIn("45.53,", dump.replace(" ", ""))
        self.assertNotIn("122.43456", dump)
        self.assertTrue(any("track" in x for x in priv["nodes"]))

    def test_non_standard_channels_need_approval_bound_to_this_radio(self):
        r = self._connected()
        r.inject_text("family news", 1)
        self.ticks(2)
        fam = next(c for c in self.m.channel_view() if c["index"] == 1)
        self.assertEqual(self.m.status(pol.clean_policy({}))[0]["messages"], [])
        ok = self.m.status(pol.clean_policy({"public_channel_keys": [fam["ckey"]]}))[0]
        self.assertEqual([m["text"] for m in ok["messages"]], ["family news"])
        other = fam["ckey"].replace("!1a2b3c4d", "!99999999")
        self.assertEqual(self.m.status(pol.clean_policy({"public_channel_keys": [other]}))[0]["messages"], [])
        self.assertEqual(self.m.status(pol.clean_policy({"public_channels": [1]}))[0]["messages"], [])  # legacy index: ignored

    def test_classification_rules(self):
        std = mesh.channel_standard
        self.assertTrue(std({"key": "default", "name": ""}, "LongFast", "meshtastic"))
        self.assertTrue(std({"key": "default", "name": "LongFast"}, "LongFast", "meshtastic"))
        self.assertFalse(std({"key": "default", "name": "Hikers"}, "LongFast", "meshtastic"))
        self.assertFalse(std({"key": "simple", "name": ""}, "LongFast", "meshtastic"))
        self.assertFalse(std({"key": "none", "name": ""}, "LongFast", "meshtastic"))
        self.assertFalse(std({"key": "default", "name": ""}, "custom", "meshtastic"))
        self.assertFalse(std({"key": None, "name": "Public"}, None, "meshcore"))   # unverified slot 0
        self.assertEqual(P.Meshtastic.key_class(b"\x01"), "default")
        self.assertEqual(P.Meshtastic.key_class(b""), "none")
        self.assertEqual(P.Meshtastic.key_class(b"\x05"), "simple")
        self.assertEqual(P.Meshtastic.key_class(b"k" * 32), "custom")

    def test_history_survives_disconnect_restart_and_is_bounded(self):
        r = self._connected()
        r.inject_text("before unplug", 0, packet_id=4242)
        self.ticks(2)
        r.inject_text("before unplug", 0, packet_id=4242)    # same packet heard again: duplicate
        self.ticks(30)
        self.unplug("usb-Silicon_Labs_CP2102-if00-port0")
        self.ticks(3)
        pub = self.m.status(pol.clean_policy({}))[0]
        self.assertEqual([m["text"] for m in pub["messages"]], ["before unplug"])
        self.m.save_state(force=True)
        self.assertTrue(os.path.exists(os.path.join(self.state_dir, "messages.json")))
        m2 = self.make()
        self.assertEqual([m["text"] for m in m2.status(pol.clean_policy({}))[0]["messages"]], ["before unplug"])
        for i in range(mesh.PRIVATE_MSG_MAX + 30):
            m2.state["messages"].append({"scope": "channel", "channel": 1, "text": f"p{i}", "std": False, "rx_time": N})
        m2.state["messages"].append({"scope": "channel", "channel": 1, "text": "old", "std": False, "rx_time": N - 8 * 86400})
        m2.prune_messages()
        priv = [m for m in m2.state["messages"] if not m.get("std")]
        self.assertEqual(len(priv), mesh.PRIVATE_MSG_MAX)
        self.assertNotIn("old", [m["text"] for m in priv])

    def test_operator_can_clear_history(self):
        r = self._connected()
        r.inject_text("to be cleared", 0)
        self.ticks(2)
        self.put("control.json", {"id": "c1", "clear": ["messages", "activity", "bogus"]})
        self.ticks(2)
        self.assertEqual(self.m.state["messages"], [])
        self.assertEqual(self.m.state["control_done"], "c1")
        r.inject_text("new one", 0)
        self.ticks(2)
        self.assertEqual(len(self.m.state["messages"]), 1)     # same request id is not re-applied


if __name__ == "__main__":
    unittest.main()

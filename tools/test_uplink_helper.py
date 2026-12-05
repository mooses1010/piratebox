"""Tests for piratebox_uplink.py with a fake nmcli. Run: python3 tools/test_uplink_helper.py

Nothing real is touched: nmcli, the NM keyfile directory and the run
directory are all redirected into a temp dir.
"""
import io
import json
import os
import stat
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
d = os.environ.get("FAKE_DIR") or os.path.dirname(os.path.abspath(__file__))
st = json.load(open(os.path.join(d, "state.json")))
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
a = sys.argv[1:]
def out(s): sys.stdout.write(s); sys.exit(0)
if a[:5] == ["-t", "-f", "DEVICE,STATE,CONNECTION", "device", "status"]:
    out("eth0:connected:Wired\nwlan0:%s:%s\npb-ap:unmanaged:\n" % (st["wlan0"], st.get("active", "")))
if a[:2] == ["-t", "-f"] and a[3:5] == ["connection", "show"]:
    out("".join("%s:%s:802-11-wireless:yes:0\n" % (p["name"], p["uuid"]) for p in st["profiles"])
        + "Wired:11111111-2222-3333-4444-555555555555:802-3-ethernet:yes:0\n"
        + "other-wifi:99999999-2222-3333-4444-555555555555:802-11-wireless:yes:0\n")
if a[:3] == ["-t", "-g", "802-11-wireless.ssid"]:
    out(next(p["ssid"] for p in st["profiles"] if p["uuid"] == a[-1]).replace(":", "\\:") + "\n")
if a[:5] == ["-t", "-f", "SSID,SIGNAL,CHAN,FREQ,SECURITY", "device", "wifi"]:
    out("Hotel\\: Guest:70:6:2437 MHz:WPA2\nHotel\\: Guest:40:36:5180 MHz:WPA2\nCafe:55:11:2462 MHz:\n:30:1:2412 MHz:WPA2\n")
if a[:2] == ["connection", "load"]:
    txt = open(a[2]).read()
    ssid = bytes(int(x) for x in txt.split("ssid=")[1].split("\n")[0].strip(";").split(";")).decode()
    uid = txt.split("uuid=")[1].split("\n")[0]
    name = txt.split("id=")[1].split("\n")[0]
    st["profiles"].append({"name": name, "uuid": uid, "ssid": ssid})
    json.dump(st, open(os.path.join(d, "state.json"), "w")); sys.exit(0)
if a[:2] == ["connection", "delete"]:
    st["profiles"] = [p for p in st["profiles"] if p["uuid"] != a[3]]
    json.dump(st, open(os.path.join(d, "state.json"), "w")); sys.exit(0)
if a[:2] in (["connection", "up"], ["connection", "down"]):
    sys.exit(0)
sys.stderr.write("fake nmcli: unexpected %r\n" % a); sys.exit(8)
'''


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="pbup-")
        os.makedirs(os.path.join(self.d, "keys"), mode=0o700)
        fake = os.path.join(self.d, "nmcli")
        open(fake, "w").write(FAKE)
        os.chmod(fake, 0o755)
        self.state({"wlan0": "disconnected", "profiles": []})
        os.environ.update(PIRATEBOX_NMCLI=fake, PIRATEBOX_NM_KEYFILE_DIR=os.path.join(self.d, "keys"),
                          PIRATEBOX_UPLINK_RUN_DIR=os.path.join(self.d, "run"))
        sys.path.insert(0, ROOT)
        import importlib
        import piratebox_uplink
        self.u = importlib.reload(piratebox_uplink)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.d, ignore_errors=True)

    def state(self, st):
        json.dump(st, open(os.path.join(self.d, "state.json"), "w"))

    def run_verb(self, verb, req=None):
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            rc = self.u.main([verb], stdin=io.StringIO(json.dumps(req) if req is not None else ""))
        finally:
            sys.stdout = old
        return rc, json.loads(buf.getvalue())

    def calls(self):
        p = os.path.join(self.d, "calls.log")
        return open(p).read() if os.path.exists(p) else ""

    def test_disabled_by_default_refuses_everything_that_matters(self):
        self.state({"wlan0": "unmanaged", "profiles": []})
        rc, out = self.run_verb("status")
        self.assertEqual((rc, out["enabled"]), (0, False))
        for verb, req in (("scan", None), ("add", {"ssid": "x", "psk": "password1"})):
            rc, out = self.run_verb(verb, req)
            self.assertEqual(rc, 1)
            self.assertIn("not enabled", out["error"])
        self.assertEqual(os.listdir(os.path.join(self.d, "keys")), [])

    def test_add_keeps_secret_out_of_argv_output_and_names(self):
        secret = "correct horse battery"
        rc, out = self.run_verb("add", {"ssid": "Hotel: Guest", "psk": secret})
        self.assertEqual(rc, 0, out)
        self.assertNotIn(secret, json.dumps(out))
        self.assertNotIn(secret, self.calls(), "passphrase must never reach nmcli's argv")
        files = os.listdir(os.path.join(self.d, "keys"))
        self.assertEqual(len(files), 1)
        p = os.path.join(self.d, "keys", files[0])
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        txt = open(p).read()
        for line in ("interface-name=wlan0", "autoconnect=true", "autoconnect-retries=2", "cloned-mac-address=stable",
                     "dhcp-send-hostname=false", "route-metric=600", "key-mgmt=wpa-psk", "psk=" + secret):
            self.assertIn(line, txt)
        self.assertNotIn("pb-ap", txt)
        rc, out = self.run_verb("list")
        self.assertEqual([p["ssid"] for p in out["profiles"]], ["Hotel: Guest"])
        self.assertNotIn(secret, json.dumps(out))

    def test_open_network_never_autoconnects(self):
        rc, out = self.run_verb("add", {"ssid": "Cafe", "psk": None})
        self.assertEqual((rc, out["autoconnect"]), (0, False))
        txt = open(os.path.join(self.d, "keys", os.listdir(os.path.join(self.d, "keys"))[0])).read()
        self.assertIn("autoconnect=false", txt)
        self.assertNotIn("[wifi-security]", txt)

    def test_validation(self):
        for req in ({"ssid": "", "psk": "password1"}, {"ssid": "x" * 33, "psk": "password1"},
                    {"ssid": "a\nb", "psk": "password1"}, {"ssid": "ok", "psk": "short"},
                    {"ssid": "ok", "psk": "x" * 64}, {"ssid": "ok", "psk": "pass\nword1"}, {"ssid": 5}):
            rc, out = self.run_verb("add", req)
            self.assertEqual(rc, 1, req)
        rc, out = self.run_verb("add", {"ssid": "ok", "psk": "a" * 64})
        self.assertEqual(rc, 0, "64 hex digits is a raw PSK")

    def test_keyfile_escaping(self):
        rc, out = self.run_verb("add", {"ssid": "Esc", "psk": " lead\\back"})
        txt = open(os.path.join(self.d, "keys", os.listdir(os.path.join(self.d, "keys"))[0])).read()
        self.assertIn("psk=\\slead\\\\back\n", txt)

    def test_only_own_profiles_can_be_controlled(self):
        for verb in ("up", "down", "forget"):
            rc, out = self.run_verb(verb, {"uuid": "99999999-2222-3333-4444-555555555555"})
            self.assertEqual((rc, out["error"]), (1, "not a PirateBox uplink profile"), verb)
            rc, out = self.run_verb(verb, {"uuid": "x; reboot"})
            self.assertEqual(rc, 1)
        rc, out = self.run_verb("add", {"ssid": "Home2", "psk": "password1"})
        uid = out["uuid"]
        rc, _ = self.run_verb("up", {"uuid": uid})
        self.assertEqual(rc, 0)
        self.assertIn(json.dumps(["connection", "up", "uuid", uid, "ifname", "wlan0"]), self.calls())
        rc, _ = self.run_verb("forget", {"uuid": uid})
        self.assertEqual(rc, 0)
        self.assertEqual(self.run_verb("list")[1]["profiles"], [])

    def test_duplicate_and_limit(self):
        self.run_verb("add", {"ssid": "A", "psk": "password1"})
        rc, out = self.run_verb("add", {"ssid": "A", "psk": "password2"})
        self.assertEqual(rc, 1)
        for i in range(9):
            self.run_verb("add", {"ssid": "N%d" % i, "psk": "password1"})
        rc, out = self.run_verb("add", {"ssid": "Z", "psk": "password1"})
        self.assertIn("at most", out["error"])

    def test_scan_parses_dedupes_hides_hidden_and_rate_limits(self):
        rc, out = self.run_verb("scan")
        self.assertEqual(rc, 0)
        names = [n["ssid"] for n in out["networks"]]
        self.assertEqual(names, ["Hotel: Guest", "Cafe"])
        self.assertEqual(out["networks"][0]["signal"], 70)
        self.assertTrue(out["networks"][1]["open"])
        self.assertTrue(out["rescanned"])
        rc, out = self.run_verb("scan")
        self.assertFalse(out["rescanned"], "second scan within 20 s reuses the list")
        self.assertNotIn("pb-ap", self.calls())

    def test_bad_usage(self):
        rc, out = self.run_verb("reboot")
        self.assertEqual(rc, 2)
        rc = self.u.main(["add"], stdin=io.StringIO("not json"))
        self.assertEqual(rc, 2)



class Inbox(T):
    """Web requests through the tmpfs inbox (PHP cannot run programs here)."""

    def setUp(self):
        super().setUp()
        self.run = os.path.join(self.d, "run")
        os.makedirs(os.path.join(self.run, "inbox"))
        os.makedirs(os.path.join(self.run, "out"))

    def put(self, rid, msg):
        with open(os.path.join(self.run, "inbox", rid + ".json"), "w") as f:
            f.write(msg if isinstance(msg, str) else json.dumps(msg))

    def answer(self, rid):
        with open(os.path.join(self.run, "out", rid + ".json")) as f:
            return json.load(f)

    def test_request_consumed_and_answered(self):
        import time
        secret = "inbox secret 123"
        self.put("0123456789abcdef", {"verb": "add", "req": {"ssid": "Net", "psk": secret}, "at": time.time()})
        self.assertEqual(self.u.serve_inbox(), 1)
        self.assertEqual(os.listdir(os.path.join(self.run, "inbox")), [], "request deleted")
        a = self.answer("0123456789abcdef")
        self.assertTrue(a["ok"])
        self.assertNotIn(secret, json.dumps(a))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.run, "out", "0123456789abcdef.json")).st_mode), 0o640)

    def test_expired_malformed_and_hostile_requests(self):
        import time
        self.put("1111111111111111", {"verb": "add", "req": {"ssid": "Old", "psk": "password1"}, "at": time.time() - 600})
        self.put("2222222222222222", "{nope")
        self.put("3333333333333333", {"verb": "serve-inbox", "at": time.time()})
        self.put("not-an-id", {"verb": "status", "at": time.time()})
        os.symlink("/etc/hostname", os.path.join(self.run, "inbox", "4444444444444444.json"))
        self.u.serve_inbox()
        self.assertEqual(os.listdir(os.path.join(self.run, "inbox")), [], "everything removed, even junk")
        self.assertIn("expired", self.answer("1111111111111111")["error"])
        self.assertIn("malformed", self.answer("2222222222222222")["error"])
        self.assertIn("malformed", self.answer("3333333333333333")["error"])
        self.assertFalse(os.path.exists(os.path.join(self.run, "out", "not-an-id.json")))
        self.assertFalse(os.path.exists(os.path.join(self.run, "out", "4444444444444444.json")))
        self.assertEqual(os.listdir(os.path.join(self.d, "keys")), [], "expired add saved nothing")

    def test_php_round_trip(self):
        import shutil
        import subprocess
        import threading
        import time
        php = shutil.which("php")
        if not php:
            self.skipTest("php not available")
        stop = threading.Event()

        def serve():
            while not stop.is_set():
                self.u.serve_inbox()
                time.sleep(0.1)
        th = threading.Thread(target=serve, daemon=True)
        th.start()
        code = ("require %r; echo json_encode([piratebox_uplink_available(), piratebox_uplink_request('add', "
                "['ssid' => 'PhpNet', 'psk' => 'php secret 99'], 10.0), piratebox_uplink_request('reboot')]);"
                % os.path.join(ROOT, "var/www/html/includes/uplink.php"))
        r = subprocess.run([php, "-r", code], capture_output=True, text=True, timeout=30,
                           env=dict(os.environ, PIRATEBOX_UPLINK_TEST_RUN=self.run))
        stop.set()
        th.join(5)
        avail, add, bad = json.loads(r.stdout)
        self.assertTrue(avail)
        self.assertTrue(add["ok"], add)
        self.assertFalse(bad["ok"])
        self.assertEqual(os.listdir(os.path.join(self.run, "inbox")), [])
        self.assertNotIn("php secret 99", "".join(open(os.path.join(self.run, "out", f)).read() for f in os.listdir(os.path.join(self.run, "out"))))

    def test_php_reports_not_installed(self):
        import shutil
        import subprocess
        php = shutil.which("php")
        if not php:
            self.skipTest("php not available")
        code = ("require %r; echo json_encode(piratebox_uplink_request('status'));"
                % os.path.join(ROOT, "var/www/html/includes/uplink.php"))
        r = subprocess.run([php, "-r", code], capture_output=True, text=True, timeout=10,
                           env=dict(os.environ, PIRATEBOX_UPLINK_TEST_RUN=os.path.join(self.d, "nope")))
        self.assertEqual(json.loads(r.stdout), {"ok": False, "error": "not_installed"})

if __name__ == "__main__":
    unittest.main()

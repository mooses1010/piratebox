#!/usr/bin/env python3
"""Emergency Mode reliability (docs/EMERGENCY-MODE.md), tested entirely in
scratch folders as an ordinary user - the live mode is never read or changed:
the mode program (saving, restore after power loss, admin requests, refusals),
agreement between the website, OLED and LCD readers, the PHP request route,
the admin page, and the installer (install, failure, rollback).
Run: python3 tools/test_emergency_mode.py"""
import ast
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import http.cookiejar
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "var/www/html"
SCRIPT = ROOT / "set_piratebox_mode.sh"
INSTALLER = ROOT / "tools/install_emergency_mode.sh"
METRICS_LINE = re.compile(r"^(\d+)\s+(normal|emergency)$")      # includes/metrics.php


class Scratch(unittest.TestCase):
    def setUp(self):
        base = Path.home() / ".cache/piratebox-tests"
        base.mkdir(parents=True, exist_ok=True)
        self.t = Path(tempfile.mkdtemp(prefix="pb-mode-", dir=base))
        (self.t / "var/www/html/data").mkdir(parents=True)

    def tearDown(self):
        for p in self.t.rglob("*"):                       # undo chmods made by a test
            if p.is_dir() and not p.is_symlink():
                p.chmod(0o755)
        shutil.rmtree(self.t, ignore_errors=True)

    def mode(self, *args, check=True):
        r = subprocess.run([str(SCRIPT), *args], env=dict(os.environ, PIRATEBOX_MODE_TEST_ROOT=str(self.t)),
                           capture_output=True, text=True, timeout=30)
        if check:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def runtime(self):
        p = self.t / "tmp/piratebox/mode"
        return p.read_text() if p.exists() else None

    def saved(self):
        p = self.t / "var/lib/piratebox-mode/state"
        return dict(l.split("=", 1) for l in p.read_text().splitlines()) if p.exists() else None

    def state(self):
        p = self.t / "tmp/piratebox/mode-state.json"
        return json.loads(p.read_text()) if p.exists() else None

    def log(self):
        p = self.t / "var/www/html/data/mode-transitions.log"
        return p.read_text().splitlines() if p.exists() else []

    def inbox(self):
        d = self.t / "var/www/html/data/mode-request"
        d.mkdir(exist_ok=True)
        return d


class ModeProgram(Scratch):
    def test_switch_saves_and_logs_once(self):
        self.mode("emergency")
        self.assertEqual(self.runtime(), "emergency\n")
        self.assertEqual(self.saved()["mode"], "emergency")
        self.assertEqual(self.saved()["source"], "operator")
        st = self.state()
        self.assertEqual((st["mode"], st["source"], st["saved"]), ("emergency", "operator", True))
        self.mode("emergency")                                  # no change: no second log line
        self.mode("normal")
        log = self.log()
        self.assertEqual([l.split()[1] for l in log], ["emergency", "normal"])
        self.assertTrue(all(METRICS_LINE.match(l) for l in log))   # the Stats page still parses every line

    def test_power_loss_comes_back_in_saved_mode(self):
        self.mode("emergency")
        shutil.rmtree(self.t / "tmp")                           # RAM gone: power loss or reboot
        self.assertIsNone(self.runtime())
        r = self.mode("restore")
        self.assertIn("emergency", r.stdout)
        self.assertEqual(self.runtime(), "emergency\n")
        self.assertEqual(len(self.log()), 1)                    # restore is not a new transition
        self.mode("normal")
        shutil.rmtree(self.t / "tmp")
        self.mode("restore")
        self.assertEqual(self.runtime(), "normal\n")

    def test_nothing_saved_or_damaged_starts_normal(self):
        self.mode("restore")
        self.assertEqual(self.runtime(), "normal\n")
        self.assertFalse(self.state()["saved"])
        d = self.t / "var/lib/piratebox-mode"
        d.mkdir(parents=True, exist_ok=True)
        for junk in ("mode=EMERGENCY\n", "garbage", "", "mode=emergency; rm -rf /\n"):
            (d / "state").write_text(junk)
            r = self.mode("restore")
            self.assertEqual(self.runtime(), "normal\n", junk)
            self.assertIn("unreadable", r.stderr)

    def test_saved_file_written_safely(self):
        self.mode("emergency")
        d = self.t / "var/lib/piratebox-mode"
        self.assertEqual([p.name for p in d.iterdir()], ["state"])          # no temp files left
        self.assertEqual(stat.S_IMODE((d / "state").stat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE((self.t / "tmp/piratebox/mode").stat().st_mode), 0o644)

    def test_cannot_save_still_switches_and_says_so(self):
        (self.t / "var/lib").mkdir(parents=True)
        (self.t / "var/lib").chmod(0o555)
        r = self.mode("emergency")
        self.assertEqual(self.runtime(), "emergency\n")
        self.assertIn("could not be saved", r.stderr)
        self.assertFalse(self.state()["saved"])

    def test_adopt_keeps_whatever_is_in_force(self):
        (self.t / "tmp/piratebox").mkdir(parents=True)
        (self.t / "tmp/piratebox/mode").write_text("emergency\n")
        self.mode("adopt")
        self.assertEqual(self.runtime(), "emergency\n")
        self.assertEqual((self.saved()["mode"], self.saved()["source"]), ("emergency", "install"))
        self.mode("normal")
        self.mode("adopt")                                      # an existing choice is never replaced
        self.assertEqual(self.saved()["mode"], "normal")
        self.assertEqual(self.log(), [self.log()[0]])

    def test_usage_and_sources(self):
        for bad in (["emergency", "admin"], ["foo"], [], ["normal", "x", "y"], ["restore", "now"]):
            self.assertEqual(self.mode(*bad, check=False).returncode, 1, bad)
        self.mode("emergency", "switch")
        self.assertEqual(self.saved()["source"], "switch")
        self.assertIsNone(self.state().get("request"))

    def test_sudo_lines_still_match(self):
        text = (ROOT / "etc/sudoers.d/piratebox-claude").read_text()
        lines = re.findall(r"set_piratebox_mode\.sh (\w+)", text)
        self.assertEqual(sorted(lines), ["emergency", "normal", "status"])
        for a in lines:
            self.assertEqual(self.mode(a, check=False).returncode, 0, a)

    def test_status_without_root(self):
        r = subprocess.run([str(SCRIPT), "status"], env=dict(os.environ, PIRATEBOX_MODE_TEST_ROOT=str(self.t)), capture_output=True, text=True)
        self.assertIn("In force now: normal", r.stdout)
        self.assertIn("Saved choice: none", r.stdout)

    def test_root_ignores_test_root(self):
        src = SCRIPT.read_text()
        self.assertIn('if [ "$(id -u)" -ne 0 ] && [ -n "${PIRATEBOX_MODE_TEST_ROOT:-}" ]; then', src)

    def test_without_test_root_a_normal_user_is_refused(self):
        env = {k: v for k, v in os.environ.items() if k != "PIRATEBOX_MODE_TEST_ROOT"}
        r = subprocess.run([str(SCRIPT), "emergency"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("must be run as root", r.stderr)


class AdminRequests(Scratch):
    def put(self, name, text):
        p = self.inbox() / name
        p.write_text(text)
        return p

    def test_valid_request_applied_and_reported(self):
        self.put("a", f"emergency {int(time.time())} 0123456789abcdef\n")
        self.mode("apply-requests")
        self.assertEqual(self.runtime(), "emergency\n")
        self.assertEqual(self.state()["request"]["id"], "0123456789abcdef")
        self.assertEqual(self.state()["request"]["result"], "applied")
        self.assertEqual(self.saved()["source"], "admin")
        self.assertEqual(list(self.inbox().iterdir()), [])

    def test_old_future_and_junk_refused(self):
        now = int(time.time())
        for line in (f"emergency {now - 500} 0123456789abcdef", f"emergency {now + 600} 0123456789abcdef", "emergency now 0123456789abcdef",
                     f"EMERGENCY {now} 0123456789abcdef", f"emergency {now} xyz", f"emergency {now} 0123456789abcdef; reboot",
                     f"silly {now} 0123456789abcdef", ""):
            self.put("r", line + "\n")
            self.mode("apply-requests")
            self.assertNotEqual(self.runtime(), "emergency\n", line)
            self.assertEqual(list(self.inbox().iterdir()), [], line)

    def test_links_folders_and_big_files_removed_targets_untouched(self):
        outside = self.t / "precious.txt"
        outside.write_text(f"emergency {int(time.time())} 0123456789abcdef\n")
        os.symlink(outside, self.inbox() / "link")
        (self.inbox() / "folder").mkdir()
        (self.inbox() / "folder/inner").write_text("x")
        self.put("big", f"emergency {int(time.time())} 0123456789abcdef" + " " * 100)
        self.mode("apply-requests")
        self.assertNotEqual(self.runtime(), "emergency\n")
        self.assertEqual(list(self.inbox().iterdir()), [])
        self.assertTrue(outside.exists())

    def test_inbox_itself_a_link_is_ignored(self):
        real = self.t / "elsewhere"
        real.mkdir()
        (real / "x").write_text(f"emergency {int(time.time())} 0123456789abcdef\n")
        os.symlink(real, self.t / "var/www/html/data/mode-request")
        self.mode("apply-requests")
        self.assertTrue((real / "x").exists())
        self.assertNotEqual(self.runtime(), "emergency\n")

    def test_last_request_wins(self):
        now = int(time.time())
        self.put("1", f"emergency {now} 000000000000000a\n")
        self.put("2", f"normal {now} 000000000000000b\n")
        self.mode("apply-requests")
        self.assertEqual(self.runtime(), "normal\n")


class Readers(Scratch):
    """The website, the OLED and the LCD read the one file with the one rule."""
    CASES = {"emergency\n": "emergency", "emergency": "emergency", "  EMERGENCY \n": "emergency", "normal\n": "normal", "": "normal",
             "garbage": "normal", "emergency now": "normal", None: "normal"}

    def php(self):
        code = "require '%s/includes/mode.php'; echo piratebox_get_mode();" % WEB
        return subprocess.run(["php", "-r", code], env=dict(os.environ, PIRATEBOX_MODE_TEST_ROOT=str(self.t)), capture_output=True, text=True).stdout

    def oled(self, path):
        src = (ROOT / "piratebox_oled_daemon.py").read_text()
        fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "read_mode")
        ns = {"MODE_FILE": str(path)}
        exec(compile(ast.Module([fn], []), "read_mode", "exec"), ns)
        return ns["read_mode"]()

    def lcd(self, path):
        src = (ROOT / "piratebox_lcd_pages.py").read_text()
        self.assertIn('"mode": "emergency" if _text(MODE).strip().lower() == "emergency" else "normal"', src)
        text = path.read_text() if path.exists() else ""          # _text() gives "" for a missing file
        return "emergency" if text.strip().lower() == "emergency" else "normal"

    def test_all_three_agree(self):
        path = self.t / "tmp/piratebox/mode"
        path.parent.mkdir(parents=True)
        self.assertIn('MODE_FILE = "/tmp/piratebox/mode"', (ROOT / "piratebox_oled_daemon.py").read_text())
        self.assertIn('MODE = "/tmp/piratebox/mode"', (ROOT / "piratebox_lcd_pages.py").read_text())
        for content, want in self.CASES.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_text(content)
            self.assertEqual((self.php(), self.oled(path), self.lcd(path)), (want, want, want), repr(content))

    def test_what_the_program_writes_every_reader_reads(self):
        path = self.t / "tmp/piratebox/mode"
        for m in ("emergency", "normal", "emergency"):
            self.mode(m)
            self.assertEqual((self.php(), self.oled(path), self.lcd(path)), (m, m, m))


class PhpRoute(Scratch):
    def php(self, code):
        env = dict(os.environ, PIRATEBOX_MODE_TEST_ROOT=str(self.t))
        return subprocess.run(["php", "-r", "require '%s/includes/mode.php'; %s" % (WEB, code)], env=env, capture_output=True, text=True, timeout=30)

    def test_request_written_in_the_accepted_format(self):
        self.inbox()
        r = self.php("echo json_encode(piratebox_mode_request('emergency'));")
        d = json.loads(r.stdout)
        self.assertTrue(d["ok"])
        files = [p for p in self.inbox().iterdir()]
        self.assertEqual([p.name for p in files], [d["id"]])
        self.assertRegex(files[0].read_text(), r"^emergency \d{10} [0-9a-f]{16}\n$")
        self.mode("apply-requests")
        r = self.php("echo piratebox_mode_wait('%s', 1.0), ' ', json_encode(piratebox_mode_state());" % d["id"])
        self.assertTrue(r.stdout.startswith("applied "))
        self.assertEqual(json.loads(r.stdout.split(" ", 1)[1])["mode"], "emergency")

    def test_refusals(self):
        r = self.php("echo json_encode([piratebox_mode_request('emergency'), piratebox_mode_request('silly')]);")
        a, b = json.loads(r.stdout)
        self.assertEqual((a["error"], b["error"]), ("not_installed", "invalid"))
        self.inbox()
        r = self.php("echo piratebox_mode_wait('0000000000000000', 0.3);")
        self.assertEqual(r.stdout, "pending")


class AdminPage(Scratch):
    """admin/mode.php over HTTP in PHP's test server, with a stand-in for the path unit."""
    def setUp(self):
        super().setUp()
        (self.t / "sess").mkdir()
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        env = dict(os.environ, PIRATEBOX_MODE_TEST_ROOT=str(self.t), PIRATEBOX_TEST_DATA_DIR=str(self.t / "var/www/html/data"), PHP_CLI_SERVER_WORKERS="2")
        self.srv = subprocess.Popen(["php", "-d", "session.save_path=" + str(self.t / "sess"), "-d", "log_errors=1", "-d", "display_errors=0",
                                     "-d", "error_log=" + str(self.t / "php.log"), "-S", f"127.0.0.1:{self.port}", "-t", str(WEB / "public")],
                                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                break
            except OSError:
                time.sleep(0.05)
        self.stop = threading.Event()
        self.unit = threading.Thread(target=self.path_unit, daemon=True)
        jar = http.cookiejar.CookieJar()

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), NoRedirect)

    def tearDown(self):
        self.stop.set()
        self.srv.terminate()
        self.srv.wait(5)
        log = (self.t / "php.log").read_text() if (self.t / "php.log").exists() else ""
        super().tearDown()
        self.assertNotIn("Fatal", log)
        self.assertNotIn("Warning", log)

    def path_unit(self):
        d = self.t / "var/www/html/data/mode-request"
        while not self.stop.is_set():
            if d.is_dir() and any(not p.name.startswith(".") for p in d.iterdir()):
                self.mode("apply-requests")
            time.sleep(0.05)

    def get(self):
        with self.op.open(f"http://127.0.0.1:{self.port}/admin/mode.php", timeout=20) as r:
            return r.read().decode()

    def post(self, data):
        html = self.get()
        tok = re.search(r'name="csrf_token" value="([^"]+)"', html)
        data = dict(data)
        data.setdefault("csrf_token", tok.group(1) if tok else "none")
        try:
            self.op.open(urllib.request.Request(f"http://127.0.0.1:{self.port}/admin/mode.php", data=urllib.parse.urlencode(data).encode()), timeout=20)
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 303)
        return self.get()

    def test_shows_state_and_install_hint_before_install(self):
        html = self.get()
        self.assertIn(">Normal<", html)
        self.assertIn("not saved yet on this PirateBox", html)
        self.assertIn("Not wired", html)
        self.assertIn("mode service is not installed yet", html)

    def test_enter_and_leave(self):
        self.inbox()
        self.mode("adopt")
        self.unit.start()
        html = self.post({"mode": "emergency", "confirm": "1"})
        self.assertIn("Emergency Mode is now in force", html)
        self.assertIn("saved for the next start", html)
        self.assertEqual(self.runtime(), "emergency\n")
        self.assertIn("Return to Normal Mode", html)
        html = self.post({"mode": "normal", "confirm": "1"})
        self.assertIn("Normal Mode is now in force", html)
        self.assertEqual(self.runtime(), "normal\n")
        self.assertEqual(len(self.log()), 2)

    def test_needs_confirmation_and_fresh_token(self):
        self.inbox()
        self.unit.start()
        self.assertIn("Not confirmed", self.post({"mode": "emergency"}))
        self.assertIn("Nothing was changed", self.post({"mode": "emergency", "confirm": "1", "csrf_token": "stale"}))
        self.assertNotEqual(self.runtime(), "emergency\n")

    def test_no_answer_is_reported_honestly(self):
        self.inbox()                                            # installed inbox, but no service running
        html = self.post({"mode": "emergency", "confirm": "1"})
        self.assertIn("No answer from the mode service yet", html)

    def test_refused_from_visitor_wifi(self):
        code = ("$_SERVER['REQUEST_METHOD'] = 'POST'; $_SERVER['REMOTE_ADDR'] = '10.0.0.23'; $_SESSION = ['csrf_token' => 't'];"
                "$_POST = ['csrf_token' => 't', 'mode' => 'emergency', 'confirm' => '1'];"
                "register_shutdown_function(function () { echo json_encode($_SESSION['mode_result'] ?? null); });"
                "include '%s/public/admin/mode.php';" % WEB)
        self.inbox()
        r = subprocess.run(["php", "-r", code], env=dict(os.environ, PIRATEBOX_MODE_TEST_ROOT=str(self.t)), capture_output=True, text=True, timeout=30)
        res = json.loads(r.stdout[r.stdout.rindex("["):])
        self.assertFalse(res[0])
        self.assertIn("secure admin site", res[1])
        self.assertEqual(list(self.inbox().iterdir()), [])


class Installer(Scratch):
    def run_installer(self, *args, check=True):
        env = dict(os.environ, PIRATEBOX_EMERGENCY_TEST_ROOT=str(self.t))
        r = subprocess.run(["bash", str(INSTALLER), *args], env=env, capture_output=True, text=True, timeout=60)
        if check:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def setUp(self):
        super().setUp()
        (self.t / "usr/local/bin").mkdir(parents=True)
        (self.t / "usr/local/bin/set_piratebox_mode.sh").write_text("#!/bin/bash\necho old\n")
        (self.t / "usr/local/bin/piratebox_deploy.sh").write_text("#!/bin/bash\necho old deploy\n")
        (self.t / "usr/local/bin/purge_uploads.sh").write_text("#!/bin/bash\necho old purge\n")
        (self.t / "tmp/piratebox").mkdir(parents=True)

    def test_dry_run_changes_nothing(self):
        before = sorted(str(p) for p in self.t.rglob("*"))
        r = self.run_installer("--dry-run")
        self.assertIn("would replace", r.stdout)
        self.assertIn("would add", r.stdout)
        self.assertEqual(sorted(str(p) for p in self.t.rglob("*")), before)

    def test_install_keeps_emergency_and_proves_the_route(self):
        (self.t / "tmp/piratebox/mode").write_text("emergency\n")
        r = self.run_installer()
        self.assertIn("admin route answers; mode unchanged: emergency", r.stdout)
        self.assertEqual(self.runtime(), "emergency\n")
        self.assertEqual(self.saved()["mode"], "emergency")
        self.assertEqual((self.t / "usr/local/bin/set_piratebox_mode.sh").read_text(), SCRIPT.read_text())
        self.assertEqual((self.t / "usr/local/bin/piratebox_deploy.sh").read_text(), (ROOT / "piratebox_deploy.sh").read_text())
        self.assertEqual((self.t / "usr/local/bin/purge_uploads.sh").read_text(), (ROOT / "purge_uploads.sh").read_text())
        for u in ("piratebox-mode-restore.service", "piratebox-mode-request.path", "piratebox-mode-request.service"):
            self.assertTrue((self.t / "etc/systemd/system" / u).exists())
        calls = (self.t / "systemctl.log").read_text()
        self.assertIn("enable piratebox-mode-restore.service", calls)
        self.assertIn("enable --now piratebox-mode-request.path", calls)
        self.assertNotIn("restart", calls)
        self.assertNotIn("start piratebox-mode-restore", calls)
        self.assertEqual(self.log(), [])                        # no transition happened
        self.assertEqual(stat.S_IMODE(self.inbox().stat().st_mode), 0o700)

    def test_install_on_normal_box_stays_normal(self):
        self.run_installer()
        self.assertIn(self.runtime(), (None, "normal\n"))
        self.assertEqual(self.saved()["mode"], "normal")

    def test_rollback_restores_previous_files(self):
        self.run_installer()
        r = self.run_installer("rollback")
        self.assertEqual((self.t / "usr/local/bin/set_piratebox_mode.sh").read_text(), "#!/bin/bash\necho old\n")
        self.assertEqual((self.t / "usr/local/bin/piratebox_deploy.sh").read_text(), "#!/bin/bash\necho old deploy\n")
        self.assertEqual((self.t / "usr/local/bin/purge_uploads.sh").read_text(), "#!/bin/bash\necho old purge\n")
        self.assertFalse((self.t / "etc/systemd/system/piratebox-mode-request.path").exists())
        self.assertFalse((self.t / "var/www/html/data/mode-request").exists())
        self.assertIn("disable --now piratebox-mode-request.path", (self.t / "systemctl.log").read_text())

    def test_failure_rolls_back_by_itself(self):
        (self.t / "tmp/piratebox/mode-state.json").mkdir()       # status file cannot be written
        r = self.run_installer(check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("INSTALL FAILED", r.stderr)
        self.assertEqual((self.t / "usr/local/bin/set_piratebox_mode.sh").read_text(), "#!/bin/bash\necho old\n")

    def test_status(self):
        r = self.run_installer("status")
        self.assertIn("Mode in force: normal", r.stdout)
        self.assertIn("absent", r.stdout)


class Units(unittest.TestCase):
    def test_units_are_valid_and_hardened(self):
        units = [ROOT / "etc/systemd/system" / u for u in ("piratebox-mode-restore.service", "piratebox-mode-request.service", "piratebox-mode-request.path")]
        r = subprocess.run(["systemd-analyze", "verify", "--man=no", *map(str, units)], capture_output=True, text=True)
        problems = [l for l in r.stderr.splitlines() if "set_piratebox_mode.sh" not in l and l.strip()]
        self.assertEqual(problems, [])
        for u in units[:2]:
            text = u.read_text()
            for k in ("NoNewPrivileges=yes", "ProtectSystem=strict", "PrivateNetwork=yes", "ProtectHome=yes"):
                self.assertIn(k, text, u.name)
        restore = units[0].read_text()
        for svc in ("php8.4-fpm.service", "piratebox-oled.service", "piratebox-lcd.service"):
            self.assertIn(svc, re.search(r"^Before=(.*)$", restore, re.M).group(1))
        self.assertIn("DirectoryNotEmpty=/var/www/html/data/mode-request", units[2].read_text())


if __name__ == "__main__":
    unittest.main()

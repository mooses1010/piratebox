#!/usr/bin/env python3
"""recovery/install.py, layout.py, check.py and maps.py. The installer only ever
writes into a temporary folder here and every system command is recorded, not run.
The real nginx, PHP, dnsmasq, chrony, nftables and sudo checkers then read the
result inside a private namespace.  Run: python3 tools/test_recovery_install.py"""
import contextlib
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "recovery"))
import check  # noqa: E402
import install as I  # noqa: E402
import layout as L  # noqa: E402
import maps  # noqa: E402

DISK = "/var/tmp"      # /tmp is memory on the Pi
with open(os.path.join(REPO, "recovery/install.conf.example")) as f:
    EXAMPLE = f.read()


def choices(**k):
    k.setdefault("battery", "waveshare-hat-d")
    text = EXAMPLE
    for key, v in k.items():
        text, n = re.subn(rf"(?m)^{key} =.*$", f"{key} = {v}", text)
        assert n == 1, key
    return L.Choices(text=text)


def quiet(fn, *a, **k):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        r = fn(*a, **k)
    return r, out.getvalue()


class Stage:
    def __init__(self, case, fail_at=None, **k):
        self.c, self.cmds, self.fail_at = choices(**k), [], fail_at
        self.root = tempfile.mkdtemp(prefix="pbinst", dir=DISK)
        case.addCleanup(shutil.rmtree, self.root)
        assert self.root.startswith(DISK + "/pbinst")
        self.put("etc/os-release", "ID=debian\nVERSION_CODENAME=trixie\n")
        self.put("etc/rpi-issue", "x\n")
        self.put("etc/nftables.conf", "# distribution's own\n")
        self.put("boot/firmware/config.txt", "dtparam=audio=on\n#dtparam=i2c_arm=on\n[cm5]\ndtoverlay=dwc2\n")
        self.put("boot/firmware/cmdline.txt", "console=tty1 root=PARTUUID=1-2 rootwait\n")
        self.t = I.Target(self.root, self.record, chown=False)

    def put(self, rel, text):
        os.makedirs(os.path.dirname(os.path.join(self.root, rel)), exist_ok=True)
        with open(os.path.join(self.root, rel), "w") as f:
            f.write(text)

    def record(self, *cmd, **kw):
        self.cmds.append(cmd)
        if self.fail_at and cmd[:len(self.fail_at)] == self.fail_at:
            raise subprocess.CalledProcessError(1, cmd)

    def go(self, answer="yes"):
        return quiet(I.install, self.c, self.t, lambda n: False, lambda q: answer)

    def text(self, rel):
        return self.t.read(rel).decode()


class Choices(unittest.TestCase):
    def test_battery_must_be_answered(self):
        with self.assertRaisesRegex(L.Stop, "battery"):
            L.Choices(text=EXAMPLE)

    def test_bad_values(self):
        for k in ({"ssid": "a;b"}, {"channel": "14"}, {"user": "root"}, {"user": "a b"}, {"oled": "maybe"}, {"country": "us"}):
            with self.assertRaises(L.Stop, msg=k):
                choices(**k)
        with self.assertRaisesRegex(L.Stop, "unknown setting"):
            L.Choices(text=EXAMPLE + "\npassword = x\n")


class Layout(unittest.TestCase):
    def test_original_choices_change_only_the_interface(self):
        c = choices()
        for rel, (data, *_) in L.expected(c, "/home/moose/piratebox").items():
            src = os.path.join(REPO, rel.replace("usr/local/bin/", ""))
            if os.path.exists(src):
                with open(src, "rb") as f:
                    a, b = f.read().splitlines(), data.splitlines()
                self.assertLessEqual({x for x, y in zip(a, b) if x != y} | set(a[len(b):]), {b"interface=wlan0"}, rel)
                self.assertEqual(len(a), len(b))

    def test_every_project_system_file_is_accounted_for(self):
        listed = {r for r, _ in L.CONFIG}
        tracked = subprocess.run(["git", "-C", REPO, "ls-files", "etc"], capture_output=True, text=True, check=True).stdout.split()
        lost = [p for p in tracked if p not in listed and not any(p.startswith(e) for e in L.ELSEWHERE)]
        self.assertEqual(lost, [], "add to CONFIG or ELSEWHERE in recovery/layout.py")

    def test_every_imported_module_is_installed(self):
        names = {n[:-3] for n in L.programs() if n.endswith(".py")}
        for n in L.programs():
            for m in re.findall(r"(?m)^\s*(?:import|from) (piratebox_\w+)", L.source(n)):
                self.assertIn(m, names, n)

    def test_unit_programs_exist(self):
        c = choices()
        have = L.expected(c)
        for rel, (data, *_) in have.items():
            if rel.endswith(".service"):
                for p in re.findall(r"(?m)^Exec\w+=.*?(/usr/local/bin/[\w.-]+)", data.decode()):
                    self.assertIn(p[1:], have, rel)

    def test_other_account_and_folder(self):
        for rel, (data, *_) in L.expected(choices(user="alex"), "/home/alex/box").items():
            live = [x for x in data.decode().splitlines() if not x.strip().startswith(("#", "//", ";"))]
            left = [x for x in live if re.search(r"/home/moose|\bmoose\b", x) and "# " not in x.split("moose")[0]]
            self.assertEqual([x for x in left if "PIRATEBOX_USER" not in x], [], rel)
        self.assertIn('SRC="/home/alex/box/var/www/html/"', L.expected(choices(user="alex"), "/home/alex/box")["usr/local/bin/piratebox_deploy.sh"][0].decode())

    def test_builtin_wifi(self):
        have = {k: v[0].decode() for k, v in L.expected(choices(wifi_adapter="builtin", ssid="My Box")).items()}
        self.assertIn("\ninterface=wlan0\n", "\n" + have["etc/hostapd/hostapd.conf"])
        self.assertIn("\nssid=My Box\n", have["etc/hostapd/hostapd.conf"])
        self.assertNotRegex(have["etc/hostapd/hostapd.conf"], "(?m)^ht_capab")
        self.assertRegex(have["etc/dhcpcd.conf"], "(?m)^interface wlan0$")
        unit = [x for x in have[L.UNIT + "hostapd.service.d/override.conf"].splitlines() if not x.startswith("#")]
        self.assertFalse([x for x in unit if "pb-ap" in x or "x2dap" in x], unit)
        self.assertIn('IFACE = "wlan0"', have["usr/local/bin/piratebox_ap_health.py"])

    def test_boot_files(self):
        c = choices()
        once = L.boot_config("a=1\n[pi4]\ndtparam=i2c_arm=on\n", c)
        self.assertIn("[all]\n# PirateBox\ndtparam=i2c_arm=on\ndtoverlay=i2c-rtc,ds3231\n", once)
        self.assertEqual(L.boot_config(once, c), once)
        self.assertNotIn("ds3231", L.boot_config("", choices(rtc="none")))
        line = L.boot_cmdline("root=x cfg80211.ieee80211_regdom=GB quiet\n", c)
        self.assertEqual(line, "root=x quiet cfg80211.ieee80211_regdom=US\n")
        self.assertEqual(L.boot_cmdline(line, c), line)


class Install(unittest.TestCase):
    def setUp(self):      # without the large document, which may be an LFS pointer in a development copy
        names = [n for n in L.web_files() if not n.endswith(".pdf")]
        old = L.web_files
        L.web_files = lambda: names
        self.addCleanup(setattr, L, "web_files", old)

    def test_lfs_pointer_is_refused(self):
        s = Stage(self)
        fake = os.path.relpath(os.path.join(s.root, "x.pdf"), REPO)
        s.put("x.pdf", "version https://git-lfs.github.com/spec/v1\n")
        L.web_files = lambda: [fake]
        with self.assertRaisesRegex(L.Stop, "git lfs pull"):
            s.go()
        self.assertEqual(s.cmds, [])

    def test_refuses_an_existing_piratebox(self):
        for p in ("var/www/html/includes/VERSION", "usr/local/bin/piratebox_status_helper.sh", "var/www/html/data/device-id.json"):
            s = Stage(self)
            s.put(p, "x")
            with self.assertRaisesRegex(L.Stop, "already installed"):
                s.go()
            self.assertEqual((s.cmds, s.t.changed, os.path.exists(s.root + "/var/lib")), ([], [], False))

    def test_refuses_other_systems_and_no(self):
        s = Stage(self)
        with self.assertRaisesRegex(L.Stop, "nothing was changed"):
            s.go("no")
        s.put("etc/os-release", "VERSION_CODENAME=bookworm\n")
        with self.assertRaisesRegex(L.Stop, "trixie"):
            s.go()
        self.assertEqual((s.cmds, s.t.changed), ([], []))

    def test_complete_run_again_and_check(self):
        s = Stage(self)
        _, out = s.go()
        self.assertIn("BATTERY PROTECTION IS OFF", out)
        self.assertRegex(s.text("etc/piratebox/ups-autoshutdown.conf"), "(?m)^mode=disabled$")
        self.assertEqual(s.text(L.STATE + "/before/etc/nftables.conf"), "# distribution's own\n")
        self.assertFalse(os.path.exists(s.root + "/usr/sbin/policy-rc.d"))
        self.assertEqual(os.stat(s.root + "/etc/sudoers.d/piratebox-claude").st_mode & 0o777, 0o440)
        self.assertEqual(os.stat(s.root + "/etc/nginx/.piratebox_admin_htpasswd").st_size, 0)
        flat = [" ".join(x) for x in s.cmds]
        self.assertFalse([x for x in flat if re.search(r"\b(start|restart|reboot|--now)\b", x)])
        enable = next(i for i, x in enumerate(flat) if x.startswith("systemctl enable"))
        self.assertLess(max(i for i, x in enumerate(flat) if x.startswith(("nginx", "visudo", "nft "))), enable)
        for n in ("piratebox-oled", "piratebox-mesh", "chrony", "nftables"):
            self.assertIn(n, flat[enable])
        # again, with data and the operator's own settings in place
        s.put("var/www/html/data/chat.json", "[1]")
        s.put("etc/piratebox/ups-autoshutdown.conf", "mode=dry-run\n")
        s.t.changed.clear()
        s.go()
        self.assertEqual(set(s.t.changed), {L.STATE + "/state.json", "usr/sbin/policy-rc.d"} | (set(s.t.changed) & {"var/www/html/includes/VERSION"}))
        self.assertEqual((s.text("var/www/html/data/chat.json"), s.text("etc/piratebox/ups-autoshutdown.conf")), ("[1]", "mode=dry-run\n"))
        (bad, notes), _ = quiet(check.compare, s.c, s.root, False)
        self.assertEqual(bad, ["BATTERY PROTECTION IS NOT ON (mode: dry-run)"])
        s.put("etc/dnsmasq.conf", "x")
        os.unlink(s.root + "/usr/local/bin/piratebox_temp_unit.py")
        (bad, _), _ = quiet(check.compare, s.c, s.root, False)
        self.assertEqual(len(bad), 3)

    def test_failed_check_enables_nothing_and_can_continue(self):
        s = Stage(self, fail_at=("nginx", "-t"))
        with self.assertRaises(subprocess.CalledProcessError):
            s.go()
        self.assertFalse([x for x in s.cmds if x[:2] == ("systemctl", "enable")])
        s.fail_at = ("apt-get", "install")
        with self.assertRaises(subprocess.CalledProcessError):
            s.go()
        self.assertFalse(os.path.exists(s.root + "/usr/sbin/policy-rc.d"))
        s.fail_at = None
        s.go()
        self.assertTrue([x for x in s.cmds if x[:2] == ("systemctl", "enable")])

    def test_backup_goes_into_a_new_installation_without_conflicts(self):
        import backup as b
        old, dest = Stage(self), tempfile.mkdtemp(prefix="pbinst", dir=DISK)
        self.addCleanup(shutil.rmtree, dest)
        for rel, text in {"var/www/html/data/mesh/policy.json": '{"old": 1}', "var/www/html/data/travel-mode.json": '{"travel_mode": true}',
                          "var/www/html/data/chat.json": "[1]", "etc/piratebox/ups-autoshutdown.conf": "mode=enabled\n", b.PROGRESSION: '{"schema_version": 1}',
                          "etc/nginx/.piratebox_admin_htpasswd": "admin:dummy", "etc/piratebox/hardware.conf": "esp32_bridge_serial=X1\n"}.items():
            old.put(rel, text)
        b.init(dest)
        crypto = b.Crypto("five random dummy words")
        quiet(b.create, dest, root=old.root, home=old.root, repo=REPO, crypto=crypto, assets=[])
        new = Stage(self, esp32_serial="Y2")
        new.go()
        quiet(b.restore, dest, "latest", new.root, crypto=crypto, apply=True)
        self.assertEqual(new.text("var/www/html/data/mesh/policy.json"), '{"old": 1}')
        self.assertEqual(new.text("etc/nginx/.piratebox_admin_htpasswd"), "admin:dummy")
        self.assertEqual(new.text("etc/piratebox/ups-autoshutdown.conf"), "mode=dry-run\n")
        self.assertEqual(new.text("etc/piratebox/hardware.conf").splitlines()[-1], "esp32_bridge_serial=Y2")
        (bad, _), _ = quiet(check.compare, new.c, new.root, False)
        self.assertEqual(bad, ["BATTERY PROTECTION IS NOT ON (mode: dry-run)"])

    def test_lcd_is_optional_and_never_switched_on(self):
        self.assertFalse(choices().has("lcd"))                          # also when install.conf is older than the LCD
        self.assertFalse(any("lcd" in r for r in L.expected(choices()) if not r.startswith("usr/local/bin/")))   # only modules the OLED reads reports with
        s = Stage(self, lcd="yes")
        s.go()
        self.assertIn("approved=no", s.text("etc/piratebox/lcd.conf").splitlines())
        self.assertTrue(os.path.exists(s.root + "/usr/local/bin/piratebox_lcd.py"))
        enable = next(x for x in s.cmds if x[:2] == ("systemctl", "enable"))
        self.assertIn("piratebox-lcd-preview.socket", enable)
        self.assertFalse({"piratebox-lcd", "piratebox-lcd.service"} & set(sum(s.cmds, ())))
        self.assertNotIn("i2c-gpio", s.text("boot/firmware/config.txt"))

    def test_touch_panel_is_optional_and_never_switched_on(self):
        self.assertFalse(choices().has("touch"))
        self.assertNotIn("etc/systemd/system/piratebox-touch.service", L.expected(choices()))
        s = Stage(self, lcd="yes", touch="yes")
        s.go()
        self.assertIn("approved=no", s.text("etc/piratebox/touch.conf").splitlines())
        self.assertTrue(os.path.exists(s.root + "/etc/systemd/system/piratebox-touch.service"))
        self.assertFalse({"piratebox-touch", "piratebox-touch.service"} & set(sum(s.cmds, ())))

    def test_small_box(self):
        s = Stage(self, wifi_adapter="builtin", battery="none", rtc="none", oled="no", buttons="no", esp32="no", mesh="no", fieldsync="no")
        _, out = s.go()
        self.assertNotIn("BATTERY", out)
        self.assertFalse(os.path.exists(s.root + "/etc/systemd/system/piratebox-oled.service"))
        enable = next(x for x in s.cmds if x[:2] == ("systemctl", "enable"))
        self.assertNotIn("piratebox-mesh", enable)
        self.assertNotIn("python3-luma.oled", s.c.packages())

    def test_real_checkers_accept_the_result(self):
        tools = {"nginx": "/usr/sbin/nginx", "php": "/usr/sbin/php-fpm8.4", "dnsmasq": "/usr/sbin/dnsmasq",
                 "chronyd": "/usr/sbin/chronyd", "nft": "/usr/sbin/nft", "visudo": "/usr/sbin/visudo"}
        if any(not os.path.exists(p) for p in tools.values()) or subprocess.run(["unshare", "-Urmn", "true"], capture_output=True).returncode:
            self.skipTest("needs the programs and user namespaces")
        for k in ({}, {"wifi_adapter": "builtin", "oled": "no"}):
            s = Stage(self, **k)
            s.go()
            for d in ("log", "run", "lib"):
                os.makedirs(f"{s.root}/scratch/{d}")
            # Everything below exists only inside this private mount namespace.
            script = f"""set -e
R={s.root}
for d in modules-enabled conf.d; do mkdir -p $R/etc/nginx/$d; done
for f in nginx.conf mime.types fastcgi_params fastcgi.conf; do [ -e $R/etc/nginx/$f ] || cp /etc/nginx/$f $R/etc/nginx/; done
[ -d $R/etc/nginx/snippets ]; cp -n /etc/nginx/snippets/fastcgi-php.conf $R/etc/nginx/snippets/
mkdir -p $R/scratch/log/nginx $R/scratch/run/php $R/scratch/run/nginx $R/scratch/lib
mount --bind $R/scratch/log /var/log; mount --bind $R/scratch/run /run; mount --bind $R/scratch/lib /var/lib/nginx
mount --bind $R/etc/nginx /etc/nginx
for f in php.ini pool.d/www.conf conf.d/99-piratebox-security.ini; do mount --bind $R/etc/php/8.4/fpm/$f /etc/php/8.4/fpm/$f; done
sed -i 's/^user www-data/user root/' $R/etc/nginx/nginx.conf
echo == nginx; /usr/sbin/nginx -t
echo == php; /usr/sbin/php-fpm8.4 -t
echo == dnsmasq; /usr/sbin/dnsmasq --test -C $R/etc/dnsmasq.conf
echo == chrony; /usr/sbin/chronyd -p -f $R/etc/chrony/chrony.conf >/dev/null
echo == nft; /usr/sbin/nft -c -f $R/etc/nftables.conf
for f in $R/etc/sudoers.d/*; do echo == $f; /usr/sbin/visudo -cf $f; done
echo ALL-OK
"""
            r = subprocess.run(["unshare", "-Urmn", "sh", "-c", script], capture_output=True, text=True)
            self.assertIn("ALL-OK", r.stdout, r.stdout + r.stderr)
            units = [os.path.join(s.root, r) for r in L.expected(s.c) if r.startswith(L.UNIT) and r.count("/") == 3]
            r = subprocess.run(["systemd-analyze", "verify", "--man=no", *units], capture_output=True, text=True)
            self.assertFalse([x for x in r.stderr.splitlines() if "piratebox" in x and "not executable" not in x], r.stderr)


class ReplacedBoard(unittest.TestCase):
    def test_serial_from_hardware_conf(self):
        sys.path.insert(0, REPO)
        import piratebox_esp32_supervisor as sup
        import piratebox_mesh as mesh
        with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
            for text, want in (("", "D"), ("# x\nesp32_bridge_serial=AB12\n", "AB12"), ("esp32_bridge_serial=../x\n", "D"), ("esp32_bridge_serial=\n", "D")):
                f.seek(0); f.truncate(); f.write(text); f.flush()
                for m in (sup, mesh):
                    self.assertEqual(m.hardware_setting("esp32_bridge_serial", "D", f.name), want, text)
        self.assertEqual(sup.hardware_setting("x", "D", "/nonexistent"), "D")
        self.assertIn("5CBB028993", mesh.EXCLUDED_SERIALS)


class Maps(unittest.TestCase):
    """A tiny made-up library; nothing is downloaded."""

    def setUp(self):
        from PIL import Image
        self.t = tempfile.mkdtemp(prefix="pbmaps", dir=DISK)
        self.addCleanup(shutil.rmtree, self.t)
        buf = io.BytesIO()
        Image.new("RGB", (600, 400), (10, 90, 160)).save(buf, "PNG")
        self.raw = buf.getvalue()
        m = {"id": "x-one", "url": "https://example.invalid/one.png", "file": "files/x-one.png", "thumb": "thumbs/x-one.jpg",
             "bytes": len(self.raw), "bytes_original": len(self.raw)}
        self.listing = os.path.join(self.t, "manifest.json")
        with open(self.listing, "w") as f:
            f.write('{"format": 1, "files": {"files/x-one.png": [%d, "%s"], "thumbs/x-one.jpg": [1, "0"]}}'
                    % (len(self.raw), hashlib.sha256(self.raw).hexdigest()))
        old = maps.catalog
        maps.catalog = lambda: [m]
        self.addCleanup(setattr, maps, "catalog", old)

    def test_fetch_and_refuse_changed(self):
        to = os.path.join(self.t, "lib")
        r, out = quiet(maps.fetch, to, listing=self.listing, get=lambda *a, **k: self.raw + b"changed")
        self.assertEqual(r, 1)
        self.assertIn("has changed", out)
        self.assertEqual(os.listdir(to), [])
        self.assertEqual(quiet(maps.fetch, to, listing=self.listing, get=lambda *a, **k: self.raw)[0], 0)
        self.assertEqual(open(to + "/files/x-one.png", "rb").read(), self.raw)
        r, out = quiet(maps.verify, to, self.listing)
        self.assertEqual(r, 0)
        self.assertIn("1 identical, 0 missing, 1 different", out)


class Manifest(unittest.TestCase):
    def test_covers_the_catalog(self):
        files = maps.load(maps.MANIFEST)["files"]
        self.assertEqual(set(files), {m[k] for m in maps.catalog() for k in ("file", "original", "thumb") if m.get(k)})
        self.assertFalse([m["id"] for m in maps.catalog() if not (m["url"].startswith("https://") and m["license"])])


if __name__ == "__main__":
    unittest.main(verbosity=1)

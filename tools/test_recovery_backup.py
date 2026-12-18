#!/usr/bin/env python3
"""recovery/backup.py with dummy data in temporary folders only.
Run: python3 tools/test_recovery_backup.py"""
import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "recovery"))
import backup as b  # noqa: E402

PW = "five random dummy words"
OLD = time.time() - 86400
FILES = {
    "etc/os-release": 'PRETTY_NAME="Test Linux"\n',
    b.WEB + "data/chat.json": '[{"text": "dummy SECRET-CHAT"}]',
    b.WEB + "data/messages.json": "[]",
    b.WEB + "data/chat.json.lock": "",
    b.WEB + "data/mode-transitions.log": "dummy\n",
    b.WEB + "data/temp-unit.json": '{"unit": "F"}',
    b.WEB + "data/fieldsync/config.json": '{"version": 1}',
    b.WEB + "data/fieldsync/requests.json": "{}",
    b.WEB + "data/connection-stats.json": "{}",
    b.WEB + "data/mesh/policy.json": '{"web_tx_enabled": false}',
    b.WEB + "public/uploads/SECRET-NAME photo.jpg": "not really",
    b.WEB + "public/uploads/sub/ünï.txt": "nested",
    b.PROGRESSION: json.dumps({"schema_version": 1, "device": {"name": "Dummy", "born_at": 1000}, "xp": {"total": 500, "level": 5}}),
    "var/lib/piratebox-oled/silly-mode.json": '{"on": true}',
    "var/lib/piratebox-oled/update-20260101-000000/piratebox_rpg.py": "old copy",
    "var/lib/piratebox-esp32/trips.json": '{"trips": [1]}',
    "var/lib/piratebox-esp32/ds18b20-roles.json": '{"28aa": "outside"}',
    "var/lib/piratebox-history/bme280_temp.json": "[1, 2]",
    "var/lib/piratebox-mesh/radios/one/messages.json": "[]",
    "var/lib/piratebox-mesh/hub.json": "{}",
    "var/lib/piratebox-power/journal.jsonl": '{"a": 1}\n',
    "var/lib/piratebox-clock/state.json": "{}",
    b.BATTERY: "# note\nmode=enabled\nthreshold_v=3.45\n",
    "etc/piratebox/admin-ca/ca.key": "DUMMY-CA-KEY",
    "etc/nginx/.piratebox_admin_htpasswd": "admin:DUMMY-HASH",
    "etc/nginx/sites-available/default": "server {}",
    "etc/php/8.4/fpm/php.ini": "x=1",
    "home/op/.ssh/id_dummy": "DUMMY-SSH",
    b.MAPS + "files/a.jpg": "map A",
    b.MAPS + "thumbs/a.jpg": "thumb",
    b.DOCS + "x.pdf": "doc",
}


class Case(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="pbtest")
        self.addCleanup(shutil.rmtree, self.t)
        self.root, self.dest, self.target = (os.path.join(self.t, n) for n in ("root", "dest", "target"))
        for rel, text in FILES.items():
            self.put(self.root, rel, text)
        os.mkdir(self.target)
        b.init(self.dest)
        self.crypto = b.Crypto(PW)

    def put(self, root, rel, text, when=OLD):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        os.utime(p, (when, when))
        return p

    def quiet(self, fn, *a, **k):
        self.out = io.StringIO()
        with contextlib.redirect_stdout(self.out):
            return fn(*a, **k)

    def make(self, **k):
        k.setdefault("crypto", self.crypto)
        k.setdefault("repo", REPO)
        return self.quiet(b.create, self.dest, root=self.root, home=os.path.join(self.root, "home/op"), **k)

    def restore(self, sid="latest", **k):
        k.setdefault("crypto", self.crypto)
        return self.quiet(b.restore, self.dest, sid, self.target, **k)

    def read(self, rel, root=None):
        with open(os.path.join(root or self.target, rel)) as f:
            return f.read()


class Create(Case):
    def test_complete_and_nothing_readable_outside(self):
        before = {p: os.stat(p).st_mtime_ns for p, in ((os.path.join(d, f),) for d, _, fs in os.walk(self.root) for f in fs)}
        sid, m = self.make()
        self.assertTrue(m["complete"], m)
        self.assertEqual(before, {p: os.stat(p).st_mtime_ns for p in before})
        everything = b"".join(open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(self.dest) for f in fs)
        for word in (b"SECRET", b"DUMMY-", b"28aa", b"id_dummy"):
            self.assertNotIn(word, everything)
        self.quiet(b.verify, self.dest, sid, self.crypto)

    def test_unencrypted_needs_asking_and_never_holds_keys(self):
        with self.assertRaisesRegex(b.Stop, "encrypted by default"):
            self.make(crypto=None)
        sid, m = self.make(crypto=None, allow_unencrypted=True)
        self.assertFalse(m["complete"])
        self.assertEqual(list(m["parts"]), ["state"])
        idx, _ = b.check_part(b.set_dir(self.dest, sid), m, "state", b.Crypto())
        self.assertFalse([e for e in idx if "admin" in e["path"] or ".ssh" in e["path"] or "nginx" in e["path"]])

    def test_static_files_are_stored_once(self):
        self.make()
        n = sum(len(f) for _, _, f in os.walk(os.path.join(self.dest, "assets")))
        self.put(self.root, b.MAPS + "files/b.jpg", "map B")
        self.make()
        self.assertEqual(sum(len(f) for _, _, f in os.walk(os.path.join(self.dest, "assets"))), n + 1)

    def test_unreadable_is_reported(self):
        if os.geteuid() == 0:
            self.skipTest("root reads everything")
        os.chmod(os.path.join(self.root, "var/lib/piratebox-mesh"), 0)
        self.addCleanup(os.chmod, os.path.join(self.root, "var/lib/piratebox-mesh"), 0o700)
        _, m = self.make()
        self.assertEqual(m["unreadable"], {"mesh": 1})
        self.assertFalse(m["complete"])
        self.assertIn("NOT COMPLETE", self.out.getvalue())

    def test_new_kind_of_data_is_noticed(self):
        self.put(self.root, b.WEB + "data/brand-new.json", "{}")
        self.make()
        self.assertIn("NOT saved: " + b.WEB + "data/brand-new.json", self.out.getvalue())
        self.assertNotIn("requests.json", self.out.getvalue())
        self.assertNotIn("update-2026", self.out.getvalue())

    def test_unprepared_folder_refused(self):
        with self.assertRaisesRegex(b.Stop, "Is the drive mounted"):
            b.create(self.target, root=self.root, crypto=self.crypto)
        with self.assertRaisesRegex(b.Stop, "not empty"):
            b.init(self.root)

    def test_full_disk_leaves_nothing_behind(self):
        real = b.shutil.disk_usage
        b.shutil.disk_usage = lambda p: real(p)._replace(free=1000)
        try:
            with self.assertRaisesRegex(b.Stop, "not enough room"):
                self.make()
        finally:
            b.shutil.disk_usage = real
        self.assertEqual(os.listdir(os.path.join(self.dest, "sets")), [])

    def test_symlinks_are_not_followed(self):
        os.symlink("/etc/passwd", os.path.join(self.root, b.WEB + "public/uploads/link"))
        sid, m = self.make()
        idx, _ = b.check_part(b.set_dir(self.dest, sid), m, "state", self.crypto)
        self.assertFalse([e for e in idx if e["path"].endswith("link")])

    def test_source_bundle_clones(self):
        repo = os.path.join(self.t, "project")
        g = ["git", "-C", repo, "-c", "user.name=x", "-c", "user.email=x@example.invalid"]
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        self.put(repo, "a.txt", "hello")
        subprocess.run(g + ["add", "."], check=True)
        subprocess.run(g + ["commit", "-q", "-m", "x"], check=True)
        self.put(repo, ".git/lfs/objects/2c/f2/" + b.sha_file(repo + "/a.txt"), "hello")
        sid, _ = self.make(assets=["source"], repo=repo)
        self.make(assets=["source"], repo=repo)      # unchanged project: the bundle is reused
        to = os.path.join(self.t, "x")
        self.quiet(b.extract, self.dest, sid, to, self.crypto, ["source"])
        subprocess.run(["git", "clone", "-q", os.path.join(to, "assets/source/piratebox.bundle"), os.path.join(self.t, "c")], check=True)
        self.assertEqual(self.read("a.txt", os.path.join(self.t, "c")), "hello")


class Damage(Case):
    def flip(self, path):
        with open(path, "r+b") as f:
            f.seek(os.path.getsize(path) // 2)
            c = f.read(1)
            f.seek(-1, 1)
            f.write(bytes([c[0] ^ 1]))

    def test_every_damaged_file_is_found_and_stops_restore(self):
        sid, _ = self.make()
        d = os.path.join(self.dest, "sets", sid)
        for n in ("state.tar.gz.gpg", "private.tar.gz.gpg", "manifest.json", "assets.json"):
            keep = open(os.path.join(d, n), "rb").read()
            self.flip(os.path.join(d, n))
            with self.assertRaises(b.Stop, msg=n):
                self.quiet(b.verify, self.dest, sid, self.crypto)
            with self.assertRaises(b.Stop, msg=n):
                self.restore(apply=True)
            open(os.path.join(d, n), "wb").write(keep)
        a = next(os.path.join(x, f[0]) for x, _, f in os.walk(os.path.join(self.dest, "assets")) if f)
        self.flip(a)
        with self.assertRaisesRegex(b.Stop, "asset damaged"):
            self.quiet(b.verify, self.dest, sid, self.crypto)
        self.assertEqual(os.listdir(self.target), [])

    def test_interrupted_set_is_refused(self):
        sid, _ = self.make()
        os.unlink(os.path.join(self.dest, "sets", sid, "SHA256SUMS"))
        with self.assertRaisesRegex(b.Stop, "interrupted"):
            self.restore(sid)

    def test_wrong_passphrase(self):
        self.make()
        with self.assertRaisesRegex(b.Stop, "wrong passphrase"):
            self.restore(crypto=b.Crypto("not the right one"))

    def test_future_format(self):
        sid, _ = self.make()
        d = os.path.join(self.dest, "sets", sid)
        m = json.load(open(os.path.join(d, "manifest.json")))
        m["format"] = 2
        json.dump(m, open(os.path.join(d, "manifest.json"), "w"))
        s = os.path.join(d, "SHA256SUMS")
        names = [line.split()[1] for line in open(s)]
        open(s, "w").write("".join(f"{b.sha_file(os.path.join(d, n))}  {n}\n" for n in names))
        with self.assertRaisesRegex(b.Stop, "newer version"):
            self.restore()

    def test_hostile_paths(self):
        for bad in ("/etc/passwd", "../x", "a/../../x", "a//b", "", "a\\b"):
            with self.assertRaises(b.Stop):
                b.safe_rel(bad)
        self.make()
        os.makedirs(os.path.join(self.target, "var/www"))
        os.symlink(self.t, os.path.join(self.target, "var/www/html"))
        with self.assertRaisesRegex(b.Stop, "symbolic link"):
            self.restore(apply=True)


class Restore(Case):
    def test_preview_then_apply_then_undo(self):
        self.make()
        plan = self.restore(assets=["maps", "documents"])
        self.assertEqual(os.listdir(self.target), [])
        self.assertEqual(set(plan.values()), {"new"})
        self.restore(assets=["maps", "documents"], apply=True)
        for rel, text in FILES.items():
            p = os.path.join(self.target, rel)
            if rel == b.BATTERY:
                self.assertEqual(self.read(rel), text.replace("enabled", "dry-run"))
            elif rel in plan:
                self.assertEqual(self.read(rel), text)
                self.assertAlmostEqual(os.stat(p).st_mtime, OLD, delta=1)
                want = 0o644 if rel.startswith((b.MAPS, b.DOCS)) else stat.S_IMODE(os.stat(os.path.join(self.root, rel)).st_mode)
                self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), want, rel)
            else:
                self.assertFalse(os.path.exists(p), rel)
        self.assertFalse([p for p in plan if ".ssh" in p or p.endswith(("php.ini", "default", ".lock"))])
        self.assertIn("BATTERY PROTECTION", self.out.getvalue())
        self.assertEqual(set(self.restore(assets=["maps", "documents"]).values()), {"same"})
        j = os.listdir(os.path.join(self.target, b.JOURNALS))[0]
        self.assertEqual(self.quiet(b.undo, self.target, j), 0)
        left = [os.path.join(d, f) for d, _, fs in os.walk(self.target) for f in fs if b.JOURNALS not in d]
        self.assertEqual(left, [])

    def test_newer_data_is_protected_and_kept(self):
        self.make()
        chat = b.WEB + "data/chat.json"
        self.put(self.target, chat, "[1]", time.time())
        with self.assertRaisesRegex(b.Stop, "Nothing was changed"):
            self.restore(apply=True)
        self.assertEqual(self.read(chat), "[1]")
        self.assertFalse(os.path.exists(os.path.join(self.target, "var")) and os.path.exists(os.path.join(self.target, b.JOURNALS)))
        self.restore(apply=True, replace_newer=["community"])
        self.assertEqual(self.read(chat), FILES[chat])
        j = os.listdir(os.path.join(self.target, b.JOURNALS))[0]
        self.assertEqual(self.read(f"{b.JOURNALS}/{j}/replaced/{chat}"), "[1]")
        self.quiet(b.undo, self.target, j)
        self.assertEqual(self.read(chat), "[1]")

    def test_undo_leaves_later_changes(self):
        self.make()
        self.restore(apply=True, groups=["community"])
        self.put(self.target, b.WEB + "data/chat.json", "later")
        j = os.listdir(os.path.join(self.target, b.JOURNALS))[0]
        self.assertEqual(self.quiet(b.undo, self.target, j), 1)
        self.assertEqual(self.read(b.WEB + "data/chat.json"), "later")

    def test_progression(self):
        self.make()
        new = {"schema_version": 1, "device": {"name": "Fresh", "born_at": 9000}, "xp": {"total": 3, "level": 1}}
        self.put(self.target, b.PROGRESSION, json.dumps(new), time.time())
        self.restore(apply=True, groups=["progression"])      # a just-started device gives way
        self.assertIn("Dummy", self.read(b.PROGRESSION))
        more = dict(json.loads(FILES[b.PROGRESSION]), xp={"total": 900, "level": 8})
        self.put(self.target, b.PROGRESSION, json.dumps(more), time.time())
        with self.assertRaisesRegex(b.Stop, "newer"):
            self.restore(apply=True, groups=["progression"])
        self.assertIn("MORE XP", self.out.getvalue())
        self.assertIn("900", self.read(b.PROGRESSION))

    def test_failed_write_is_taken_back(self):
        self.make()
        self.put(self.target, b.WEB + "data/chat.json", "[0]", OLD - 100)
        real, calls = b.os.replace, []

        def failing(x, y):
            if y.startswith(os.path.join(self.target, "var/www")):
                calls.append(y)
                if len(calls) == 4:
                    raise OSError("dummy failure")
            return real(x, y)
        b.os.replace = failing
        try:
            with self.assertRaises(OSError):
                self.restore(apply=True)
        finally:
            b.os.replace = real
        files = [os.path.relpath(os.path.join(d, f), self.target) for d, _, fs in os.walk(self.target) for f in fs if b.JOURNALS not in d]
        self.assertEqual(files, [b.WEB + "data/chat.json"])
        self.assertEqual(self.read(files[0]), "[0]")

    def test_running_system_is_guarded(self):
        """Only refusals: no call here can reach a write."""
        self.make()
        uid = b.os.geteuid
        with self.assertRaisesRegex(b.Stop, "--live"):
            self.quiet(b.restore, self.dest, "latest", "/", crypto=self.crypto, apply=True)
        with self.assertRaisesRegex(b.Stop, "sudo"):
            self.quiet(b.restore, self.dest, "latest", "/", crypto=self.crypto, apply=True, live=True) if uid() else self.fail("sudo")
        b.os.geteuid = lambda: 0
        try:
            with self.assertRaisesRegex(b.Stop, "systemctl stop .*piratebox-oled"):
                self.quiet(b.restore, self.dest, "latest", "/", crypto=self.crypto, apply=True, live=True, running=lambda s: True)
        finally:
            b.os.geteuid = uid

    def test_battery_mode_can_be_kept(self):
        self.make()
        self.restore(apply=True, groups=["hardware-setup"], keep_battery_mode=True)
        self.assertEqual(self.read(b.BATTERY), FILES[b.BATTERY])

    def test_reference_is_only_extracted(self):
        sid, _ = self.make()
        with self.assertRaisesRegex(b.Stop, "reading only"):
            self.restore(groups=["system-config"])
        to = os.path.join(self.t, "look")
        self.quiet(b.extract, self.dest, sid, to, self.crypto)
        self.assertEqual(self.read("system-config/etc/php/8.4/fpm/php.ini", to), "x=1")
        self.assertEqual(self.read("ssh-identity/operator-home/.ssh/id_dummy", to), "DUMMY-SSH")
        self.assertEqual(stat.S_IMODE(os.stat(to).st_mode), 0o700)

    def test_without_this_program(self):
        sid, _ = self.make()
        os.mkdir(os.path.join(self.t, "m"))
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        g = subprocess.run(["gpg", "--homedir", home, "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", PW, "--decrypt",
                            os.path.join(self.dest, "sets", sid, "state.tar.gz.gpg")], capture_output=True)
        subprocess.run(["tar", "-xz", "-C", os.path.join(self.t, "m")], input=g.stdout, check=True)
        self.assertEqual(self.read("progression/" + b.PROGRESSION, os.path.join(self.t, "m")), FILES[b.PROGRESSION])


class Upkeep(Case):
    def test_prune(self):
        self.make()
        os.unlink(os.path.join(self.root, b.MAPS + "files/a.jpg"))
        self.make()
        last, _ = self.make()
        self.quiet(b.prune, self.dest, 1)
        self.assertEqual(len(b.sets(self.dest)), 3)
        go, orphans = self.quiet(b.prune, self.dest, 1, True)
        self.assertEqual((b.sets(self.dest), len(orphans)), ([last], 1))
        self.quiet(b.verify, self.dest, last, self.crypto)

    def conf(self, text):
        return self.put(self.t, "dest.conf", text)

    def test_destinations(self):
        pf = self.put(self.t, "pass", PW + "\n")
        os.chmod(pf, 0o600)
        opts = lambda: {"root": self.root, "home": self.root + "/home/op", "repo": REPO}
        c = self.conf(f"[usb]\ntype=folder\npath={self.dest}\npassphrase_file={pf}\n"
                      f"[nas]\ntype=ssh\nhost=me@nas\npath={self.target}\npassphrase_file={pf}\nassets=maps\n"
                      "[bad]\ntype=folder\npath=/x\npassword=y\n[evil]\ntype=ssh\nhost=-oProxyCommand=x\npath=/x\n")
        self.quiet(b.export, "usb", c, opts())
        for n in ("bad", "evil", "none"):
            with self.assertRaises(b.Stop):
                b.load_destination(c, n)
        rsh = self.put(self.t, "rsh", '#!/bin/sh\nshift 3\nexec sh -c "$*"\n')      # "ssh" to this same computer
        os.chmod(rsh, 0o700)
        with self.assertRaisesRegex(b.Stop, "no prepared backup folder"):
            self.quiet(b.export, "nas", c, opts(), rsh=rsh)
        b.init(self.target)
        for _ in range(2):
            sid, _ = self.quiet(b.export, "nas", c, opts(), rsh=rsh)
            self.quiet(b.verify, self.target, sid, self.crypto)
        self.assertFalse([f for d, _, fs in os.walk(self.target) for f in fs if os.path.islink(os.path.join(d, f))])
        os.chmod(pf, 0o644)
        with self.assertRaisesRegex(b.Stop, "chmod 600"):
            b.read_secret(pf)

    def test_public_key(self):
        """The box can make backups it cannot open itself."""
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        self.addCleanup(subprocess.run, ["gpgconf", "--homedir", home, "--kill", "all"])
        g = ["gpg", "--homedir", home, "--batch", "--quiet"]
        subprocess.run(g + ["--pinentry-mode", "loopback", "--passphrase", "", "--quick-generate-key", "dummy", "default", "default", "never"],
                       check=True, capture_output=True)
        key = os.path.join(self.t, "key.asc")
        subprocess.run(g + ["--armor", "--output", key, "--export"], check=True)
        sid, m = self.make(crypto=b.Crypto(None, key))
        with self.assertRaisesRegex(b.Stop, "encrypted"):
            self.restore(crypto=b.Crypto(None, key))
        self.restore(crypto=b.Crypto(None, None, home), apply=True, groups=["community"])
        self.assertIn("SECRET-CHAT", self.read(b.WEB + "data/chat.json"))


if __name__ == "__main__":
    unittest.main(verbosity=1)

#!/usr/bin/env python3
"""Phase 2's persistent data survives both backup systems (docs/COMMUNITY-BOARDS.md
section 10, docs/EMERGENCY-MODE.md section 2), tested on scratch copies only:

- the recurring data backup (tools/backup_piratebox_data.sh) and its manual
  restore (tools/restore_piratebox_data.sh): ID counters, hidden posts, hidden
  uploads with their dates; working state left out; counters never go down
  when an older backup is restored; no half-written file during a restore;
- disaster recovery (recovery/backup.py): the same plus the saved Emergency
  Mode choice and the mode services, back on an empty card; nothing new left
  unsaved; requests in flight and flood state deliberately not saved.

Run: python3 tools/test_data_backup_restore.py"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import test_recovery_backup as rt          # noqa: E402  (its scratch-root harness)

b = rt.b
WEB = "var/www/html/"
OLD = 1700000000                             # a fixed "upload time" to check dates survive

CHAT = [{"id": 55, "name": "A", "message": "I <3 boats", "timestamp": OLD},
        {"id": 56, "name": "B", "message": "taken down", "timestamp": OLD + 1, "hidden": OLD + 9, "nonce": "n1"},
        {"id": 57, "name": "C", "message": "hi", "timestamp": OLD + 2}]
LOGBOOK = [{"id": 9, "name": "D", "message": "visited", "timestamp": OLD}]
FOUND = [{"code": "ABCD-1234", "message": "found a phone", "contact": "", "submitted_at": "2026-07-05 08:00",
          "submitted_at_unix": OLD, "status": "new", "hidden": OLD + 5}]
PERSISTENT = {"chat.json": json.dumps(CHAT), "messages.json": json.dumps(LOGBOOK), "bulletin.json": "[]",
              "recovery-messages.json": json.dumps(FOUND),
              "chat.json.meta.json": '{"next_id":58}', "messages.json.meta.json": '{"next_id":10}',
              "bulletin.json.meta.json": '{"next_id":4}', "recovery-messages.json.meta.json": '{"next_id":2}',
              "device-id.json": '{"id":"x"}', "mode-transitions.log": "1700000000 emergency\n1700000500 normal\n"}
WORKING = {"flood.json": '{"day":"x","salt":"s","hits":{}}', "flood.json.lock": "", "chat.json.lock": "",
           "mode-request/0123456789abcdef": "emergency 1700000000 0123456789abcdef\n"}


def build_site(site):
    for name, text in {**PERSISTENT, **WORKING}.items():
        p = site / "data" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    up = site / "public/uploads"
    (up / ".hidden").mkdir(parents=True)
    for rel, text in {"shared.txt": "visible file", ".hidden/hidden.pdf": "hidden file", ".incoming-abc": "half an upload"}.items():
        (up / rel).write_text(text)
        os.utime(up / rel, (OLD, OLD))


class DataScripts(unittest.TestCase):
    def setUp(self):
        base = Path.home() / ".cache/piratebox-tests"
        base.mkdir(parents=True, exist_ok=True)
        self.t = Path(tempfile.mkdtemp(prefix="pb-databak-", dir=base))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.site, self.backups, self.lib = self.t / "site", self.t / "backups", self.t / "lib"
        build_site(self.site)
        (self.lib / "piratebox-oled").mkdir(parents=True)
        (self.lib / "piratebox-oled/progression.json").write_text('{"xp":1}')
        shims = self.t / "shims"                    # no www-data here: ownership is the live box's business
        shims.mkdir()
        (shims / "chown").write_text("#!/bin/sh\nexit 0\n")
        (shims / "install").write_text('#!/bin/bash\nargs=()\nwhile [ $# -gt 0 ]; do case "$1" in -o|-g) shift 2;; *) args+=("$1"); shift;; esac; done\nexec /usr/bin/install "${args[@]}"\n')
        for s in shims.iterdir():
            s.chmod(0o755)
        self.env = dict(os.environ, PIRATEBOX_DATA_TEST_SITE_ROOT=str(self.site), PIRATEBOX_DATA_TEST_BACKUP_DIR=str(self.backups),
                        PIRATEBOX_DATA_TEST_LIB=str(self.lib), PATH=f"{shims}:{os.environ['PATH']}", TMPDIR=str(self.t))

    def run_tool(self, *args):
        r = subprocess.run(["bash", *map(str, args)], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def backup(self):
        self.run_tool(ROOT / "tools/backup_piratebox_data.sh")
        archives = sorted(self.backups.glob("piratebox-data-*.tar.gz"))
        self.assertEqual(len(archives), 1)
        return archives[0]

    def restore(self, archive):
        return self.run_tool(ROOT / "tools/restore_piratebox_data.sh", archive, "--yes")

    def test_backup_holds_new_data_and_no_working_state(self):
        with tarfile.open(self.backup()) as tar:
            names = set(tar.getnames())
            for n in PERSISTENT:
                self.assertIn("data/" + n, names)
            self.assertIn("uploads/shared.txt", names)
            self.assertIn("uploads/.hidden/hidden.pdf", names)
            self.assertEqual(tar.getmember("uploads/.hidden/hidden.pdf").mtime, OLD)
            for n in ("data/flood.json", "data/flood.json.lock", "data/chat.json.lock", "uploads/.incoming-abc"):
                self.assertNotIn(n, names)
            self.assertFalse([n for n in names if "mode-request" in n])
            chat = json.load(tar.extractfile("data/chat.json"))
            self.assertEqual(chat[1]["hidden"], OLD + 9)      # hidden posts stay hidden after a restore

    def test_restore_onto_an_empty_site(self):
        archive = self.backup()
        shutil.rmtree(self.site)
        (self.site / "data").mkdir(parents=True)
        (self.site / "public/uploads").mkdir(parents=True)
        self.restore(archive)
        for n, text in PERSISTENT.items():
            self.assertEqual((self.site / "data" / n).read_text(), text, n)
        hidden = self.site / "public/uploads/.hidden/hidden.pdf"
        self.assertEqual(hidden.read_text(), "hidden file")
        self.assertEqual(int(hidden.stat().st_mtime), OLD)
        self.assertEqual(int((self.site / "public/uploads/shared.txt").stat().st_mtime), OLD)
        self.assertFalse(list(self.site.rglob("*.restoring")))
        self.assertFalse((self.site / "data/flood.json").exists())

    def test_older_backup_never_lowers_a_counter(self):
        archive = self.backup()                                  # chat counter 58 in the backup
        (self.site / "data/chat.json.meta.json").write_text('{"next_id":90}')     # live moved on
        (self.site / "data/messages.json.meta.json").write_text('{"next_id":3}')  # live somehow lower
        (self.site / "data/bulletin.json.meta.json").unlink()                     # live lost it
        out = self.restore(archive)
        self.assertEqual(json.loads((self.site / "data/chat.json.meta.json").read_text())["next_id"], 90)
        self.assertIn("kept the live ID counter for chat.json (90, backup had 58)", out)
        self.assertEqual(json.loads((self.site / "data/messages.json.meta.json").read_text())["next_id"], 10)
        self.assertEqual(json.loads((self.site / "data/bulletin.json.meta.json").read_text())["next_id"], 4)
        self.assertEqual(json.loads((self.site / "data/chat.json").read_text()), CHAT)   # the posts themselves do come back
        # the next post continues above everything ever handed out
        code = ("require '%s/var/www/html/includes/board.php'; $r = piratebox_board_post('chat', ['name' => 'E', 'message' => 'after restore'],"
                " ['client' => 'x']); echo $r['item']['id'];" % ROOT)
        r = subprocess.run(["php", "-r", code], env=dict(os.environ, PIRATEBOX_TEST_DATA_DIR=str(self.site / "data")), capture_output=True, text=True)
        self.assertEqual(r.stdout, "90", r.stderr)

    def test_backup_from_before_counters_leaves_live_counters_alone(self):
        archive = self.backup()
        old = self.t / "old.tar.gz"                     # rebuild it without the *.meta.json files
        with tarfile.open(archive) as src, tarfile.open(old, "w:gz") as dst:
            for m in src.getmembers():
                if not m.name.endswith(".meta.json"):
                    dst.addfile(m, src.extractfile(m) if m.isfile() else None)
        (self.site / "data/chat.json.meta.json").write_text('{"next_id":120}')
        self.restore(old)
        self.assertEqual(json.loads((self.site / "data/chat.json.meta.json").read_text())["next_id"], 120)

    def test_junk_counter_in_a_backup_is_handled(self):
        archive = self.backup()
        with tarfile.open(archive) as src, tarfile.open(self.t / "junk.tar.gz", "w:gz") as dst:
            for m in src.getmembers():
                data = src.extractfile(m) if m.isfile() else None
                if m.name == "data/chat.json.meta.json":
                    import io
                    raw = b'{"next_id":"not a number"}'
                    m.size = len(raw)
                    data = io.BytesIO(raw)
                dst.addfile(m, data)
        self.restore(self.t / "junk.tar.gz")           # live 58 kept: board.php also takes max(counter, ids + 1)
        self.assertEqual(json.loads((self.site / "data/chat.json.meta.json").read_text())["next_id"], 58)


class DisasterRecovery(rt.Case):
    """recovery/backup.py on the harness's scratch root plus Phase 2's files."""
    def setUp(self):
        super().setUp()
        for name, text in {**PERSISTENT, **WORKING}.items():
            self.put(self.root, WEB + "data/" + name, text)
        self.put(self.root, WEB + "public/uploads/.hidden/hidden.pdf", "hidden file")
        self.put(self.root, WEB + "public/uploads/shared.txt", "visible file")
        self.put(self.root, "var/lib/piratebox-mode/state", "mode=emergency\nsource=admin\nat=1700000000\n")
        for unit in ("piratebox-mode-restore.service", "piratebox-mode-request.path", "piratebox-mode-request.service"):
            self.put(self.root, "etc/systemd/system/" + unit, (ROOT / "etc/systemd/system" / unit).read_text())

    def test_everything_new_is_saved_and_comes_back(self):
        sid, m = self.make()
        self.assertTrue(m["complete"], m)
        plan = self.restore(apply=True)
        want = [WEB + "data/" + n for n in PERSISTENT] + [WEB + "public/uploads/.hidden/hidden.pdf", WEB + "public/uploads/shared.txt",
                                                          "var/lib/piratebox-mode/state"]
        for rel in want:
            self.assertIn(rel, plan)
            self.assertEqual(self.read(rel), self.read(rel, self.root), rel)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.target, "var/lib/piratebox-mode/state")).st_mode),
                         stat.S_IMODE(os.stat(os.path.join(self.root, "var/lib/piratebox-mode/state")).st_mode))
        for rel in WORKING:
            self.assertFalse(os.path.exists(os.path.join(self.target, WEB + "data/" + rel)), rel)

    def test_groups(self):
        groups = {g.name: {rel for rel, _ in b.find(self.root, os.path.join(self.root, "home/op"), g.paths, [])} for g in b.GROUPS}
        self.assertIn(WEB + "data/chat.json.meta.json", groups["community"])
        self.assertIn(WEB + "public/uploads/.hidden/hidden.pdf", groups["community"])
        self.assertIn("var/lib/piratebox-mode/state", groups["settings"])
        self.assertIn("etc/systemd/system/piratebox-mode-request.path", groups["system-config"] if "system-config" in groups
                      else set().union(*groups.values()))

    def test_nothing_new_left_unsaved(self):
        missing = b.uncovered(self.root, os.path.join(self.root, "home/op"), str(ROOT))
        self.assertEqual([p for p in missing if "mode" in p or "meta" in p or "flood" in p or "uploads" in p], [])

    def test_installer_and_layout_know_the_new_pieces(self):
        import importlib
        layout = importlib.import_module("recovery.layout") if (ROOT / "recovery/__init__.py").exists() else None
        text = (ROOT / "recovery/layout.py").read_text()
        for name in ("piratebox-mode-restore.service", "piratebox-mode-request.path", "piratebox-mode-request.service"):
            self.assertIn(name, text)
        self.assertIn('"var/www/html/data/mode-request", 0o700, "www-data"', (ROOT / "recovery/install.py").read_text())
        del layout


if __name__ == "__main__":
    unittest.main()

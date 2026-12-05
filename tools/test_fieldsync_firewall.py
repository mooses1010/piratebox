#!/usr/bin/env python3
"""Verdict logic of piratebox_fieldsync_firewall.sh with a fake nft/logger
on PATH (nothing touches the real firewall)."""
import os
import stat
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "piratebox_fieldsync_firewall.sh")
FAKE_NFT = """#!/bin/sh
# fake nft: 'list chain' prints the current verdict; '-f -' records the new one
if [ "$1" = "list" ]; then printf 'table inet filter {\\n chain eth0_mgmt {\\n  %s\\n }\\n}\\n' "$(cat "$STATE")"; exit 0; fi
if [ "$1" = "-f" ]; then cat > "$STATE.cmd"; awk '/add rule/ {print $NF}' "$STATE.cmd" > "$STATE"; exit 0; fi
exit 1
"""


class Verdicts(unittest.TestCase):
    def run_with(self, word, current="accept", write=True):
        d = tempfile.mkdtemp()
        for name, body in (("nft", FAKE_NFT), ("logger", "#!/bin/sh\nexit 0\n")):
            p = os.path.join(d, name)
            with open(p, "w") as fh:
                fh.write(body)
            os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        state = os.path.join(d, "verdict")
        with open(state, "w") as fh:
            fh.write(current)
        trust = os.path.join(d, "trust")
        if write:
            with open(trust, "w") as fh:
                fh.write(word + "\n")
        env = dict(os.environ, PATH=d + ":" + os.environ["PATH"], STATE=state, PIRATEBOX_TRUST_FILE=trust)
        r = subprocess.run(["bash", SCRIPT], env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return open(state).read().strip()

    def test_trusted_opens(self):
        self.assertEqual(self.run_with("trusted", "drop"), "accept")

    def test_untrusted_closes(self):
        self.assertEqual(self.run_with("untrusted", "accept"), "drop")

    def test_nolink_closes(self):
        self.assertEqual(self.run_with("nolink", "accept"), "drop")

    def test_stopped_fieldsync_reopens(self):
        # 2026-12-04 lockout fix: a dead FieldSync must not keep eth0 closed.
        self.assertEqual(self.run_with("stopped", "drop"), "accept")

    def test_missing_trust_file_reopens(self):
        self.assertEqual(self.run_with("", "drop", write=False), "accept")

    def test_garbage_changes_nothing(self):
        self.assertEqual(self.run_with("maybe", "drop"), "drop")
        self.assertEqual(self.run_with("maybe", "accept"), "accept")


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Upload limits agree (docs/COMMUNITY-BOARDS.md "Upload limits"): the site's
one number (PIRATEBOX_UPLOAD_MAX_BYTES) <= PHP upload_max_filesize <
post_max_size < nginx client_max_body_size, in the project's own php.ini and
nginx sites, and every page uses the constant rather than its own number.
Run: python3 tools/test_upload_limits.py"""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "var/www/html"


def size(v):
    m = re.fullmatch(r"(\d+)([KMG]?)", v.strip(), re.I)
    return int(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}[m.group(2).upper()]


class Limits(unittest.TestCase):
    def ini(self, key):
        text = (ROOT / "etc/php/8.4/fpm/php.ini").read_text()
        return size(re.search(rf"^{key}\s*=\s*(\S+)", text, re.M).group(1))

    def test_order(self):
        site = int(subprocess.run(["php", "-r", f"require '{WEB}/includes/config.php'; echo PIRATEBOX_UPLOAD_MAX_BYTES;"], capture_output=True, text=True).stdout)
        per_file, post = self.ini("upload_max_filesize"), self.ini("post_max_size")
        self.assertLessEqual(site, per_file)
        self.assertLess(per_file, post)
        for f in ("default", "piratebox-admin-tls"):
            nginx = size(re.search(r"client_max_body_size\s+(\S+);", (ROOT / "etc/nginx/sites-available" / f).read_text()).group(1))
            self.assertLess(post, nginx, f)

    def test_pages_use_the_constant(self):
        for f in ("public/index.php", "public/upload.php"):
            src = (WEB / f).read_text()
            self.assertIn("PIRATEBOX_UPLOAD_MAX_BYTES", src, f)
            self.assertIsNone(re.search(r"ini_set\('(upload_max_filesize|post_max_size)'", src), f)
            self.assertIsNone(re.search(r"\b1[23]0 \* 1024 \* 1024", src), f)

    def test_live_php_matches_project_file(self):
        live = Path("/etc/php/8.4/fpm/php.ini")
        if not live.exists():
            self.skipTest("no live php.ini")
        for key in ("upload_max_filesize", "post_max_size"):
            m = re.search(rf"^{key}\s*=\s*(\S+)", live.read_text(), re.M)
            self.assertEqual(size(m.group(1)), self.ini(key), key)


if __name__ == "__main__":
    unittest.main()

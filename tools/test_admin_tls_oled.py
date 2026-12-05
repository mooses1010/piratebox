"""Tests for piratebox_admin_tls_oled.py and its OLED page. Run: python3 tools/test_admin_tls_oled.py"""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import piratebox_admin_tls_oled as o

FP = "3C:4C:F8:EE:06:EE:17:76:71:71:21:7C:69:8C:34:AF:2C:80:86:A0:26:ED:B1:01:EA:F5:BB:0E:2A:25:5B:34"


class T(unittest.TestCase):
    def test_enrollment_period_only(self):
        self.assertIsNotNone(o.view_from({"installed": True, "enforced": False, "ca_sha256": FP}))
        self.assertIsNone(o.view_from({"installed": True, "enforced": True, "ca_sha256": FP}))
        self.assertIsNone(o.view_from({"installed": False}))
        self.assertIsNone(o.view_from(None))
        self.assertIsNone(o.view_from({"installed": True, "ca_sha256": "not-a-fingerprint"}))
        # after a CA replacement the page returns for a while even when enforced
        self.assertIsNotNone(o.view_from({"installed": True, "enforced": True, "oled_until": 2000, "ca_sha256": FP}, now=1000))
        self.assertIsNone(o.view_from({"installed": True, "enforced": True, "oled_until": 2000, "ca_sha256": FP}, now=3000))

    def test_whole_fingerprint_in_four_lines_that_fit(self):
        v = o.view_from({"installed": True, "ca_sha256": FP})
        self.assertEqual(len(v["lines"]), 4)
        self.assertEqual("".join(v["lines"]).replace(" ", ""), FP.replace(":", ""))
        self.assertTrue(all(len(line) <= 21 for line in v["lines"]))
        self.assertEqual(v["lines"][0], "3C4C F8EE 06EE 1776")

    def test_file_read_and_cache(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "info.json")
            self.assertIsNone(o.view(p))
            json.dump({"installed": True, "ca_sha256": FP}, open(p, "w"))
            self.assertIsNotNone(o.view(p))
            open(p, "w").write("{broken")
            os.utime(p, (1, 1))
            self.assertIsNone(o.view(p))

    def test_daemon_renders_page_and_rotation(self):
        import piratebox_oled_daemon as d
        from PIL import Image

        class Dev:
            mode, size = "1", (128, 64)
        font, font_small, font_big = d.load_fonts()
        v = o.view_from({"installed": True, "ca_sha256": FP})
        img = d.build_frame(Dev(), "admin_cert", font, font_small, font_big, {}, False, "normal", extra={"view": v})
        self.assertIsInstance(img, Image.Image)
        self.assertGreater(sum(1 for px in img.getdata() if px), 200)   # something drawn
        self.assertIn("admin_cert", d.page_rotation(None, v))
        self.assertNotIn("admin_cert", d.page_rotation(None, None))
        self.assertEqual(d.page_rotation({"x": 1}), d.PAGE_ORDER + ["fieldsync"])


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Behaviour tests for the community boards, Lost & Found, uploads and
moderation (docs/COMMUNITY-BOARDS.md). The real pages run in PHP's own test
server (several workers, real sessions and cookies) on scratch data folders;
nothing on the live site is read or written.
Run: python3 tools/test_community_boards.py"""
import concurrent.futures
import http.cookiejar
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "var/www/html"
PUBLIC = WEB / "public"


def device_zone():
    link = os.readlink("/etc/localtime") if os.path.islink("/etc/localtime") else ""
    m = re.search(r"zoneinfo/(.+)$", link)
    return ZoneInfo(m.group(1) if m else "UTC")


def local_text(ts):
    d = datetime.fromtimestamp(ts, device_zone())
    return d.strftime("%b ") + str(d.day) + d.strftime(", %Y, ") + str(int(d.strftime("%I"))) + d.strftime(":%M %p")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Client:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)

    def req(self, path, data=None, headers=None, raw=None, ctype=None):
        body = raw if raw is not None else (urllib.parse.urlencode(data).encode() if data is not None else None)
        r = urllib.request.Request(self.base + path, data=body, headers=dict(headers or {}))
        if ctype:
            r.add_header("Content-Type", ctype)
        try:
            with self.op.open(r, timeout=20) as resp:
                return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read().decode("utf-8", "replace")

    def get(self, path, **k):
        return self.req(path, **k)

    def post(self, path, data, **k):
        return self.req(path, data=data, **k)

    def token(self, path):
        _, _, html = self.get(path)
        m = re.search(r'name="csrf_token" value="([^"]+)"', html)
        n = re.search(r'name="nonce" value="([^"]+)"', html)
        return (m.group(1) if m else None), (n.group(1) if n else None), html


class Site(unittest.TestCase):
    """One fresh PHP test server and scratch folders per test."""
    ini = {}
    expect_oversize = False

    def setUp(self):
        # On the SD card, not a small RAM /tmp: the storage guard is real.
        base = Path.home() / ".cache/piratebox-tests"
        base.mkdir(parents=True, exist_ok=True)
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-boards-", dir=base))
        self.data = self.tmp / "data"
        self.up = self.tmp / "uploads"
        for d in (self.data, self.up, self.tmp / "sess"):
            d.mkdir()
        self.seed()
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        env = dict(os.environ, PIRATEBOX_TEST_DATA_DIR=str(self.data), PIRATEBOX_TEST_UPLOADS_DIR=str(self.up),
                   PHP_CLI_SERVER_WORKERS="4", TMPDIR=str(self.tmp), PIRATEBOX_FS_TEST_TRAVEL="0")
        args = ["php", "-d", "session.save_path=" + str(self.tmp / "sess"), "-d", "display_errors=0", "-d", "log_errors=1",
                "-d", "error_log=" + str(self.tmp / "php.log")]
        for k, v in self.ini.items():
            args += ["-d", f"{k}={v}"]
        self.srv = subprocess.Popen(args + ["-S", f"127.0.0.1:{self.port}", "-t", str(PUBLIC)], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                break
            except OSError:
                time.sleep(0.05)
        self.base = f"http://127.0.0.1:{self.port}"
        self.c = Client(self.base)

    def tearDown(self):
        self.srv.terminate()
        self.srv.wait(5)
        log = (self.tmp / "php.log").read_text() if (self.tmp / "php.log").exists() else ""
        shutil.rmtree(self.tmp, ignore_errors=True)
        fatal = [l for l in log.splitlines() if ("Fatal" in l or "Warning" in l or "Deprecated" in l)
                 and not ("POST Content-Length" in l and self.expect_oversize)]
        self.assertEqual(fatal, [], "PHP problems:\n" + "\n".join(fatal[:5]))

    def seed(self):
        pass

    def read(self, name):
        p = self.data / name
        return json.loads(p.read_text()) if p.exists() else None

    def php(self, code):
        env = dict(os.environ, PIRATEBOX_TEST_DATA_DIR=str(self.data), PIRATEBOX_TEST_UPLOADS_DIR=str(self.up))
        out = subprocess.run(["php", "-r", f"require '{WEB}/includes/board.php'; require '{WEB}/includes/uploads_moderation.php'; {code}"],
                             env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stderr, "")
        return out.stdout

    def post_board(self, page, fields, client=None):
        c = client or self.c
        tok, nonce, _ = c.token(page)
        return c.post(page, dict(fields, csrf_token=tok, nonce=nonce))


class Migration(Site):
    """Existing files, exactly in the old format, keep working and keep their order."""
    def seed(self):
        (self.data / "chat.json").write_text(json.dumps([{"id": i, "name": "A", "message": f"c{i}", "timestamp": 1797000000 + i} for i in range(3, 6)]))
        (self.data / "messages.json").write_text(json.dumps([{"id": i, "name": "L", "message": f"l{i}", "timestamp": 1797000000 + i} for i in (9, 8, 2)]))
        (self.data / "bulletin.json").write_text(json.dumps([{"id": 4, "name": "B", "category": "need-help", "message": "water", "timestamp": 1797000000}]))
        (self.data / "recovery-messages.json").write_text(json.dumps([{"code": "H7K2-MQ", "message": "found it", "contact": "", "submitted_at": "2026-07-04 18:30",
                                                                       "submitted_at_unix": 1783189800, "reply": "thanks", "replied_at": "2026-07-05 09:00", "status": "replied"}]))

    def test_pages_show_old_entries_and_new_ids_continue(self):
        self.assertIn("c5", self.c.get("/chat.php")[2])
        self.assertEqual(self.post_board("/chat.php", {"name": "N", "message": "new"})[0], 302)
        chat = self.read("chat.json")
        self.assertEqual([m["id"] for m in chat], [3, 4, 5, 6])                    # oldest first, as before
        self.assertEqual(self.post_board("/messages.php", {"name": "N", "message": "new"})[0], 302)
        self.assertEqual([m["id"] for m in self.read("messages.json")], [10, 9, 8, 2])   # newest first, as before
        self.assertEqual(self.post_board("/bulletin.php", {"name": "N", "message": "x", "category": "offering-help"})[0], 302)
        self.assertEqual(self.read("bulletin.json")[0]["id"], 5)
        self.assertEqual(self.read("messages.json.meta.json"), {"next_id": 11})
        # Old field set untouched; new fields only on new entries.
        self.assertEqual(set(self.read("chat.json")[0]), {"id", "name", "message", "timestamp"})

    def test_old_lost_and_found_entry_shows_its_moment_in_local_time(self):
        tok, nonce, _ = self.c.token("/found/")
        _, _, html = self.c.post("/found/", {"action": "lookup_recovery", "code": "h7k2mq", "csrf_token": tok, "nonce": nonce})
        self.assertIn("found it", html)
        self.assertIn(local_text(1783189800), html)                                # from the Unix time
        replied = int(datetime(2026, 7, 5, 9, 0, tzinfo=ZoneInfo("UTC")).timestamp())
        self.assertIn(local_text(replied), html)                                   # old UTC text, read as UTC
        self.assertNotIn("2026-07-05 09:00", html)

    def test_damaged_file_is_kept_aside_not_overwritten(self):
        (self.data / "messages.json").write_text("{not json")
        self.assertEqual(self.c.get("/messages.php")[0], 200)
        self.assertEqual(self.post_board("/messages.php", {"name": "N", "message": "after"})[0], 302)
        aside = list(self.data.glob("messages.json.corrupt-*"))
        self.assertEqual(len(aside), 1)
        self.assertEqual(aside[0].read_text(), "{not json")
        self.assertEqual(self.read("messages.json")[0]["message"], "after")
        self.assertEqual(self.read("messages.json")[0]["id"], 0)


class TextAndSafety(Site):
    def test_less_than_kept_and_escaped_everywhere(self):
        text = "I <3 you & a<b>c</b> <script>alert(1)</script> 2<5"
        for page in ("/chat.php", "/messages.php", "/bulletin.php"):
            self.assertEqual(self.post_board(page, {"name": "<i>Ann</i>", "message": text})[0], 302)
        for f in ("chat.json", "messages.json", "bulletin.json"):
            item = [m for m in self.read(f)][-1 if f == "chat.json" else 0]
            self.assertEqual(item["message"], text, f)
            self.assertEqual(item["name"], "<i>Ann</i>")
        for page in ("/chat.php", "/messages.php", "/bulletin.php"):
            html = self.c.get(page)[2]
            self.assertIn("I &lt;3 you &amp; a&lt;b&gt;c&lt;/b&gt; &lt;script&gt;alert(1)&lt;/script&gt; 2&lt;5", html)
            self.assertNotIn("<script>alert", html)
            self.assertNotIn("<i>Ann</i>", html)
            st, hd, body = self.c.get(page + "?fetch=1")
            self.assertTrue(hd["Content-Type"].startswith("application/json"))
            self.assertEqual(json.loads(body)[-1 if "chat" in page else 0]["message"], text)
            self.assertNotIn("</script>", body)                                    # JSON escapes "/", served as JSON

    def test_controls_and_direction_overrides_removed_length_capped(self):
        self.post_board("/messages.php", {"name": "x" * 50, "message": "a\u202eb\x00c\x07d" + "y" * 3000})
        m = self.read("messages.json")[0]
        self.assertEqual(len(m["name"]), 32)
        self.assertTrue(m["message"].startswith("abcd"))
        self.assertEqual(len(m["message"]), 2000)

    def test_found_lost_message_with_less_than(self):
        tok, nonce, _ = self.c.token("/found/")
        _, _, html = self.c.post("/found/", {"action": "submit_recovery", "message": "left it <here> by the 2<3 sign", "contact": "", "csrf_token": tok, "nonce": nonce})
        code = re.search(r'help-url">([2-9A-Z]{4}-[2-9A-Z]{2})<', html).group(1)
        self.assertEqual(self.read("recovery-messages.json")[0]["message"], "left it <here> by the 2<3 sign")
        tok, nonce, _ = self.c.token("/found/")
        _, _, html = self.c.post("/found/", {"action": "lookup_recovery", "code": code, "csrf_token": tok, "nonce": nonce})
        self.assertIn("left it &lt;here&gt; by the 2&lt;3 sign", html)


class Ids(Site):
    def test_clear_keeps_counting_up(self):
        for i in range(3):
            self.post_board("/chat.php", {"name": "A", "message": f"m{i}"}, Client(self.base))
        self.assertEqual(self.php("var_export(piratebox_board_clear('chat'));"), "true")
        self.assertEqual(self.read("chat.json"), [])
        st, hd, body = self.c.get("/board-counts.php")
        self.assertEqual(json.loads(body)["chat"], {"last": 2, "ids": []})
        self.post_board("/chat.php", {"name": "A", "message": "after clear"})
        self.assertEqual(self.read("chat.json")[0]["id"], 3)

    def test_counter_survives_lost_meta_and_never_goes_below_stored_ids(self):
        self.post_board("/messages.php", {"name": "A", "message": "one"})
        (self.data / "messages.json.meta.json").unlink()
        self.post_board("/messages.php", {"name": "A", "message": "two"}, Client(self.base))
        self.assertEqual([m["id"] for m in self.read("messages.json")], [1, 0])
        (self.data / "messages.json.meta.json").write_text('{"next_id": 40}')
        self.post_board("/messages.php", {"name": "A", "message": "three"}, Client(self.base))
        self.assertEqual(self.read("messages.json")[0]["id"], 40)

    def test_concurrent_posts_from_many_devices_lose_nothing(self):
        code = ("$i = (int) $argv[1]; $r = piratebox_board_post('chat', ['name' => 'D' . $i, 'message' => 'x' . $i], ['client' => '10.0.0.' . (10 + $i)]);"
                "echo $r['ok'] ? $r['item']['id'] : 'FAIL ' . $r['error'];")
        env = dict(os.environ, PIRATEBOX_TEST_DATA_DIR=str(self.data))

        def one(i):
            return subprocess.run(["php", "-r", f"require '{WEB}/includes/board.php'; {code}", "--", str(i)], env=env,
                                  capture_output=True, text=True, timeout=60).stdout
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            ids = list(ex.map(one, range(40)))
        self.assertEqual(sorted(int(i) for i in ids), list(range(40)))
        chat = self.read("chat.json")
        self.assertEqual(len(chat), 40)
        self.assertEqual(sorted(m["message"] for m in chat), sorted(f"x{i}" for i in range(40)))
        self.assertEqual([m["id"] for m in chat], sorted(m["id"] for m in chat))
        self.assertEqual(list(self.data.glob("*.tmp.*")), [])

    def test_cap_drops_oldest_and_ids_keep_rising(self):
        self.php("for ($i = 0; $i < 105; $i++) piratebox_board_post('chat', ['name' => 'a', 'message' => (string) $i], ['client' => 'c' . $i]);")
        chat = self.read("chat.json")
        self.assertEqual((len(chat), chat[0]["id"], chat[-1]["id"]), (100, 5, 104))


class Badges(Site):
    def test_counts_endpoint_is_small_sessionless_and_cacheable(self):
        self.post_board("/bulletin.php", {"name": "A", "message": "x"})
        st, hd, body = self.c.get("/board-counts.php")
        self.assertEqual(st, 200)
        self.assertNotIn("Set-Cookie", hd)
        d = json.loads(body)
        self.assertEqual(d["bulletin"], {"last": 0, "ids": [0]})
        self.assertEqual(d["chat"], {"last": -1, "ids": []})
        st, _, body = self.c.get("/board-counts.php", headers={"If-None-Match": hd["ETag"]})
        self.assertEqual((st, body), (304, ""))
        self.assertEqual(len(list((self.tmp / "sess").iterdir())), 1)             # only the poster's session

    def test_hidden_entries_left_out(self):
        self.post_board("/chat.php", {"name": "A", "message": "keep"})
        self.post_board("/chat.php", {"name": "A", "message": "hide me"}, Client(self.base))
        self.php("piratebox_board_set_hidden('chat', 1, true);")
        d = json.loads(self.c.get("/board-counts.php")[2])["chat"]
        self.assertEqual(d, {"last": 1, "ids": [0]})
        body = self.c.get("/chat.php?fetch=1")[2]
        self.assertNotIn("hide me", body)
        self.assertNotIn('"hidden"', body)
        self.assertNotIn('"nonce"', body)
        self.assertNotIn("hide me", self.c.get("/chat.php")[2])


class Flood(Site):
    def test_chat_conversation_is_not_limited_but_a_flood_is(self):
        tok, nonce, _ = self.c.token("/chat.php")
        h = {"X-Requested-With": "fetch"}
        codes = []
        for i in range(9):
            st, hd, body = self.c.post("/chat.php", {"name": "A", "message": f"m{i}", "csrf_token": tok, "nonce": f"nonce{i:05d}"}, headers=h)
            codes.append(st)
        self.assertEqual(codes[:8], [200] * 8)
        self.assertEqual(codes[8], 429)
        self.assertEqual(json.loads(body)["error"], "flood")
        self.assertGreater(int(hd["Retry-After"]), 0)
        self.assertEqual(len(self.read("chat.json")), 8)

    def test_logbook_limit_keeps_the_text(self):
        for i in range(3):
            self.assertEqual(self.post_board("/messages.php", {"name": "A", "message": f"e{i}"})[0], 302)
        st, hd, html = self.post_board("/messages.php", {"name": "Zed", "message": "my long careful note"})
        self.assertEqual(st, 429)
        self.assertIn("my long careful note", html)
        self.assertIn('value="Zed"', html)
        self.assertIn("please wait about", html)

    def test_flood_state_holds_no_addresses(self):
        self.post_board("/messages.php", {"name": "A", "message": "x"})
        raw = (self.data / "flood.json").read_text()
        self.assertNotIn("127.0.0.1", raw)
        self.assertRegex(raw, r'"[0-9a-f]{16}":\[\d+\]')

    def test_lost_and_found_one_visitor_cannot_block_another(self):
        a, b = Client(self.base), Client(self.base)
        self.php("piratebox_board_post('found', ['message' => 'x'], ['client' => 'someone-else']);")
        tok, nonce, _ = b.token("/found/")
        st, _, html = b.post("/found/", {"action": "submit_recovery", "message": "mine", "csrf_token": tok, "nonce": nonce})
        self.assertIn("Message received", html)                                    # the old global 30 s cooldown would refuse this

    def test_lookups_are_limited_per_device(self):
        statuses = []
        for i in range(7):
            tok, nonce, _ = self.c.token("/found/")
            statuses.append(self.c.post("/found/", {"action": "lookup_recovery", "code": "AAAA-AA", "csrf_token": tok, "nonce": nonce})[0])
        self.assertEqual(statuses, [200] * 6 + [429])


class ExpiredSession(Site):
    def test_plain_form_keeps_text_and_gets_fresh_token(self):
        _, nonce, _ = self.c.token("/bulletin.php")
        st, _, html = self.c.post("/bulletin.php", {"name": "Ann", "message": "road closed at the bridge", "category": "need-help", "csrf_token": "stale", "nonce": nonce})
        self.assertEqual(st, 403)
        self.assertIn("road closed at the bridge", html)
        self.assertIn("press the button again", html)
        self.assertIn('value="need-help" selected', html)
        tok = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        self.assertIn(f'name="nonce" value="{nonce}"', html)                      # same submission
        st, _, _ = self.c.post("/bulletin.php", {"name": "Ann", "message": "road closed at the bridge", "category": "need-help", "csrf_token": tok, "nonce": nonce})
        self.assertEqual(st, 302)
        self.assertEqual(len(self.read("bulletin.json")), 1)

    def test_no_session_at_all(self):
        fresh = Client(self.base)
        st, _, html = fresh.post("/messages.php", {"name": "A", "message": "typed long ago", "csrf_token": "x", "nonce": "abcdefgh"})
        self.assertEqual(st, 403)
        self.assertIn("typed long ago", html)
        self.assertNotIn("Invalid CSRF token", html)

    def test_chat_json_answer_lets_the_page_retry_once(self):
        _, nonce, _ = self.c.token("/chat.php")
        h = {"X-Requested-With": "fetch"}
        st, _, body = self.c.post("/chat.php", {"name": "A", "message": "hi", "csrf_token": "old", "nonce": nonce}, headers=h)
        d = json.loads(body)
        self.assertEqual((st, d["error"]), (403, "expired"))
        st, _, body = self.c.post("/chat.php", {"name": "A", "message": "hi", "csrf_token": d["csrf_token"], "nonce": nonce}, headers=h)
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["item"]["message"], "hi")
        self.assertEqual(len(self.read("chat.json")), 1)

    def test_lost_and_found_keeps_message_and_contact(self):
        _, nonce, _ = self.c.token("/found/")
        st, _, html = self.c.post("/found/", {"action": "submit_recovery", "message": "under the bench", "contact": "radio ch 3", "csrf_token": "old", "nonce": nonce})
        self.assertEqual(st, 403)
        self.assertIn("under the bench</textarea>", html)
        self.assertIn('value="radio ch 3"', html)

    def test_admin_moderation_reports_instead_of_dying(self):
        st, _, html = self.c.post("/admin/community.php", {"board": "chat", "do": "hide", "ref": "0", "csrf_token": "old"})
        self.assertEqual(st, 303)
        _, _, html = self.c.get("/admin/community.php?board=chat")
        self.assertIn("Nothing was changed", html)


class Duplicates(Site):
    def test_same_form_twice_makes_one_entry(self):
        for page, f in (("/messages.php", "messages.json"), ("/bulletin.php", "bulletin.json"), ("/chat.php", "chat.json")):
            tok, nonce, _ = self.c.token(page)
            for _ in range(3):
                self.assertEqual(self.c.post(page, {"name": "A", "message": "only once", "csrf_token": tok, "nonce": nonce})[0], 302)
            self.assertEqual(len(self.read(f)), 1, page)

    def test_two_copies_at_the_same_moment(self):
        tok, nonce, _ = self.c.token("/messages.php")
        with concurrent.futures.ThreadPoolExecutor(4) as ex:
            list(ex.map(lambda _: self.c.post("/messages.php", {"name": "A", "message": "racing", "csrf_token": tok, "nonce": nonce}), range(4)))
        self.assertEqual(len(self.read("messages.json")), 1)

    def test_lost_and_found_reload_shows_the_same_code(self):
        tok, nonce, _ = self.c.token("/found/")
        form = {"action": "submit_recovery", "message": "by the gate", "csrf_token": tok, "nonce": nonce}
        codes = [re.search(r'help-url">([2-9A-Z]{4}-[2-9A-Z]{2})<', self.c.post("/found/", form)[2]).group(1) for _ in range(2)]
        self.assertEqual(codes[0], codes[1])
        self.assertEqual(len(self.read("recovery-messages.json")), 1)

    def test_same_nonce_different_text_after_success_is_not_merged_by_accident(self):
        # Each successful page load gets a new nonce; the server only merges an identical token.
        t1, n1, _ = self.c.token("/messages.php")
        self.c.post("/messages.php", {"name": "A", "message": "first", "csrf_token": t1, "nonce": n1})
        t2, n2, _ = self.c.token("/messages.php")
        self.assertNotEqual(n1, n2)


class Moderation(Site):
    def admin(self, data):
        tok = re.search(r'name="csrf_token" value="([^"]+)"', self.c.get("/admin/community.php?board=" + data["board"])[2]).group(1)
        st, hd, _ = self.c.post("/admin/community.php", dict(data, csrf_token=tok))
        self.assertEqual(st, 303)
        return self.c.get("/admin/community.php?board=" + data["board"])[2]

    def test_hide_undo_restore_delete(self):
        self.post_board("/messages.php", {"name": "A", "message": "rude words"})
        html = self.admin({"board": "logbook", "do": "hide", "ref": "0"})
        self.assertIn("Hidden: entry #0", html)
        self.assertIn(">Undo<", html)
        self.assertNotIn("rude words", self.c.get("/messages.php")[2])
        self.assertIn("rude words", html)                                          # the operator still sees it
        html = self.admin({"board": "logbook", "do": "restore", "ref": "0"})
        self.assertIn("rude words", self.c.get("/messages.php")[2])
        html = self.admin({"board": "logbook", "do": "delete", "ref": "0", "confirm": "1"})
        self.assertIn("only hidden entries can be", html)                          # visible: refused
        self.assertEqual(len(self.read("messages.json")), 1)
        self.admin({"board": "logbook", "do": "hide", "ref": "0"})
        html = self.admin({"board": "logbook", "do": "delete", "ref": "0", "confirm": "1"})
        self.assertIn("Deleted for good", html)
        self.assertEqual(self.read("messages.json"), [])
        self.post_board("/messages.php", {"name": "A", "message": "next"}, Client(self.base))
        self.assertEqual(self.read("messages.json")[0]["id"], 1)

    def test_delete_needs_confirmation(self):
        self.post_board("/chat.php", {"name": "A", "message": "x"})
        self.admin({"board": "chat", "do": "hide", "ref": "0"})
        self.admin({"board": "chat", "do": "delete", "ref": "0"})
        self.assertEqual(len(self.read("chat.json")), 1)

    def test_lost_and_found_hidden_code_is_unknown(self):
        self.php("piratebox_board_post('found', ['code' => 'ABCD-EF', 'message' => 'spam'], ['client' => 'x']);")
        self.admin({"board": "found", "do": "hide", "ref": "ABCD-EF"})
        tok, nonce, _ = self.c.token("/found/")
        _, _, html = self.c.post("/found/", {"action": "lookup_recovery", "code": "ABCD-EF", "csrf_token": tok, "nonce": nonce})
        self.assertIn("Code not found", html)

    def test_files_hide_restore_delete_keep_name_and_time(self):
        f = self.up / "photo.jpg"
        f.write_bytes(b"\xff\xd8 picture")
        os.utime(f, (1790000000, 1790000000))
        self.assertIn("photo.jpg", self.c.get("/")[2])
        html = self.admin({"board": "files", "do": "hide", "ref": "photo.jpg"})
        self.assertIn("Hidden: photo.jpg", html)
        self.assertFalse(f.exists())
        self.assertTrue((self.up / ".hidden/photo.jpg").exists())
        self.assertNotIn("photo.jpg", self.c.get("/")[2])
        (self.up / "photo.jpg").write_bytes(b"someone else's")                    # same name shared meanwhile
        html = self.admin({"board": "files", "do": "restore", "ref": "photo.jpg"})
        self.assertIn("photo_1.jpg", html)
        self.assertEqual((self.up / "photo_1.jpg").read_bytes(), b"\xff\xd8 picture")
        self.assertEqual(int((self.up / "photo_1.jpg").stat().st_mtime), 1790000000)
        self.assertEqual((self.up / "photo.jpg").read_bytes(), b"someone else's")
        html = self.admin({"board": "files", "do": "delete", "ref": "photo.jpg", "confirm": "1"})
        self.assertIn("only hidden files can be", html)
        self.assertTrue((self.up / "photo.jpg").exists())

    def test_file_names_cannot_escape(self):
        outside = self.tmp / "secret.txt"
        outside.write_text("x")
        (self.up / "dummy.txt").write_text("so the page has a form")
        for bad in ("../secret.txt", ".hidden", "..", "/etc/passwd", "a/b"):
            self.admin({"board": "files", "do": "hide", "ref": bad})
        self.assertTrue(outside.exists())
        self.assertEqual(self.php("var_export(piratebox_uploads_delete_hidden('../../secret.txt'));"), "false")


class Uploads(Site):
    ini = {"post_max_size": "1M", "upload_max_filesize": "1M"}

    def multipart(self, fields, filename, content):
        b = "----pb" + uuid.uuid4().hex
        parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
        if filename is not None:
            parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + content + b"\r\n")
        return b"".join(parts) + f"--{b}--\r\n".encode(), "multipart/form-data; boundary=" + b

    def upload(self, filename, content, token=None, json_=True):
        if token is None:
            st, _, body = self.c.get("/form-token.php", headers={"X-Requested-With": "fetch"})
            token = json.loads(body)["csrf_token"]
        raw, ct = self.multipart({"csrf_token": token}, filename, content)
        return self.c.req("/upload.php", raw=raw, ctype=ct, headers={"X-Requested-With": "fetch"} if json_ else {})

    def test_success_json_and_notice_on_the_list(self):
        st, _, body = self.upload("my notes.txt", b"hello")
        self.assertEqual((st, json.loads(body)), (200, {"ok": True, "name": "my_notes.txt", "size": 5}))
        html = self.c.get("/")[2]
        self.assertIn("Shared: <strong>my_notes.txt</strong>", html)
        self.assertIn("its name was adjusted", html)
        self.assertNotIn("Shared:", self.c.get("/")[2])                            # once only

    def test_plain_form_success_redirects(self):
        st, hd, _ = self.upload("a.txt", b"x", json_=False)
        self.assertEqual((st, hd["Location"]), (302, "/#files"))

    def test_too_big_for_php_is_explained_not_silently_dropped(self):
        self.expect_oversize = True                                                # PHP's own startup warning
        st, _, body = self.upload("big.bin", b"x" * (2 * 1024 * 1024))
        self.assertEqual(st, 413)
        self.assertIn("too big", json.loads(body)["message"])
        st, _, html = self.upload("big.bin", b"x" * (2 * 1024 * 1024), json_=False)
        self.assertEqual(st, 413)
        self.assertIn("The file was not shared", html)
        self.assertIn('class="form-notice form-notice-bad"', html)

    def test_expired_token_and_missing_file(self):
        st, _, body = self.upload("a.txt", b"x", token="stale")
        self.assertEqual((st, json.loads(body)["error"]), (403, "expired"))
        st, _, body = self.upload(None, b"")
        self.assertEqual((st, json.loads(body)["error"]), (400, "no_file"))

    def test_token_endpoint_only_for_the_page_script(self):
        self.assertEqual(self.c.get("/form-token.php")[0], 400)

    def test_dangerous_names_still_neutralised(self):
        st, _, body = self.upload(".htaccess.php", b"<?php echo 1;")
        self.assertEqual(json.loads(body)["name"], "_htaccess.php.txt")


class Times(Site):
    def seed(self):
        winter, summer = 1798761600, 1805018400   # 2027-01-01 00:00 UTC, 2027-03-14 10:00 UTC (just after US DST start)
        (self.data / "messages.json").write_text(json.dumps([{"id": 1, "name": "S", "message": "s", "timestamp": summer},
                                                             {"id": 0, "name": "W", "message": "w", "timestamp": winter}]))
        self.ts = (winter, summer)

    def test_server_renders_device_time_with_dst(self):
        html = self.c.get("/messages.php")[2]
        for ts in self.ts:
            self.assertIn(local_text(ts), html)
        body = json.loads(self.c.get("/messages.php?fetch=1")[2])
        self.assertEqual([m["time"] for m in body], [local_text(self.ts[1]), local_text(self.ts[0])])
        self.assertEqual([m["timestamp"] for m in body], [self.ts[1], self.ts[0]])  # stored times unchanged


if __name__ == "__main__":
    unittest.main()

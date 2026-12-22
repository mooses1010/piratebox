#!/usr/bin/env python3
"""Runs the real assets/community.js (chat, unread badges, upload) without a
browser, in Duktape - an ES5-only engine, so this also proves the file has no
newer syntax that older phones would reject. A scripted XMLHttpRequest
answers the page's requests. Run: python3 tools/test_community_js.py"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import jsdom_lite  # noqa: E402

SRC = (ROOT / "var/www/html/public/assets/community.js").read_text()

# Test-only additions: a selector engine for "a, b", descendants, tag#id.class[attr="v"],
# a scripted XMLHttpRequest, FormData, location.assign.
SHIM = r'''
function simple(sel) {
    var m, parts = { tag: null, id: null, cls: [], attrs: [] }, s = sel;
    while (s.length) {
        if ((m = /^[a-zA-Z][\w-]*/.exec(s))) parts.tag = m[0].toLowerCase();
        else if ((m = /^#([\w-]+)/.exec(s))) parts.id = m[1];
        else if ((m = /^\.([\w-]+)/.exec(s))) parts.cls.push(m[1]);
        else if ((m = /^\[([\w-]+)(?:="([^"]*)")?\]/.exec(s))) parts.attrs.push([m[1], m[2]]);
        else throw new Error('selector: ' + sel);
        s = s.slice(m[0].length);
    }
    return function (n) {
        if (parts.tag && n.tag !== parts.tag) return false;
        if (parts.id && n.id !== parts.id && n.attrs.id !== parts.id) return false;
        for (var i = 0; i < parts.cls.length; i++) if ((' ' + n.className + ' ').indexOf(' ' + parts.cls[i] + ' ') < 0) return false;
        for (var j = 0; j < parts.attrs.length; j++) {
            var a = parts.attrs[j], v = n.attrs[a[0]] !== undefined ? n.attrs[a[0]] : (a[0] === 'name' ? n.name : undefined);
            if (v === undefined || (a[1] !== undefined && String(v) !== a[1])) return false;
        }
        return true;
    };
}
function within(n, anc) { for (var p = n.parentNode; p; p = p.parentNode) if (p === anc || anc(p)) return true; return false; }
N.prototype.querySelectorAll = function (sel) {
    var root = this, out = [];
    sel.split(',').forEach(function (one) {
        var chain = one.trim().split(/\s+/).map(simple), last = chain.pop();
        walk(root, function (n) {
            if (!last(n)) return false;
            var p = n.parentNode;
            for (var i = chain.length - 1; i >= 0; i--) {
                while (p && p !== root.parentNode && !chain[i](p)) p = p.parentNode;
                if (!p) return false;
                p = p.parentNode;
            }
            return true;
        }, []).forEach(function (n) { if (out.indexOf(n) < 0) out.push(n); });
    });
    return out;
};
document.querySelectorAll = function (s) { return BODY.querySelectorAll(s); };
document.querySelector = function (s) { return BODY.querySelectorAll(s)[0] || null; };
var REQS = [];
function XMLHttpRequest() { this.headers = {}; this.readyState = 0; this.upload = {}; }
XMLHttpRequest.prototype = {
    open: function (m, u) { this.method = m; this.url = u; },
    setRequestHeader: function (k, v) { this.headers[k] = v; },
    send: function (b) { this.body = b; REQS.push(this); }
};
function respond(i, status, body) { var x = REQS[i]; x.status = status; x.responseText = body === undefined ? '' : (typeof body === 'string' ? body : JSON.stringify(body)); x.readyState = 4; x.onreadystatechange(); }
function FormData(f) { this.form = f; }
var ASSIGNED = null;
location.assign = function (u) { ASSIGNED = u; };
function el(tag, attrs, kids) { var n = document.createElement(tag); if (tag === 'input' || tag === 'textarea') n.value = ''; for (var k in attrs) { n.setAttribute(k, attrs[k]); if (k === 'id') n.id = attrs[k]; if (k === 'name') n.name = attrs[k]; if (k === 'value') n.value = attrs[k]; } (kids || []).forEach(function (c) { n.appendChild(c); }); return n; }
function q(s) { return document.querySelector(s); }
function decode(b) { var o = {}; String(b).split('&').forEach(function (p) { var kv = p.split('='); o[decodeURIComponent(kv[0])] = decodeURIComponent(kv[1] || ''); }); return o; }
'''


@unittest.skipUnless(jsdom_lite.find(), "libduktape not installed")
class Base(unittest.TestCase):
    def make(self, page_js, path="/"):
        js = jsdom_lite.JS()
        js.run(SHIM)
        js.run("location.pathname = %s;" % json.dumps(path))
        js.run(page_js)
        js.run(SRC)
        return js

    def ev(self, js, expr):
        return json.loads(js.run("JSON.stringify(%s)" % expr))


class Syntax(unittest.TestCase):
    def test_no_newer_syntax(self):
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", SRC, flags=re.S)
        for bad in (r"\bconst\b", r"\blet\b", r"=>", r"`", r"\basync\b", r"\bawait\b", r"\?\.", r"\?\?", r"\bfetch\(", r"\bclass\b"):
            self.assertIsNone(re.search(bad, code), bad)


BADGES = """
['badge-chat', 'badge-messages', 'badge-bulletin'].forEach(function (i) { document.body.appendChild(el('span', { id: i })); });
"""


def counts(chat_last, chat_ids, log_last=-1, log_ids=(), bul_last=-1, bul_ids=()):
    return json.dumps({"chat": {"last": chat_last, "ids": list(chat_ids)},
                       "logbook": {"last": log_last, "ids": list(log_ids)},
                       "bulletin": {"last": bul_last, "ids": list(bul_ids)}})


class Badges(Base):
    def poll(self, js, body):
        js.run("TIMERS.filter(function (t) { return t[1] === 5000; })[0][0]();")
        js.run("respond(REQS.length - 1, 200, %s);" % json.dumps(body))

    def badge(self, js, i="badge-chat"):
        return self.ev(js, "[document.getElementById('%s').textContent, document.getElementById('%s').style.display]" % (i, i))

    def test_first_visit_starts_with_nothing_unread(self):
        js = self.make(BADGES)
        self.assertEqual(self.ev(js, "REQS[0].url"), "/board-counts.php")
        js.run("respond(0, 200, %s);" % json.dumps(counts(99, range(0, 100))))
        self.assertEqual(self.badge(js), ["", "none"])
        self.assertEqual(self.ev(js, "localStorage.getItem('piratebox_last_chat_id')"), "99")
        self.poll(js, counts(101, range(2, 102)))
        self.assertEqual(self.badge(js), ["2 new", "inline-block"])   # "2" shown, " new" for screen readers

    def test_hidden_and_cleared_entries_stop_counting(self):
        js = self.make(BADGES + "localStorage.setItem('piratebox_last_chat_id', '10');")
        js.run("respond(0, 200, %s);" % json.dumps(counts(13, [9, 10, 11, 12, 13])))
        self.assertEqual(self.badge(js)[0], "3 new")
        self.poll(js, counts(13, [9, 10, 11, 13]))          # operator hid #12
        self.assertEqual(self.badge(js)[0], "2 new")
        self.poll(js, counts(13, []))                        # board cleared
        self.assertEqual(self.badge(js), ["", "none"])
        self.poll(js, counts(14, [14]))                      # new message after the clear
        self.assertEqual(self.badge(js)[0], "1 new")

    def test_mark_from_older_numbering_is_reset(self):
        js = self.make(BADGES + "localStorage.setItem('piratebox_last_message_id', '57');")
        js.run("respond(0, 200, %s);" % json.dumps(counts(-1, [], 4, [0, 1, 2, 3, 4])))
        self.assertEqual(self.badge(js, "badge-messages"), ["", "none"])
        self.assertEqual(self.ev(js, "localStorage.getItem('piratebox_last_message_id')"), "4")
        self.poll(js, counts(-1, [], 5, [0, 1, 2, 3, 4, 5]))
        self.assertEqual(self.badge(js, "badge-messages")[0], "1 new")

    def test_open_board_counts_as_read(self):
        js = self.make(BADGES + "localStorage.setItem('piratebox_last_bulletin_id', '1');", path="/bulletin.php")
        js.run("respond(0, 200, %s);" % json.dumps(counts(-1, [], -1, [], 6, [2, 3, 4, 5, 6])))
        self.assertEqual(self.badge(js, "badge-bulletin"), ["", "none"])
        self.assertEqual(self.ev(js, "localStorage.getItem('piratebox_last_bulletin_id')"), "6")

    def test_no_storage_and_failures_are_harmless(self):
        js = self.make(BADGES + "localStorage.getItem = function () { throw new Error('denied'); }; localStorage.setItem = localStorage.getItem;")
        js.run("respond(0, 200, %s);" % json.dumps(counts(5, [3, 4, 5])))
        self.assertEqual(self.badge(js), ["", "none"])
        js2 = self.make(BADGES)
        js2.run("respond(0, 0, '');")
        js2.run("respond(0, 500, 'oops');")
        self.assertEqual(self.ev(js2, "ERR"), [])

    def test_not_on_https_admin(self):
        js = self.make(BADGES + "location.protocol = 'https:';")
        self.assertEqual(self.ev(js, "REQS.length"), 0)


CHAT = """
var list = el('ul', { id: 'chat' }, [el('li', { 'data-id': '1' }), el('li', { 'data-id': '2' })]);
var form = el('form', { id: 'chat-form', action: 'chat.php', 'data-submit-once': '' }, [
    el('input', { name: 'csrf_token', value: 'OLD' }), el('input', { name: 'nonce', value: 'firstnonce1' }),
    el('input', { name: 'name', value: 'Ann' }), el('input', { name: 'message', maxlength: '2000' }),
    el('button', { type: 'submit' })]);
document.body.appendChild(el('p', { id: 'chat-post-error' }));
document.body.appendChild(list); document.body.appendChild(form);
document.body.appendChild(el('span', { id: 'char-count' }));
function msg(id, text) { return { id: id, name: 'N' + id, message: text || ('m' + id), timestamp: 0, time: 'Dec 21, 2026, 3:04 PM' }; }
function ids() { return list.querySelectorAll('li[data-id]').map(function (l) { return +l.getAttribute('data-id'); }); }
function send(text) { q('input[name="message"]').value = text; form.fire('submit'); }
"""


class Chat(Base):
    def test_render_follows_server(self):
        js = self.make(CHAT, "/chat.php")
        self.assertEqual(self.ev(js, "REQS[0].url"), "/chat.php?fetch=1")
        js.run("respond(0, 200, [msg(1), msg(2), msg(3, 'I <3 you <b>x</b>')]);")
        self.assertEqual(self.ev(js, "ids()"), [1, 2, 3])
        self.assertEqual(self.ev(js, "list.querySelectorAll('span.chat-text')[0].textContent"), "I <3 you <b>x</b>")
        self.assertEqual(self.ev(js, "list.querySelectorAll('b').length"), 0)       # text, never markup
        self.assertEqual(self.ev(js, "list.getAttribute('data-last-message-id')"), "3")
        js.run("TIMERS.filter(function (t) { return t[1] === 1500; })[0][0](); respond(REQS.length - 1, 200, [msg(1), msg(3)]);")
        self.assertEqual(self.ev(js, "ids()"), [1, 3])                               # #2 hidden by the operator
        js.run("TIMERS.filter(function (t) { return t[1] === 1500; })[0][0](); respond(REQS.length - 1, 200, []);")
        self.assertEqual(self.ev(js, "[ids(), list.querySelectorAll('.empty-state').length]"), [[], 1])
        js.run("TIMERS.filter(function (t) { return t[1] === 1500; })[0][0](); respond(REQS.length - 1, 200, [msg(4)]);")
        self.assertEqual(self.ev(js, "[ids(), list.querySelectorAll('.empty-state').length]"), [[4], 0])
        js.run("TIMERS.filter(function (t) { return t[1] === 1500; })[0][0](); respond(REQS.length - 1, 304, '');")
        self.assertEqual(self.ev(js, "ids()"), [4])                                  # unchanged answer keeps the list

    def test_expired_session_retries_once_with_same_nonce(self):
        js = self.make(CHAT, "/chat.php")
        js.run("respond(0, 200, [msg(1), msg(2)]); send('hello <there>');")
        first = self.ev(js, "[REQS[1].method, REQS[1].headers['X-Requested-With'], decode(REQS[1].body)]")
        self.assertEqual(first[0:2], ["POST", "fetch"])
        self.assertEqual(first[2]["message"], "hello <there>")
        self.assertEqual(first[2]["csrf_token"], "OLD")
        js.run("respond(1, 403, {ok: false, error: 'expired', csrf_token: 'NEW'});")
        retry = self.ev(js, "decode(REQS[2].body)")
        self.assertEqual((retry["csrf_token"], retry["nonce"]), ("NEW", first[2]["nonce"]))
        js.run("respond(2, 200, {ok: true, item: msg(3, 'hello <there>')});")
        self.assertEqual(self.ev(js, "q('input[name=\"message\"]').value"), "")
        self.assertNotEqual(self.ev(js, "q('input[name=\"nonce\"]').value"), first[2]["nonce"])
        self.assertTrue(self.ev(js, "q('#chat-post-error').hidden"))

    def test_second_expiry_is_reported_not_looped(self):
        js = self.make(CHAT, "/chat.php")
        js.run("respond(0, 200, []); send('hi'); respond(1, 403, {error: 'expired', csrf_token: 'A'}); respond(2, 403, {error: 'expired', csrf_token: 'B', message: 'Your session had expired.'});")
        self.assertEqual(self.ev(js, "REQS.length"), 3)
        self.assertEqual(self.ev(js, "[q('#chat-post-error').hidden, q('input[name=\"message\"]').value]"), [False, "hi"])

    def test_failure_keeps_text_and_retry_reuses_nonce(self):
        js = self.make(CHAT, "/chat.php")
        js.run("respond(0, 200, []); send('wait for me');")
        n1 = self.ev(js, "decode(REQS[1].body).nonce")
        js.run("respond(1, 429, {ok: false, error: 'flood', message: 'That is a lot of posts. Please wait about 7 seconds.'});")
        self.assertEqual(self.ev(js, "[q('#chat-post-error').textContent, q('input[name=\"message\"]').value, q('button').disabled]"),
                         ["That is a lot of posts. Please wait about 7 seconds.", "wait for me", False])
        js.run("send('wait for me');")
        self.assertEqual(self.ev(js, "decode(REQS[2].body).nonce"), n1)             # same text: same nonce
        js.run("respond(2, 0, ''); send('something else');")
        self.assertIn("could not be reached", self.ev(js, "q('#chat-post-error').textContent"))
        self.assertNotEqual(self.ev(js, "decode(REQS[3].body).nonce"), n1)          # new text: new nonce

    def test_double_tap_sends_once(self):
        js = self.make(CHAT, "/chat.php")
        js.run("respond(0, 200, []); send('once'); form.fire('submit'); form.fire('submit');")
        self.assertEqual(self.ev(js, "REQS.filter(function (r) { return r.method === 'POST'; }).length"), 1)
        self.assertEqual(self.ev(js, "REQS.length"), 2)

    def test_keyboard_keeps_input_visible(self):
        # iPhone: the visible viewport shrinks for the keyboard; the page follows it.
        pre = ("document.body.className = 'chat-page'; var VVF = null;"
               "document.documentElement.style.setProperty = function (k, v) { this[k] = v; };"
               "window.visualViewport = { height: 640, scale: 1, addEventListener: function (t, f) { if (t === 'resize') VVF = f; } };")
        js = self.make(pre + CHAT, "/chat.php")
        self.assertEqual(self.ev(js, "document.documentElement.style['--pb-visible-height']"), "640px")
        js.run("window.visualViewport.height = 352.4; VVF();")                    # keyboard opened
        self.assertEqual(self.ev(js, "document.documentElement.style['--pb-visible-height']"), "352px")
        js.run("window.visualViewport.height = 200; window.visualViewport.scale = 2; VVF();")   # pinch zoom: leave alone
        self.assertEqual(self.ev(js, "document.documentElement.style['--pb-visible-height']"), "352px")

    def test_no_viewport_api_is_harmless(self):
        js = self.make("document.body.className = 'chat-page';" + CHAT, "/chat.php")
        self.assertEqual(self.ev(js, "ids()"), [1, 2])

    def test_empty_message_not_sent(self):
        js = self.make(CHAT, "/chat.php")
        js.run("respond(0, 200, []); send('   ');")
        self.assertEqual(self.ev(js, "REQS.length"), 1)


UPLOAD = """
var file = el('input', { name: 'file', 'data-max-size': String(120 * 1048576) });
var form = el('form', { id: 'upload-form', action: '/upload.php' }, [
    el('input', { name: 'csrf_token', value: 'OLD' }), el('label', {}, [file]), el('button', { type: 'submit' })]);
document.body.appendChild(form);
document.body.appendChild(el('p', { id: 'upload-status' }));
document.body.appendChild(el('div', { id: 'upload-progress', role: 'progressbar', 'aria-valuenow': '0' }, [el('div', { id: 'upload-progress-bar' })]));
document.body.appendChild(el('span', { id: 'upload-progress-label' }));
document.body.appendChild(el('span', { id: 'selected-filename' }));
function choose(name, size) { file.files = [{ name: name, size: size }]; file.fire('change'); }
"""


class Upload(Base):
    def status(self, js):
        return self.ev(js, "[q('#upload-status').textContent, q('#upload-status').className, q('#upload-status').hidden]")

    def test_too_big_refused_before_sending(self):
        js = self.make(UPLOAD)
        js.run("choose('film.mp4', 300 * 1048576);")
        self.assertIn("300 MiB - the limit here is 120 MiB", self.status(js)[0])
        self.assertIn("form-notice-bad", self.status(js)[1])
        js.run("form.fire('submit');")
        self.assertEqual(self.ev(js, "REQS.length"), 0)

    def test_success_refreshes_token_then_shows_list(self):
        js = self.make(UPLOAD)
        js.run("choose('notes.txt', 1000); form.fire('submit');")
        self.assertEqual(self.ev(js, "[REQS[0].url, q('button').disabled]"), ["/form-token.php", True])
        js.run("respond(0, 200, {csrf_token: 'FRESH'});")
        self.assertEqual(self.ev(js, "[REQS[1].url, REQS[1].method, q('input[name=\"csrf_token\"]').value]"), ["/upload.php", "POST", "FRESH"])
        js.run("respond(1, 200, {ok: true, name: 'notes.txt', size: 1000});")
        self.assertEqual(self.ev(js, "ASSIGNED"), "/?shared=1#files")
        self.assertIn("Shared: notes.txt", self.status(js)[0])

    def test_progress_is_announced_and_written(self):
        js = self.make(UPLOAD)
        js.run("choose('big.iso', 50 * 1048576); form.fire('submit'); respond(0, 200, {csrf_token: 'T'});")
        self.assertEqual(self.ev(js, "[q('#upload-progress').hidden, q('#upload-progress-label').hidden]"), [False, False])
        js.run("REQS[1].upload.onprogress({lengthComputable: true, loaded: 21 * 1048576, total: 50 * 1048576});")
        self.assertEqual(self.ev(js, "[q('#upload-progress').getAttribute('aria-valuenow'), q('#upload-progress-bar').style.width, q('#upload-progress-label').textContent]"),
                         ["42", "42%", "42% sent (21 of 50 MiB)"])
        js.run("respond(1, 500, {ok: false, error: 'save', message: 'The file could not be saved.'});")
        self.assertEqual(self.ev(js, "[q('#upload-progress').hidden, q('#upload-progress-label').hidden]"), [True, True])

    def test_server_and_network_errors_are_shown_and_form_comes_back(self):
        js = self.make(UPLOAD)
        js.run("choose('a.bin', 10); form.fire('submit'); respond(0, 200, {csrf_token: 'T'}); respond(1, 507, {ok: false, error: 'storage', message: 'There is not enough free storage space.'});")
        self.assertEqual(self.status(js)[0], "There is not enough free storage space.")
        self.assertEqual(self.ev(js, "q('button').disabled"), False)
        js.run("form.fire('submit'); respond(2, 0, ''); respond(3, 413, '<html>nginx</html>');")
        self.assertIn("too big", self.status(js)[0])
        js.run("form.fire('submit'); respond(4, 200, {}); respond(5, 0, '');")
        self.assertIn("could not be reached", self.status(js)[0])


if __name__ == "__main__":
    unittest.main()

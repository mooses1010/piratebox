"""Run the site's browser scripts without a browser (test helper only).

Uses the Duktape library the OS already ships (libduktape, a polkit
dependency) through ctypes, with a very small DOM stand-in. It proves the
scripts parse and their render functions produce the expected text and
structure. It does NOT do layout, CSS or real browser events.
"""
import ctypes
import ctypes.util
import glob

DOM = r'''
var G = this, window = this;
Object.assign = Object.assign || function (t) { for (var i = 1; i < arguments.length; i++) for (var k in (arguments[i] || {})) t[k] = arguments[i][k]; return t; };
Array.from = Array.from || function (s) { return String(s).split(''); };
function N(tag) { this.tag = tag; this.kids = []; this.attrs = {}; this.on = {}; this.style = { setProperty: function () {} }; this.className = ''; this.parentNode = null; this.hidden = false; this.disabled = false; }
function txt(n) { return n.kids.map(function (k) { return typeof k === 'string' ? k : txt(k); }).join(''); }
function walk(n, f, out) { n.kids.forEach(function (k) { if (typeof k === 'string') return; if (f(k)) out.push(k); walk(k, f, out); }); return out; }
function matcher(sel) {
    var last = sel.trim().split(/[\s>]+/).pop(), m;
    return function (n) {
        if ((m = /^\[([\w-]+)(?:="(.*)")?\]$/.exec(last))) return m[2] === undefined ? n.attrs[m[1]] !== undefined : n.attrs[m[1]] === m[2];
        if (last[0] === '.') return (' ' + n.className + ' ').indexOf(' ' + last.slice(1) + ' ') >= 0;
        if (last[0] === '#') return n.id === last.slice(1);
        return n.tag === last;
    };
}
N.prototype = {
    appendChild: function (c) { if (!(c instanceof N)) throw new Error('appendChild: not a node'); if (c.parentNode) c.parentNode.removeChild(c); this.kids.push(c); c.parentNode = this; return c; },
    removeChild: function (c) { var i = this.kids.indexOf(c); if (i < 0) throw new Error('removeChild: not a child'); this.kids.splice(i, 1); if (typeof c === 'object') c.parentNode = null; return c; },
    setAttribute: function (k, v) { this.attrs[k] = String(v); if (k === 'class') this.className = String(v); },
    getAttribute: function (k) { return this.attrs[k] === undefined ? null : this.attrs[k]; },
    removeAttribute: function (k) { delete this.attrs[k]; },
    addEventListener: function (e, f) { (this.on[e] = this.on[e] || []).push(f); },
    fire: function (e) { (this.on[e] || []).forEach(function (f) { f({ preventDefault: function () {}, target: this }); }); },
    querySelectorAll: function (s) { return walk(this, matcher(s), []); },
    querySelector: function (s) { return this.querySelectorAll(s)[0] || null; },
    contains: function (x) { while (x) { if (x === this) return true; x = x.parentNode; } return false; },
    focus: function () { document.activeElement = this; }, scrollIntoView: function () {}
};
Object.defineProperty(N.prototype, 'firstChild', { get: function () { return this.kids[0] || null; } });
Object.defineProperty(N.prototype, 'firstElementChild', { get: function () { return this.kids[0] || null; } });
Object.defineProperty(N.prototype, 'children', { get: function () { return this.kids; } });
Object.defineProperty(N.prototype, 'textContent', { get: function () { return txt(this); }, set: function (v) { this.kids.forEach(function (k) { if (typeof k === 'object') k.parentNode = null; }); this.kids = v === '' ? [] : [String(v)]; } });
Object.defineProperty(N.prototype, 'classList', { get: function () { var n = this; function has(c) { return (' ' + n.className + ' ').indexOf(' ' + c + ' ') >= 0; }
    function add(c) { if (!has(c)) n.className = (n.className + ' ' + c).trim(); } function rm(c) { n.className = (' ' + n.className + ' ').split(' ' + c + ' ').join(' ').trim(); }
    return { add: add, remove: rm, contains: has, toggle: function (c, f) { (f === undefined ? !has(c) : f) ? add(c) : rm(c); } }; } });
var BODY = new N('body'), STORE = {}, TIMERS = [], LISTEN = {};
var document = { body: BODY, documentElement: new N('html'), activeElement: null, hidden: false, createElement: function (t) { return new N(t); }, createElementNS: function (x, t) { return new N(t); },
    createTextNode: function (t) { var n = new N('#text'); n.kids = [String(t)]; return n; }, addEventListener: function (e, f) { LISTEN[e] = f; }, querySelector: function (s) { return BODY.querySelector(s); },
    querySelectorAll: function (s) { return BODY.querySelectorAll(s); }, getElementById: function (i) { return walk(BODY, function (n) { return n.id === i; }, [])[0] || null; } };
var localStorage = { getItem: function (k) { return STORE[k] === undefined ? null : STORE[k]; }, setItem: function (k, v) { STORE[k] = v; } }, sessionStorage = localStorage;
var location = { hash: '', search: '', pathname: '/' };
function URLSearchParams() { this.get = function () { return null; }; this.has = function () { return false; }; }
function addEventListener() {} function setTimeout() { return 0; } function clearTimeout() {} function clearInterval() {} function requestAnimationFrame(f) { f(); } function matchMedia() { return { matches: false, addEventListener: function () {} }; }
function setInterval(f, ms) { TIMERS.push([f, ms]); return TIMERS.length; }
var ERR = [], console = { error: function (e) { ERR.push(String(e && e.stack || e)); }, log: function () {}, warn: function () {} };
var Intl = { DateTimeFormat: function () { return { format: function () { return '12:00'; } }; } };   // no time zones here
var NEXT = null, FETCHES = 0;      // fetch() stand-in: resolves at once with NEXT
function now_(v) { return { then: function (f) { try { var r = f(v); return r && r.then ? r : now_(r); } catch (e) { ERR.push(String(e.stack || e)); return { then: function () { return this; }, 'catch': function (g) { g(e); return now_(); } }; } }, 'catch': function () { return this; } }; }
function fetch() { FETCHES++; return now_({ ok: true, json: function () { return JSON.parse(JSON.stringify(NEXT)); } }); }
'''


def find():
    for n in [ctypes.util.find_library("duktape")] + glob.glob("/usr/lib/*/libduktape.so*"):
        if n:
            try:
                return ctypes.CDLL(n)
            except OSError:
                pass
    return None


class JS:
    def __init__(self):
        self.l = find()
        if not self.l:
            raise RuntimeError("libduktape not installed")
        self.l.duk_create_heap.restype = ctypes.c_void_p
        self.l.duk_safe_to_lstring.restype = ctypes.c_char_p
        self.l.duk_safe_to_lstring.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        self.l.duk_eval_raw.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint]
        self.l.duk_set_top.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.c = self.l.duk_create_heap(None, None, None, None, None)
        self.run(DOM)

    def run(self, src):
        # Duktape stores non-BMP text as surrogate pairs (CESU-8)
        b = src.encode("utf-16", "surrogatepass").decode("utf-16")
        b = "".join(ch if ord(ch) < 0x10000 else "\\u%04x\\u%04x" % (0xD800 + ((ord(ch) - 0x10000) >> 10), 0xDC00 + ((ord(ch) - 0x10000) & 0x3FF)) for ch in b)
        rc = self.l.duk_eval_raw(self.c, b.encode(), 0, (1 << 3) | (1 << 7) | (1 << 9) | (1 << 10) | (1 << 11))
        out = self.l.duk_safe_to_lstring(self.c, -1, None).decode("utf-8", "replace")
        self.l.duk_set_top(self.c, 0)
        if rc:
            raise AssertionError("JS error: " + out)
        return out

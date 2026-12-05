// PirateBox Live Display (2026-12-04, docs/LIVE-DISPLAY-DESIGN.md).
//
// Everything visual happens here, on the viewing device. The Pi serves one
// consolidated JSON payload (?fetch=data, polled every 30 s, paused while
// the tab is hidden) and, once per page load, the atlas caption list.
//
// SAFETY: all downloaded or radio-sourced text is inserted with
// textContent / createTextNode only. innerHTML is used solely for fixed
// SVG templates defined in this file (icons, ornaments) - never with data.
// The display is read-only: it has no way to send anything anywhere.
(function () {
    'use strict';

    // ------------------------------------------------------------ constants
    var STORE = 'piratebox_display_v1';
    var SEEN = 'piratebox_display_seen_v1';
    var POLL_MS = 30000;
    var STALE_LINK_MS = 120000;      // payload older than this: say so on screen
    var IDLE_HIDE_MS = 4000;

    var SCREENS = {
        clock: { title: 'Clock', icon: '◷' },
        weather: { title: 'Local Weather', icon: '☁' },
        forecast: { title: 'Forecast', icon: '☂' },
        alerts: { title: 'Emergency Watch', icon: '⚠' },
        world: { title: 'World Watch', icon: '◍' },
        news: { title: 'News Briefing', icon: '✎' },
        mesh: { title: 'Mesh Watch', icon: '⌁' },
        environment: { title: 'Environment', icon: '♨' },
        system: { title: 'System Health', icon: '⚙' },
        captain: { title: "Captain's Log", icon: '⚓' },
        fieldsync: { title: 'FieldSync', icon: '⇅' },
        atlas: { title: 'Atlas', icon: '✦' }
    };
    var ORDER = Object.keys(SCREENS);

    var PROFILES = {
        everything: { label: 'Everything', screens: ['clock', 'weather', 'forecast', 'alerts', 'world', 'news', 'captain', 'environment', 'system', 'fieldsync', 'mesh', 'atlas'] },
        situation: { label: 'Situation Room', screens: ['weather', 'forecast', 'alerts', 'world', 'news', 'clock', 'news'] },
        command: { label: 'Command Center', screens: ['system', 'environment', 'fieldsync', 'mesh', 'alerts', 'clock'] },
        emergency: { label: 'Emergency Watch', screens: ['alerts', 'weather', 'system', 'mesh', 'alerts', 'forecast', 'fieldsync', 'world'] },
        ambient: { label: 'Ambient', screens: ['clock', 'weather', 'atlas', 'captain', 'forecast', 'atlas', 'environment'] },
        atlas: { label: 'Atlas', screens: ['atlas'] },
        custom: { label: 'Custom', screens: null }
    };
    var DEFAULT_DUR = { atlas: 25, news: 24, alerts: 24, captain: 24 };

    // ------------------------------------------------------------- settings
    var defaults = {
        profile: 'everything', duration: 20, theme: '', showProgress: true, showTitle: true,
        skipEmpty: true, clock24: true, preferLocalMaps: true,
        custom: { screens: ['clock', 'weather', 'forecast', 'alerts', 'system'], durations: {} }
    };
    var S = load();

    function load() {
        var s = {};
        try { s = JSON.parse(localStorage.getItem(STORE) || '{}') || {}; } catch (e) { s = {}; }
        var out = {};
        for (var k in defaults) out[k] = (k in s) ? s[k] : JSON.parse(JSON.stringify(defaults[k]));
        if (!PROFILES[out.profile]) out.profile = 'everything';
        out.duration = clamp(+out.duration || 20, 8, 300);
        if (!out.custom || !Array.isArray(out.custom.screens)) out.custom = JSON.parse(JSON.stringify(defaults.custom));
        out.custom.screens = out.custom.screens.filter(function (x) { return SCREENS[x]; });
        if (!out.custom.durations || typeof out.custom.durations !== 'object') out.custom.durations = {};
        return out;
    }
    function save() { try { localStorage.setItem(STORE, JSON.stringify(S)); } catch (e) { } }

    var Q = new URLSearchParams(location.search);
    if (Q.get('profile') && PROFILES[Q.get('profile')]) S.profile = Q.get('profile');
    var kiosk = Q.get('kiosk') === '1';

    // --------------------------------------------------------------- state
    var data = null, dataAt = 0, serverOffset = 0, lastOk = 0;
    var maps = null, mapsLoading = false, recentMaps = [];
    var rotation = [], idx = -1, current = null, timer = null, startedAt = 0, holdUntil = 0;
    var paused = false, pausedLeft = 0, curDur = 20000;
    var newsPage = 0, tickers = [];
    var seen = loadSeen();

    // --------------------------------------------------------------- helpers
    function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
    function $(id) { return document.getElementById(id); }
    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined && text !== null) e.textContent = String(text);
        return e;
    }
    function add(parent) { for (var i = 1; i < arguments.length; i++) if (arguments[i]) parent.appendChild(arguments[i]); return parent; }
    function svgEl(tag, attrs) {
        var e = document.createElementNS('http://www.w3.org/2000/svg', tag);
        for (var k in attrs) e.setAttribute(k, attrs[k]);
        return e;
    }
    // Fixed SVG templates only (see SAFETY above).
    function icon(svg, cls) { var s = el('span', 'ld-ico ' + (cls || '')); s.innerHTML = svg; s.setAttribute('aria-hidden', 'true'); return s; }
    function now() { return Date.now() / 1000 + serverOffset; }   // the Pi's clock, never the viewer's
    function tz() { return (data && data.clock && data.clock.tz) || undefined; }
    function fmtTime(ts, opts) {
        if (!ts) return '—';
        var o = { hour: 'numeric', minute: '2-digit', timeZone: tz() };
        if (S.clock24) o.hourCycle = 'h23'; else o.hour12 = true;
        for (var k in (opts || {})) o[k] = opts[k];
        try { return new Intl.DateTimeFormat(undefined, o).format(new Date(ts * 1000)); }
        catch (e) { o.timeZone = undefined; return new Intl.DateTimeFormat(undefined, o).format(new Date(ts * 1000)); }
    }
    function fmtDate(ts, opts) { return fmtTime(ts, opts || { weekday: 'long', month: 'long', day: 'numeric', hour: undefined, minute: undefined }); }
    function ago(ts) {
        if (!ts) return 'never';
        var s = Math.max(0, Math.round(now() - ts));
        if (s < 60) return 'just now';
        if (s < 3600) return Math.round(s / 60) + ' min ago';
        if (s < 86400) { var h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return h + ' h' + (m ? ' ' + m + ' min' : '') + ' ago'; }
        var d = Math.floor(s / 86400); return d + ' day' + (d === 1 ? '' : 's') + ' ago';
    }
    function dur(s) {
        if (s === null || s === undefined) return '—';
        var d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
        return d ? d + 'd ' + h + 'h' : (h ? h + 'h ' + m + 'm' : m + 'm');
    }
    function unit() { return (data && data.meta && data.meta.temp_unit) === 'F' ? 'F' : 'C'; }
    function tempC(c) { if (c === null || c === undefined) return null; return unit() === 'F' ? Math.round(c * 9 / 5 + 32) : Math.round(c); }
    function tempF(f, u) { // forecast temps arrive in the forecast's own unit
        if (f === null || f === undefined) return null;
        if ((u || 'F') === unit()) return Math.round(f);
        return unit() === 'C' ? Math.round((f - 32) * 5 / 9) : Math.round(f * 9 / 5 + 32);
    }
    function deg() { return '°' + unit(); }
    function bytes(b) {
        if (!b && b !== 0) return '—';
        var u = ['B', 'KB', 'MB', 'GB', 'TB'], i = 0;
        while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
        return (i ? b.toFixed(b < 10 ? 1 : 0) : b) + ' ' + u[i];
    }
    function compass(d) { if (d === null || d === undefined) return ''; return ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'][Math.round(d / 22.5) % 16]; }
    function theme() { return document.documentElement.getAttribute('data-theme') || 'default'; }
    function reducedMotion() {
        return document.documentElement.getAttribute('data-motion') === 'off' ||
            (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
    }

    // Freshness chip for any FieldSync-derived block.
    function freshChip(f, label) {
        var cls = 'never', txt = 'Never downloaded';
        if (f) {
            cls = f.class || 'never';
            var age = f.age_s;
            if (cls === 'never') txt = f.unavailable ? 'Unavailable here' : (f.enabled === false ? 'Source turned off' : 'Not downloaded yet');
            else txt = (cls === 'fresh' ? 'Updated ' : cls === 'cached' ? 'Cached · ' : 'Stale · ') + (age !== null && age !== undefined ? agoS(age) : '');
            if (f.failing && cls !== 'never') txt += ' · last update failed';
        }
        var c = el('span', 'ld-fresh ld-fresh-' + cls);
        if (label) add(c, el('b', null, label + ' '));
        c.appendChild(document.createTextNode(txt));
        return c;
    }
    function agoS(age) { return ago(now() - age - (now() - (data ? data.generated_at : now()))); }

    // --------------------------------------------------------------- icons
    var IC = {
        sun: '<svg viewBox="0 0 64 64"><circle cx="32" cy="32" r="12" class="i-sun"/><g class="i-ray" stroke-width="4" stroke-linecap="round"><path d="M32 6v8M32 50v8M6 32h8M50 32h8M13.6 13.6l5.6 5.6M44.8 44.8l5.6 5.6M13.6 50.4l5.6-5.6M44.8 19.2l5.6-5.6"/></g></svg>',
        moon: '<svg viewBox="0 0 64 64"><path class="i-moon" d="M40 8a24 24 0 1 0 16 38A20 20 0 0 1 40 8z"/><circle class="i-star" cx="14" cy="14" r="1.8"/><circle class="i-star" cx="22" cy="6" r="1.2"/></svg>',
        cloud: '<svg viewBox="0 0 64 64"><path class="i-cloud" d="M18 48h30a11 11 0 0 0 0-22 15 15 0 0 0-28-3 12 12 0 0 0-2 25z"/></svg>',
        partly: '<svg viewBox="0 0 64 64"><circle cx="22" cy="22" r="10" class="i-sun"/><g class="i-ray" stroke-width="3.5" stroke-linecap="round"><path d="M22 4v6M4 22h6M9.3 9.3l4.2 4.2M34.7 9.3l-4.2 4.2"/></g><path class="i-cloud" d="M22 52h26a10 10 0 0 0 0-20 13 13 0 0 0-24-3 11 11 0 0 0-2 23z"/></svg>',
        partlyNight: '<svg viewBox="0 0 64 64"><path class="i-moon" d="M28 6a16 16 0 1 0 10 26 13 13 0 0 1-10-26z"/><path class="i-cloud" d="M22 54h26a10 10 0 0 0 0-20 13 13 0 0 0-24-3 11 11 0 0 0-2 23z"/></svg>',
        rain: '<svg viewBox="0 0 64 64"><path class="i-cloud" d="M18 40h30a11 11 0 0 0 0-22 15 15 0 0 0-28-3 12 12 0 0 0-2 25z"/><g class="i-rain" stroke-width="3.5" stroke-linecap="round"><path d="M22 46l-3 8M33 46l-3 8M44 46l-3 8"/></g></svg>',
        snow: '<svg viewBox="0 0 64 64"><path class="i-cloud" d="M18 40h30a11 11 0 0 0 0-22 15 15 0 0 0-28-3 12 12 0 0 0-2 25z"/><g class="i-snow"><circle cx="21" cy="50" r="2.6"/><circle cx="32" cy="55" r="2.6"/><circle cx="43" cy="50" r="2.6"/></g></svg>',
        storm: '<svg viewBox="0 0 64 64"><path class="i-cloud" d="M18 38h30a11 11 0 0 0 0-22 15 15 0 0 0-28-3 12 12 0 0 0-2 25z"/><path class="i-bolt" d="M34 38l-8 13h7l-4 11 12-16h-7l4-8z"/></svg>',
        fog: '<svg viewBox="0 0 64 64"><path class="i-cloud" d="M18 34h30a11 11 0 0 0 0-22 15 15 0 0 0-28-3 12 12 0 0 0-2 25z"/><g class="i-fog" stroke-width="3.5" stroke-linecap="round"><path d="M10 42h44M16 50h36M22 58h22"/></g></svg>',
        wind: '<svg viewBox="0 0 64 64"><g class="i-fog" stroke-width="4" stroke-linecap="round" fill="none"><path d="M6 24h34a8 8 0 1 0-8-8M6 36h46a7 7 0 1 1-7 7M6 48h24"/></g></svg>',
        radio: '<svg viewBox="0 0 120 120"><g fill="none" stroke-linecap="round"><path class="i-wave w3" d="M24 30a50 50 0 0 0 0 60M96 30a50 50 0 0 1 0 60" stroke-width="3"/><path class="i-wave w2" d="M36 40a34 34 0 0 0 0 40M84 40a34 34 0 0 1 0 40" stroke-width="3.5"/><path class="i-wave w1" d="M47 50a18 18 0 0 0 0 20M73 50a18 18 0 0 1 0 20" stroke-width="4"/></g><path class="i-mast" d="M60 58l-14 56h6l8-12 8 12h6zM56 96h8M53 106h14" stroke-width="3" fill="none" stroke-linejoin="round"/><circle class="i-sun" cx="60" cy="58" r="5"/></svg>',
        battery: '<svg viewBox="0 0 48 24"><rect x="1.5" y="3" width="40" height="18" rx="3" class="i-batt"/><rect x="43" y="8" width="3.5" height="8" rx="1" class="i-batt-tip"/></svg>',
        quake: '<svg viewBox="0 0 64 64"><path class="i-fog" fill="none" stroke-width="3.5" stroke-linejoin="round" d="M4 34h10l5-14 7 28 7-36 7 30 5-8h15"/></svg>',
        fire: '<svg viewBox="0 0 64 64"><path class="i-fire" d="M32 6c4 10 14 16 14 30a14 14 0 0 1-28 0c0-7 4-11 7-14 0 6 3 9 6 9-3-9 1-18 1-25z"/></svg>',
        storm2: '<svg viewBox="0 0 64 64"><g class="i-fog" fill="none" stroke-width="4" stroke-linecap="round"><path d="M32 32m-6 0a6 6 0 1 0 12 0a6 6 0 1 0-12 0M38 20c10-6 20 2 18 10M26 44c-10 6-20-2-18-10M44 38c6 10-2 20-10 18M20 26C14 16 22 6 30 8"/></g></svg>',
        sat: '<svg viewBox="0 0 64 64"><circle class="i-sun" cx="32" cy="32" r="9"/><g class="i-fog" fill="none" stroke-width="2.5"><ellipse cx="32" cy="32" rx="26" ry="10" transform="rotate(-25 32 32)"/></g><circle class="i-star" cx="54" cy="21" r="3"/></svg>',
        globe: '<svg viewBox="0 0 64 64"><g class="i-fog" fill="none" stroke-width="2.5"><circle cx="32" cy="32" r="26"/><ellipse cx="32" cy="32" rx="11" ry="26"/><path d="M6 32h52M10 19h44M10 45h44"/></g></svg>'
    };
    function wxIcon(text, isDay) {
        var t = (text || '').toLowerCase();
        if (/thunder|t-storm|tstorm/.test(t)) return IC.storm;
        if (/snow|sleet|flurr|ice|wintry/.test(t)) return IC.snow;
        if (/rain|shower|drizzle/.test(t)) return IC.rain;
        if (/fog|haze|smoke|mist/.test(t)) return IC.fog;
        if (/wind|breez|blust/.test(t)) return IC.wind;
        if (/partly|mostly sunny|mostly clear|few clouds|scattered/.test(t)) return isDay ? IC.partly : IC.partlyNight;
        if (/cloud|overcast/.test(t)) return IC.cloud;
        if (/sun|clear|fair/.test(t)) return isDay ? IC.sun : IC.moon;
        return IC.cloud;
    }
    function isDaytime() {
        var sun = data && data.clock && data.clock.sun && data.clock.sun[0];
        if (!sun || !sun.sunrise) { var h = new Date(now() * 1000).getHours(); return h >= 7 && h < 18; }
        return now() >= sun.sunrise && now() < sun.sunset;
    }

    // Small charts --------------------------------------------------------
    function sparkline(points, opts) {
        opts = opts || {};
        var w = 300, h = 80, pad = 4;
        var svg = svgEl('svg', { viewBox: '0 0 ' + w + ' ' + h, preserveAspectRatio: 'none', class: 'ld-spark', 'aria-hidden': 'true' });
        var pts = (points || []).filter(function (p) { return p && p[1] !== null && p[1] !== undefined; });
        if (pts.length < 2) { add(svg, svgEl('line', { x1: 0, y1: h - 2, x2: w, y2: h - 2, class: 'ld-spark-empty' })); return svg; }
        var t0 = pts[0][0], t1 = pts[pts.length - 1][0], lo = Infinity, hi = -Infinity;
        pts.forEach(function (p) { lo = Math.min(lo, p[1]); hi = Math.max(hi, p[1]); });
        if (hi - lo < (opts.minSpan || 1)) { var mid = (hi + lo) / 2, sp = (opts.minSpan || 1) / 2; lo = mid - sp; hi = mid + sp; }
        var X = function (t) { return pad + (w - 2 * pad) * (t - t0) / Math.max(1, t1 - t0); };
        var Y = function (v) { return h - pad - (h - 2 * pad) * (v - lo) / (hi - lo); };
        var d = pts.map(function (p, i) { return (i ? 'L' : 'M') + X(p[0]).toFixed(1) + ' ' + Y(p[1]).toFixed(1); }).join(' ');
        add(svg, svgEl('path', { d: d + ' L' + X(t1).toFixed(1) + ' ' + h + ' L' + X(t0).toFixed(1) + ' ' + h + ' Z', class: 'ld-spark-fill' }));
        add(svg, svgEl('path', { d: d, class: 'ld-spark-line', 'vector-effect': 'non-scaling-stroke' }));
        return svg;
    }
    function bar(frac, cls) {
        var b = el('div', 'ld-bar ' + (cls || ''));
        var f = el('span'); f.style.width = clamp((frac || 0) * 100, 0, 100).toFixed(1) + '%';
        return add(b, f);
    }
    function ring(frac, label, sub, cls) {
        var wrap = el('div', 'ld-ring ' + (cls || ''));
        var svg = svgEl('svg', { viewBox: '0 0 120 120', 'aria-hidden': 'true' });
        var r = 50, c = 2 * Math.PI * r;
        add(svg, svgEl('circle', { cx: 60, cy: 60, r: r, class: 'ld-ring-bg' }));
        add(svg, svgEl('circle', { cx: 60, cy: 60, r: r, class: 'ld-ring-fg', 'stroke-dasharray': (c * clamp(frac || 0, 0, 1)).toFixed(1) + ' ' + c.toFixed(1), transform: 'rotate(-90 60 60)' }));
        add(wrap, svg, add(el('div', 'ld-ring-text'), el('b', null, label), sub ? el('small', null, sub) : null));
        return wrap;
    }
    function panel(title, cls) {
        var p = el('section', 'ld-panel ' + (cls || ''));
        if (title) add(p, el('h3', 'ld-panel-title', title));
        return p;
    }
    function stat(label, value, sub, cls) {
        return add(el('div', 'ld-stat ' + (cls || '')), el('span', 'ld-stat-label', label), el('b', 'ld-stat-value', value), sub ? el('span', 'ld-stat-sub', sub) : null);
    }
    function empty(big, small, cls) {
        return add(el('div', 'ld-empty ' + (cls || '')), el('p', 'ld-empty-big', big), small ? el('p', 'ld-empty-small', small) : null);
    }
    function screenShell(name, layoutCls) {
        var s = el('section', 'ld-screen ld-s-' + name + ' ' + (layoutCls || ''));
        s.setAttribute('data-screen', name);
        return s;
    }

    // ------------------------------------------------------------- screens
    var R = {};

    // Clock ---------------------------------------------------------------
    R.clock = function () {
        var s = screenShell('clock');
        var face = el('div', 'ld-clock-face');
        var dial = svgEl('svg', { viewBox: '0 0 200 200', class: 'ld-dial', 'aria-hidden': 'true' });
        for (var i = 0; i < 60; i++) {
            var a = i * 6 * Math.PI / 180, long = i % 5 === 0;
            add(dial, svgEl('line', { x1: 100 + Math.sin(a) * (long ? 84 : 89), y1: 100 - Math.cos(a) * (long ? 84 : 89), x2: 100 + Math.sin(a) * 94, y2: 100 - Math.cos(a) * 94, class: long ? 'ld-tick ld-tick-h' : 'ld-tick' }));
        }
        var sec = svgEl('circle', { cx: 100, cy: 100, r: 76, class: 'ld-dial-sec', transform: 'rotate(-90 100 100)' });
        add(dial, svgEl('circle', { cx: 100, cy: 100, r: 76, class: 'ld-dial-track' }), sec);
        var time = el('div', 'ld-clock-time'), secs = el('span', 'ld-clock-secs');
        var date = el('div', 'ld-clock-date'), zone = el('div', 'ld-clock-zone');
        add(face, dial, add(el('div', 'ld-clock-center'), add(time), secs));
        add(s, face, add(el('div', 'ld-clock-info'), date, zone));

        var row = el('div', 'ld-clock-row');
        var c = data && data.clock;
        var sun = c && c.sun && c.sun[0];
        if (sun && sun.sunrise) {
            add(row, stat('Sunrise', fmtTime(sun.sunrise), sun.dawn ? 'first light ' + fmtTime(sun.dawn) : null, 'ld-sunrise'));
            add(row, stat('Sunset', fmtTime(sun.sunset), sun.dusk ? 'last light ' + fmtTime(sun.dusk) : null, 'ld-sunset'));
            var len = sun.sunset - sun.sunrise;
            add(row, stat('Daylight', Math.floor(len / 3600) + 'h ' + Math.round((len % 3600) / 60) + 'm', null));
        }
        var mp = moonPhase(now());
        add(row, add(el('div', 'ld-stat ld-moon'), el('span', 'ld-stat-label', 'Moon'), moonGlyph(mp.f), el('span', 'ld-stat-sub', mp.name)));
        add(s, row);
        if (c) {
            var conf = c.confidence || {};
            add(s, add(el('p', 'ld-clock-source ld-tone-' + (conf.level === 'synced' || conf.level === 'rtc' ? 'ok' : 'warn')),
                document.createTextNode((conf.label || 'Time source unknown') + (c.rtc ? ' · RTC present' : '') + ' · shown in PirateBox time, not this screen\'s')));
        }
        function tick() {
            var t = now();
            var fo = { hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: tz() };
            if (S.clock24) fo.hourCycle = 'h23'; else fo.hour12 = true;
            var p;
            try { p = new Intl.DateTimeFormat(undefined, fo).formatToParts(new Date(t * 1000)); }
            catch (e) { delete fo.timeZone; p = new Intl.DateTimeFormat(undefined, fo).formatToParts(new Date(t * 1000)); }
            var hh = '', mm = '', ss = '', ap = '';
            p.forEach(function (x) { if (x.type === 'hour') hh = x.value; if (x.type === 'minute') mm = x.value; if (x.type === 'second') ss = x.value; if (x.type === 'dayPeriod') ap = x.value; });
            time.textContent = hh + ':' + mm;
            secs.textContent = ss + (ap ? ' ' + ap : '');
            sec.setAttribute('stroke-dasharray', (2 * Math.PI * 76 * (+ss / 60)).toFixed(1) + ' 999');
            date.textContent = fmtDate(t);
            zone.textContent = (c ? (c.tz_abbr || '') + ' · ' + (c.tz || '') : '') + (placeName() ? ' · ' + placeName() : '');
        }
        tick();
        tickers.push(setInterval(tick, 1000));
        return s;
    };
    function moonPhase(t) {
        var syn = 29.530588853, ref = 947182440; // 2000-01-06 18:14 UTC new moon
        var f = (((t - ref) / 86400) % syn + syn) % syn / syn;
        var names = ['New moon', 'Waxing crescent', 'First quarter', 'Waxing gibbous', 'Full moon', 'Waning gibbous', 'Last quarter', 'Waning crescent'];
        return { f: f, name: names[Math.round(f * 8) % 8] };
    }
    function moonGlyph(f) {
        var svg = svgEl('svg', { viewBox: '0 0 40 40', class: 'ld-moon-glyph', 'aria-hidden': 'true' });
        add(svg, svgEl('circle', { cx: 20, cy: 20, r: 16, class: 'ld-moon-dark' }));
        var k = Math.cos(f * 2 * Math.PI); // 1 new .. -1 full
        var rx = Math.abs(k) * 16, lit = f < 0.5 ? 1 : 0; // waxing: right side lit
        var d = 'M20 4 A16 16 0 0 ' + lit + ' 20 36 A' + rx.toFixed(2) + ' 16 0 0 ' + (k > 0 ? 1 - lit : lit) + ' 20 4';
        add(svg, svgEl('path', { d: d, class: 'ld-moon-lit' }));
        return svg;
    }
    function placeName() {
        var l = data && data.meta && data.meta.location;
        if (!l) return '';
        return [l.city, l.subdivision].filter(Boolean).join(', ');
    }

    // Weather -------------------------------------------------------------
    R.weather = function () {
        var w = data.weather, o = w.observation, s = screenShell('weather');
        var head = add(el('div', 'ld-wx-hero'));
        if (o) {
            add(head, icon(wxIcon(o.text, isDaytime()), 'ld-wx-big'),
                add(el('div', 'ld-wx-now'),
                    el('div', 'ld-wx-temp', o.temp_c !== null ? tempC(o.temp_c) + deg() : '—'),
                    el('div', 'ld-wx-text', o.text || 'Conditions not reported'),
                    el('div', 'ld-wx-where', (o.station || w.near || '') + (o.at ? ' · observed ' + fmtTime(o.at) + ' (' + ago(o.at) + ')' : ''))));
            var grid = el('div', 'ld-wx-grid');
            add(grid,
                stat('Humidity', o.humidity !== null ? o.humidity + '%' : '—', o.dewpoint_c !== null ? 'dew point ' + tempC(o.dewpoint_c) + deg() : null),
                windStat(o),
                stat('Pressure', o.pressure_hpa !== null ? o.pressure_hpa + ' hPa' : '—', o.pressure_hpa !== null ? (o.pressure_hpa * 0.02953).toFixed(2) + ' inHg' : null),
                stat('Visibility', o.visibility_km !== null ? (unit() === 'F' ? (o.visibility_km * 0.6214).toFixed(1) + ' mi' : o.visibility_km + ' km') : '—'));
            var p0 = w.periods[0];
            if (p0) add(grid, stat(p0.name || 'Next', p0.temp !== null ? tempF(p0.temp, p0.unit) + deg() : '—', (p0.short || '') + (p0.pop ? ' · ' + p0.pop + '% precip.' : '')));
            add(s, head, grid);
        } else {
            add(s, empty('No current observation', w.periods.length ? 'The forecast below is from the last download.' : 'Connect PirateBox to the internet once to collect weather.'));
        }
        if (w.hourly && w.hourly.length) {
            var strip = el('div', 'ld-wx-hours');
            w.hourly.filter(function (h) { return h.start >= now() - 3600; }).slice(0, 12).forEach(function (h) {
                var d = new Date(h.start * 1000);
                add(strip, add(el('div', 'ld-wx-hour'), el('span', 'ld-wx-h', fmtTime(h.start, { minute: undefined })),
                    icon(wxIcon(h.short, true), 'ld-wx-small'), el('b', null, tempF(h.temp, h.unit) + '°'),
                    h.pop ? el('span', 'ld-wx-pop', h.pop + '%') : el('span', 'ld-wx-pop', ' ')));
                void d;
            });
            add(s, strip);
        }
        add(s, add(el('div', 'ld-foot'), freshChip(w.fresh, 'Weather'), el('span', 'ld-src', 'National Weather Service · cached on PirateBox')));
        return s;
    };
    function windStat(o) {
        var st = stat('Wind', o.wind_kmh !== null ? (unit() === 'F' ? Math.round(o.wind_kmh * 0.6214) + ' mph' : o.wind_kmh + ' km/h') : '—',
            o.wind_kmh ? compass(o.wind_dir) + (o.gust_kmh ? ' · gusts ' + (unit() === 'F' ? Math.round(o.gust_kmh * 0.6214) + ' mph' : o.gust_kmh + ' km/h') : '') : 'calm');
        if (o.wind_kmh && o.wind_dir !== null) {
            var svg = svgEl('svg', { viewBox: '0 0 40 40', class: 'ld-windrose', 'aria-hidden': 'true' });
            add(svg, svgEl('circle', { cx: 20, cy: 20, r: 17, class: 'ld-windrose-ring' }));
            add(svg, svgEl('path', { d: 'M20 6 L25 24 L20 20 L15 24 Z', class: 'ld-windrose-needle', transform: 'rotate(' + ((o.wind_dir + 180) % 360) + ' 20 20)' }));
            st.appendChild(svg);
        }
        return st;
    }

    R.forecast = function () {
        var w = data.weather, s = screenShell('forecast');
        if (!w.periods.length) return add(s, empty('No forecast downloaded yet', 'PirateBox collects the forecast whenever it has internet access.'));
        // Pair day + night periods into columns.
        var cols = [], cur = null;
        w.periods.forEach(function (p) {
            if (p.day || !cur) { cur = { day: p.day ? p : null, night: p.day ? null : p }; cols.push(cur); }
            else cur.night = p;
            if (!p.day) cur = null;
        });
        var row = el('div', 'ld-fc-row');
        var allT = [];
        cols.forEach(function (c) { [c.day, c.night].forEach(function (p) { if (p && p.temp !== null) allT.push(tempF(p.temp, p.unit)); }); });
        var lo = allT.length ? Math.min.apply(null, allT) : 0, hi = allT.length ? Math.max.apply(null, allT) : 1;
        cols.slice(0, 7).forEach(function (c, i) {
            var p = c.day || c.night;
            var col = el('div', 'ld-fc-col' + (i === 0 ? ' ld-fc-first' : ''));
            add(col, el('div', 'ld-fc-name', i === 0 ? (p.name || 'Today') : fmtTime(p.start, { weekday: 'short', hour: undefined, minute: undefined })));
            add(col, icon(wxIcon(p.short, !!c.day), 'ld-fc-ico'));
            var tHi = c.day && c.day.temp !== null ? tempF(c.day.temp, c.day.unit) : null;
            var tLo = c.night && c.night.temp !== null ? tempF(c.night.temp, c.night.unit) : null;
            var range = el('div', 'ld-fc-range');
            var span = el('span');
            var a = tLo !== null ? tLo : tHi, b = tHi !== null ? tHi : tLo;
            span.style.left = ((a - lo) / Math.max(1, hi - lo) * 100).toFixed(1) + '%';
            span.style.right = (100 - (b - lo) / Math.max(1, hi - lo) * 100).toFixed(1) + '%';
            add(range, span);
            add(col, add(el('div', 'ld-fc-temps'), el('b', 'ld-fc-hi', tHi !== null ? tHi + '°' : '—'), el('span', 'ld-fc-lo', tLo !== null ? tLo + '°' : '')), range);
            add(col, el('div', 'ld-fc-short', p.short || ''));
            var pop = Math.max((c.day && c.day.pop) || 0, (c.night && c.night.pop) || 0);
            add(col, add(el('div', 'ld-fc-pop'), el('span', 'ld-fc-pop-label', pop ? pop + '% precip.' : 'dry'), bar(pop / 100, 'ld-bar-rain')));
            add(row, col);
        });
        var first = w.periods[0];
        add(s, row);
        if (first && first.detail) add(s, add(el('blockquote', 'ld-fc-detail'), el('b', null, (first.name || 'Next') + ': '), document.createTextNode(first.detail)));
        add(s, add(el('div', 'ld-foot'), freshChip(w.fresh, 'Forecast'), el('span', 'ld-src', 'National Weather Service' + (w.near ? ' · ' + w.near : ''))));
        return s;
    };

    // Emergency Watch -----------------------------------------------------
    R.alerts = function () {
        var a = data.alerts, s = screenShell('alerts');
        var head = add(el('div', 'ld-al-head'), el('span', 'ld-official', 'OFFICIAL ALERTS'), el('span', 'ld-al-scope', placeName() ? 'for ' + placeName() + ' and statewide' : ''));
        add(s, head);
        var list = a.active.concat(a.unknown);
        if (list.length) {
            var grid = el('div', 'ld-al-list ld-al-n' + Math.min(list.length, 4));
            list.slice(0, 4).forEach(function (x) { add(grid, alertCard(x)); });
            add(s, grid);
            if (list.length > 4) add(s, el('p', 'ld-note', '+' + (list.length - 4) + ' more on the Situation Room page'));
        } else if (a.any_data) {
            var oldest = a.coverage.reduce(function (m, c) { return c.class === 'never' ? m : Math.max(m, c.age_s || 0); }, 0);
            add(s, add(el('div', 'ld-al-clear'), icon(IC.globe, 'ld-al-clear-ico'),
                el('p', 'ld-empty-big', 'No active official alerts in the downloaded information'),
                el('p', 'ld-empty-small', 'Last checked ' + (oldest ? agoS(oldest) : 'recently') + '. This covers only the sources PirateBox could download — it does not confirm that no emergency exists.')));
        } else {
            add(s, add(el('div', 'ld-al-clear ld-al-none'), icon(IC.globe, 'ld-al-clear-ico'),
                el('p', 'ld-empty-big', 'No official alert information downloaded'),
                el('p', 'ld-empty-small', 'This does NOT mean there are no emergencies. Connect PirateBox to the internet to collect official alerts.')));
        }
        if (!a.clock_trusted) add(s, el('p', 'ld-note ld-tone-warn', 'PirateBox cannot verify its clock right now, so it cannot confirm which alerts are still in effect.'));
        var foot = el('div', 'ld-foot');
        a.coverage.forEach(function (c) { add(foot, freshChip(c, c.name)); });
        if (a.expired_count) add(foot, el('span', 'ld-src', a.expired_count + ' expired alert' + (a.expired_count === 1 ? '' : 's') + ' not shown'));
        add(s, foot);
        return s;
    };
    function alertCard(x) {
        var sev = (x.severity || 'Unknown').toLowerCase();
        var c = el('article', 'ld-alert ld-sev-' + sev + (x.status === 'unknown' ? ' ld-alert-unknown' : ''));
        add(c, add(el('div', 'ld-alert-top'), el('span', 'ld-alert-sev', x.severity || 'Alert'), x.urgency ? el('span', 'ld-alert-urg', x.urgency) : null,
            el('span', 'ld-alert-scope', x.scope === 'local' ? 'LOCAL' : 'STATE')));
        add(c, el('h2', 'ld-alert-event', x.event || x.title || 'Official alert'));
        if (x.area) add(c, el('p', 'ld-alert-area', x.area));
        add(c, el('p', 'ld-alert-when', x.status === 'unknown' ? 'Cannot confirm whether still in effect (clock unverified)'
            : (x.expires ? 'In effect until ' + fmtTime(x.expires, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) : 'No end time given')));
        if (x.description) add(c, el('p', 'ld-alert-desc', x.description));
        if (x.instruction) add(c, add(el('p', 'ld-alert-instr'), el('b', null, 'What to do: '), document.createTextNode(x.instruction)));
        add(c, el('p', 'ld-alert-src', (x.sender || 'National Weather Service') + (x.published ? ' · issued ' + ago(x.published) : '')));
        return c;
    }

    // World Watch ---------------------------------------------------------
    R.world = function () {
        var w = data.world, s = screenShell('world');
        var map = worldPlot(w);
        var q = panel('Earthquakes · past day', 'ld-w-quakes');
        if (w.quakes.items.length) {
            var ul = el('ul', 'ld-list');
            w.quakes.items.slice(0, 5).forEach(function (x) {
                add(ul, add(el('li', 'ld-li'), el('span', 'ld-mag ld-mag-' + (x.mag >= 6 ? 'hi' : x.mag >= 4.5 ? 'mid' : 'lo'), x.mag !== null ? x.mag.toFixed(1) : '?'),
                    add(el('span', 'ld-li-main'), el('b', null, x.place || 'Unknown location'),
                        el('small', null, ago(x.published) + (x.depth_km !== null ? ' · ' + x.depth_km + ' km deep' : '') + (x.dist_km !== null && x.dist_km < 1000 ? ' · ' + Math.round(unit() === 'F' ? x.dist_km * 0.6214 : x.dist_km) + (unit() === 'F' ? ' mi' : ' km') + ' away' : '') + (x.tsunami ? ' · tsunami flag' : '')))));
            });
            add(q, el('p', 'ld-kicker', w.quakes.count + ' recorded at M2.5+'), ul);
        } else add(q, empty(w.quakes.available ? 'No earthquakes M2.5+ in the downloaded day' : 'Not downloaded yet', null, 'ld-empty-sm'));
        add(q, freshChip(w.quakes.fresh));

        var g = panel('Global disasters', 'ld-w-gdacs');
        if (w.disasters.items.length) {
            var ul2 = el('ul', 'ld-list');
            w.disasters.items.slice(0, 4).forEach(function (x) {
                add(ul2, add(el('li', 'ld-li'), el('span', 'ld-dot ld-lvl-' + (x.level || 'x').toLowerCase(), ''),
                    add(el('span', 'ld-li-main'), el('b', null, x.title || x.kind), el('small', null, (x.level ? x.level + ' alert · ' : '') + (x.detail || '') + (x.published ? ' · ' + ago(x.published) : '')))));
            });
            add(g, ul2);
        } else add(g, empty(w.disasters.available ? 'No current GDACS events' : 'Not downloaded yet', null, 'ld-empty-sm'));
        add(g, freshChip(w.disasters.fresh));

        var f = panel('Wildfires · ' + ((data.meta.location && data.meta.location.subdivision) || 'state'), 'ld-w-fires');
        if (w.fires.items.length) {
            var ul3 = el('ul', 'ld-list');
            w.fires.items.slice(0, 4).forEach(function (x) {
                add(ul3, add(el('li', 'ld-li'), icon(IC.fire, 'ld-li-ico'),
                    add(el('span', 'ld-li-main'), el('b', null, x.title), el('small', null, (x.acres !== null ? x.acres.toLocaleString() + ' acres' : '') + (x.county ? ' · ' + x.county + ' County' : '')),
                        x.contained !== null ? add(el('span', 'ld-contain'), bar(x.contained / 100, 'ld-bar-ok'), el('small', null, x.contained + '% contained')) : null)));
            });
            add(f, ul3);
        } else add(f, empty(w.fires.available ? 'No active incidents listed' : 'Not downloaded yet', null, 'ld-empty-sm'));
        add(f, freshChip(w.fires.fresh));

        var sp = panel('Space weather & tropics', 'ld-w-space');
        var scales = el('div', 'ld-scales');
        [['R', 'Radio blackouts'], ['S', 'Solar radiation'], ['G', 'Geomagnetic storms']].forEach(function (k) {
            var v = w.space[k[0]] || {};
            add(scales, add(el('div', 'ld-scale ld-scale-' + (v.scale || 0)), el('b', null, k[0] + (v.scale !== null && v.scale !== undefined ? v.scale : '?')), el('small', null, k[1])));
        });
        add(sp, scales);
        if (w.space.items[0]) add(sp, el('p', 'ld-kicker', w.space.items[0].title + ' · ' + ago(w.space.items[0].published)));
        add(sp, freshChip(w.space.fresh));
        if (w.storms.items.length) {
            w.storms.items.slice(0, 2).forEach(function (x) { add(sp, add(el('p', 'ld-storm'), icon(IC.storm2, 'ld-li-ico'), el('b', null, x.title), document.createTextNode(x.detail ? ' · ' + x.detail : ''))); });
        } else add(sp, el('p', 'ld-kicker', w.storms.available ? 'No active tropical storms in the downloaded data (NOAA NHC).' : 'Tropical storm data not downloaded yet.'));

        add(s, map, add(el('div', 'ld-w-grid'), q, g, f, sp));
        return s;
    };
    function worldPlot(w) {
        var wrap = el('div', 'ld-worldplot');
        var svg = svgEl('svg', { viewBox: '0 0 360 180', preserveAspectRatio: 'xMidYMid meet', 'aria-hidden': 'true' });
        var gr = svgEl('g', { class: 'ld-graticule' });
        for (var lon = -150; lon <= 150; lon += 30) add(gr, svgEl('line', { x1: lon + 180, y1: 0, x2: lon + 180, y2: 180 }));
        for (var lat = -60; lat <= 60; lat += 30) add(gr, svgEl('line', { x1: 0, y1: 90 - lat, x2: 360, y2: 90 - lat, class: lat === 0 ? 'ld-equator' : '' }));
        add(svg, svgEl('rect', { x: 0, y: 0, width: 360, height: 180, class: 'ld-plot-bg' }), gr);
        var L = data.meta.location;
        (w.disasters.items || []).forEach(function (x) {
            if (x.lat === null || x.lon === null) return;
            add(svg, svgEl('circle', { cx: x.lon + 180, cy: 90 - x.lat, r: 4, class: 'ld-pt ld-pt-gdacs ld-lvl-' + (x.level || 'x').toLowerCase() }));
        });
        (w.quakes.items || []).forEach(function (x) {
            if (x.lat === null || x.lon === null) return;
            add(svg, svgEl('circle', { cx: x.lon + 180, cy: 90 - x.lat, r: Math.max(1.6, (x.mag || 3) - 2), class: 'ld-pt ld-pt-quake' }));
        });
        if (L && L.lat !== null && L.lon !== null) {
            add(svg, svgEl('circle', { cx: L.lon + 180, cy: 90 - L.lat, r: 3, class: 'ld-pt-home' }));
            add(svg, svgEl('circle', { cx: L.lon + 180, cy: 90 - L.lat, r: 7, class: 'ld-pt-home-ring' }));
        }
        add(wrap, svg, add(el('div', 'ld-plot-legend'), el('span', 'ld-lg ld-lg-q', 'earthquakes'), el('span', 'ld-lg ld-lg-g', 'disaster alerts'), el('span', 'ld-lg ld-lg-h', 'PirateBox')));
        return wrap;
    }

    // News ----------------------------------------------------------------
    R.news = function () {
        var groups = data.news.filter(function (g) { return g.items.length; });
        var s = screenShell('news');
        if (!groups.length) return add(s, empty('No headlines downloaded yet', 'News is collected when PirateBox has internet access.'));
        var g = groups[newsPage % groups.length];
        newsPage++;
        add(s, add(el('div', 'ld-news-head'), el('span', 'ld-news-level', g.level), el('h2', 'ld-news-src', g.source),
            el('span', 'ld-news-badge', 'NEWS · not official emergency information'),
            el('span', 'ld-news-page', (newsPage - 1) % groups.length + 1 + ' / ' + groups.length)));
        var lead = g.items[0];
        add(s, add(el('article', 'ld-news-lead'), el('h1', null, lead.title), lead.summary ? el('p', null, lead.summary) : null, el('small', null, lead.published ? fmtTime(lead.published, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) + ' · ' + ago(lead.published) : '')));
        var rest = el('ol', 'ld-news-list');
        g.items.slice(1, 6).forEach(function (x) { add(rest, add(el('li'), el('b', null, x.title), el('small', null, x.published ? ago(x.published) : ''))); });
        add(s, rest, add(el('div', 'ld-foot'), freshChip(g.fresh, g.source), el('span', 'ld-src', 'Headlines and short summaries, attributed to ' + g.source + '. Full articles: the source\'s own website.')));
        return s;
    };

    // Mesh ----------------------------------------------------------------
    R.mesh = function () {
        var m = data.mesh, s = screenShell('mesh');
        var connected = m.state === 'connected';
        if (!connected) {
            var msg = { not_running: 'The mesh service is not running', no_radio: 'No radio connected', disconnected: 'Radio disconnected', connecting: 'Connecting to radio…' }[m.state] || 'No radio connected';
            add(s, add(el('div', 'ld-mesh-off'), icon(IC.radio, 'ld-mesh-ico' + (m.state === 'connecting' ? ' ld-pulse' : '')),
                add(el('div'), el('p', 'ld-empty-big', msg),
                    el('p', 'ld-empty-small', m.state === 'disconnected' && m.detail ? m.detail + '.' : 'When a Meshtastic or MeshCore radio is plugged into PirateBox, this screen shows what it hears on channels the operator has made public.'),
                    el('p', 'ld-note', 'Live Display only listens. It never transmits, and never shows direct messages, private channels or keys.'))));
            return s;
        }
        var head = el('div', 'ld-mesh-head');
        add(head, stat('Protocol', m.protocol ? m.protocol.replace(/^mesh/, 'Mesh') : '—', m.since ? 'connected ' + ago(m.since) : null),
            stat('Radio', (m.identity && (m.identity.name || m.identity.short)) || 'Name hidden', null),
            stat('Public channels', m.channels.length ? m.channels.map(function (c) { return c.name || ('#' + c.index); }).join(', ') : 'none yet', null),
            m.channel_util !== null ? add(stat('Channel use', m.channel_util + '%', 'airtime on the mesh'), bar(m.channel_util / 100, m.channel_util > 25 ? 'ld-bar-warn' : '')) : null,
            stat('Nodes heard', String(m.nodes.length), null));
        var msgs = panel('Public messages', 'ld-mesh-msgs');
        if (m.messages.length) {
            var ul = el('ul', 'ld-chat');
            m.messages.slice(0, 7).forEach(function (x) {
                add(ul, add(el('li'), add(el('div', 'ld-chat-meta'), el('b', null, x.from || 'unknown'), el('small', null, ago(x.rx_time) + (x.snr !== null ? ' · SNR ' + x.snr + ' dB' : '') + (x.hops !== null ? ' · ' + x.hops + ' hop' + (x.hops === 1 ? '' : 's') : ''))),
                    el('p', null, x.text || '')));
            });
            add(msgs, ul);
        } else add(msgs, empty(m.channels.length ? 'Nothing heard on public channels yet' : 'No channel has been made public', null, 'ld-empty-sm'));
        var nodes = panel('Nodes', 'ld-mesh-nodes');
        if (m.nodes.length) {
            var t = el('ul', 'ld-nodes');
            m.nodes.slice(0, 10).forEach(function (n) {
                var q = n.snr === null ? 0 : clamp((n.snr + 20) / 30, 0, 1);
                add(t, add(el('li'), el('span', 'ld-node-short', n.short || '·'), add(el('span', 'ld-li-main'), el('b', null, n.name || n.short || 'unnamed'), el('small', null, (n.last_heard ? ago(n.last_heard) : '') + (n.hops !== null ? ' · ' + n.hops + ' hop' + (n.hops === 1 ? '' : 's') : ''))),
                    add(el('span', 'ld-signal'), bar(q, q > .6 ? 'ld-bar-ok' : q > .3 ? '' : 'ld-bar-warn'), el('small', null, n.snr !== null ? n.snr + ' dB' : '—'))));
            });
            add(nodes, t);
        } else add(nodes, empty('Node list not shared publicly', null, 'ld-empty-sm'));
        add(s, head, add(el('div', 'ld-mesh-grid'), msgs, nodes), el('p', 'ld-note', 'Receive-only view. The radio\'s own firmware may relay and beacon on its own; that is not controlled from this display.'));
        return s;
    };

    // Environment ---------------------------------------------------------
    R.environment = function () {
        var e = data.environment, s = screenShell('environment');
        var u = '°' + (e.unit === 'F' ? 'F' : 'C');
        var grid = el('div', 'ld-env-grid');
        e.probes.forEach(function (p) {
            var c = panel(null, 'ld-env-card' + (p.state !== 'AVAILABLE' ? ' ld-env-bad' : ''));
            var vals = p.history.map(function (x) { return x[1]; }).filter(function (v) { return v !== null; });
            add(c, add(el('div', 'ld-env-top'), el('span', 'ld-env-label', p.label), el('span', 'ld-env-state', p.state === 'AVAILABLE' ? '' : 'no reading')),
                el('div', 'ld-env-val', p.value !== null ? p.value.toFixed(1) + u : '—'), sparkline(p.history, { minSpan: 1 }),
                el('div', 'ld-env-range', vals.length ? '24 h: ' + Math.min.apply(null, vals).toFixed(1) + '–' + Math.max.apply(null, vals).toFixed(1) + u : 'no history yet'));
            add(grid, c);
        });
        if (e.internal.value !== null) {
            add(grid, add(panel(null, 'ld-env-card ld-env-chip'), add(el('div', 'ld-env-top'), el('span', 'ld-env-label', 'Supervisor chip')), el('div', 'ld-env-val', e.internal.value.toFixed(1) + u), sparkline(e.internal.history, { minSpan: 2 }), el('div', 'ld-env-range', 'ESP32-S3 internal sensor')));
        }
        var l = e.light;
        var lightP = panel(null, 'ld-env-card ld-env-light');
        add(lightP, add(el('div', 'ld-env-top'), el('span', 'ld-env-label', 'Ambient light')),
            el('div', 'ld-env-val', l.available && l.lux !== null ? (l.lux < 10 ? l.lux.toFixed(1) : Math.round(l.lux)) + ' lx' : '—'),
            sparkline(l.history, { minSpan: 5 }), el('div', 'ld-env-range', l.label ? l.label + (l.description ? ' — ' + l.description : '') : 'Sensor not reporting'));
        add(grid, lightP);
        add(s, grid);
        if (!e.probes.length) add(s, el('p', 'ld-note', 'No temperature probes are reporting.'));
        add(s, add(el('div', 'ld-foot'), el('span', 'ld-src', 'Enclosure sensors via the ESP32-S3 supervisor (' + (e.link === 'AVAILABLE' ? 'link OK' : 'link: ' + String(e.link).toLowerCase()) + ') · probes measure air inside the case, not battery cells')));
        return s;
    };

    // System --------------------------------------------------------------
    R.system = function () {
        var y = data.system, s = screenShell('system');
        var pw = y.power;
        var batt = panel('Power', 'ld-sys-power ld-tone-' + pw.tone);
        var pct = pw.percent_estimate;
        var b = el('div', 'ld-batt');
        var fill = el('span', 'ld-batt-fill'); fill.style.width = (pct !== null ? clamp(pct, 0, 100) * 0.76 : 0).toFixed(1) + '%';
        add(b, icon(IC.battery, 'ld-batt-shell'), fill, el('b', 'ld-batt-pct', pct !== null ? '~' + pct + '%' : '—'));
        add(batt, b, el('p', 'ld-sys-primary', (pw.primary || '') + (pw.detail ? ' · ' + pw.detail : '')),
            add(el('div', 'ld-row'), stat('Battery', pw.voltage_v !== null ? pw.voltage_v.toFixed(2) + ' V' : '—', 'measured'), stat('Source', pw.source === 'external' ? 'External' : pw.source === 'battery' ? 'Battery' : '—', 'inferred'),
                stat('Auto-shutdown', pw.autoshutdown.mode || '—', pw.autoshutdown.state)),
            el('p', 'ld-fine', 'Percentage is estimated from battery voltage. Current and runtime are not shown until the battery monitor is calibrated.'));
        var cpu = panel('Processor', 'ld-sys-cpu');
        var t = y.cpu_temp_c;
        add(cpu, ring(t !== null ? clamp((t - 30) / 55, 0, 1) : 0, t !== null ? Math.round(t) + '°C' : '—', 'SoC temperature', t !== null && t > 75 ? 'ld-ring-warn' : ''),
            add(el('div', 'ld-row'), stat('Load', y.load[0] !== null ? y.load[0].toFixed(2) : '—', '1 / 5 / 15 min: ' + y.load.map(function (v) { return v === null ? '—' : v.toFixed(2); }).join(' / ')), stat('Uptime', dur(y.uptime_s))));
        var mem = panel('Memory & storage', 'ld-sys-mem');
        var mt = y.mem.total_kb, ma = y.mem.avail_kb;
        var used = mt ? (mt - ma) / mt : 0;
        var swUsed = y.mem.swap_total_kb ? (y.mem.swap_total_kb - y.mem.swap_free_kb) / y.mem.swap_total_kb : 0;
        add(mem, add(el('div', 'ld-meter'), el('span', null, 'Memory'), el('b', null, bytes(ma * 1024) + ' free of ' + bytes(mt * 1024)), bar(used, used > .85 ? 'ld-bar-warn' : '')),
            add(el('div', 'ld-meter'), el('span', null, 'Compressed swap'), el('b', null, bytes((y.mem.swap_total_kb - y.mem.swap_free_kb) * 1024) + ' used'), bar(swUsed, swUsed > .6 ? 'ld-bar-warn' : '')));
        if (y.disk) add(mem, add(el('div', 'ld-meter'), el('span', null, 'Storage'), el('b', null, bytes(y.disk.free) + ' free of ' + bytes(y.disk.total)), bar(1 - y.disk.free / y.disk.total, '')));
        var net = panel('Visitors & services', 'ld-sys-net');
        add(net, add(el('div', 'ld-row'), stat('Connected now', y.clients !== null ? String(y.clients) : '—', 'devices on PirateBox Wi-Fi'), stat('Last 24 h', y.visitors_24h !== null ? String(y.visitors_24h) : '—', y.peak_24h !== null ? 'peak ' + y.peak_24h + ' at once' : null)));
        var svc = el('ul', 'ld-svc');
        var names = { hostapd: 'Wi-Fi access point', dnsmasq: 'Network (DHCP/DNS)', nginx: 'Web server', 'php8.4-fpm': 'Web pages' };
        Object.keys(y.services).forEach(function (k) { add(svc, add(el('li', 'ld-svc-' + (y.services[k] === true ? 'ok' : y.services[k] === false ? 'bad' : 'unk')), el('span', 'ld-dot'), document.createTextNode(names[k] || k))); });
        add(svc, add(el('li', 'ld-svc-' + (y.oled ? 'ok' : 'unk')), el('span', 'ld-dot'), document.createTextNode('OLED display')));
        var esp = data.environment.link;
        add(svc, add(el('li', 'ld-svc-' + (esp === 'AVAILABLE' ? 'ok' : 'bad')), el('span', 'ld-dot'), document.createTextNode('Hardware supervisor')));
        add(net, svc);
        var supply = y.undervoltage_now ? ['bad', 'Undervoltage right now'] : y.undervoltage_since_boot ? ['warn', 'Brief supply dips since boot'] : y.throttled === '0x0' ? ['ok', 'Supply voltage normal'] : ['unk', 'Supply status unknown'];
        add(net, add(el('p', 'ld-supply ld-tone-' + supply[0]), el('span', 'ld-dot'), document.createTextNode(supply[1] + (y.throttled ? ' (' + y.throttled + ')' : ''))));
        add(s, add(el('div', 'ld-sys-grid'), batt, cpu, mem, net));
        if (!y.helper_fresh) add(s, el('p', 'ld-note ld-tone-warn', 'PirateBox\'s status report is out of date; readings may be old.'));
        return s;
    };

    // Captain's Log -------------------------------------------------------
    R.captain = function () {
        var c = data.captain, s = screenShell('captain');
        if (!c.available) return add(s, empty('The captain\'s log is closed', 'Progression is not reporting right now.'));
        var head = el('div', 'ld-cap-head');
        add(head, ring(c.progress || 0, 'Lv ' + (c.level || '?'), (c.xp || 0) + ' XP', 'ld-cap-ring'),
            add(el('div', 'ld-cap-id'), el('p', 'ld-kicker', 'The good ship'), el('h1', 'ld-cap-name', c.name || 'PirateBox'), el('p', 'ld-cap-title', c.title || ''),
                add(el('div', 'ld-traits'), Object.keys(c.traits).map(function (k) { return el('span', 'ld-trait', k + ': ' + c.traits[k]); }).reduce(function (f, x) { f.appendChild(x); return f; }, document.createDocumentFragment())),
                c.next_level_at ? add(el('div', 'ld-xp'), bar(c.progress || 0, 'ld-bar-xp'), el('small', null, (c.next_level_at - (c.xp || 0)) + ' XP to level ' + ((c.level || 0) + 1))) : null),
            oledPanel(c));
        var ach = panel('Achievements', 'ld-cap-ach');
        var got = c.achievements.filter(function (a) { return a.unlocked_at; }).length;
        add(ach, el('p', 'ld-kicker', got + ' of ' + c.achievements.length + ' earned'));
        var grid = el('ul', 'ld-ach');
        c.achievements.slice().sort(function (a, b) { return (b.unlocked_at || 0) - (a.unlocked_at || 0); }).slice(0, 12).forEach(function (a) {
            var li = add(el('li', a.unlocked_at ? 'ld-ach-on' : 'ld-ach-off'), el('span', 'ld-ach-medal', a.unlocked_at ? '★' : '☆'), add(el('span', 'ld-li-main'), el('b', null, a.name), el('small', null, a.unlocked_at ? 'earned ' + fmtTime(a.unlocked_at, { month: 'short', day: 'numeric', hour: undefined, minute: undefined }) : a.description)));
            li.title = a.description || '';
            add(grid, li);
        });
        add(ach, grid);
        var log = panel('Ship\'s log', 'ld-cap-log');
        var ol = el('ol', 'ld-timeline');
        c.history.slice(0, 6).forEach(function (h) { add(ol, add(el('li', 'ld-tl-' + (h.kind || 'x')), el('small', null, h.ts ? fmtTime(h.ts, { month: 'short', day: 'numeric', hour: undefined, minute: undefined }) : ''), el('b', null, h.label || ''))); });
        add(log, ol);
        var st = c.stats, stats = el('div', 'ld-row ld-cap-stats');
        if (st.lifetime_uptime_seconds) add(stats, stat('Time at sea', dur(st.lifetime_uptime_seconds)));
        if (st.total_client_encounters !== undefined) add(stats, stat('Visitors welcomed', String(st.total_client_encounters)));
        if (st.boots_observed !== undefined) add(stats, stat('Voyages', String(st.boots_observed), 'power-ups'));
        if (st.rare_events_witnessed !== undefined) add(stats, stat('Rare sightings', String(st.rare_events_witnessed)));
        if (data.fieldsync.sessions) add(stats, stat('Word from shore', String(data.fieldsync.sessions_complete || 0), 'complete syncs'));
        add(log, stats);
        add(s, head, add(el('div', 'ld-cap-grid'), ach, log));
        return s;
    };
    function mood(c) {
        var h = new Date(now() * 1000).getHours();
        var y = data.system, lines = [];
        if (data.meta.emergency) return 'ALL HANDS. STANDING WATCH.';
        if (y.power.source === 'battery') lines.push('RUNNING ON RESERVES.', 'SAILS TRIMMED. ON BATTERY.');
        if ((data.fieldsync.summary || {}).state === 'syncing') return 'TAKING ON FRESH NEWS.';
        if (y.clients) lines.push(y.clients === 1 ? 'ONE GUEST ABOARD. AHOY!' : y.clients + ' GUESTS ABOARD!', 'THE DECK IS LIVELY.');
        if (h < 5 || h >= 23) lines.push('QUIET NIGHT WATCH.', 'STARS ARE OUT.', 'NIGHT OWL MODE.');
        else if (h < 10) lines.push('MORNING TIDE. COFFEE?', 'DAWN PATROL.');
        else lines.push('STEADY AS SHE GOES.', 'ALL QUIET ON DECK.', 'CHARTS IN ORDER.');
        if (c.history[0] && now() - c.history[0].ts < 86400) lines.push('NEW ENTRY: ' + String(c.history[0].label || '').toUpperCase().slice(0, 18));
        return lines[Math.floor(now() / 30) % lines.length];
    }
    function oledPanel(c) {
        var o = el('div', 'ld-oled');
        o.setAttribute('aria-label', 'OLED display replica');
        add(o, el('div', 'ld-oled-l1', (c.name || 'PIRATEBOX').toUpperCase().slice(0, 21)),
            el('div', 'ld-oled-l2', 'LV' + (c.level || '?') + ' ' + (c.title || '').toUpperCase().slice(0, 16)),
            el('div', 'ld-oled-l3', mood(c)),
            el('div', 'ld-oled-l4', '[' + new Array(Math.round((c.progress || 0) * 16) + 1).join('#') + new Array(17 - Math.round((c.progress || 0) * 16)).join('.') + ']'));
        return add(el('figure', 'ld-oled-wrap'), o, el('figcaption', null, 'as on the box'));
    }

    // FieldSync -----------------------------------------------------------
    R.fieldsync = function () {
        var f = data.fieldsync, s = screenShell('fieldsync');
        var sum = f.summary;
        var online = f.uplink === 'internet', syncing = sum.state === 'syncing';
        var pipe = el('div', 'ld-fs-pipe ld-fs-' + (syncing ? 'sync' : online ? 'online' : 'offline'));
        var node = function (name, sub, cls, svg) { return add(el('div', 'ld-fs-node ' + cls), icon(svg, 'ld-fs-ico'), el('b', null, name), el('small', null, sub)); };
        add(pipe, node('Internet', online ? 'reachable' : f.uplink === 'captive' ? 'login page' : f.uplink && f.uplink !== 'no_link' ? 'cable, no internet' : 'not connected', 'ld-fs-net', IC.globe),
            el('div', 'ld-fs-link ld-fs-link1'),
            node('PirateBox', syncing && f.session ? 'syncing ' + f.session.done + '/' + f.session.total : online ? 'connected' : 'offline', 'ld-fs-box', IC.sat),
            el('div', 'ld-fs-link ld-fs-link2'),
            node('Offline cache', f.last_success ? 'saved ' + ago(f.last_success) : 'empty', 'ld-fs-cache', IC.cloud));
        add(s, add(el('div', 'ld-fs-status ld-tone-' + sum.tone), el('h1', null, sum.text), el('p', null, sum.detail)), pipe);
        if (syncing && f.session) add(s, add(el('div', 'ld-fs-prog'), bar(f.session.total ? f.session.done / f.session.total : 0, 'ld-bar-xp'), el('small', null, f.session.current ? 'now: ' + f.session.current : '')));
        var grid = el('ul', 'ld-fs-sources');
        f.providers.forEach(function (p) {
            var age = p.age_s, frac = p.class === 'never' ? 0 : clamp(1 - (age || 0) / 86400, 0.04, 1);
            add(grid, add(el('li', 'ld-fs-src ld-fresh-' + p.class), add(el('div', 'ld-fs-src-top'), el('b', null, p.name), p.official ? el('span', 'ld-off', 'official') : null),
                bar(frac, 'ld-bar-' + p.class), el('small', null, p.class === 'never' ? (p.unavailable ? 'unavailable' : 'not downloaded') : (agoS(age) + (p.failing ? ' · retrying' : '')))));
        });
        add(s, grid);
        add(s, add(el('div', 'ld-foot'), el('span', 'ld-src', (f.sessions_complete || 0) + ' complete sync sessions' + (f.offline_since ? ' · offline since ' + fmtTime(f.offline_since, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) : '') + ' · Offline first. Internet enhanced. Never internet dependent.')));
        return s;
    };

    // Atlas ---------------------------------------------------------------
    R.atlas = function () {
        var s = screenShell('atlas');
        var m = pickMap();
        if (!m) { add(s, empty(maps ? 'No map images available' : 'Unrolling the charts…', null)); return s; }
        var frame = el('figure', 'ld-atlas-frame');
        var img = new Image();
        img.alt = m.t || 'Map';
        img.decoding = 'async';
        img.className = 'ld-atlas-img';
        img.onerror = function () { frame.classList.add('ld-atlas-missing'); };
        img.onload = function () { frame.classList.add('ld-atlas-ready'); };
        img.src = m.u;
        var cap = el('figcaption', 'ld-atlas-cap');
        add(cap, el('span', 'ld-kicker', [m.g, m.k && m.k.replace(/-/g, ' '), m.y].filter(Boolean).join(' · ')), el('h2', null, m.t), el('small', null, (m.c || '') + (m.l ? ' · ' + m.l : '')));
        add(frame, img, cap);
        add(s, frame);
        return s;
    };
    function loadMaps() {
        if (maps || mapsLoading) return;
        mapsLoading = true;
        fetch('?fetch=maps', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (j) {
            maps = j.maps || [];
            if (current === 'atlas') show('atlas', { refresh: true });
        })
            .catch(function () { }).then(function () { mapsLoading = false; });
    }
    function pickMap() {
        if (!maps || !maps.length) return null;
        var L = (data && data.meta.location) || {};
        var local = [L.subdivision, L.city, L.region, L.country].filter(Boolean).map(function (x) { return String(x).toLowerCase(); });
        var total = 0, w = maps.map(function (m) {
            if (recentMaps.indexOf(m.id) !== -1) return 0;
            var t = ((m.t || '') + ' ' + (m.p || '')).toLowerCase(), wt = 1;
            if (S.preferLocalMaps) {
                if (local.some(function (x) { return x && t.indexOf(x) !== -1; }) || /pacific northwest/.test(t)) wt = 14;
                else if (m.g === 'United States' || m.g === 'North America') wt = 3;
                else if (m.g === 'World') wt = 4;
            }
            total += wt; return wt;
        });
        if (!total) { recentMaps = []; return maps[Math.floor(Math.random() * maps.length)]; }
        var r = Math.random() * total;
        for (var i = 0; i < maps.length; i++) { r -= w[i]; if (r <= 0) { recentMaps.push(maps[i].id); if (recentMaps.length > 40) recentMaps.shift(); return maps[i]; } }
        return maps[0];
    }

    // ------------------------------------------------------- availability
    function available(name) {
        if (!data) return name === 'clock';
        switch (name) {
            case 'weather': return !!(data.weather.observation || data.weather.periods.length);
            case 'forecast': return data.weather.periods.length > 0;
            case 'world': var w = data.world; return w.quakes.available || w.disasters.available || w.fires.available || w.space.available;
            case 'news': return data.news.some(function (g) { return g.items.length; });
            case 'mesh': return data.mesh.installed;
            case 'environment': return data.environment.probes.length > 0 || data.environment.light.available;
            case 'captain': return data.captain.available;
            case 'fieldsync': return data.fieldsync.installed;
            case 'atlas': return !maps || maps.length > 0;
            default: return true;   // clock, alerts (never hidden: absence must be stated), system
        }
    }

    // ------------------------------------------------------------ rotation
    function buildRotation() {
        var base = S.profile === 'custom' ? S.custom.screens.slice() : PROFILES[S.profile].screens.slice();
        if (!base.length) base = ['clock'];
        // Emergency Mode: official information every other slot (except the Atlas-only profile).
        if (data && data.meta.emergency && S.profile !== 'atlas') {
            var out = [];
            base.filter(function (x) { return x !== 'alerts'; }).forEach(function (x) { out.push('alerts', x); });
            base = out.length ? out : ['alerts'];
        }
        rotation = base;
        if (S.profile === 'atlas' || rotation.indexOf('atlas') !== -1) loadMaps();
    }
    function durationFor(name) {
        if (S.profile === 'custom' && S.custom.durations[name]) return clamp(+S.custom.durations[name], 8, 600) * 1000;
        var d = S.duration;
        if (DEFAULT_DUR[name] && S.duration === defaults.duration) d = DEFAULT_DUR[name];
        return d * 1000;
    }
    function show(name, opts) {
        opts = opts || {};
        tickers.forEach(clearInterval); tickers = [];
        var stage = $('ld-stage');
        var node;
        try { node = (R[name] || R.clock)(); }
        catch (e) { node = add(screenShell(name), empty('This screen could not be drawn', 'It will be skipped until new data arrives.')); if (window.console) console.error(e); }
        node.classList.add('ld-enter');
        var old = stage.firstElementChild;
        if (old && !reducedMotion() && !opts.refresh) {
            old.classList.add('ld-leave');
            setTimeout(function () { if (old.parentNode) old.parentNode.removeChild(old); }, 600);
            stage.appendChild(node);
        } else {
            stage.textContent = '';
            stage.appendChild(node);
        }
        requestAnimationFrame(function () { node.classList.remove('ld-enter'); });
        current = name;
        document.body.setAttribute('data-screen', name);
        $('ld-title').textContent = SCREENS[name].title;
        var pos = rotation.indexOf(name);
        $('ld-pos').textContent = idx >= 0 && rotation.length > 1 ? (idx % rotation.length + 1) + ' / ' + rotation.length : '';
        void pos;
        if (!opts.refresh) {
            curDur = durationFor(name) * (opts.hold ? 2 : 1);
            startedAt = Date.now();
            schedule(curDur);
        }
    }
    function schedule(ms) {
        clearTimeout(timer);
        if (paused) { pausedLeft = ms; return; }
        timer = setTimeout(function () { step(1); }, ms);
        restartProgress(ms);
    }
    function step(dir) {
        if (!rotation.length) buildRotation();
        for (var tries = 0; tries < rotation.length; tries++) {
            idx = (idx + dir + rotation.length) % rotation.length;
            var n = rotation[idx];
            if (!S.skipEmpty || available(n) || rotation.length === 1) { show(n); return; }
        }
        show('clock');
    }
    function goTo(name, opts) {
        var i = rotation.indexOf(name);
        if (i !== -1) idx = i;
        show(name, opts);
    }
    function restartProgress(ms) {
        var bar = $('ld-progress').firstElementChild;
        bar.style.transition = 'none'; bar.style.width = '0%';
        void bar.offsetWidth;
        bar.style.transition = 'width ' + ms + 'ms linear'; bar.style.width = '100%';
    }
    function setPaused(p) {
        paused = p;
        var bar = $('ld-progress').firstElementChild;
        if (p) {
            pausedLeft = Math.max(1000, curDur - (Date.now() - startedAt));
            clearTimeout(timer);
            var w = getComputedStyle(bar).width; bar.style.transition = 'none'; bar.style.width = w;
        } else {
            startedAt = Date.now() - (curDur - pausedLeft);
            schedule(pausedLeft);
        }
        var b = $('ld-pause');
        b.textContent = p ? '\u25B6' : '\u275A\u275A';
        b.setAttribute('aria-label', p ? 'Resume rotation' : 'Pause rotation');
        document.body.classList.toggle('ld-paused', p);
    }

    // ------------------------------------------------------------ priority
    function loadSeen() { try { return JSON.parse(localStorage.getItem(SEEN) || '{}') || {}; } catch (e) { return {}; } }
    function markSeen(k) {
        var t = Date.now();
        seen[k] = t;
        for (var x in seen) if (t - seen[x] > 6 * 3600 * 1000) delete seen[x];   // re-announce after 6 h if still active
        try { localStorage.setItem(SEEN, JSON.stringify(seen)); } catch (e) { }
    }
    function handlePriority() {
        var rib = $('ld-ribbon');
        var items = (data && data.priority) || [];
        var linkStale = data && Date.now() - lastOk > STALE_LINK_MS;
        rib.textContent = '';
        var shown = items.filter(function (p) { return p.kind !== 'fieldsync'; });
        if (linkStale) shown.push({ level: 'warning', kind: 'display', title: 'Display not receiving updates', detail: 'Showing information received ' + ago(dataAt) });
        shown.sort(function (a, b) { var o = { critical: 0, warning: 1, info: 2 }; return o[a.level] - o[b.level]; });
        shown.slice(0, 3).forEach(function (p) {
            var label = { hardware: 'PIRATEBOX', mode: 'MODE', alert: 'OFFICIAL ALERT', display: 'DISPLAY' }[p.kind] || '';
            add(rib, add(el('div', 'ld-rib ld-rib-' + p.level + ' ld-rib-' + p.kind), el('span', 'ld-rib-kind', label), el('b', null, p.title), p.detail ? el('span', 'ld-rib-detail', p.detail) : null));
        });
        rib.hidden = !shown.length;
        document.body.classList.toggle('ld-has-ribbon', !!shown.length);
        document.body.classList.toggle('ld-emergency', !!(data && data.meta.emergency));
        // Interrupt once per new (or changed) item; never for FieldSync.
        for (var i = 0; i < items.length; i++) {
            var p = items[i];
            if (p.kind === 'fieldsync' || p.level === 'info' || seen[p.key]) continue;
            markSeen(p.key);
            if (S.profile === 'atlas' && p.kind !== 'hardware' && p.level !== 'critical') continue;
            goTo(p.kind === 'hardware' ? 'system' : 'alerts', { hold: true });
            break;
        }
    }
    function renderChips() {
        var c = $('ld-chips');
        c.textContent = '';
        if (!data) return;
        var f = data.fieldsync.summary;
        add(c, add(el('span', 'ld-chip ld-tone-' + f.tone + (f.state === 'syncing' ? ' ld-pulse' : '')), el('span', 'ld-chip-k', 'FieldSync'), document.createTextNode(f.text)));
        var pw = data.system.power;
        add(c, add(el('span', 'ld-chip ld-tone-' + pw.tone), el('span', 'ld-chip-k', pw.source === 'battery' ? 'Battery' : 'Power'), document.createTextNode(pw.percent_estimate !== null ? '~' + pw.percent_estimate + '%' : (pw.primary || '—'))));
        if (data.system.clients !== null) add(c, add(el('span', 'ld-chip'), el('span', 'ld-chip-k', 'Aboard'), document.createTextNode(String(data.system.clients))));
        var clk = el('span', 'ld-chip ld-chip-clock');
        add(c, clk);
        var t = function () { clk.textContent = fmtTime(now()); };
        t();
        $('ld-place').textContent = placeName() ? '· ' + placeName() : '';
    }

    // ---------------------------------------------------------------- data
    function poll() {
        if (document.hidden) return;
        fetch('?fetch=data', { cache: 'no-store' }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (j) {
            if (!j || j.schema !== 1) throw new Error('schema');
            var first = !data;
            var modeChanged = data && data.meta.emergency !== j.meta.emergency;
            data = j; dataAt = j.generated_at; lastOk = Date.now();
            serverOffset = j.generated_at - Date.now() / 1000;
            renderChips();
            if (first) { buildRotation(); step(1); }
            else if (modeChanged) { idx = -1; buildRotation(); step(1); }
            else if (current && current !== 'atlas' && current !== 'news' && current !== 'clock') show(current, { refresh: true });
            handlePriority();
        }).catch(function () {
            handlePriority();
            if (!data) $('ld-stage').firstElementChild.querySelector('.ld-boot-text').textContent = 'Waiting for PirateBox…';
        });
    }
    setInterval(poll, POLL_MS);
    setInterval(function () { if (data) { renderChips(); } }, 15000);
    document.addEventListener('visibilitychange', function () {
        if (document.hidden) { if (!paused) { setPaused(true); document.body.dataset.autopaused = '1'; } }
        else { if (document.body.dataset.autopaused) { delete document.body.dataset.autopaused; setPaused(false); } poll(); }
    });

    // ------------------------------------------------------------ controls
    var idleT = null;
    function wake() {
        document.body.classList.add('ld-awake');
        clearTimeout(idleT);
        idleT = setTimeout(function () { if (!$('ld-sheet').hidden) return; document.body.classList.remove('ld-awake'); }, IDLE_HIDE_MS);
    }
    ['mousemove', 'touchstart', 'keydown', 'pointerdown'].forEach(function (ev) { document.addEventListener(ev, wake, { passive: true }); });

    var sel = $('ld-profile');
    Object.keys(PROFILES).forEach(function (k) { var o = el('option', null, PROFILES[k].label); o.value = k; sel.appendChild(o); });
    sel.value = S.profile;
    sel.addEventListener('change', function () { S.profile = sel.value; save(); idx = -1; buildRotation(); step(1); });

    $('ld-controls').addEventListener('click', function (e) {
        var b = e.target.closest('button'); if (!b) return;
        var a = b.getAttribute('data-act');
        if (a === 'prev') step(-1);
        else if (a === 'next') step(1);
        else if (a === 'pause') setPaused(!paused);
        else if (a === 'screens') openScreens();
        else if (a === 'settings') openSettings();
        else if (a === 'fullscreen') toggleFs();
    });
    function toggleFs() {
        var d = document;
        if (d.fullscreenElement || d.webkitFullscreenElement) (d.exitFullscreen || d.webkitExitFullscreen).call(d);
        else { var r = d.documentElement, f = r.requestFullscreen || r.webkitRequestFullscreen; if (f) { var pr = f.call(r); if (pr && pr.catch) pr.catch(function () { }); } }
    }
    document.addEventListener('keydown', function (e) {
        if (e.target && /INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) { if (e.key === 'Escape') closeSheet(); return; }
        var k = e.key;
        if (k === 'ArrowRight' || k === 'PageDown') { step(1); e.preventDefault(); }
        else if (k === 'ArrowLeft' || k === 'PageUp') { step(-1); e.preventDefault(); }
        else if (k === ' ' || k === 'p' || k === 'P') { setPaused(!paused); e.preventDefault(); }
        else if (k === 'f' || k === 'F') toggleFs();
        else if (k === 's' || k === 'S') openSettings();
        else if (k === 'm' || k === 'M') openScreens();
        else if (k === 'Escape') closeSheet();
        else if (k === 'h' || k === 'H') location.href = '/';
        else if (/^[0-9]$/.test(k)) { var n = k === '0' ? 9 : +k - 1; if (rotation[n]) { idx = n; show(rotation[n]); } }
    });
    // Swipe on touch screens.
    var tx = null;
    document.addEventListener('touchstart', function (e) { tx = e.touches[0].clientX; }, { passive: true });
    document.addEventListener('touchend', function (e) {
        if (tx === null || !$('ld-sheet').hidden) return;
        var dx = e.changedTouches[0].clientX - tx; tx = null;
        if (Math.abs(dx) > 70) step(dx < 0 ? 1 : -1);
    }, { passive: true });

    // Sheets: screen picker + settings ----------------------------------
    function closeSheet() { var sh = $('ld-sheet'); sh.hidden = true; sh.textContent = ''; wake(); }
    function sheet(title) {
        var sh = $('ld-sheet'); sh.textContent = ''; sh.hidden = false;
        var box = el('div', 'ld-sheet-box'); box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', title);
        var close = el('button', 'ld-sheet-close', '✕'); close.type = 'button'; close.setAttribute('aria-label', 'Close'); close.onclick = closeSheet;
        add(sh, add(box, add(el('div', 'ld-sheet-head'), el('h2', null, title), close)));
        sh.onclick = function (e) { if (e.target === sh) closeSheet(); };
        return box;
    }
    function openScreens() {
        var box = sheet('Screens');
        var g = el('div', 'ld-pick');
        ORDER.forEach(function (n) {
            var b = el('button', 'ld-pick-b' + (available(n) ? '' : ' ld-pick-empty')); b.type = 'button';
            add(b, el('span', 'ld-pick-i', SCREENS[n].icon), el('span', null, SCREENS[n].title), available(n) ? null : el('small', null, 'no information yet'));
            b.onclick = function () { closeSheet(); goTo(n); };
            add(g, b);
        });
        add(box, g, el('p', 'ld-fine', 'Keys: ← → change screen · Space pause · F fullscreen · S settings · M screens · 1–9 jump · H exit. Swipe on touch screens.'));
        box.querySelector('button.ld-pick-b').focus();
    }
    function openSettings() {
        var box = sheet('Display settings');
        var form = el('div', 'ld-form');
        var row = function (label, ctl, hint) { return add(el('label', 'ld-field'), el('span', null, label), ctl, hint ? el('small', null, hint) : null); };
        var chk = function (key) { var c = el('input'); c.type = 'checkbox'; c.checked = !!S[key]; c.onchange = function () { S[key] = c.checked; save(); applyPrefs(); }; return c; };
        var prof = el('select');
        Object.keys(PROFILES).forEach(function (k) { var o = el('option', null, PROFILES[k].label); o.value = k; prof.appendChild(o); });
        prof.value = S.profile;
        prof.onchange = function () { S.profile = prof.value; sel.value = S.profile; save(); idx = -1; buildRotation(); step(1); openSettings(); };
        var durI = el('input'); durI.type = 'number'; durI.min = 8; durI.max = 300; durI.value = S.duration;
        durI.onchange = function () { S.duration = clamp(+durI.value || 20, 8, 300); save(); };
        var th = el('select');
        var o0 = el('option', null, 'Same as this device\'s PirateBox theme'); o0.value = ''; th.appendChild(o0);
        (window.PIRATEBOX_THEMES || []).forEach(function (t) { var o = el('option', null, t); o.value = t; th.appendChild(o); });
        th.value = S.theme || '';
        th.onchange = function () {
            S.theme = th.value; save();
            var t = S.theme || (function () { try { return localStorage.getItem('piratebox_theme'); } catch (e) { return null; } })();
            if (t && t !== 'default') document.documentElement.setAttribute('data-theme', t); else document.documentElement.removeAttribute('data-theme');
            show(current, { refresh: true });
        };
        var mot = el('input'); mot.type = 'checkbox'; mot.checked = document.documentElement.getAttribute('data-motion') !== 'off';
        mot.onchange = function () {
            try { if (mot.checked) localStorage.removeItem('piratebox_motion'); else localStorage.setItem('piratebox_motion', 'off'); } catch (e) { }
            if (mot.checked) document.documentElement.removeAttribute('data-motion'); else document.documentElement.setAttribute('data-motion', 'off');
        };
        add(form, row('Profile', prof), row('Seconds per screen', durI, 'Atlas, news and alerts get a little longer by default.'), row('Theme on this display', th),
            row('Theme animations', mot, 'Shared with the rest of PirateBox on this device. Reduced-motion settings always win.'),
            row('Show progress bar', chk('showProgress')), row('Show screen title and position', chk('showTitle')),
            row('Skip screens with no information', chk('skipEmpty'), 'Emergency Watch is never skipped.'),
            row('24-hour clock', chk('clock24')), row('Prefer maps of this area', chk('preferLocalMaps')));
        add(box, form);
        if (S.profile === 'custom') {
            var cu = el('fieldset', 'ld-custom'); add(cu, el('legend', null, 'Custom rotation'));
            ORDER.forEach(function (n) {
                var c = el('input'); c.type = 'checkbox'; c.checked = S.custom.screens.indexOf(n) !== -1;
                var d = el('input'); d.type = 'number'; d.min = 8; d.max = 600; d.placeholder = String(S.duration); d.value = S.custom.durations[n] || '';
                c.onchange = function () { S.custom.screens = ORDER.filter(function (x) { return x === n ? c.checked : S.custom.screens.indexOf(x) !== -1; }); save(); buildRotation(); };
                d.onchange = function () { if (+d.value) S.custom.durations[n] = clamp(+d.value, 8, 600); else delete S.custom.durations[n]; save(); };
                add(cu, add(el('div', 'ld-custom-row'), add(el('label'), c, document.createTextNode(' ' + SCREENS[n].title)), add(el('label', 'ld-custom-d'), d, document.createTextNode(' s'))));
            });
            add(box, cu);
        }
        add(box, el('p', 'ld-fine', 'Settings are saved in this browser only, so each screen can show its own profile and theme. Bookmark ?profile=atlas&theme=mariner&kiosk=1 to start a display directly.'));
        prof.focus();
    }
    function applyPrefs() {
        document.body.classList.toggle('ld-no-progress', !S.showProgress);
        document.body.classList.toggle('ld-no-title', !S.showTitle);
        if (data) renderChips();
    }

    // ---------------------------------------------------------------- start
    applyPrefs();
    if (kiosk) document.body.classList.add('ld-kiosk');
    var startScreen = Q.get('screen');
    poll();
    if (startScreen && SCREENS[startScreen]) {
        var waitStart = setInterval(function () { if (data) { clearInterval(waitStart); goTo(startScreen); } }, 200);
    }
    wake();
})();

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
        regional: { title: 'Regional Watch', icon: '◎' },
        world: { title: 'World Watch', icon: '◍' },
        news: { title: 'News Briefing', icon: '✎' },
        mesh: { title: 'Mesh Watch', icon: '⌁' },
        environment: { title: 'Environment', icon: '♨' },
        navigation: { title: 'Navigation', icon: '⌖' },
        voyage: { title: 'Voyage Computer', icon: '➤' },
        system: { title: 'System Health', icon: '⚙' },
        captain: { title: "Captain's Log", icon: '⚓' },
        fieldsync: { title: 'FieldSync', icon: '⇅' },
        atlas: { title: 'Atlas', icon: '✦' }
    };
    var ORDER = Object.keys(SCREENS);

    var PROFILES = {
        everything: { label: 'Everything', screens: ['clock', 'weather', 'forecast', 'alerts', 'regional', 'world', 'news', 'captain', 'environment', 'voyage', 'navigation', 'system', 'fieldsync', 'mesh', 'atlas'] },
        situation: { label: 'Situation Room', screens: ['weather', 'forecast', 'alerts', 'regional', 'world', 'news', 'clock', 'news'] },
        command: { label: 'Command Center', screens: ['system', 'environment', 'voyage', 'navigation', 'fieldsync', 'mesh', 'regional', 'alerts', 'clock'] },
        emergency: { label: 'Emergency Watch', screens: ['alerts', 'regional', 'weather', 'system', 'mesh', 'alerts', 'forecast', 'fieldsync', 'world'] },
        ambient: { label: 'Ambient', screens: ['clock', 'weather', 'atlas', 'captain', 'forecast', 'atlas', 'environment'] },
        atlas: { label: 'Atlas', screens: ['atlas'] },
        custom: { label: 'Custom', screens: null }
    };
    var DEFAULT_DUR = { atlas: 25, news: 24, alerts: 28, captain: 24, regional: 28, world: 24 };

    // ------------------------------------------------------------- settings
    var defaults = {
        profile: 'everything', duration: 20, theme: '', showProgress: true, showTitle: true,
        skipEmpty: true, clock24: true, preferLocalMaps: true,
        view: 'auto',       // text size: 'auto', 'desktop' (close up, denser) or 'tv' (across the room)
        units: 'site',      // 'site' (PirateBox setting), 'imperial' or 'metric'
        zone: 'local',      // 'local' (configured location) or 'utc'
        custom: { screens: ['clock', 'weather', 'forecast', 'alerts', 'system'], durations: {} }
    };
    // One layout, three text sizes. k scales all text (header and banners too); grow is how far a screen with
    // room to spare may enlarge (grow4k: on 4K-class windows; by: one screen's own limit); low is the size below which rows give way first.
    var VIEWS = {
        auto: { k: 1, grow: 1.15, grow4k: 1, low: 0.8, by: { weather: 1.05, alerts: 1, news: 1.04, captain: 0.92, environment: 1.08, navigation: 1.3, voyage: 1.4 } },
        desktop: { k: 0.88, grow: 1.08, grow4k: 1, low: 0.84, by: { weather: 1, alerts: 1, news: 1, captain: 0.92, navigation: 1.2, voyage: 1.3 } },
        tv: { k: 1, grow: 1.48, grow4k: 1.35, low: 1, by: { navigation: 1.55, voyage: 1.55 } }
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
        if (['site', 'imperial', 'metric'].indexOf(out.units) === -1) out.units = 'site';
        if (out.zone !== 'utc') out.zone = 'local';
        if (!VIEWS[out.view]) out.view = 'auto';
        return out;
    }
    function save() { try { localStorage.setItem(STORE, JSON.stringify(S)); } catch (e) { } }

    var Q = new URLSearchParams(location.search);
    if (Q.get('profile') && PROFILES[Q.get('profile')]) S.profile = Q.get('profile');
    if (VIEWS[Q.get('view')]) S.view = Q.get('view');
    var kiosk = Q.get('kiosk') === '1';

    // --------------------------------------------------------------- state
    var data = null, dataAt = 0, serverOffset = 0, lastOk = 0;
    var maps = null, mapsLoading = false, recentMaps = [];
    var basemap = null, basemapLoading = false;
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
    // Times are always the PirateBox clock in the configured location's zone
    // (or UTC if this display is set to UTC) - never the viewer's own zone.
    function tz() { return S.zone === 'utc' ? 'UTC' : ((data && data.clock && data.clock.tz) || 'UTC'); }
    function zoneLabel() { return S.zone === 'utc' ? 'UTC' : ((data && data.clock && data.clock.tz_abbr) || ''); }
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
        // A time well ahead of the PirateBox clock is a source or clock error -
        // never present it as "just now".
        if (ts - now() > 600) return 'time not certain';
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
    function unit() {
        if (S.units === 'imperial') return 'F';
        if (S.units === 'metric') return 'C';
        return (data && data.meta && data.meta.temp_unit) === 'F' ? 'F' : 'C';
    }
    function imperial() { return unit() === 'F'; }
    // A temperature that arrives in unit u ('C'|'F'), converted for display.
    function tconv(v, u) {
        if (v === null || v === undefined) return null;
        if ((u || 'C') === unit()) return v;
        return unit() === 'F' ? v * 9 / 5 + 32 : (v - 32) * 5 / 9;
    }
    function dist(km) { return km === null || km === undefined ? '—' : imperial() ? Math.round(km * 0.6214) + ' mi' : Math.round(km) + ' km'; }
    function speed(kmh) { return kmh === null || kmh === undefined ? '—' : imperial() ? Math.round(kmh * 0.6214) + ' mph' : Math.round(kmh) + ' km/h'; }
    // NWS wind text ("5 to 10 mph") into the display's units.
    function windText(t) {
        if (!t) return '';
        if (imperial()) return t;
        return String(t).replace(/(\d+)(\s*to\s*(\d+))?\s*mph/g, function (m, a, b, c) { return Math.round(a * 1.609) + (c ? '–' + Math.round(c * 1.609) : '') + ' km/h'; });
    }
    function tempC(c) { var v = tconv(c, 'C'); return v === null ? null : Math.round(v); }
    function tempF(f, u) { var v = tconv(f, u || 'F'); return v === null ? null : Math.round(v); }   // forecast temps arrive in the forecast's own unit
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
    // History chart with readable scale: y labels (top/bottom of the scale),
    // time labels, and line breaks wherever a bucket has no samples.
    // series: { points: [[t, v|null]...], min, max, range_s }
    function chart(series, o) {
        o = o || {};
        var fmt = o.fmt || function (v) { return v.toFixed(1); };
        var wrap = el('div', 'ld-chart ' + (o.cls || ''));
        var pts = (series && series.points) || [];
        var vals = pts.map(function (p) { return p[1]; }).filter(function (v) { return v !== null; });
        if (!vals.length) { add(wrap, el('div', 'ld-chart-none', o.none || 'No history recorded yet')); return wrap; }
        var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
        var span = o.minSpan || 1;
        if (hi - lo < span) { var mid = (hi + lo) / 2; lo = mid - span / 2; hi = mid + span / 2; }
        if (o.floor !== undefined && lo < o.floor) { hi += o.floor - lo; lo = o.floor; }
        var pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
        if (o.floor !== undefined && lo < o.floor) lo = o.floor;
        var W = 300, H = 100;
        var svg = svgEl('svg', { viewBox: '0 0 ' + W + ' ' + H, preserveAspectRatio: 'none', 'aria-hidden': 'true' });
        var t0 = pts[0][0], t1 = pts[pts.length - 1][0];
        var X = function (t) { return (W * (t - t0) / Math.max(1, t1 - t0)).toFixed(1); };
        var Y = function (v) { return (H - H * (v - lo) / (hi - lo)).toFixed(1); };
        [0.25, 0.5, 0.75].forEach(function (f) { add(svg, svgEl('line', { x1: 0, x2: W, y1: H * f, y2: H * f, class: 'ld-chart-grid', 'vector-effect': 'non-scaling-stroke' })); });
        var d = '', fill = '', run = [];
        var flush = function () {
            if (!run.length) return;
            if (run.length === 1) d += 'M' + X(run[0][0]) + ' ' + Y(run[0][1]) + 'h0.01';
            else {
                d += run.map(function (p, i) { return (i ? 'L' : 'M') + X(p[0]) + ' ' + Y(p[1]); }).join('');
                fill += 'M' + X(run[0][0]) + ' ' + H + run.map(function (p) { return 'L' + X(p[0]) + ' ' + Y(p[1]); }).join('') + 'L' + X(run[run.length - 1][0]) + ' ' + H + 'Z';
            }
            run = [];
        };
        pts.forEach(function (p) { if (p[1] === null) flush(); else run.push(p); });
        flush();
        if (fill) add(svg, svgEl('path', { d: fill, class: 'ld-chart-fill' }));
        add(svg, svgEl('path', { d: d, class: 'ld-chart-line', 'vector-effect': 'non-scaling-stroke' }));
        var xs = el('div', 'ld-chart-x');
        var hours = Math.round(((series && series.range_s) || (t1 - t0)) / 3600);
        (o.x || [hours + ' h ago', Math.round(hours / 2) + ' h', 'now']).forEach(function (x) { add(xs, el('span', null, x)); });
        add(wrap, add(el('div', 'ld-chart-plot'), svg,
            el('span', 'ld-chart-y ld-chart-hi', fmt(hi)), el('span', 'ld-chart-y ld-chart-lo', fmt(lo))),
            xs);
        return wrap;
    }
    function trendTxt(perH, fmtDelta) {
        if (perH === null || perH === undefined) return null;
        var a = Math.abs(perH);
        var arrow = a < 0.05 ? '→' : perH > 0 ? '↑' : '↓';
        return arrow + ' ' + (a < 0.05 ? 'steady' : (perH > 0 ? '+' : '−') + fmtDelta(a) + ' per hour');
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
        var date = el('div', 'ld-clock-date'), zone = el('div', 'ld-clock-zone'), other = el('div', 'ld-clock-other');
        add(face, dial, add(el('div', 'ld-clock-center'), add(time), secs));
        add(s, face, add(el('div', 'ld-clock-info'), date, zone, other));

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
            add(s, add(el('p', 'ld-clock-source ld-tone-' + (conf.level === 'synced' || conf.level === 'holdover' || conf.level === 'rtc' ? 'ok' : 'warn')),
                document.createTextNode((conf.label || 'Time source unknown') + (c.sources ? ' · RTC: ' + c.sources.rtc.value.toLowerCase() : c.rtc ? ' · RTC present' : '') + ' · PirateBox\'s clock, not this screen\'s' +
                    (c.tz_source === 'location' ? ' · time zone from the FieldSync location' : c.tz_source === 'default' ? ' · no time zone configured, showing UTC' : ''))));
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
            zone.textContent = S.zone === 'utc' ? 'UTC · Coordinated Universal Time' : (c ? (c.tz_abbr || '') + ' · ' + (c.tz || '') : '') + (placeName() ? ' · ' + placeName() : '');
            var z2 = S.zone === 'utc' ? ((c && c.tz) || 'UTC') : 'UTC';
            var o2 = { hour: '2-digit', minute: '2-digit', timeZone: z2 };
            if (S.clock24) o2.hourCycle = 'h23'; else o2.hour12 = true;
            try {
                // Show the other zone's weekday + date whenever its calendar day differs (e.g. after 16:00 PST it is already tomorrow in UTC).
                var dk = function (zone) { return new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: zone }).format(new Date(t * 1000)); };
                var differs = dk(z2) !== dk(tz());
                other.textContent = (S.zone === 'utc' ? 'Local (' + ((c && c.tz_abbr) || 'local') + ') ' : 'UTC ') + new Intl.DateTimeFormat(undefined, o2).format(new Date(t * 1000)) +
                    (differs ? ' · ' + new Intl.DateTimeFormat(undefined, { weekday: 'short', month: 'short', day: 'numeric', timeZone: z2 }).format(new Date(t * 1000)) : ' · same day');
            } catch (e) { other.textContent = ''; }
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
        var top = el('div', 'ld-wx-top');
        if (o) {
            add(top, add(el('div', 'ld-wx-hero'), icon(wxIcon(o.text, isDaytime()), 'ld-wx-big'),
                add(el('div', 'ld-wx-now'),
                    el('div', 'ld-wx-temp', o.temp_c !== null ? tempC(o.temp_c) + deg() : '—'),
                    el('div', 'ld-wx-text', o.text || 'Conditions not reported'),
                    el('div', 'ld-wx-where', (o.station || w.near || '') + (o.at ? ' · observed ' + fmtTime(o.at) + ' ' + zoneLabel() + ' (' + ago(o.at) + ')' : '')),
                    standInNote(o))));
            var grid = el('div', 'ld-wx-grid');
            add(grid,
                stat('Humidity', o.humidity !== null ? o.humidity + '%' : '—', o.dewpoint_c !== null ? 'dew point ' + tempC(o.dewpoint_c) + deg() : o.humidity === null ? 'not reported' : null),
                windStat(o),
                stat('Pressure', o.pressure_hpa === null ? '—' : imperial() ? (o.pressure_hpa * 0.02953).toFixed(2) + ' inHg' : o.pressure_hpa + ' hPa',
                    o.pressure_hpa === null ? 'not reported' : imperial() ? o.pressure_hpa + ' hPa' : (o.pressure_hpa * 0.02953).toFixed(2) + ' inHg'),
                stat('Visibility', o.visibility_km !== null ? dist(o.visibility_km) : '—', o.visibility_km !== null && o.visibility_km >= 16 ? 'clear (sensor maximum)' : null));
            var p0 = w.periods[0];
            if (p0) add(grid, stat(p0.name || 'Next', p0.temp !== null ? tempF(p0.temp, p0.unit) + deg() : '—', (p0.short || '') + (p0.pop ? ' · ' + p0.pop + '% precip.' : '')));
            add(top, grid);
        } else {
            add(top, empty('No current observation', w.periods.length ? 'The forecast below is from the last download.' : 'Connect PirateBox to the internet once to collect weather.'));
        }
        add(s, top);
        if (w.hourly && w.hourly.length >= 2) add(s, hourlyPanel(w.hourly.slice(0, 24)));
        add(s, add(el('div', 'ld-foot'), freshChip(w.fresh, 'Weather'), el('span', 'ld-src', 'National Weather Service · cached on PirateBox · times ' + zoneLabel())));
        return s;
    };
    // Next hours: temperature line, precipitation-chance bars, icons and
    // local hour labels, all on one time axis.
    function hourlyPanel(hours) {
        var p = panel('Next ' + hours.length + ' hours', 'ld-wx-hourly');
        var temps = hours.map(function (h) { return tempF(h.temp, h.unit); });
        var tv = temps.filter(function (v) { return v !== null; });
        var lo = Math.min.apply(null, tv), hi = Math.max.apply(null, tv);
        var span = imperial() ? 8 : 4;
        if (hi - lo < span) { var m = (hi + lo) / 2; lo = m - span / 2; hi = m + span / 2; }
        // Round the scale to tidy steps so the reference lines carry whole degrees.
        var stepT = (hi - lo) > 20 ? 10 : (hi - lo) > 8 ? 5 : 2;
        lo = Math.floor(lo / stepT) * stepT; hi = Math.ceil(hi / stepT) * stepT;
        if (hi === lo) hi = lo + stepT;
        var n = hours.length, W = 1000, H = 260, top = 46, bot = 150, popTop = 184, popBot = 258;
        var X = function (i) { return (W * (i + 0.5) / n); };
        var Y = function (v) { return bot - (bot - top) * (v - lo) / (hi - lo); };
        var PY = function (pct) { return popBot - (popBot - popTop) * pct / 100; };
        var svg = svgEl('svg', { viewBox: '0 0 ' + W + ' ' + H, preserveAspectRatio: 'none', class: 'ld-hr-svg', 'aria-hidden': 'true' });
        var area = add(el('div', 'ld-hr-area'), svg);
        // Temperature reference lines + labels (left edge).
        var lines = Math.round((hi - lo) / stepT), every = lines > 3 ? 2 : 1;      // labels never closer than a third of the band
        for (var k = 0, v = lo; k <= lines; k++, v += stepT) {
            add(svg, svgEl('line', { x1: 0, x2: W, y1: Y(v), y2: Y(v), class: 'ld-hr-ref', 'vector-effect': 'non-scaling-stroke' }));
            if (k % every) continue;
            var tl = el('span', 'ld-hr-scale', Math.round(v) + '°'); tl.style.top = (100 * Y(v) / H).toFixed(1) + '%'; add(area, tl);
        }
        // Precipitation band: fixed 0-100 % scale, same for every screen.
        [0, 50, 100].forEach(function (pc) {
            add(svg, svgEl('line', { x1: 0, x2: W, y1: PY(pc), y2: PY(pc), class: pc === 0 ? 'ld-hr-base' : 'ld-hr-ref', 'vector-effect': 'non-scaling-stroke' }));
            var pl = el('span', 'ld-hr-scale ld-hr-scale-p', pc + '%'); pl.style.top = (100 * PY(pc) / H).toFixed(1) + '%'; add(area, pl);
        });
        hours.forEach(function (h, i) {
            var bw = W / n * 0.64;
            if (h.pop === null || h.pop === undefined) {
                // Not reported: a hatched stub, never drawn as 0 %.
                add(svg, svgEl('rect', { x: X(i) - bw / 2, width: bw, y: PY(100), height: popBot - PY(100), class: 'ld-hr-pop-na' }));
            } else if (h.pop > 0) {
                add(svg, svgEl('rect', { x: X(i) - bw / 2, width: bw, y: PY(h.pop), height: popBot - PY(h.pop), class: 'ld-hr-pop' }));
            }
        });
        var d = '';
        temps.forEach(function (v, i) { if (v !== null) d += (d ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(v).toFixed(1); });
        add(svg, svgEl('path', { d: d, class: 'ld-hr-line', 'vector-effect': 'non-scaling-stroke' }));
        // Hour, icon, chance and wind sit in their own row below the bars, on the same time axis.
        var cols = el('div', 'ld-hr-cols'), plot = add(el('div', 'ld-hr-plot'), area, cols);
        cols.style.gridTemplateColumns = 'repeat(' + n + ', minmax(0, 1fr))';
        var tickStep = n > 16 ? 3 : 2;
        hours.forEach(function (h, i) {
            if (i % tickStep !== 0) return;
            var x = (100 * (i + 0.5) / n).toFixed(2) + '%';
            if (temps[i] !== null) {
                var lbl = el('div', 'ld-hr-lbl');
                lbl.style.left = x;
                lbl.style.top = (100 * Y(temps[i]) / H).toFixed(1) + '%';
                add(lbl, el('b', 'ld-hr-t', temps[i] + '°'));
                add(area, lbl);
            }
            var night = data.clock.sun && data.clock.sun[0] ? !isDayAt(h.start) : false;
            var col = el('div', 'ld-hr-col');
            col.style.gridColumn = String(i + 1);
            add(col, el('span', 'ld-hr-h', fmtTime(h.start, S.clock24 ? { minute: '2-digit' } : { minute: undefined })), icon(wxIcon(h.short, !night), 'ld-wx-small'),
                el('span', 'ld-hr-p' + (h.pop === null || h.pop === undefined ? ' ld-hr-p-na' : ''), h.pop === null || h.pop === undefined ? 'n/a' : '☂ ' + h.pop + '%'),
                h.wind ? el('span', 'ld-hr-w', windText(h.wind) + (h.wind_dir ? ' ' + h.wind_dir : '')) : null);
            add(cols, col);
        });
        add(p, plot, add(el('div', 'ld-hr-legend'), el('span', 'ld-lg-line', 'temperature ' + deg()), el('span', 'ld-lg-bar', 'chance of precipitation, 0–100 %'),
            hours.some(function (h) { return h.pop === null || h.pop === undefined; }) ? el('span', 'ld-lg-na', 'not reported') : null));
        return p;
    }
    function isDayAt(t) {
        var sun = (data.clock && data.clock.sun) || [];
        for (var i = 0; i < sun.length; i++) {
            if (sun[i] && sun[i].sunrise && t >= sun[i].sunrise - 43200 && t < sun[i].sunrise + 43200) return t >= sun[i].sunrise && t < sun[i].sunset;
        }
        var h = +fmtTime(t, { hour: 'numeric', minute: undefined, hourCycle: 'h23', hour12: undefined }); return h >= 7 && h < 18;
    }
    // A kept or nearby report says what it stands in for, so an older or
    // other-station reading is never taken for the latest one.
    function standInNote(o) {
        if (!o.skipped || (o.basis !== 'earlier' && o.basis !== 'nearby')) return null;
        var sk = o.skipped, when = sk.at ? ' at ' + fmtTime(sk.at) : '';
        return el('div', 'ld-wx-standin', o.basis === 'earlier'
            ? 'The latest report' + when + ' came without measurements; this is the one before it.'
            : (sk.station || 'The usual station') + "'s latest report" + when + ' came without measurements; this is the nearest station with a complete one.');
    }
    function windStat(o) {
        // Missing is "not reported"; only a measured 0 is calm.
        var st = stat('Wind', o.wind_kmh !== null ? speed(o.wind_kmh) : '—',
            o.wind_kmh === null ? 'not reported' : o.wind_kmh ? compass(o.wind_dir) + (o.gust_kmh ? ' · gusts ' + speed(o.gust_kmh) : '') : 'calm');
        if (o.wind_kmh && o.wind_dir !== null) {
            var svg = svgEl('svg', { viewBox: '0 0 40 40', class: 'ld-windrose', 'aria-hidden': 'true' });
            add(svg, svgEl('circle', { cx: 20, cy: 20, r: 17, class: 'ld-windrose-ring' }));
            add(svg, svgEl('path', { d: 'M20 6 L25 24 L20 20 L15 24 Z', class: 'ld-windrose-needle', transform: 'rotate(' + ((o.wind_dir + 180) % 360) + ' 20 20)' }));
            st.appendChild(svg);
        }
        return st;
    }

    // Forecast: one column per calendar day (in the location's zone), with
    // that day's daytime and night periods stacked. Ended periods are
    // already removed by the server.
    R.forecast = function () {
        var w = data.weather, s = screenShell('forecast');
        if (!w.periods.length) return add(s, empty('No forecast downloaded yet', 'PirateBox collects the forecast whenever it has internet access.'));
        var dayKey = function (t) { return fmtTime(t, { year: 'numeric', month: '2-digit', day: '2-digit', hour: undefined, minute: undefined, hour12: undefined, hourCycle: undefined }); };
        var cols = [], byKey = {};
        w.periods.forEach(function (p) {
            // A night period belongs to the evening it starts on.
            var k = dayKey(p.start);
            if (!byKey[k]) { byKey[k] = { key: k, t: p.start, day: null, night: null }; cols.push(byKey[k]); }
            if (p.day) byKey[k].day = p; else byKey[k].night = p;
        });
        var allT = [];
        w.periods.forEach(function (p) { if (p.temp !== null) allT.push(tempF(p.temp, p.unit)); });
        var lo = allT.length ? Math.min.apply(null, allT) : 0, hi = allT.length ? Math.max.apply(null, allT) : 1;
        var row = el('div', 'ld-fc-row');
        cols.slice(0, 7).forEach(function (c, i) {
            var col = el('div', 'ld-fc-col' + (i === 0 ? ' ld-fc-first' : ''));
            var first = c.day || c.night;
            add(col, add(el('div', 'ld-fc-name'), el('b', null, i === 0 ? (first.name || 'Today') : fmtTime(c.t, { weekday: 'short', hour: undefined, minute: undefined })),
                el('small', null, fmtTime(c.t, { month: 'short', day: 'numeric', hour: undefined, minute: undefined }))));
            var tHi = c.day && c.day.temp !== null ? tempF(c.day.temp, c.day.unit) : null;
            var tLo = c.night && c.night.temp !== null ? tempF(c.night.temp, c.night.unit) : null;
            var range = el('div', 'ld-fc-range'), span = el('span');
            var a = tLo !== null ? tLo : tHi, b = tHi !== null ? tHi : tLo;
            span.style.left = ((a - lo) / Math.max(1, hi - lo) * 100).toFixed(1) + '%';
            span.style.right = (100 - (b - lo) / Math.max(1, hi - lo) * 100).toFixed(1) + '%';
            add(range, span);
            add(col, add(el('div', 'ld-fc-temps'), el('b', 'ld-fc-hi', tHi !== null ? tHi + '°' : '—'), el('span', 'ld-fc-lo', tLo !== null ? tLo + '°' : '')), range);
            [['day', c.day], ['night', c.night]].forEach(function (x) {
                var p = x[1], night = x[0] === 'night';
                if (!p) {
                    // Partial day: tonight only (daytime already over) or the
                    // last day (night not issued yet). Say so, don't leave a hole.
                    add(col, el('div', 'ld-fc-part ld-fc-' + x[0] + ' ld-fc-missing', night ? 'Night forecast not issued yet' : (i === 0 ? 'Daytime has ended' : 'No daytime period')));
                    return;
                }
                var na = p.pop === null || p.pop === undefined;
                add(col, add(el('div', 'ld-fc-part ld-fc-' + x[0]),
                    add(el('div', 'ld-fc-part-head'), el('span', 'ld-fc-when', night ? '☾ Night' : '☀ Day'),
                        el('b', 'ld-fc-ptemp' + (night ? ' ld-fc-ptemp-lo' : ''), p.temp !== null ? tempF(p.temp, p.unit) + '°' : '—')),
                    icon(wxIcon(p.short, !night), 'ld-fc-ico'),
                    el('span', 'ld-fc-short', p.short || ''),
                    add(el('div', 'ld-fc-popline'), el('span', 'ld-fc-pop-label' + (na ? ' ld-na' : ''), na ? '☂ n/a' : '☂ ' + p.pop + '%'), bar((p.pop || 0) / 100, 'ld-bar-rain')),
                    p.wind ? el('span', 'ld-fc-wind', '≋ ' + windText(p.wind)) : null));
            });
            add(row, col);
        });
        add(s, row);
        var first = w.periods[0];
        if (first && first.detail) {
            // Official wording is shown as written; say which units it uses when the display uses others.
            var fu = first.unit || 'F', mixed = fu !== unit() || (!imperial() && /mph/.test(first.detail));
            add(s, add(el('blockquote', 'ld-fc-detail'), el('b', null, (first.name || 'Next') + ': '), document.createTextNode(first.detail),
                mixed ? el('span', 'ld-fc-units', 'Official NWS wording · temperatures in °' + fu + (/mph/.test(first.detail) ? ', wind in mph' : '')) : null));
        }
        add(s, add(el('div', 'ld-foot'), freshChip(w.fresh, 'Forecast'),
            el('span', 'ld-src', 'National Weather Service' + (w.near ? ' · ' + w.near : '') + (w.forecast_ends ? ' · forecast runs to ' + fmtTime(w.forecast_ends, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) : '') + ' · ' + zoneLabel())));
        return s;
    };

    // Emergency Watch -----------------------------------------------------
    function alertList() { return data.alerts.active.concat(data.alerts.unknown); }
    R.alerts = function () {
        var a = data.alerts, s = screenShell('alerts');
        var head = add(el('div', 'ld-al-head'), el('span', 'ld-official', 'OFFICIAL ALERTS'), el('span', 'ld-al-scope', placeName() ? 'for ' + placeName() + ' and statewide' : ''));
        add(s, head);
        var list = alertList();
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
        if (x.scope === 'local') c.setAttribute('data-ld-keep', '1');   // never dropped to save space
        add(c, add(el('div', 'ld-alert-top'), el('span', 'ld-alert-sev', x.severity || 'Alert'), x.urgency ? el('span', 'ld-alert-urg', x.urgency) : null,
            // 'state' = from the state-wide feed but not this county's zones -
            // it does NOT mean the whole state is affected; the area line says where.
            el('span', 'ld-alert-scope ld-scope-' + (x.scope === 'local' ? 'local' : 'state'), scopeLabel(x)), x.msg_type && x.msg_type !== 'Alert' ? el('span', 'ld-alert-urg', x.msg_type) : null));
        add(c, el('h2', 'ld-alert-event', x.event || x.title || 'Official alert'));
        // NWS lists affected zones separated by ";" - long lists get summarised here and given in full in the text.
        var areas = (x.area || '').split(/\s*;\s*/).filter(Boolean);
        if (areas.length) {
            add(c, add(el('p', 'ld-alert-area'), el('span', 'ld-alert-area-k', 'Affected area: '),
                document.createTextNode(areas.length > 5 ? areas.slice(0, 5).join(' · ') + ' and ' + (areas.length - 5) + ' more areas' : areas.join(' · '))));
        }
        add(c, el('p', 'ld-alert-when', x.status === 'unknown' ? 'Cannot confirm whether still in effect (clock unverified)'
            : (x.expires ? 'In effect until ' + fmtTime(x.expires, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) + ' ' + zoneLabel() : 'No end time given')));
        // Full official text scrolls slowly inside the card when it doesn't fit.
        var body = el('div', 'ld-alert-body');
        body.setAttribute('data-ld-id', x.id);
        body.setAttribute('role', 'region'); body.setAttribute('tabindex', '0'); body.setAttribute('aria-label', 'Text of ' + (x.event || 'official alert'));
        var inner = el('div', 'ld-alert-scroll');
        if (x.description) add(inner, alertText(x.description));
        if (x.instruction) add(inner, add(el('div', 'ld-alert-sec ld-alert-instr'), el('span', 'ld-alert-h', 'Precautions'), el('p', null, x.instruction)));
        if (areas.length > 3) add(inner, add(el('div', 'ld-alert-sec'), el('span', 'ld-alert-h', 'All areas'), el('p', null, areas.join(' · '))));
        if (x.truncated) add(inner, el('p', 'ld-note', 'This official text is very long; the remainder is on the Situation Room page.'));
        if (x.description || x.instruction) add(c, add(body, inner));
        add(c, el('p', 'ld-alert-src', (x.sender || 'National Weather Service') + (x.published ? ' · issued ' + fmtTime(x.published, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) + ' (' + ago(x.published) + ')' : '')));
        return c;
    }
    function scopeLabel(x) {
        var L = (data.meta && data.meta.location) || {};
        if (x.scope === 'local') return 'THIS AREA' + (L.county ? ' · ' + String(L.county).toUpperCase() : '');
        return 'ELSEWHERE IN ' + String(L.subdivision || 'THE STATE').toUpperCase();
    }
    // NWS products mark their parts as "* WHAT...", "* WHERE...", "* WHEN...",
    // "* IMPACTS...". When (and only when) that pattern is present, show the
    // parts as labelled sections; every word of the original is kept.
    function alertText(desc) {
        var parts = String(desc).split(/\*\s*([A-Z][A-Z /]{2,30}?)\.\.\./);
        var wrap = el('div', 'ld-alert-text');
        if (parts.length < 3) { add(wrap, el('p', 'ld-alert-desc', desc)); return wrap; }
        if (parts[0].trim()) add(wrap, el('p', 'ld-alert-desc', parts[0].trim()));
        for (var i = 1; i + 1 < parts.length; i += 2) {
            var head = parts[i].trim(), txt = parts[i + 1].trim();
            var label = head.charAt(0) + head.slice(1).toLowerCase();
            add(wrap, add(el('div', 'ld-alert-sec ld-alert-sec-' + head.toLowerCase().replace(/[^a-z]+/g, '-')), el('span', 'ld-alert-h', label), el('p', null, txt)));
        }
        return wrap;
    }
    // Official text longer than its card scrolls by itself, at reading speed,
    // and can be scrolled by hand (wheel, touch, scrollbar, keyboard). A card
    // somebody is using is left alone for SCROLL_HOLD, and the rotation waits
    // too. Positions are kept by alert, so new data does not move the text and
    // a long text carries on when the screen next comes round. The timer runs
    // only while a card on screen has more text than it can show.
    var SCROLL_HOLD = 10000, scrollT = null, reading = {};   // alert id -> { y, set, user, rest, end, touch }
    function stopScrollers() { clearInterval(scrollT); scrollT = null; }
    function scrollTo(b, st, y) { st.y = y; b.scrollTop = y; st.set = b.scrollTop; }
    function edges(b, over) {
        b.classList.toggle('ld-up', b.scrollTop > 4);
        b.classList.toggle('ld-down', over - b.scrollTop > 4);
    }
    function someoneReading() {
        for (var k in reading) if (reading[k].touch || Date.now() - reading[k].user < SCROLL_HOLD) return true;
        return false;
    }
    function handled(st) {
        st.user = Date.now(); st.end = false;
        // Do not turn the page on somebody who is reading.
        if (!paused && curDur - (Date.now() - startedAt) < SCROLL_HOLD) { curDur = SCROLL_HOLD * 1.5; startedAt = Date.now(); schedule(curDur); }
    }
    // Once per drawn screen: earlier positions, and what counts as using a card.
    function prepScrollers(node, refresh) {
        stopScrollers();
        Array.prototype.forEach.call(node.querySelectorAll('.ld-alert-body'), function (b) {
            var id = b.getAttribute('data-ld-id'), st = reading[id];
            if (!st) st = reading[id] = { y: 0, set: 0, user: 0, rest: 0, end: false, touch: false, done: false };
            st.touch = false;
            if (!refresh) {
                // A new showing: from the top, or a little before where an unfinished text left off.
                st.y = st.done ? 0 : Math.max(0, st.y - b.clientHeight / 3);
                st.end = st.done = false; st.user = 0; st.rest = Date.now() + 4000;
            }
            scrollTo(b, st, st.y);
            var use = function () { handled(st); };
            b.addEventListener('wheel', use, { passive: true });
            b.addEventListener('pointerdown', use);
            b.addEventListener('touchstart', function () { st.touch = true; handled(st); }, { passive: true });
            ['touchend', 'touchcancel'].forEach(function (ev) { b.addEventListener(ev, function () { st.touch = false; handled(st); }, { passive: true }); });
            b.addEventListener('scroll', function () {
                if (!b.isConnected) return;
                // Any movement that is not our own: scrollbar, keys, a flick still rolling.
                if (Math.abs(b.scrollTop - st.set) > 1.5) { st.y = st.set = b.scrollTop; handled(st); }
                edges(b, b.scrollHeight - b.clientHeight);
            }, { passive: true });
        });
    }
    function armScrollers(node, ms) {
        stopScrollers();
        if (!node.isConnected) return;
        var list = [];
        Array.prototype.forEach.call(node.querySelectorAll('.ld-alert-body'), function (b) {
            var st = reading[b.getAttribute('data-ld-id')], over = b.scrollHeight - b.clientHeight;
            if (!st || !b.clientHeight) return;
            st.set = b.scrollTop;                                  // a resize may have moved it
            st.y = Math.min(st.y, Math.max(0, over));
            edges(b, over);
            if (over <= 4) return;
            // Through once in the time shown, but never faster than can be read.
            var line = (parseFloat(getComputedStyle(b).fontSize) || 16) * 1.35;
            list.push({ b: b, st: st, over: over, v: clamp(over / (ms * 0.75), line * 0.0003, line * 0.0006) });   // px per ms
        });
        if (!list.length || reducedMotion()) return;
        var last = Date.now();
        scrollT = setInterval(function () {
            var t = Date.now(), dt = Math.min(100, t - last);
            last = t;
            list.forEach(function (c) {
                var st = c.st;
                if (st.touch || t - st.user < SCROLL_HOLD || t < st.rest) return;
                if (st.end) { st.end = false; st.rest = t + 4000; scrollTo(c.b, st, 0); return; }
                var y = Math.min(c.over, st.y + c.v * dt);
                if (y >= c.over) { st.end = st.done = true; st.rest = t + 6000; }
                scrollTo(c.b, st, y);
            });
        }, 40);
    }

    // ------------------------------------------------------------- fitting
    // Every screen is sized to the space it really has, not to the window:
    // browser chrome, alert banners and theme scenery all take some of it.
    // Runs when a screen is drawn, when the stage changes size (window,
    // fullscreen, banners) and when fonts arrive - never on a timer.
    //  1. the largest text size at which nothing is cut off (sparse screens
    //     grow; how much is set by the viewing preference, VIEWS above);
    //  2. still too much at the preference's lower size: drop secondary lines (.ld-tight);
    //  3. then whole rows from the longest list, counted as "+N more";
    //  4. only then smaller text, down to FIT_MIN.
    // Room left at the chosen size goes to optional detail (.ld-extra), if all of it fits.
    var FIT_MIN = 0.6, FIT_STEP = 0.04;
    var FIT_BOXES = '.ld-panel,.ld-list,.ld-w-grid,.ld-rg-grid,.ld-rg-side,.ld-fc-row,.ld-fc-col,.ld-fc-part,.ld-al-list,.ld-alert,' +
        '.ld-cap-grid,.ld-sys-grid,.ld-env-grid,.ld-mesh-grid,.ld-nav-grid,.ld-trip-main,.ld-trip-inst,.ld-wx-top';
    var FIT_SOFT = '.ld-nodes,.ld-li-main b,.ld-li-main small,.ld-env-id,.ld-env-id b,.ld-order b,.ld-order small';
    var fitted = {};   // screen name -> last result, so a data refresh does not change the text size
    function fit(node, name, refresh) {
        if (!node || !node.clientHeight) return;
        var h = node.clientHeight, win = window.innerHeight, small = window.matchMedia('(orientation: portrait), (max-width: 900px)').matches;
        // Header and footer normally leave 92 % of the window; with less, vertical sizes shrink along.
        node.style.setProperty('--ld-vh', Math.min(win, h / 0.92) / 100 + 'px');
        node.style.fontSize = '';
        node.classList.remove('ld-tight');
        node.classList.remove('ld-roomy');
        Array.prototype.forEach.call(node.querySelectorAll('[data-ld-hidden]'), function (x) { x.style.display = ''; x.removeAttribute('data-ld-hidden'); });
        Array.prototype.forEach.call(node.querySelectorAll('.ld-more'), function (x) { x.parentNode.removeChild(x); });
        Array.prototype.forEach.call(node.querySelectorAll('[data-ld-note]'), function (x) { x.textContent = x.getAttribute('data-ld-note'); });
        if (name === 'atlas') return;                    // the map image already scales itself
        var base = parseFloat(getComputedStyle(node).fontSize) || 16;
        var view = VIEWS[S.view];
        var max = small ? 1 : view.by[name] || (win >= 1800 ? view.grow4k : view.grow), top = Math.min(1, max);
        var min = Math.min(1, Math.max(FIT_MIN, 10.5 / base)), low = Math.max(view.low, min);
        var boxes = [node].concat(Array.prototype.slice.call(node.querySelectorAll(FIT_BOXES)));
        var soft = Array.prototype.slice.call(node.querySelectorAll(FIT_SOFT));
        var size = 1;
        function set(v) { size = v; node.style.fontSize = (base * v).toFixed(2) + 'px'; }
        function over(b) {
            if (b.scrollHeight - b.clientHeight > 2) return true;
            return b === node && !!b.firstElementChild && b.firstElementChild.offsetTop < -2;   // centred content spills upwards too
        }
        function hard() { return boxes.some(over); }
        function cut() { return soft.filter(function (b) { return b.scrollWidth - b.clientWidth > 2; }).length; }
        // Largest size in [a, b] that fits; a if none does.
        function best(a, b, ok) {
            var lo = 0, hi = Math.round((b - a) / FIT_STEP);
            while (lo < hi) { var m = Math.ceil((lo + hi) / 2); set(a + m * FIT_STEP); if (ok()) lo = m; else hi = m - 1; }
            set(a + lo * FIT_STEP);
        }
        var fits = function () { return !hard(); };
        var key = [S.view, window.innerWidth, win, h].join('x'), last = fitted[name];
        if (refresh && last && last.key === key) {
            node.classList.toggle('ld-tight', last.tight);
            node.classList.toggle('ld-roomy', last.roomy);
            set(last.size);
            if (fits()) return;
            node.classList.remove('ld-tight');
            node.classList.remove('ld-roomy');
        }
        set(top);
        if (fits()) {
            // Grow only while no name loses letters and no row drops out.
            var was = cut();
            if (max > top) best(top, max, function () { return fits() && cut() <= was; });
        } else {
            best(low, top, fits);
            if (!fits()) { node.classList.add('ld-tight'); best(low, top, fits); }
            if (!fits()) { for (var i = 0; i < 30 && !fits() && dropRow(node, boxes.filter(over)); i++) { /* one row at a time */ } }
            if (!fits()) best(min, low, fits);
        }
        var roomy = size >= top && node.querySelectorAll('.ld-extra').length > 0;
        if (roomy) {
            node.classList.add('ld-roomy');
            if (!fits()) { node.classList.remove('ld-roomy'); roomy = false; }
        }
        fitted[name] = { key: key, size: size, tight: node.classList.contains('ld-tight'), roomy: roomy };
    }
    // Hide the last row of the longest list in an overflowing box and count it.
    // Official alerts for this area are never dropped.
    function dropRow(node, boxes) {
        function pick(root) {
            var lists = [], found = null;
            Array.prototype.forEach.call(root.querySelectorAll('li,.ld-rg-alert,.ld-alert'), function (r) {
                if (r.offsetParent === null || r.closest('.ld-nodes,.ld-svc,.ld-ap-checks,.ld-mesh-radios,.ld-rg-local,[data-ld-keep]')) return;
                var e = lists.filter(function (l) { return l.p === r.parentNode; })[0];
                if (!e) lists.push(e = { p: r.parentNode, rows: [] });
                e.rows.push(r);
            });
            lists.forEach(function (l) { if (l.rows.length > 1 && (!found || l.rows.length > found.rows.length)) found = l; });
            return found;
        }
        var list = null;
        for (var i = boxes.length - 1; i >= 0 && !list; i--) list = pick(boxes[i]);
        if (!list) list = pick(node);
        if (!list) return false;
        var row = list.rows[list.rows.length - 1];
        row.style.display = 'none';
        row.setAttribute('data-ld-hidden', '1');
        var holder = list.p.closest('.ld-panel') || node;
        var n = holder.querySelectorAll('[data-ld-hidden]').length;
        var note = Array.prototype.filter.call(holder.querySelectorAll('.ld-note'), function (x) { return !x.classList.contains('ld-more') && /^\+ ?\d+ more/.test(x.textContent); })[0];
        if (note) {
            if (!note.getAttribute('data-ld-note')) note.setAttribute('data-ld-note', note.textContent);
            note.textContent = note.getAttribute('data-ld-note').replace(/\d+/, function (d) { return +d + n; });
        } else {
            var more = holder.querySelector('.ld-more'), head = holder.querySelector('.ld-panel-title, .ld-news-level');
            if (!more && head) head.appendChild(more = el('span', 'ld-more'));
            if (!more) holder.insertBefore(more = el('p', 'ld-note ld-more'), list.p.parentNode === holder ? list.p.nextSibling : null);
            more.textContent = (more.tagName === 'P' ? '+' : ' · +') + n + ' more';
        }
        return true;
    }
    var fitTimer = null;
    function refit() {
        clearTimeout(fitTimer);
        fitTimer = setTimeout(function () {
            var node = $('ld-stage').querySelector('.ld-screen:not(.ld-leave):not(.ld-boot)');
            if (!node || !current) return;
            fit(node, current);
            armScrollers(node, Math.max(4000, curDur - (Date.now() - startedAt)));
        }, 120);
    }
    if (window.ResizeObserver) new ResizeObserver(refit).observe($('ld-stage'));
    else window.addEventListener('resize', refit);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(refit);

    // World Watch ---------------------------------------------------------
    R.world = function () {
        var w = data.world, s = screenShell('world');
        loadBasemap();
        var map = worldPlot(w);
        var q = panel('Earthquakes · past day', 'ld-w-quakes');
        if (w.quakes.items.length) {
            var ul = el('ul', 'ld-list');
            w.quakes.items.slice(0, 4).forEach(function (x, i) {
                add(ul, add(el('li', 'ld-li'), el('span', 'ld-mag ld-mag-' + (x.mag >= 6 ? 'hi' : x.mag >= 4.5 ? 'mid' : 'lo'), x.mag !== null ? x.mag.toFixed(1) : '?'),
                    add(el('span', 'ld-li-main'), el('b', null, (i < 3 ? (i + 1) + '. ' : '') + (x.place || 'Unknown location')),
                        el('small', null, (x.published ? fmtTime(x.published, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) + ' · ' : '') + ago(x.published) + (x.depth_km !== null ? ' · ' + dist(x.depth_km) + ' deep' : '') + (x.dist_km !== null && x.dist_km < 1500 ? ' · ' + dist(x.dist_km) + ' away' : '') + (x.tsunami ? ' · tsunami flag' : '')))));
            });
            add(q, el('p', 'ld-kicker', w.quakes.count + ' recorded at M2.5+ · numbers match the map'), ul);
        } else add(q, empty(w.quakes.available ? 'No earthquakes M2.5+ in the downloaded day' : 'Not downloaded yet', null, 'ld-empty-sm'));
        add(q, freshChip(w.quakes.fresh));

        var g = panel('Global disasters · GDACS', 'ld-w-gdacs');
        if (w.disasters.items.length) {
            var ul2 = el('ul', 'ld-list');
            w.disasters.items.slice(0, 3).forEach(function (x) {
                add(ul2, add(el('li', 'ld-li'), el('span', 'ld-dia ld-lvl-' + (x.level || 'x').toLowerCase(), ''),
                    add(el('span', 'ld-li-main'), el('b', null, x.title || x.kind), el('small', null, (x.level ? x.level + ' alert · ' : '') + (x.detail || '') + (x.published ? ' · ' + ago(x.published) : '')))));
            });
            add(g, el('p', 'ld-kicker', w.disasters.count + ' current events'), ul2);
        } else add(g, empty(w.disasters.available ? 'No current GDACS events' : 'Not downloaded yet', null, 'ld-empty-sm'));
        add(g, freshChip(w.disasters.fresh));

        var f = panel('Wildfires · ' + ((data.meta.location && data.meta.location.subdivision) || 'state'), 'ld-w-fires');
        if (w.fires.items.length) {
            add(f, el('p', 'ld-kicker', (w.fires.active_count || 0) + ' active · ' + (w.fires.count - (w.fires.active_count || 0)) + ' contained or not recently updated this season'));
            var ul3 = el('ul', 'ld-list');
            w.fires.items.slice(0, 3).forEach(function (x) { add(ul3, fireLi(x)); });
            add(f, ul3);
        } else add(f, empty(w.fires.available ? 'No incidents listed' : 'Not downloaded yet', null, 'ld-empty-sm'));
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
    function fireLi(x, withDist) {
        var st = { active: ['Active', 'ld-fire-active'], quiet: ['Not updated in 3+ days', 'ld-fire-quiet'], contained: ['Contained', 'ld-fire-contained'] }[x.status] || ['', ''];
        return add(el('li', 'ld-li ' + st[1]), icon(IC.fire, 'ld-li-ico'),
            add(el('span', 'ld-li-main'), add(el('b'), document.createTextNode(x.title + ' '), el('span', 'ld-fire-tag', st[0])),
                el('small', null, [x.acres !== null ? x.acres.toLocaleString() + ' acres' : '', x.county ? x.county + ' County' : '',
                    withDist && x.dist_km !== null ? dist(x.dist_km) + ' away' : '', x.updated ? 'updated ' + ago(x.updated) : ''].filter(Boolean).join(' · ')),
                x.contained !== null && x.status !== 'contained' ? add(el('span', 'ld-contain'), bar(x.contained / 100, 'ld-bar-ok'), el('small', null, x.contained + '% contained')) : null));
    }
    // Basemap: Natural Earth (public domain), fetched once per page load and
    // then kept by the browser cache. Same lon/lat coordinates as markers.
    function loadBasemap() {
        if (basemap || basemapLoading) return;
        basemapLoading = true;
        fetch('?fetch=basemap').then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (j) {
            basemap = j;
            if (current === 'world' || current === 'regional') show(current, { refresh: true });
        }).catch(function () { }).then(function () { basemapLoading = false; });
    }
    function worldPlot(w) {
        // World layer units are 0.1 degree: x = lon*10, y = -lat*10.
        var wrap = el('div', 'ld-worldplot');
        // 60 units (6 degrees) of padding each side so markers at the date line
        // are drawn whole; Antarctica below 62 S is left out to give the
        // inhabited world more room (no distortion: same projection).
        var svg = svgEl('svg', { viewBox: '-1860 -840 3720 1460', preserveAspectRatio: 'xMidYMid meet', role: 'img', 'aria-label': 'World map of current earthquakes and disaster alerts' });
        add(svg, svgEl('rect', { x: -1860, y: -900, width: 3720, height: 1800, class: 'ld-plot-bg' }));
        if (basemap && basemap.world) {
            var g = svgEl('g', { class: 'ld-land' });
            basemap.world.countries.forEach(function (d) { add(g, svgEl('path', { d: d, 'vector-effect': 'non-scaling-stroke' })); });
            add(svg, g);
        }
        var gr = svgEl('g', { class: 'ld-graticule' });
        for (var lon = -150; lon <= 150; lon += 30) add(gr, svgEl('line', { x1: lon * 10, y1: -900, x2: lon * 10, y2: 900, 'vector-effect': 'non-scaling-stroke' }));
        for (var lat = -60; lat <= 60; lat += 30) add(gr, svgEl('line', { x1: -1800, y1: -lat * 10, x2: 1800, y2: -lat * 10, class: lat === 0 ? 'ld-equator' : '', 'vector-effect': 'non-scaling-stroke' }));
        add(svg, gr);
        // Cluster markers that would overlap at this scale (within ~4 degrees).
        var marks = [];
        (w.disasters.items || []).forEach(function (x) { if (x.lat !== null && x.lon !== null) marks.push({ k: 'g', x: x.lon * 10, y: -x.lat * 10, lvl: (x.level || 'green').toLowerCase(), w: x.level === 'Red' ? 3 : x.level === 'Orange' ? 2 : 1 }); });
        (w.quakes.items || []).forEach(function (x, i) { if (x.lat !== null && x.lon !== null) marks.push({ k: 'q', x: x.lon * 10, y: -x.lat * 10, mag: x.mag || 3, rank: i }); });
        var groups = [];
        marks.forEach(function (m) {
            for (var i = 0; i < groups.length; i++) {
                var gg = groups[i];
                if (gg.k === m.k && Math.abs(gg.x - m.x) < 40 && Math.abs(gg.y - m.y) < 40) { gg.n++; if ((m.mag || m.w) > (gg.mag || gg.w)) { gg.mag = m.mag; gg.w = m.w; gg.lvl = m.lvl; } if (m.rank !== undefined && (gg.rank === undefined || m.rank < gg.rank)) gg.rank = m.rank; return; }
            }
            m.n = 1; groups.push(m);
        });
        groups.sort(function (a, b) { return (a.k === 'g' ? 0 : 1) - (b.k === 'g' ? 0 : 1); });
        groups.forEach(function (m) {
            if (m.k === 'g') {
                var r = 22 + m.w * 6;
                add(svg, svgEl('path', { d: 'M' + m.x + ' ' + (m.y - r) + 'L' + (m.x + r) + ' ' + m.y + 'L' + m.x + ' ' + (m.y + r) + 'L' + (m.x - r) + ' ' + m.y + 'Z', class: 'ld-pt-gdacs ld-lvl-' + m.lvl, 'vector-effect': 'non-scaling-stroke' }));
            } else {
                add(svg, svgEl('circle', { cx: m.x, cy: m.y, r: Math.max(10, (m.mag - 2) * 9), class: 'ld-pt ld-pt-quake' + (m.mag >= 6 ? ' ld-pt-big' : '') }));
                if (m.rank !== undefined && m.rank < 3) {
                    var lt = svgText(m.x > 1500 ? m.x - 22 : m.x + 22, m.y - 18, String(m.rank + 1), 'ld-pt-label');
                    if (m.x > 1500) lt.setAttribute('text-anchor', 'end');
                    add(svg, lt);
                }
            }
            if (m.n > 1) { var ct = svgText(m.x > 1500 ? m.x - 24 : m.x + 24, m.y + 34, '×' + m.n, 'ld-pt-count'); if (m.x > 1500) ct.setAttribute('text-anchor', 'end'); add(svg, ct); }
        });
        var L = data.meta.location;
        if (L && L.lat !== null && L.lon !== null) {
            add(svg, svgEl('circle', { cx: L.lon * 10, cy: -L.lat * 10, r: 60, class: 'ld-pt-home-ring' }));
            add(svg, svgEl('circle', { cx: L.lon * 10, cy: -L.lat * 10, r: 16, class: 'ld-pt-home' }));
            add(svg, svgText(L.lon * 10 + 30, -L.lat * 10 + 60, (L.city || 'PirateBox'), 'ld-pt-home-label'));
        }
        add(wrap, svg, add(el('div', 'ld-plot-legend'), el('span', 'ld-lg ld-lg-q', 'earthquakes (size = magnitude)'), el('span', 'ld-lg ld-lg-g', 'GDACS disaster alerts (colour = level)'), el('span', 'ld-lg ld-lg-h', 'PirateBox')),
            basemap ? el('div', 'ld-map-credit', 'Basemap: Natural Earth (public domain)') : null);
        return wrap;
    }
    function svgText(x, y, t, cls) { var e = svgEl('text', { x: x, y: y, class: cls }); e.textContent = t; return e; }

    // Regional Watch -------------------------------------------------------
    // A map of the home region from the bundled basemap plus nearby hazards
    // FieldSync already caches, then official alerts split by how close
    // they are: LOCAL (this county's zones), ELSEWHERE IN THE STATE (state feed,
    // not this county - not the whole state), and REGION hazards.
    R.regional = function () {
        var s = screenShell('regional');
        loadBasemap();
        var L = data.meta.location || {}, rg = data.regional || { quakes: { items: [] }, fires: { items: [] }, disasters: [] };
        var mapP = add(el('div', 'ld-rg-map'), regionMap(L, rg));
        var col = el('div', 'ld-rg-side');
        var local = data.alerts.active.concat(data.alerts.unknown).filter(function (a) { return a.scope === 'local'; });
        var state = data.alerts.active.concat(data.alerts.unknown).filter(function (a) { return a.scope !== 'local'; });
        var lp = panel('Local · ' + (L.county || L.city || 'this area'), 'ld-rg-local');
        if (local.length) local.slice(0, 2).forEach(function (a) { add(lp, rgAlert(a)); });
        else add(lp, el('p', 'ld-rg-none', data.alerts.any_data ? 'No active official alerts for this area in the downloaded information.' : 'No alert information downloaded — this does not mean there are none.'));
        var sp = panel('Elsewhere in ' + (L.subdivision || 'the state'), 'ld-rg-state');
        if (state.length) {
            state.slice(0, 3).forEach(function (a) { add(sp, rgAlert(a)); });
            if (state.length > 3) add(sp, el('p', 'ld-note', '+' + (state.length - 3) + ' more on Emergency Watch'));
        } else add(sp, el('p', 'ld-rg-none', data.alerts.any_data ? 'No other active alerts in the state.' : 'Not downloaded yet.'));
        var hz = panel('Region · within ' + dist(rg.radius_km || 400), 'ld-rg-hazards');
        var active = rg.fires.items.filter(function (f) { return f.status === 'active'; });
        var ul = el('ul', 'ld-list');
        active.slice(0, 3).forEach(function (f) { add(ul, fireLi(f, true)); });
        rg.quakes.items.slice(0, 2).forEach(function (x) {
            add(ul, add(el('li', 'ld-li'), el('span', 'ld-mag ld-mag-' + (x.mag >= 4.5 ? 'mid' : 'lo'), x.mag !== null ? x.mag.toFixed(1) : '?'),
                add(el('span', 'ld-li-main'), el('b', null, x.place || 'Earthquake'), el('small', null, ago(x.published) + ' · ' + dist(x.dist_km) + ' away'))));
        });
        if (!ul.childNodes.length) add(ul, el('li', 'ld-rg-none', (rg.fires.available || rg.quakes.available) ? 'No active wildfires or M2.5+ earthquakes nearby in the downloaded data.' : 'Hazard data not downloaded yet.'));
        add(hz, ul, el('p', 'ld-fine', (rg.fires.items.length - active.length) + ' contained or quiet fires this season shown faded on the map · earthquakes: past day, M2.5+'));
        var wx = data.weather, o = wx.observation, p0 = wx.periods[0];
        var cp = panel('Conditions', 'ld-rg-wx');
        add(cp, add(el('div', 'ld-row'),
            o ? stat('Now', (o.temp_c !== null ? tempC(o.temp_c) + deg() : '—'), o.text || null) : stat('Now', '—', 'no observation'),
            p0 ? stat(p0.name || 'Next', p0.temp !== null ? tempF(p0.temp, p0.unit) + deg() : '—', (p0.short || '') + (p0.pop ? ' · ☂ ' + p0.pop + '%' : '')) : null,
            o && o.wind_kmh !== null ? stat('Wind', speed(o.wind_kmh), compass(o.wind_dir) || null) : null));
        var news = (data.news.filter(function (g) { return g.level === 'Regional' && g.items.length; })[0]);
        if (news) add(cp, add(el('p', 'ld-rg-news'), el('span', 'ld-news-badge', 'NEWS · ' + news.source), document.createTextNode(' ' + news.items[0].title)));
        add(col, lp, sp, hz, cp);
        add(s, add(el('div', 'ld-rg-grid'), mapP, col));
        return s;
    };
    function rgAlert(a) {
        var sev = (a.severity || 'unknown').toLowerCase();
        return add(el('div', 'ld-rg-alert ld-sev-' + sev), add(el('b'), document.createTextNode(a.event || 'Alert')),
            el('small', null, (a.area ? a.area.split(/\s*;\s*/).slice(0, 3).join(' · ') + (a.area.split(';').length > 3 ? ' …' : '') + ' · ' : '') +
                (a.status === 'unknown' ? 'status unknown' : a.expires ? 'until ' + fmtTime(a.expires, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) : '')));
    }
    function regionMap(L, rg) {
        var wrap = el('figure', 'ld-rg-figure');
        if (L.lat === null || L.lat === undefined || L.lon === null) { add(wrap, empty('No coordinates configured', 'Set the location in FieldSync settings to draw the regional map.')); return wrap; }
        var R0 = basemap && basemap.region, bb = R0 && R0.bbox;
        var inside = bb && L.lon >= bb[0] && L.lon <= bb[2] && L.lat >= bb[1] && L.lat <= bb[3];
        // Units: 0.01 degree. Horizontal scale cos(lat) keeps shapes true.
        var k = Math.cos(L.lat * Math.PI / 180);
        var halfLat = 3.0, halfLon = 4.6;
        var cx = L.lon * 100 * k, cy = -L.lat * 100;
        var vw = halfLon * 2 * 100 * k, vh = halfLat * 2 * 100;
        var svg = svgEl('svg', { viewBox: (cx - vw / 2).toFixed(0) + ' ' + (cy - vh / 2).toFixed(0) + ' ' + vw.toFixed(0) + ' ' + vh.toFixed(0), preserveAspectRatio: 'xMidYMid slice', role: 'img', 'aria-label': 'Map of the region around ' + (L.city || 'PirateBox') });
        add(svg, svgEl('rect', { x: cx - vw, y: cy - vh, width: vw * 2, height: vh * 2, class: 'ld-plot-bg' }));
        var geo = svgEl('g', { transform: 'scale(' + k.toFixed(5) + ' 1)' });
        if (inside) {
            add(geo, svgEl('path', { d: R0.land, class: 'ld-rg-land', 'vector-effect': 'non-scaling-stroke' }));
            add(geo, svgEl('path', { d: R0.lakes, class: 'ld-rg-water', 'vector-effect': 'non-scaling-stroke' }));
            R0.rivers.forEach(function (r) { add(geo, svgEl('path', { d: r.d, class: 'ld-rg-river', 'vector-effect': 'non-scaling-stroke' })); });
            add(geo, svgEl('path', { d: R0.states, class: 'ld-rg-states', 'vector-effect': 'non-scaling-stroke' }));
        } else if (basemap && basemap.world) {
            // Outside the bundled regional detail: the world layer (0.1 degree units) still gives coastlines.
            var gw = svgEl('g', { transform: 'scale(10 10)', class: 'ld-rg-landw' });
            basemap.world.countries.forEach(function (d) { add(gw, svgEl('path', { d: d, 'vector-effect': 'non-scaling-stroke' })); });
            add(geo, gw);
        }
        add(svg, geo);
        var P = function (lon, lat) { return [lon * 100 * k, -lat * 100]; };
        // Distance rings: 50 / 100 / 200 km (or miles when imperial).
        var ringsKm = imperial() ? [80.5, 160.9, 321.9] : [50, 100, 200];
        var ringLbl = imperial() ? ['50 mi', '100 mi', '200 mi'] : ['50 km', '100 km', '200 km'];
        var h = P(L.lon, L.lat);
        // Label placement (generic, no place-specific exceptions):
        //  1. the home label picks the side that covers the fewest important
        //     nearby cities (pop >= 300k or capitals) and always wins;
        //  2. ring labels go to the south-east, else south-west / north-east;
        //  3. cities in population order try four adjacent positions; an
        //     important city that cannot be labelled in place gets an offset
        //     label with a thin leader line, searched outward in 8 directions,
        //     preferring directions pointing away from home;
        //  4. anything still colliding is left out rather than overlapped.
        var taken = [];
        var overlaps = function (b, t) { return b[0] < t[2] && b[2] > t[0] && b[1] < t[3] && b[3] > t[1]; };
        var hit = function (b) { for (var i = 0; i < taken.length; i++) if (overlaps(b, taken[i])) return true; return false; };
        var inView = function (b) { return b[0] > cx - vw / 2 + 4 && b[2] < cx + vw / 2 - 4 && b[1] > cy - vh / 2 + 4 && b[3] < cy + vh / 2 - 4; };
        var lblBox = function (x, y, anchor, w, fs) { var x0 = anchor === 'start' ? x : anchor === 'end' ? x - w : x - w / 2; return [x0 - 2, y - fs, x0 + w + 2, y + 4]; };
        var important = function (pl) { return pl[3] >= 300000 || pl[4]; };
        var cities = !inside ? [] : R0.places.map(function (pl) { return { pl: pl, q: P(pl[1], pl[2]) }; }).filter(function (c) {
            return Math.abs(c.q[0] - cx) < vw / 2 - 10 && Math.abs(c.q[1] - cy) < vh / 2 - 10 &&
                Math.hypot(c.q[0] - h[0], c.q[1] - h[1]) > 9;   // a city under the home marker is home
        });
        var homeName = L.city || 'PirateBox', hf = 22, hw = homeName.length * hf * 0.6;
        var homeCands = [[h[0] + 16, h[1] + 8, 'start'], [h[0] - 16, h[1] + 8, 'end'], [h[0], h[1] + 36, 'middle'], [h[0], h[1] - 18, 'middle']];
        var homeAt = homeCands[0], best = 1e9;
        homeCands.forEach(function (hc, i) {
            var b = lblBox(hc[0], hc[1], hc[2], hw, hf), cost = i * 0.1;   // slight preference for the usual order
            if (!inView(b)) cost += 100;
            cities.forEach(function (c) { if (important(c.pl) && overlaps(b, [c.q[0] - 10, c.q[1] - 10, c.q[0] + 10, c.q[1] + 10])) cost += 10; });
            if (cost < best) { best = cost; homeAt = hc; }
        });
        taken.push([h[0] - 11, h[1] - 11, h[0] + 11, h[1] + 11], lblBox(homeAt[0], homeAt[1], homeAt[2], hw, hf));
        ringsKm.forEach(function (km, i) {
            var r = km / 111.2 * 100;
            add(svg, svgEl('circle', { cx: h[0], cy: h[1], r: r, class: 'ld-rg-ring', 'vector-effect': 'non-scaling-stroke' }));
            var fs = 17, w = ringLbl[i].length * fs * 0.55;
            var spots = [[0.72, 0.72], [-0.72, 0.72], [0.72, -0.72]];
            for (var j = 0; j < spots.length; j++) {
                var lx = h[0] + r * spots[j][0], ly = h[1] + r * spots[j][1] + fs * 0.35;
                var b = lblBox(lx, ly, 'middle', w, fs);
                if (inView(b) && !hit(b)) { taken.push(b); var rt = svgText(lx, ly, ringLbl[i], 'ld-rg-ring-lbl'); rt.setAttribute('text-anchor', 'middle'); add(svg, rt); break; }
            }
        });
        var shown = 0, dirs = [[1, 0], [1, -1], [0, -1], [-1, -1], [-1, 0], [-1, 1], [0, 1], [1, 1]];
        cities.forEach(function (c) {
            if (shown >= 16) return;
            var pl = c.pl, q = c.q, imp = important(pl);
            var big = pl[3] > 500000, fs = big ? 18 : 15, w = pl[0].length * fs * 0.58;
            var dot = [q[0] - 6, q[1] - 6, q[0] + 6, q[1] + 6];
            if (hit(dot) && !imp) return;
            var place = null;
            [[q[0] + 10, q[1] + fs * 0.35, 'start'], [q[0] - 10, q[1] + fs * 0.35, 'end'], [q[0], q[1] - 10, 'middle'], [q[0], q[1] + fs + 6, 'middle']].some(function (cd) {
                var b = lblBox(cd[0], cd[1], cd[2], w, fs);
                if (!hit(b) && inView(b)) { place = { x: cd[0], y: cd[1], a: cd[2], b: b, lead: false }; return true; }
                return false;
            });
            if (!place && imp) {
                var away = [q[0] - h[0], q[1] - h[1]];
                var order = dirs.slice().sort(function (d1, d2) {
                    return (d2[0] * away[0] + d2[1] * away[1]) / Math.hypot(d2[0], d2[1]) - (d1[0] * away[0] + d1[1] * away[1]) / Math.hypot(d1[0], d1[1]);
                });
                [3, 4.5, 6].some(function (m) {
                    return order.some(function (d) {
                        var n = Math.hypot(d[0], d[1]), D = fs * m;
                        var x = q[0] + d[0] / n * D, y = q[1] + d[1] / n * D + fs * 0.35;
                        var a = d[0] > 0.3 ? 'start' : d[0] < -0.3 ? 'end' : 'middle';
                        var b = lblBox(x, y, a, w, fs);
                        if (!hit(b) && inView(b)) { place = { x: x, y: y, a: a, b: b, lead: true, ex: q[0] + d[0] / n * (D - 4), ey: q[1] + d[1] / n * (D - 4) }; return true; }
                        return false;
                    });
                });
            }
            if (!place) return;
            shown++;
            taken.push(place.b, dot);
            if (place.lead) add(svg, svgEl('line', { x1: q[0], y1: q[1], x2: place.ex, y2: place.ey, class: 'ld-rg-leader', 'vector-effect': 'non-scaling-stroke' }));
            add(svg, svgEl('circle', { cx: q[0], cy: q[1], r: pl[4] ? 7 : 5, class: 'ld-rg-place' + (pl[4] ? ' ld-rg-cap' : '') }));
            var tx = svgText(place.x, place.y, pl[0], 'ld-rg-place-lbl' + (big ? ' ld-rg-big' : ''));
            tx.setAttribute('text-anchor', place.a);
            add(svg, tx);
        });
        rg.fires.items.slice().reverse().forEach(function (f) {
            if (f.lat === null || f.lon === null) return;
            var q = P(f.lon, f.lat), r = clamp(6 + Math.sqrt(f.acres || 0) / 40, 7, 26);
            add(svg, svgEl('path', { d: 'M' + q[0] + ' ' + (q[1] - r) + 'L' + (q[0] + r * 0.87) + ' ' + (q[1] + r / 2) + 'L' + (q[0] - r * 0.87) + ' ' + (q[1] + r / 2) + 'Z', class: 'ld-rg-fire ld-fire-' + f.status }));
            if (f.status === 'active') {
                var nm = f.title.replace(/ Fire$/, ''), fb = [q[0] + r + 2, q[1] - 10, q[0] + r + 6 + nm.length * 9, q[1] + 8];
                if (!hit(fb)) { taken.push(fb); add(svg, svgText(q[0] + r + 4, q[1] + 6, nm, 'ld-rg-fire-lbl')); }
            }
        });
        rg.quakes.items.forEach(function (x) {
            if (x.lat === null) return;
            var q = P(x.lon, x.lat);
            add(svg, svgEl('circle', { cx: q[0], cy: q[1], r: Math.max(8, (x.mag - 2) * 10), class: 'ld-pt ld-pt-quake' }));
        });
        add(svg, svgEl('circle', { cx: h[0], cy: h[1], r: 26, class: 'ld-pt-home-ring' }));
        add(svg, svgEl('circle', { cx: h[0], cy: h[1], r: 9, class: 'ld-pt-home' }));
        var hl = svgText(homeAt[0], homeAt[1], homeName, 'ld-rg-home-lbl'); hl.setAttribute('text-anchor', homeAt[2]); add(svg, hl);
        add(wrap, svg, add(el('figcaption', 'ld-plot-legend'), el('span', 'ld-lg ld-lg-h', L.city || 'PirateBox'), el('span', 'ld-lg ld-lg-fa', 'active wildfire'), el('span', 'ld-lg ld-lg-fc', 'contained / quiet'), el('span', 'ld-lg ld-lg-q', 'earthquake'),
            el('span', 'ld-map-credit', basemap ? 'Natural Earth (public domain)' + (inside ? '' : ' · outside the bundled regional detail') : 'loading map…')));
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
        g.items.slice(1, 7).forEach(function (x, i) {
            add(rest, add(el('li'), el('b', null, x.title), x.summary ? el('p', 'ld-news-sum' + (i < 2 ? '' : ' ld-extra'), x.summary) : null,
                el('small', null, x.published ? fmtTime(x.published, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) + ' · ' + ago(x.published) : '')));
        });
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
        var a = m.activity || {}, nowS = now();
        var many = m.radios && m.radios.length > 1;
        if (many) {   // several radios: node counts are the de-duplicated totals (one node heard twice counts once)
            a = Object.assign({}, a, m.combined || {});
            delete a.packets_1h; delete a.packets_24h; delete a.history;
        }
        var head = el('div', 'ld-mesh-head');
        var rset = m.radio_settings || {};
        add(head, stat('Protocol', m.protocol ? m.protocol.replace(/^mesh/, 'Mesh') : '—', m.since ? 'link up ' + dur(nowS - m.since) : null),
            // Without a name the operator has kept it private (Admin > Mesh radio); say which radio it is instead.
            stat('Radio', (m.identity && (m.identity.name || m.identity.short)) || { internal: 'PirateBox’s own radio', external: 'Plugged-in radio' }[m.placement] || 'Connected radio',
                [rset.region, rset.modem, m.identity && (m.identity.name || m.identity.short) ? null : 'name kept private'].filter(Boolean).join(' · ') || null),
            m.channel_util !== null ? add(stat('Channel use', m.channel_util + '%', 'all traffic the radio hears'), bar(m.channel_util / 100, m.channel_util > 25 ? 'ld-bar-warn' : '')) : null,
            m.air_util_tx !== null && m.air_util_tx !== undefined ? stat('Own airtime', m.air_util_tx + '%', 'this radio’s transmissions, last hour') : null,
            m.radio_power ? stat('Radio power', m.radio_power === 'external' ? 'External' : (m.radio_battery !== null ? m.radio_battery + '%' : 'Battery'), m.radio_power === 'external' ? 'plugged in / USB' : 'on its own battery') : null);
        if (many) {
            var strip = el('ul', 'ld-mesh-radios');
            m.radios.forEach(function (r) {
                var on = r.live && r.state === 'connected';
                add(strip, add(el('li', on ? 'is-on' : 'is-off'), el('b', null, r.label),
                    el('small', null, [r.designation === 'internal' ? 'internal' : r.designation === 'archive' ? 'earlier history' : 'additional',
                        r.protocol ? r.protocol.replace(/^mesh/, 'Mesh') : null, on ? 'listening' : (r.live ? (r.state || 'connecting') : 'not connected'),
                        on && r.channel_util !== null ? 'channel ' + r.channel_util + '%' : null,
                        on && r.heard_1h !== null ? r.heard_1h + ' heard/h' : null].filter(Boolean).join(' · '))));
            });
            head = add(el('div'), head, strip);
        }
        // Live activity: what PirateBox itself heard - never the radio's stored node list.
        var act = panel('Live activity', 'ld-mesh-act');
        if (a.heard_24h !== undefined) {
            add(act, add(el('div', 'ld-mesh-counts'),
                stat('Heard now', String(a.heard_15m || 0), 'nodes, last 15 min', 'ld-stat-big'),
                stat('Last hour', String(a.heard_1h || 0), many ? 'nodes, all radios' : (a.packets_1h || 0) + ' packets'),
                stat('Last 24 h', String(a.heard_24h || 0), many ? 'nodes, each counted once' : (a.packets_24h || 0) + ' packets'),
                many ? null : stat('Last packet', a.last_packet_at ? ago(a.last_packet_at) : 'none yet', null)));
            if (a.history && a.history.length) {
                var mx = Math.max.apply(null, a.history.map(function (r) { return r[1]; }).concat([1]));
                var hist = el('div', 'ld-mesh-hist');
                a.history.forEach(function (r) {
                    var col = el('span', 'ld-mesh-hcol');
                    col.style.height = Math.max(r[1] ? 4 : 1, Math.round(r[1] / mx * 100)) + '%';
                    col.title = fmtTime(r[0], { hour: 'numeric' }) + ': ' + r[1] + ' packets from ' + r[3] + ' nodes';
                    add(hist, col);
                });
                add(act, hist, add(el('div', 'ld-mesh-haxis'), el('small', null, '24 h ago'), el('small', null, 'packets heard per hour (peak ' + mx + ')'), el('small', null, 'now')));
            }
            if (a.known_nodes !== undefined && !many) add(act, el('p', 'ld-fine', a.known_nodes + ' nodes are in the radio’s stored list - a record of everything it has ever heard, not who is active or reachable now.'));
        } else add(act, empty('Activity not shared publicly', null, 'ld-empty-sm'));
        var msgs = panel('Public messages', 'ld-mesh-msgs');
        if (m.messages.length) {
            var ul = el('ul', 'ld-chat');
            m.messages.slice(0, 6).forEach(function (x) {
                add(ul, add(el('li'), add(el('div', 'ld-chat-meta'), el('b', null, x.from || 'unknown'), el('small', null, ago(x.rx_time) + (many && x.radio ? ' · ' + x.radio : '') + (x.snr !== null ? ' · SNR ' + x.snr + ' dB' : '') + (x.hops !== null ? ' · ' + x.hops + ' hop' + (x.hops === 1 ? '' : 's') : ''))),
                    el('p', null, x.text || '')));
            });
            add(msgs, ul);
        } else {
            var readable = m.channels.filter(function (c) { return c.readable !== false; });
            add(msgs, empty(readable.length ? 'Nothing heard on public channels yet' : 'No channel has been made public', readable.length ? 'Listening on ' + readable.map(function (c) { return c.name || ('#' + c.index); }).join(', ') : null, 'ld-empty-sm'));
        }
        // Nodes: only what PirateBox heard in the last 24 h (the daemon's public
        // list), newest first. Rows that do not fit are dropped whole by the CSS.
        var L = window.PIRATEBOX_LD_NODES || {};
        var T = function (k, v) {
            var x = typeof L[k] === 'string' ? L[k] : k;
            if (v) Object.keys(v).forEach(function (n) { x = x.split('{' + n + '}').join(String(v[n])); });
            return x;
        };
        var nodeAgo = function (t) {
            var d = Math.max(0, nowS - t);
            return !t ? T('never') : d < 45 ? T('now') : d < 3600 ? T('min', { n: Math.max(1, Math.floor(d / 60)) }) : d < 86400 ? T('hour', { n: Math.floor(d / 3600) }) : T('day', { n: Math.floor(d / 86400) });
        };
        var nodes = panel(T('ld_title'), 'ld-mesh-nodes');
        nodes.lang = window.PIRATEBOX_LD_LANG || 'en';
        if (m.nodes.length) {
            if (a.heard_1h !== undefined) add(nodes, el('p', 'ld-kicker', T('ld_counts', { a: a.heard_1h, b: a.heard_24h })));
            var t = el('ul', 'ld-nodes');
            m.nodes.slice().sort(function (x, y) { return (y.last_heard || 0) - (x.last_heard || 0); }).slice(0, 12).forEach(function (n) {
                var q = n.snr === null ? null : n.snr >= 5 ? 'good' : n.snr >= -5 ? 'fair' : 'weak';
                var path = n.route === 'mqtt' ? T('p_mqtt') : n.hops === 0 ? T('p_direct') : n.hops ? T(n.hops === 1 ? 'p_hop' : 'p_hops', { n: n.hops }) : null;
                add(t, add(el('li', n.last_heard && nowS - n.last_heard < 3600 ? null : 'is-earlier'), el('span', 'ld-node-short', n.short || '·'),
                    add(el('span', 'ld-li-main'), el('b', null, n.name || n.short || T('unnamed')), el('small', null, [nodeAgo(n.last_heard), path, n.hw_model].filter(Boolean).join(' · '))),
                    q ? add(el('span', 'ld-signal'), bar(clamp((n.snr + 20) / 30, 0, 1), q === 'good' ? 'ld-bar-ok' : q === 'weak' ? 'ld-bar-warn' : ''), el('small', null, T(q) + ' · ' + n.snr + ' dB')) : el('span', 'ld-signal', '—')));
            });
            add(nodes, t, el('p', 'ld-fine', T('ld_note')));
        } else if (m.nodes_visible) add(nodes, empty(T('ld_none'), T('ld_none_sub'), 'ld-empty-sm'));
        else add(nodes, empty(T('ld_private'), T('ld_private_sub'), 'ld-empty-sm'));
        add(s, head, add(el('div', 'ld-mesh-grid ld-mesh-grid3'), act, msgs, nodes), el('p', 'ld-note', 'Receive-only view. PirateBox never transmits from this display. The radio’s own firmware relays other people’s packets and sends its own beacons on its own.'));
        return s;
    };

    // Environment ---------------------------------------------------------
    // At most eight cards in a 4 x 2 grid: the air inside the case (BME280),
    // humidity, pressure, connected enclosure probes, one shared card for
    // disconnected ones, ambient light, the ESP32's chip temperature and the
    // not-yet-fitted battery cell probe (stated, not invented). With more to
    // show than fits, optional cards give way, lowest number first. Charts keep a minimum scale so a few tenths of
    // a degree don't look like a heatwave, and break across recording gaps.
    R.environment = function () {
        var e = data.environment, s = screenShell('environment');
        var eu = e.unit === 'F' ? 'F' : 'C';                       // unit the server converted to
        var T = function (v) { var x = tconv(v, eu); return x === null ? null : x; };
        var u = deg();
        var conv = function (h) { return { points: (h.points || []).map(function (p) { return [p[0], T(p[1])]; }), min: T(h.min), max: T(h.max), range_s: h.range_s, trend_per_h: h.trend_per_h == null ? null : (imperial() !== (eu === 'F') ? (imperial() ? h.trend_per_h * 9 / 5 : h.trend_per_h * 5 / 9) : h.trend_per_h) }; };
        var span = imperial() ? 5 : 3;
        var grid = el('div', 'ld-env-grid'), cards = [], dropped = [];
        var put = function (node, optional) { cards.push({ node: node, optional: optional }); };
        var card = function (cls, label, sub, value, h, fmt, spanV, note, floor) {
            var c = panel(null, 'ld-env-card ' + cls);
            add(c, add(el('div', 'ld-env-top'), add(el('span', 'ld-env-id'), el('span', 'ld-env-label', label), sub ? el('small', 'ld-env-role', sub) : null),
                el('span', 'ld-env-val', value)));
            var tr = h ? trendTxt(h.trend_per_h, function (a) { return fmt(a); }) : null;
            add(c, el('div', 'ld-env-trend', tr || (note || '')));
            add(c, chart(h, { fmt: fmt, minSpan: spanV, floor: floor, none: 'No history recorded yet' }));
            add(c, el('div', 'ld-env-range', h && h.min !== null ? '24 h low ' + fmt(h.min) + ' · high ' + fmt(h.max) : ''));
            return c;
        };
        var tf = function (v) { return v.toFixed(1) + u; };
        var c = e.climate;
        if (c) {
            var why = c.available ? '' : c.problem.charAt(0).toUpperCase() + c.problem.slice(1);
            var val = function (v, text) { return c.available && v !== null ? text(v) : 'no reading'; };
            var pct = function (v) { return Math.round(v) + '%'; };
            var hpa = function (v) { return v.toFixed(1) + ' hPa'; };
            var mark = c.available ? '' : ' ld-env-bad';
            put(card('ld-env-air' + mark, 'Air in the case',
                c.available ? pct(c.humidity) + ' humidity · dew point ' + (c.dew_point === null ? '—' : tf(T(c.dew_point))) : 'inside PirateBox, not outdoors',
                val(c.temp, function (v) { return tf(T(v)); }), conv(c.history.temp), tf, span, why));
            // The three-hour tendency replaces the usual per-hour trend.
            var ph = c.history.pressure, t = c.tendency;
            put(card('ld-env-pressure' + mark, 'Air pressure', 'at this spot · not sea-level adjusted', val(c.pressure, hpa),
                { points: ph.points, min: ph.min, max: ph.max, range_s: ph.range_s }, hpa, 4,
                why || (t ? t.text + ' · ' + (t.delta_hpa > 0 ? '+' : t.delta_hpa < 0 ? '−' : '') + Math.abs(t.delta_hpa).toFixed(1) + ' hPa in 3 h' : 'Trend needs 3 hours of readings')));
            put(card('ld-env-humidity' + mark, 'Humidity', 'inside PirateBox, not outdoors', val(c.humidity, pct), c.history.humidity, pct, 10, why, 0), 3);
        }
        var gone = e.probes.filter(function (p) { return !p.connected; });
        e.probes.forEach(function (p) {
            if (!p.connected) return;
            var h = conv(p.history);
            put(card('ld-env-probe' + (p.state !== 'AVAILABLE' ? ' ld-env-bad' : ''), p.label,
                p.role_assigned ? 'enclosure probe' : 'enclosure probe · location not assigned yet',
                p.value !== null && p.state === 'AVAILABLE' ? tf(T(p.value)) : 'no reading', h, tf, span, p.state === 'AVAILABLE' ? '' : 'Not reporting now'));
        });
        if (gone.length) {
            var off = panel(null, 'ld-env-card ld-env-cell ld-env-gone');
            put(add(off, add(el('div', 'ld-env-top'), add(el('span', 'ld-env-id'), el('span', 'ld-env-label', 'Temperature probes'), el('small', 'ld-env-role', 'disconnected')), el('span', 'ld-env-val', String(gone.length))),
                el('p', 'ld-env-cellnote', gone.map(function (p) { return p.label; }).join(', '))));
        }
        var l = e.light;
        put(card('ld-env-light', 'Ambient light', l.label ? l.label : 'light sensor',
            l.available && l.lux !== null ? (l.lux < 10 ? l.lux.toFixed(1) : Math.round(l.lux)) + ' lx' : 'no reading',
            l.history && l.history.points ? l.history : null, function (v) { v = Math.max(0, v); return (v < 10 ? v.toFixed(1) : Math.round(v)) + ' lx'; }, 20, l.description || '', 0));
        put(card('ld-env-chip', 'Supervisor chip', 'ESP32-S3 internal · runs warmer than the air',
            e.internal.value !== null ? tf(T(e.internal.value)) : 'no reading', conv(e.internal.history || {}), tf, span), 2);
        var cell = panel(null, 'ld-env-card ld-env-cell');
        add(cell, add(el('div', 'ld-env-top'), add(el('span', 'ld-env-id'), el('span', 'ld-env-label', 'Battery cells'), el('small', 'ld-env-role', 'dedicated probe not fitted yet')), el('span', 'ld-env-val', '—')),
            el('p', 'ld-env-cellnote', 'PirateBox does not measure its battery cell temperature yet. The enclosure probes show air temperature inside the case, which is not the same thing.'));
        put(cell, 1);
        while (cards.length > 8) {
            var pick = -1;
            cards.forEach(function (x, i) { if (x.optional && (pick < 0 || x.optional < cards[pick].optional)) pick = i; });
            if (pick < 0) break;
            dropped.push(cards.splice(pick, 1)[0].optional);
        }
        cards.forEach(function (x) { add(grid, x.node); });
        add(s, grid);
        add(s, add(el('div', 'ld-foot'), el('span', 'ld-src', 'Sensors via the ESP32-S3 supervisor (' + (e.link === 'AVAILABLE' ? 'link OK' : e.usb_unusable ? 'on USB but not usable: unplug it for 10 seconds' : 'link: ' + String(e.link).toLowerCase()) + ') · charts: last 24 h, gaps where nothing was recorded' +
            (dropped.indexOf(2) >= 0 && e.internal.value !== null ? ' · supervisor chip ' + tf(T(e.internal.value)) : '') +
            (dropped.indexOf(1) >= 0 ? ' · battery cell temperature is not measured' : ''))));
        return s;
    };

    // Navigation ----------------------------------------------------------
    // Receiver health from the satellite receiver. Speed, heading and altitude
    // only if the operator made them public. Coordinates and satellite
    // directions are never sent to this page, whatever the settings.
    R.navigation = function () {
        var g = data.gnss, s = screenShell('navigation');
        var fixed = g.state === 'fix';
        var rx = panel('Receiver', 'ld-nav-rx');
        add(rx, el('p', 'ld-nav-state' + (fixed ? ' ld-tone-ok' : ''), g.state_text), el('p', 'ld-fine', g.hint));
        add(rx, add(el('div', 'ld-nav-stats'), stat('Satellites used', String(g.used)), stat('Heard', String(g.tracked), 'of ' + g.in_view + ' above the horizon'),
            g.accuracy_m !== null ? stat('Estimated accuracy', '±' + (imperial() ? Math.round(g.accuracy_m * 3.28084) + ' ft' : Math.round(g.accuracy_m) + ' m')) : null,
            stat('Satellite time (UTC)', g.utc ? g.utc.slice(11, 16) : '—', g.utc ? g.utc.slice(0, 10) + (g.utc_confirmed ? '' : ' · not confirmed yet') : 'not received yet'),
            data.clock && data.clock.sources && data.clock.sources.satellite ? stat('For the clock', data.clock.sources.satellite.value, data.clock.sources.satellite.sub) : null,
            stat('Time pulse', g.pps_text)));
        var sats = panel('Signals by system', 'ld-nav-sats');
        if (g.systems.length) {
            g.systems.forEach(function (x) {
                add(sats, add(el('div', 'ld-meter'), el('span', null, x.name), el('b', null, x.used + ' used · ' + x.tracked + ' heard of ' + x.in_view + (x.cn0_max ? ' · best ' + x.cn0_max + ' dB-Hz' : '')),
                    bar(x.cn0_avg / 50, x.cn0_avg >= 30 ? 'ld-bar-ok' : 'ld-bar-warn')));
            });
            add(sats, el('p', 'ld-fine', 'Bars show average signal strength; 50 dB-Hz is excellent, under 25 is weak.'));
        } else add(sats, empty('No satellites heard yet', 'Indoors this is normal. The antenna needs a view of the sky.', 'ld-empty-sm'));
        var m = data.trip && data.trip.now ? null : g.motion;      // the Voyage Computer screen has them
        if (m) {
            var mv = panel('Motion', 'ld-nav-motion');
            add(mv, add(el('div', 'ld-row'),
                stat('Ground speed', m.speed_ms === null ? '—' : imperial() ? (m.speed_ms * 2.23694).toFixed(0) + ' mph' : (m.speed_ms * 3.6).toFixed(0) + ' km/h'),
                stat('Course over ground', m.course_deg === null ? '—' : Math.round(m.course_deg) + '° ' + m.course_name, m.course_deg === null ? 'only while moving' : 'direction of travel, not a compass'),
                stat('Altitude', m.alt_m === null ? '—' : imperial() ? Math.round(m.alt_m * 3.28084) + ' ft' : Math.round(m.alt_m) + ' m', 'above mean sea level')));
            add(s, add(el('div', 'ld-nav-grid'), rx, sats), mv);
        } else add(s, add(el('div', 'ld-nav-grid'), rx, sats));
        add(s, add(el('div', 'ld-foot'), el('span', 'ld-src', 'Position is private and never shown on this display.')));
        return s;
    };

    // Voyage Computer -----------------------------------------------------
    // An instrument panel for the trip or voyage in progress. The server sends
    // it only if the operator made it public; speeds and heights need a second
    // permission, and without it their instruments are not drawn at all.
    // No position, start time or finished trip ever reaches this page.
    var TRAVEL = {
        metric: ['km', 1000, 'km/h', 3.6, 'm', 1], imperial: ['mi', 1609.344, 'mph', 2.236936, 'ft', 3.28084], nautical: ['nmi', 1852, 'kn', 1.943844, 'ft', 3.28084]
    };
    function courseDial(c) {
        var svg = svgEl('svg', { viewBox: '-110 -110 220 220', class: 'ld-dialc', 'aria-hidden': 'true' });
        add(svg, svgEl('circle', { r: 100, class: 'ld-dialc-rim' }));
        for (var d = 0; d < 360; d += 15) add(svg, svgEl('path', { d: 'M0-100V' + (d % 45 ? -92 : -84), transform: 'rotate(' + d + ')', class: 'ld-dialc-tick' }));
        [['N', 0, -60], ['E', 70, 8], ['S', 0, 78], ['W', -70, 8]].forEach(function (p) { var t = svgEl('text', { x: p[1], y: p[2], class: 'ld-dialc-dir' }); t.textContent = p[0]; add(svg, t); });
        if (c !== null) add(svg, svgEl('path', { d: 'M0-50L16 40L0 27L-16 40Z', transform: 'rotate(' + c + ')', class: 'ld-dialc-needle' }));
        return svg;
    }
    function instrument(label, value, unitName, sub, cls) {
        return add(el('div', 'ld-panel ld-inst ' + (cls || '')), el('span', 'ld-stat-label', label),
            add(el('b', 'ld-inst-v', value), unitName ? el('small', null, ' ' + unitName) : null), el('span', 'ld-stat-sub', sub || ' '));
    }
    R.voyage = function () {
        var t = data.trip, s = screenShell('voyage');
        if (!t) return add(s, empty('No travel figures right now', 'The Voyage Computer is not reporting, or its figures are private.'));
        var n = t.now, m = t.meters[0] || null;
        var u = TRAVEL[S.units === 'site' ? t.unit : S.units] || TRAVEL.metric;
        var far = function (v) { var x = v / u[1]; return x.toFixed(x < 10 ? 2 : x < 1000 ? 1 : 0); };
        var fast = function (v) { return v === null || v === undefined ? '—' : (v * u[3]).toFixed(v * u[3] < 10 ? 1 : 0); };
        var high = function (v) { return v === null || v === undefined ? '—' : String(Math.round(v * u[5])); };
        var clock = function (x) { var h = Math.floor(x / 3600), k = Math.floor(x % 3600 / 60); return h + ':' + (k < 10 ? '0' : '') + k; };
        var name = !m ? 'No trip running' : m.kind === 'trip' ? 'Trip' : m.n === null ? 'Setting out' : 'Voyage ' + m.n;
        add(s, add(el('div', 'ld-trip-head'), el('h1', 'ld-nav-state', name),
            el('span', 'ld-trip-state', !t.fix ? 'No satellite fix: nothing is measured right now' : m && m.paused ? (m.kind === 'trip' ? 'Paused' : 'In port') : n && n.course_deg === null ? 'Standing still' : n ? 'Under way' : 'Measuring')));
        var inst = el('div', 'ld-trip-inst');
        if (n) add(inst, instrument('Ground speed', fast(n.speed_ms), u[2], m && m.avg_moving !== null ? 'average ' + fast(m.avg_moving) + ' moving' : '', 'ld-inst-lead'));
        if (m) add(inst, instrument('Distance', far(m.dist), u[0], m.coverage !== null && m.coverage < 0.9 ? 'measured ' + Math.floor(m.coverage * 100) + '% of the time' : 'measured by satellite', n ? '' : 'ld-inst-lead'),
            instrument('Elapsed time', clock(m.elapsed), 'h', 'moving ' + clock(m.moving) + ' · stopped ' + clock(m.stopped)));
        if (n) {
            var c = panel('', 'ld-inst ld-inst-course');
            add(c, courseDial(n.course_deg), add(el('div', 'ld-inst-col'), el('span', 'ld-stat-label', 'Course over ground'),
                el('b', 'ld-inst-v', n.course_deg === null ? '—' : ('00' + Math.round(n.course_deg)).slice(-3) + '°'), el('span', 'ld-stat-sub', n.course_deg === null ? 'only while moving' : 'direction of travel')));
            add(inst, c, instrument('Altitude', high(n.alt_m), n.alt_m === null ? '' : u[4], n.alt_m === null ? 'not available' : 'estimated'));
        }
        add(s, inst);
        if (!m) { add(s, el('p', 'ld-note', 'Position is private and never shown on this display.')); return s; }
        var main = el('div', 'ld-trip-main' + (m.profile ? '' : ' ld-trip-one'));
        if (m.profile) {
            var e = panel('Elevation over distance', 'ld-trip-elev'), pts = m.profile.map(function (p) { return [p[0], p[1] * u[5]]; });
            var last = pts.length ? pts[pts.length - 1][0] : 0, first = pts.length ? pts[0][0] : 0;
            if (pts.length > 1) add(e, chart({ points: pts }, { fmt: function (v) { return Math.round(v) + ' ' + u[4]; }, minSpan: 20 * u[5], x: [far(first), far((first + last) / 2), far(last) + ' ' + u[0]] }));
            else add(e, empty('No distance yet', 'The profile draws itself as the journey goes on.', 'ld-empty-sm'));
            add(main, e);
        }
        var more = panel('This ' + (m.kind === 'trip' ? 'trip' : 'voyage'), 'ld-trip-more'), g = el('div', 'ld-trip-stats');
        if (m.profile) add(g, stat('Climbed', '≈' + high(m.up) + ' ' + u[4]), stat('Descended', '≈' + high(m.down) + ' ' + u[4]),
            stat('Highest', m.hi === null ? '—' : high(m.hi) + ' ' + u[4]), stat('Lowest', m.lo === null ? '—' : high(m.lo) + ' ' + u[4]),
            stat('Top speed', m.top === null ? '—' : fast(m.top) + ' ' + u[2]), stat('With stops', m.avg === null ? '—' : fast(m.avg) + ' ' + u[2], 'average speed'));
        add(g, stat('Good fix', m.coverage === null ? '—' : Math.floor(m.coverage * 100) + '%', 'of the time'),
            stat('Battery used', m.wh === null ? 'None' : '≈' + m.wh.toFixed(1) + ' Wh', m.wh_per_km === null ? 'estimate' : '≈' + (m.wh_per_km * u[1] / 1000).toFixed(2) + ' Wh per ' + u[0]),
            stat('Mesh stations', m.mesh === null ? '—' : String(m.mesh), 'heard on the way'),
            m.temp ? stat('In the case', Math.round(tconv(m.temp[0], 'C')) + ' to ' + Math.round(tconv(m.temp[1], 'C')) + deg()) : null);
        add(main, add(more, g));
        add(s, main, el('p', 'ld-note', 'Position is private and never shown on this display.'));
        return s;
    };

    // System --------------------------------------------------------------
    // One source of truth for the power source: the same cautious view the
    // homepage indicator uses (includes/home_power.php). The status
    // service's raw inference ("idle" -> external) is never shown as fact.
    function sourceStat(pw) {
        if (pw.flow === 'charging') return stat('Source', 'External', 'battery charging (from current direction)');
        if (pw.flow === 'discharging') return stat('Source', 'Battery', 'from current direction');
        if (pw.state === 'full') return stat('Source', 'External', 'battery full');
        if (pw.flow === 'idle') return stat('Source', 'Not confirmed', 'battery idle (near-zero current)');
        return stat('Source', '—', 'not measurable right now');
    }
    R.system = function () {
        var y = data.system, s = screenShell('system');
        var hist = y.history || {};
        var pw = y.power;
        var batt = panel('Power', 'ld-sys-power ld-tone-' + pw.tone);
        var pct = pw.percent_estimate;
        var b = el('div', 'ld-batt');
        var fill = el('span', 'ld-batt-fill'); fill.style.width = (pct !== null ? clamp(pct, 0, 100) * 0.76 : 0).toFixed(1) + '%';
        add(b, icon(IC.battery, 'ld-batt-shell'), fill, el('b', 'ld-batt-pct', pct !== null ? '~' + pct + '%' : '—'));
        add(batt, add(el('div', 'ld-sys-pw-top'), b,
            add(el('div', 'ld-sys-pw-txt'), el('p', 'ld-sys-primary', (pw.primary || '') + (pw.detail ? ' · ' + pw.detail : '')),
                add(el('div', 'ld-row'), stat('Battery', pw.voltage_v !== null ? pw.voltage_v.toFixed(2) + ' V' : '—', 'measured'),
                    stat('Charge', pct !== null ? '~' + pct + '%' : '—', pw.percent_kind === 'usable_before_shutdown' ? 'usable before auto-shutdown · estimate' : 'estimated from voltage'),
                    sourceStat(pw)))));
        if (pw.power_w_calc !== null && pw.power_w_calc !== undefined) {
            add(batt, add(el('div', 'ld-row'),
                stat('Draw', '≈' + pw.power_w_calc.toFixed(1) + ' W', 'calculated · ' + pw.calibration + ' calibration'),
                stat('Runtime', pw.runtime_text || '—', pw.runtime_text ? 'to auto-shutdown · estimate' : 'not estimated yet')));
        }
        if (pw.state === 'uncertain' && pw.flow === 'idle') add(batt, el('p', 'ld-fine', 'Battery current is near zero. That usually means external power with a full battery (on battery it has always read well above the threshold), but the current sensor\u2019s calibration is not confirmed, so the power source is not confirmed.'));
        add(batt, chart(hist.battery_v, { fmt: function (v) { return v.toFixed(2) + ' V'; }, minSpan: 0.2, cls: 'ld-chart-batt', none: 'No battery history yet' }));
        var as = pw.autoshutdown || {};
        var asOn = as.mode === 'enabled' && !as.dry_run;
        add(batt, el('p', 'ld-sys-as' + (asOn ? ' ld-tone-ok' : ' ld-tone-warn'),
            as.mode === 'dry-run' ? 'Low-battery auto-shutdown: DRY RUN — it only logs what it would do and will not power PirateBox off.'
                : asOn ? 'Low-battery auto-shutdown: ENABLED — PirateBox shuts down cleanly if the battery stays below ' + (as.threshold_v ? as.threshold_v.toFixed(2) : '3.40') + ' V' + (as.state ? ' (' + as.state + ')' : '') + '.'
                : as.mode ? 'Low-battery auto-shutdown: ' + as.mode + (as.state ? ' (' + as.state + ')' : '') : 'Low-battery auto-shutdown: status unknown'),
            el('p', 'ld-fine', pw.calibration === 'unverified'
                ? 'Charge is estimated from voltage; it reads high while charging. Power and runtime are not shown until the battery monitor is calibrated.'
                : 'Charge is estimated from voltage. On battery, power is calculated with a ' + pw.calibration + ' current calibration and the runtime is a range from one observed full discharge.'));

        var cpu = panel('Processor', 'ld-sys-cpu');
        var t = y.cpu_temp_c;
        var ld = y.load || [null, null, null], cores = y.cpus || 4;
        add(cpu, add(el('div', 'ld-sys-cpu-top'),
            ring(t !== null ? clamp((t - 30) / 55, 0, 1) : 0, t !== null ? Math.round(t) + '°C' : '—', 'SoC temperature', t !== null && t > 75 ? 'ld-ring-warn' : ''),
            add(el('div', 'ld-sys-cpu-stats'),
                add(el('div', 'ld-meter'), el('span', null, 'Load (1 min)'), el('b', null, ld[0] !== null ? ld[0].toFixed(2) + ' · ' + Math.round(100 * ld[0] / cores) + '% of ' + cores + ' cores' : '—'), bar(ld[0] !== null ? ld[0] / cores : 0, ld[0] / cores > 0.8 ? 'ld-bar-warn' : '')),
                stat('Load 1 / 5 / 15 min', ld.map(function (v) { return v === null ? '—' : v.toFixed(2); }).join(' / ')),
                stat('Uptime', dur(y.uptime_s), y.uptime_s ? 'since ' + fmtTime(now() - y.uptime_s, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) : null))));
        add(cpu, chart(hist.cpu_temp_c, { fmt: function (v) { return Math.round(v) + '°C'; }, minSpan: 10, none: 'Temperature history starts after the history sampler update is installed' }));

        var mem = panel('Memory & storage', 'ld-sys-mem');
        var mt = y.mem.total_kb, ma = y.mem.avail_kb;
        var used = mt ? (mt - ma) / mt : 0;
        var swUsed = y.mem.swap_total_kb ? (y.mem.swap_total_kb - y.mem.swap_free_kb) / y.mem.swap_total_kb : 0;
        add(mem, add(el('div', 'ld-meter'), el('span', null, 'Memory'), el('b', null, bytes(ma * 1024) + ' available of ' + bytes(mt * 1024)), bar(used, used > .85 ? 'ld-bar-warn' : '')),
            add(el('div', 'ld-meter'), el('span', null, 'Compressed swap'), el('b', null, bytes((y.mem.swap_total_kb - y.mem.swap_free_kb) * 1024) + ' used of ' + bytes(y.mem.swap_total_kb * 1024)), bar(swUsed, swUsed > .6 ? 'ld-bar-warn' : '')));
        // free = space available to PirateBox; the filesystem also keeps a small
        // reserve, so (total - free) is a little more than the files themselves (df "Used").
        if (y.disk) add(mem, add(el('div', 'ld-meter'), el('span', null, 'Storage (SD card)'), el('b', null, bytes(y.disk.free) + ' available of ' + bytes(y.disk.total)), bar(1 - y.disk.free / y.disk.total, (1 - y.disk.free / y.disk.total) > .9 ? 'ld-bar-warn' : '')),
            el('p', 'ld-fine', Math.round(100 * (1 - y.disk.free / y.disk.total)) + '% not available: files plus the filesystem\'s own reserve'));
        else add(mem, stat('Storage', '—', 'not readable'));
        add(mem, el('p', 'ld-chart-cap', 'Available memory, 24 h'), chart(hist.mem_avail_mb, { fmt: function (v) { return Math.round(v) + ' MB'; }, minSpan: 100, floor: 0, none: 'Memory history starts after the history sampler update is installed' }));

        var net = panel('Visitors, services & supply', 'ld-sys-net');
        add(net, add(el('div', 'ld-row'), stat('Connected now', y.clients !== null ? String(y.clients) : '—', 'devices on PirateBox Wi-Fi'), stat('Last 24 h', y.visitors_24h !== null ? String(y.visitors_24h) : '—', y.peak_24h !== null ? 'peak ' + y.peak_24h + ' at once' : null)));
        var svc = el('ul', 'ld-svc');
        var names = { hostapd: 'Wi-Fi access point', dnsmasq: 'Network (DHCP/DNS)', nginx: 'Web server', 'php8.4-fpm': 'Web pages' };
        Object.keys(y.services).forEach(function (k) { add(svc, add(el('li', 'ld-svc-' + (y.services[k] === true ? 'ok' : y.services[k] === false ? 'bad' : 'unk')), el('span', 'ld-dot'), document.createTextNode(names[k] || k))); });
        add(svc, add(el('li', 'ld-svc-' + (y.oled ? 'ok' : 'unk')), el('span', 'ld-dot'), document.createTextNode('OLED display')));
        var esp = data.environment.link;
        add(svc, add(el('li', 'ld-svc-' + (esp === 'AVAILABLE' ? 'ok' : 'bad')), el('span', 'ld-dot'), document.createTextNode('Hardware supervisor' + (data.environment.usb_unusable ? ': unplug it for 10 seconds' : ''))));
        var ts = data.clock && data.clock.sources;
        if (ts) add(svc, add(el('li', 'ld-svc-clock ld-svc-' + ({ ok: 'ok', bad: 'bad' }[ts.source.tone] || 'unk')), el('span', 'ld-dot'), document.createTextNode('Clock: ' + ts.source.value + (ts.rtc.tone === 'bad' ? ' · RTC ' + ts.rtc.value.toLowerCase() : ''))));
        add(net, svc);
        // Visitor Wi-Fi, layer by layer: "service active" is not "Wi-Fi works".
        var aph = y.ap_health;
        if (aph) {
            var apBox = add(el('div', 'ld-ap ld-ap-' + aph.state), add(el('p', 'ld-ap-head'), el('span', 'ld-dot'), el('b', null, 'Visitor Wi-Fi: '), document.createTextNode(aph.summary || aph.state)));
            var apl = el('ul', 'ld-ap-checks');
            aph.checks.forEach(function (c) { add(apl, add(el('li', 'ld-svc-' + (c.ok === true ? 'ok' : c.ok === false ? 'bad' : 'unk')), el('span', 'ld-dot'), document.createTextNode(c.label), c.ok === false ? el('small', null, ' ' + c.detail) : null)); });
            add(apBox, apl);
            if (!aph.confirmed_by_client && aph.state === 'ok') add(apBox, el('p', 'ld-fine', 'Only a connected device proves the network can actually be joined.'));
            add(net, apBox);
        }
        var th = y.throttle;
        var sup = el('div', 'ld-supply-box');
        if (th) {
            add(sup, add(el('p', 'ld-supply ld-tone-' + (th.now.undervoltage ? 'bad' : 'ok')), el('span', 'ld-dot'), el('b', null, 'Right now: '), document.createTextNode(th.now.undervoltage ? 'UNDERVOLTAGE' : 'supply voltage OK') ),
                add(el('p', 'ld-supply ld-tone-' + (th.since_boot.undervoltage ? 'warn' : 'ok')), el('span', 'ld-dot'), el('b', null, 'Since boot: '),
                    document.createTextNode(th.since_boot.undervoltage ? 'brief undervoltage has occurred' + (th.since_boot.throttled ? ' (CPU was throttled at times)' : '') : 'no undervoltage recorded')),
                el('p', 'ld-fine', 'Raspberry Pi firmware flags ' + y.throttled + '. Past dips are history, not a current fault.'));
        } else add(sup, add(el('p', 'ld-supply ld-tone-unk'), el('span', 'ld-dot'), document.createTextNode('Supply status unknown')));
        add(net, sup);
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
        // The list holds earned achievements only; the oldest have no recorded
        // date and go last. Anything left out is counted, never silently dropped.
        add(ach, el('p', 'ld-kicker', c.achievements.length + ' earned'));
        var CAP = 18;
        var list = c.achievements.slice().sort(function (a, b) { return (b.unlocked_at || 0) - (a.unlocked_at || 0); }).slice(0, CAP);
        var grid = el('ul', 'ld-ach' + (list.length > 10 ? ' ld-ach-dense' : ''));
        list.forEach(function (a) {
            var li = add(el('li', 'ld-ach-on'), el('span', 'ld-ach-medal', '★'), add(el('span', 'ld-li-main'), el('b', null, a.name), el('small', null, a.unlocked_at ? 'earned ' + fmtTime(a.unlocked_at, { month: 'short', day: 'numeric', hour: undefined, minute: undefined }) : 'earned, date not recorded')));
            li.title = a.description || '';
            add(grid, li);
        });
        add(ach, grid);
        var hidden = c.achievements.length - list.length;
        if (hidden > 0) add(ach, el('p', 'ld-note', '+ ' + hidden + ' more not shown here · all on the Captain\'s Log page'));
        var log = panel('Ship\'s log', 'ld-cap-log');
        var ol = el('ol', 'ld-timeline');
        // Standing orders share this panel: two with a bar, newest entries below.
        var ship = c.ship || {}, orders = (ship.orders || []).filter(function (o) { return o.target; }).slice(0, 2);
        orders.forEach(function (o) {
            add(log, add(el('div', 'ld-order'), el('b', null, o.name), el('small', null, o.text + ' ' + o.done + '/' + o.target + o.unit), bar(o.done / o.target)));
        });
        c.history.slice(0, 6).forEach(function (h, i) { add(ol, add(el('li', 'ld-tl-' + (h.kind || 'x') + (orders.length && i > 2 ? ' ld-extra' : '')), el('small', null, h.ts ? fmtTime(h.ts, { month: 'short', day: 'numeric', hour: undefined, minute: undefined }) : ''), el('b', null, h.label || ''))); });
        add(log, ol);
        var st = c.stats, stats = el('div', 'ld-row ld-cap-stats');
        if (st.lifetime_uptime_seconds) add(stats, stat('Time running', dur(st.lifetime_uptime_seconds)));
        if (st.total_client_encounters !== undefined) add(stats, stat('Visitors welcomed', String(st.total_client_encounters)));
        if (ship.voyage) add(stats, stat('Voyage ' + ship.voyage.n, dur(ship.voyage.sea), ship.voyage.in_port ? 'stopped in port' : 'under way'));
        else add(stats, stat('Voyages', String(ship.voyage_count || 0), ship.records && ship.records.voyage ? 'longest ' + dur(ship.records.voyage.v) : 'in port'));
        if (st.rare_events_witnessed !== undefined) add(stats, stat('Rare sightings', String(st.rare_events_witnessed)));
        if (data.fieldsync.sessions) add(stats, stat('Word from shore', String(data.fieldsync.supply_runs || 0), 'full syncs'));
        add(s, head, add(el('div', 'ld-cap-grid'), ach, log), stats);
        return s;
    };
    function mood(c) {
        var h = new Date(now() * 1000).getHours();
        var y = data.system, lines = [];
        if (data.meta.emergency) return 'ALL HANDS. STANDING WATCH.';
        var v = (c.ship || {}).voyage;
        if (v && !v.in_port) lines.push('VOYAGE ' + v.n + '. UNDER WAY.');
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
        var online = f.uplink === 'internet', syncing = sum.state === 'syncing', updating = sum.state === 'updating';
        var pipe = el('div', 'ld-fs-pipe ld-fs-' + (syncing ? 'sync' : online ? 'online' : 'offline'));
        var node = function (name, sub, cls, svg) { return add(el('div', 'ld-fs-node ' + cls), icon(svg, 'ld-fs-ico'), el('b', null, name), el('small', null, sub)); };
        add(pipe, node('Internet', online ? 'reachable over Ethernet' : f.uplink === 'captive' ? 'Ethernet: login page / restricted' : f.uplink === 'local_only' ? 'Ethernet: local network only' : f.uplink === 'no_address' || f.uplink === 'no_gateway' ? 'Ethernet: no address yet' : f.uplink === 'no_link' ? 'no cable plugged in' : 'not connected', 'ld-fs-net', IC.globe),
            el('div', 'ld-fs-link ld-fs-link1'),
            node('PirateBox', updating ? 'refreshing in the background' : syncing && f.session ? 'syncing ' + f.session.done + '/' + f.session.total : online ? 'connected' : 'offline', 'ld-fs-box', IC.sat),
            el('div', 'ld-fs-link ld-fs-link2'),
            node('Offline cache', f.last_success ? 'saved ' + ago(f.last_success) : 'empty', 'ld-fs-cache', IC.cloud));
        add(s, add(el('div', 'ld-fs-status ld-tone-' + sum.tone), el('h1', null, sum.text), el('p', null, String(sum.detail || '').replace(/\s*Safe to disconnect\.?\s*$/i, '') + (f.safe_to_disconnect && online && !syncing ? ' Safe to unplug the Ethernet cable.' : syncing ? ' Keep the cable connected until this finishes.' : ''))), pipe);
        var sc = f.schedule, PN = { home: 'Home', field: 'Travel / Field', emergency: 'Emergency', manual: 'Manual only' };
        if (sc && sc.profile) {
            var bits = [];
            if (sc.profile === 'manual' || !sc.automatic) bits.push(sc.profile === 'manual' ? 'Automatic updates off' : 'Automatic updates off on this network');
            else bits.push('Auto-updating · ' + PN[sc.profile] + ' profile');
            if (online && sc.automatic && sc.next_due_at) {
                var dn = sc.next_due_at - now();
                bits.push(updating ? 'refreshing now' : dn <= 60 ? 'next check within a minute' : 'next in ' + dur(dn));
            }
            if (online && sc.online_since) bits.push('online ' + dur(now() - sc.online_since) + (sc.sessions_this_connection || sc.routine_this_connection ? ' · ' + (sc.sessions_this_connection || 0) + ' full sync' + (sc.sessions_this_connection === 1 ? '' : 's') + ', ' + (sc.routine_this_connection || 0) + ' routine checks, ' + Math.round((sc.bytes_this_connection || 0) / 1024) + ' KB' : ''));
            if (sc.retries_pending) bits.push(sc.retries_pending + ' retrying');
            add(s, el('p', 'ld-fs-sched', bits.join('  ·  ')));
        }
        if (syncing && f.session) add(s, add(el('div', 'ld-fs-prog'), bar(f.session.total ? f.session.done / f.session.total : 0, 'ld-bar-xp'), el('small', null, f.session.current ? 'now: ' + f.session.current : '')));
        var grid = el('ul', 'ld-fs-sources');
        var word = { fresh: 'Fresh', cached: 'Cached', stale: 'Stale', never: 'Never downloaded' };
        f.providers.forEach(function (p) {
            var age = p.age_s, frac = p.class === 'never' ? 0 : clamp(1 - (age || 0) / 86400, 0.04, 1);
            add(grid, add(el('li', 'ld-fs-src ld-fresh-' + p.class), add(el('div', 'ld-fs-src-top'), el('b', null, p.name), p.official ? el('span', 'ld-off', 'official') : el('span', 'ld-off ld-off-news', p.category === 'news' ? 'news' : '')),
                bar(frac, 'ld-bar-' + p.class),
                add(el('div', 'ld-fs-src-bot'), el('span', 'ld-fs-word', word[p.class] || p.class), el('small', null, p.class === 'never' ? (p.unavailable ? 'not available here' : (p.enabled === false ? 'turned off' : 'waiting for internet')) : (agoS(age) + (p.interval_min ? ' · every ' + (p.interval_min >= 60 ? (p.interval_min / 60) + ' h' : p.interval_min + ' min') : '') + (p.failing ? ' · last try failed, will retry' : ''))))));
        });
        add(s, grid, add(el('div', 'ld-fs-legend'), el('span', null, 'Bar = how recent: full just after an update, empty after 24 h.'),
            add(el('span', 'ld-fresh ld-fresh-fresh'), document.createTextNode('Fresh: within its normal refresh')),
            add(el('span', 'ld-fresh ld-fresh-cached'), document.createTextNode('Cached: older, still useful')),
            add(el('span', 'ld-fresh ld-fresh-stale'), document.createTextNode('Stale: over a day old'))));
        add(s, add(el('div', 'ld-foot'), el('span', 'ld-src', (f.supply_runs || 0) + ' full syncs' + (f.offline_since ? ' · offline since ' + fmtTime(f.offline_since, { weekday: 'short', hour: 'numeric', minute: '2-digit' }) : '') + ' · Offline first. Internet enhanced. Never internet dependent.')));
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
        var yr = +fmtTime(now(), { year: 'numeric', hour: undefined, minute: undefined, hour12: undefined, hourCycle: undefined }) || 2026;
        var historical = m.y && yr - m.y >= 20;
        var cap = el('figcaption', 'ld-atlas-cap');
        add(cap, add(el('div', 'ld-atlas-cap-main'), el('h2', null, m.t),
            el('span', 'ld-kicker', [m.g, m.k && m.k.replace(/-/g, ' ')].filter(Boolean).join(' · '))),
            historical ? el('span', 'ld-atlas-hist', 'Historical map · ' + m.y + ' — borders and names may have changed') : m.y ? el('span', 'ld-atlas-year', m.y) : null,
            el('small', 'ld-atlas-credit', (m.c || '') + (m.l ? ' · ' + m.l : '')));
        add(frame, add(el('div', 'ld-atlas-imgbox'), img));
        add(s, frame, cap);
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
            // Server-side ambient rank (piratebox_display_map_rank): 0 keeps
            // text pages / sheet indexes out of the automatic rotation.
            var rank = typeof m.r === 'number' ? m.r : 1;
            if (rank <= 0) return 0;
            var t = ((m.t || '') + ' ' + (m.p || '')).toLowerCase(), wt = 1;
            if (S.preferLocalMaps) {
                if (local.some(function (x) { return x && t.indexOf(x) !== -1; }) || /pacific northwest/.test(t)) wt = 14;
                else if (m.g === 'United States' || m.g === 'North America') wt = 3;
                else if (m.g === 'World') wt = 4;
            }
            wt *= rank;
            total += wt; return wt;
        });
        if (!total) {
            recentMaps = [];
            var ok = maps.filter(function (m) { return typeof m.r !== 'number' || m.r > 0; });
            var pool = ok.length ? ok : maps;
            return pool[Math.floor(Math.random() * pool.length)];
        }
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
            case 'regional': return !!(data.meta.location && data.meta.location.lat !== null && data.regional);
            case 'news': return data.news.some(function (g) { return g.items.length; });
            case 'mesh': return data.mesh.installed;
            case 'environment': return data.environment.probes.length > 0 || data.environment.light.available;
            case 'navigation': return !!(data.gnss && data.gnss.talking);
            case 'voyage': return !!data.trip && (data.trip.meters.length > 0 || !!(data.trip.now && data.trip.now.course_deg !== null));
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
        stopScrollers();
        var stage = $('ld-stage');
        var node;
        try { node = (R[name] || R.clock)(); }
        catch (e) { node = add(screenShell(name), empty('This screen could not be drawn', 'It will be skipped until new data arrives.')); if (window.console) console.error(e); }
        if (!opts.refresh) node.classList.add('ld-enter');   // new figures replace old ones without a fade
        // Every screen already on the stage leaves - not just the first child.
        // (Before 2026-12-04 only firstElementChild was faded; with rapid
        // navigation that was an already-leaving screen, and the visible one
        // was never removed, so it stayed underneath the next screen.)
        var olds = Array.prototype.slice.call(stage.children);
        if (olds.length && !reducedMotion() && !opts.refresh) {
            olds.forEach(function (old) {
                if (old.classList.contains('ld-leave')) return;
                old.classList.add('ld-leave');
                old.setAttribute('aria-hidden', 'true');
                setTimeout(function () { if (old.parentNode) old.parentNode.removeChild(old); }, 600);
            });
            // Hard cap: never more than one leaving screen behind the new one.
            var leaving = stage.querySelectorAll(':scope > .ld-leave');
            for (var li = 0; li < leaving.length - 1; li++) leaving[li].parentNode.removeChild(leaving[li]);
            stage.appendChild(node);
        } else {
            stage.textContent = '';
            stage.appendChild(node);
        }
        var same = current === name;                           // a new alert while the alerts are up is not a new showing
        current = name;
        document.body.setAttribute('data-screen', name);
        renderRibbon();                                        // before fitting: it decides the height left
        fit(node, name, opts.refresh);
        prepScrollers(node, opts.refresh || same);
        requestAnimationFrame(function () {
            node.classList.remove('ld-enter');
            setTimeout(function () { armScrollers(node, opts.refresh ? Math.max(4000, curDur - (Date.now() - startedAt)) : durationFor(name) * (opts.hold ? 2 : 1)); }, 650);
        });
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
        var prog = $('ld-progress').firstElementChild;
        prog.style.transition = 'none'; prog.style.width = '0%';
        void prog.offsetWidth;
        prog.style.transition = 'width ' + ms + 'ms linear'; prog.style.width = '100%';
    }
    function setPaused(p) {
        paused = p;
        var prog = $('ld-progress').firstElementChild;
        if (p) {
            pausedLeft = Math.max(1000, curDur - (Date.now() - startedAt));
            clearTimeout(timer);
            var w = getComputedStyle(prog).width; prog.style.transition = 'none'; prog.style.width = w;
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
    function renderRibbon() {
        var rib = $('ld-ribbon');
        var items = (data && data.priority) || [];
        var linkStale = data && Date.now() - lastOk > STALE_LINK_MS;
        rib.textContent = '';
        // Emergency Watch shows the alerts themselves; repeating them above it only took room from their text.
        // Extreme alerts without a card keep their banner, and so does everything on small screens.
        var wide = !window.matchMedia('(orientation: portrait), (max-width: 900px)').matches;
        var cards = current === 'alerts' && wide ? alertList().slice(0, 4).map(function (x) { return 'alert_' + x.id; }) : null;
        var shown = items.filter(function (p) { return p.kind !== 'fieldsync' && !(cards && p.kind === 'alert' && (p.level !== 'critical' || cards.indexOf(p.key) !== -1)); });
        if (linkStale) shown.push({ level: 'warning', kind: 'display', title: 'Display not receiving updates', detail: 'Showing information received ' + ago(dataAt) });
        shown.sort(function (a, b) { var o = { critical: 0, warning: 1, info: 2 }; return o[a.level] - o[b.level]; });
        shown.slice(0, 3).forEach(function (p) {
            var label = { hardware: 'PIRATEBOX', mode: 'MODE', alert: 'OFFICIAL ALERT', display: 'DISPLAY' }[p.kind] || '';
            add(rib, add(el('div', 'ld-rib ld-rib-' + p.level + ' ld-rib-' + p.kind), el('span', 'ld-rib-kind', label), el('b', null, p.title), p.detail ? el('span', 'ld-rib-detail', p.detail) : null));
        });
        if (shown.length > 3) {
            var rest = shown.slice(3), off = rest.every(function (p) { return p.kind === 'alert'; });
            add(rib, el('p', 'ld-rib-more', '+' + rest.length + ' more ' + (off ? 'official alert' : 'notice') + (rest.length === 1 ? '' : 's') + ' in effect'));
        }
        rib.hidden = !shown.length;
        document.body.classList.toggle('ld-has-ribbon', !!shown.length);
        document.body.classList.toggle('ld-emergency', !!(data && data.meta.emergency));
    }
    function handlePriority() {
        var items = (data && data.priority) || [];
        renderRibbon();
        // Interrupt once per new (or changed) item; never for FieldSync.
        for (var i = 0; i < items.length; i++) {
            var p = items[i];
            if (p.kind === 'fieldsync' || p.level === 'info' || seen[p.key]) continue;
            markSeen(p.key);
            if (S.profile === 'atlas' && p.kind !== 'hardware' && p.level !== 'critical') continue;
            var to = p.kind === 'hardware' ? 'system' : 'alerts';
            if (to === 'alerts' && current === 'alerts' && someoneReading()) break;   // drawn with the next data, once they are done
            goTo(to, { hold: true });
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
        var t = function () { clk.textContent = fmtTime(now()) + (S.zone === 'utc' ? ' UTC' : ''); };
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
            else if (current && current !== 'atlas' && current !== 'news' && current !== 'clock' && !(current === 'alerts' && someoneReading())) show(current, { refresh: true });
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
    var tx = null, ty = 0;
    document.addEventListener('touchstart', function (e) { tx = e.touches[0].clientX; ty = e.touches[0].clientY; }, { passive: true });
    document.addEventListener('touchend', function (e) {
        if (tx === null || !$('ld-sheet').hidden) return;
        var dx = e.changedTouches[0].clientX - tx, dy = e.changedTouches[0].clientY - ty; tx = null;
        if (Math.abs(dx) > 70 && Math.abs(dx) > 1.5 * Math.abs(dy)) step(dx < 0 ? 1 : -1);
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
        var chk = function (key) { var c = el('input'); c.type = 'checkbox'; c.checked = !!S[key]; c.onchange = function () { S[key] = c.checked; save(); applyPrefs(); if (current && key === 'clock24') show(current, { refresh: true }); }; return c; };
        var prof = el('select');
        Object.keys(PROFILES).forEach(function (k) { var o = el('option', null, PROFILES[k].label); o.value = k; prof.appendChild(o); });
        prof.value = S.profile;
        prof.onchange = function () { S.profile = prof.value; sel.value = S.profile; save(); idx = -1; buildRotation(); step(1); openSettings(); };
        var durI = el('input'); durI.type = 'number'; durI.min = 8; durI.max = 300; durI.value = S.duration;
        durI.onchange = function () { S.duration = clamp(+durI.value || 20, 8, 300); save(); };
        var th = el('select');
        var o0 = el('option', null, 'Same as this device\'s PirateBox theme'); o0.value = ''; th.appendChild(o0);
        (window.PIRATEBOX_THEMES || []).forEach(function (t) { var o = el('option', null, (window.PIRATEBOX_THEME_LABELS || {})[t] || t); o.value = t; th.appendChild(o); });
        th.value = S.theme || '';
        th.onchange = function () {
            S.theme = th.value; save();
            var t = S.theme || (function () { try { return localStorage.getItem('piratebox_theme'); } catch (e) { return null; } })()
                || document.documentElement.getAttribute('data-season-theme');
            if (t && t !== 'default') document.documentElement.setAttribute('data-theme', t); else document.documentElement.removeAttribute('data-theme');
            show(current, { refresh: true });
        };
        var opts = function (pairs, key, after) {
            var sl = el('select');
            pairs.forEach(function (x) { var o = el('option', null, x[1]); o.value = x[0]; sl.appendChild(o); });
            sl.value = S[key];
            sl.onchange = function () { S[key] = sl.value; save(); applyPrefs(); if (current) show(current, { refresh: true }); };
            return sl;
        };
        var unitsSel = opts([['site', 'Same as PirateBox'], ['imperial', 'Imperial (°F, mph, miles)'], ['metric', 'Metric (°C, km/h, km)']], 'units');
        var zoneSel = opts([['local', 'Local time (' + ((data && data.clock.tz) || 'configured zone') + ')'], ['utc', 'UTC']], 'zone');
        var viewSel = opts([['auto', 'Automatic – balanced'], ['desktop', 'Desktop – smaller text, more on screen'], ['tv', 'TV – large text for across the room']], 'view');
        var mot = el('input'); mot.type = 'checkbox'; mot.checked = document.documentElement.getAttribute('data-motion') !== 'off';
        mot.onchange = function () {
            try { if (mot.checked) localStorage.removeItem('piratebox_motion'); else localStorage.setItem('piratebox_motion', 'off'); } catch (e) { }
            if (mot.checked) document.documentElement.removeAttribute('data-motion'); else document.documentElement.setAttribute('data-motion', 'off');
        };
        add(form, row('Profile', prof), row('Seconds per screen', durI, 'Atlas, news and alerts get a little longer by default.'), row('Theme on this display', th),
            row('Viewing distance', viewSel, 'Text size and density. Saved on this device only, so a monitor and a TV can differ.'),
            row('Theme animations', mot, 'Shared with the rest of PirateBox on this device. Reduced-motion settings always win.'),
            row('Show progress bar', chk('showProgress')), row('Show screen title and position', chk('showTitle')),
            row('Skip screens with no information', chk('skipEmpty'), 'Emergency Watch is never skipped.'),
            row('24-hour clock', chk('clock24')), row('Units', unitsSel, 'PirateBox setting is currently ' + (data && data.meta.temp_unit === 'F' ? 'imperial (°F)' : 'metric (°C)') + '.'),
            row('Times shown in', zoneSel, 'Always PirateBox\'s own clock; this only picks the zone.'),
            row('Prefer maps of this area', chk('preferLocalMaps')));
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
        add(box, el('p', 'ld-fine', 'Settings are saved in this browser only, so each screen can show its own profile and theme. Bookmark ?profile=atlas&theme=mariner&view=tv&kiosk=1 to start a display directly.'));
        prof.focus();
    }
    function applyPrefs() {
        document.body.classList.toggle('ld-no-progress', !S.showProgress);
        document.body.classList.toggle('ld-no-title', !S.showTitle);
        document.body.style.setProperty('--ld-k', VIEWS[S.view].k);
        document.body.setAttribute('data-view', S.view);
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

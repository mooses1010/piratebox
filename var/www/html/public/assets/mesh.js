/* PirateBox Mesh Communications - visitor application (docs/MESH-DESIGN.md §15-16).
 *
 * Renders the eight tabs of /mesh/ from one sanitised feed
 * (piratebox_mesh_feed()) and keeps it live with ?fetch=feed&since=<seq>
 * every 10 s while the page is visible. Read-only: nothing here can transmit
 * or change anything.
 *
 * Untrusted text (message bodies, node and channel names) reaches the page
 * only through textContent / setAttribute - never innerHTML.
 * Offline: no CDN, no fonts, no tiles.
 *
 * Honesty rules for charts: an hour PirateBox was not listening is drawn as
 * "not collected" (hatched), never as zero; ranges longer than the data
 * PirateBox actually holds are not offered.
 */
(function () {
    'use strict';
    var app = document.getElementById('mesh-app');
    var bootEl = document.getElementById('mesh-boot');
    if (!app || !bootEl) return;
    var boot;
    try { boot = JSON.parse(bootEl.textContent); } catch (e) { return; }
    app.classList.add('mesh-js');

    var root = boot.feed, home = boot.home, tz = boot.tz || undefined, preview = !!boot.preview;
    var skew = root.now - Date.now() / 1000;          // PirateBox's clock is authoritative

    // ------------------------------------------------------------ several radios (2026-12-10)
    // One radio: the feed is used as it always was. Several: the visitor picks
    // one radio, or "All radios" - a view assembled here from the per-radio
    // feeds: channels stay per radio (same name, different radio = different
    // channel), the same message heard by two radios is shown once (the daemon's
    // opaque dedupe key), a node heard by two radios is one node, and counts come
    // from the daemon's de-duplicated totals. Packets are never summed.
    var view = 'all';
    try { view = sessionStorage.getItem('pbMeshView') || 'all'; } catch (e) { view = 'all'; }
    function radios() { return root.radios || []; }
    // the earlier-history archive is not a radio: one radio plus it is the single-radio view
    function multi() { return radios().filter(function (r) { return r.designation !== 'archive'; }).length > 1; }
    function chanOf(r, i) { for (var k = 0; k < (r.channels || []).length; k++) if (r.channels[k].index === i) return r.channels[k].name; return 'Channel ' + i; }
    function deriveFeed() {
        if (!multi()) { view = 'all'; return root; }
        var R = radios(), shared = { now: root.now, running: root.running, installed: root.installed, web_tx_enabled: root.web_tx_enabled,
            radios: R, combined: root.combined || {}, primary: root.primary };
        var pick = R.filter(function (r) { return r.ref === view; })[0];
        if (pick) return Object.assign({}, pick, shared, { viewLabel: pick.label });
        view = 'all';
        var prim = R.filter(function (r) { return r.ref === root.primary; })[0] || R[0];
        var f = Object.assign({}, prim, shared, { allRadios: true, historyLabel: prim.label });
        var chans = [], msgs = [], byKey = {}, nodes = [], byNode = {};
        R.forEach(function (r, pos) {
            var tag = r.label;
            (r.channels || []).forEach(function (c) { chans.push(Object.assign({}, c, { index: pos * 100 + c.index, name: c.name + ' · ' + tag, radioLabel: tag })); });
            (r.messages || []).forEach(function (m) {
                if (m.mkey && byKey[m.mkey]) { if (byKey[m.mkey].via.indexOf(tag) < 0) byKey[m.mkey].via.push(tag); return; }
                var c = Object.assign({}, m, { channel: pos * 100 + m.channel, seq: pos * 1e7 + m.seq, via: [tag],
                    channel_name: (m.channel_name || chanOf(r, m.channel)) + ' · ' + tag, proto: m.proto || r.protocol });
                if (m.mkey) byKey[m.mkey] = c;
                msgs.push(c);
            });
            (r.nodes || []).forEach(function (n) {
                var k = n.nkey || (r.ref + ':' + (n.node_id || n.name || n.short || ''));
                var cur = byNode[k];
                if (cur) {
                    cur.sources.push(tag);
                    if ((n.last_heard || 0) > (cur.last_heard || 0)) { var src = cur.sources; Object.assign(cur, n, { sources: src }); }
                    return;
                }
                byNode[k] = Object.assign({}, n, { sources: [tag], key: k });
                nodes.push(byNode[k]);
            });
        });
        msgs.sort(function (a, b) { return (a.rx_time - b.rx_time) || (a.seq - b.seq); });
        f.channels = chans; f.messages = msgs; f.nodes = nodes;
        var a = Object.assign({}, prim.activity || {}), cm = root.combined || {};
        ['heard_15m', 'heard_1h', 'heard_24h', 'heard_ever', 'public_messages_24h'].forEach(function (k) { if (cm[k] !== undefined) a[k] = cm[k]; });
        delete a.packets_1h; delete a.packets_24h;          // one packet heard by two radios is one transmission
        f.activity = a;
        var lv = R.filter(function (r) { return r.live && r.state === 'connected'; });
        if (lv.length && f.state !== 'connected') f = Object.assign(f, { state: 'connected' });
        return f;
    }
    var feed = deriveFeed();
    var messages = feed.messages.slice();
    var maxSeq = messages.reduce(function (a, m) { return Math.max(a, m.seq); }, 0);
    var SEEN_BASE = preview ? 'pbMeshSeenPreview' : 'pbMeshSeen', SEEN_KEY, seen;
    function loadSeen() {
        SEEN_KEY = SEEN_BASE + (multi() ? ':' + view : '');
        seen = null;
        try { seen = JSON.parse(localStorage.getItem(SEEN_KEY) || 'null'); } catch (e) { seen = null; }
        if (!seen || typeof seen !== 'object') {        // first visit: nothing is "unread"
            seen = {};
            messages.forEach(function (m) { seen[m.channel] = Math.max(seen[m.channel] || 0, m.seq); });
        }
    }
    loadSeen();
    function switchView(v) {
        view = v;
        try { sessionStorage.setItem('pbMeshView', v); } catch (e) { /* private mode */ }
        feed = deriveFeed();
        messages = feed.messages.slice();
        filter = 'all';
        mapApi = null;
        loadSeen();
        render(current);
        badges();
    }
    var current = 'overview', filter = 'all', range = { activity: 24, telemetry: 24 };
    var nodeSort = 'heard', nodeFilter = 'all', nodeQuery = '', openNodes = {};
    var mapApi = null, feedOk = true, newBelow = 0;

    // ---------------------------------------------------------------- helpers
    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined && text !== null) e.textContent = String(text);
        return e;
    }
    function add(p) { for (var i = 1; i < arguments.length; i++) if (arguments[i]) p.appendChild(arguments[i]); return p; }
    // add() returns the PARENT (for building: add(el('div'), a, b)). put() returns
    // the CHILD (for "create inside this container and keep a handle to it").
    // Using add() for the second case appended everything beside the card
    // instead of inside it (2026-12-06 Mesh layout regression).
    function put(p, c) { p.appendChild(c); return c; }
    function clear(e) { while (e.firstChild) e.removeChild(e.firstChild); return e; }
    function nowS() { return Date.now() / 1000 + skew; }
    function has(v) { return v !== null && v !== undefined; }
    function ago(t) {
        if (!t) return 'never';
        var d = Math.max(0, nowS() - t);
        if (d < 45) return 'just now';
        if (d < 3600) return Math.round(d / 60) + ' min ago';
        if (d < 86400) return Math.round(d / 3600) + ' h ago';
        return Math.round(d / 86400) + ' d ago';
    }
    function dur(s) {
        s = Math.max(0, Math.round(s));
        if (s < 60) return s + ' s';
        if (s < 3600) return Math.floor(s / 60) + ' min';
        if (s < 86400) return Math.floor(s / 3600) + ' h ' + Math.floor(s % 3600 / 60) + ' min';
        return Math.floor(s / 86400) + ' d ' + Math.floor(s % 86400 / 3600) + ' h';
    }
    function fmt(t, o, lang) {
        try { return new Intl.DateTimeFormat(lang, Object.assign({ timeZone: tz }, o)).format(new Date(t * 1000)); }
        catch (e) { return new Date(t * 1000).toLocaleString(); }
    }
    function clock(t) { return t ? fmt(t, { hour: '2-digit', minute: '2-digit' }) : ''; }
    // The calendar day of t in PirateBox's zone: {y, n}, n counting days. Never
    // "24 hours ago": a day with a clock change has 23 or 25 hours.
    function calDay(t) {
        var d = new Date(t * 1000), y = d.getFullYear(), m = d.getMonth() + 1, a = d.getDate();
        try {
            new Intl.DateTimeFormat('en-US', { timeZone: tz, calendar: 'gregory', year: 'numeric', month: 'numeric', day: 'numeric' }).formatToParts(d)
                .forEach(function (p) { if (p.type === 'year') y = +p.value; else if (p.type === 'month') m = +p.value; else if (p.type === 'day') a = +p.value; });
        } catch (e) { /* the viewer's own calendar, like fmt() */ }
        return { y: y, n: Math.round(Date.UTC(y, m - 1, a) / 86400000) };
    }
    // o, plus the year if t is not in the current one
    function withYear(t, o) { return calDay(t).y === calDay(nowS()).y ? o : Object.assign({ year: 'numeric' }, o); }
    function day(t) { return fmt(t, withYear(t, { weekday: 'long', month: 'short', day: 'numeric' })); }
    function full(t) { return fmt(t, withYear(t, { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })); }
    // Language of stamp(): the page's. A browser in that language keeps its own
    // regional form (US or British English); any other keeps its 12/24-hour habit.
    var stampLang, stampCycle = {};
    (function () {
        try {
            var r = new Intl.DateTimeFormat(undefined, { hour: 'numeric' }).resolvedOptions(), page = boot.lang || 'en';
            if (r.locale.split('-')[0] === page) return;
            stampLang = page;
            if (r.hourCycle) stampCycle = { hourCycle: r.hourCycle };
        } catch (e) { /* the browser's defaults */ }
    }());
    // A time that says its day: "Today, 2:29 PM", "Yesterday, 1:00 AM",
    // "Dec 17, 9:28 PM", with the year if it is another one.
    function stamp(t) {
        if (!t) return '';
        var back = calDay(nowS()).n - calDay(t).n, hm = Object.assign({ hour: 'numeric', minute: '2-digit' }, stampCycle);
        if (back === 0) return say('at_today', { t: fmt(t, hm, stampLang) });
        if (back === 1) return say('at_yesterday', { t: fmt(t, hm, stampLang) });
        return fmt(t, withYear(t, Object.assign({ month: 'short', day: 'numeric' }, hm)), stampLang);
    }
    function protoName(p) { return p === 'meshcore' ? 'MeshCore' : (p === 'meshtastic' ? 'Meshtastic' : ''); }
    function card(title, note, cls) {
        var c = el('section', 'mesh-card' + (cls ? ' ' + cls : ''));
        if (title) {
            var h = add(el('div', 'mesh-card-head'), el('h2', null, title));
            if (note) add(h, el('span', 'mesh-card-note', note));
            add(c, h);
        }
        return c;
    }
    function none(text) { return el('p', 'mesh-none', text); }
    function dl(pairs) {
        var d = el('dl', 'mesh-dl');
        pairs.forEach(function (p) { if (p && has(p[1]) && p[1] !== '') add(d, el('dt', null, p[0]), el('dd', null, p[1])); });
        return d;
    }
    function metric(label, value, sub, tone) {
        return add(el('div', 'mesh-metric' + (tone ? ' mesh-metric-' + tone : '')), el('span', 'mesh-metric-l', label),
            el('span', 'mesh-metric-v', value), sub ? el('span', 'mesh-metric-s', sub) : null);
    }
    function pill(text, tone) { return el('span', 'mesh-pill' + (tone ? ' mesh-tone-' + tone : ''), text || null); }
    function live(active, big) { var s = el('span', 'mesh-live' + (big ? ' mesh-live-lg' : '') + (active ? ' is-active' : '')); s.setAttribute('aria-hidden', 'true'); return s; }
    function more(summary, body) {
        var d = el('details', 'mesh-more');
        add(d, el('summary', null, summary));
        body.forEach(function (b) { add(d, typeof b === 'string' ? el('p', null, b) : b); });
        return d;
    }
    function link(text, href, cls) { var a = el('a', cls, text); a.href = href; return a; }
    function hue(s) { var h = 0; s = String(s || ''); for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360; return h; }
    function initials(f) { var s = (f.short || f.name || '?').trim(); return Array.from(s).slice(0, 2).join(''); }

    // ---------------------------------------------------------------- state model
    function A() { return feed.activity || {}; }
    function readable() { return feed.channels.filter(function (c) { return c.readable; }); }
    function linkState() {
        var s = feed.state, a = A();
        if (!feedOk) return { key: 'offline', tone: 'warn', label: 'Can\'t reach PirateBox', text: 'This page lost contact with PirateBox. It shows what it last received and retries automatically.' };
        if (!feed.running) return { key: 'down', tone: 'bad', label: 'Mesh service not running', text: 'PirateBox\'s mesh service is not running, so nothing new can be received.' };
        if (s === 'identifying' || s === 'connecting') return { key: 'init', tone: 'warn', label: 'Radio starting up', text: 'A radio is plugged in and PirateBox is loading its settings. This can take up to a minute after the radio is connected.' };
        if (s === 'disconnected' || s === 'error') return { key: 'disc', tone: 'warn', label: 'Radio disconnected', text: 'No radio is connected right now. Messages PirateBox stored earlier are still shown.' };
        if (s !== 'connected') return { key: 'none', tone: 'muted', label: 'No radio connected', text: 'When a Meshtastic or MeshCore radio is plugged into PirateBox, what it hears appears here.' };
        var last = a.last_packet_at;
        if (a.heard_15m === undefined) return { key: 'listen', tone: 'ok', label: 'Listening', text: 'PirateBox is connected to its radio and listening.' };
        if (!last || nowS() - last > 900) return { key: 'quiet', tone: 'ok', label: 'Listening · quiet', text: 'Connected and listening, but nothing has been heard ' + (last ? 'for ' + dur(nowS() - last) : 'yet') + '. Packets and messages appear automatically when the mesh is active.' };
        return { key: 'active', tone: 'ok', label: 'Listening · mesh active', text: a.heard_15m + ' node' + (a.heard_15m === 1 ? '' : 's') + ' heard in the last 15 minutes; last packet ' + ago(last) + '.' };
    }
    function radioLabel() {
        var lk = feed.link || {}, parts = [lk.placement === 'internal' ? 'PirateBox\'s internal radio' : lk.placement === 'unverified' ? 'Radio (checking its identity)' : 'External radio'];
        if (feed.identity && feed.identity.name) parts.push(feed.identity.name);
        if (feed.protocol) parts.push(protoName(feed.protocol));
        return parts.join(' · ');
    }
    function chanName(i) {
        for (var k = 0; k < feed.channels.length; k++) if (feed.channels[k].index === i) return feed.channels[k].name;
        for (var j = messages.length - 1; j >= 0; j--) if (messages[j].channel === i && messages[j].channel_name) return messages[j].channel_name;
        return 'Channel ' + i;
    }
    function unread(ch) {
        var n = 0;
        messages.forEach(function (m) { if (!m.mine && (ch === undefined || m.channel === ch) && m.seq > (seen[m.channel] || 0)) n++; });
        return n;
    }
    function markSeen() {
        messages.forEach(function (m) { if (filter === 'all' || filter === m.channel) seen[m.channel] = Math.max(seen[m.channel] || 0, m.seq); });
        try { localStorage.setItem(SEEN_KEY, JSON.stringify(seen)); } catch (e) { /* private mode */ }
        badges();
    }
    function badges() {
        var b = app.querySelector('[data-badge="messages"]'), n = unread();
        if (b) { b.hidden = !n || current === 'messages'; b.textContent = n > 99 ? '99+' : String(n); }
        document.title = (n && current !== 'messages' ? '(' + n + ') ' : '') + 'Mesh Communications - PirateBox';
    }

    // ---------------------------------------------------------------- status strip
    function renderBar() {
        var bar = app.querySelector('[data-render="bar"]');
        if (!bar) return;
        var L = linkState();
        clear(bar);
        if (multi()) {
            var sel = el('select', 'mesh-radio-pick');
            sel.setAttribute('aria-label', 'Which radio to show');
            [['all', 'All radios (' + radios().length + ')']].concat(radios().map(function (r) {
                return [r.ref, r.label + (r.designation === 'internal' ? ' · internal' : '') + (r.live ? '' : ' · history only')];
            })).forEach(function (o) { var op = el('option', null, o[1]); op.value = o[0]; if (o[0] === view) op.selected = true; sel.appendChild(op); });
            sel.addEventListener('change', function () { switchView(sel.value); });
            add(bar, sel);
        }
        add(bar, add(pill(null, L.tone), live(L.key === 'active'), el('span', null, L.label)));
        if (feed.state === 'connected' && !feed.allRadios) add(bar, pill(radioLabel(), 'quiet'));
        var r = readable();
        if (r.length === 1) add(bar, pill(r[0].name, 'quiet'));
        add(bar, pill(feed.web_tx_enabled ? 'Sending with pass' : 'Receive-only', 'quiet'));
    }

    // ---------------------------------------------------------------- tabs
    var TABS = ['overview', 'messages', 'channels', 'nodes', 'map', 'telemetry', 'activity', 'radio'];
    function show(tab) {
        if (TABS.indexOf(tab) < 0) tab = 'overview';
        current = tab;
        Array.prototype.forEach.call(app.querySelectorAll('[data-panel]'), function (p) { p.classList.toggle('is-active', p.getAttribute('data-panel') === tab); });
        Array.prototype.forEach.call(app.querySelectorAll('[data-tab]'), function (a) {
            var on = a.getAttribute('data-tab') === tab;
            a.classList.toggle('is-active', on);
            if (on) { a.setAttribute('aria-current', 'page'); if (a.scrollIntoView && a.parentNode.scrollWidth > a.parentNode.clientWidth) a.scrollIntoView({ block: 'nearest', inline: 'nearest' }); }
            else a.removeAttribute('aria-current');
        });
        render(tab);
        if (tab === 'messages') { markSeen(); scrollChat(true); }
        badges();
    }
    window.addEventListener('hashchange', function () { show(location.hash.slice(1)); });
    function slot(name) { return app.querySelector('[data-render="' + name + '"]'); }
    var RENDER = {};
    function render(tab) { renderBar(); if (RENDER[tab]) RENDER[tab](); }

    // ---------------------------------------------------------------- charts
    // history rows: [hour, packets, publicMsgs, nodes, chUtil, airTx, minutesListening]
    function collected(r) { return has(r[1]) && (!has(r[6]) || r[6] > 0 || r[1] > 0); }
    function history(hours) { return (A().history || []).slice(-hours); }
    function heldHours() {
        var h = A().history || [];
        for (var i = 0; i < h.length; i++) if (collected(h[i])) return h.length - i;
        return 0;
    }
    function niceMax(v) {
        if (v <= 0) return 1;
        var p = Math.pow(10, Math.floor(Math.log10(v))), n = v / p;
        return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
    }
    /** opts: idx, label, unit, kind 'bar'|'line', dp */
    function chart(rows, opts) {
        // 480 units wide: drawn close to 1:1 in a half-width card, so the 13-unit
        // axis labels stay readable (at 640 they shrank to ~7 px).
        var W = 480, H = 176, L = 44, R = 8, T = 12, B = 26, NS = 'http://www.w3.org/2000/svg';
        var vals = rows.map(function (r) { return collected(r) && has(r[opts.idx]) ? r[opts.idx] : null; });
        var got = vals.filter(has);
        var box = el('figure', 'mesh-chart');
        var head = add(el('figcaption', 'mesh-chart-head'), el('b', null, opts.label));
        add(box, head);
        if (!got.length) {
            add(box, el('p', 'mesh-none', rows.some(collected) ? 'No readings in this period.' : 'PirateBox was not collecting during this period.'));
            return box;
        }
        var dp = opts.dp || 0, u = opts.unit || '';
        var f = function (v) { return (dp ? v.toFixed(dp) : Math.round(v)) + u; };
        var peak = Math.max.apply(null, got), avg = got.reduce(function (a, b) { return a + b; }, 0) / got.length, last = got[got.length - 1];
        add(head, el('span', 'mesh-chart-sum', (opts.kind === 'line' ? 'latest ' + f(last) + ' · ' : '') + 'avg ' + f(avg) + ' · peak ' + f(peak)));
        var mx = niceMax(peak);
        var s = document.createElementNS(NS, 'svg');
        s.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
        s.setAttribute('class', 'mesh-chart-svg');
        s.setAttribute('role', 'img');
        s.setAttribute('aria-label', opts.label + ' over ' + rows.length + ' hours: average ' + f(avg) + ', peak ' + f(peak));
        function S(tag, a, text) { var e = document.createElementNS(NS, tag); for (var k in a) e.setAttribute(k, a[k]); if (text !== undefined) e.textContent = text; s.appendChild(e); return e; }
        var pw = W - L - R, ph = H - T - B, bw = pw / rows.length;
        [0, 0.5, 1].forEach(function (k) {
            var y = T + ph - k * ph;
            S('line', { x1: L, x2: W - R, y1: y, y2: y, class: k === 0 ? 'mesh-axis' : 'mesh-gridline' });
            S('text', { x: L - 6, y: y + 4, class: 'mesh-tick', 'text-anchor': 'end' }, (dp && mx < 10 ? (mx * k).toFixed(1) : Math.round(mx * k)) + u);
        });
        var readout;
        var step = rows.length > 48 ? 24 : (rows.length > 12 ? 6 : 3);
        rows.forEach(function (r, i) {
            var x = L + i * bw, v = vals[i];
            var hr = (parseInt(fmt(r[0], { hour: 'numeric', hourCycle: 'h23' }), 10) || 0) % 24;
            if (!collected(r)) S('rect', { x: x, y: T, width: Math.max(1, bw), height: ph, class: 'mesh-gap' });
            if (hr % step === 0 && (rows.length <= 48 || hr === 0)) {
                S('line', { x1: x, x2: x, y1: T + ph, y2: T + ph + 4, class: 'mesh-axis' });
                S('text', { x: x, y: H - 6, class: 'mesh-tick', 'text-anchor': 'middle' }, rows.length > 48 ? fmt(r[0], { weekday: 'short' }) : fmt(r[0], { hour: '2-digit', minute: '2-digit' }));
            }
            if (opts.kind !== 'line' && has(v)) {
                var hgt = v ? Math.max(1.5, v / mx * ph) : 1;
                S('rect', { x: x + bw * 0.12, y: T + ph - hgt, width: Math.max(1, bw * 0.76), height: hgt, class: 'mesh-barcol' + (v ? '' : ' is-zero') });
            }
            var hit = S('rect', { x: x, y: T, width: Math.max(1, bw), height: ph, class: 'mesh-hit' });
            var tt = document.createElementNS(NS, 'title');
            tt.textContent = fmt(r[0], { weekday: 'short', hour: '2-digit', minute: '2-digit' }) + ': ' + (collected(r) ? (has(v) ? f(v) : 'no reading') : 'not collected');
            hit.appendChild(tt);
            hit.addEventListener('click', function () { readout.textContent = tt.textContent; });
            hit.addEventListener('mouseenter', function () { readout.textContent = tt.textContent; });
        });
        if (opts.kind === 'line') {
            var d = '', pen = false;
            vals.forEach(function (v, i) {
                if (!has(v)) { pen = false; return; }
                var x = L + i * bw + bw / 2, y = T + ph - Math.min(1, v / mx) * ph;
                d += (pen ? 'L' : 'M') + x.toFixed(1) + ' ' + y.toFixed(1);
                pen = true;
            });
            S('path', { d: d, class: 'mesh-line' });
        }
        add(box, s);
        var gaps = rows.some(function (r) { return !collected(r); }), zeros = vals.some(function (v) { return v === 0; });
        if (gaps || zeros) add(box, el('p', 'mesh-chart-key', [gaps ? 'Shaded hours: PirateBox was not listening (no data, not zero).' : '', zeros && opts.kind !== 'line' ? 'A thin line: listened, and the count was zero.' : ''].filter(Boolean).join(' ')));
        readout = put(box, el('div', 'mesh-chart-readout', 'Hover or tap a column for its value.'));
        readout.setAttribute('aria-live', 'polite');
        return box;
    }
    function rangeControl(key, redraw) {
        var held = heldHours(), wrap = el('div', 'mesh-seg');
        wrap.setAttribute('role', 'group');
        wrap.setAttribute('aria-label', 'Time range');
        [[12, '12 h'], [24, '24 h'], [168, '7 days']].forEach(function (o) {
            var b = el('button', range[key] === o[0] ? 'is-active' : null, o[1]);
            b.type = 'button';
            b.setAttribute('aria-pressed', range[key] === o[0] ? 'true' : 'false');
            if (o[0] > 24 && held <= 24) { b.disabled = true; b.title = 'PirateBox holds ' + held + ' hours of data so far'; }
            b.addEventListener('click', function () { range[key] = o[0]; redraw(); });
            add(wrap, b);
        });
        return wrap;
    }
    function coverageNote(hours) {
        var rows = history(hours), got = rows.filter(collected).length;
        return got >= rows.length ? 'PirateBox was listening for the whole period.'
            : 'PirateBox was listening for ' + got + ' of these ' + rows.length + ' hours. Hatched columns were not collected (no radio connected, or PirateBox was off); they are not zero.';
    }

    // ---------------------------------------------------------------- overview
    RENDER.overview = function () {
        // Layout (2026-12-06): status + channel row, an auto-fitting metric
        // strip (3-6 across on desktop, 2 on phones), then the conversation
        // beside the activity chart. Each row is its own grid so a missing
        // metric never leaves a hole or stretches a card.
        var s = clear(slot('overview')), a = A(), L = linkState(), r = readable();
        var top = put(s, el('div', 'mesh-ov-top'));
        var hero = put(top, card(null, null, 'mesh-hero mesh-hero-' + L.tone));
        add(hero, add(el('div', 'mesh-hero-state'), live(L.key === 'active', true), el('h2', null, L.label)));
        add(hero, el('p', 'mesh-hero-text', L.text));
        if (feed.state === 'connected') add(hero, el('p', 'mesh-hero-sub', radioLabel() + (feed.since ? ' · connected ' + dur(nowS() - feed.since) : '')));
        add(hero, el('p', 'mesh-hero-sub', feed.web_tx_enabled ? 'Website sending is on for approved channels.' : 'Receive-only: PirateBox listens and does not send from this website.'));
        var ch = put(top, card('Public channels', null));
        if (!feed.visibility.public_conversation) add(ch, none('The operator has not opened any channel to visitors.'));
        else if (!r.length) add(ch, none(feed.state === 'connected' ? 'Waiting for the radio\'s channel list…' : 'Connect a radio to see its public channel.'));
        else r.slice(0, 3).forEach(function (c) {
            var u = unread(c.index);
            var row = add(link('', '#messages', 'mesh-chan-link'), el('b', null, c.name),
                el('span', 'mesh-chan-link-sub', (c.standard ? 'standard public channel' : 'opened by the operator') + (feed.protocol ? ' · ' + protoName(feed.protocol) : '')));
            row.addEventListener('click', function () { filter = c.index; });
            if (u) add(row, el('span', 'mesh-badge', u));
            add(ch, row);
        });
        if (feed.allRadios) radiosCard(put(s, el('div', 'mesh-grid')));
        var mx = put(s, el('div', 'mesh-metrics'));
        mx.setAttribute('role', 'list');
        function m(node) { node.setAttribute('role', 'listitem'); add(mx, node); }
        var isLive = feed.state === 'connected';
        if (a.heard_15m !== undefined && !isLive) {
            // No radio: say what PirateBox heard while it had one - never "0 heard now".
            m(metric('Nodes heard · 24 h', String(a.heard_24h || 0), 'while a radio was connected'));
            m(metric('Packets · 24 h', String(a.packets_24h || 0), a.last_packet_at ? 'last ' + ago(a.last_packet_at) : 'none recorded'));
            m(metric('Public messages · 24 h', String(a.public_messages_24h || 0), messages.length + ' stored on PirateBox'));
            m(metric('Listening now', 'No', 'no radio connected - nothing new is being received', 'warn'));
        } else if (a.heard_15m !== undefined) {
            m(metric('Nodes heard · 15 min', String(a.heard_15m), a.heard_1h + ' in 1 h · ' + a.heard_24h + ' in 24 h', a.heard_15m ? 'ok' : null));
            m(metric('Packets · 1 h', String(a.packets_1h || 0), (a.packets_24h || 0) + ' in 24 h · last ' + ago(a.last_packet_at)));
            m(metric('Public messages · 24 h', String(a.public_messages_24h || 0), messages.length + ' stored on PirateBox'));
        } else m(metric('Public messages', String(messages.length), 'stored on PirateBox'));
        if (feed.radio && has(feed.radio.channel_util)) m(metric('Channel use', feed.radio.channel_util + '%', 'airtime busy nearby, measured by the radio'));
        if (feed.state === 'connected' && feed.since) m(metric('Link uptime', dur(nowS() - feed.since), 'since ' + stamp(feed.since)));
        if (feed.radio && feed.radio.power) m(metric('Radio power', feed.radio.power === 'external' ? 'External' : (has(feed.radio.battery) ? feed.radio.battery + '%' : 'Battery'), feed.radio.power === 'external' ? 'plugged in' : 'on its own battery'));

        mx.setAttribute('data-count', String(mx.children.length));
        var low = put(s, el('div', 'mesh-ov-low'));
        var conv = put(low, card('Latest public messages', messages.length > 1 ? 'newest first' : null));
        // an overview, not a conversation: the newest message on top
        var recent = messages.slice().sort(function (x, y) { return (y.rx_time - x.rx_time) || (y.seq - x.seq); }).slice(0, 5);
        if (!recent.length) add(conv, listening());
        else {
            var ol = put(conv, el('ol', 'mesh-chat mesh-chat-compact'));
            recent.forEach(function (m2, i) { add(ol, msgItem(m2, recent[i - 1], true)); });
        }
        add(conv, link('Open the conversation →', '#messages', 'mesh-cta'));
        var act = put(low, card('Activity · 24 h', null));
        if (a.history && a.history.length) add(act, chart(history(24), { idx: 1, label: 'Packets per hour' }));
        else add(act, none(a.heard_15m === undefined ? 'The operator keeps activity charts private.' : 'No activity history yet.'));
        add(act, link('Network activity →', '#activity', 'mesh-cta'));
    };
    function listening() {
        var L = linkState(), on = ['active', 'quiet', 'listen'].indexOf(L.key) >= 0;
        var box = el('div', 'mesh-listening');
        var radar = add(el('div', 'mesh-radar' + (on ? ' is-on' : '')), el('span'));
        radar.setAttribute('aria-hidden', 'true');
        add(box, radar);
        var t = put(box, el('div'));
        if (!feed.visibility.public_conversation) add(t, el('p', null, 'The operator has not opened any mesh channel to visitors.'));
        else if (on) {
            add(t, el('p', 'mesh-listening-h', 'Listening on ' + (readable().map(function (c) { return c.name; }).join(', ') || 'the public channel')));
            add(t, el('p', 'muted', 'No public messages yet. They appear here automatically as soon as someone writes on the channel - no need to reload.'));
        } else add(t, el('p', null, L.text));
        return box;
    }

    // ---------------------------------------------------------------- messages
    function routeText(m) {
        if (m.route === 'mqtt') return 'via internet (MQTT)';
        if (m.route === 'direct') return 'heard directly';
        if (m.route === 'relayed') return 'relayed' + (m.hops ? ' · ' + m.hops + ' hop' + (m.hops === 1 ? '' : 's') : '');
        return has(m.hops) ? m.hops + ' hop' + (m.hops === 1 ? '' : 's') : '';
    }
    function msgItem(m, prev, compact) {
        var grouped = prev && !m.mine && prev.from.name === m.from.name && prev.channel === m.channel && Math.abs(m.rx_time - prev.rx_time) < 300;
        var li = el('li', 'mesh-msg' + (m.mine ? ' mesh-mine' : '') + (grouped ? ' is-grouped' : ''));
        li.setAttribute('data-seq', m.seq);
        var av = el('span', 'mesh-avatar' + (grouped ? ' is-spacer' : ''), grouped ? '' : initials(m.from));
        av.setAttribute('aria-hidden', 'true');
        av.style.setProperty('--h', hue(m.from.name));
        var body = el('div', 'mesh-msg-body');
        var time = el('time', 'mesh-time', compact ? stamp(m.rx_time) : clock(m.rx_time));
        time.setAttribute('datetime', new Date(m.rx_time * 1000).toISOString());
        time.title = full(m.rx_time);
        var head = add(el('div', 'mesh-msg-head' + (grouped ? ' is-grouped' : '')), grouped ? null : el('b', 'mesh-sender', m.from.name),
            !grouped && m.from.short && m.from.short !== m.from.name ? el('span', 'mesh-short', m.from.short) : null, time);
        add(body, head, el('div', 'mesh-msg-text', m.text));
        var meta = [];
        if (compact || (filter === 'all' && readable().length !== 1)) meta.push(m.channel_name || chanName(m.channel));
        var rt = m.mine ? '' : routeText(m);
        if (rt) meta.push(rt);
        if (!m.mine && has(m.snr)) meta.push('SNR ' + m.snr + ' dB');
        if (m.via && m.via.length > 1) meta.push('heard by ' + m.via.length + ' radios');
        if (compact) add(body, el('div', 'mesh-meta', meta.join(' · ')));
        else {
            var tech = el('details', 'mesh-tech');
            add(tech, el('summary', null, meta.join(' · ') || 'details'));
            add(tech, dl([['Received by PirateBox', full(m.rx_time)], ['Channel', m.channel_name || chanName(m.channel)],
                ['Protocol', protoName(m.proto || feed.protocol) || null], ['Path', routeText(m) || 'not reported'],
                ['SNR', has(m.snr) ? m.snr + ' dB' : null], ['RSSI', m.rssi ? m.rssi + ' dBm' : null], ['Node ID', m.from.node_id || null],
                ['Heard by', m.via ? m.via.join(', ') : null]]));
            add(body, tech);
        }
        return add(li, av, body);
    }
    function chatEl() { return slot('chat'); }
    function nearBottom() { var c = chatEl(); return !c || c.scrollHeight - c.scrollTop - c.clientHeight < 60; }
    function jump() {
        var j = slot('jump');
        if (!j) return;
        j.hidden = nearBottom() && !newBelow;
        j.textContent = newBelow ? newBelow + ' new message' + (newBelow === 1 ? '' : 's') + ' ↓' : 'Latest messages ↓';
    }
    function scrollChat(force) {
        var c = chatEl();
        if (c && (force || nearBottom())) { c.scrollTop = c.scrollHeight; newBelow = 0; }
        jump();
    }
    function chanOptions() {
        var opts = readable().map(function (c) { return { idx: c.index, name: c.name, std: c.standard }; });
        messages.forEach(function (m) {   // stored history from channels not on the current radio
            if (!opts.some(function (o) { return o.idx === m.channel; })) opts.push({ idx: m.channel, name: m.channel_name || 'Channel ' + m.channel, old: true });
        });
        return opts;
    }
    function renderChanList() {
        var side = clear(slot('chanlist')), opts = chanOptions();
        add(side, el('h2', 'mesh-side-h', 'Conversations'));
        add(side, el('p', 'mesh-side-radio', feed.state === 'connected' ? radioLabel() : 'No radio connected'));
        var ul = put(side, el('ul', 'mesh-side-list'));
        (opts.length > 1 ? [{ idx: 'all', name: 'All public channels' }] : []).concat(opts).forEach(function (o) {
            var last = null;
            for (var i = messages.length - 1; i >= 0; i--) if (o.idx === 'all' || messages[i].channel === o.idx) { last = messages[i]; break; }
            var on = filter === o.idx || (opts.length === 1 && filter === 'all');
            var b = el('button', 'mesh-side-item' + (on ? ' is-active' : ''));
            b.type = 'button';
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
            add(b, add(el('span', 'mesh-side-name'), el('b', null, o.name), o.std ? el('span', 'mesh-tag mesh-tag-ok', 'public') : null, o.old ? el('span', 'mesh-tag', 'earlier') : null),
                el('span', 'mesh-side-last', last ? last.from.name + ': ' + last.text : 'no messages yet'));
            var u = o.idx === 'all' ? 0 : unread(o.idx);
            if (u && !on) add(b, el('span', 'mesh-badge', u));
            b.addEventListener('click', function () { filter = o.idx; newBelow = 0; RENDER.messages(); markSeen(); scrollChat(true); });
            add(ul, add(el('li'), b));
        });
        if (!opts.length) add(side, el('p', 'mesh-side-empty', feed.visibility.public_conversation ? 'Channels appear when a radio is connected.' : 'No channel is open to visitors.'));
    }
    RENDER.messages = function () {
        renderChanList();
        var L = linkState(), r = readable();
        var head = clear(slot('convo-head'));
        var title = filter === 'all' ? (r.length === 1 ? r[0].name : 'All public channels') : chanName(filter);
        var sub = [protoName(feed.protocol), filter === 'all' && r.length > 1 ? r.length + ' channels' : 'public channel'].filter(Boolean).join(' · ');
        add(head, add(el('div', 'mesh-convo-title'), el('h2', null, title), el('span', 'mesh-convo-sub', sub)));
        add(head, add(pill(null, L.tone), live(L.key === 'active'), el('span', null, feed.state === 'connected' ? 'Listening' : L.label)));
        var c = chatEl(), wasBottom = nearBottom(), top = c.scrollTop;
        clear(c);
        var list = messages.filter(function (m) { return filter === 'all' || m.channel === filter; });
        if (feed.state !== 'connected' && list.length) add(c, el('li', 'mesh-banner', 'Radio not connected - these are messages PirateBox stored earlier. New messages appear when a radio is connected again.'));
        if (!list.length) { add(c, add(el('li', 'mesh-empty'), listening())); jump(); return; }
        var lastDay = null, divider = false;
        list.forEach(function (m, i) {
            var d = day(m.rx_time), sameDay = d === lastDay;
            if (!sameDay) { add(c, add(el('li', 'mesh-day'), el('span', null, d))); lastDay = d; }
            var isNew = !divider && !m.mine && m.seq > (seen[m.channel] || 0);
            if (isNew) { add(c, add(el('li', 'mesh-new'), el('span', null, 'New'))); divider = true; }
            add(c, msgItem(m, sameDay && !isNew ? list[i - 1] : null));
        });
        c.scrollTop = wasBottom ? c.scrollHeight : top;
        jump();
    };
    (function () {
        var c = chatEl(), j = slot('jump');
        if (c) c.addEventListener('scroll', function () { if (nearBottom()) newBelow = 0; jump(); });
        if (j) j.addEventListener('click', function () { scrollChat(true); });
    }());

    // ---------------------------------------------------------------- channels
    RENDER.channels = function () {
        var s = clear(slot('channels'));
        var grid = put(s, el('div', 'mesh-grid mesh-grid-2'));
        var chans = feed.channels.slice();
        messages.forEach(function (m) { if (!chans.some(function (c) { return c.index === m.channel; })) chans.push({ index: m.channel, name: m.channel_name || 'Channel ' + m.channel, readable: true, standard: false, old: true }); });
        if (!chans.length) add(grid, add(card('Channels', null, 'mesh-span-2'), none(feed.state === 'connected'
            ? 'None of this radio\'s channels is open to visitors.' : 'Connect a radio to see its channels.')));
        chans.forEach(function (c) {
            var n = messages.filter(function (m) { return m.channel === c.index; }), u = unread(c.index);
            var cc = put(grid, card(null, null, 'mesh-chan-card' + (c.readable ? ' is-readable' : ' is-restricted')));
            add(cc, add(el('div', 'mesh-card-head'), el('h2', null, c.name),
                pill(c.standard ? 'Public · standard' : (c.readable ? 'Public · opened by operator' : 'Restricted'), c.readable ? 'ok' : 'muted')));
            var txOpen = feed.web_tx_enabled && (feed.tx_channels || []).indexOf(c.index) >= 0;
            add(cc, dl([
                ['Protocol', protoName(feed.protocol) || null],
                ['Radio', c.old ? 'an earlier radio or channel setting' : radioLabel()],
                ['Reception', c.old ? 'not on the current radio - stored history only' : (feed.state === 'connected' ? 'live now' : 'radio not connected - stored history only')],
                c.readable ? ['Stored messages', n.length + (u ? ' · ' + u + ' unread' : '')] : ['Messages', 'private - not shown to visitors'],
                c.readable ? ['Last message', n.length ? ago(n[n.length - 1].rx_time) + ' (' + stamp(n[n.length - 1].rx_time) + ')' : 'none yet'] : null,
                ['Website sending', txOpen ? 'open to pass holders' : 'off']]));
            if (c.readable) {
                var b = el('button', 'mesh-btn', 'Open conversation');
                b.type = 'button';
                b.addEventListener('click', function () { filter = c.index; location.hash = '#messages'; });
                add(cc, b);
            }
        });
        var rs = feed.radio_settings || {};
        var fq = put(grid, card('Radio frequency and preset', 'shared by every channel', 'mesh-span-2'));
        add(fq, dl([['Region', rs.region || (feed.state === 'connected' ? 'kept private by the operator' : 'no radio connected')], ['Modem preset', rs.modem || null]]));
        add(fq, more('How channels work', [
            'The region and modem preset (for example US · LongFast) decide which radios can hear each other at all. They are the same for every channel on a radio.',
            'Channels are separate conversations on top of that, each with its own encryption key. The standard public channel uses a key everyone knows, so its messages are public by design.',
            'Private channels and direct messages use keys only their members have. PirateBox never shows them to visitors, even when its radio can decode them. A channel appears here as public only when PirateBox can confirm from the radio\'s own settings that it is the standard public channel, or when the operator opened it.']));
    };

    // ---------------------------------------------------------------- nodes
    // Strings come from the server in the visitor's language (data/i18n, mesh.nodes.*).
    var TXT = boot.t || {};
    function say(k, v) {
        var s = typeof TXT[k] === 'string' ? TXT[k] : k;
        if (v) Object.keys(v).forEach(function (x) { s = s.split('{' + x + '}').join(String(v[x])); });
        return s;
    }
    function nAgo(t) {
        if (!t) return say('never');
        var d = Math.max(0, nowS() - t);
        if (d < 45) return say('now');
        if (d < 3600) return say('min', { n: Math.max(1, Math.floor(d / 60)) });
        if (d < 86400) return say('hour', { n: Math.floor(d / 3600) });
        return say('day', { n: Math.floor(d / 86400) });
    }
    function nAge(n) { return n.last_heard ? nowS() - n.last_heard : Infinity; }
    function nClass(n) { var a = nAge(n); return a < 900 ? 'active' : a < 3600 ? 'recent' : a < 86400 ? 'today' : 'stale'; }
    function signalEl(n) {
        var box = el('span', 'mesh-signal');
        if (!has(n.snr)) return add(box, el('span', 'muted', '–'));
        var q = n.snr >= 5 ? 'good' : (n.snr >= -5 ? 'fair' : 'weak');
        var bars = add(el('span', 'mesh-sigbars mesh-sig-' + q), el('i'), el('i'), el('i'));
        bars.setAttribute('aria-hidden', 'true');
        return add(box, bars, el('span', null, say(q) + ' · ' + n.snr + ' dB'));
    }
    function hopText(h) { return say(h === 1 ? 'p_hop' : 'p_hops', { n: h }); }
    function pathText(n) { return n.route === 'mqtt' ? say('p_mqtt') : (n.hops === 0 ? say('p_direct') : (n.hops ? hopText(n.hops) : (n.route === 'relayed' ? say('p_relayed') : '–'))); }
    function nodeKey(n) { return n.key || n.node_id || n.nkey || n.name || n.short || ''; }
    var NODE_PAGE = 25, nodesAll = false, nodesRefresh = null;
    RENDER.nodes = function () {
        var s = clear(slot('nodes')), a = A();
        s.lang = boot.lang || 'en';
        nodesRefresh = null;
        if (!feed.visibility.nodes) {
            var grid = put(s, el('div', 'mesh-grid'));
            var c0 = put(grid, card(say('priv_title'), say('priv_note'), 'mesh-span-3'));
            add(c0, el('p', null, say('priv_text')));
            if (a.heard_15m !== undefined) {
                var mx = put(grid, el('div', 'mesh-metrics mesh-span-3 mesh-metrics-in'));
                mx.setAttribute('data-count', '3');
                add(mx, metric(say('m15'), String(a.heard_15m), say('m_sub'), a.heard_15m ? 'ok' : null),
                    metric(say('m1h'), String(a.heard_1h), say('m_sub')), metric(say('m24'), String(a.heard_24h), say('m_sub')));
                var stored = a.known_nodes !== undefined ? el('p', 'muted', say('stored', { n: a.known_nodes })) : null;
                if (a.history && a.history.length) {
                    // put(), not add(): the chart belongs inside the card (add() returns the
                    // parent, which left an empty card with the chart squeezed in beside it)
                    var cols = put(put(grid, card(null, null, 'mesh-span-3')), el('div', 'mesh-charts'));
                    add(cols, chart(history(24), { idx: 3, label: say('chart') }), stored);
                } else if (stored) add(put(grid, card(null, null, 'mesh-span-3')), stored);
            } else add(c0, none(say('priv_counts')));
            return;
        }
        var c = put(s, card(say('title'), ' '));
        var count = c.querySelector('.mesh-card-note');
        var tools = put(c, el('div', 'mesh-tools'));
        var q = el('input', 'mesh-search');
        q.type = 'search'; q.value = nodeQuery; q.setAttribute('aria-label', say('search_label'));
        q.placeholder = say(feed.nodes.some(function (n) { return n.node_id; }) ? 'search_id' : 'search');
        var chips = el('div', 'mesh-seg'), chipB = [];
        chips.setAttribute('role', 'group'); chips.setAttribute('aria-label', say('filter_label'));
        function paintChips() { chipB.forEach(function (x) { x[1].className = nodeFilter === x[0] ? 'is-active' : ''; x[1].setAttribute('aria-pressed', nodeFilter === x[0] ? 'true' : 'false'); }); }
        if (nodeFilter === 'pos' && !feed.visibility.positions) nodeFilter = 'all';
        ['all', 'active', 'recent', 'direct', 'pos'].forEach(function (k) {
            if (k === 'pos' && !feed.visibility.positions) return;
            var b = el('button', null, say('f_' + k));
            b.type = 'button';
            b.addEventListener('click', function () { nodeFilter = k; paintChips(); draw(); });
            chipB.push([k, b]);
            add(chips, b);
        });
        paintChips();
        var so = el('select');
        so.setAttribute('aria-label', say('sort_label'));
        ['heard', 'name', 'snr', 'hops'].forEach(function (k) {
            var op = el('option', null, say('s_' + k)); op.value = k; if (k === nodeSort) op.selected = true; add(so, op);
        });
        add(tools, q, chips, so);
        var listBox = put(c, el('div', 'mesh-nodelist'));
        add(c, el('p', 'muted sit-small', say('note')), a.known_nodes !== undefined ? el('p', 'muted sit-small', say('stored', { n: a.known_nodes })) : null);
        function nodeEl(n) {
            var key = nodeKey(n), open = !!openNodes[key], cls = nClass(n);
            var art = el('article', 'mesh-node mesh-node-' + cls + (open ? ' is-open' : ''));
            var row = el('div', 'mesh-node-row');
            var dot = el('span', 'mesh-dot');
            dot.title = say(cls);
            var label = el('b', null, n.name || n.short || say('unnamed'));
            label.title = label.textContent;
            var nm = add(el('span', 'mesh-node-name'), dot, label, n.short && n.name ? el('span', 'mesh-short', n.short) : null);
            function cell(k, v) { return add(el('span', 'mesh-node-c'), el('span', 'mesh-k', k), typeof v === 'string' ? el('span', null, v) : v); }
            add(row, nm, cell(say('c_heard'), nAgo(n.last_heard)), cell(say('c_signal'), signalEl(n)), cell(say('c_path'), pathText(n)),
                cell(say('c_hw'), n.hw_model || '–'), cell(say('c_power'), n.ext_power ? say('external') : (has(n.battery) ? n.battery + '%' : '–')));
            var tg = el('button', 'mesh-node-toggle', say(open ? 'less' : 'details'));
            tg.type = 'button';
            tg.setAttribute('data-node', key);
            tg.setAttribute('aria-expanded', open ? 'true' : 'false');
            tg.setAttribute('aria-label', tg.textContent + ': ' + label.textContent);
            tg.addEventListener('click', function () { openNodes[key] = !open; draw(); });
            add(row, tg);
            add(art, row);
            if (open) {
                var p = n.position, panel = put(art, el('div', 'mesh-node-more'));
                add(panel, dl([
                    [say('d_status'), say(cls) + (n.last_heard ? ' · ' + full(n.last_heard) : '')],
                    [say('d_id'), n.node_id || null], [say('d_by'), n.sources ? n.sources.join(', ') : null], [say('d_role'), n.role || null],
                    [say('d_how'), n.route === 'mqtt' ? say('h_mqtt') : (n.hops === 0 ? say('h_direct') : (n.hops ? say('h_relayed') + ', ' + hopText(n.hops) : null))],
                    ['SNR / RSSI', [has(n.snr) ? n.snr + ' dB' : '', n.rssi ? n.rssi + ' dBm' : ''].filter(Boolean).join(' / ') || null],
                    [say('d_battery'), n.ext_power ? say('external_power') : (has(n.battery) ? n.battery + '%' + (n.voltage ? ' · ' + n.voltage + ' V' : '') : null)],
                    [say('d_pos'), p ? p.lat.toFixed(2) + ', ' + p.lon.toFixed(2) + ' (' + say('pr_' + p.precision) + ')'
                        + ' · ' + (n.pos_at ? say('pos_heard', { t: nAgo(n.pos_at) }) : say('pos_old')) : (feed.visibility.positions ? say('pos_none') : null)]
                ]));
                if (p) {
                    var b = el('button', 'mesh-btn', say('on_map'));
                    b.type = 'button';
                    b.addEventListener('click', function () { location.hash = '#map'; setTimeout(function () { if (mapApi) mapApi.select(key); }, 60); });
                    add(panel, b);
                }
            }
            return art;
        }
        function draw() {
            var total = Math.max(A().heard_24h || 0, feed.nodes.length);
            // the daemon publishes at most the newest 100
            count.textContent = feed.nodes.length >= 100 && total > feed.nodes.length ? say('newest', { n: feed.nodes.length, m: total }) : say('in24', { n: feed.nodes.length });
            var ql = nodeQuery.toLowerCase();
            var list = feed.nodes.filter(function (n) {
                if (ql && ((n.name || '') + ' ' + (n.short || '') + ' ' + (n.node_id || '')).toLowerCase().indexOf(ql) < 0) return false;
                if (nodeFilter === 'active') return nAge(n) < 900;
                if (nodeFilter === 'recent') return nAge(n) < 3600;
                if (nodeFilter === 'direct') return n.hops === 0 && n.route !== 'mqtt';
                if (nodeFilter === 'pos') return !!n.position;
                return true;
            });
            var num = function (v, d) { return has(v) ? v : d; };
            list.sort(function (x, y) {
                if (nodeSort === 'name') return (x.name || x.short || '￿').localeCompare(y.name || y.short || '￿');
                if (nodeSort === 'snr') return num(y.snr, -99) - num(x.snr, -99);
                if (nodeSort === 'hops') return num(x.hops, 99) - num(y.hops, 99);
                return (y.last_heard || 0) - (x.last_heard || 0);
            });
            var act = document.activeElement, focusKey = act && listBox.contains(act) ? act.getAttribute('data-node') : null;
            clear(listBox);
            if (list.length) {
                var hd = add(el('div', 'mesh-node-row mesh-node-hd'), el('span', null, say('c_node')), el('span', null, say('c_heard')), el('span', null, say('c_signal')),
                    el('span', null, say('c_path')), el('span', null, say('c_hw')), el('span', null, say('c_power')), el('span'));
                hd.setAttribute('aria-hidden', 'true');
                add(listBox, hd);
            }
            var shown = nodesAll ? list : list.slice(0, NODE_PAGE), group = null;
            shown.forEach(function (n) {
                var age = nAge(n), g = age < 3600 ? 'g_hour' : age < 86400 ? 'g_day' : 'g_older';
                if (nodeSort === 'heard' && g !== group) { group = g; add(listBox, el('h3', 'mesh-node-group', say(g))); }
                add(listBox, nodeEl(n));
            });
            if (shown.length < list.length) {
                var m = el('button', 'mesh-btn mesh-node-all', say('show_all', { n: list.length }));
                m.type = 'button';
                m.addEventListener('click', function () { nodesAll = true; draw(); });
                add(listBox, m);
            }
            if (!list.length) add(listBox, none(say(feed.nodes.length ? 'no_match' : 'none')));
            if (focusKey !== null) Array.prototype.some.call(listBox.querySelectorAll('.mesh-node-toggle'), function (x) {
                if (x.getAttribute('data-node') !== focusKey) return false;
                x.focus({ preventScroll: true });
                return true;
            });
        }
        q.addEventListener('input', function () { nodeQuery = q.value; draw(); });
        so.addEventListener('change', function () { nodeSort = so.value; draw(); });
        draw();
        nodesRefresh = draw;
    };
    // New data: on the Nodes tab only the list is redrawn, so the search box,
    // the sort menu and keyboard focus survive the 10 s update.
    function refresh() {
        if (current === 'nodes' && nodesRefresh && feed.visibility.nodes) { renderBar(); nodesRefresh(); } else render(current);
    }

    // ---------------------------------------------------------------- map
    RENDER.map = function () {
        var s = slot('map');
        if (!feed.visibility.positions) {
            mapApi = null;
            add(clear(s), add(card('Mesh map', null), none('The operator keeps node positions private, so there is nothing to plot. PirateBox never estimates positions from signal strength.')));
            return;
        }
        var nodes = feed.nodes.map(function (n) { return Object.assign({ key: nodeKey(n) }, n); });
        if (mapApi && s.querySelector('.mesh-map-wrap')) { mapApi.update(nodes); return; }
        clear(s);
        var c = put(s, card('Mesh map', 'offline · positions rounded on PirateBox', 'mesh-map-card'));
        var holder = put(c, el('div'));
        if (!window.PBMeshMap) { add(holder, none('The map could not be loaded.')); return; }
        try {
            mapApi = window.PBMeshMap.mount(holder, { nodes: nodes, home: home, exact: false, now: nowS, ago: ago,
                fmt: function (t) { return fmt(t, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }); } });
        } catch (e) {
            mapApi = null;
            add(clear(holder), none('The map could not be drawn on this device (' + (e && e.message ? e.message : 'error') + '). Node details are still listed under Nodes.'));
        }
    };

    // ---------------------------------------------------------------- telemetry
    function viewNote(s, what) {
        if (feed.allRadios) add(s, el('p', 'mesh-view-note muted sit-small', what + ' for ' + feed.historyLabel + '. Choose a radio above to see another one.'));
    }
    function radiosCard(parent) {
        if (!multi()) return;
        var c = put(parent, card('Radios', radios().length + ' radios · nothing is forwarded between them', 'mesh-span-3'));
        var ul = put(c, el('ul', 'mesh-radio-list'));
        radios().forEach(function (r) {
            var st = !r.live ? 'history only, not connected' : (r.state === 'connected' ? 'listening' : (r.state || 'connecting'));
            var li = add(el('li'), el('b', null, r.label), el('span', 'muted', ' · ' + [r.designation === 'internal' ? 'PirateBox\'s internal radio' : r.designation === 'archive' ? 'earlier history' : 'additional radio',
                protoName(r.protocol), st].filter(Boolean).join(' · ')));
            if (r.live && r.state === 'connected') add(li, live(true));
            var b = el('button', 'mesh-linkbtn', 'show');
            b.type = 'button';
            b.addEventListener('click', function () { switchView(r.ref); });
            add(ul, add(li, el('span', null, ' '), b));
        });
    }
    RENDER.telemetry = function () {
        var s = clear(slot('telemetry')), r = feed.radio || {}, a = A();
        viewNote(s, 'Radio telemetry is shown');
        var grid = put(s, el('div', 'mesh-grid'));
        var cu = history(24).filter(collected).map(function (x) { return x[4]; }).filter(has);
        var avg = cu.length ? cu.reduce(function (x, y) { return x + y; }, 0) / cu.length : null;
        if (has(r.channel_util)) add(grid, metric('Channel use', r.channel_util + '%', avg !== null ? 'avg ' + avg.toFixed(1) + '% · peak ' + Math.max.apply(null, cu).toFixed(1) + '% over 24 h' : 'share of airtime busy nearby'));
        if (has(r.air_util_tx)) add(grid, metric('Radio\'s own airtime', r.air_util_tx + '%', 'its own transmissions, last hour'));
        if (r.power) add(grid, metric('Radio power', r.power === 'external' ? 'External' : (has(r.battery) ? r.battery + '%' : 'Battery'), r.power === 'external' ? 'plugged in' : ('own battery' + (r.voltage ? ' · ' + r.voltage + ' V' : ''))));
        if (feed.state === 'connected' && feed.since) add(grid, metric('Link uptime', dur(nowS() - feed.since), 'since ' + full(feed.since)));
        if (feed.visibility.nodes) {
            var snrs = feed.nodes.filter(function (n) { return nAge(n) < 3600 && has(n.snr); }).map(function (n) { return n.snr; }).sort(function (x, y) { return x - y; });
            if (snrs.length) add(grid, metric('Signal · last hour', snrs[Math.floor(snrs.length / 2)] + ' dB', 'median SNR of ' + snrs.length + ' nodes · best ' + snrs[snrs.length - 1] + ' dB'));
        }
        if (!grid.firstChild) add(grid, add(card('Telemetry', null, 'mesh-span-3'), none(a.heard_15m === undefined ? 'The operator keeps radio telemetry private.'
            : feed.state !== 'connected' ? 'No radio connected, so there is no live telemetry. Stored history, where there is any, is below.'
            : 'No telemetry received yet.')));
        if (a.history && a.history.length) {
            var ch = put(grid, card('Radio airtime over time', null, 'mesh-span-3'));
            add(ch.firstChild, rangeControl('telemetry', function () { RENDER.telemetry(); }));
            var charts = put(ch, el('div', 'mesh-charts'));
            add(charts, chart(history(range.telemetry), { idx: 4, label: 'Channel use (last reading each hour)', unit: '%', kind: 'line', dp: 1 }));
            add(charts, chart(history(range.telemetry), { idx: 5, label: 'Radio\'s own airtime', unit: '%', kind: 'line', dp: 2 }));
            add(ch, el('p', 'muted sit-small', coverageNote(range.telemetry) + ' Values are what the radio reports; PirateBox does not measure them itself.'));
        }
        if (feed.visibility.nodes) {
            var pw = feed.nodes.filter(function (n) { return has(n.battery) || n.ext_power; });
            var c3 = put(grid, card('Node power', pw.length + ' reporting', 'mesh-span-3'));
            if (!pw.length) add(c3, none('No node heard in the last 24 hours has reported its battery.'));
            else {
                var ul = put(c3, el('ul', 'mesh-batt'));
                pw.slice(0, 60).forEach(function (n) {
                    var li = add(el('li'), el('span', 'mesh-batt-name', n.name || n.short || 'Node'));
                    if (n.ext_power) add(li, el('span', 'mesh-tag mesh-tag-ok', 'external power'));
                    else {
                        var m = el('meter'); m.min = 0; m.max = 100; m.low = 20; m.high = 50; m.optimum = 100; m.value = n.battery;
                        add(li, m, el('span', 'mesh-batt-v', n.battery + '%' + (n.voltage ? ' · ' + n.voltage + ' V' : '')));
                    }
                    add(ul, li);
                });
            }
        }
    };

    // ---------------------------------------------------------------- activity
    RENDER.activity = function () {
        var s = clear(slot('activity')), a = A();
        viewNote(s, 'Node counts combine all radios (each node counted once); hourly charts are');
        if (a.heard_15m === undefined && !a.history) { add(s, add(card('Network activity'), none('The operator keeps activity counts private.'))); return; }
        var grid = put(s, el('div', 'mesh-grid'));
        if (a.heard_15m !== undefined) {
            add(grid, metric('Nodes heard · 15 min', String(a.heard_15m), a.heard_1h + ' in 1 h · ' + a.heard_24h + ' in 24 h', a.heard_15m ? 'ok' : null));
            add(grid, metric('Packets · last hour', String(a.packets_1h || 0), (a.packets_24h || 0) + ' in 24 h'));
            add(grid, metric('Public messages · 24 h', String(a.public_messages_24h || 0), 'last packet ' + ago(a.last_packet_at)));
            if (a.connected_since) add(grid, metric('Radio link up', dur(nowS() - a.connected_since), 'since ' + stamp(a.connected_since)));
            if (has(a.heard_ever)) add(grid, metric('Heard by PirateBox, ever', String(a.heard_ever), 'different nodes, over the air'));
            if (has(a.known_nodes)) add(grid, metric('Radio\'s stored list', String(a.known_nodes), 'nodes it ever heard - history, not current activity', 'muted'));
        }
        if (a.history && a.history.length) {
            var c = put(grid, card('Over time', null, 'mesh-span-3'));
            add(c.firstChild, rangeControl('activity', function () { RENDER.activity(); }));
            var rows = history(range.activity), charts = put(c, el('div', 'mesh-charts'));
            add(charts, chart(rows, { idx: 1, label: 'Packets heard per hour' }));
            add(charts, chart(rows, { idx: 3, label: 'Different nodes per hour' }));
            add(charts, chart(rows, { idx: 2, label: 'Public messages per hour' }));
            add(charts, chart(rows, { idx: 4, label: 'Channel use', unit: '%', kind: 'line', dp: 1 }));
            add(c, el('p', 'muted sit-small', coverageNote(range.activity) + ' Counts are what PirateBox heard itself; messages on private channels are not counted here.'));
        }
    };

    // ---------------------------------------------------------------- radio
    var CAPS = [
        ['Messaging', { text_messages: 'Channel messages', direct_messages: 'Direct messages', channels: 'Channels' }],
        ['Network', { nodes: 'Node list', position: 'Positions', telemetry: 'Telemetry', traceroute: 'Traceroute' }],
        ['Signal reports', { snr: 'SNR', rssi: 'RSSI', hops: 'Hop count' }]
    ];
    RENDER.radio = function () {
        var s = clear(slot('radio')), L = linkState(), rs = feed.radio_settings || {}, lk = feed.link || {};
        if (feed.allRadios) radiosCard(put(s, el('div', 'mesh-grid')));
        viewNote(s, 'Details below are');
        var grid = put(s, el('div', 'mesh-grid mesh-grid-2'));
        var c = put(grid, card('Radio link', null));
        add(c, add(el('p', 'mesh-radio-state'), add(pill(null, L.tone), live(L.key === 'active'), el('span', null, L.label))));
        var on = feed.state === 'connected' || feed.state === 'connecting';
        add(c, dl([
            ['Radio', on ? (lk.placement === 'internal' ? 'PirateBox\'s internal radio' : lk.placement === 'unverified' ? 'Checking the radio\'s identity' : 'External radio, plugged in by USB') : null],
            ['Protocol', protoName(feed.protocol) || null],
            ['Name', feed.identity && feed.identity.name ? feed.identity.name + (feed.identity.short ? ' (' + feed.identity.short + ')' : '') : null],
            ['Model', rs.model || null], ['Firmware', rs.firmware || null],
            ['Region · preset', [rs.region, rs.modem].filter(Boolean).join(' · ') || null],
            ['Connected', feed.state === 'connected' && feed.since ? dur(nowS() - feed.since) + ' (since ' + stamp(feed.since) + ')' : null],
            ['How it connected', on ? (lk.mode === 'auto' ? 'automatically (plug and play)' : (lk.mode === 'manual' ? 'chosen by the operator' : null)) : (lk.mode === 'off' ? 'mesh radio switched off by the operator' : null)],
            ['Website sending', feed.web_tx_enabled ? 'allowed for pass holders, within limits' : 'off - PirateBox only listens']
        ]));
        if (on && !rs.region && !(feed.identity && feed.identity.name)) add(c, el('p', 'muted sit-small', 'The operator keeps the radio\'s name and settings private.'));
        var k = put(grid, card('What this radio supports', null));
        var caps = feed.capabilities || {}, anyCap = false;
        CAPS.forEach(function (g) {
            var items = Object.keys(g[1]).filter(function (x) { return caps[x] !== undefined; });
            if (!items.length) return;
            anyCap = true;
            var row = put(k, add(el('div', 'mesh-capgroup'), el('h3', null, g[0])));
            var ul = put(row, el('ul', 'mesh-caps'));
            items.forEach(function (x) { add(ul, el('li', caps[x] ? 'is-yes' : 'is-no', (caps[x] ? '✓ ' : '✕ ') + g[1][x])); });
        });
        if (!anyCap) add(k, none(on ? 'Not reported by this radio.' : 'Connect a radio to see what it supports.'));
        var e = put(grid, card('PirateBox as the radio\'s companion', null, 'mesh-span-2'));
        add(e, el('p', null, 'A LoRa radio normally needs a phone app (Meshtastic or MeshCore) to show its messages. PirateBox plays that role over USB and shares the public part with everyone on its Wi-Fi, so nobody needs the app or a radio of their own.'));
        add(e, more('What PirateBox does and does not do', [
            'It reads what the radio hears and stores the public conversation. It never renames the radio or changes its settings, channels or keys - a plugged-in radio keeps its own identity.',
            'The radio\'s own firmware still sends small beacons and relays other people\'s messages; that is normal mesh behaviour, not PirateBox.',
            'Sending from this website is off unless the operator switches it on, and then only for people with a pass, within strict limits - LoRa airtime is shared by everyone nearby.']));
    };

    // ---------------------------------------------------------------- polling
    // A request is either FULL (since=0: the complete history, the view is
    // rebuilt from it) or INCREMENTAL (since=maxSeq: only newer messages, which
    // are appended). The answer is always read the way it was asked for. Bug
    // fixed 2026-12-13: the answer's kind was decided from radios.length, which
    // counts the earlier-history archive, so every incremental answer (no new
    // messages) replaced the shown history with nothing, maxSeq fell to 0, the
    // next poll fetched everything again - the history blinked every 10 s.
    var busy = false, needFull = false;
    function nonArchive(j) { return (j.radios || []).filter(function (r) { return r.designation !== 'archive'; }).length; }
    function poll() {
        if (preview || busy || document.hidden) return;
        busy = true;
        var fullReq = multi() || needFull;
        fetch('?fetch=feed&since=' + (fullReq ? 0 : maxSeq), { cache: 'no-store' }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
            .then(function (j) {
                // An incomplete answer never replaces what is shown.
                if (!j || typeof j !== 'object' || !Array.isArray(j.messages) || (j.radios !== undefined && !Array.isArray(j.radios))) throw new Error('incomplete');
                feedOk = true;
                if (!fullReq && nonArchive(j) > 1) {
                    // a second radio appeared: this incremental answer cannot rebuild
                    // the several-radio view - ask again for everything, keep the display
                    needFull = true;
                    setTimeout(poll, 0);
                    return;
                }
                needFull = false;
                if (fullReq) {
                    // full answer (several radios, or a requested resync): rebuilt each poll
                    var wasMulti = multi(), before = {};
                    messages.forEach(function (m) { before[m.seq] = 1; });
                    root = j;
                    skew = j.now - Date.now() / 1000;
                    var atB = nearBottom();
                    feed = deriveFeed();
                    messages = feed.messages.slice();
                    if (multi() !== wasMulti) { maxSeq = 0; loadSeen(); }
                    var nw = messages.filter(function (m) { return !before[m.seq]; });
                    maxSeq = messages.reduce(function (a, m) { return Math.max(a, m.seq); }, 0);
                    if (current === 'messages') {
                        if (!atB) newBelow += nw.filter(function (m) { return filter === 'all' || m.channel === filter; }).length;
                        renderBar();
                        RENDER.messages();
                        if (atB && nw.length) { scrollChat(true); markSeen(); }
                    } else refresh();
                    badges();
                    return;
                }
                root = j;
                var fresh = (j.messages || []).filter(function (m) { return m.seq > maxSeq; });
                feed = j;
                skew = j.now - Date.now() / 1000;
                var atBottom = nearBottom();
                fresh.forEach(function (m) { messages.push(m); maxSeq = Math.max(maxSeq, m.seq); });
                if (messages.length > 400) messages = messages.slice(-400);
                feed.messages = messages;
                if (current === 'messages') {
                    if (!atBottom) newBelow += fresh.filter(function (m) { return filter === 'all' || m.channel === filter; }).length;
                    renderBar();
                    RENDER.messages();
                    if (atBottom && fresh.length) { scrollChat(true); markSeen(); }
                } else refresh();
                badges();
            }).catch(function () { feedOk = false; if (current === 'overview') render(current); else renderBar(); })   // "Today" must not outlive midnight
            .then(function () { busy = false; });
    }
    setInterval(poll, 10000);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });
    feed.messages = messages;
    show(location.hash.slice(1) || 'overview');
}());

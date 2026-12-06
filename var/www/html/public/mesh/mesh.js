/* PirateBox Mesh Communications - visitor application (docs/MESH-DESIGN.md §15).
 *
 * Renders the tabs of /mesh/ from one sanitised feed (piratebox_mesh_feed())
 * and keeps it live with ?fetch=feed&since=<last seq> every 10 s while the
 * tab is visible. Read-only: no request here can transmit or change anything.
 *
 * Untrusted text (message bodies, node and channel names) only ever reaches
 * the page through textContent / setAttribute - never innerHTML.
 * Offline: no CDN, no fonts, no tiles; the map uses the Live Display's
 * locally stored Natural Earth basemap.
 */
(function () {
    'use strict';
    var app = document.getElementById('mesh-app');
    var bootEl = document.getElementById('mesh-boot');
    if (!app || !bootEl) return;
    var boot;
    try { boot = JSON.parse(bootEl.textContent); } catch (e) { return; }
    app.classList.add('mesh-js');

    var feed = boot.feed, home = boot.home, tz = boot.tz || undefined;
    var skew = feed.now - Date.now() / 1000;          // PirateBox's clock is authoritative
    var messages = feed.messages.slice();
    var maxSeq = messages.reduce(function (a, m) { return Math.max(a, m.seq); }, 0);
    var filter = 'all';
    var SEEN_KEY = 'pbMeshSeen';
    var seen = {};
    try { seen = JSON.parse(localStorage.getItem(SEEN_KEY) || '{}') || {}; } catch (e) { seen = {}; }
    var current = 'overview';
    var nodeSort = 'heard', nodeFilter = 'all', nodeQuery = '';
    var basemap = null, basemapState = 'idle', mapView = null, mapSel = null;

    // ---------------------------------------------------------------- helpers
    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined && text !== null) e.textContent = String(text);
        return e;
    }
    function add(p) { for (var i = 1; i < arguments.length; i++) if (arguments[i]) p.appendChild(arguments[i]); return p; }
    function clear(e) { while (e.firstChild) e.removeChild(e.firstChild); return e; }
    function nowS() { return Date.now() / 1000 + skew; }
    function ago(t) {
        if (!t) return 'never';
        var d = Math.max(0, nowS() - t);
        if (d < 45) return 'just now';
        if (d < 3600) return Math.round(d / 60) + ' min ago';
        if (d < 86400) return Math.round(d / 3600) + ' h ago';
        return Math.round(d / 86400) + ' d ago';
    }
    function clock(t) {
        if (!t) return '';
        try {
            return new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', timeZone: tz }).format(new Date(t * 1000));
        } catch (e) { return new Date(t * 1000).toLocaleTimeString(); }
    }
    function day(t) {
        try { return new Intl.DateTimeFormat(undefined, { weekday: 'short', month: 'short', day: 'numeric', timeZone: tz }).format(new Date(t * 1000)); }
        catch (e) { return new Date(t * 1000).toDateString(); }
    }
    function card(title, note) {
        var c = el('div', 'sit-card mesh-card');
        var h = add(el('div', 'sit-card-head'), el('h2', null, title));
        if (note) add(h, el('span', 'muted sit-small', note));
        return add(c, h);
    }
    function none(text) { return el('p', 'sit-none', text); }
    function fact(dl, k, v) { if (v === null || v === undefined || v === '') return; add(dl, el('dt', null, k), el('dd', null, v)); }
    function routeText(m) {
        if (m.route === 'mqtt') return 'via internet (MQTT)';
        if (m.route === 'direct') return 'heard directly';
        if (m.route === 'relayed') return 'relayed' + (m.hops ? ' · ' + m.hops + ' hop' + (m.hops === 1 ? '' : 's') : '');
        return m.hops !== null && m.hops !== undefined ? m.hops + ' hops' : '';
    }
    function chanName(i) {
        for (var k = 0; k < feed.channels.length; k++) if (feed.channels[k].index === i) return feed.channels[k].name;
        return null;
    }
    function connText() {
        var s = feed.state;
        if (!feed.running) return ['bad', 'Mesh service not running'];
        if (s === 'connected') return ['ok', 'Radio connected'];
        if (s === 'connecting' || s === 'identifying') return ['warn', s === 'identifying' ? 'Identifying a radio…' : 'Connecting to the radio…'];
        if (s === 'disconnected') return ['warn', 'Radio disconnected'];
        if (s === 'error') return ['bad', 'Radio problem'];
        return ['muted', 'No radio connected'];
    }
    function statusLine() {
        var st = document.getElementById('mesh-status');
        if (!st) return;
        var c = connText();
        clear(st);
        st.className = 'sit-status sit-status-' + (c[0] === 'bad' ? 'warn' : c[0]);
        add(st, el('span', 'sit-dot'), el('strong', null, c[1]));
        if (feed.protocol && feed.state === 'connected') add(st, el('span', 'muted', ' — ' + feed.protocol.charAt(0).toUpperCase() + feed.protocol.slice(1)));
    }

    // ---------------------------------------------------------------- unread
    function unreadCount(ch) {
        var n = 0;
        messages.forEach(function (m) {
            if (m.mine) return;
            if ((ch === undefined || m.channel === ch) && m.seq > (seen[m.channel] || 0)) n++;
        });
        return n;
    }
    function markSeen() {
        messages.forEach(function (m) {
            if (filter === 'all' || filter === m.channel) seen[m.channel] = Math.max(seen[m.channel] || 0, m.seq);
        });
        try { localStorage.setItem(SEEN_KEY, JSON.stringify(seen)); } catch (e) { /* private mode */ }
        badges();
    }
    function badges() {
        var b = app.querySelector('[data-badge="messages"]');
        if (!b) return;
        var n = unreadCount();
        b.hidden = !n || current === 'messages';
        b.textContent = n > 99 ? '99+' : String(n);
        document.title = (n && current !== 'messages' ? '(' + n + ') ' : '') + 'Mesh Communications - PirateBox';
    }

    // ---------------------------------------------------------------- tabs
    var TABS = ['overview', 'messages', 'channels', 'nodes', 'map', 'telemetry', 'activity', 'radio'];
    function show(tab) {
        if (TABS.indexOf(tab) < 0) tab = 'overview';
        current = tab;
        Array.prototype.forEach.call(app.querySelectorAll('[data-panel]'), function (p) {
            p.classList.toggle('is-active', p.getAttribute('data-panel') === tab);
        });
        Array.prototype.forEach.call(app.querySelectorAll('[data-tab]'), function (a) {
            var on = a.getAttribute('data-tab') === tab;
            a.classList.toggle('is-active', on);
            if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
        });
        render(tab);
        if (tab === 'messages') markSeen();
        badges();
    }
    window.addEventListener('hashchange', function () { show(location.hash.slice(1)); });

    function slot(name) { return app.querySelector('[data-render="' + name + '"]'); }
    function render(tab) {
        statusLine();
        var r = RENDER[tab];
        if (r) r();
    }

    // ---------------------------------------------------------------- overview
    var RENDER = {};
    RENDER.overview = function () {
        var s = clear(slot('overview'));
        var a = feed.activity || {};
        var grid = add(s, el('div', 'mesh-ov-grid'));
        function stat(label, value, sub) {
            add(grid, add(el('div', 'mesh-stat'), el('span', 'mesh-stat-v', value), el('span', 'mesh-stat-l', label), sub ? el('span', 'mesh-stat-s', sub) : null));
        }
        var c = connText();
        stat('Radio', c[1].replace('Radio ', ''), feed.protocol ? feed.protocol : (feed.detail || ''));
        if (feed.visibility.stats && a.heard_15m !== undefined) {
            stat('Nodes heard · 15 min', String(a.heard_15m), (a.heard_24h || 0) + ' in 24 h');
            stat('Packets · last hour', String(a.packets_1h || 0), 'last ' + ago(a.last_packet_at));
        }
        stat('Public messages', String(messages.length), unreadCount() ? unreadCount() + ' unread' : 'stored on PirateBox');
        if (feed.radio && feed.radio.channel_util !== undefined) stat('Channel use', feed.radio.channel_util + '%', 'reported by the radio');

        var latest = card('Latest messages', null);
        var recent = messages.slice(-5);
        if (!recent.length) add(latest, none(convoEmptyText()));
        else {
            var ol = add(latest, el('ol', 'mesh-chat mesh-chat-compact'));
            recent.forEach(function (m) { add(ol, bubble(m)); });
            var more = add(el('p'), el('a', null, 'Open the conversation →'));
            more.firstChild.href = '#messages';
            add(latest, more);
        }
        add(s, latest);
        var about = card('What you can see here', null);
        var ul = add(about, el('ul', 'mesh-about'));
        add(ul, el('li', null, feed.visibility.public_conversation
            ? 'The public mesh conversation this PirateBox radio hears (the standard public channel' + (feed.channels.filter(function (x) { return x.readable && !x.standard; }).length ? ' and channels the operator opened' : '') + ').'
            : 'The operator has not opened any mesh channel to visitors.'));
        add(ul, el('li', null, feed.visibility.nodes ? 'Nodes PirateBox heard over the air in the last 24 hours.' : 'Node names and lists are kept private by the operator; anonymous counts only.'));
        add(ul, el('li', null, feed.visibility.positions ? 'Approximate node positions on an offline map.' : 'Node positions are private.'));
        add(ul, el('li', null, 'Private channels and direct messages are never shown here.'));
        add(s, about);
    };

    // ---------------------------------------------------------------- messages
    function convoEmptyText() {
        if (!feed.running) return 'The mesh service is not running, so nothing can be shown. This is a PirateBox status, not a statement about the mesh.';
        if (!feed.visibility.public_conversation) return 'The operator has not made any mesh channel public.';
        if (feed.state === 'connected') return 'Listening — no public messages heard yet. Messages appear here automatically.';
        return 'No radio is connected and no public messages have been stored yet.';
    }
    function bubble(m) {
        var li = el('li', 'mesh-bubble' + (m.mine ? ' mesh-mine' : ''));
        li.setAttribute('data-seq', m.seq);
        var head = add(el('div', 'mesh-bubble-head'), el('b', null, m.from.name));
        if (m.from.short && m.from.short !== m.from.name) add(head, el('span', 'mesh-short', m.from.short));
        if (m.from.node_id) add(head, el('span', 'mesh-id', m.from.node_id));
        var meta = [m.channel_name || chanName(m.channel) || ('Channel ' + m.channel)];
        var rt = m.mine ? '' : routeText(m);
        if (rt) meta.push(rt);
        if (!m.mine && m.snr !== null) meta.push('SNR ' + m.snr + ' dB');
        if (!m.mine && m.rssi !== null) meta.push('RSSI ' + m.rssi + ' dBm');
        var time = el('time', 'mesh-time', clock(m.rx_time));
        time.title = day(m.rx_time) + ' · ' + ago(m.rx_time);
        add(head, time);
        add(li, head, el('div', 'mesh-bubble-text', m.text), el('div', 'mesh-meta', meta.join(' · ')));
        return li;
    }
    function visibleMsgs() { return messages.filter(function (m) { return filter === 'all' || m.channel === filter; }); }
    RENDER.messages = function () {
        var readable = feed.channels.filter(function (c) { return c.readable; });
        var chips = clear(slot('chips'));
        var opts = [['all', 'All']].concat(readable.map(function (c) { return [c.index, c.name]; }));
        messages.forEach(function (m) {   // history from channels not on the current radio
            if (!opts.some(function (o) { return o[0] === m.channel; })) opts.push([m.channel, m.channel_name || 'Channel ' + m.channel]);
        });
        if (opts.length > 2) {
            opts.forEach(function (o) {
                var b = el('button', 'mesh-chip' + (filter === o[0] ? ' is-active' : ''), o[1]);
                b.type = 'button';
                b.setAttribute('aria-pressed', filter === o[0] ? 'true' : 'false');
                var u = o[0] === 'all' ? 0 : unreadCount(o[0]);
                if (u && filter !== o[0]) add(b, el('span', 'mesh-badge', u));
                b.addEventListener('click', function () { filter = o[0]; RENDER.messages(); markSeen(); });
                add(chips, b);
            });
        }
        var note = slot('convo-note');
        note.textContent = readable.length ? readable.map(function (c) { return c.name + (c.standard ? ' (public)' : ''); }).join(', ') : '';
        var stateBox = clear(slot('convo-state'));
        if (feed.state !== 'connected' && messages.length) {
            add(stateBox, el('p', 'sit-warning mesh-offline', 'Radio not connected — showing messages PirateBox stored earlier. New messages appear when a radio is connected again.'));
        }
        var ol = slot('chat');
        var atBottom = ol.scrollHeight - ol.scrollTop - ol.clientHeight < 40;
        clear(ol);
        var list = visibleMsgs();
        if (!list.length) { add(ol, el('li', 'sit-none', convoEmptyText())); return; }
        var lastDay = null, divider = false;
        list.forEach(function (m) {
            var d = day(m.rx_time);
            if (d !== lastDay) { add(ol, el('li', 'mesh-day', d)); lastDay = d; }
            if (!divider && !m.mine && m.seq > (seen[m.channel] || 0)) { add(ol, el('li', 'mesh-new', 'New')); divider = true; }
            add(ol, bubble(m));
        });
        if (atBottom || !ol.dataset.scrolled) { ol.scrollTop = ol.scrollHeight; ol.dataset.scrolled = '1'; }
    };

    // ---------------------------------------------------------------- channels
    RENDER.channels = function () {
        var s = clear(slot('channels'));
        var c = card('Channels', 'what this radio is tuned to');
        add(s, c);
        if (!feed.channels.length) { add(c, none(feed.state === 'connected' ? 'The operator keeps this radio\'s channel list private.' : 'No radio connected.')); }
        else {
            var ul = add(c, el('ul', 'mesh-chan-list'));
            feed.channels.forEach(function (ch) {
                var n = messages.filter(function (m) { return m.channel === ch.index; });
                var li = add(el('li', 'mesh-chan'), el('b', null, ch.name));
                add(li, el('span', 'mesh-tag ' + (ch.readable ? 'mesh-tag-ok' : 'mesh-tag-muted'),
                    ch.standard ? 'standard public channel' : (ch.readable ? 'opened by the operator' : 'private — messages not shown')));
                if (ch.readable) add(li, el('span', 'muted sit-small', n.length + ' stored · last ' + (n.length ? ago(n[n.length - 1].rx_time) : 'never')));
                add(ul, li);
            });
        }
        var e = card('How channels work', null);
        var ul2 = add(e, el('ul', 'mesh-about'));
        add(ul2, el('li', null, 'The radio frequency and modem preset (for example LongFast) decide which radios can hear each other at all.'));
        add(ul2, el('li', null, 'Channels are separate conversations on top of that, each with its own encryption key. The standard public channel uses a key everyone knows, so its messages are public by design.'));
        add(ul2, el('li', null, 'Private channels and direct messages use keys only their members have. PirateBox never shows them to visitors, even when its radio can decode them.'));
        add(s, e);
    };

    // ---------------------------------------------------------------- nodes
    function nodeAge(n) { return n.last_heard ? nowS() - n.last_heard : Infinity; }
    function nodeClass(n) { var a = nodeAge(n); return a < 900 ? 'active' : a < 3600 ? 'recent' : a < 86400 ? 'today' : 'stale'; }
    RENDER.nodes = function () {
        var s = clear(slot('nodes'));
        var a = feed.activity || {};
        if (!feed.visibility.nodes) {
            var c0 = card('Nodes', null);
            add(c0, none('The operator keeps the list of nodes private.' + (a.heard_24h !== undefined ? ' PirateBox heard ' + a.heard_24h + ' different nodes in the last 24 hours.' : '')));
            add(s, c0);
            return;
        }
        var c = card('Nodes heard by PirateBox', feed.nodes.length + ' in the last 24 h');
        add(s, c);
        var tools = add(c, el('div', 'mesh-tools'));
        var q = el('input', 'mesh-search');
        q.type = 'search'; q.placeholder = 'Search name'; q.value = nodeQuery; q.setAttribute('aria-label', 'Search nodes');
        q.addEventListener('input', function () { nodeQuery = q.value; drawTable(); });
        var so = el('select');
        so.setAttribute('aria-label', 'Sort nodes');
        [['heard', 'Last heard'], ['name', 'Name'], ['snr', 'Signal (SNR)'], ['hops', 'Hops']].forEach(function (o) {
            var op = el('option', null, 'Sort: ' + o[1]); op.value = o[0]; if (o[0] === nodeSort) op.selected = true; add(so, op);
        });
        so.addEventListener('change', function () { nodeSort = so.value; drawTable(); });
        var fi = el('select');
        fi.setAttribute('aria-label', 'Filter nodes');
        [['all', 'All (24 h)'], ['active', 'Last 15 min'], ['recent', 'Last hour'], ['direct', 'Heard directly']].forEach(function (o) {
            var op = el('option', null, o[1]); op.value = o[0]; if (o[0] === nodeFilter) op.selected = true; add(fi, op);
        });
        fi.addEventListener('change', function () { nodeFilter = fi.value; drawTable(); });
        add(tools, q, so, fi);
        var wrap = add(c, el('div', 'table-wrapper'));
        add(c, el('p', 'muted sit-small', 'Only nodes PirateBox itself heard over the air in the last 24 hours — never the radio\'s full stored list, and none of them is necessarily reachable right now. "Last heard" is PirateBox\'s own clock.'));
        function drawTable() {
            var list = feed.nodes.filter(function (n) {
                if (nodeQuery && ((n.name || '') + ' ' + (n.short || '') + ' ' + (n.node_id || '')).toLowerCase().indexOf(nodeQuery.toLowerCase()) < 0) return false;
                if (nodeFilter === 'active') return nodeAge(n) < 900;
                if (nodeFilter === 'recent') return nodeAge(n) < 3600;
                if (nodeFilter === 'direct') return n.hops === 0;
                return true;
            });
            list.sort(function (x, y) {
                if (nodeSort === 'name') return (x.name || x.short || '').localeCompare(y.name || y.short || '');
                if (nodeSort === 'snr') return (y.snr === null ? -99 : y.snr) - (x.snr === null ? -99 : x.snr);
                if (nodeSort === 'hops') return (x.hops === null ? 99 : x.hops) - (y.hops === null ? 99 : y.hops);
                return (y.last_heard || 0) - (x.last_heard || 0);
            });
            var t = el('table', 'sit-table mesh-nodes');
            var hasId = feed.nodes.some(function (n) { return n.node_id; });
            var hr = add(el('tr'), el('th', null, 'Node'));
            if (hasId) add(hr, el('th', null, 'ID'));
            add(hr, el('th', null, 'Last heard'), el('th', null, 'Signal'), el('th', null, 'Hops'), el('th', null, 'Hardware'), el('th', null, 'Power'));
            add(t, add(el('thead'), hr));
            var tb = add(t, el('tbody'));
            list.forEach(function (n) {
                var tr = el('tr', 'mesh-node-' + nodeClass(n));
                var nm = add(el('td'), el('span', 'mesh-dot'), el('b', null, n.name || n.short || 'Unnamed'));
                if (n.short && n.name) add(nm, el('span', 'mesh-short', n.short));
                if (n.role && n.role !== 'client') add(nm, el('span', 'muted sit-small', ' ' + n.role));
                add(tr, nm);
                if (hasId) add(tr, el('td', 'sit-small', n.node_id || ''));
                add(tr, el('td', null, ago(n.last_heard)), el('td', null, n.snr !== null ? n.snr + ' dB' : '–'),
                    el('td', null, n.hops === null ? '–' : (n.hops === 0 ? 'direct' : n.hops)),
                    el('td', 'sit-small', n.hw_model || '–'),
                    el('td', 'sit-small', n.ext_power ? 'external' : (n.battery !== null ? n.battery + '%' : '–')));
                add(tb, tr);
            });
            if (!list.length) add(tb, add(el('tr'), el('td', 'muted', 'No nodes match.')));
            clear(wrap);
            add(wrap, t);
        }
        drawTable();
    };

    // ---------------------------------------------------------------- map
    function loadBasemap() {
        if (basemapState !== 'idle') return;
        basemapState = 'loading';
        fetch('/display/?fetch=basemap').then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
            .then(function (j) { basemap = j; basemapState = 'ok'; if (current === 'map') RENDER.map(); })
            .catch(function () { basemapState = 'failed'; if (current === 'map') RENDER.map(); });
    }
    var SVGNS = 'http://www.w3.org/2000/svg';
    function svg(tag, attrs) {
        var e = document.createElementNS(SVGNS, tag);
        for (var k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) e.setAttribute(k, attrs[k]);
        return e;
    }
    RENDER.map = function () {
        var s = clear(slot('map'));
        var pts = feed.nodes.filter(function (n) { return n.position; });
        var c = card('Mesh map', feed.visibility.positions ? pts.length + ' node' + (pts.length === 1 ? '' : 's') + ' with a position' : null);
        add(s, c);
        if (!feed.visibility.positions) {
            add(c, none('The operator keeps node positions private. PirateBox never estimates positions from signal strength.'));
            return;
        }
        loadBasemap();
        if (basemapState === 'loading' || basemapState === 'idle') { add(c, none('Loading the offline map…')); return; }
        var unit, layers;
        var inRegion = basemap && basemap.region && pts.concat(home ? [home] : []).every(function (p) {
            var q = p.position || p, b = basemap.region.bbox;
            return q.lon >= b[0] && q.lon <= b[2] && q.lat >= b[1] && q.lat <= b[3];
        });
        if (inRegion) { unit = basemap.region.unit; layers = 'region'; } else { unit = basemap ? basemap.world.unit : 10; layers = 'world'; }
        var all = pts.map(function (n) { return n.position; }).concat(home ? [home] : []);
        if (!all.length) { add(c, none('No node has shared a position yet.')); return; }
        var lat0 = all.reduce(function (a, p) { return a + p.lat; }, 0) / all.length;
        var kx = Math.cos(lat0 * Math.PI / 180);
        function X(lon) { return lon * unit * kx; }
        function Y(lat) { return -lat * unit; }
        if (!mapView) {
            var xs = all.map(function (p) { return X(p.lon); }), ys = all.map(function (p) { return Y(p.lat); });
            var minx = Math.min.apply(null, xs), maxx = Math.max.apply(null, xs), miny = Math.min.apply(null, ys), maxy = Math.max.apply(null, ys);
            var span = Math.max(maxx - minx, maxy - miny, 0.6 * unit) * 1.4;
            mapView = { cx: (minx + maxx) / 2, cy: (miny + maxy) / 2, w: span, layers: layers };
        }
        var wrap = add(c, el('div', 'mesh-map'));
        var root = svg('svg', { role: 'img', 'aria-label': 'Offline map of mesh node positions', preserveAspectRatio: 'xMidYMid meet' });
        function setVB() {
            var h = mapView.w * 0.62;
            root.setAttribute('viewBox', (mapView.cx - mapView.w / 2) + ' ' + (mapView.cy - h / 2) + ' ' + mapView.w + ' ' + h);
        }
        setVB();
        var g = svg('g', { transform: 'scale(' + kx + ',1)' });
        var sw = mapView.w / 400;
        if (basemap) {
            if (layers === 'region') {
                var R = basemap.region;
                add(g, svg('path', { d: R.land, class: 'mesh-map-land' }), svg('path', { d: R.lakes, class: 'mesh-map-water' }),
                    svg('path', { d: R.states, class: 'mesh-map-border', 'stroke-width': sw / kx }));
            } else {
                basemap.world.countries.forEach(function (d) { add(g, svg('path', { d: d, class: 'mesh-map-land', 'stroke-width': sw / kx })); });
            }
        }
        add(root, g);
        var fs = mapView.w / 55;
        if (basemap && layers === 'region') {
            basemap.region.places.slice(0, 40).forEach(function (pl) {
                var t = svg('text', { x: X(pl[1]), y: Y(pl[2]) - fs * 0.4, class: 'mesh-map-place', 'font-size': fs * 0.8 });
                t.textContent = pl[0];
                add(root, svg('circle', { cx: X(pl[1]), cy: Y(pl[2]), r: fs * 0.12, class: 'mesh-map-placedot' }), t);
            });
        }
        if (home) {
            var hx = X(home.lon), hy = Y(home.lat);
            add(root, svg('rect', { x: hx - fs * 0.35, y: hy - fs * 0.35, width: fs * 0.7, height: fs * 0.7, class: 'mesh-map-home', transform: 'rotate(45 ' + hx + ' ' + hy + ')' }));
        }
        pts.forEach(function (n) {
            var fresh = n.pos_at && nowS() - n.pos_at < 86400;
            var m = svg('circle', { cx: X(n.position.lon), cy: Y(n.position.lat), r: fs * 0.45, tabindex: '0',
                class: 'mesh-map-node ' + (fresh ? 'is-fresh' : 'is-old') + (mapSel === n ? ' is-sel' : '') });
            var tt = svg('title', {});
            tt.textContent = (n.name || n.short || 'Node') + ' · ' + (fresh ? 'position heard ' + ago(n.pos_at) : 'position from an earlier record');
            add(m, tt);
            function pick() { mapSel = n; RENDER.map(); }
            m.addEventListener('click', pick);
            m.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } });
            add(root, m);
        });
        add(wrap, root);
        // pan / zoom (pointer drag, wheel, buttons)
        var ctr = add(el('div', 'mesh-map-ctl'));
        [['+', 0.67, 'Zoom in'], ['−', 1.5, 'Zoom out'], ['⟲', 0, 'Reset view']].forEach(function (b) {
            var btn = el('button', null, b[0]); btn.type = 'button'; btn.setAttribute('aria-label', b[2]);
            btn.addEventListener('click', function () { if (b[1]) { mapView.w *= b[1]; } else { mapView = null; } RENDER.map(); });
            add(ctr, btn);
        });
        add(wrap, ctr);
        var drag = null;
        root.addEventListener('pointerdown', function (e) { if (e.target.classList && e.target.classList.contains('mesh-map-node')) return; drag = { x: e.clientX, y: e.clientY, cx: mapView.cx, cy: mapView.cy }; root.setPointerCapture(e.pointerId); });
        root.addEventListener('pointermove', function (e) {
            if (!drag) return;
            var k = mapView.w / root.clientWidth;
            mapView.cx = drag.cx - (e.clientX - drag.x) * k; mapView.cy = drag.cy - (e.clientY - drag.y) * k; setVB();
        });
        root.addEventListener('pointerup', function () { drag = null; });
        root.addEventListener('wheel', function (e) { e.preventDefault(); mapView.w *= e.deltaY > 0 ? 1.2 : 0.83; RENDER.map(); }, { passive: false });
        var info = add(c, el('div', 'mesh-map-info'));
        if (mapSel) {
            var dl = add(info, el('dl', 'sit-facts'));
            fact(dl, 'Node', (mapSel.name || mapSel.short || 'Node') + (mapSel.node_id ? ' · ' + mapSel.node_id : ''));
            fact(dl, 'Last heard', ago(mapSel.last_heard));
            fact(dl, 'Position', mapSel.pos_at ? 'heard by PirateBox ' + ago(mapSel.pos_at) : 'from an earlier record (may be out of date)');
            fact(dl, 'Precision', { area: 'rounded to about 10 km', approx: 'rounded to about 1 km', exact: 'as broadcast' }[mapSel.position.precision]);
            fact(dl, 'Signal', (mapSel.snr !== null ? 'SNR ' + mapSel.snr + ' dB' : '') + (mapSel.hops !== null ? ' · ' + (mapSel.hops === 0 ? 'heard directly' : mapSel.hops + ' hops') : ''));
        } else add(info, el('p', 'muted sit-small', 'Select a marker for details. ● solid: position heard by PirateBox in the last 24 h · ○ hollow: older record' + (home ? ' · ◆ PirateBox' : '') + '.'));
        var without = feed.nodes.length - pts.length;
        add(c, el('p', 'muted sit-small', (without > 0 ? without + ' heard node' + (without === 1 ? ' has' : 's have') + ' not shared a position. ' : '') +
            'Positions are what each node broadcast, rounded by the operator\'s privacy setting. Map: Natural Earth (public domain), stored on PirateBox.' + (basemapState === 'failed' ? ' (Basemap unavailable — markers only.)' : '')));
    };

    // ---------------------------------------------------------------- charts
    function bars(rows, idx, label, unitTxt) {
        var mx = rows.reduce(function (a, r) { return Math.max(a, r[idx] || 0); }, 0);
        var box = el('div', 'mesh-hist');
        box.setAttribute('role', 'img');
        box.setAttribute('aria-label', label + ', last 24 hours, peak ' + mx + (unitTxt || ''));
        rows.forEach(function (r) {
            var v = r[idx];
            var sp = el('span', v === null || v === undefined ? 'is-gap' : null);
            sp.style.height = (v ? Math.max(4, Math.round(v / (mx || 1) * 100)) : 1) + '%';
            sp.title = clock(r[0]) + ': ' + (v === null || v === undefined ? 'no data' : v + (unitTxt || ''));
            add(box, sp);
        });
        return add(el('figure', 'mesh-fig'), box, el('figcaption', 'muted sit-small', label + ' (peak ' + mx + (unitTxt || '') + ')'));
    }

    // ---------------------------------------------------------------- telemetry
    RENDER.telemetry = function () {
        var s = clear(slot('telemetry'));
        var r = feed.radio || {};
        var c = card('This radio', 'as reported by the radio');
        var dl = add(c, el('dl', 'sit-facts'));
        fact(dl, 'Channel use', r.channel_util !== undefined ? r.channel_util + '% of airtime busy (everyone nearby)' : null);
        fact(dl, 'Own airtime', r.air_util_tx !== undefined ? r.air_util_tx + '% (this radio\'s own transmissions, last hour)' : null);
        fact(dl, 'Power', r.power === 'external' ? 'external power' : (r.power === 'battery' ? 'its own battery' + (r.battery !== undefined ? ' · ' + r.battery + '%' : '') : null));
        if (!dl.firstChild) add(c, none(feed.visibility.stats ? 'No telemetry received yet.' : 'The operator keeps radio telemetry private.'));
        add(s, c);
        var h = (feed.activity || {}).history || [];
        if (h.some(function (x) { return x[4] !== null; })) {
            var c2 = card('Channel use by hour', null);
            add(c2, bars(h, 4, 'Channel use, last reading each hour', '%'));
            add(s, c2);
        }
        if (feed.visibility.nodes) {
            var pw = feed.nodes.filter(function (n) { return n.battery !== null || n.ext_power; });
            var c3 = card('Node power', pw.length + ' reporting');
            if (!pw.length) add(c3, none('No node has reported its battery yet.'));
            else {
                var ul = add(c3, el('ul', 'mesh-batt'));
                pw.slice(0, 40).forEach(function (n) {
                    var li = add(el('li'), el('span', null, n.name || n.short || 'Node'));
                    if (n.ext_power) add(li, el('span', 'mesh-tag mesh-tag-ok', 'external power'));
                    else {
                        var m = add(el('meter'), null); m.min = 0; m.max = 100; m.low = 20; m.high = 50; m.optimum = 100; m.value = n.battery;
                        add(li, m, el('span', 'sit-small', n.battery + '%'));
                    }
                    add(ul, li);
                });
            }
            add(s, c3);
        }
    };

    // ---------------------------------------------------------------- activity
    RENDER.activity = function () {
        var s = clear(slot('activity'));
        var a = feed.activity || {};
        var c = card('Network activity', 'counts only — what PirateBox itself heard');
        add(s, c);
        if (a.heard_24h === undefined) { add(c, none('The operator keeps activity counts private.')); return; }
        var dl = add(c, el('dl', 'sit-facts'));
        fact(dl, 'Nodes heard', a.heard_15m + ' in 15 min · ' + a.heard_1h + ' in the last hour · ' + a.heard_24h + ' in 24 h');
        fact(dl, 'Packets heard', (a.packets_1h || 0) + ' in the last hour · ' + (a.packets_24h || 0) + ' in 24 h');
        fact(dl, 'Messages', (a.messages_24h || 0) + ' text messages in 24 h (all channels; only public ones are shown)');
        fact(dl, 'Last packet', ago(a.last_packet_at));
        if (a.connected_since) fact(dl, 'Radio link up', ago(a.connected_since).replace(' ago', ''));
        fact(dl, 'Radio\'s stored list', a.known_nodes !== undefined ? a.known_nodes + ' nodes — everything the radio has ever heard, not who is active now' : null);
        var h = a.history || [];
        if (h.length) {
            add(c, bars(h, 1, 'Packets heard per hour', ''));
            add(c, bars(h, 3, 'Different nodes heard per hour', ''));
        }
    };

    // ---------------------------------------------------------------- radio
    RENDER.radio = function () {
        var s = clear(slot('radio'));
        var c = card('Radio link', null);
        var dl = add(c, el('dl', 'sit-facts'));
        fact(dl, 'Status', connText()[1] + (feed.detail ? ' — ' + feed.detail : ''));
        fact(dl, 'Since', feed.since ? ago(feed.since) : null);
        fact(dl, 'Protocol', feed.protocol ? feed.protocol.charAt(0).toUpperCase() + feed.protocol.slice(1) : null);
        fact(dl, 'Radio name', feed.identity.name ? feed.identity.name + (feed.identity.short ? ' (' + feed.identity.short + ')' : '') : null);
        fact(dl, 'Region / preset', [feed.radio_settings.region, feed.radio_settings.modem].filter(Boolean).join(' · ') || null);
        var caps = Object.keys(feed.capabilities).filter(function (k) { return feed.capabilities[k] === true; });
        fact(dl, 'Supports', caps.length ? caps.join(', ').replace(/_/g, ' ') : null);
        fact(dl, 'Website sending', feed.web_tx_enabled ? 'on, within the operator\'s limits' : 'off — PirateBox only listens');
        add(s, c);
        var e = card('About PirateBox and LoRa mesh', null);
        var ul = add(e, el('ul', 'mesh-about'));
        add(ul, el('li', null, 'Plug a Meshtastic or MeshCore radio into PirateBox and it is recognised automatically; PirateBox reads it like the phone app would, without changing its settings, channels or keys.'));
        add(ul, el('li', null, 'LoRa mesh is slow, shared radio: every message uses airtime for everyone nearby. That is why sending from this website is off unless the operator allows it.'));
        add(ul, el('li', null, 'The radio itself still sends small beacons and relays other people\'s messages — normal mesh behaviour, not controlled by PirateBox.'));
        add(s, e);
    };

    // ---------------------------------------------------------------- polling
    var busy = false;
    function poll() {
        if (busy || document.hidden) return;
        busy = true;
        fetch('?fetch=feed&since=' + maxSeq, { cache: 'no-store' }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
            .then(function (j) {
                var fresh = j.messages || [];
                feed = j;
                skew = j.now - Date.now() / 1000;
                fresh.forEach(function (m) {
                    if (m.seq > maxSeq) { messages.push(m); maxSeq = m.seq; }
                });
                if (messages.length > 400) messages = messages.slice(-400);
                feed.messages = messages;
                render(current);
                if (current === 'messages' && fresh.length) markSeen();
                badges();
            }).catch(function () { /* offline page view: keep what we have */ })
            .then(function () { busy = false; });
    }
    setInterval(poll, 10000);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });
    feed.messages = messages;
    show(location.hash.slice(1) || 'overview');
}());

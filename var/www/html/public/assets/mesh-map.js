/* PirateBox mesh map (docs/MESH-DESIGN.md §16) - shared by the visitor Map tab
 * and the operator's private map (/admin/mesh-map.php).
 *
 * Offline only: the basemap is the Live Display's locally stored Natural
 * Earth geometry (/assets/basemap.json - also served over the HTTPS admin site). No tiles, no CDN.
 * It draws only coordinates it is given. The visitor page receives positions
 * already rounded on the server; this file never sees exact positions there.
 * Nothing is inferred from signal strength and no lines are drawn between
 * different nodes. The only lines are one node's own reported position
 * history (operator map).
 * Untrusted names reach the DOM via textContent only.
 */
(function () {
    'use strict';
    var SVGNS = 'http://www.w3.org/2000/svg';
    var basemapPromise = null;

    function loadBasemap() {
        if (!basemapPromise) {
            basemapPromise = fetch('/assets/basemap.json').then(function (r) {
                if (!r.ok) throw new Error(r.status);
                return r.json();
            }).catch(function () { return null; });
        }
        return basemapPromise;
    }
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
    function svg(tag, attrs) {
        var e = document.createElementNS(SVGNS, tag);
        for (var k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) e.setAttribute(k, attrs[k]);
        return e;
    }
    function km(lat1, lon1, lat2, lon2) {
        var R = 6371, r = Math.PI / 180;
        var a = Math.sin((lat2 - lat1) * r / 2), b = Math.sin((lon2 - lon1) * r / 2);
        return 2 * R * Math.asin(Math.sqrt(a * a + Math.cos(lat1 * r) * Math.cos(lat2 * r) * b * b));
    }

    /**
     * opts: nodes [{key,name,short,node_id,position:{lat,lon,precision},pos_at,last_heard,snr,rssi,hops,route,hw_model,track}],
     *       home {lat,lon,label}|null, exact bool, now() seconds, ago(t) string, fmt(t) string,
     *       freshS seconds (default 86400), tracks bool
     */
    function mount(container, opts) {
        var nodes = [], view = null, sel = null, showTracks = !!opts.tracks, bm = null, kx = 1;
        var freshS = opts.freshS || 86400;
        var wrap = put(clear(container), el('div', 'mesh-map-wrap'));
        var mapBox = put(wrap, el('div', 'mesh-map'));
        var root = svg('svg', { role: 'application', 'aria-label': 'Offline map of mesh node positions. Drag to pan, scroll or use the buttons to zoom.' });
        var gBase = svg('g', {}), gTrack = svg('g', {}), gMark = svg('g', {});
        add(root, gBase, gTrack, gMark);
        add(mapBox, root);
        var ctl = put(mapBox, el('div', 'mesh-map-ctl'));
        var scaleEl = put(mapBox, el('div', 'mesh-map-scale'));
        var status = put(mapBox, el('div', 'mesh-map-status', 'Loading the offline map…'));
        var side = put(wrap, el('div', 'mesh-map-side'));
        var info = put(side, el('div', 'mesh-map-info'));
        // search + freshness filter (2026-12-06): narrows markers and the list
        var filt = put(side, el('div', 'mesh-map-filter'));
        var fq = put(filt, el('input')); fq.type = 'search'; fq.placeholder = 'Find a node (name or ID)'; fq.setAttribute('aria-label', 'Find a node by name or ID');
        var fk = put(filt, el('select')); fk.setAttribute('aria-label', 'Which positions to show');
        [['all', 'All positions'], ['fresh', 'Recent positions only'], ['heard', 'Heard by PirateBox'], ['stored', 'Radio\'s stored list only']].forEach(function (o) {
            var op = put(fk, el('option', null, o[1])); op.value = o[0];
        });
        var query = '', kind = 'all';
        fq.addEventListener('input', function () { query = fq.value.trim().toLowerCase(); draw(); drawList(); });
        fk.addEventListener('change', function () { kind = fk.value; draw(); drawList(); });
        var listBox = put(side, el('details', 'mesh-map-listbox'));
        listBox.open = window.matchMedia ? window.matchMedia('(min-width: 900px)').matches : true;
        var listSum = put(listBox, el('summary', null, 'Nodes on the map'));
        var list = put(listBox, el('ol', 'mesh-map-list'));
        var legend = put(side, el('div', 'mesh-map-legend'));

        function button(txt, label, fn) {
            var b = el('button', null, txt);
            b.type = 'button'; b.title = label; b.setAttribute('aria-label', label);
            b.addEventListener('click', fn);
            add(ctl, b);
            return b;
        }
        button('+', 'Zoom in', function () { zoom(0.6); });
        button('−', 'Zoom out', function () { zoom(1.6); });
        button('⤢', 'Fit all nodes', function () { fit(); });
        if (opts.home) button('⌂', 'Centre on PirateBox', function () { view.cx = X(opts.home.lon); view.cy = Y(opts.home.lat); view.w = Math.min(view.w, 1.2); draw(); });
        if (opts.tracks !== undefined) {
            var tb = button('〰', 'Show or hide position history', function () { showTracks = !showTracks; tb.setAttribute('aria-pressed', String(showTracks)); draw(); });
            tb.setAttribute('aria-pressed', String(showTracks));
        }

        function X(lon) { return lon * kx; }
        function Y(lat) { return -lat; }
        // fresh = position heard by PirateBox within freshS; old = heard by PirateBox
        // earlier; stored = only in the radio's stored node list (time unknown).
        function posClass(n) { return !n.pos_at ? 'is-stored' : (opts.now() - n.pos_at < freshS ? 'is-fresh' : 'is-old'); }
        function posText(n) { var c = posClass(n); return c === 'is-fresh' ? 'recent position' : c === 'is-old' ? 'older position heard by PirateBox' : 'position from the radio\'s stored list (time unknown)'; }
        function allPts() { return nodes.filter(function (n) { return n.position; }); }
        function pts() {
            return allPts().filter(function (n) {
                var c = posClass(n);
                if (kind === 'fresh' && c !== 'is-fresh') return false;
                if (kind === 'heard' && c === 'is-stored') return false;
                if (kind === 'stored' && c !== 'is-stored') return false;
                if (!query) return true;
                return [n.name, n.short, n.node_id].some(function (v) { return v && String(v).toLowerCase().indexOf(query) !== -1; });
            });
        }
        function aspect() { var w = mapBox.clientWidth || 600, h = mapBox.clientHeight || 400; return h / w; }
        function pxUnit() { return view.w / (mapBox.clientWidth || 600); }
        function fit() {
            var all = pts().map(function (n) { return n.position; });
            if (opts.home) all.push(opts.home);
            if (!all.length) { view = { cx: X(opts.home ? opts.home.lon : -100), cy: Y(opts.home ? opts.home.lat : 40), w: 60 }; draw(); return; }
            var xs = all.map(function (p) { return X(p.lon); }), ys = all.map(function (p) { return Y(p.lat); });
            var minx = Math.min.apply(null, xs), maxx = Math.max.apply(null, xs), miny = Math.min.apply(null, ys), maxy = Math.max.apply(null, ys);
            var w = Math.max(maxx - minx, (maxy - miny) / aspect(), 0.25) * 1.3;
            view = { cx: (minx + maxx) / 2, cy: (miny + maxy) / 2, w: w };
            draw();
        }
        function zoom(f, cx, cy) {
            var nw = Math.min(400, Math.max(0.01, view.w * f));
            if (cx !== undefined) { view.cx = cx + (view.cx - cx) * nw / view.w; view.cy = cy + (view.cy - cy) * nw / view.w; }
            view.w = nw;
            draw();
        }
        function setViewBox() {
            var h = view.w * aspect();
            root.setAttribute('viewBox', (view.cx - view.w / 2) + ' ' + (view.cy - h / 2) + ' ' + view.w + ' ' + h);
        }
        function drawBase() {
            clear(gBase);
            if (!bm) return;
            var w = bm.world, g = svg('g', { transform: 'scale(' + (kx / w.unit) + ',' + (1 / w.unit) + ')' });
            w.countries.forEach(function (d) { add(g, svg('path', { d: d, class: 'mesh-map-land', 'vector-effect': 'non-scaling-stroke' })); });
            add(gBase, g);
            if (bm.region) {
                var R = bm.region, gr = svg('g', { transform: 'scale(' + (kx / R.unit) + ',' + (1 / R.unit) + ')' });
                add(gr, svg('path', { d: R.land, class: 'mesh-map-land mesh-map-land-r', 'vector-effect': 'non-scaling-stroke' }),
                    R.lakes ? svg('path', { d: R.lakes, class: 'mesh-map-water', 'vector-effect': 'non-scaling-stroke' }) : null,
                    R.states ? svg('path', { d: R.states, class: 'mesh-map-border', 'vector-effect': 'non-scaling-stroke' }) : null);
                add(gBase, gr);
            }
        }
        function draw() {
            if (!view) return;
            setViewBox();
            clear(gMark); clear(gTrack);
            var u = pxUnit(), now = opts.now();
            // places (region layer, when zoomed in enough to be useful)
            if (bm && bm.region && view.w < 8) {
                bm.region.places.slice(0, 60).forEach(function (pl) {
                    var t = svg('text', { x: X(pl[1]) , y: Y(pl[2]) - 6 * u, class: 'mesh-map-place', 'font-size': 11 * u });
                    t.textContent = pl[0];
                    add(gMark, svg('circle', { cx: X(pl[1]), cy: Y(pl[2]), r: 1.6 * u, class: 'mesh-map-placedot' }), t);
                });
            }
            if (opts.home) {
                var hx = X(opts.home.lon), hy = Y(opts.home.lat), s = 6 * u;
                var hm = svg('path', { d: 'M' + hx + ' ' + (hy - s) + 'L' + (hx + s) + ' ' + hy + 'L' + hx + ' ' + (hy + s) + 'L' + (hx - s) + ' ' + hy + 'Z', class: 'mesh-map-home' });
                var ht = svg('title', {}); ht.textContent = 'PirateBox' + (opts.home.label ? ' · ' + opts.home.label : '');
                add(hm, ht);
                add(gMark, hm);
            }
            if (showTracks) {
                pts().forEach(function (n) {
                    if (!n.track || n.track.length < 2 || (sel && sel !== n && !opts.allTracks)) return;
                    var d = n.track.map(function (p, i) { return (i ? 'L' : 'M') + X(p[2]) + ' ' + Y(p[1]); }).join('');
                    add(gTrack, svg('path', { d: d, class: 'mesh-map-track', 'vector-effect': 'non-scaling-stroke' }));
                    n.track.forEach(function (p) { add(gTrack, svg('circle', { cx: X(p[2]), cy: Y(p[1]), r: 2 * u, class: 'mesh-map-trackpt' })); });
                });
            }
            // simple screen-space clustering: nodes closer than ~22 px share one marker
            var cell = 22 * u, groups = {};
            pts().forEach(function (n) {
                var k = Math.round(X(n.position.lon) / cell) + ':' + Math.round(Y(n.position.lat) / cell);
                (groups[k] = groups[k] || []).push(n);
            });
            var visible = Object.keys(groups).length;
            Object.keys(groups).forEach(function (k) {
                var g = groups[k];
                if (g.length > 1 && g.indexOf(sel) < 0) {
                    var cx = g.reduce(function (a, n) { return a + X(n.position.lon); }, 0) / g.length;
                    var cy = g.reduce(function (a, n) { return a + Y(n.position.lat); }, 0) / g.length;
                    var c = svg('g', { class: 'mesh-map-cluster', tabindex: '0', role: 'button', 'aria-label': g.length + ' nodes here - zoom in' });
                    add(c, svg('circle', { cx: cx, cy: cy, r: 11 * u }));
                    var t = svg('text', { x: cx, y: cy + 4 * u, 'font-size': 11 * u }); t.textContent = String(g.length);
                    add(c, t);
                    var go = function () { view.cx = cx; view.cy = cy; zoom(0.35); };
                    c.addEventListener('click', go);
                    c.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } });
                    add(gMark, c);
                    return;
                }
                g.forEach(function (n) {
                    var pc = posClass(n);
                    var x = X(n.position.lon), y = Y(n.position.lat);
                    var m = svg('circle', { cx: x, cy: y, r: (n === sel ? 8 : 6) * u, tabindex: '0', role: 'button',
                        class: 'mesh-map-node ' + pc + (n === sel ? ' is-sel' : ''),
                        'aria-label': (n.name || n.short || 'Node') + ', ' + posText(n) });
                    var tt = svg('title', {}); tt.textContent = (n.name || n.short || 'Node') + ' · ' + (pc === 'is-stored' ? posText(n) : 'position heard ' + opts.ago(n.pos_at));
                    add(m, tt);
                    var pick = function () { select(n, false); };
                    m.addEventListener('click', pick);
                    m.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } });
                    add(gMark, m);
                    if (n === sel || visible <= 25) {
                        var lb = svg('text', { x: x + 9 * u, y: y + 4 * u, 'font-size': 11 * u, class: 'mesh-map-label' + (n === sel ? ' is-sel' : '') });
                        lb.textContent = n.short || (n.name || '').slice(0, 12);
                        add(gMark, lb);
                    }
                });
            });
            // scale bar: a round distance close to 90 px
            var lat = -view.cy, kmPer = km(lat, 0, lat, 90 * u / kx);
            var nice = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000].filter(function (v) { return v <= kmPer; }).pop() || 0.1;
            scaleEl.style.width = Math.round(90 * nice / kmPer) + 'px';
            scaleEl.textContent = nice >= 1 ? nice + ' km' : Math.round(nice * 1000) + ' m';
        }
        function select(n, center) {
            sel = n;
            if (n && center && n.position) { view.cx = X(n.position.lon); view.cy = Y(n.position.lat); if (view.w > 2) view.w = 1; }
            draw(); drawInfo(); drawList();
            if (opts.onSelect) opts.onSelect(n);
        }
        function fact(dl, k, v) { if (v === null || v === undefined || v === '') return; add(dl, el('dt', null, k), el('dd', null, v)); }
        function drawInfo() {
            clear(info);
            if (!sel) {
                add(info, el('p', 'muted sit-small', 'Select a marker or a node in the list for details.'));
                return;
            }
            var n = sel, now = opts.now(), fresh = n.pos_at && now - n.pos_at < freshS;
            add(info, add(el('h3'), el('span', null, n.name || n.short || 'Node'), n.short && n.name ? el('span', 'mesh-short', n.short) : null));
            var dl = put(info, el('dl', 'mesh-dl'));
            fact(dl, 'Node ID', n.node_id);
            if (n.position) {
                var p = n.position;
                fact(dl, opts.exact ? 'Reported position' : 'Position', p.lat.toFixed(opts.exact ? 5 : 2) + ', ' + p.lon.toFixed(opts.exact ? 5 : 2)
                    + (opts.exact ? '' : { area: ' (rounded, ~10 km)', approx: ' (rounded, ~1 km)', exact: ' (as broadcast)' }[p.precision] || ''));
                fact(dl, 'Position heard', n.pos_at ? opts.ago(n.pos_at) + (fresh ? '' : ' (old)') : 'from the radio\'s stored list (time unknown)');
                if (opts.home) fact(dl, 'Distance', km(opts.home.lat, opts.home.lon, p.lat, p.lon).toFixed(1) + ' km from PirateBox' + (opts.exact ? '' : ' (approx.)'));
            }
            fact(dl, opts.exact ? 'Heard by PirateBox' : 'Last heard', n.heard ? opts.ago(n.heard) : (n.last_heard ? opts.ago(n.last_heard) : null));
            if (opts.exact) fact(dl, 'Last heard (radio\'s list)', n.radio_heard ? opts.ago(n.radio_heard) : null);
            fact(dl, 'Signal', [n.snr !== null && n.snr !== undefined ? 'SNR ' + n.snr + ' dB' : '', n.rssi ? 'RSSI ' + n.rssi + ' dBm' : ''].filter(Boolean).join(' · '));
            fact(dl, 'Path', n.route === 'mqtt' ? 'via internet (MQTT)' : (n.hops === 0 ? 'heard directly' : (n.hops ? n.hops + ' hop' + (n.hops === 1 ? '' : 's') : null)));
            fact(dl, 'Hardware', [n.hw_model, n.role].filter(Boolean).join(' · '));
            if (n.track && n.track.length > 1) fact(dl, 'Position history', n.track.length + ' points since ' + opts.fmt(n.track[0][0]));
        }
        function drawList() {
            clear(list);
            var withPos = pts().slice().sort(function (a, b) { return (b.pos_at || 0) - (a.pos_at || 0) || (b.last_heard || 0) - (a.last_heard || 0); });
            var total = allPts().length;
            listSum.textContent = 'Nodes on the map (' + (withPos.length === total ? total : withPos.length + ' of ' + total) + ')';
            withPos.slice(0, 200).forEach(function (n) {
                var b = el('button', 'mesh-map-item' + (n === sel ? ' is-sel' : ''));
                b.type = 'button';
                add(b, el('span', 'mesh-map-swatch ' + posClass(n)), el('span', 'mesh-map-item-name', n.name || n.short || 'Node'),
                    el('span', 'muted sit-small', n.pos_at ? opts.ago(n.pos_at) : 'stored list'));
                b.addEventListener('click', function () { select(n, true); });
                add(list, add(el('li'), b));
            });
            var without = nodes.length - total;
            if (without > 0) add(list, el('li', 'muted sit-small mesh-map-without', without + ' node' + (without === 1 ? '' : 's') + ' without a reported position'));
            if (!total) add(list, el('li', 'muted sit-small', 'No node has reported a position yet.'));
            else if (!withPos.length) add(list, el('li', 'muted sit-small', 'No position matches this search or filter.'));
        }
        function drawLegend() {
            clear(legend);
            var ul = put(legend, el('ul', 'mesh-legend'));
            add(ul, add(el('li'), el('span', 'mesh-map-swatch is-fresh'), el('span', null, 'Position heard in the last ' + Math.round(freshS / 3600) + ' h')));
            add(ul, add(el('li'), el('span', 'mesh-map-swatch is-old'), el('span', null, 'Older position heard by PirateBox')));
            add(ul, add(el('li'), el('span', 'mesh-map-swatch is-stored'), el('span', null, 'From the radio\'s stored node list (when it was heard is unknown)')));
            add(ul, add(el('li'), el('span', 'mesh-map-swatch is-cluster'), el('span', null, 'Several nodes close together')));
            if (opts.home) add(ul, add(el('li'), el('span', 'mesh-map-swatch is-home'), el('span', null, 'PirateBox')));
            if (opts.tracks !== undefined) add(ul, add(el('li'), el('span', 'mesh-map-swatch is-track'), el('span', null, 'One node\'s own reported positions over time')));
            add(legend, el('p', 'muted sit-small', opts.exact
                ? 'Exact positions as each node broadcast them. Operator only - visitors see positions only if enabled, rounded on the server.'
                : 'Positions are what each node broadcast, rounded on PirateBox before they reach this page. Nothing is estimated from signal strength.'));
            add(legend, el('p', 'muted sit-small', 'Map: Natural Earth (public domain), stored on PirateBox.'));
        }

        // pan (drag, incl. touch), pinch and wheel zoom
        var pointers = {}, drag = null, pinch = null;
        root.addEventListener('pointerdown', function (e) {
            pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
            var ids = Object.keys(pointers);
            if (ids.length === 1) drag = { x: e.clientX, y: e.clientY, cx: view.cx, cy: view.cy, moved: false };
            if (ids.length === 2) {
                var a = pointers[ids[0]], b = pointers[ids[1]];
                pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), w: view.w };
                drag = null;
            }
        });
        root.addEventListener('pointermove', function (e) {
            if (!pointers[e.pointerId]) return;
            pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
            var ids = Object.keys(pointers);
            if (pinch && ids.length === 2) {
                var a = pointers[ids[0]], b = pointers[ids[1]], d = Math.hypot(a.x - b.x, a.y - b.y);
                if (d > 10) { view.w = Math.min(400, Math.max(0.01, pinch.w * pinch.d / d)); draw(); }
                return;
            }
            if (!drag) return;
            if (Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 4) {
                if (!drag.moved) { drag.moved = true; try { root.setPointerCapture(e.pointerId); } catch (x) { /* ignore */ } }
                var k = pxUnit();
                view.cx = drag.cx - (e.clientX - drag.x) * k; view.cy = drag.cy - (e.clientY - drag.y) * k;
                setViewBox();
            }
        });
        function up(e) {
            delete pointers[e.pointerId];
            if (drag && drag.moved) draw();
            drag = null;
            if (Object.keys(pointers).length < 2) pinch = null;
        }
        root.addEventListener('pointerup', up);
        root.addEventListener('pointercancel', up);
        root.addEventListener('wheel', function (e) {
            e.preventDefault();
            var r = root.getBoundingClientRect(), k = pxUnit(), h = view.w * aspect();
            var px = view.cx - view.w / 2 + (e.clientX - r.left) * k, py = view.cy - h / 2 + (e.clientY - r.top) * k;
            zoom(e.deltaY > 0 ? 1.25 : 0.8, px, py);
        }, { passive: false });
        if (window.ResizeObserver) new ResizeObserver(function () { if (view) draw(); }).observe(mapBox);

        function update(newNodes) {
            nodes = (newNodes || []).filter(function (n) { return n; });
            if (sel) sel = nodes.filter(function (n) { return n.key === sel.key; })[0] || null;
            var p = pts().map(function (n) { return n.position.lat; });
            if (opts.home) p.push(opts.home.lat);
            var lat0 = p.length ? p.reduce(function (a, b) { return a + b; }, 0) / p.length : 40;
            var nk = Math.cos(lat0 * Math.PI / 180);
            if (!view || Math.abs(nk - kx) > 0.05) { kx = nk; drawBase(); view = null; fit(); }
            else draw();
            drawInfo(); drawList();
        }
        drawLegend();
        loadBasemap().then(function (b) {
            bm = b;
            status.textContent = b ? '' : 'Basemap unavailable - markers only.';
            status.hidden = !!b;
            drawBase();
            if (view) draw();
        });
        update(opts.nodes);
        return { update: update, select: function (key) { select(nodes.filter(function (n) { return n.key === key; })[0] || null, true); } };
    }

    window.PBMeshMap = { mount: mount, km: km };
}());

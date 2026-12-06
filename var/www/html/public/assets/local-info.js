/* Local Information page (2026-12-06): search, category filter, copy buttons
 * and an offline locator map. Progressive enhancement - the page is fully
 * rendered server-side and readable without this script. Never uses
 * innerHTML; all text from the pack is set with textContent. */
(function () {
    'use strict';
    function $(s, r) { return (r || document).querySelector(s); }
    function $$(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
    function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
    var SVGNS = 'http://www.w3.org/2000/svg';
    function svg(tag, attrs) { var e = document.createElementNS(SVGNS, tag); for (var k in attrs) e.setAttribute(k, attrs[k]); return e; }

    document.addEventListener('DOMContentLoaded', function () {
        var bar = $('.li-toolbar');
        if (!bar) return;
        bar.hidden = false;
        var input = $('#liSearch'), chips = $$('#liChips .radio-chip'), count = $('#liCount'), none = $('#liNoResults');
        var items = $$('.li-entry, .li-row'), sections = $$('.li-section[data-cat]');
        var cat = 'all';

        function apply() {
            var q = (input.value || '').toLowerCase().trim().split(/\s+/).filter(Boolean), shown = 0;
            items.forEach(function (it) {
                var blob = it.getAttribute('data-search') || '';
                var okCat = cat === 'all' || (cat === 'essential' ? it.hasAttribute('data-essential') : it.getAttribute('data-cat') === cat);
                var ok = okCat && q.every(function (w) { return blob.indexOf(w) !== -1; });
                it.hidden = !ok;
                if (ok) shown++;
            });
            sections.forEach(function (s) {
                var any = $$('.li-entry, .li-row', s).some(function (i) { return !i.hidden; });
                s.hidden = !any;
                var tbl = $('.li-table-wrap', s);
                if (tbl) { var rows = $$('.li-row', s).some(function (i) { return !i.hidden; }); tbl.hidden = !rows; var sh = tbl.previousElementSibling; if (sh) { sh.hidden = !rows; if (sh.previousElementSibling && sh.previousElementSibling.classList.contains('li-subhead')) sh.previousElementSibling.hidden = !rows; } }
            });
            var filtering = q.length || cat !== 'all';
            count.textContent = filtering ? shown + ' of ' + items.length + ' entries' : items.length + ' entries';
            none.hidden = shown !== 0;
            if (filtering && q.length) $$('.li-entry:not([hidden]) details').forEach(function (d) { if (shown <= 3) d.open = true; });
        }
        chips.forEach(function (c) {
            c.addEventListener('click', function () {
                cat = c.getAttribute('data-cat');
                chips.forEach(function (o) { o.classList.toggle('active', o === c); o.setAttribute('aria-pressed', o === c ? 'true' : 'false'); });
                apply();
            });
        });
        input.addEventListener('input', apply);
        var q0 = new URLSearchParams(location.search).get('q');
        if (q0) input.value = q0;
        apply();

        // Copy buttons for frequencies, addresses and emails.
        $$('[data-copy]').forEach(function (n) {
            if (!navigator.clipboard) return;
            var b = el('button', 'li-copy', 'Copy');
            b.type = 'button';
            b.setAttribute('aria-label', 'Copy ' + n.getAttribute('data-copy'));
            b.addEventListener('click', function (ev) {
                ev.preventDefault();
                navigator.clipboard.writeText(n.getAttribute('data-copy')).then(function () { b.textContent = 'Copied'; setTimeout(function () { b.textContent = 'Copy'; }, 1500); }, function () { b.textContent = 'Copy failed'; });
            });
            n.parentNode.insertBefore(b, n.nextSibling);
        });

        initMap();
    });

    // ---------------------------------------------------------------- map
    function initMap() {
        var box = document.getElementById('liMap');
        if (!box || !window.fetch) return;
        var pts = JSON.parse(box.getAttribute('data-points') || '[]');
        var center = JSON.parse(box.getAttribute('data-center') || 'null');
        var span = parseFloat(box.getAttribute('data-span') || '1.5');
        if (!pts.length) return;
        var mlat = center ? center.lat : pts.reduce(function (a, p) { return a + p.lat; }, 0) / pts.length;
        var kx = Math.cos(mlat * Math.PI / 180);
        function X(lon) { return lon * kx; } function Y(lat) { return -lat; }
        var view = center ? { cx: X(center.lon), cy: Y(center.lat), w: span } : { cx: X(pts[0].lon), cy: Y(pts[0].lat), w: span };
        var s = svg('svg', { 'class': 'li-map-svg', role: 'img', 'aria-label': 'Locator map of places in this directory' });
        var gBase = svg('g', {}), gPts = svg('g', {});
        s.appendChild(gBase); s.appendChild(gPts);
        var tools = el('div', 'li-map-tools');
        var info = el('p', 'li-map-info muted', 'Select a marker to see what it is.');
        var cats = {};
        pts.forEach(function (p) { cats[p.c] = 1; });
        box.appendChild(s); box.appendChild(tools); box.appendChild(info);
        function btn(label, title, fn) { var b = el('button', 'li-map-btn', label); b.type = 'button'; b.title = title; b.setAttribute('aria-label', title); b.addEventListener('click', fn); tools.appendChild(b); }
        btn('+', 'Zoom in', function () { view.w /= 1.6; draw(); });
        btn('−', 'Zoom out', function () { view.w = Math.min(view.w * 1.6, 14); draw(); });
        btn('Fit', 'Show all places', function () { fit(); draw(); });
        var legend = el('ul', 'li-map-legend');
        Object.keys(cats).forEach(function (c) { var li = el('li'); li.appendChild(el('span', 'li-dot li-dot-' + c)); li.appendChild(document.createTextNode(' ' + c)); legend.appendChild(li); });
        box.appendChild(legend);

        function fit() {
            var xs = pts.map(function (p) { return X(p.lon); }), ys = pts.map(function (p) { return Y(p.lat); });
            var x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs), y0 = Math.min.apply(null, ys), y1 = Math.max.apply(null, ys);
            var asp = (box.clientHeight || 300) / (box.clientWidth || 400);
            view.cx = (x0 + x1) / 2; view.cy = (y0 + y1) / 2; view.w = Math.max(x1 - x0, (y1 - y0) / asp, 0.08) * 1.15;
        }
        var bm = null, selId = null;
        function draw() {
            var W = s.clientWidth || 600, H = s.clientHeight || 360, h = view.w * H / W;
            s.setAttribute('viewBox', (view.cx - view.w / 2) + ' ' + (view.cy - h / 2) + ' ' + view.w + ' ' + h);
            var u = view.w / W;
            while (gPts.firstChild) gPts.removeChild(gPts.firstChild);
            if (bm) drawPlaces(u);
            pts.forEach(function (p) {
                var c = svg('circle', { cx: X(p.lon), cy: Y(p.lat), r: (p.id === selId ? 8 : 5.5) * u, 'class': 'li-pt li-dot-' + p.c + (p.id === selId ? ' is-sel' : ''), tabindex: 0, role: 'button', 'aria-label': p.t });
                var t = svg('title', {}); t.textContent = p.t; c.appendChild(t);
                c.addEventListener('click', function () { select(p.id, false); });
                c.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); select(p.id, false); } });
                gPts.appendChild(c);
            });
        }
        function drawPlaces(u) {
            (bm.places || []).forEach(function (pl) {
                if (view.w > 3 && pl[4] > 1) return;
                var x = X(pl[1]), y = Y(pl[2]);
                gPts.appendChild(svg('circle', { cx: x, cy: y, r: 2 * u, 'class': 'li-town' }));
                var t = svg('text', { x: x + 4 * u, y: y - 3 * u, 'font-size': 11 * u, 'class': 'li-town-label' }); t.textContent = pl[0]; gPts.appendChild(t);
            });
        }
        function select(id, center) {
            selId = id;
            var p = pts.filter(function (q) { return q.id === id; })[0];
            if (!p) return;
            if (center) { view.cx = X(p.lon); view.cy = Y(p.lat); if (view.w > 0.6) view.w = 0.5; }
            while (info.firstChild) info.removeChild(info.firstChild);
            var a = el('a', null, p.t); a.href = '#e-' + p.id;
            a.addEventListener('click', function () { var d = document.querySelector('#e-' + CSS.escape(p.id) + ' details'); if (d) d.open = true; });
            info.appendChild(a);
            if (p.a) info.appendChild(document.createTextNode(' — ' + p.a));
            draw();
        }
        // "show on map" links in entries
        Array.prototype.slice.call(document.querySelectorAll('.li-onmap')).forEach(function (l) {
            l.addEventListener('click', function () { select(l.getAttribute('data-focus'), true); });
        });
        // drag to pan
        var drag = null;
        s.addEventListener('pointerdown', function (ev) { drag = { x: ev.clientX, y: ev.clientY, cx: view.cx, cy: view.cy }; s.setPointerCapture(ev.pointerId); });
        s.addEventListener('pointermove', function (ev) { if (!drag) return; var k = view.w / (s.clientWidth || 600); view.cx = drag.cx - (ev.clientX - drag.x) * k; view.cy = drag.cy - (ev.clientY - drag.y) * k; draw(); });
        s.addEventListener('pointerup', function () { drag = null; });
        s.addEventListener('wheel', function (ev) { ev.preventDefault(); view.w = Math.min(Math.max(view.w * (ev.deltaY > 0 ? 1.25 : 0.8), 0.03), 14); draw(); }, { passive: false });
        if (window.ResizeObserver) new ResizeObserver(draw).observe(s);
        draw();
        fetch('/display/?fetch=basemap', { credentials: 'same-origin' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (b) {
            if (!b || !b.region) return;
            bm = b.region;
            var g = svg('g', { transform: 'scale(' + (kx / bm.unit) + ',' + (1 / bm.unit) + ')' });
            g.appendChild(svg('path', { d: bm.land, 'class': 'li-land', 'vector-effect': 'non-scaling-stroke' }));
            g.appendChild(svg('path', { d: bm.lakes, 'class': 'li-water', 'vector-effect': 'non-scaling-stroke' }));
            (bm.rivers || []).forEach(function (rv) { g.appendChild(svg('path', { d: rv.d, 'class': 'li-river', 'vector-effect': 'non-scaling-stroke' })); });
            g.appendChild(svg('path', { d: bm.states, 'class': 'li-states', 'vector-effect': 'non-scaling-stroke' }));
            gBase.appendChild(g);
            draw();
        }).catch(function () { /* markers still work without the basemap */ });
    }
})();

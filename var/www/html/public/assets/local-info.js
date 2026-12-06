/* Local Information page (2026-12-06, refined): search, category filter,
 * repeater filter/sort, copy buttons and an offline locator map.
 * Progressive enhancement - the page is fully rendered server-side and
 * readable without this script. Never uses innerHTML; all text from the
 * pack is set with textContent. */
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
        // repeater table controls
        var repTools = $('.li-rep-tools'), repQ = $('#liRepQ'), repBand = $('#liRepBand'), repTone = $('#liRepTone'), repCount = $('#liRepCount');
        var repRows = $$('.li-row');
        if (repTools) repTools.hidden = false;

        function words(v) { return (v || '').toLowerCase().trim().split(/\s+/).filter(Boolean); }
        function repOk(r) {
            if (!repTools) return true;
            var b = r.getAttribute('data-search') || '';
            if (repBand.value && r.getAttribute('data-band') !== repBand.value) return false;
            if (repTone.checked && !r.getAttribute('data-tone')) return false;
            return words(repQ.value).every(function (w) { return b.indexOf(w) !== -1; });
        }
        function apply() {
            var q = words(input.value), shown = 0, repShown = 0;
            items.forEach(function (it) {
                var blob = it.getAttribute('data-search') || '';
                var okCat = cat === 'all' || (cat === 'essential' ? it.hasAttribute('data-essential') : it.getAttribute('data-cat') === cat);
                var ok = okCat && q.every(function (w) { return blob.indexOf(w) !== -1; });
                if (ok && it.classList.contains('li-row')) { ok = repOk(it); if (ok) repShown++; }
                it.hidden = !ok;
                if (ok) shown++;
            });
            sections.forEach(function (s) {
                var keepForRepeaterFilter = repTools && s.contains(repTools) && !q.length && (cat === 'all' || cat === 'radio');
                s.hidden = !keepForRepeaterFilter && !$$('.li-entry, .li-row', s).some(function (i) { return !i.hidden; });
            });
            if (repCount) repCount.textContent = repShown + ' of ' + repRows.length + ' repeaters';
            var filtering = q.length || cat !== 'all';
            count.textContent = filtering ? shown + ' of ' + items.length + ' entries match' : items.length + ' entries';
            none.hidden = shown !== 0;
            if (q.length && shown <= 3) $$('.li-entry:not([hidden]) details.li-more').forEach(function (d) { d.open = true; });
        }
        chips.forEach(function (c) {
            c.setAttribute('aria-pressed', c.classList.contains('active') ? 'true' : 'false');
            c.addEventListener('click', function () {
                cat = c.getAttribute('data-cat');
                chips.forEach(function (o) { o.classList.toggle('active', o === c); o.setAttribute('aria-pressed', o === c ? 'true' : 'false'); });
                apply();
                var first = $('.li-section:not([hidden])');
                if (first && cat !== 'all') first.scrollIntoView({ block: 'start' });
            });
        });
        input.addEventListener('input', apply);
        if (repTools) { repQ.addEventListener('input', apply); repBand.addEventListener('change', apply); repTone.addEventListener('change', apply); }
        var q0 = new URLSearchParams(location.search).get('q');
        if (q0) input.value = q0;
        apply();

        // sortable repeater columns
        var table = $('.li-rep-table');
        if (table) {
            var tbody = $('tbody', table), dir = { mhz: true };
            $$('th button[data-sort]', table).forEach(function (b) {
                b.addEventListener('click', function () {
                    var k = b.getAttribute('data-sort'), asc = dir[k] = !dir[k];
                    var rows = $$('tr', tbody);
                    rows.sort(function (x, y) {
                        var a = x.getAttribute('data-' + k) || '', c = y.getAttribute('data-' + k) || '';
                        var r = k === 'mhz' ? parseFloat(a) - parseFloat(c) : (a === '' ? 1 : c === '' ? -1 : a.localeCompare(c, undefined, { numeric: true }));
                        return asc ? r : -r;
                    });
                    rows.forEach(function (r) { tbody.appendChild(r); });
                    $$('th', table).forEach(function (th) { th.removeAttribute('aria-sort'); });
                    b.parentNode.setAttribute('aria-sort', asc ? 'ascending' : 'descending');
                });
            });
        }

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
        var catNames = JSON.parse(box.getAttribute('data-cats') || '{}');
        var span = parseFloat(box.getAttribute('data-span') || '1.5');
        if (!pts.length) return;
        var mlat = center ? center.lat : pts.reduce(function (a, p) { return a + p.lat; }, 0) / pts.length;
        var kx = Math.cos(mlat * Math.PI / 180);
        function X(lon) { return lon * kx; } function Y(lat) { return -lat; }
        var home = center ? { cx: X(center.lon), cy: Y(center.lat), w: span } : { cx: X(pts[0].lon), cy: Y(pts[0].lat), w: span };
        var view = { cx: home.cx, cy: home.cy, w: home.w };
        var off = {};                       // categories switched off in the legend
        var s = svg('svg', { 'class': 'li-map-svg', role: 'img', 'aria-label': 'Locator map of places in this directory' });
        var gBase = svg('g', {}), gPts = svg('g', {});
        s.appendChild(gBase); s.appendChild(gPts);
        var tools = el('div', 'li-map-tools');
        var info = el('p', 'li-map-info', 'Select a marker to see what it is.');
        box.appendChild(s); box.appendChild(tools); box.appendChild(info);
        function btn(label, title, fn) { var b = el('button', 'li-map-btn', label); b.type = 'button'; b.title = title; b.setAttribute('aria-label', title); b.addEventListener('click', fn); tools.appendChild(b); }
        btn('+', 'Zoom in', function () { view.w /= 1.6; draw(); });
        btn('−', 'Zoom out', function () { view.w = Math.min(view.w * 1.6, 14); draw(); });
        btn('Local', 'Show the local area', function () { view.cx = home.cx; view.cy = home.cy; view.w = home.w; draw(); });
        btn('All', 'Show every place on the map', function () { fit(); draw(); });

        // the legend doubles as the category filter
        var legend = el('fieldset', 'li-map-legend');
        legend.appendChild(el('legend', null, 'Show on the map'));
        var counts = {};
        pts.forEach(function (p) { counts[p.c] = (counts[p.c] || 0) + 1; });
        var boxes = {};
        Object.keys(counts).forEach(function (c) {
            var lab = el('label', 'li-map-legend-item');
            var cb = el('input'); cb.type = 'checkbox'; cb.checked = true; boxes[c] = cb;
            cb.addEventListener('change', function () { off[c] = !cb.checked; draw(); });
            lab.appendChild(cb);
            lab.appendChild(el('span', 'li-dot li-dot-' + c));
            lab.appendChild(document.createTextNode(' ' + (catNames[c] || c) + ' (' + counts[c] + ')'));
            legend.appendChild(lab);
        });
        var key = el('p', 'li-map-key muted');
        key.appendChild(el('span', 'li-dot li-dot-key'));
        key.appendChild(document.createTextNode(' published coordinates   '));
        key.appendChild(el('span', 'li-dot li-dot-key is-approx'));
        key.appendChild(document.createTextNode(' approximate (from a street address)'));
        box.appendChild(legend);
        box.appendChild(key);

        function fit() {
            var vis = pts.filter(function (p) { return !off[p.c]; });
            if (!vis.length) return;
            var xs = vis.map(function (p) { return X(p.lon); }), ys = vis.map(function (p) { return Y(p.lat); });
            var x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs), y0 = Math.min.apply(null, ys), y1 = Math.max.apply(null, ys);
            var asp = (s.clientHeight || 300) / (s.clientWidth || 400);
            view.cx = (x0 + x1) / 2; view.cy = (y0 + y1) / 2; view.w = Math.max(x1 - x0, (y1 - y0) / asp, 0.08) * 1.15;
        }
        var bm = null, selId = null;
        function draw() {
            var W = s.clientWidth || 600, H = s.clientHeight || 360, h = view.w * H / W;
            s.setAttribute('viewBox', (view.cx - view.w / 2) + ' ' + (view.cy - h / 2) + ' ' + view.w + ' ' + h);
            var u = view.w / W;
            while (gPts.firstChild) gPts.removeChild(gPts.firstChild);
            if (bm) drawPlaces(u);
            // Fan out markers that would overlap (closer than ~12 px) so each stays clickable.
            var cells = {};
            pts.filter(function (p) { return !off[p.c]; }).forEach(function (p) {
                var k = Math.round(X(p.lon) / (12 * u)) + ':' + Math.round(Y(p.lat) / (12 * u));
                (cells[k] = cells[k] || []).push(p);
            });
            Object.keys(cells).forEach(function (k) {
                var g = cells[k];
                g.forEach(function (p, i) {
                    var x0 = X(p.lon), y0 = Y(p.lat), x = x0, y = y0;
                    if (g.length > 1) {
                        var ang = 2 * Math.PI * i / g.length, rr = (8 + 2 * g.length) * u;
                        x += rr * Math.cos(ang); y += rr * Math.sin(ang);
                        gPts.appendChild(svg('line', { x1: x0, y1: y0, x2: x, y2: y, 'class': 'li-fan', 'stroke-width': u }));
                    }
                    var c = svg('circle', { cx: x, cy: y, r: (p.id === selId ? 8 : 6) * u, 'stroke-width': (p.q === 'approx' ? 2.5 : 1.2) * u,
                        'class': 'li-pt li-dot-' + p.c + (p.q === 'approx' ? ' is-approx' : '') + (p.id === selId ? ' is-sel' : ''), tabindex: 0, role: 'button',
                        'aria-label': p.t + (p.q === 'approx' ? ' (approximate position)' : '') });
                    var t = svg('title', {}); t.textContent = p.t + (p.q === 'approx' ? ' - approximate position' : ''); c.appendChild(t);
                    c.addEventListener('click', function () { select(p.id, false); });
                    c.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); select(p.id, false); } });
                    gPts.appendChild(c);
                });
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
            if (off[p.c]) { off[p.c] = false; if (boxes[p.c]) boxes[p.c].checked = true; }
            if (center) { view.cx = X(p.lon); view.cy = Y(p.lat); if (view.w > 0.6) view.w = 0.4; }
            while (info.firstChild) info.removeChild(info.firstChild);
            info.appendChild(el('strong', null, p.t));
            if (p.a) info.appendChild(document.createTextNode(' — ' + p.a));
            info.appendChild(document.createTextNode(p.q === 'approx' ? ' (approximate position) ' : ' '));
            var a = el('a', null, 'Details'); a.href = '#e-' + p.id;
            a.addEventListener('click', function () { var d = document.querySelector('#e-' + CSS.escape(p.id) + ' details'); if (d) d.open = true; });
            info.appendChild(a);
            draw();
        }
        $$('.li-onmap').forEach(function (l) {
            l.addEventListener('click', function () { select(l.getAttribute('data-focus'), true); });
        });
        var drag = null;
        s.addEventListener('pointerdown', function (ev) { drag = { x: ev.clientX, y: ev.clientY, cx: view.cx, cy: view.cy, moved: false }; });
        s.addEventListener('pointermove', function (ev) {
            if (!drag) return;
            if (!drag.moved && Math.abs(ev.clientX - drag.x) + Math.abs(ev.clientY - drag.y) < 4) return;
            if (!drag.moved) { drag.moved = true; try { s.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ } }
            var k = view.w / (s.clientWidth || 600); view.cx = drag.cx - (ev.clientX - drag.x) * k; view.cy = drag.cy - (ev.clientY - drag.y) * k; draw();
        });
        s.addEventListener('pointerup', function () { drag = null; });
        s.addEventListener('pointercancel', function () { drag = null; });
        s.addEventListener('wheel', function (ev) { ev.preventDefault(); view.w = Math.min(Math.max(view.w * (ev.deltaY > 0 ? 1.25 : 0.8), 0.03), 14); draw(); }, { passive: false });
        if (window.ResizeObserver) new ResizeObserver(draw).observe(s);
        draw();
        fetch('/assets/basemap.json').then(function (r) { return r.ok ? r.json() : null; }).then(function (b) {
            if (!b || !b.region) throw new Error('no basemap');
            bm = b.region;
            var g = svg('g', { transform: 'scale(' + (kx / bm.unit) + ',' + (1 / bm.unit) + ')' });
            g.appendChild(svg('path', { d: bm.land, 'class': 'li-land', 'vector-effect': 'non-scaling-stroke' }));
            g.appendChild(svg('path', { d: bm.lakes, 'class': 'li-water', 'vector-effect': 'non-scaling-stroke' }));
            (bm.rivers || []).forEach(function (rv) { g.appendChild(svg('path', { d: rv.d, 'class': 'li-river', 'vector-effect': 'non-scaling-stroke' })); });
            g.appendChild(svg('path', { d: bm.states, 'class': 'li-states', 'vector-effect': 'non-scaling-stroke' }));
            gBase.appendChild(g);
            draw();
        }).catch(function () { info.textContent = 'The offline basemap could not be loaded - markers are still shown.'; });
    }
})();

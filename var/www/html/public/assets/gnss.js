/* GNSS page (docs/GNSS-DESIGN.md): refreshes the readings, draws the sky plot
 * and the map. Shared by /utility/navigation/ and /admin/gnss.php. It only
 * draws what the server sent: without permission there is no position here to
 * hide. Offline: the map is the shared pb-geo.js layers, no tiles. */
(function () {
    'use strict';
    var root = document.getElementById('gnss'), boot = document.getElementById('gnss-boot');
    if (!root || !boot) return;
    var NS = 'http://www.w3.org/2000/svg';
    var $ = function (id) { return document.getElementById(id); };
    function el(tag, text) { var e = document.createElement(tag); if (text !== undefined) e.textContent = String(text); return e; }
    function svg(tag, attrs, text) {
        var e = document.createElementNS(NS, tag);
        Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
        if (text !== undefined) e.textContent = text;
        return e;
    }
    function clear(e) { while (e.firstChild) e.removeChild(e.firstChild); return e; }

    function drawSystems(v) {
        var body = clear($('gnss-systems'));
        v.systems.forEach(function (s) {
            var tr = body.appendChild(el('tr')), th = tr.appendChild(el('th', s.name));
            th.setAttribute('scope', 'row');
            [s.used, s.tracked, s.in_view, s.cn0_avg || '—', s.cn0_max || '—'].forEach(function (x) { tr.appendChild(el('td', x)); });
        });
        if (!v.systems.length) { var td = body.appendChild(el('tr')).appendChild(el('td', 'No satellites reported.')); td.setAttribute('colspan', '6'); }
    }

    // Sky plot: the centre is overhead, the rim is the horizon, north is up.
    var LETTER = { GPS: 'G', GLONASS: 'R', Galileo: 'E', BeiDou: 'C', QZSS: 'J', SBAS: 'S' };
    function drawSky(v) {
        var box = $('gnss-sky');
        if (!box) return;
        clear(box);
        var placed = (v.sky || []).filter(function (s) { return s.el !== null && s.az !== null; });
        var used = placed.filter(function (s) { return s.used; }).length;
        var s = box.appendChild(svg('svg', { viewBox: '-115 -115 230 230', role: 'img',
            'aria-label': 'Sky plot: ' + placed.length + ' satellites, ' + used + ' used for the fix' }));
        [100, 66.7, 33.3].forEach(function (r) { s.appendChild(svg('circle', { r: r, 'class': 'gnss-ring' })); });
        s.appendChild(svg('path', { d: 'M0-100V100M-100 0H100', 'class': 'gnss-ring' }));
        [['N', 0, -104], ['E', 108, 3], ['S', 0, 112], ['W', -108, 3]].forEach(function (p) {
            s.appendChild(svg('text', { x: p[1], y: p[2], 'class': 'gnss-dir' }, p[0]));
        });
        placed.forEach(function (x) {
            var r = 100 * (90 - x.el) / 90, a = x.az * Math.PI / 180;
            var g = s.appendChild(svg('g', { transform: 'translate(' + (r * Math.sin(a)).toFixed(1) + ' ' + (-r * Math.cos(a)).toFixed(1) + ')' }));
            g.appendChild(svg('title', {}, x.sys + ' ' + x.id + ': ' + (x.cn0 ? x.cn0 + ' dB-Hz' : 'not heard') + ', ' + x.el + '° up, bearing ' + x.az + '°' + (x.used ? ', used' : '')));
            g.appendChild(svg('circle', { r: 8, 'class': 'gnss-sat ' + (x.used ? 'is-used' : x.cn0 ? 'is-heard' : 'is-silent') }));
            g.appendChild(svg('text', { y: 2.4, 'class': 'gnss-satid' + (x.used ? ' is-used' : '') }, (LETTER[x.sys] || '?') + x.id));
        });
        box.appendChild(el('p', placed.length ? 'Filled: used for the fix. Outlined: heard. Dashed: above the horizon but not heard. G GPS, R GLONASS, E Galileo, C BeiDou, J QZSS, S SBAS. Centre is overhead.'
            : 'No satellite directions received yet.')).className = 'muted sit-small';
    }

    // Map: created when there is a position to show, then only moved.
    var map = null;
    function makeMap(box) {
        var r = box.appendChild(svg('svg', { role: 'application', 'aria-label': 'Offline map. Drag to pan, use the buttons to zoom.' }));
        var base = r.appendChild(svg('g')), labels = r.appendChild(svg('g', { 'class': 'geo-labels' })), mark = r.appendChild(svg('path', { 'class': 'mesh-map-home' }));
        var ctl = box.appendChild(el('div')); ctl.className = 'mesh-map-ctl';
        var at = null, view = null, kx = 1, geo = null, data = null, drag = null;
        function aspect() { return (box.clientHeight || 300) / (box.clientWidth || 600); }
        function draw() {
            if (!view) return;
            var h = view.w * aspect(), u = view.w / (box.clientWidth || 600), x = at.lon * kx, y = -at.lat, s = 8 * u;
            r.setAttribute('viewBox', (view.cx - view.w / 2) + ' ' + (view.cy - h / 2) + ' ' + view.w + ' ' + h);
            if (geo) geo.update(view, u);
            mark.setAttribute('d', 'M' + x + ' ' + (y - s) + 'L' + (x + s) + ' ' + y + 'L' + x + ' ' + (y + s) + 'L' + (x - s) + ' ' + y + 'Z');
        }
        function layers() {
            if (!window.PBGeo || !view) return;
            if (!geo) geo = window.PBGeo.create({ gBase: base, gLabels: labels, kx: kx, aspect: aspect, onChange: draw, avoid: function () { return [[at.lon * kx, -at.lat]]; } });
            else geo.setKx(kx);
            geo.setData(data);
        }
        function button(t, label, fn) { var b = ctl.appendChild(el('button', t)); b.type = 'button'; b.title = label; b.setAttribute('aria-label', label); b.onclick = function () { fn(); draw(); }; }
        function zoom(f) { view.w = Math.min(400, Math.max(0.01, view.w * f)); }
        button('+', 'Zoom in', function () { zoom(0.6); });
        button('−', 'Zoom out', function () { zoom(1.6); });
        button('⌂', 'Centre on PirateBox', function () { view.cx = at.lon * kx; view.cy = -at.lat; });
        r.addEventListener('pointerdown', function (e) { drag = { x: e.clientX, y: e.clientY, cx: view.cx, cy: view.cy }; r.setPointerCapture(e.pointerId); });
        r.addEventListener('pointermove', function (e) {
            if (!drag) return;
            var k = view.w / (box.clientWidth || 600);
            view.cx = drag.cx - (e.clientX - drag.x) * k; view.cy = drag.cy - (e.clientY - drag.y) * k;
            draw();
        });
        ['pointerup', 'pointercancel'].forEach(function (n) { r.addEventListener(n, function () { drag = null; }); });
        if (window.ResizeObserver) new ResizeObserver(draw).observe(box);
        if (window.PBGeo) window.PBGeo.load().then(function (g) {
            data = g; layers(); draw();
            $('gnss-map-note').textContent = window.PBGeo.attribution(g);
        });
        return function (p) {
            var follow = !view || (at && Math.abs(view.cx - at.lon * kx) < view.w * 0.02 && Math.abs(view.cy + at.lat) < view.w * 0.02);
            var nk = Math.cos(p.lat * Math.PI / 180), moved = Math.abs(nk - kx) > 0.02;
            at = p;
            if (!view || moved) { kx = nk; view = { cx: p.lon * kx, cy: -p.lat, w: view ? view.w : 0.5 }; layers(); }
            else if (follow) { view.cx = p.lon * kx; view.cy = -p.lat; }
            draw();
        };
    }
    function drawMap(v) {
        var box = $('gnss-map');
        if (!box) return;
        var p = v.position || v.last_fix;
        box.hidden = !p;
        if (!p) return;
        box.classList.toggle('is-old', !v.position);
        if (!map) map = makeMap(box);
        map(p);
    }

    function show(v) {
        if (!v.state) { location.reload(); return; }      // made private, or no receiver any more
        if (v.text) {
            Array.prototype.forEach.call(root.querySelectorAll('[data-gnss]'), function (e) {
                var t = v.text[e.getAttribute('data-gnss')];
                if (t !== undefined) e.textContent = t;
            });
            $('gnss-state').textContent = v.state_text;
            $('gnss-state').className = v.state === 'fix' ? 'status-ok' : v.state === 'acquiring' || v.state === 'stale' ? '' : 'status-bad';
            $('gnss-hint').textContent = v.hint;
            if ($('gnss-motion')) $('gnss-motion').hidden = $('gnss-motion-h').hidden = !v.motion;
            drawSystems(v);
        }
        drawSky(v);
        drawMap(v);
    }
    show(JSON.parse(boot.textContent));
    setInterval(function () {
        if (document.hidden) return;
        fetch(root.getAttribute('data-feed'), { cache: 'no-store', credentials: 'same-origin' })
            .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
            .then(show)
            .catch(function () {
                $('gnss-state').className = 'status-bad';
                $('gnss-state').textContent = 'Page not updating';
                $('gnss-hint').textContent = 'PirateBox could not be reached. The readings below are old.';
            });
    }, 5000);
}());

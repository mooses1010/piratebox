/* Voyage Computer (docs/VOYAGE-COMPUTER.md): refreshes the figures, draws the
 * course dial and the elevation profile. Draws only what the server sent. */
(function () {
    'use strict';
    var root = document.getElementById('trip'), boot = document.getElementById('trip-boot');
    if (!root || !boot) return;
    var NS = 'http://www.w3.org/2000/svg';
    var UNITS = { metric: ['km', 1000, 'm', 1], imperial: ['mi', 1609.344, 'ft', 3.28084], nautical: ['nmi', 1852, 'ft', 3.28084] };
    function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
    function svg(tag, attrs, text) {
        var e = document.createElementNS(NS, tag);
        Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
        if (text !== undefined) e.textContent = text;
        return e;
    }
    function clear(e) { while (e.firstChild) e.removeChild(e.firstChild); return e; }

    // The direction of travel. Without movement there is none: the needle goes.
    function dial(now) {
        var box = document.getElementById('trip-dial');
        if (!box || !now) return;
        var c = now.course_deg;
        var s = clear(box).appendChild(svg('svg', { viewBox: '-110 -110 220 220', role: 'img',
            'aria-label': c === null ? 'Course: not moving' : 'Course over ground: ' + c + ' degrees' }));
        s.appendChild(svg('circle', { r: 100, 'class': 'trip-dial-rim' }));
        for (var d = 0; d < 360; d += 15) s.appendChild(svg('path', { d: 'M0-100V' + (d % 45 ? -93 : -86), transform: 'rotate(' + d + ')', 'class': 'trip-dial-tick' }));
        [['N', 0, -66], ['E', 72, 6], ['S', 0, 80], ['W', -72, 6]].forEach(function (p) { s.appendChild(svg('text', { x: p[1], y: p[2], 'class': 'trip-dial-dir' }, p[0])); });
        if (c === null) s.appendChild(svg('text', { y: 5, 'class': 'trip-dial-none' }, 'no course'));
        else s.appendChild(svg('path', { d: 'M0-84L17 34L0 22L-17 34Z', transform: 'rotate(' + c + ')', 'class': 'trip-dial-needle' }));
    }

    function profile(box, m, unit) {
        var u = UNITS[unit], pts = m.profile || [];
        clear(box);
        if (pts.length < 2) { box.appendChild(el('p', 'muted sit-small', 'The elevation profile appears once there is some distance to show.')); return; }
        var v = pts.map(function (p) { return p[1] * u[3]; }), lo = Math.min.apply(null, v), hi = Math.max.apply(null, v);
        var least = 20 * u[3], top = hi, low = lo;
        if (hi - lo < least) { top = (hi + lo + least) / 2; low = top - least; }       // a flat road must look flat
        var pad = (top - low) * 0.08, x0 = pts[0][0], x1 = pts[pts.length - 1][0];
        low -= pad; top += pad;
        var X = function (p) { return 600 * (p[0] - x0) / Math.max(1, x1 - x0); }, Y = function (a) { return 160 - 160 * (a - low) / (top - low); };
        var line = pts.map(function (p, i) { return (i ? 'L' : 'M') + X(p).toFixed(1) + ' ' + Y(v[i]).toFixed(1); }).join('');
        var km = function (p) { return ((p[0]) / u[1]).toFixed(x1 / u[1] < 10 ? 2 : 1) + ' ' + u[0]; };
        box.appendChild(el('figcaption', 'stat-label', 'Elevation over distance'));
        var plot = box.appendChild(el('div', 'trip-plot'));
        var s = plot.appendChild(svg('svg', { viewBox: '0 0 600 160', preserveAspectRatio: 'none', role: 'img',
            'aria-label': 'Elevation from ' + Math.round(lo) + ' to ' + Math.round(hi) + ' ' + u[2] + ' over ' + km(pts[pts.length - 1]) }));
        [40, 80, 120].forEach(function (y) { s.appendChild(svg('path', { d: 'M0 ' + y + 'H600', 'class': 'trip-grid' })); });
        s.appendChild(svg('path', { d: line + 'L600 160L0 160Z', 'class': 'trip-fill' }));
        s.appendChild(svg('path', { d: line, 'class': 'trip-line' }));
        plot.appendChild(el('span', 'trip-y trip-y-hi', Math.round(top) + ' ' + u[2]));
        plot.appendChild(el('span', 'trip-y trip-y-lo', Math.round(low) + ' ' + u[2]));
        var hair = plot.appendChild(el('span', 'trip-hair')), tip = plot.appendChild(el('span', 'trip-tip'));
        hair.hidden = tip.hidden = true;
        plot.addEventListener('pointermove', function (e) {
            var r = s.getBoundingClientRect(), at = 600 * (e.clientX - r.left) / r.width, best = 0;
            pts.forEach(function (p, i) { if (Math.abs(X(p) - at) < Math.abs(X(pts[best]) - at)) best = i; });
            var f = X(pts[best]) / 600;
            hair.hidden = tip.hidden = false;
            hair.style.left = tip.style.left = f * 100 + '%';
            tip.style.transform = 'translateX(' + -f * 100 + '%)';
            tip.textContent = Math.round(v[best]) + ' ' + u[2] + ' at ' + km(pts[best]);
        });
        plot.addEventListener('pointerleave', function () { hair.hidden = tip.hidden = true; });
        var axis = box.appendChild(el('div', 'trip-x'));
        axis.appendChild(el('span', '', km(pts[0])));
        axis.appendChild(el('span', '', km(pts[pts.length - 1])));
    }

    function key(v) { return (v.now ? 1 : 0) + v.unit + v.meters.map(function (m) { return m.kind + m.id + m.n + m.paused + !!m.profile; }).join(); }
    var drawn = null, shape = {};
    function show(v) {
        if (v.off || (drawn !== null && key(v) !== drawn)) { location.replace(location.pathname); return; }    // started, ended, or made private
        drawn = key(v);
        if (v.text) Array.prototype.forEach.call(root.querySelectorAll('[data-trip]'), function (e) {
            var t = v.text[e.getAttribute('data-trip')];
            if (t !== undefined) e.textContent = t;
        });
        dial(v.now);
        v.meters.forEach(function (m) {
            var box = root.querySelector('[data-profile="' + m.kind + '"]'), now = JSON.stringify(m.profile);
            if (box && shape[m.kind] !== now) { shape[m.kind] = now; profile(box, m, v.unit); }
        });
        document.getElementById('trip-note').hidden = true;
    }
    show(JSON.parse(boot.textContent));
    setInterval(function () {
        if (document.hidden) return;
        fetch(root.getAttribute('data-feed'), { cache: 'no-store', credentials: 'same-origin' })
            .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
            .then(show)
            .catch(function () {
                var n = document.getElementById('trip-note');
                n.textContent = 'PirateBox could not be reached. These figures are old.';
                n.hidden = false;
            });
    }, 5000);
}());

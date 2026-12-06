/* Operator coordinate picker for Local Information entries (docs/OFFLINE-MAPS-DESIGN.md §5).
 *
 * Enhances any <fieldset data-geo-picker> holding inputs lat, lon and
 * coord_source. Without JavaScript the plain fields still work.
 * The map is the shared offline renderer (assets/pb-geo.js): no geocoding,
 * no network beyond PirateBox's own /assets/. Choosing a point fills in
 * latitude/longitude (5 decimals, ~1 m) and marks the source as an
 * approximate, hand-placed position. It never touches "Verified".
 */
(function () {
    'use strict';
    var SVGNS = 'http://www.w3.org/2000/svg';

    function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
    function svg(tag, attrs) { var e = document.createElementNS(SVGNS, tag); for (var k in attrs) e.setAttribute(k, attrs[k]); return e; }
    function put(p, c) { p.appendChild(c); return c; }
    function num(v, lo, hi) { var n = parseFloat(String(v).trim()); return isFinite(n) && n >= lo && n <= hi ? n : null; }
    function readPos(latI, lonI) {
        var la = num(latI.value, -90, 90), lo = num(lonI.value, -180, 180);
        return la !== null && lo !== null ? { lat: la, lon: lo } : null;
    }

    function init(fs) {
        var latI = fs.querySelector('input[name="lat"]'), lonI = fs.querySelector('input[name="lon"]'), srcI = fs.querySelector('input[name="coord_source"]');
        if (!latI || !lonI || !window.PBGeo) return;
        var center = null;
        try { center = JSON.parse(fs.getAttribute('data-center') || 'null'); } catch (e) { center = null; }

        var openBtn = el('button', 'li-pick-open', 'Choose on the map…');
        openBtn.type = 'button';
        openBtn.setAttribute('aria-expanded', 'false');
        fs.insertBefore(openBtn, fs.querySelector('label + p, p.muted') || null);

        var panel = el('div', 'li-picker');
        panel.hidden = true;
        panel.setAttribute('role', 'group');
        panel.setAttribute('aria-label', 'Choose a position on the map');
        fs.insertBefore(panel, openBtn.nextSibling);
        add(panel, el('p', 'muted sit-small', 'Click or tap the map to place the marker (again to move it). Drag to pan, scroll or use + and − to zoom. With the map focused, arrow keys nudge the marker.'));
        var tools = put(panel, el('div', 'li-map-tools'));
        var map = put(panel, svg('svg', { 'class': 'li-picker-map', tabindex: '0', role: 'application', 'aria-label': 'Offline map. Click to place the position marker.' }));
        var gBase = put(map, svg('g', {})), gLabels = put(map, svg('g', { 'class': 'geo-labels' })), gMark = put(map, svg('g', {}));
        var out = put(panel, el('output', 'li-picker-readout'));
        var attrib = put(panel, el('p', 'muted sit-small geo-attrib', 'Loading the offline map…'));
        var actions = put(panel, el('div', 'li-picker-actions'));
        function button(parent, text, cls, fn) { var b = put(parent, el('button', cls, text)); b.type = 'button'; b.addEventListener('click', fn); return b; }
        function add(p, c) { p.appendChild(c); return p; }

        var pick = null, initial = null, kx = 1, view = null, geoR = null, loaded = false;
        function X(lon) { return lon * kx; }
        function Y(lat) { return -lat; }
        function aspect() { return (map.clientHeight || 360) / (map.clientWidth || 600); }
        function u() { return view.w / (map.clientWidth || 600); }
        function draw() {
            if (!view) return;
            var h = view.w * aspect();
            map.setAttribute('viewBox', (view.cx - view.w / 2) + ' ' + (view.cy - h / 2) + ' ' + view.w + ' ' + h);
            if (geoR) geoR.update(view, u());
            while (gMark.firstChild) gMark.removeChild(gMark.firstChild);
            if (center) {
                var hx = X(center.lon), hy = Y(center.lat), s = 5 * u();
                gMark.appendChild(svg('path', { d: 'M' + hx + ' ' + (hy - s) + 'L' + (hx + s) + ' ' + hy + 'L' + hx + ' ' + (hy + s) + 'L' + (hx - s) + ' ' + hy + 'Z', 'class': 'li-picker-home' }));
            }
            if (pick) {
                var x = X(pick.lon), y = Y(pick.lat), k = u();
                gMark.appendChild(svg('path', { d: 'M' + (x - 14 * k) + ' ' + y + 'H' + (x + 14 * k) + 'M' + x + ' ' + (y - 14 * k) + 'V' + (y + 14 * k), 'class': 'li-picker-cross', 'stroke-width': 1.5 * k }));
                gMark.appendChild(svg('circle', { cx: x, cy: y, r: 7 * k, 'class': 'li-picker-pin', 'stroke-width': 2.5 * k }));
            }
            out.textContent = pick
                ? 'Selected: ' + pick.lat.toFixed(5) + ', ' + pick.lon.toFixed(5) + (sameAsInitial() ? ' (unchanged)' : '')
                : 'No position selected' + (initial ? ' - applying will remove the current position.' : '.');
            useBtn.disabled = sameAsInitial() && !!pick;
        }
        function sameAsInitial() {
            if (!pick || !initial) return !pick && !initial;
            return pick.lat.toFixed(5) === initial.lat.toFixed(5) && pick.lon.toFixed(5) === initial.lon.toFixed(5);
        }
        function zoom(f, px, py) {
            var nw = Math.min(14, Math.max(0.004, view.w * f));
            if (px !== undefined) { view.cx = px + (view.cx - px) * nw / view.w; view.cy = py + (view.cy - py) * nw / view.w; }
            view.w = nw;
            draw();
        }
        button(tools, '+', 'li-map-btn', function () { zoom(0.6); }).setAttribute('aria-label', 'Zoom in');
        button(tools, '−', 'li-map-btn', function () { zoom(1.6); }).setAttribute('aria-label', 'Zoom out');
        if (center) button(tools, 'Area', 'li-map-btn', function () { view = { cx: X(center.lon), cy: Y(center.lat), w: 0.8 }; draw(); }).title = 'The area around PirateBox';
        button(tools, 'Marker', 'li-map-btn', function () { if (pick) { view.cx = X(pick.lon); view.cy = Y(pick.lat); draw(); } }).title = 'Centre on the marker';

        var useBtn = button(actions, 'Apply', 'li-picker-apply', function () {
            latI.value = pick ? pick.lat.toFixed(5) : '';
            lonI.value = pick ? pick.lon.toFixed(5) : '';
            if (srcI) {
                if (!pick) srcI.value = '';
                else if (!sameAsInitial()) srcI.value = 'Approximate: placed by the operator on PirateBox\'s offline map (' + new Date().toISOString().slice(0, 10) + ')';
            }
            [latI, lonI, srcI].forEach(function (i) { if (i) i.dispatchEvent(new Event('input', { bubbles: true })); });
            close();
        });
        button(actions, 'Clear position', 'li-picker-clear', function () { pick = null; draw(); });
        button(actions, 'Cancel', 'li-picker-cancel', close);

        function close() { panel.hidden = true; openBtn.setAttribute('aria-expanded', 'false'); openBtn.focus(); }
        openBtn.addEventListener('click', function () {
            if (!panel.hidden) { close(); return; }
            initial = readPos(latI, lonI);
            pick = initial ? { lat: initial.lat, lon: initial.lon } : null;
            var ref = pick || center || { lat: 45.5, lon: -122.6 };
            var nk = Math.cos(ref.lat * Math.PI / 180);
            panel.hidden = false;
            openBtn.setAttribute('aria-expanded', 'true');
            if (!geoR || Math.abs(nk - kx) > 0.05) {
                kx = nk;
                if (!geoR) geoR = window.PBGeo.create({ gBase: gBase, gLabels: gLabels, kx: kx, aspect: aspect, onChange: draw,
                    avoid: function () { return pick ? [[X(pick.lon), Y(pick.lat)]] : []; } });
                else geoR.setKx(kx);
            }
            view = { cx: X(ref.lon), cy: Y(ref.lat), w: pick ? 0.12 : 0.8 };
            if (!loaded) {
                loaded = true;
                window.PBGeo.load().then(function (g) {
                    geoR.setData(g && (g.base || g.packs.length) ? g : null);
                    attrib.textContent = window.PBGeo.attribution(g);
                    draw();
                });
            }
            draw();
            map.focus();
        });

        // pointer: drag pans; a click without movement places the marker
        var drag = null;
        function toMap(ev) {
            var r = map.getBoundingClientRect(), k = view.w / (r.width || 1), h = view.w * aspect();
            return { x: view.cx - view.w / 2 + (ev.clientX - r.left) * k, y: view.cy - h / 2 + (ev.clientY - r.top) * k };
        }
        map.addEventListener('pointerdown', function (ev) { drag = { x: ev.clientX, y: ev.clientY, cx: view.cx, cy: view.cy, moved: false }; });
        map.addEventListener('pointermove', function (ev) {
            if (!drag) return;
            if (!drag.moved && Math.abs(ev.clientX - drag.x) + Math.abs(ev.clientY - drag.y) < 5) return;
            if (!drag.moved) { drag.moved = true; try { map.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ } }
            var k = u(); view.cx = drag.cx - (ev.clientX - drag.x) * k; view.cy = drag.cy - (ev.clientY - drag.y) * k; draw();
        });
        map.addEventListener('pointerup', function (ev) {
            if (drag && !drag.moved) {
                var p = toMap(ev);
                pick = { lat: Math.max(-90, Math.min(90, -p.y)), lon: Math.max(-180, Math.min(180, p.x / kx)) };
                draw();
            }
            drag = null;
        });
        map.addEventListener('pointercancel', function () { drag = null; });
        map.addEventListener('wheel', function (ev) { ev.preventDefault(); var p = toMap(ev); zoom(ev.deltaY > 0 ? 1.25 : 0.8, p.x, p.y); }, { passive: false });
        map.addEventListener('keydown', function (ev) {
            var step = 4 * u(), d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[ev.key];
            if (d && pick) {
                ev.preventDefault();
                pick = { lat: pick.lat - d[1], lon: pick.lon + d[0] / kx };
                draw();
            } else if (ev.key === '+' || ev.key === '=') { ev.preventDefault(); zoom(0.6); }
            else if (ev.key === '-') { ev.preventDefault(); zoom(1.6); }
            else if (ev.key === 'Escape') { ev.preventDefault(); close(); }
        });
        if (window.ResizeObserver) new ResizeObserver(function () { if (!panel.hidden) draw(); }).observe(map);
    }

    document.addEventListener('DOMContentLoaded', function () {
        Array.prototype.forEach.call(document.querySelectorAll('[data-geo-picker]'), init);
    });
}());

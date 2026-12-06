/* PirateBox shared offline map layers (docs/OFFLINE-MAPS-DESIGN.md).
 *
 * One renderer for every map on PirateBox: the Mesh map (visitor and operator),
 * the Local Information map and the operator's coordinate picker. Each map keeps
 * its own markers, controls and interaction; this file draws what is underneath:
 *
 *   - the world/region Natural Earth basemap  (/assets/basemap.json)
 *   - regional map packs                       (/assets/geo/packs.json -> <pack>.json)
 *     core layers (highways, large water, place and route names) load with the map;
 *     detail layers (roads, small water, rivers, city limits) load only when the
 *     view is zoomed into the pack's detail area.
 *
 * Projection (shared by every caller): x = lon * kx, y = -lat, in degrees,
 * kx = cos(reference latitude). Layers are SVG paths in fixed-point units drawn
 * with one scale() transform. Everything is local: no tiles, CDN or API.
 * Place names come from local files and reach the DOM via textContent only.
 */
(function () {
    'use strict';
    var SVGNS = 'http://www.w3.org/2000/svg';
    var cache = {};

    function getJSON(url) {
        if (!cache[url]) {
            cache[url] = fetch(url).then(function (r) {
                if (!r.ok) throw new Error(url + ' ' + r.status);
                return r.json();
            }).catch(function () { return null; });
        }
        return cache[url];
    }
    function svg(tag, attrs) {
        var e = document.createElementNS(SVGNS, tag);
        for (var k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) e.setAttribute(k, attrs[k]);
        return e;
    }
    function put(p, c) { p.appendChild(c); return c; }
    function within(inner, outer) { return inner[0] >= outer[0] && inner[1] >= outer[1] && inner[2] <= outer[2] && inner[3] <= outer[3]; }
    function overlaps(a, b) { return !(a[2] < b[0] || a[0] > b[2] || a[3] < b[1] || a[1] > b[3]); }

    /** Everything a map needs: {base, packs:[{meta, core, detail}]}. Never rejects. */
    function load() {
        return Promise.all([getJSON('/assets/basemap.json'), getJSON('/assets/geo/packs.json')]).then(function (r) {
            var metas = (r[1] && r[1].packs) || [];
            return Promise.all(metas.map(function (m) {
                return getJSON('/assets/geo/' + m.file).then(function (core) { return core ? { meta: m, core: core, detail: null } : null; });
            })).then(function (packs) { return { base: r[0], packs: packs.filter(Boolean) }; });
        });
    }

    /** Short attribution line for whatever was loaded. */
    function attribution(geo) {
        var parts = [];
        if (geo && geo.base) parts.push('Natural Earth (public domain)');
        if (geo && geo.packs.length) parts.push('US Census Bureau TIGER/Line 2024 (public domain)');
        return parts.length ? 'Map data: ' + parts.join('; ') + '. Stored on PirateBox - works offline.' : 'Offline basemap unavailable.';
    }

    /**
     * Create a layer renderer.
     * opts: gBase (SVG <g> under markers), gLabels (SVG <g> for names), kx,
     *       onChange() - called when lazily loaded detail is ready (redraw).
     * Returns { setData(geo), update(view, u), detailFor(view) }.
     *   view = {cx, cy, w} in projected units; u = projected units per CSS pixel.
     */
    function create(opts) {
        var geo = null, kx = opts.kx, packEls = [], lastView = null, lastU = 1;

        function scaleG(unit) { return svg('g', { transform: 'scale(' + (kx / unit) + ',' + (1 / unit) + ')' }); }
        function pathEl(d, cls) { return svg('path', { d: d, 'class': cls, 'vector-effect': 'non-scaling-stroke' }); }

        function drawLayers(pack, layers) {
            var unit = (pack.core && pack.core.unit) || 10000;
            layers.forEach(function (L) {
                if (!L.d) return;
                var g = scaleG(unit);
                g.appendChild(pathEl(L.d, 'geo-' + L.cls + (L.fill ? ' is-area' : '')));
                g.setAttribute('data-layer', L.id);
                slot(L.cls).appendChild(g);
                packEls.push({ el: g, layer: L, pack: pack });
            });
        }
        // Fixed drawing order, whatever loads first: land, water, rivers, limits,
        // borders, roads, highways. Lazily loaded detail slots into the same order.
        var ORDER = ['land', 'water', 'river', 'limits', 'border', 'road', 'hwy'], slots = {};
        function slot(cls) { return slots[cls] || slots.hwy; }
        function setData(g) {
            geo = g;
            while (opts.gBase.firstChild) opts.gBase.removeChild(opts.gBase.firstChild);
            packEls = []; slots = {};
            ORDER.forEach(function (k) { slots[k] = put(opts.gBase, svg('g', { 'data-slot': k })); });
            if (!geo) return;
            var b = geo.base;
            if (b && b.world) {
                var gw = put(slots.land, scaleG(b.world.unit));
                b.world.countries.forEach(function (d) { gw.appendChild(pathEl(d, 'geo-land')); });
            }
            if (b && b.region) {
                var R = b.region;
                put(slots.land, scaleG(R.unit)).appendChild(pathEl(R.land, 'geo-land geo-land-r'));
                if (R.lakes) put(slots.water, scaleG(R.unit)).appendChild(pathEl(R.lakes, 'geo-water is-area'));
                var gRiv = put(slots.river, scaleG(R.unit));
                (R.rivers || []).forEach(function (rv) { gRiv.appendChild(pathEl(rv.d, 'geo-river geo-river-coarse')); });
                packEls.push({ el: gRiv, layer: { id: 'ne-rivers', coarse: true }, pack: null });
                if (R.states) put(slots.border, scaleG(R.unit)).appendChild(pathEl(R.states, 'geo-border'));
            }
            geo.packs.forEach(function (p) {
                drawLayers(p, p.core.layers || []);
                if (p.detail) drawLayers(p, p.detail.layers || []);
            });
        }
        function viewBox(view) {
            // [minLon, minLat, maxLon, maxLat] of the visible area
            var h = view.w * (opts.aspect ? opts.aspect() : 0.6);
            return [(view.cx - view.w / 2) / kx, -(view.cy + h / 2), (view.cx + view.w / 2) / kx, -(view.cy - h / 2)];
        }
        /** The pack whose detail area is in view at this zoom, or null. */
        function detailFor(view) {
            if (!geo) return null;
            var vb = viewBox(view);
            for (var i = 0; i < geo.packs.length; i++) {
                var p = geo.packs[i];
                if (view.w / kx <= 2.6 && overlaps(vb, p.meta.detail_bbox)) return p;
            }
            return null;
        }
        function ensureDetail(p) {
            if (p.detail || p.loading || !p.core.detail_file) return;
            p.loading = true;
            getJSON('/assets/geo/' + p.core.detail_file).then(function (d) {
                p.loading = false;
                if (!d) { p.failed = true; return; }
                p.detail = d;
                drawLayers(p, d.layers || []);
                if (lastView) update(lastView, lastU);
                if (opts.onChange) opts.onChange();
            });
        }
        function update(view, u) {
            lastView = view; lastU = u;
            if (!geo) return;
            var vb = viewBox(view), wDeg = view.w / kx;
            var dp = detailFor(view);
            if (dp) ensureDetail(dp);
            // "coarse" layers step aside when the whole view is inside a loaded detail area
            var inDetail = geo.packs.some(function (p) { return p.detail && within(vb, p.meta.detail_bbox); });
            packEls.forEach(function (x) {
                var L = x.layer, show = true;
                if (L.max_w && wDeg > L.max_w) show = false;
                if (L.coarse && inDetail) show = false;
                if (L.replaces && !inDetail) show = false;
                if (L.id === 'hwy' && inDetail) show = false;
                x.el.style.display = show ? '' : 'none';
            });
            drawLabels(view, u, vb, wDeg);
        }

        // ---------------------------------------------------------- labels
        function candidates(vb, wDeg) {
            var out = [];
            var covered = function (lon, lat) {
                return geo.packs.some(function (p) { var b = p.meta.bbox; return lon >= b[0] && lon <= b[2] && lat >= b[1] && lat <= b[3]; });
            };
            geo.packs.forEach(function (p) {
                var unit = p.core.unit;
                (p.core.labels || []).forEach(function (l) {
                    var lon = l[1] / unit, lat = -l[2] / unit, kind = l[3], area = l[4] || 0;
                    if (lon < vb[0] || lon > vb[2] || lat < vb[1] || lat > vb[3]) return;
                    if (kind === 'cdp' && wDeg > 0.9) return;
                    if (kind === 'route' && wDeg > 5) return;
                    if (kind === 'city' && area < 3 && wDeg > 1.6) return;
                    if (kind === 'city' && area < 15 && wDeg > 4) return;
                    out.push({ t: l[0], lon: lon, lat: lat, kind: kind, major: kind === 'city' && area >= 60 });
                });
            });
            var R = geo.base && geo.base.region;
            if (R && R.places) {
                R.places.forEach(function (pl) {
                    if (covered(pl[1], pl[2])) return;
                    if (pl[1] < vb[0] || pl[1] > vb[2] || pl[2] < vb[1] || pl[2] > vb[3]) return;
                    out.push({ t: pl[0], lon: pl[1], lat: pl[2], kind: 'city', major: (pl[3] || 0) >= 250000 });
                });
            }
            // routes after places: a town name matters more than the third I-84 shield
            var rank = function (c) { return c.kind === 'route' ? 2 : c.major ? 0 : 1; };
            out.sort(function (a, b) { return rank(a) - rank(b); });
            return out;
        }
        function drawLabels(view, u, vb, wDeg) {
            var g = opts.gLabels;
            if (!g) return;
            while (g.firstChild) g.removeChild(g.firstChild);
            var boxes = [], max = 90, n = 0;
            (opts.avoid ? opts.avoid() : []).forEach(function (a) {
                boxes.push([a[0] - 9 * u, a[1] - 9 * u, a[0] + 9 * u, a[1] + 9 * u]);
            });
            candidates(vb, wDeg).some(function (c) {
                if (n >= max) return true;
                var fs = (c.major ? 13 : c.kind === 'route' ? 10 : c.kind === 'cdp' ? 10 : 11.5) * u;
                var x = c.lon * kx, y = -c.lat;
                var tw = c.t.length * fs * 0.56, th = fs * 1.15;
                var box = c.kind === 'route'
                    ? [x - tw / 2 - 3 * u, y - th / 2, x + tw / 2 + 3 * u, y + th / 2]
                    : [x - tw / 2, y - th - 3 * u, x + tw / 2, y + 2 * u];
                for (var i = 0; i < boxes.length; i++) {
                    var b = boxes[i];
                    if (!(box[2] < b[0] || box[0] > b[2] || box[3] < b[1] || box[1] > b[3])) return false;
                }
                boxes.push([box[0] - 2 * u, box[1] - 2 * u, box[2] + 2 * u, box[3] + 2 * u]);
                n++;
                if (c.kind === 'route') {
                    var rg = put(g, svg('g', { 'class': 'geo-route' + (c.t.indexOf('I-') === 0 ? ' is-interstate' : '') }));
                    rg.appendChild(svg('rect', { x: box[0], y: box[1], width: box[2] - box[0], height: box[3] - box[1], rx: 2 * u, 'stroke-width': u }));
                    var rt = put(rg, svg('text', { x: x, y: y + fs * 0.36, 'font-size': fs }));
                    rt.textContent = c.t;
                    return false;
                }
                if (c.kind !== 'cdp') g.appendChild(svg('circle', { cx: x, cy: y, r: (c.major ? 2.2 : 1.6) * u, 'class': 'geo-placedot' }));
                var t = put(g, svg('text', { x: x, y: y - 4 * u, 'font-size': fs, 'stroke-width': 3 * u,
                    'class': 'geo-label' + (c.major ? ' is-major' : '') + (c.kind === 'cdp' ? ' is-cdp' : '') }));
                t.textContent = c.t;
                return false;
            });
        }
        return { setData: setData, update: update, detailFor: detailFor,
                 setKx: function (k) { kx = k; if (geo) setData(geo); } };
    }

    window.PBGeo = { load: load, create: create, attribution: attribution };
}());

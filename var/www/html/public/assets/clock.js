/* Field Tools, Time & Date (docs/TIMEKEEPING.md): ticks the readings and asks
 * PirateBox for its clock again every 20 s. The visitor's own clock is never
 * shown: it only counts the milliseconds since PirateBox last answered, and
 * zone offsets come from PirateBox, including the next daylight-saving
 * changes. Every line is formatted from the same instant. */
(function () {
    'use strict';
    var boot = document.getElementById('time-boot'), grid = document.getElementById('time-now');
    if (!boot || !grid) return;
    var DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
    var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
    var base, at;
    // A counter that does not jump when the visitor's clock is changed.
    function count() { return window.performance && performance.now ? performance.now() : Date.now(); }
    function pad(n) { return (n < 10 ? '0' : '') + n; }
    function day(d) { return d.getUTCFullYear() + '-' + pad(d.getUTCMonth() + 1) + '-' + pad(d.getUTCDate()); }
    function hms(d) { return pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes()) + ':' + pad(d.getUTCSeconds()); }
    function zoneAt(t) {
        var o = base.offsets[0] || [0, 0, 'UTC'];
        base.offsets.forEach(function (x) { if (x[0] <= t) o = x; });
        return o;
    }
    function span(s) {
        var d = Math.floor(s / 86400), hours = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
        return (d ? d + 'd ' : '') + (hours ? hours + 'h ' : '') + m + 'm';
    }
    function values(ms) {
        var t = Math.floor(ms / 1000), z = zoneAt(t), u = new Date(t * 1000), l = new Date((t + z[1]) * 1000);   // l: read with the UTC getters only
        var abs = Math.abs(z[1]), off = (z[1] < 0 ? '-' : '+') + pad(Math.floor(abs / 3600)) + ':' + pad(Math.floor(abs % 3600 / 60));
        var y = l.getUTCFullYear(), jan1 = Date.UTC(y, 0, 1);
        var v = {
            local24: day(l) + ' ' + hms(l),
            local12: day(l) + ' ' + (l.getUTCHours() % 12 || 12) + ':' + pad(l.getUTCMinutes()) + ':' + pad(l.getUTCSeconds()) + (l.getUTCHours() < 12 ? ' AM' : ' PM'),
            utc: day(u) + ' ' + hms(u) + ' UTC', isoLocal: day(l) + 'T' + hms(l) + off, isoUtc: day(u) + 'T' + hms(u) + 'Z',
            date: MONTHS[l.getUTCMonth()] + ' ' + l.getUTCDate() + ', ' + y, weekday: DAYS[l.getUTCDay()],
            doy: (Math.floor((l.getTime() - jan1) / 86400000) + 1) + ' of ' + Math.round((Date.UTC(y + 1, 0, 1) - jan1) / 86400000),
            unix: String(t), zone: z[2] + ', UTC' + off
        };
        if (base.uptime_s !== null) v.uptime = span(base.uptime_s + (ms - base.now_ms) / 1000);
        if (base.sat_offset_ms !== null) { var s = new Date(ms + base.sat_offset_ms); v.sat = day(s) + ' ' + hms(s) + ' UTC'; }
        return v;
    }
    function put(e, text) { if (e && e.textContent !== text) e.textContent = text; }
    function tick() {
        var ms = base.now_ms + (count() - at), v = values(ms);
        Array.prototype.forEach.call(grid.querySelectorAll('[data-time]'), function (e) {
            var x = v[e.getAttribute('data-time')];
            if (x !== undefined) put(e, x);
        });
    }
    function seed(b) { base = b; at = count(); }
    function sources() {
        put(document.getElementById('time-label'), base.label);
        put(document.getElementById('time-detail'), base.detail);
        Array.prototype.forEach.call(document.querySelectorAll('[data-source]'), function (e) {
            var c = base.cards[e.getAttribute('data-source')];
            e.hidden = !c;
            if (!c) return;
            e.className = 'stat-card' + (c[3] ? ' time-' + c[3] : '');
            put(e.querySelector('.stat-value'), c[1]);
            put(e.querySelector('.stat-sub'), c[2]);
        });
    }
    function refresh() {
        if (document.hidden) return;
        var asked = count();
        fetch('?fetch=1', { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (b) {
            if (!b || typeof b.now_ms !== 'number') return;
            var took = count() - asked;
            seed(b);
            at -= took / 2;                             // the answer was already this old on arrival
            sources();
            tick();
        }).catch(function () { /* keeps ticking from the last answer */ });
    }
    try { seed(JSON.parse(boot.textContent)); } catch (e) { return; }
    tick();
    // On the second, so that all lines change together with PirateBox's clock.
    (function next() { setTimeout(function () { tick(); next(); }, 1005 - ((base.now_ms + count() - at) % 1000)); })();
    setInterval(refresh, 20000);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) refresh(); });
})();

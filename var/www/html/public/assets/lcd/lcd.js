/* Draws what the LCD program (piratebox_lcd.py) sends: 80 character codes, the
 * eight custom characters and the ROM's letters, all as dots. No page, value or
 * heart is made here. Data comes from window.PIRATEBOX_LCD (the single-file
 * preview) or from the address in data-fetch (the admin page). */
(function () {
    'use strict';
    var LOOKS = {
        blue: { name: 'White on blue', on: '#eef6ff', off: '#2340c4', back: '#1b35b0', darkOn: '#26305c', darkOff: '#10162f', darkBack: '#0d1228' },
        green: { name: 'Black on green', on: '#1d2a10', off: '#9dbb3c', back: '#a7c544', darkOn: '#1a2210', darkOff: '#5c6b34', darkBack: '#616f39' }
    };
    /* One picture onto a canvas; also used by panel.js. */
    function paint(canvas, p, rom, look) {
        var L = LOOKS[look], dot = 6, gap = 1, pad = 5;
        // 5x8 dots per character, and one dot of space between characters as on a real panel
        var w = (20 * 6 - 1 + 2 * pad) * dot, h = (4 * 9 - 1 + 2 * pad) * dot;
        if (canvas.width !== w) { canvas.width = w; canvas.height = h; }
        var c = canvas.getContext('2d'), text = '';
        c.fillStyle = p.light ? L.back : L.darkBack;
        c.fillRect(0, 0, w, h);
        for (var i = 0; i < 80; i++) {
            var code = p.cells[i], dots = code < 16 ? p.cgram[code & 7] : rom[code];
            text += code < 16 ? ' ' : String.fromCharCode(code);
            if (i % 20 === 19) text += '. ';
            for (var y = 0; y < 8; y++) for (var x = 0; x < 5; x++) {
                var on = dots && (dots[y] >> (4 - x) & 1);
                c.fillStyle = on ? (p.light ? L.on : L.darkOn) : (p.light ? L.off : L.darkOff);
                c.fillRect((pad + (i % 20) * 6 + x) * dot, (pad + Math.floor(i / 20) * 9 + y) * dot, dot - gap, dot - gap);
            }
        }
        canvas.setAttribute('aria-label', 'LCD shows: ' + text.replace(/\s+/g, ' ').trim());
    }
    window.PirateBoxLcd = { draw: paint };
    var root = document.getElementById('lcd-preview');
    if (!root) return;
    var bundle = window.PIRATEBOX_LCD || null, url = root.getAttribute('data-fetch');
    function el(tag, attrs, parent) {
        var e = document.createElement(tag);
        Object.keys(attrs || {}).forEach(function (k) { if (k === 'text') e.textContent = attrs[k]; else e.setAttribute(k, attrs[k]); });
        if (parent) parent.appendChild(e);
        return e;
    }
    function select(label, options, parent) {
        var l = el('label', { text: label }, parent), s = el('select', {}, l);
        fill(s, options);
        return s;
    }
    function fill(s, options) {
        var keep = s.value;
        s.textContent = '';
        Object.keys(options).forEach(function (k) { el('option', { value: k, text: options[k] }, s); });
        if (options[keep]) s.value = keep;
    }
    var bar = el('div', { 'class': 'lcd-controls' }, root);
    var what = select('Show', bundle ? bundle.what : { rotation: 'Automatic rotation' }, bar);
    var data = select('With', bundle ? bundle.kinds : { live: 'Current values', home: 'Example: in port', voyage: 'Example: under way', emergency: 'Example: emergency', bare: 'Example: nothing available' }, bar);
    var levels = { normal: 'Normal', flair: 'Flair', max: 'Maximum Flair' };
    var level = bundle && !bundle.levels ? null : select('Presentation', levels, bar);
    if (level && levels[root.getAttribute('data-level')]) level.value = root.getAttribute('data-level');
    var look = select('Panel', { blue: LOOKS.blue.name, green: LOOKS.green.name }, bar);
    var stage = el('div', { 'class': 'lcd-stage' }, root);
    var canvas = el('canvas', { role: 'img', 'aria-label': 'LCD preview' }, stage);
    var buttons = el('div', { 'class': 'lcd-controls' }, root);
    var back = el('button', { type: 'button', text: 'Previous' }, buttons);
    var pause = el('button', { type: 'button', text: 'Pause' }, buttons);
    var next = el('button', { type: 'button', text: 'Next' }, buttons);
    var note = el('p', { 'class': 'lcd-note', 'aria-live': 'off' }, root);
    var shelf = el('div', { 'class': 'lcd-gallery' }, root), chosen = null, live = document.getElementById('lcd-live');
    var film = [], rom = bundle ? bundle.rom : {}, at = 0, timer = null, playing = true, asked = 0;
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) setPlaying(false);

    /* The gallery: one button for each animation and page turn the LCD program knows. */
    function shelves(gallery) {
        if (!gallery || shelf.firstChild) return;
        el('h3', { text: 'Gallery' }, shelf);
        Object.keys(gallery).forEach(function (group) {
            var box = el('details', {}, shelf);
            el('summary', { text: group + ' (' + Object.keys(gallery[group]).length + ')' }, box);
            var row = el('div', { 'class': 'lcd-controls' }, box);
            Object.keys(gallery[group]).forEach(function (id) {
                var b = el('button', { type: 'button', text: gallery[group][id], 'aria-pressed': 'false' }, row);
                b.addEventListener('click', function () { pick(id, b); });
            });
        });
        shelf.querySelector('details').open = true;
    }
    function pick(id, button) {
        Array.prototype.forEach.call(shelf.querySelectorAll('button'), function (b) { b.setAttribute('aria-pressed', b === button ? 'true' : 'false'); });
        chosen = id;
        if (live) {
            live.hidden = !id || id.indexOf('show:') !== 0;
            if (id) live.querySelector('button').value = id.slice(5);
        }
        setPlaying(true);
        film = [];
        load();
        if (id && stage.scrollIntoView) stage.scrollIntoView({ block: 'nearest' });
    }

    function draw() {
        var step = film[at];
        if (!step) return;
        var p = step.p;
        paint(canvas, p, rom, look.value);
        note.textContent = 'Picture ' + (at + 1) + ' of ' + film.length + ', ' + (step.ms / 1000).toFixed(2) + ' s' + (p.light ? '' : ' (backlight off)') + (root.getAttribute('data-kind') === 'demo' ? ' - invented example data' : '');
    }
    function go(n) {
        if (!film.length) return;
        clearTimeout(timer);
        at = (n + film.length) % film.length;
        draw();
        if (playing && film.length > 1) timer = setTimeout(function () { go(at + 1); }, Math.max(40, film[at].ms));
        else if (playing && url && !chosen && data.value === 'live') timer = setTimeout(load, 5000);
    }
    function setPlaying(on) { playing = on; pause.textContent = on ? 'Pause' : 'Play'; if (!on) clearTimeout(timer); }
    function play(steps, demo) {
        film = steps;
        root.setAttribute('data-kind', demo ? 'demo' : 'live');
        if (film.length) go(0); else note.textContent = 'Nothing to show.';
    }
    function load() {
        clearTimeout(timer);
        if (bundle) {
            shelves(bundle.gallery);
            var name = chosen ? chosen : (level && level.value !== 'normal' ? level.value + '/' : '') + data.value + '/' + what.value;
            play(bundle.films[name] || bundle.films[data.value + '/' + what.value] || bundle.films[data.value + '/rotation'], true);
            if (!bundle.films[name]) note.textContent += ' (this example has only the rotation and the overview)';
            return;
        }
        var mine = ++asked;
        if (document.hidden) { timer = setTimeout(load, 5000); return; }
        if (!film.length) note.textContent = 'Asking the LCD program...';
        fetch(url + (url.indexOf('?') < 0 ? '?' : '&') + 'what=' + encodeURIComponent(chosen || what.value) + '&level=' + encodeURIComponent(level.value) + '&data=' + encodeURIComponent(data.value), { credentials: 'same-origin', cache: 'no-store' })
            .then(function (r) { return r.json(); })
            .then(function (d) {
                if (mine !== asked) return;
                if (!d.ok) throw new Error(d.error || 'no answer');
                rom = d.rom;
                fill(what, d.catalogue);
                shelves(d.gallery);
                play(d.steps, d.demo);
            })
            .catch(function (e) {
                if (mine !== asked) return;
                film = [];
                note.textContent = 'The preview is not available: ' + e.message + '.';
            });
    }
    what.addEventListener('change', function () { pick(null, null); });
    if (level) level.addEventListener('change', load);
    data.addEventListener('change', load);
    look.addEventListener('change', draw);
    back.addEventListener('click', function () { setPlaying(false); go(at - 1); });
    next.addEventListener('click', function () { setPlaying(false); go(at + 1); });
    pause.addEventListener('click', function () { setPlaying(!playing); if (playing) go(at); });
    load();
})();

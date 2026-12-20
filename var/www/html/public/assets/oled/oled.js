/* Plays what the OLED's drawing program sends: pictures of 1024 bytes, as the
 * display itself gets them (a byte is 8 dots downwards, lowest bit on top).
 * Nothing is drawn or decided here. */
(function () {
    'use strict';
    var root = document.getElementById('oled-preview');
    if (!root) return;
    var url = root.getAttribute('data-fetch'), shelf = document.getElementById('oled-gallery'), live = document.getElementById('oled-live');
    function el(tag, attrs, parent) {
        var e = document.createElement(tag);
        Object.keys(attrs || {}).forEach(function (k) { if (k === 'text') e.textContent = attrs[k]; else e.setAttribute(k, attrs[k]); });
        if (parent) parent.appendChild(e);
        return e;
    }
    function select(label, options, parent, value) {
        var s = el('select', {}, el('label', { text: label }, parent));
        Object.keys(options).forEach(function (k) { el('option', { value: k, text: options[k] }, s); });
        if (options[value]) s.value = value;
        return s;
    }
    var bar = el('div', { 'class': 'oled-controls' }, root);
    var what = select('Show', { rotation: 'The character, as it lives', now: 'What is on the real display' }, bar);
    var level = select('Mode', { flair: 'Flair', max: 'Maximum Flair' }, bar, root.getAttribute('data-level') === 'flair' ? 'flair' : 'max');
    var speed = select('Speed', { slow: 'Slow', normal: 'Normal', fast: 'Fast' }, bar, root.getAttribute('data-speed') || 'normal');
    var colour = select('Panel', { '#eaf4ff': 'White', '#57b7ff': 'Blue', '#ffd84a': 'Yellow' }, bar);
    var stage = el('div', { 'class': 'oled-stage' }, root);
    var canvas = el('canvas', { role: 'img', 'aria-label': 'OLED preview', width: 512, height: 256 }, stage);
    var buttons = el('div', { 'class': 'oled-controls' }, root);
    var pause = el('button', { type: 'button', text: 'Pause' }, buttons);
    var step = el('button', { type: 'button', text: 'Next picture' }, buttons);
    var again = el('button', { type: 'button', text: 'Again' }, buttons);
    var note = el('p', { 'class': 'oled-note', 'aria-live': 'polite' }, root);
    var ctx = canvas.getContext('2d'), film = null, frames = 0, fps = 12, at = 0, playing = true, timer = null, asked = 0, chosen = null, title = '';

    function bytes(text) {
        var s = atob(text), b = new Uint8Array(s.length);
        for (var i = 0; i < s.length; i++) b[i] = s.charCodeAt(i);
        return b;
    }
    function draw(n) {
        ctx.fillStyle = '#050608';
        ctx.fillRect(0, 0, 512, 256);
        if (!film) return;
        ctx.fillStyle = colour.value;
        for (var i = 0; i < 1024; i++) {
            var b = film[n * 1024 + i], x = i % 128, y = (i >> 7) * 8;
            for (var k = 0; b; k++, b >>= 1) if (b & 1) ctx.fillRect(x * 4, (y + k) * 4, 3.6, 3.6);
        }
    }
    function go() {
        clearTimeout(timer);
        if (!film) return;
        draw(at);
        if (!playing) return;
        if (what.value === 'now' && !chosen) { timer = setTimeout(load, 1000); return; }
        timer = setTimeout(function () {
            at++;
            if (at >= frames) {
                at = 0;
                if (!chosen) { load(); return; }        // the character lives on: another stretch
            }
            go();
        }, 1000 / fps);
    }
    function load() {
        clearTimeout(timer);
        if (document.hidden) { timer = setTimeout(load, 2000); return; }
        var mine = ++asked, q = chosen || what.value;
        if (q !== 'now') note.textContent = 'Drawing...';
        fetch(url + '&what=' + encodeURIComponent(q) + '&level=' + level.value + '&speed=' + speed.value, { credentials: 'same-origin', cache: 'no-store' })
            .then(function (r) { return r.json(); })
            .then(function (d) {
                if (mine !== asked) return;
                if (!d.ok) throw new Error(d.error || 'the display has not shown anything lately');
                film = bytes(d.p);
                frames = Math.floor(film.length / 1024);
                fps = d.fps || 1;
                at = 0;
                note.textContent = q === 'now' ? 'The real display, about once a second.' : (chosen ? title : 'The character at rest and busy') + ': ' + (frames / fps).toFixed(0) + ' s, ' + fps + ' pictures per second.';
                go();
            })
            .catch(function (e) {
                if (mine !== asked) return;
                film = null;
                draw(0);
                note.textContent = 'Not available: ' + e.message + '.';
                if (q === 'now' && playing) timer = setTimeout(load, 5000);
            });
    }
    function setPlaying(on) { playing = on; pause.textContent = on ? 'Pause' : 'Play'; }
    function pick(key, name, button) {
        Array.prototype.forEach.call(shelf.querySelectorAll('button'), function (b) { b.setAttribute('aria-pressed', b === button ? 'true' : 'false'); });
        chosen = key;
        title = name;
        if (live) {
            live.hidden = !key;
            live.querySelector('button').value = key || '';
        }
        setPlaying(true);
        load();
        if (key && stage.scrollIntoView) stage.scrollIntoView({ block: 'nearest' });
    }
    function gallery(d) {
        shelf.textContent = '';
        Object.keys(d.gallery).forEach(function (group, n) {
            var items = d.gallery[group], open = items.filter(function (i) { return !i.locked; }).length;
            if (!items.length) return;
            var box = el('details', {}, shelf), rows = {};
            box.open = n === 0;
            el('summary', { text: group + ' (' + (open < items.length ? open + ' of ' + items.length : open) + ')' }, box);
            items.forEach(function (i) {
                if (!rows[i.sort]) {
                    if (i.sort) el('h4', { text: i.sort }, box);
                    rows[i.sort] = el('div', { 'class': 'oled-controls' }, box);
                }
                var b = el('button', { type: 'button', text: i.locked ? 'Locked: ' + i.locked : i.title, 'aria-pressed': 'false' }, rows[i.sort]);
                if (i.locked) b.disabled = true;
                else b.addEventListener('click', function () { pick(i.key, i.title, b); });
            });
        });
        if (d.hidden) el('p', { 'class': 'muted', text: d.hidden + (d.hidden === 1 ? ' find has' : ' finds have') + ' not been met yet. They turn up by themselves, or not.' }, shelf);
    }

    what.addEventListener('change', function () { pick(null, '', null); });
    level.addEventListener('change', load);
    speed.addEventListener('change', load);
    colour.addEventListener('change', function () { draw(at); });
    pause.addEventListener('click', function () { setPlaying(!playing); go(); });
    step.addEventListener('click', function () { setPlaying(false); if (frames) at = (at + 1) % frames; go(); });
    again.addEventListener('click', function () { setPlaying(true); if (chosen && film) { at = 0; go(); } else load(); });
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) setPlaying(false);
    // One question after the other: the preview service is small on purpose.
    fetch(url + '&what=gallery', { credentials: 'same-origin', cache: 'no-store' }).then(function (r) { return r.json(); })
        .then(function (d) { if (d.ok) gallery(d); else shelf.textContent = 'Not available: ' + d.error + '.'; })
        .catch(function () { shelf.textContent = 'Not available.'; })
        .then(load);
})();

/* The touch panel without one: twelve keys or five buttons. Every press goes to the LCD program with
 * its times; what it answers (display, OLED, meaning of the buttons) is played
 * here. No menu is made in this file. Also: the live state of the real inputs. */
(function () {
    'use strict';
    function el(tag, attrs, parent) {
        var e = document.createElement(tag);
        Object.keys(attrs || {}).forEach(function (k) { if (k === 'text') e.textContent = attrs[k]; else e.setAttribute(k, attrs[k]); });
        if (parent) parent.appendChild(e);
        return e;
    }
    function choose(label, options, parent) {
        var s = el('select', {}, el('label', { text: label }, parent));
        Object.keys(options).forEach(function (k) { el('option', { value: k, text: options[k] }, s); });
        return s;
    }

    var SIGNS = { 2: '\u25B2', 4: '\u25C0', 6: '\u25B6', 8: '\u25BC' };

    function preview(root) {
        var bar = el('div', { 'class': 'lcd-controls' }, root);
        var data = choose('With', { home: 'Example: in port', voyage: 'Example: under way', emergency: 'Example: emergency', bare: 'Example: nothing available', live: 'Current values' }, bar);
        var level = choose('Presentation', { '': 'As set', normal: 'Normal', flair: 'Flair', max: 'Maximum Flair' }, bar);
        var pad = choose('Panel', { 5: 'Five buttons', 12: 'Keypad, 12 keys' }, bar), names = [];
        pad.value = root.getAttribute('data-pad') === '5' ? '5' : '12';
        try { names = JSON.parse(root.getAttribute('data-labels') || '[]'); } catch (e) { /* numbers will do */ }
        var way = choose('Mounted', { tall: 'Upright', flat: 'Lying' }, bar);
        var box = el('div', { 'class': 'panel-box' }, root), keys = el('div', { 'class': 'panel-keys', role: 'group', 'aria-label': 'Touch panel' }, box);
        var screens = el('div', { 'class': 'panel-screens' }, box);
        var lcd = el('canvas', { role: 'img', 'aria-label': 'LCD' }, screens), oled = el('canvas', { 'class': 'panel-oled', role: 'img', width: 128, height: 64, 'aria-label': 'OLED' }, screens);
        var more = el('div', { 'class': 'lcd-controls' }, root);
        var both = el('button', { type: 'button', text: 'Touch two together' }, more), brush = el('button', { type: 'button', text: 'Brush over one' }, more);
        var lock = el('button', { type: 'button', text: 'Begin locked' }, more), again = el('button', { type: 'button', text: 'Begin again' }, more);
        var note = el('p', { 'class': 'lcd-note', 'aria-live': 'polite' }, root);
        var buttons = [], edges, locked = false, film, at, timer, rom = {}, asked = 0, began, idle, down;

        // The session's own clock: real time since it began, in whole milliseconds.
        function word() { return count() === 12 ? 'Key' : 'Button'; }
        function now() { return Math.round(performance.now() - began); }
        function build() {
            keys.textContent = '';
            buttons = [];
            box.classList.toggle('pad12', count() === 12);
            way.parentNode.hidden = count() === 12;
            for (var i = 1; i <= count(); i++) key(i);
        }
        function count() { return Number(pad.value); }
        function key(n) {
            var b = el('button', { type: 'button', 'aria-label': word() + ' ' + n }, keys);
            el('b', { text: count() === 12 ? SIGNS[n] || names[n - 1] || n : n }, b);
            el('small', { text: '' }, b);
            buttons.push(b);
            b.addEventListener('pointerdown', function (e) {
                if (e.button > 0 || down[n]) return;
                try { b.setPointerCapture(e.pointerId); } catch (x) { /* the press counts all the same */ }
                press(n);
            });
            ['pointerup', 'pointercancel'].forEach(function (k) { b.addEventListener(k, function () { release(n); }); });
            b.addEventListener('click', function (e) { if (e.detail === 0) tap([n], 120); });   // keyboard
        }
        function press(n) { down[n] = true; buttons[n - 1].classList.add('down'); edges.push([now(), n, 1]); }
        function release(n) {
            if (!down[n]) return;
            down[n] = false;
            buttons[n - 1].classList.remove('down');
            edges.push([now(), n, 0]);
            idle = 0;
            ask();
        }
        function tap(list, ms) {
            var t = now();
            list.forEach(function (n) { edges.push([t, n, 1]); edges.push([t + ms, n, 0]); });
            idle = 0;
            setTimeout(ask, ms);
        }
        function reset() {
            clearTimeout(timer);
            asked++;
            edges = []; film = []; at = 0; idle = 0; down = {}; began = performance.now();
            ask();
        }
        function ask() {
            var mine = ++asked, t = now();
            if (t > 890000) { note.textContent = 'This example has run for 15 minutes. "Begin again" starts a new one.'; return; }
            fetch(root.getAttribute('data-fetch'), {
                method: 'POST', credentials: 'same-origin', cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': root.getAttribute('data-token') },
                body: JSON.stringify({ pad: count(), data: data.value, edges: edges, until: t, locked: locked, level: level.value })
            }).then(function (r) { return r.json(); }).then(function (d) {
                if (mine !== asked) return;
                if (!d.ok) throw new Error(d.error || 'no answer');
                rom = d.rom; film = d.steps; at = 0;
                // The answer begins at the moment of asking; catch up with the time it took.
                var late = now() - t;
                while (at < film.length - 1 && film[at].ms <= late && film[at].ms < 1000) { late -= film[at].ms; at++; }
                var last = d.touches.length ? d.touches[d.touches.length - 1][1] : null;
                note.textContent = [typeof last === 'string' ? 'Ignored: ' + last + '.' : '', d.log.length ? 'On the real box: ' + d.log[d.log.length - 1] + '.' : '', d.locked ? 'Locked; opens with ' + [].concat(d.code).join(' ') + '.' : '']
                    .filter(Boolean).join(' ') || (data.value === 'live' ? 'Current values; the buttons change nothing.' : 'Invented example data.');
                step();
            }).catch(function (e) { if (mine === asked) note.textContent = 'The preview is not available: ' + e.message + '.'; });
        }
        function step() {
            clearTimeout(timer);
            var f = film[at];
            if (!f) return;
            window.PirateBoxLcd.draw(lcd, f.p, rom, 'blue');
            f.k.forEach(function (label, i) {
                if (!buttons[i]) return;
                buttons[i].lastChild.textContent = label;
                buttons[i].setAttribute('aria-label', word() + ' ' + (i + 1) + (label ? ': ' + label : ''));
            });
            drawOled(f.o);
            timer = setTimeout(function () {
                if (at < film.length - 1) { at++; step(); } else if (++idle < 15 && !document.hidden) ask(); else note.textContent = 'Paused. Touch a button to go on.';
            }, Math.max(30, f.ms));
        }
        function drawOled(hex) {
            var c = oled.getContext('2d');
            c.fillStyle = '#05070c';
            c.fillRect(0, 0, 128, 64);
            c.fillStyle = '#e8f6ff';
            if (!hex) { c.font = '9px sans-serif'; c.fillStyle = '#54616c'; c.textAlign = 'center'; c.fillText('OLED: its own pages', 64, 35); return; }
            for (var i = 0; i < 1024; i++) {
                var v = parseInt(hex.substr(i * 2, 2), 16);
                for (var x = 0; x < 8; x++) if (v >> (7 - x) & 1) c.fillRect(i % 16 * 8 + x, i >> 4, 1, 1);
            }
        }
        pad.addEventListener('change', function () { build(); reset(); });
        data.addEventListener('change', reset);
        level.addEventListener('change', reset);
        way.addEventListener('change', function () { box.classList.toggle('flat', way.value === 'flat'); });
        both.addEventListener('click', function () { tap(count() === 12 ? [5, 6] : [2, 3], 200); });
        brush.addEventListener('click', function () { tap([1], 12); });
        lock.addEventListener('click', function () { locked = true; reset(); });
        again.addEventListener('click', function () { locked = false; reset(); });
        build();
        reset();
    }

    function live(root) {
        var line = el('p', { 'aria-live': 'polite', text: 'Asking...' }, root), dots = el('ul', { 'class': 'panel-dots' }, root), grid = el('div', { 'class': 'panel-table' }, root);
        var offer = el('p', {}, root), more = el('p', { 'class': 'muted' }, root), items = [], names = [];
        try { names = JSON.parse(root.getAttribute('data-labels') || '[]'); } catch (e) { /* numbers will do */ }
        function words(o) { return Object.keys(o || {}).map(function (k) { return k + ': ' + o[k]; }).join(', ') || 'none'; }
        function show(v) { return v === null || v === undefined ? '--' : String(v); }
        function build(n) {
            dots.textContent = '';
            dots.className = 'panel-dots' + (n === 12 ? ' pad12' : '');
            items = [];
            for (var i = 0; i < n; i++) items.push(el('li', {}, dots));
        }
        // The keypad's figures: one row per key, in the order of the board.
        function figures(s) {
            var p = s.pad, t = el('table', {}), head = el('tr', {}, t);
            grid.textContent = '';
            ['Key', 'Electrode', 'State', 'Reading', 'Baseline', 'Difference', 'Touch / let go', 'Noise', 'Weakest tap', 'From neighbours', 'Taps', 'Refused'].forEach(function (x) { el('th', { text: x }, head); });
            for (var i = 0; i < 12; i++) {
                var r = p.readings ? p.readings[i] : null, b = p.baselines ? p.baselines[i] : null, tr = el('tr', s.levels[i] ? { 'class': 'on' } : {}, t);
                [(i + 1) + ' ' + (names[i] || ''), p.electrodes[i], s.out[i] || (s.levels[i] ? 'touched' : 'free'), show(r), show(b), r === null ? '--' : b - r, p.touch[i] + ' / ' + p.release[i],
                    show(p.noise[i]), show(p.weakest[i]), p.stray[i], s.taps[i], s.spoilt[i]].forEach(function (x) { el('td', { text: String(x) }, tr); });
            }
            grid.appendChild(t);
            offer.textContent = '';
            var field = document.getElementById('t-thresholds');
            if (!p.suggest) return;
            if (p.suggest.indexOf(null) >= 0) { offer.textContent = 'Every key is measured, but not every one is good: its weakest tap is too close to the noise or to what its neighbours cause. See docs/TOUCH-PANEL.md section 10.'; return; }
            offer.textContent = 'Suggested thresholds: ' + p.suggest.join(' ') + ' ';
            if (field) el('button', { type: 'button', text: 'Fill in below' }, offer).addEventListener('click', function () { field.value = p.suggest.join(' '); field.focus(); });
        }
        function look() {
            if (document.hidden) { setTimeout(look, 3000); return; }
            fetch(root.getAttribute('data-fetch'), { credentials: 'same-origin', cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (d) {
                var s = d.touch && d.touch.state;
                dots.hidden = !s;
                if (!s) {
                    line.textContent = 'The input service is not running, so there is nothing to see.';
                    more.textContent = grid.textContent = offer.textContent = '';
                    setTimeout(look, 10000);
                    return;
                }
                if (items.length !== s.levels.length) build(s.levels.length);
                items.forEach(function (li, i) {
                    li.className = s.levels[i] ? 'on' : '';
                    li.textContent = (names[i] && s.levels.length === 12 ? names[i] : 'Button ' + (i + 1)) + ': ' + (s.out[i] || (s.levels[i] ? 'touched' : 'free')) + ' (' + s.taps[i] + ')';
                });
                if (s.pad) figures(s); else grid.textContent = offer.textContent = '';
                var last = s.last[s.last.length - 1];
                line.textContent = (s.pad && !s.pad.working ? 'The keypad is not usable: ' + s.pad.word + '. Next try in ' + show(s.pad.retry_s) + ' s. ' : '') +
                    (last ? 'Last: ' + (last.button ? 'tap on ' + last.button : 'refused, ' + last.refused + ', ' + last.buttons.join('+')) + ', ' + last.ms + ' ms' + (last.peak ? ', strength ' + last.peak : '') + ', ' + Math.max(0, Math.round(d.now - last.at)) + ' s ago.' : 'No touch since the service started.');
                more.textContent = 'Refused - ' + words(s.refused) + '. Together - ' + words(s.pairs) + '. Passed on to: ' + (s.sent_to || 'nobody yet') + '.' + (s.paused ? ' Pausing after many unclear touches.' : '') +
                    (s.pad ? ' Keypad - transfer errors: ' + s.pad.errors + ', connection lost: ' + s.pad.losses + ', restarted by itself: ' + s.pad.resets + ', new baselines: ' + s.pad.renewed + '.' : '');
                setTimeout(look, 1000);
            }).catch(function () { line.textContent = 'No answer.'; setTimeout(look, 10000); });
        }
        look();
    }
    var p = document.getElementById('panel-preview'), l = document.getElementById('panel-live');
    if (p) preview(p);
    if (l) live(l);
})();

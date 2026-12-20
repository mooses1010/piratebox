/* The five buttons without a panel. Every press goes to the LCD program with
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

    function preview(root) {
        var bar = el('div', { 'class': 'lcd-controls' }, root);
        var data = choose('With', { home: 'Example: in port', voyage: 'Example: under way', emergency: 'Example: emergency', bare: 'Example: nothing available', live: 'Current values' }, bar);
        var level = choose('Presentation', { '': 'As set', normal: 'Normal', flair: 'Flair', max: 'Maximum Flair' }, bar);
        var way = choose('Panel', { tall: 'Upright', flat: 'Lying' }, bar);
        var box = el('div', { 'class': 'panel-box' }, root), keys = el('div', { 'class': 'panel-keys', role: 'group', 'aria-label': 'Touch panel' }, box);
        var screens = el('div', { 'class': 'panel-screens' }, box);
        var lcd = el('canvas', { role: 'img', 'aria-label': 'LCD' }, screens), oled = el('canvas', { 'class': 'panel-oled', role: 'img', width: 128, height: 64, 'aria-label': 'OLED' }, screens);
        var more = el('div', { 'class': 'lcd-controls' }, root);
        var both = el('button', { type: 'button', text: 'Touch 2 and 3 together' }, more), brush = el('button', { type: 'button', text: 'Brush over 1' }, more);
        var lock = el('button', { type: 'button', text: 'Begin locked' }, more), again = el('button', { type: 'button', text: 'Begin again' }, more);
        var note = el('p', { 'class': 'lcd-note', 'aria-live': 'polite' }, root);
        var buttons = [], edges, locked = false, film, at, timer, rom = {}, asked = 0, began, idle, down;

        // The session's own clock: real time since it began, in whole milliseconds.
        function now() { return Math.round(performance.now() - began); }
        for (var i = 1; i <= 5; i++) (function (n) {
            var b = el('button', { type: 'button', 'aria-label': 'Button ' + n }, keys);
            el('b', { text: n }, b);
            el('small', { text: '' }, b);
            buttons.push(b);
            b.addEventListener('pointerdown', function (e) {
                if (e.button > 0 || down[n]) return;
                try { b.setPointerCapture(e.pointerId); } catch (x) { /* the press counts all the same */ }
                press(n);
            });
            ['pointerup', 'pointercancel'].forEach(function (k) { b.addEventListener(k, function () { release(n); }); });
            b.addEventListener('click', function (e) { if (e.detail === 0) tap([n], 120); });   // keyboard
        })(i);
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
                body: JSON.stringify({ data: data.value, edges: edges, until: t, locked: locked, level: level.value })
            }).then(function (r) { return r.json(); }).then(function (d) {
                if (mine !== asked) return;
                if (!d.ok) throw new Error(d.error || 'no answer');
                rom = d.rom; film = d.steps; at = 0;
                // The answer begins at the moment of asking; catch up with the time it took.
                var late = now() - t;
                while (at < film.length - 1 && film[at].ms <= late && film[at].ms < 1000) { late -= film[at].ms; at++; }
                var last = d.touches.length ? d.touches[d.touches.length - 1][1] : null;
                note.textContent = [typeof last === 'string' ? 'Ignored: ' + last + '.' : '', d.log.length ? 'On the real box: ' + d.log[d.log.length - 1] + '.' : '', d.locked ? 'Locked; opens with ' + d.code.split('').join(' ') + '.' : '']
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
                buttons[i].lastChild.textContent = label;
                buttons[i].setAttribute('aria-label', 'Button ' + (i + 1) + (label ? ': ' + label : ''));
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
        data.addEventListener('change', reset);
        level.addEventListener('change', reset);
        way.addEventListener('change', function () { box.classList.toggle('flat', way.value === 'flat'); });
        both.addEventListener('click', function () { tap([2, 3], 200); });
        brush.addEventListener('click', function () { tap([1], 12); });
        lock.addEventListener('click', function () { locked = true; reset(); });
        again.addEventListener('click', function () { locked = false; reset(); });
        reset();
    }

    function live(root) {
        var line = el('p', { 'aria-live': 'polite', text: 'Asking...' }, root), dots = el('ul', { 'class': 'panel-dots' }, root), more = el('p', { 'class': 'muted' }, root), items = [];
        for (var i = 1; i <= 5; i++) items.push(el('li', { text: 'Button ' + i }, dots));
        dots.hidden = true;
        function words(o) { return Object.keys(o || {}).map(function (k) { return k + ': ' + o[k]; }).join(', ') || 'none'; }
        function look() {
            if (document.hidden) { setTimeout(look, 3000); return; }
            fetch(root.getAttribute('data-fetch'), { credentials: 'same-origin', cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (d) {
                var s = d.touch && d.touch.state;
                dots.hidden = !s;
                if (!s) {
                    line.textContent = 'The input service is not running, so there is nothing to see.';
                    more.textContent = '';
                    setTimeout(look, 10000);
                    return;
                }
                items.forEach(function (li, i) {
                    li.className = s.levels[i] ? 'on' : '';
                    li.textContent = 'Button ' + (i + 1) + ': ' + (s.out[i] || (s.levels[i] ? 'touched' : 'free')) + ' (' + s.taps[i] + ')';
                });
                var last = s.last[s.last.length - 1];
                line.textContent = last ? 'Last: ' + (last.button ? 'tap on ' + last.button : 'refused, ' + last.refused + ', ' + last.buttons.join('+')) + ', ' + last.ms + ' ms, ' + Math.max(0, Math.round(d.now - last.at)) + ' s ago.' : 'No touch since the service started.';
                more.textContent = 'Refused - ' + words(s.refused) + '. Together - ' + words(s.pairs) + '. Passed on to: ' + (s.sent_to || 'nobody yet') + '.' + (s.paused ? ' Pausing after many unclear touches.' : '');
                setTimeout(look, 1000);
            }).catch(function () { line.textContent = 'No answer.'; setTimeout(look, 10000); });
        }
        look();
    }
    var p = document.getElementById('panel-preview'), l = document.getElementById('panel-live');
    if (p) preview(p);
    if (l) live(l);
})();

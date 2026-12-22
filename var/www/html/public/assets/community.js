/*
 * PirateBox community pages: Chat, Logbook, Bulletin badges, file upload
 * (2026-12-21, docs/COMMUNITY-BOARDS.md).
 *
 * Written in plain ES5 (no arrow functions, let/const, template strings,
 * async or fetch) so it also runs on older phones and tablets; every page it
 * touches still works with scripts switched off. Loaded by includes/navbar.php.
 */
(function () {
    'use strict';

    var BOARDS = {
        chat: { badge: 'badge-chat', key: 'piratebox_last_chat_id', page: /\/chat\.php$/ },
        logbook: { badge: 'badge-messages', key: 'piratebox_last_message_id', page: /\/messages\.php$/ },
        bulletin: { badge: 'badge-bulletin', key: 'piratebox_last_bulletin_id', page: /\/bulletin\.php$/ }
    };

    // ---- small helpers -------------------------------------------------

    function $(id) { return document.getElementById(id); }

    function store(key, value) {
        try {
            if (value === undefined) return window.localStorage ? window.localStorage.getItem(key) : null;
            if (window.localStorage) window.localStorage.setItem(key, String(value));
        } catch (e) { /* private browsing or storage switched off */ }
        return null;
    }

    function parseJson(text) {
        try { return JSON.parse(text); } catch (e) { return null; }
    }

    /*
     * One request. done(status, json, xhr): status 0 = no answer at all.
     * opts: method, body (string or FormData), json (send the "fetch"
     * header so the server answers in JSON), progress (fn(loaded, total)).
     */
    function request(url, opts, done) {
        var xhr = new XMLHttpRequest();
        xhr.open(opts.method || 'GET', url, true);
        if (opts.json !== false) {
            xhr.setRequestHeader('X-Requested-With', 'fetch');
            xhr.setRequestHeader('Accept', 'application/json');
        }
        if (typeof opts.body === 'string') {
            xhr.setRequestHeader('Content-Type', 'application/x-www-form-urlencoded');
        }
        if (opts.progress && xhr.upload) {
            xhr.upload.onprogress = function (e) { if (e.lengthComputable) opts.progress(e.loaded, e.total); };
        }
        xhr.onreadystatechange = function () {
            if (xhr.readyState !== 4) return;
            done(xhr.status, parseJson(xhr.responseText), xhr);
        };
        try { xhr.send(opts.body === undefined ? null : opts.body); } catch (e) { done(0, null, xhr); }
        return xhr;
    }

    function encode(fields) {
        var parts = [];
        for (var k in fields) {
            if (Object.prototype.hasOwnProperty.call(fields, k)) {
                parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(fields[k]));
            }
        }
        return parts.join('&');
    }

    function newNonce() {
        var a = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_', out = '', i, bytes = null;
        try {
            if (window.crypto && window.crypto.getRandomValues) {
                bytes = new Uint8Array(16);
                window.crypto.getRandomValues(bytes);
            }
        } catch (e) { bytes = null; }
        for (i = 0; i < 16; i++) out += a.charAt((bytes ? bytes[i] : Math.floor(Math.random() * 256)) % 64);
        return out;
    }

    function setNotice(el, text, tone) {
        if (!el) return;
        el.className = 'form-notice' + (tone ? ' form-notice-' + tone : '');
        el.textContent = text || '';
        el.hidden = !text;
    }

    function onReady(fn) {
        if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
        else fn();
    }

    // ---- forms that must not be sent twice -----------------------------

    // A plain form (Logbook, Bulletin, and Chat without scripts) disables its
    // button once sent. The server also recognises a resent form by its
    // one-time nonce, so this is only the first line of defence; the button
    // comes back after a while (or on Back) in case the page never left.
    function guardForms() {
        var forms = document.querySelectorAll('form[data-submit-once]');
        for (var i = 0; i < forms.length; i++) {
            (function (form) {
                if (form.id === 'chat-form') return; // sent by script below
                form.addEventListener('submit', function () {
                    var btn = form.querySelector('button[type="submit"]');
                    if (!btn) return;
                    // Disabled after the browser has collected the fields.
                    setTimeout(function () { btn.disabled = true; }, 0);
                    setTimeout(function () { btn.disabled = false; }, 15000);
                });
                window.addEventListener('pageshow', function () {
                    var btn = form.querySelector('button[type="submit"]');
                    if (btn) btn.disabled = false;
                });
            })(forms[i]);
        }
    }

    function counters() {
        var fields = document.querySelectorAll('#message-form textarea[name="message"], #bulletin-form textarea[name="message"], #chat-form input[name="message"]');
        var out = $('char-count');
        if (!out || !fields.length) return;
        var field = fields[0], max = field.getAttribute('maxlength');
        var update = function () { out.textContent = field.value.length + ' / ' + max; };
        field.addEventListener('input', update);
        update();
    }

    // ---- unread badges -------------------------------------------------

    // Rules (docs/COMMUNITY-BOARDS.md): IDs only go up, also when a board is
    // cleared. A first visit starts from "everything so far is seen" rather
    // than greeting newcomers with 100 unread. A stored mark above the
    // board's highest ID comes from an older numbering (before 2026-12-21,
    // or a restored backup) and is reset. Hidden entries never count.
    function badgeCount(info, seen) {
        var n = 0;
        for (var i = 0; i < info.ids.length; i++) if (info.ids[i] > seen) n++;
        return n;
    }

    function updateBadges(counts) {
        var path = window.location.pathname;
        for (var name in BOARDS) {
            if (!Object.prototype.hasOwnProperty.call(BOARDS, name) || !counts[name]) continue;
            var b = BOARDS[name], info = counts[name], el = $(b.badge);
            var raw = store(b.key), seen = raw === null ? NaN : parseInt(raw, 10);
            if (isNaN(seen) || seen > info.last || b.page.test(path)) {
                seen = info.last;
                store(b.key, seen);
            }
            var n = badgeCount(info, seen);
            if (el) {
                // The number for the eye, "3 new" for a screen reader.
                el.textContent = n > 0 ? (n > 99 ? '99+' : String(n)) : '';
                if (n > 0) {
                    var sr = document.createElement('span');
                    sr.className = 'visually-hidden';
                    sr.textContent = ' new';
                    el.appendChild(sr);
                }
                el.style.display = n > 0 ? 'inline-block' : 'none';
            }
        }
    }

    function startBadges() {
        var any = $('badge-chat') || $('badge-messages') || $('badge-bulletin');
        // Not on the HTTPS admin site: it serves only /admin/ and /assets/.
        if (!any || window.location.protocol === 'https:') return;
        var busy = false;
        var poll = function () {
            if (busy || document.hidden) return;
            busy = true;
            request('/board-counts.php', {}, function (status, json) {
                busy = false;
                if (status === 200 && json) updateBadges(json);
            });
        };
        poll();
        setInterval(poll, 5000);
        document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });
    }

    // ---- chat ----------------------------------------------------------

    function chatItem(msg) {
        var li = document.createElement('li');
        li.setAttribute('data-id', String(msg.id));
        var small = document.createElement('small');
        var name = document.createElement('span');
        name.className = 'chat-name';
        name.textContent = msg.name;
        small.appendChild(name);
        small.appendChild(document.createTextNode(' ('));
        var time = document.createElement('time');
        time.className = 'chat-timestamp';
        time.textContent = msg.time || '';
        small.appendChild(time);
        small.appendChild(document.createTextNode('): '));
        var text = document.createElement('span');
        text.className = 'chat-text';
        text.textContent = msg.message;
        li.appendChild(small);
        li.appendChild(document.createTextNode(' '));
        li.appendChild(text);
        return li;
    }

    function startChat() {
        var list = $('chat'), form = $('chat-form');
        if (!list || !form) return;
        var input = form.querySelector('input[name="message"]');
        var errorBox = $('chat-post-error');
        var sendBtn = form.querySelector('button[type="submit"]');
        var nameInput = form.querySelector('input[name="name"]');
        var tokenInput = form.querySelector('input[name="csrf_token"]');
        var nonceInput = form.querySelector('input[name="nonce"]');
        var shown = [];          // IDs on screen, in order
        var lastFailed = null;   // {text, nonce} of a send that did not go through

        var items = list.querySelectorAll('li[data-id]');
        for (var i = 0; i < items.length; i++) shown.push(parseInt(items[i].getAttribute('data-id'), 10));

        // Show exactly what the server says is visible: new messages are
        // added, messages the operator hid or deleted disappear, a cleared
        // chat empties. Only touches the page when something changed.
        function render(msgs) {
            var ids = [], j;
            for (j = 0; j < msgs.length; j++) ids.push(msgs[j].id);
            if (ids.join(',') === shown.join(',')) return;
            var nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 50;
            var appendOnly = ids.length > shown.length && ids.slice(0, shown.length).join(',') === shown.join(',');
            if (!appendOnly) {
                while (list.firstChild) list.removeChild(list.firstChild);
            }
            var empty = list.querySelector('.empty-state');
            if (empty && msgs.length) list.removeChild(empty);
            for (j = appendOnly ? shown.length : 0; j < msgs.length; j++) list.appendChild(chatItem(msgs[j]));
            if (!msgs.length && !list.querySelector('.empty-state')) {
                var li = document.createElement('li');
                li.className = 'muted empty-state';
                li.style.textAlign = 'center';
                li.textContent = 'No messages yet - say hello!';
                list.appendChild(li);
            }
            shown = ids;
            list.setAttribute('data-last-message-id', ids.length ? String(ids[ids.length - 1]) : '-1');
            if (nearBottom || appendOnly) list.scrollTop = list.scrollHeight;
        }

        var polling = false;
        function poll() {
            if (polling || document.hidden) return;
            polling = true;
            request('/chat.php?fetch=1', { json: false }, function (status, json) {
                polling = false;
                if (status === 200 && json && json.length !== undefined) render(json);
            });
        }

        function send(text, name, nonce, retried) {
            sendBtn.disabled = true;
            var body = encode({ name: name, message: text, csrf_token: tokenInput ? tokenInput.value : '', nonce: nonce });
            request(form.getAttribute('action') || '/chat.php', { method: 'POST', body: body }, function (status, json) {
                if (status === 403 && json && json.error === 'expired' && json.csrf_token && !retried) {
                    // Session ran out while the page was open: take the new
                    // token and send again with the same nonce (no duplicate).
                    if (tokenInput) tokenInput.value = json.csrf_token;
                    send(text, name, nonce, true);
                    return;
                }
                sendBtn.disabled = false;
                if (status === 200 && json && json.ok) {
                    lastFailed = null;
                    setNotice(errorBox, '');
                    if (input.value === text) input.value = '';
                    input.focus();
                    if (nonceInput) nonceInput.value = newNonce();
                    counters();
                    poll();
                    return;
                }
                lastFailed = { text: text, nonce: nonce };
                var why = json && json.message ? json.message
                    : status === 0 ? 'PirateBox could not be reached (is this device still on its Wi-Fi?). Your message is still in the box - press Send to try again.'
                    : 'Your message could not be sent. It is still in the box - please try again.';
                setNotice(errorBox, why, 'bad');
            });
        }

        form.addEventListener('submit', function (ev) {
            ev.preventDefault();
            var text = input.value.replace(/^\s+|\s+$/g, '');
            if (text === '' || sendBtn.disabled) return;
            var name = nameInput ? nameInput.value : '';
            // Retrying the very same text reuses its nonce: if the first try
            // was in fact saved, the server answers with that one.
            // Different text after a failure gets a new nonce: if the failed
            // try was in fact saved, the new text must not be taken for it.
            var nonce;
            if (lastFailed && lastFailed.text === text) {
                nonce = lastFailed.nonce;
            } else {
                if (lastFailed && nonceInput) nonceInput.value = newNonce();
                nonce = nonceInput ? nonceInput.value : newNonce();
            }
            send(text, name, nonce, false);
        });

        list.scrollTop = list.scrollHeight;

        // Phones: keep the input above the on-screen keyboard. iOS does not
        // shrink 100dvh for the keyboard, so follow the visible viewport and
        // keep the newest message in view (docs/READABILITY.md section 5).
        var vv = window.visualViewport;
        if (vv && document.body && /(^|\s)chat-page(\s|$)/.test(document.body.className)) {
            var fit = function () {
                if (vv.scale && vv.scale > 1.05) return;          // pinch-zoomed: leave the layout alone
                var atEnd = list.scrollHeight - list.scrollTop - list.clientHeight < 50;
                document.documentElement.style.setProperty('--pb-visible-height', Math.round(vv.height) + 'px');
                if (atEnd) list.scrollTop = list.scrollHeight;
            };
            vv.addEventListener('resize', fit);
            fit();
        }

        poll();
        setInterval(poll, 1500);
        document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });
    }

    // ---- file upload ---------------------------------------------------

    function mib(bytes) { return Math.round(bytes / 1048576); }

    function startUpload() {
        var form = document.querySelector('form#upload-form');
        if (!form || !window.FormData) return; // very old browser: plain form post
        var fileInput = form.querySelector('input[name="file"]');
        var btn = form.querySelector('button[type="submit"]');
        var label = form.querySelector('label');
        var progressWrap = $('upload-progress'), bar = $('upload-progress-bar'), barLabel = $('upload-progress-label');

        function showProgress(loaded, total) {
            var pct = total > 0 ? Math.round(loaded / total * 100) : 0;
            if (bar) bar.style.width = pct + '%';
            if (progressWrap) progressWrap.setAttribute('aria-valuenow', String(pct));
            if (barLabel) barLabel.textContent = pct + '% sent' + (total > 0 ? ' (' + mib(loaded) + ' of ' + mib(total) + ' MiB)' : '');
        }
        var status = $('upload-status'), chosen = $('selected-filename');
        var max = parseInt(fileInput.getAttribute('data-max-size'), 10);

        function busy(on) {
            btn.disabled = on;
            btn.textContent = on ? 'Uploading...' : 'Upload';
            if (on) btn.className += ' upload-animation';
            else btn.className = btn.className.replace(/\s*upload-animation/g, '');
            if (label) label.style.display = on ? 'none' : '';
            if (progressWrap) progressWrap.hidden = !on;
            if (barLabel) barLabel.hidden = !on;
            if (on) showProgress(0, 0);
        }

        fileInput.addEventListener('change', function () {
            var f = fileInput.files && fileInput.files[0];
            if (chosen) chosen.textContent = f ? f.name : '';
            if (f && !isNaN(max) && f.size > max) {
                setNotice(status, 'That file is ' + mib(f.size) + ' MiB - the limit here is ' + mib(max) + ' MiB. Choose a smaller file.', 'bad');
            } else {
                setNotice(status, '');
            }
        });

        form.addEventListener('submit', function (ev) {
            ev.preventDefault();
            var f = fileInput.files && fileInput.files[0];
            if (!f || btn.disabled) return;
            if (!isNaN(max) && f.size > max) {
                setNotice(status, 'That file is ' + mib(f.size) + ' MiB - the limit here is ' + mib(max) + ' MiB. Choose a smaller file.', 'bad');
                return;
            }
            setNotice(status, '');
            busy(true);
            // Fresh token first, so a page left open for hours does not send
            // the whole file only to be refused at the end.
            request('/form-token.php', {}, function (st, tok) {
                var tokenField = form.querySelector('input[name="csrf_token"]');
                if (st === 200 && tok && tok.csrf_token && tokenField) tokenField.value = tok.csrf_token;
                var data = new FormData(form);
                request(form.getAttribute('action') || '/upload.php', {
                    method: 'POST', body: data,
                    progress: showProgress
                }, function (code, json) {
                    if (code === 200 && json && json.ok) {
                        setNotice(status, 'Shared: ' + json.name + ' - updating the list...', 'good');
                        window.location.assign('/?shared=1#files');
                        return;
                    }
                    busy(false);
                    var why = json && json.message ? json.message
                        : code === 413 ? 'That file is too big to share here - the limit is ' + mib(max) + ' MiB.'
                        : code === 0 ? 'The upload stopped - PirateBox could not be reached (the Wi-Fi connection may have dropped). Please try again.'
                        : 'The file could not be shared (error ' + code + '). Please try again.';
                    setNotice(status, why, 'bad');
                });
            });
        });
    }

    onReady(function () {
        guardForms();
        counters();
        startBadges();
        startChat();
        startUpload();
    });
})();
